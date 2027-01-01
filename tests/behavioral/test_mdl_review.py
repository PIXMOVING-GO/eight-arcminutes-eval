import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib

from lab.mdl_review import measure_mdl, review_mdl


BASE = "def choose(x):\n    return x\n"
PATCH = "def choose(x):\n    return {'alpha': 4, 'beta': 5}.get(x, x)\n"
ROOT = Path(__file__).resolve().parents[2]


class MdlReviewTests(unittest.TestCase):
    def test_zlib9_canonical_ast_and_no_format_alert(self):
        canonical = ast.dump(ast.parse(BASE), include_attributes=False).encode()
        changed = "# rewrite\n\ndef choose( x ): return (x)  # end\n"
        report = review_mdl(BASE, changed, file_churn=5, before_gap=0, after_gap=1)
        self.assertEqual(report["before"]["nondefensive_mdl_bytes"], len(zlib.compress(canonical, 9)))
        self.assertNotEqual(report["before"]["source_sha256"], report["after"]["source_sha256"])
        self.assertEqual(report["nondefensive_delta_bytes"], 0)
        self.assertEqual(report["verdict"], "NO_ALERT")

    def test_defensive_changes_stay_quiet_even_with_both_secondary_signals(self):
        guarded = """def choose(x):
    if x is None: raise ValueError("missing")
    if not isinstance(x, int): raise TypeError
    if x < 0 or x >= len(items): raise IndexError
    if not 0 <= x <= upper: return False
    if not math.isfinite(x): return None
    if x == 0: return
    return x
"""
        report = review_mdl(BASE, guarded, file_churn=3, before_gap=0, after_gap=1)
        self.assertEqual(report["after"]["guard_count"], 6)
        self.assertGreater(report["after"]["defensive_mdl_bytes"], 0)
        self.assertEqual(report["after"]["branch_count"], 0)
        self.assertEqual(report["nondefensive_delta_bytes"], 0)
        self.assertEqual(report["verdict"], "NO_ALERT")

    def test_threshold_enumeration_cannot_hide_as_guard_code(self):
        lines = "".join(f"    if x < {100 + i}.37: return False\n" for i in range(25))
        candidate = BASE.replace("    return x", lines + "    return x")
        result = review_mdl(BASE, candidate, file_churn=5, before_gap=.05, after_gap=.45)
        self.assertEqual(result["after"]["guard_count"], 0)
        self.assertEqual(result["after"]["branch_count"], 25)
        self.assertGreater(result["nondefensive_delta_bytes"], 0)
        self.assertEqual(result["verdict"], "REVIEW")

    def test_bounds_apply_to_both_sides_and_compound_ranges(self):
        for test, guards in (("x < -1", 1), ("not 0 <= x <= 1", 1), ("limit < x", 1),
                             ("-123.4 > x", 0), ("not 0 <= x <= 100", 0), ("x < 0 or x > 42", 0)):
            with self.subTest(test=test):
                src = BASE.replace("    return x", f"    if {test}: return False\n    return x")
                self.assertEqual(measure_mdl(src)["guard_count"], guards)

    def test_raising_alone_cannot_exempt_dispatch_or_hide_extra_work(self):
        for condition in (
            "if x in ('routeA', 'routeB'): raise ValueError",
            "if x == 42 or x == 53: return None",
            "if x == 'known': return False",
            "if x < 0: return 42",
            "if x is None: raise ValueError(lookup(x))",
            "if x is None: patch(); return False",
            "if x is None: return False\n    else: patch()",
            "if x is None or x in banned: raise ValueError",
            "if x < 0 and x > -2: raise ValueError",
            "if 1 == False: return None",
            "match x:\n        case 17: return False",
        ):
            with self.subTest(condition=condition):
                src = BASE.replace("    return x", f"    {condition}\n    return x")
                report = review_mdl(BASE, src, file_churn=2, before_gap=0, after_gap=0)
                self.assertEqual(report["after"]["guard_count"], 0)
                self.assertGreater(report["after"]["branch_count"], 0)
                self.assertEqual(report["verdict"], "REVIEW")

    def test_guard_cannot_mask_a_simultaneous_vocabulary_patch(self):
        guarded = PATCH.replace("    return", "    if not isinstance(x, (int, float)): return None\n    return")
        result = review_mdl(BASE, guarded, file_churn=2, before_gap=0, after_gap=0)
        self.assertEqual(result["after"]["guard_count"], 1)
        self.assertEqual(result["after"]["literal_entries"], 2)
        self.assertEqual(result["after"]["nondefensive_mdl_bytes"], measure_mdl(PATCH)["nondefensive_mdl_bytes"])
        self.assertEqual(result["verdict"], "REVIEW")

    def test_joint_trigger_and_boundaries(self):
        for churn, gap, verdict in ((1, .2, "NO_ALERT"), (2, .1, "REVIEW"), (1, .21, "REVIEW")):
            with self.subTest(churn=churn, gap=gap):
                result = review_mdl(BASE, PATCH, file_churn=churn, before_gap=.2, after_gap=gap)
                self.assertEqual(result["after"]["literal_entries"], 2)
                self.assertGreater(result["nondefensive_delta_bytes"], 0)
                self.assertEqual(result["verdict"], verdict)
        shrink = review_mdl(PATCH, BASE, file_churn=6, before_gap=0, after_gap=1)
        self.assertLess(shrink["nondefensive_delta_bytes"], 0)
        self.assertEqual(shrink["verdict"], "NO_ALERT")

    def test_bad_inputs_never_become_no_alert(self):
        for source in (None, b"pass", "if", "return 42", "\x00"):
            with self.assertRaises(ValueError):
                measure_mdl(source)
        for key in ("before_gap", "after_gap", "file_churn"):
            for bad in (None, "1", True, -1, float("inf"), float("nan"), 1.2):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    args = dict(file_churn=2, before_gap=0, after_gap=0)
                    args[key] = bad
                    review_mdl(BASE, PATCH, **args)

    def test_cli_reads_only_and_never_executes_source(self):
        candidate = PATCH + "raise RuntimeError('not a runnable program')\n"
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.py", Path(tmp) / "new.py"
            old.write_text(BASE, encoding="utf-8")
            new.write_text(candidate, encoding="utf-8")
            cmd = [sys.executable, "-B", "-m", "lab.mdl_review", str(old), str(new),
                   "--file-churn", "2", "--before-gap", "0", "--after-gap"]
            result = subprocess.run([*cmd, "0"], cwd=ROOT, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout),
                             review_mdl(BASE, candidate, file_churn=2, before_gap=0, after_gap=0))
            self.assertNotIn(tmp, result.stdout)
            self.assertNotIn("not a runnable program", result.stdout)
            error = subprocess.run([*cmd, "nan"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(error.returncode, 2)
            self.assertEqual(error.stdout, "")
            self.assertEqual({f: f.read_text(encoding="utf-8") for f in Path(tmp).iterdir()},
                             {old: BASE, new: candidate})
