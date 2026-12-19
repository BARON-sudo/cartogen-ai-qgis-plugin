"""Raw diagnostics stay out of shared project folders and out of ordinary logs.

External audit of 1.20.0 (2026-12-18, P1 data protection): the opt-in API trace (raw prompts and tool results) was written next to the saved
project, which can be a shared or synced folder, and five exception paths printed full tracebacks to stderr, bypassing the metadata-only logger."""
import os
import pathlib
import re
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

from cartogen_ai.core import logger
from cartogen_ai.core.agent import api_trace

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "cartogen_ai"


class TestTraceLocation(unittest.TestCase):
    def test_the_folder_is_inside_the_profile_not_beside_the_project(self):
        folder = api_trace.private_folder("/profiles/default")
        self.assertEqual(pathlib.PurePosixPath(folder.replace(os.sep, "/")), pathlib.PurePosixPath("/profiles/default/cartogen_ai/api_trace"))

    def test_the_orchestrator_uses_the_private_folder_and_not_the_project_resolver(self):
        source = (SRC / "core" / "agent" / "agent_orchestrator.py").read_text(encoding="utf-8")
        body = source.split("def _api_trace(self):", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("api_trace.private_folder()", body)
        self.assertNotIn("resolve_output_path", body)

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_files_and_folders_are_readable_by_the_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = api_trace.ApiTrace(os.path.join(tmp, "t"))
            self.assertTrue(trace.record("t1", 0, "P", "m", [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"}], []))
            for root, dirs, files in os.walk(trace.folder):
                for name in dirs:
                    self.assertEqual(stat.S_IMODE(os.stat(os.path.join(root, name)).st_mode) & 0o077, 0, name)
                for name in files:
                    self.assertEqual(stat.S_IMODE(os.stat(os.path.join(root, name)).st_mode) & 0o077, 0, name)
            self.assertEqual(stat.S_IMODE(os.stat(trace.folder).st_mode) & 0o077, 0)


class TestRetention(unittest.TestCase):
    def test_old_files_are_purged_when_a_trace_starts_and_recent_ones_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = os.path.join(tmp, "api_calls_old.jsonl"), os.path.join(tmp, "api_calls_new.jsonl")
            for path in (old, new):
                pathlib.Path(path).write_text("{}\n", encoding="utf-8")
            eight_days_ago = time.time() - 8 * 86400
            os.utime(old, (eight_days_ago, eight_days_ago))
            api_trace.ApiTrace(tmp)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(new))

    def test_purging_a_missing_folder_does_not_raise(self):
        self.assertEqual(api_trace.purge_old("/no/such/folder/anywhere"), 0)


class TestExceptionLogging(unittest.TestCase):
    def test_the_log_line_has_the_class_and_the_code_site_but_not_the_message(self):
        message_text = "patient list for Tal al-Zaatar camp at 33.51,36.29"
        try:
            raise ValueError(message_text)
        except ValueError as exc:
            with patch.object(logger, "log_error") as log_error:
                logger.log_exception_frames("something_failed", exc, tag="Test")
        line = log_error.call_args[0][0]
        self.assertIn("error_class=ValueError", line)
        self.assertRegex(line, r"at test_diagnostics_privacy\.py:\d+ in test_the_log_line")
        self.assertNotIn(message_text, line)
        self.assertNotIn("Tal al-Zaatar", line)

    def test_no_module_prints_a_raw_traceback_to_stderr(self):
        offenders = []
        for path in SRC.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                if re.search(r"\btraceback\.print_exc\(|\btraceback\.print_exception\(|\bprint_exc\(", line) and not line.lstrip().startswith(("#", '"""')):
                    offenders.append(f"{path.relative_to(SRC)}:{number}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
