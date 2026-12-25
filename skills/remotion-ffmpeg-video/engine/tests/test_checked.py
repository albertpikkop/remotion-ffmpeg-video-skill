"""The plan check is done once for each plan, and again after any change."""
from __future__ import annotations

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import checked
from schema import ValidationResult


class TestCheckedOnce(unittest.TestCase):
    def test_only_the_same_plan_and_files_are_taken_as_checked(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(checked, "validate_plan", return_value=ValidationResult(ok=True, warnings=["w"])) as asked:
            home = Path(folder)
            (home / "a.mov").write_bytes(b"1")
            plan = {"name": "x", "source": {"path": "a.mov"}}
            self.assertEqual([checked.check(plan, home).warnings, checked.check(plan, home).warnings, asked.call_count], [["w"], ["w"], 1])
            checked.check({**plan, "name": "y"}, home)
            (home / "a.mov").write_bytes(b"22")
            checked.check({**plan, "name": "y"}, home)
            self.assertEqual(asked.call_count, 3)

    def test_a_note_nobody_can_read_counts_as_none(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(checked, "validate_plan", return_value=ValidationResult(ok=True, warnings=["w"])):
            home, plan = Path(folder), {"name": "x"}
            for note in ("", '{"finger', "[1]", '{"fingerprint": "%s"}' % checked.fingerprint(plan, home, None)):
                (home / checked.NOTE).write_text(note)
                self.assertEqual(checked.check(plan, home).warnings, ["w"], note)

    def test_two_checks_at_once_do_not_disturb_each_other(self):
        long = ValidationResult(ok=True, warnings=["w" * 2000] * 100)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(checked, "validate_plan", return_value=long), ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(checked.check, {"name": "x", "k": n % 3}, Path(folder)) for n in range(200)]
            self.assertTrue(all(job.result().ok for job in jobs))
            self.assertEqual([p.name for p in Path(folder).iterdir()], [checked.NOTE], "no half files stay behind")

    def test_a_plan_that_failed_is_looked_at_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(checked, "validate_plan", return_value=ValidationResult(ok=False, errors=["e"])) as asked:
            for _ in range(2):
                self.assertFalse(checked.check({"name": "x"}, Path(folder)).ok)
            self.assertEqual(asked.call_count, 2)


if __name__ == "__main__":
    unittest.main()
