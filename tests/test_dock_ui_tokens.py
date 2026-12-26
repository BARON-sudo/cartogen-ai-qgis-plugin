"""Phase 7, stage 1 and 2 (dock UI spec; task list UI-01 to UI-07): the design tokens, the type scale, the icon set and the header's pure
logic. Offline; the widgets themselves are exercised in tests/test_dock_header_responsive_live.py and tests/test_dock_composer_live.py."""
import re
import unittest

from cartogen_ai.core.models import egress_gate
from cartogen_ai.core.ui import design_tokens as dt
from cartogen_ai.core.ui import dock_status as ds
from cartogen_ai.core.ui import icons

LIGHT_QGIS = {"window": "#efefef", "base": "#ffffff", "alt_base": "#f7f7f7", "text": "#000000", "highlight": "#308cc6",
              "highlighted_text": "#ffffff", "muted_text": "#7f7f7f", "mid": "#a0a0a0"}
DARK_QGIS = {"window": "#323232", "base": "#1e1e1e", "alt_base": "#2a2a2a", "text": "#e0e0e0", "highlight": "#2a82da",
             "highlighted_text": "#ffffff", "muted_text": "#808080", "mid": "#555555"}


class TestTokens(unittest.TestCase):
    def test_the_reference_values_meet_the_spec_contrast_table(self):
        for ref in (dt.LIGHT, dt.DARK):
            for fg in ("ink", "muted", "teal", "success", "warning_text", "danger"):
                for bg in ("surface", "panel"):
                    self.assertGreaterEqual(dt.contrast_ratio(ref[fg], ref[bg]), 4.5, (fg, bg, ref is dt.DARK))
            self.assertGreaterEqual(dt.contrast_ratio(ref["control_border"], ref["surface"]), 3.0)
            self.assertGreaterEqual(dt.contrast_ratio(ref["on_primary"], ref["primary_fill"]), 4.5)
            self.assertGreaterEqual(dt.contrast_ratio(ref["on_danger"], ref["danger_fill"]), 4.5)

    def test_the_dark_primary_button_gets_a_teal_edge_because_its_fill_is_weak_on_the_dark_surface(self):
        self.assertLess(dt.contrast_ratio(dt.DARK["primary_fill"], dt.DARK["surface"]), 3.0)
        self.assertGreaterEqual(dt.contrast_ratio(dt.DARK["primary_edge"], dt.DARK["surface"]), 3.0)
        self.assertEqual(dt.LIGHT["primary_edge"], "")

    def test_the_five_proposal_values_are_replaced(self):
        flat = {v.upper() for ref in (dt.LIGHT, dt.DARK) for k, v in ref.items() if k in ("control_border",)}
        self.assertNotIn("#AEBEC5", flat)
        self.assertNotIn("#8DA1A8", flat)
        self.assertEqual(dt.DARK["user_bubble_border"], "#43535C")

    def test_mode_follows_the_live_palette(self):
        self.assertFalse(dt.is_dark(LIGHT_QGIS))
        self.assertTrue(dt.is_dark(DARK_QGIS))
        self.assertFalse(dt.is_dark(None))

    def test_live_tokens_pass_on_the_live_surfaces_in_both_themes(self):
        for palette in (LIGHT_QGIS, DARK_QGIS, {"window": "#3c3f41", "base": "#2b2b2b", "text": "#a9b7c6", "mid": "#555555"}):
            tok, _adjusted = dt.tokens_for(palette)
            for fg in ("ink", "muted", "teal", "success", "warning_text", "danger"):
                for bg in (tok["surface"], tok["panel"]):
                    self.assertGreaterEqual(dt.contrast_ratio(tok[fg], bg), 4.5, (fg, bg, palette["window"]))
            for edge in ("control_border", "quiet"):
                self.assertGreaterEqual(dt.contrast_ratio(tok[edge], tok["surface"]), 3.0, edge)

    def test_a_colour_that_fails_on_a_live_surface_is_stepped_and_reported(self):
        odd = {"window": "#9a9a9a", "base": "#a5a5a5", "text": "#000000", "mid": "#777777"}
        tok, adjusted = dt.tokens_for(odd)
        self.assertTrue(adjusted)
        for name in adjusted:
            self.assertGreaterEqual(dt.contrast_ratio(tok[name], tok["surface"]), 3.0, name)

    def test_neutrals_follow_qgis_and_the_brand_stays_fixed(self):
        tok = dt.tokens(LIGHT_QGIS)
        self.assertEqual(tok["surface"], "#ffffff")
        self.assertEqual(tok["panel"], "#efefef")
        self.assertEqual(tok["primary_fill"], "#087E83")
        self.assertNotEqual(tok["muted"].lower(), LIGHT_QGIS["muted_text"], "muted text is not the palette's Disabled/placeholder grey")

    def test_no_palette_gives_the_light_reference(self):
        self.assertEqual(dt.tokens(None)["surface"], dt.LIGHT["surface"])


