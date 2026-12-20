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
        self.assertRegex(bat, r"-MaxMinutes 300 -StallMinutes 20 -RowMaxMinutes 50 -MaxStarts 8")
        names = self.z.namelist()
        self.assertFalse([n for n in names if n.endswith(("AGENT_RUN_ROWS.json", "RUN_HEADLESS.bat")) or "autopilot" in n.lower()])
        ps1 = self.read("tools/supervisor.ps1")
        for token in ("$MaxMinutes", "$StallMinutes", "$RowMaxMinutes", "$MaxStarts", "$GiveUpAfter", "AGENT_RUN_ROWS.json", "stall_check.py"):
            self.assertIn(token, ps1)
        self.assertTrue(re.search(r"param\(.*\$MaxStarts = 40(, \[int\]\$GiveUpAfter = 2)?\)", ps1))        # the default stays the old 40 for the full package

    def test_the_stall_check_and_the_reply_checks_ship_and_the_report_uses_them(self):
        names = self.z.namelist()
        for tool in ("stall_check.py", "reply_checks.py", "analyze_smoke_run.py"):
            self.assertIn(f"{self.top}/tools/{tool}", names)
        self.assertIn("import reply_checks", self.read("tools/analyze_smoke_run.py"))
        self.assertIn("Reply checks made by the program", self.read("README.txt"))
        self.assertIn("stall_check.py", self.read("tools/supervisor.ps1"))


if __name__ == "__main__":
    unittest.main()
