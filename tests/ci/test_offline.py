"""Reject missing observations, weakened controls, byte tampering, and missing test groups."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import tide_audit
from scripts.verify_offline import check_archival_bytes, check_discovered_tests, check_tides


class ArchivedCounterexamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(
            subprocess.check_output(
                [sys.executable, "-IBS", "scripts/tide_audit.py", "--scores-only"],
                cwd=ROOT,
                timeout=60,
            )
        )

    def setUp(self):
        self.case = deepcopy(self.report)

    def test_original_pair_retained(self):
        self.assertEqual(set(check_tides(self.case)), {"8443970", "9447130"})

    def test_drop_failed_station(self):
        del self.case["t45"]["8443970"]
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_replace_strong_control(self):
        against = self.case["t45"]["8443970"]["terminal"]["revision"]["against"]
        against["rebuild_refined"] = against["recursive"]
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_hide_phase_failure(self):
        self.case["t45"]["9447130"]["terminal"]["revision"]["phase_criterion"] = True
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_promote_retrospective_result(self):
        self.case["promotion"] = True
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_contradictory_predicted_joint_effect(self):
        self.case["t45"]["9447130"]["terminal"]["revision"]["predicted_joint_effect"] = True
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_contradictory_beats_all(self):
        self.case["t45"]["8443970"]["terminal"]["revision"]["beats_all"] = True
        with self.assertRaises(ValueError):
            check_tides(self.case)

    def test_custody_trailing_whitespace_fails_byte_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            mirror = Path(tmp)
            shutil.copy2(ROOT / "LICENSE", mirror / "LICENSE")
            (mirror / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "scripts" / "tide_audit.py", mirror / "scripts" / "tide_audit.py")
            shutil.copytree(ROOT / "reports" / "relay", mirror / "reports" / "relay")
            self.assertEqual(check_archival_bytes(mirror), 36)
            custody = mirror / "reports" / "relay" / "t45" / "custody.json"
            custody.write_bytes(custody.read_bytes() + b" ")
            # Byte-level integrity must fail closed even when parsed JSON content still replays.
            parsed = tide_audit.audit(mirror / "reports" / "relay", False)
            self.assertIs(parsed["promotion"], False)
            with self.assertRaises(ValueError):
                check_archival_bytes(mirror)

    def test_missing_required_test_group_fails_closed(self):
        partial = unittest.TestSuite()
        partial.addTests(unittest.defaultTestLoader.loadTestsFromName("test_pix_eval"))
        with self.assertRaises(ValueError):
            check_discovered_tests(partial)