class TestTypeScale(unittest.TestCase):
    def test_sizes_are_points_relative_to_the_application_font(self):
        self.assertEqual(dt.point_size("body", 9), 9)
        self.assertEqual(dt.point_size("title", 9), 12)
        self.assertEqual(dt.point_size("welcome", 9), 15)
        self.assertEqual(dt.point_size("title", 12), 15, "a larger application font scales everything")

    def test_nothing_goes_under_8_points_and_arabic_not_under_9(self):
        for token in dt.TYPE_SCALE:
            self.assertGreaterEqual(dt.point_size(token, 7), 8, token)
            self.assertGreaterEqual(dt.point_size(token, 7, arabic=True), 9, token)
        self.assertEqual(dt.point_size("caption", 9), dt.point_size("small", 9), "the proposal's 10 px hint line is raised to small")

    def test_weights(self):
        self.assertEqual(dt.weight("title"), 700)
        self.assertEqual(dt.weight("card_title"), 600)
        self.assertEqual(dt.weight("body"), 400)


class TestBreakpoints(unittest.TestCase):
    def test_modes(self):
        self.assertEqual([dt.layout_mode(w) for w in (320, 359, 360, 479, 480, 799, 800, 1400)],
                         ["narrow", "narrow", "compact", "compact", "regular", "regular", "wide", "wide"])
        self.assertEqual(dt.MIN_DOCK_WIDTH, 320)


class TestIcons(unittest.TestCase):
    def test_every_icon_is_on_the_20_unit_grid_with_the_proposal_stroke(self):
        for name in icons.known_icons():
            svg = icons.icon_svg(name, "#123456")
            self.assertIn('viewBox="0 0 20 20"', svg, name)
            self.assertNotIn("{color}", svg)
            self.assertIn("#123456", svg, name)
            if 'stroke="' in svg:
                self.assertIn('stroke-width="1.7"', svg, name)
                self.assertIn('stroke-linecap="round"', svg, name)

    def test_the_spec_icon_set_is_complete(self):
        wanted = {"history", "gear", "chevron-down", "layers", "map", "chart", "print", "send", "attach", "tick", "stop", "clock", "shield",
                  "alert", "locate", "search", "more", "help", "error", "info", "open-file", "folder", "local", "cloud", "spinner", "close",
                  "chevron-end", "mark"}
        self.assertEqual(wanted - set(icons.known_icons()), set())

    def test_only_icons_with_a_direction_mirror_in_right_to_left(self):
        self.assertTrue(icons.should_mirror("send", True))
        self.assertTrue(icons.should_mirror("chevron-end", True))
        for name in ("tick", "alert", "map", "layers", "gear", "settings", "mark"):
            self.assertFalse(icons.should_mirror(name, True), name)
        self.assertFalse(icons.should_mirror("send", False))

    def test_the_old_settings_name_still_works(self):
        self.assertEqual(icons.icon_svg("settings", "#000000"), icons.icon_svg("gear", "#000000"))


