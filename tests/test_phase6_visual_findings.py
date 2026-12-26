"""Phase 6 of the 1.20.1 task list (PLAN-122): the visual findings that are not the panel rebuild. Offline."""
import ast
import glob
import os
import re
import sys
import unittest
from unittest.mock import patch

from cartogen_ai.core.ui import chat_formatting as cf
from cartogen_ai.infrastructure import deps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "src", "cartogen_ai", "core", "ui")

LIGHT = {"window": "#efefef", "base": "#ffffff", "alternate_base": "#f7f7f7", "text": "#000000", "window_text": "#000000",
         "highlight": "#308cc6", "highlighted_text": "#ffffff", "button": "#efefef", "button_text": "#000000", "muted_text": "#bebebe",
         "is_dark": False}
DARK = {"window": "#353535", "base": "#2a2a2a", "alternate_base": "#424242", "text": "#ffffff", "window_text": "#ffffff",
        "highlight": "#2a82da", "highlighted_text": "#000000", "button": "#353535", "button_text": "#ffffff", "muted_text": "#6a6a6a",
        "is_dark": True}


def _ui_sources():
    for path in sorted(glob.glob(os.path.join(UI, "*.py"))):
        with open(path, encoding="utf-8") as f:
            yield os.path.basename(path), f.read()


class TestV9NoPixelFontSizes(unittest.TestCase):
    """Pixel sizes ignore the screen's scaling, so text was tiny on a 150% Windows display. Every size in the panel is now in points."""

    def test_no_px_font_size_in_the_panel(self):
        for name, text in _ui_sources():
            self.assertNotRegex(text, r"font-size:\s*\d+(\.\d+)?px", name)


