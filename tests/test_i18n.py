"""Translation loading and the .ts catalogue (audit 2026-12-18)."""
import importlib.util
import os
import pathlib
import unittest

from cartogen_ai.core import i18n

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestLocaleChoice(unittest.TestCase):
    def test_the_override_wins_only_when_it_is_on(self):
        self.assertEqual(i18n.locale_to_use(True, "fr_FR", "de_DE"), "fr_FR")
        self.assertEqual(i18n.locale_to_use(False, "fr_FR", "de_DE"), "de_DE")

    def test_nothing_known_is_empty(self):
        self.assertEqual(i18n.locale_to_use(True, None, None), "")


class TestCandidates(unittest.TestCase):
    def test_full_locale_then_language(self):
        self.assertEqual(i18n.candidates("/p", "de_DE"), [os.path.join("/p", "i18n", "cartogen_ai_de_DE.qm"), os.path.join("/p", "i18n", "cartogen_ai_de.qm")])

    def test_language_only(self):
        self.assertEqual(i18n.candidates("/p", "ar"), [os.path.join("/p", "i18n", "cartogen_ai_ar.qm")])

    def test_c_and_empty_locales_load_nothing(self):
        self.assertEqual(i18n.candidates("/p", ""), [])
        self.assertEqual(i18n.candidates("/p", "C"), [])

    def test_a_missing_file_is_never_returned(self):
        self.assertIsNone(i18n.first_existing(["/nope/a.qm", "/nope/b.qm"]))
        self.assertEqual(i18n.first_existing(["/nope/a.qm", "/yes/b.qm"], exists=lambda p: p.startswith("/yes")), "/yes/b.qm")


class TestCatalogue(unittest.TestCase):
    def _tool(self):
        spec = importlib.util.spec_from_file_location("make_ts", ROOT / "tools" / "make_ts.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_ts_file_matches_the_code(self):
        self.assertEqual(self._tool().main(["--check"]), 0, "run python tools/make_ts.py")

    def test_dialogs_mark_their_widget_text(self):
        found = self._tool().collect()
        self.assertIn("Cartogen AI: allow this change?", found["CartogenAI"])
        self.assertIn("Welcome to Cartogen AI", found["OnboardingDialog"])

    def test_the_loader_uses_the_shared_helper_and_no_bare_language_file(self):
        text = (ROOT / "plugin_main.py").read_text(encoding="utf-8")
        self.assertIn("i18n.candidates", text)
        self.assertNotIn('f"{locale}.qm"', text)


if __name__ == "__main__":
    unittest.main()
