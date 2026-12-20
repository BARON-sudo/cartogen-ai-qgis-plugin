"""tools/model_preflight.py (PLAN-108): the model check RUN_EVERYTHING makes before row 1. Offline: the plugin's check is replaced by a fake, so no CLI is called and nothing is spent.
Pins the rc22 re-check run of 2026-12-20, where the Codex CLI's usage limit and the Antigravity CLI's empty quota turned eight rows into SKIPs that said nothing about the plugin."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import model_preflight as mp

READY = {"ok": True, "stage": "ready", "message": "Answered in 4.1 s (ok)."}
LIMIT = {"ok": False, "stage": "other", "message": "You've hit your usage limit. Try again at 2:26 PM."}


def settings(**kw):
    base = {"provider": "codex_cli", "experimental_cli_providers": "true", "codex_cli_path": "", "codex_cli_model": "auto"}
    base.update(kw)
    return base


class TestDecide(unittest.TestCase):
    def test_a_cli_that_answers_is_ready_and_auto_is_sent_as_no_model(self):
        seen = []
        got = mp.decide(settings(), lambda p, path, model: seen.append((p, path, model)) or READY)
        self.assertEqual(got["state"], "ready")
        self.assertEqual(seen, [("codex_cli", "", None)])

    def test_a_usage_limit_fails_and_says_to_wait_or_switch(self):
        got = mp.decide(settings(), lambda *a: LIMIT)
        self.assertEqual((got["state"], got["limit"]), ("failed", True))
        self.assertIn("usage limit", got["message"])
        self.assertIn("Codex CLI did not answer", got["message"])

    def test_a_cli_with_cli_logins_switched_off_fails_without_being_asked(self):
        got = mp.decide(settings(experimental_cli_providers="false"), lambda *a: self.fail("must not be called"))
        self.assertEqual(got["state"], "failed")
        self.assertIn("Allow CLI logins", got["message"])

    def test_key_providers_and_an_empty_profile_are_not_checked_and_do_not_stop_the_run(self):
        for s in (settings(provider="gemini"), settings(provider="openrouter"), settings(provider="router_cli"), {}):
            got = mp.decide(s, lambda *a: self.fail("must not be called"))
            self.assertEqual(got["state"], "not_checked", s)

    def test_a_check_that_crashes_is_a_failure_with_its_words_not_a_traceback(self):
        def boom(*a):
            raise RuntimeError("no such file")
        got = mp.decide(settings(), boom)
        self.assertEqual(got["state"], "failed")
        self.assertIn("RuntimeError: no such file", got["message"])


class TestRetry(unittest.TestCase):
    def test_a_slow_or_odd_answer_is_tried_once_more_but_a_usage_limit_is_not(self):
        # PLAN-109 F5: a first CLI answer slower than the timeout stopped a run whose model was fine.
        calls = []
        slow_then_ok = [{"ok": False, "stage": "other", "message": "timed out after 120 s"}, READY]
        got = mp.decide(settings(), lambda *a: calls.append(1) or slow_then_ok[len(calls) - 1], sleep=lambda s: None)
        self.assertEqual((got["state"], len(calls)), ("ready", 2))
        calls.clear()
        got = mp.decide(settings(), lambda *a: calls.append(1) or LIMIT, sleep=lambda s: None)
        self.assertEqual((got["state"], len(calls)), ("failed", 1))
        self.assertNotIn("..", got["message"])


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pkg = self.tmp.name
        self.root = os.path.join(self.pkg, "short")
        os.environ["CARTOGEN_SHORT_ROOT"] = self.root
        self.addCleanup(os.environ.pop, "CARTOGEN_SHORT_ROOT", None)
        self.ini = os.path.join(self.pkg, "QGIS4.ini")
        Path(self.ini).write_text('[General]\nx=1\n\n[cartogen_ai]\nprovider=codex_cli\nexperimental_cli_providers=true\ncodex_cli_path="C:\\\\Tools\\\\codex.exe"\n'
                                  "codex_cli_model=auto\nopenrouter_key=never-read\n", encoding="utf-8")

    def test_the_plain_reader_reads_the_connection_and_never_a_key(self):
        got = mp.read_settings(self.ini)
        self.assertEqual((got["provider"], got["experimental_cli_providers"], got["codex_cli_path"], got["codex_cli_model"]), ("codex_cli", "true", "C:\\Tools\\codex.exe", "auto"))
        self.assertNotIn("never-read", " ".join(got.values()))

    def test_a_failure_exits_3_and_puts_its_words_on_top_of_the_card(self):
        self.assertEqual(mp.main([self.pkg, "--ini", self.ini], check=lambda *a: LIMIT), 3)
        card = Path(self.root, "CARD.md").read_text(encoding="utf-8")
        self.assertTrue(card.startswith("MODEL CHECK FAILED"))
        self.assertIn("NO row was skipped", card)
        self.assertIn("usage limit", Path(self.pkg, "results", "MODEL_CHECK.txt").read_text(encoding="utf-8"))

    def test_a_connection_that_answers_exits_0_and_leaves_the_card_alone(self):
        self.assertEqual(mp.main([self.pkg, "--ini", self.ini], check=lambda *a: READY), 0)
        self.assertFalse(Path(self.root, "CARD.md").exists())
        self.assertTrue(Path(self.pkg, "results", "MODEL_CHECK.txt").read_text(encoding="utf-8").startswith("MODEL CHECK OK"))

    def test_a_missing_profile_is_not_checked_and_does_not_stop_the_run(self):
        self.assertEqual(mp.main([self.pkg, "--ini", os.path.join(self.pkg, "nope.ini")], check=lambda *a: LIMIT), 0)


if __name__ == "__main__":
    unittest.main()