class TestV4TextContrast(unittest.TestCase):
    def test_the_contrast_formula_matches_known_values(self):
        self.assertAlmostEqual(cf.contrast_ratio("#000000", "#ffffff"), 21.0, places=1)
        self.assertAlmostEqual(cf.contrast_ratio("#777777", "#ffffff"), 4.48, places=2)

    def test_bubble_text_and_timestamps_pass_on_their_backgrounds_in_light_and_dark(self):
        for palette in (LIGHT, DARK):
            colours = cf.derive_bubble_colors(palette)
            for fg in (colours["text"], colours["subtle"]):
                for bg in (colours["user_bg"], colours["agent_bg"]):
                    self.assertGreaterEqual(cf.contrast_ratio(fg, bg), cf.MIN_TEXT_CONTRAST, (palette["is_dark"], fg, bg))

    def test_readable_on_moves_a_pale_colour_toward_the_text_colour_only_as_far_as_needed(self):
        moved = cf.readable_on("#bebebe", ["#ffffff"], "#000000")
        self.assertGreaterEqual(cf.contrast_ratio(moved, "#ffffff"), 4.5)
        self.assertLess(cf.contrast_ratio(moved, "#ffffff"), 6.0)
        self.assertEqual(cf.readable_on("#202020", ["#ffffff"], "#000000"), "#202020")

    def test_fixed_accent_colours_are_made_readable_on_a_dark_theme(self):
        for accent in ("#1c7a4d", "#a3255a"):
            shown = cf.readable_colour(accent, DARK)
            self.assertGreaterEqual(cf.contrast_ratio(shown, DARK["window"]), 4.5, accent)

    def test_muted_text_is_not_read_from_the_disabled_group(self):
        for name in ("theme.py", "theme_palette.py"):
            with open(os.path.join(UI, name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("PlaceholderText", text, name)


class TestV10RightToLeft(unittest.TestCase):
    def test_arabic_reads_right_to_left_and_english_left_to_right(self):
        self.assertEqual(cf.text_direction("ما هي الطبقات في المشروع؟"), "rtl")
        self.assertEqual(cf.text_direction("List the layers"), "ltr")
        self.assertEqual(cf.text_direction(""), "ltr")

    def test_mostly_arabic_with_a_latin_layer_name_stays_right_to_left(self):
        self.assertEqual(cf.text_direction("احسب المساحة لطبقة roads_2024"), "rtl")

    def test_the_message_body_carries_the_direction(self):
        with open(os.path.join(UI, "chat_tab_widget.py"), encoding="utf-8") as f:
            self.assertIn('dir="{direction}"', f.read())


class TestV5NoColourEmojiInThePanel(unittest.TestCase):
    """Colour emoji showed as empty boxes on Linux QGIS without an emoji font. Plain symbols with wide font coverage (check, cross, arrows)
    stay; pictographs go. The two regexes in chat_formatting that also accept old replies starting with an emoji are reading, not showing."""

    EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2705\u274C\uFE0F]|&#1[0-9]{5};")

    def test_no_colour_emoji_in_panel_strings(self):
        for name, text in _ui_sources():
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and self.EMOJI.search(node.value):
                    self.assertTrue(node.value.startswith("(?:"), f"{name}:{node.lineno}")


class TestV2InputHint(unittest.TestCase):
    def test_the_short_hint_fits_a_narrow_panel_and_the_box_can_grow(self):
        # Phase 7 (UI-06): the box moved to composer.py; it grows from 2 to 6 lines and the placeholder is short at every width.
        with open(os.path.join(UI, "composer.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("setFixedHeight(55)", text)
        self.assertIn("MIN_LINES = 2", text)
        self.assertIn("MAX_LINES = 6", text)
        self.assertIn('"Ask about your map…"', text)


class TestV1ProviderTooltip(unittest.TestCase):
    def test_model_key_per_provider(self):
        sys.modules.setdefault("cartogen_ai.core.ui.dock_widget", None)
        with open(os.path.join(UI, "dock_widget.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn('return f"cartogen_ai/{provider}_model"', text)
        self.assertNotIn("\U0001F500", text)
        from cartogen_ai.infrastructure import settings_keys
        for provider in ("openrouter", "gemini", "ollama", "openai", "claude", "cartogen"):
            self.assertEqual(getattr(settings_keys, f"SETTINGS_{provider.upper()}_MODEL"), f"cartogen_ai/{provider}_model")


class TestV6AccessibleNames(unittest.TestCase):
    def test_readable_name_prefers_text_then_tooltip_then_placeholder_then_object_name(self):
        from cartogen_ai.core.ui.accessibility import readable_name
        self.assertEqual(readable_name("&Send", "Send the message"), "Send")
        self.assertEqual(readable_name("", "Stop the reply. It ends the turn."), "Stop the reply")
        self.assertEqual(readable_name("", "", "Ask about your map..."), "Ask about your map")
        self.assertEqual(readable_name("", "", "", "mapButton"), "Map Button")
        self.assertEqual(readable_name("<b>Save</b>"), "Save")
        self.assertEqual(readable_name("Fish && chips"), "Fish & chips")

    def test_the_filter_is_installed_on_load_and_removed_on_unload(self):
        with open(os.path.join(ROOT, "plugin_main.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("installEventFilter(self._accessible_names)", text)
        self.assertIn("removeEventFilter(self._accessible_names)", text)


class TestV7PlatformSteps(unittest.TestCase):
    def test_windows_gets_the_osgeo4w_shell_and_others_a_terminal(self):
        self.assertIn("OSGeo4W Shell", deps.where_to_run("win32"))
        self.assertIn("Terminal", deps.where_to_run("darwin"))
        self.assertEqual(deps.where_to_run("linux"), "a terminal")

    def test_the_notice_is_short_names_the_platform_and_says_restart(self):
        missing = {"all_installed": False, "status": {}, "missing_packages": ["pypdf", "folium"], "install_command": ""}
        with patch.object(deps, "verify_dependencies", return_value=missing):
            linux = deps.get_dependency_warning_message("linux")
            windows = deps.get_dependency_warning_message("win32")
        self.assertNotIn("OSGeo4W", linux)
        self.assertIn("OSGeo4W Shell", windows)
        for msg in (linux, windows):
            self.assertNotIn("Plugin Reloader", msg)
            self.assertIn("restart QGIS", msg)
            self.assertIn("pypdf folium", msg)
            self.assertLessEqual(len([p for p in msg.split("\n\n") if p.strip()]), 3)

    def test_attachment_error_has_no_windows_only_step_off_windows(self):
        with open(os.path.join(UI, "attachments.py"), encoding="utf-8") as f:
            self.assertNotIn("Run in OSGeo4W Shell", f.read())


class TestR41SecurityDefaultsTable(unittest.TestCase):
    def test_the_table_in_security_md_matches_the_code(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        try:
            import security_defaults
        finally:
            sys.path.pop(0)
        table, problems = security_defaults.render(security_defaults.collect_defaults())
        self.assertEqual(problems, [])
        with open(security_defaults.SECURITY, encoding="utf-8") as f:
            self.assertIn(table, f.read())


if __name__ == "__main__":
    unittest.main()
