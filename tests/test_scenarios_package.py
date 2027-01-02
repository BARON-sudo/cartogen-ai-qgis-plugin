"""The L1-L6 Haiku package (build_computer_use.py --scenarios-only): six rows from the chat-prompt sheet, the anti-loop limits in the prompt, the supervisor limits wired in, and nothing of the 24 program-checked rows."""
import json
import re
import sys
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_computer_use as bcu  # noqa: E402


class ScenarioPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.TemporaryDirectory()
        fake = Path(cls.tmp.name, f"cartogen_ai_v{bcu.full.v2.version()}.zip")
        with zipfile.ZipFile(fake, "w") as z:
            z.writestr("cartogen_ai/metadata.txt", "x")
        out, n, k = bcu.build(fake, cls.tmp.name, scenarios_only=True)
        cls.n, cls.k = n, k
        cls.z = zipfile.ZipFile(out)
        cls.top = out.stem

    @classmethod
    def tearDownClass(cls):
        cls.z.close()
        cls.tmp.cleanup()

    def read(self, name):
        return self.z.read(f"{self.top}/{name}").decode("utf-8")

    def test_six_rows_all_for_the_agent_with_the_hot_and_density_prompts(self):
        cards = json.loads(self.read("cards.json"))
        self.assertEqual([c["id"][:2] for c in cards], ["L1", "L2", "L3", "L4", "L5", "L6"])
        self.assertEqual((self.n, self.k), (6, 6))
        self.assertIn("the HOT export", cards[0]["do"])
        self.assertIn("as a density map", cards[3]["do"])

    def test_prompt_has_limits_against_looping(self):
        text = self.read("HAIKU_PROMPT.md")
        for phrase in ("40 minutes per row", "5 hours", "sent ONCE", "at most 2 times in a row", "do NOT fix it"):
            self.assertIn(phrase, text)
        self.assertIn(text, self.read("FIRST_MESSAGE.txt"))

    def test_supervisor_limits_are_wired_and_program_rows_left_out(self):
        bat = self.read("RUN_EVERYTHING.bat")
        self.assertRegex(bat, r"-MaxMinutes 600 -StallMinutes 30 -RowMaxMinutes 50 -MinutesPerPrompt 8 -MaxStarts 8 -GiveUpMinutes 40")
        names = self.z.namelist()
        self.assertFalse([n for n in names if n.endswith(("AGENT_RUN_ROWS.json", "RUN_HEADLESS.bat")) or "autopilot" in n.lower()])
        ps1 = self.read("tools/supervisor.ps1")
        for token in ("$MaxMinutes", "$StallMinutes", "$RowMaxMinutes", "$MaxStarts", "$GiveUpMinutes", "AGENT_RUN_ROWS.json", "stall_check.py", "--give-up-minutes"):
            self.assertIn(token, ps1)
        self.assertTrue(re.search(r"param\(.*\$MaxStarts = 40, \[int\]\$GiveUpMinutes = 40, \[switch\]\$SkipModelCheck, \[int\]\$MinutesPerPrompt = 0, \[int\]\$MaxPausedMinutes = 480, \[switch\]\$Fresh, \[int\]\$WatchdogMinutes = 10\)", ps1))        # the default stays the old 40 for the full package

    def test_the_stall_check_and_the_reply_checks_ship_and_the_report_uses_them(self):
        names = self.z.namelist()
        for tool in ("stall_check.py", "reply_checks.py", "analyze_smoke_run.py"):
            self.assertIn(f"{self.top}/tools/{tool}", names)
        self.assertIn("import reply_checks", self.read("tools/analyze_smoke_run.py"))
        self.assertIn("Reply checks made by the program", self.read("README.txt"))
        self.assertIn("stall_check.py", self.read("tools/supervisor.ps1"))

    def test_the_kit_pauses_instead_of_skipping_checks_the_model_first_and_writes_the_report_itself(self):
        # PLAN-108, rc22 re-check run 2026-12-20: a usage limit turned eight rows into SKIPs, three rows were skipped while the tester waited for the owner, L5 and L6 stopped at
        # panels the tester would not answer, E3 never ran because of its path, and REPORT.md never appeared because the tester may not run ANALYZE.bat.
        names = self.z.namelist()
        for tool in ("run_pause.py", "model_preflight.py"):
            self.assertIn(f"{self.top}/tools/{tool}", names)
        prompt = self.read("HAIKU_PROMPT.md")
        for need in ("PAUSE INSTEAD OF SKIP", "ROW | PAUSE |", "ROW | RESUME |", "MODEL CHECK FAILED", "PANELS AND QUESTIONS FROM THE PLUGIN", "answered: <panel or question> -> <what you typed>",
                     "type it exactly as written", "Do not run ANALYZE.bat", "not counting time paused"):
            self.assertIn(need, prompt)
        self.assertNotIn("for every remaining row", prompt)
        self.assertNotIn("Double-click ANALYZE.bat", prompt)
        self.assertNotIn("never type a file path,", prompt)
        ps1 = self.read("tools/supervisor.ps1")
        for need in ("model_preflight.py", "exit 3", "WriteReport", "REPORT READY", "TESTER_GONE_", "PAUSED_"):
            self.assertIn(need, ps1)
        self.assertLess(ps1.index("model_preflight.py"), ps1.index("starting QGIS, attempt"))

    def test_the_audit_fixes_are_wired_into_the_supervisor_and_the_package(self):
        # PLAN-109: the report waits for the last row's evidence (F2), paused time does not count toward the run limit (F3), the row limit grows with the card's prompts (F4),
        # the model check's printed marker stops the run even if the exit code is lost (F5), and a package with no program-checked rows ships no scripts for them (F13).
        ps1 = self.read("tools/supervisor.ps1")
        for need in ("ACTIVE_ROW.json", "$allDoneAt", "CountPause", "$MaxPausedMinutes", "--minutes-per-prompt $MinutesPerPrompt", '$said -match "MODEL CHECK FAILED"'):
            self.assertIn(need, ps1)
        names = self.z.namelist()
        for gone in ("RUN_HEADLESS.bat", "AUTOPILOT.bat", "tools/run_autopilot.py"):
            self.assertNotIn(f"{self.top}/{gone}", names)
        prompt = self.read("HAIKU_PROMPT.md")
        self.assertIn("do that row from its FIRST step", prompt)
        self.assertIn("PAUSED by the supervisor", prompt)


if __name__ == "__main__":
    unittest.main()
