"""Fail closed on edited or incomplete archived tidal scoring evidence (stdlib-only)."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.tide_audit import SITES, audit, followup


class ArchivalScoringIntegrityTests(unittest.TestCase):
    def test_scores_only_replay(self):
        report = audit(ROOT / "reports" / "relay", full=False)
        self.assertEqual(report["original_pair"], "incomplete")
        self.assertFalse(report["promotion"])
        self.assertFalse(report["solver_replay"])
        self.assertEqual(report["model_calls"], 0)
        self.assertEqual(report["next_question"], "omitted_components_vs_estimation_variance")
        for tid in ("t44", "t45"):
            for site in SITES:
                self.assertEqual(report[tid][site]["valid"], 1968)

    def test_tampered_chain_fails_closed(self):
        self.assertEqual(followup({}), "missing_evidence")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for tid in ("t44", "t45"):
                shutil.copytree(ROOT / "reports" / "relay" / tid, root / tid)
            target = root / "t45" / "8443970-2.json"
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "wrong link"):
                audit(root, full=False)

    def test_followup_routing_requires_both_endpoints(self):
        def cases(joint, strong):
            return {
                site: dict(
                    terminal=dict(
                        revision=dict(predicted_joint_effect=joint, beats_all=strong)
                    )
                )
                for site in SITES
            }

        self.assertEqual(followup(cases(True, True)), "adaptive_window_selection")
        self.assertEqual(followup(cases(True, False)), "ordinary_frequency_correction")
        self.assertEqual(followup(cases(False, True)), "omitted_components_vs_estimation_variance")
        self.assertEqual(followup(cases(None, True)), "unresolved_phase")