class TestDataLocationStatus(unittest.TestCase):
    def test_the_status_table(self):
        rows = [
            (True, egress_gate.MODE_OFF, "Local only", "success"),
            (True, egress_gate.MODE_ENFORCE, "Local only", "success"),
            (False, egress_gate.MODE_ENFORCE, "Cloud · protected layers blocked", "neutral"),
            (False, egress_gate.MODE_WARN, "Cloud · asks before protected layers", "warning"),
            (False, egress_gate.MODE_OFF, "Cloud · no layer protection", "danger"),
            (False, "garbage", "Cloud · protected layers blocked", "neutral"),
        ]
        for local, mode, text, tone in rows:
            status = ds.data_location(local, mode)
            self.assertEqual((status["text"], status["tone"]), (text, tone), (local, mode))
            self.assertTrue(status["icon"] and status["description"])

    def test_the_status_reads_the_endpoint_the_way_the_gate_does(self):
        for url in ("http://localhost:11434/v1/chat/completions", "http://192.168.1.20:11434", "https://openrouter.ai/api/v1",
                    "http://localhost@evil.example/", None, ""):
            self.assertEqual(ds.status_for_endpoint(url, "warn")["key"] == "local", egress_gate.is_local_endpoint(url), url)

    def test_not_connected(self):
        self.assertEqual(ds.data_location(False, "warn", connected=False)["text"], "Not connected")
        self.assertFalse(ds.provider_connected("openrouter", has_key=False))
        self.assertTrue(ds.provider_connected("ollama", has_key=False))
        self.assertTrue(ds.provider_connected("codex_cli", has_key=False))
        self.assertFalse(ds.provider_connected("ollama", has_key=True, agent_ready=False))
        self.assertFalse(ds.provider_connected("", has_key=True))


class TestProviderChip(unittest.TestCase):
    def test_chip_text(self):
        self.assertEqual(ds.provider_chip_text("Ollama (Local)", "llama3.1"), "Ollama · llama3.1")
        self.assertEqual(ds.provider_chip_text("OpenRouter (Hosted)", ""), "OpenRouter")
        self.assertEqual(ds.provider_short_name("Claude / Anthropic (Hosted)"), "Claude / Anthropic")

    def test_tooltip_shows_host_only_never_a_path_or_query(self):
        tip = ds.chip_tooltip("OpenRouter (Hosted)", "auto", "https://openrouter.ai/api/v1?key=abc")
        self.assertEqual(tip, "OpenRouter · auto · openrouter.ai")
        self.assertEqual(ds.chip_tooltip("Ollama (Local)", "llama3.1", "http://localhost:11434/v1/chat/completions"),
                         "Ollama · llama3.1 · localhost:11434")

    def test_elide_middle(self):
        self.assertEqual(ds.elide_middle("abcdefghij", 5), "ab…ij")
        self.assertEqual(ds.elide_middle("abc", 5), "abc")
        self.assertEqual(len(ds.elide_middle("x" * 40, 9)), 9)


class TestRunButton(unittest.TestCase):
    def test_one_button_four_states(self):
        self.assertEqual(ds.run_button_state(True, False, False, True)[:3], ("send", True, "Send prompt"))
        self.assertEqual(ds.run_button_state(True, False, False, False)[:2], ("send", False))
        self.assertEqual(ds.run_button_state(True, False, False, True, ready=False)[:2], ("send", False))
        self.assertEqual(ds.run_button_state(False, True, False, True)[:3], ("stop", True, "Stop task"))
        self.assertEqual(ds.run_button_state(False, True, False, True)[3], "Stop after the current step")
        self.assertEqual(ds.run_button_state(False, False, True, True)[:2], ("stopping", False), "Stop cannot be pressed twice")
        self.assertEqual(ds.run_button_state(False, False, False, True)[:2], ("send", False))


class TestNoEmojiInTheNewChrome(unittest.TestCase):
    def test_the_header_composer_and_status_strings_hold_no_emoji(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent / "src" / "cartogen_ai" / "core" / "ui"
        emoji = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")
        for name in ("dock_header.py", "composer.py", "dock_status.py", "design_tokens.py", "icons.py", "dock_actions.py"):
            self.assertIsNone(emoji.search((root / name).read_text(encoding="utf-8")), name)


if __name__ == "__main__":
    unittest.main()
