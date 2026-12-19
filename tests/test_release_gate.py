"""The release workflow cannot publish a commit whose CI (including the real-QGIS jobs) did not pass, and only one job can write.

External audit of 1.20.0 (2026-12-18), finding P1: release.yml ran the plain Python tests only and had one job with contents: write for
build, dependency install and test steps."""
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_gate  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
TESTS_YML = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def _runs(**conclusions):
    return [{"name": n, "status": "completed", "conclusion": c, "started_at": "2026-12-18T10:00:00Z"} for n, c in conclusions.items()]


def _all_green():
    return [{"name": n, "status": "completed", "conclusion": "success", "started_at": "2026-12-18T10:00:00Z"}
            for n in release_gate.REQUIRED_CHECKS]


class TestGateDecision(unittest.TestCase):
    def test_all_required_checks_green_opens_the_gate(self):
        self.assertEqual(release_gate.evaluate(_all_green()), [])

    def test_a_missing_live_qgis_check_refuses(self):
        runs = [r for r in _all_green() if not r["name"].startswith("QGIS live tests")]
        problems = release_gate.evaluate(runs)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("no run found" in p for p in problems))

    def test_failed_cancelled_skipped_and_running_all_refuse(self):
        for conclusion, status in (("failure", "completed"), ("cancelled", "completed"), ("skipped", "completed"), (None, "in_progress")):
            runs = _all_green()
            runs[0] = dict(runs[0], conclusion=conclusion, status=status)
            self.assertEqual(len(release_gate.evaluate(runs)), 1, (conclusion, status))

    def test_a_rerun_that_passed_replaces_the_failed_run(self):
        runs = _all_green()
        runs.append(dict(runs[0], conclusion="failure", started_at="2026-12-18T09:00:00Z"))
        self.assertEqual(release_gate.evaluate(runs), [])
        runs.append(dict(runs[0], conclusion="failure", started_at="2026-12-18T11:00:00Z"))
        self.assertEqual(len(release_gate.evaluate(runs)), 1)

    def test_every_required_check_is_a_real_job_name_in_tests_yml(self):
        """Renaming a job in tests.yml would otherwise make the gate refuse forever, or (worse, if someone loosened it) pass vacuously."""
        self.assertIn("QGIS live tests (${{ matrix.qgis_label }})", TESTS_YML)
        labels = re.findall(r'qgis_label: "([^"]+)"', TESTS_YML)
        self.assertEqual(sorted(f"QGIS live tests ({lab})" for lab in labels),
                         sorted(n for n in release_gate.REQUIRED_CHECKS if n.startswith("QGIS live")))
        self.assertIn("name: test (${{ matrix.os == 'windows-2025' && 'windows-latest' || matrix.os }}, ${{ matrix.python-version }})", TESTS_YML)
        self.assertIn("os: [ubuntu-24.04, windows-2025]", TESTS_YML)


class TestWorkflowShape(unittest.TestCase):
    def _job(self, name):
        block = WORKFLOW.split(f"\n  {name}:\n", 1)[1]
        return re.split(r"\n  [a-z]+:\n", block, maxsplit=1)[0]

    def test_no_default_write_permission(self):
        self.assertIn("\npermissions: {}\n", WORKFLOW)

    def test_only_the_publish_job_can_write(self):
        self.assertEqual(WORKFLOW.count("contents: write"), 1)
        self.assertIn("contents: write", self._job("publish"))
        self.assertIn("contents: read", self._job("build"))
        self.assertIn("contents: read", self._job("gate"))

    def test_the_build_needs_the_gate_and_the_publish_needs_the_build(self):
        self.assertIn("needs: gate", self._job("build"))
        self.assertIn("needs: build", self._job("publish"))
        self.assertIn("tools/release_gate.py", self._job("gate"))

    def test_the_gate_runs_a_script_from_the_dispatching_commit_not_the_candidate(self):
        gate = self._job("gate")
        checkout = gate.split("actions/checkout@v5", 1)[1].split("- name:", 1)[0]
        code = [ln.strip() for ln in checkout.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        self.assertFalse([ln for ln in code if ln.startswith("ref:")], code)

    def test_checkouts_keep_no_credential(self):
        self.assertEqual(WORKFLOW.count("actions/checkout@"), WORKFLOW.count("persist-credentials: false"))

    def test_the_publish_job_is_approval_protected_and_runs_no_repository_code(self):
        publish = self._job("publish")
        self.assertIn("environment: release", publish)
        self.assertNotIn("actions/checkout", publish)
        self.assertNotIn("pip install", publish)
        self.assertNotIn("unittest", publish)


if __name__ == "__main__":
    unittest.main()
