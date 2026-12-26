from typing import ClassVar
import unittest
from cartogen_ai.core.ui import chat_formatting as cf
from cartogen_ai.core.ui.chat_formatting import (
    render_markdown, _relative_time, _clock_time, _blend_hex, derive_bubble_colors,
    escape_plain_text, now_iso, friendly_tool_name, render_tool_step_html,
    render_tool_steps_toggle_html, render_tool_steps_failure_details_html,
    build_dock_stylesheet, format_send_error, _brand_accent, BRAND_TEAL, BRAND_ACCENT_BLEND_T,
    _linkify_output_paths,
)


class TestFormatSendError(unittest.TestCase):
    """Regression coverage for the UX audit (2026-08-31) finding that every
    send error reached the user as raw exception text with no indication of
    what to do about it."""

    def test_401_gets_auth_hint(self):
        msg = format_send_error("401 Client Error: Unauthorized for url: https://openrouter.ai/api/v1/chat/completions")
        self.assertIn("authentication problem", msg)
        self.assertIn("Settings", msg)

    def test_429_gets_rate_limit_hint(self):
        msg = format_send_error("429 Too Many Requests")
        self.assertIn("Rate limited", msg)

    def test_connection_error_gets_network_hint(self):
        msg = format_send_error("ConnectionError: Failed to establish a new connection: [Errno 111] Connection refused")
        self.assertIn("Couldn't reach the provider", msg)

    def test_unclassified_error_falls_back_to_raw_text(self):
        msg = format_send_error("some never-seen-before provider error")
        self.assertIn("**Error:**", msg)
        self.assertIn("some never-seen-before provider error", msg)

    def test_original_detail_is_never_hidden_even_when_classified(self):
        # Classification is a hint layered on top, never a replacement --
        # the raw detail must always still be present for debugging.
        raw = "401 Client Error: Unauthorized for url: https://example.test/v1"
        msg = format_send_error(raw)
        self.assertIn(raw, msg)

    def test_empty_error_does_not_crash(self):
        msg = format_send_error("")
        self.assertIsInstance(msg, str)
        self.assertIn("no error detail", msg)


class TestRenderMarkdown(unittest.TestCase):
    def test_headers(self):
        self.assertIn('font-size:11pt', render_markdown("# Title"))
        self.assertIn('font-size:10pt', render_markdown("### Sub"))

    def test_bold_and_strikethrough(self):
        html = render_markdown("**bold** and ~~gone~~")
        self.assertIn("<b>bold</b>", html)
        self.assertIn("<s>gone</s>", html)

    def test_inline_code_and_fenced_block(self):
        html = render_markdown("use `x = 1` then:\n```python\ny = 2\n```")
        self.assertIn("<code", html)
        self.assertIn("<pre", html)
        self.assertIn("y = 2", html)

    def test_gfm_table(self):
        html = render_markdown("| Name | Count |\n|---|---|\n| A | 1 |\n| B | 2 |")
        self.assertIn("<table", html)
        self.assertIn("<th", html)
        self.assertIn(">Name<", html)
        self.assertIn(">A<", html)
        self.assertIn(">2<", html)

    def test_non_table_pipe_text_not_mistaken_for_table(self):
        # A single line with pipes but no valid separator row must NOT be
        # rendered as a table.
        html = render_markdown("value | other value")
        self.assertNotIn("<table", html)

    def test_blockquote_groups_consecutive_lines(self):
        html = render_markdown("> first line\n> second line")
        self.assertEqual(html.count("<div style=\"border-left"), 1)
        self.assertIn("first line", html)
        self.assertIn("second line", html)

    def test_nested_bullets_indent_further_than_top_level(self):
        html = render_markdown("- top\n  - nested")
        lines = html.split("<br>")
        top_line = next(line for line in lines if "top" in line)
        nested_line = next(line for line in lines if "nested" in line)
        self.assertGreater(nested_line.count("&nbsp;"), top_line.count("&nbsp;"))

    def test_numbered_list(self):
        html = render_markdown("1. first\n2. second")
        self.assertIn("1. first", html)
        self.assertIn("2. second", html)

    def test_link(self):
        html = render_markdown("[QGIS](https://qgis.org)")
        self.assertIn('<a href="https://qgis.org">QGIS</a>', html)

    def test_html_special_characters_are_escaped_outside_code(self):
        html = render_markdown("value < 5 & > 10")
        self.assertIn("&lt;", html)
        self.assertIn("&amp;", html)
        self.assertIn("&gt;", html)

    def test_default_colors_used_when_none_supplied(self):
        # Locks in the pre-existing static fallback (matches derive_bubble_colors'
        # own no-palette fallback) so a bare render_markdown(text) call -- as used
        # by any caller that hasn't been updated to pass live theme colors -- still
        # renders deterministically: the code chip background is derived from that
        # fallback's agent_bg/text (via _blend_hex), and the text color matches
        # the fallback's "text" entry exactly.
        html = render_markdown("`x = 1`")
        expected_bg = _blend_hex("#eef0f2", "#1c1c1c", 0.15)
        self.assertIn(f"background-color: {expected_bg}", html)
        self.assertIn("color: #1c1c1c", html)

    def test_dark_theme_colors_flow_into_code_and_table_and_blockquote(self):
        # Regression test for a real bug: code blocks, inline code, table
        # borders/text, <hr>, and blockquotes were hardcoded to fixed
        # light-theme colors regardless of the live QGIS theme, making code
        # blocks in particular unreadable in a dark theme (light-grey
        # background, no matching foreground color). render_markdown must
        # follow the same colors dict derive_bubble_colors() produces.
        dark_colors = {
            "user_bg": "#2a2a2a", "agent_bg": "#333333", "text": "#e0e0e0",
            "subtle": "#a0a0a0", "border": "#555555",
        }
        inline_html = render_markdown("use `x = 1` here", dark_colors)
        self.assertIn("#e0e0e0", inline_html)  # code text is readable against a dark bubble
        self.assertNotIn("#e8e8e8", inline_html)  # the old fixed light-grey chip is gone

        block_html = render_markdown("```python\ny = 2\n```", dark_colors)
        self.assertIn("#e0e0e0", block_html)
        self.assertNotIn("#e8e8e8", block_html)

        table_html = render_markdown("| A | B |\n|---|---|\n| 1 | 2 |", dark_colors)
        self.assertIn("#555555", table_html)
        self.assertIn("#e0e0e0", table_html)

        quote_html = render_markdown("> quoted", dark_colors)
        self.assertIn("#a0a0a0", quote_html)  # subtle/muted color, not the old fixed #666
        self.assertNotIn("color:#666", quote_html)

        hr_html = render_markdown("---", dark_colors)
        self.assertIn("#555555", hr_html)


class TestModelBreaksAndComparisonSpans(unittest.TestCase):
    """1.18.2 hand test A4/B6: a literal '<br>' in a facility list and raw '$' around '< 0.2' in class text."""

    def test_model_written_br_stays_a_break_but_other_tags_stay_escaped(self):
        out = render_markdown("Hospital A<br>Hospital B<br/>C <b>x</b>")
        self.assertIn("Hospital A<br>Hospital B<br>C", out)
        self.assertNotIn("&lt;br", out)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", out)

    def test_a_model_written_nbsp_is_a_space_not_literal_text(self):
        out = render_markdown("Events&nbsp;in&nbsp;Yemen &amp; more")
        self.assertIn("Events in Yemen", out)
        self.assertNotIn("nbsp", out)

    def test_br_inside_a_table_cell(self):
        out = render_markdown("| a | b |\n|---|---|\n| x<br>y | z |")
        self.assertIn("x<br>y</td>", out)

    def test_comparison_only_dollar_spans_lose_their_dollars(self):
        self.assertEqual(cf.simplify_latex("score $< 0.2$ and $>=$"), "score < 0.2 and >=")
        self.assertEqual(cf.simplify_latex("$>= 80%$"), ">= 80%")

    def test_prices_are_left_alone(self):
        self.assertEqual(cf.simplify_latex("between $5 and $10"), "between $5 and $10")
        self.assertEqual(cf.simplify_latex("$5 < $10"), "$5 < $10")


class TestLinkifyOutputPaths(unittest.TestCase):
    """Phase 4 (2026-09-19): a tool's output_path was previously shown in chat as a raw,
    unclickable string ('Created report at: C:\\Users\\x\\report.pdf') -- linkified into a
    file:// link instead, opened via the same QDesktopServices path chat_tab_widget.py
    already uses for http(s) markdown links (setOpenExternalLinks(True))."""

    def test_pdf_path_becomes_a_file_link(self):
        text = r"Created report at: C:\Users\alaa\Documents\situation_map.pdf"
        result = _linkify_output_paths(text)
        self.assertIn('href="file:///C:/Users/alaa/Documents/situation_map.pdf"', result)
        self.assertIn("situation_map.pdf", result)

    def test_forward_slash_windows_path_also_matches(self):
        text = "Saved to C:/tmp/output/dashboard.html"
        result = _linkify_output_paths(text)
        self.assertIn('href="file:///C:/tmp/output/dashboard.html"', result)

    def test_only_filename_shown_as_link_text_not_full_path(self):
        text = r"C:\Users\alaa\Documents\deep\nested\path\chart.png"
        result = _linkify_output_paths(text)
        self.assertIn(">chart.png</a>", result)
        # The full path only appears in the href, not duplicated as visible text.
        self.assertEqual(result.count("chart.png"), 2)  # once in href, once as link text

    def test_unrecognized_extension_is_not_linkified(self):
        text = r"See C:\Users\alaa\notes.txt for details"
        result = _linkify_output_paths(text)
        self.assertNotIn("<a href", result)

    def test_unix_style_path_is_not_linkified(self):
        # Deliberately out of scope -- see _linkify_output_paths' own docstring for why
        # (false-positive risk from ordinary prose/URL path fragments).
        text = "See /etc/config/report.pdf for details"
        result = _linkify_output_paths(text)
        self.assertNotIn("<a href", result)

    def test_multiple_paths_in_one_message_all_linkified(self):
        text = r"Exported C:\a\one.csv and C:\b\two.xlsx"
        result = _linkify_output_paths(text)
        self.assertEqual(result.count("<a href"), 2)

    def test_no_path_present_returns_text_unchanged(self):
        text = "Nothing to link here."
        self.assertEqual(_linkify_output_paths(text), text)

    def test_integrates_with_render_markdown(self):
        text = r"Done -- saved to C:\out\map.png"
        html = render_markdown(text)
        self.assertIn('href="file:///C:/out/map.png"', html)


class TestRelativeTime(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(_relative_time(""), "")
        self.assertEqual(_relative_time(None), "")

    def test_unparseable_input_degrades_gracefully(self):
        self.assertEqual(_relative_time("not-a-date"), "")

    def test_just_now(self):
        self.assertEqual(_relative_time(now_iso()), "just now")

    def test_clock_time_is_a_fixed_label_not_just_now(self):
        # rc11 smoke test F25: every bubble kept saying "just now".
        import datetime
        now = datetime.datetime.now()
        self.assertEqual(_clock_time(now.isoformat()), now.strftime("%H:%M"))
        old = now - datetime.timedelta(days=2)
        self.assertEqual(_clock_time(old.isoformat()), old.strftime("%b %d, %H:%M"))
        self.assertEqual(_clock_time(""), "")
        self.assertEqual(_clock_time("not-a-date"), "")


class TestBlendHex(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(_blend_hex("#000000", "#ffffff", 0.0), "#000000")
        self.assertEqual(_blend_hex("#000000", "#ffffff", 1.0), "#ffffff")

    def test_midpoint(self):
        self.assertEqual(_blend_hex("#000000", "#ffffff", 0.5), "#808080")


class TestDeriveBubbleColors(unittest.TestCase):
    def test_no_palette_returns_static_fallback(self):
        colors = derive_bubble_colors(None)
        self.assertEqual(colors["user_bg"], "#dce8f7")
        self.assertIn("agent_bg", colors)
        self.assertIn("accent", colors)  # the fallback dict has it too, not just the live-palette path

    def test_uses_theme_values_when_given(self):
        palette = {
            "window": "#202020", "alt_base": "#282828", "text": "#e0e0e0",
            "highlight": "#3daee9", "muted_text": "#909090", "mid": "#404040",
        }
        colors = derive_bubble_colors(palette)
        self.assertEqual(colors["agent_bg"], "#282828")
        self.assertEqual(colors["text"], "#e0e0e0")
        # V4 (PLAN-122): #909090 measures under 4.5:1 on the dark bubbles, so it is moved toward the theme's text colour until it passes.
        from cartogen_ai.core.ui.chat_formatting import contrast_ratio
        for bg in (colors["agent_bg"], colors["user_bg"], palette["window"]):
            self.assertGreaterEqual(contrast_ratio(colors["subtle"], bg), 4.5)
        self.assertNotEqual(colors["subtle"], palette["text"])
        # user_bg should be a blend of window and highlight, not either raw value
        self.assertNotIn(colors["user_bg"], (palette["window"], palette["highlight"]))

    def test_accent_is_the_brand_blended_highlight_not_the_raw_one(self):
        # UI real-session-feedback fixes (2026-09-12): "accent" is exposed for the chat
        # bubble's left-accent stripe -- must be the same brand-blended value user_bg's own
        # blend uses, not the raw QGIS highlight color.
        palette = {"window": "#f0f0f0", "highlight": "#3daee9"}
        colors = derive_bubble_colors(palette)
        self.assertEqual(colors["accent"], _brand_accent(palette["highlight"]))
        self.assertNotEqual(colors["accent"], palette["highlight"])

    def test_danger_is_theme_aware_not_a_flat_magenta(self):
        # Broadsheet redesign (2026-09-16): "danger" must still visibly adapt across QGIS
        # themes, same guarantee _brand_accent already gives "accent" -- a flat, theme-blind
        # magenta would clash on an unexpected QGIS theme the same way a hardcoded brand
        # color always risked before _brand_accent existed.
        from cartogen_ai.core.ui.chat_formatting import _brand_danger, BRAND_MAGENTA
        light = derive_bubble_colors({"window": "#f0f0f0", "highlight": "#3daee9"})
        dark = derive_bubble_colors({"window": "#202020", "highlight": "#3daee9"})
        self.assertEqual(light["danger"], _brand_danger("#3daee9"))
        self.assertNotEqual(light["danger"], BRAND_MAGENTA)
        # Same highlight, different window -> danger_bg (blended from window) must differ,
        # while the ink color "danger" itself (blended from highlight only) stays the same.
        self.assertEqual(light["danger"], dark["danger"])
        self.assertNotEqual(light["danger_bg"], dark["danger_bg"])

    def test_no_palette_fallback_still_has_danger_tokens(self):
        colors = derive_bubble_colors(None)
        self.assertIn("danger", colors)
        self.assertIn("danger_bg", colors)


class TestEscapePlainText(unittest.TestCase):
    def test_escapes_html_and_preserves_newlines_as_br(self):
        result = escape_plain_text("a < b\nsecond line")
        self.assertIn("&lt;", result)
        self.assertIn("<br>", result)
        self.assertNotIn("\n", result)


class TestFriendlyToolName(unittest.TestCase):
    def test_converts_snake_case_to_capitalized_phrase(self):
        self.assertEqual(friendly_tool_name("apply_graduated_style"), "Apply graduated style")
        self.assertEqual(friendly_tool_name("get_layers"), "Get layers")

    def test_single_word_capitalized(self):
        self.assertEqual(friendly_tool_name("buffer"), "Buffer")

    def test_empty_name_has_a_fallback(self):
        self.assertEqual(friendly_tool_name(""), "tool")
        self.assertEqual(friendly_tool_name(None), "tool")


class TestRenderToolStepHtml(unittest.TestCase):
    _colors: ClassVar = {"subtle": "#888888", "text": "#222222"}

    def test_running_status_shows_using_label(self):
        html = render_tool_step_html("apply_graduated_style", "running", None, self._colors)
        self.assertIn("Using Apply graduated style", html)
        self.assertIn("#888888", html)

    def test_done_status_shows_used_label(self):
        html = render_tool_step_html("get_layers", "done", None, self._colors)
        self.assertIn("Used Get layers", html)

    def test_failed_status_includes_error_text(self):
        html = render_tool_step_html("buffer_analysis", "failed", "Layer not found", self._colors)
        self.assertIn("Failed: Buffer analysis", html)
        self.assertIn("Layer not found", html)
        self.assertIn("#222222", html)  # uses the "text" color key, not "subtle", for visibility

    def test_error_text_is_html_escaped(self):
        html = render_tool_step_html("buffer_analysis", "failed", "<script>evil</script>", self._colors)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_no_error_text_appended_when_error_is_none(self):
        html = render_tool_step_html("buffer_analysis", "failed", None, self._colors)
        self.assertIn("Failed: Buffer analysis", html)
        self.assertNotIn("&mdash;", html)

    def test_unknown_status_falls_back_to_running_style(self):
        html = render_tool_step_html("get_layers", "bogus_status", None, self._colors)
        self.assertIn("Using Get layers", html)


class TestRenderToolStepsToggleHtml(unittest.TestCase):
    """Real user feedback 2026-09-12 ("too much visual space/raw detail/noise" for a
    multi-tool-call turn) -- one compact toggleable summary line replacing the old
    one-line-per-event approach. See chat_tab_widget._flush_tool_steps_summary/
    _on_step_anchor_clicked for how the toggle actually gets wired up live."""
    _colors: ClassVar = {"subtle": "#888888", "text": "#222222"}

    def test_collapsed_shows_count_and_comma_joined_friendly_names(self):
        steps = [
            {"name": "apply_graduated_style", "status": "done", "error": None},
            {"name": "get_layers", "status": "done", "error": None},
        ]
        html = render_tool_steps_toggle_html(steps, 1, self._colors, expanded=False)
        self.assertIn("2 tool calls", html)
        self.assertIn("Apply graduated style, Get layers", html)
        self.assertIn('href="cartogen://steps/1"', html)
        self.assertIn("Details", html)

    def test_singular_wording_for_one_step(self):
        steps = [{"name": "get_layers", "status": "done", "error": None}]
        html = render_tool_steps_toggle_html(steps, 2, self._colors, expanded=False)
        self.assertIn("1 tool call ", html)
        self.assertNotIn("1 tool calls", html)

    def test_collapsed_never_includes_raw_error_text(self):
        steps = [{"name": "buffer_analysis", "status": "failed", "error": "Layer not found"}]
        html = render_tool_steps_toggle_html(steps, 3, self._colors, expanded=False)
        self.assertNotIn("Layer not found", html)

    def test_expanded_lists_each_step_with_status_icon_no_raw_error(self):
        steps = [
            {"name": "apply_graduated_style", "status": "done", "error": None},
            {"name": "buffer_analysis", "status": "failed", "error": "Layer not found"},
        ]
        html = render_tool_steps_toggle_html(steps, 4, self._colors, expanded=True)
        self.assertIn("Apply graduated style", html)
        self.assertIn("Buffer analysis", html)
        self.assertIn("Hide details", html)
        self.assertNotIn("Layer not found", html)  # still never here -- see failure-details test below

    def test_different_block_ids_produce_independent_hrefs(self):
        steps = [{"name": "get_layers", "status": "done", "error": None}]
        html_a = render_tool_steps_toggle_html(steps, 7, self._colors, expanded=False)
        html_b = render_tool_steps_toggle_html(steps, 8, self._colors, expanded=False)
        self.assertIn('href="cartogen://steps/7"', html_a)
        self.assertIn('href="cartogen://steps/8"', html_b)


class TestRenderToolStepsFailureDetailsHtml(unittest.TestCase):
    """Failures are always shown regardless of the toggle above's collapsed/expanded state --
    never gated behind a click, matching this codebase's no-silent-failures posture elsewhere."""
    _colors: ClassVar = {"subtle": "#888888", "text": "#222222"}

    def test_no_failed_steps_returns_empty_string(self):
        steps = [{"name": "get_layers", "status": "done", "error": None}]
        self.assertEqual(render_tool_steps_failure_details_html(steps, self._colors), "")

    def test_failed_step_error_text_is_present_and_escaped(self):
        steps = [{"name": "buffer_analysis", "status": "failed", "error": "<script>evil</script>"}]
        html = render_tool_steps_failure_details_html(steps, self._colors)
        self.assertIn("Failed: Buffer analysis", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)

    def test_only_failed_steps_are_rendered_not_done_ones(self):
        steps = [
            {"name": "get_layers", "status": "done", "error": None},
            {"name": "buffer_analysis", "status": "failed", "error": "boom"},
        ]
        html = render_tool_steps_failure_details_html(steps, self._colors)
        self.assertIn("Buffer analysis", html)
        self.assertNotIn("Get layers", html)


class TestBrandAccent(unittest.TestCase):
    """UI/chat redesign workstream (2026-09-12): the one place this module's colors pick up
    Cartogen brand identity -- blending QGIS's own live accent color toward the brand teal,
    deliberately never replacing it outright, so the result still varies across QGIS themes
    instead of becoming one fixed color that could clash with an unexpected theme."""

    def test_blends_toward_brand_teal_not_replacing_it(self):
        result = _brand_accent("#3daee9")
        self.assertNotEqual(result, "#3daee9")  # actually blended, not a no-op
        self.assertNotEqual(result, BRAND_TEAL)  # blended, not fully replaced

    def test_matches_blend_hex_at_the_documented_ratio(self):
        highlight = "#3daee9"
        self.assertEqual(_brand_accent(highlight), _blend_hex(highlight, BRAND_TEAL, BRAND_ACCENT_BLEND_T))

    def test_is_deterministic(self):
        self.assertEqual(_brand_accent("#3daee9"), _brand_accent("#3daee9"))

    def test_different_qgis_themes_still_produce_different_accents(self):
        # The whole point of blending rather than replacing: two different QGIS highlight
        # colors must still produce two different brand-blended results, not collapse to one
        # fixed brand color regardless of theme.
        light_theme_accent = _brand_accent("#3daee9")
        dark_theme_accent = _brand_accent("#8ab4f8")
        self.assertNotEqual(light_theme_accent, dark_theme_accent)


class TestDeriveBubbleColorsBrandAccent(unittest.TestCase):
    def test_user_bg_reflects_brand_blended_highlight(self):
        window = "#f0f0f0"
        raw_highlight = "#3daee9"
        colors = derive_bubble_colors({"window": window, "highlight": raw_highlight})
        # user_bg is window blended 22% toward the BRAND-blended highlight, not the raw one --
        # confirm it differs from what the old (pre-brand-accent) blend would have produced.
        old_behavior_bg = _blend_hex(window, raw_highlight, 0.22)
        self.assertNotEqual(colors["user_bg"], old_behavior_bg)
        expected_bg = _blend_hex(window, _brand_accent(raw_highlight), 0.22)
        self.assertEqual(colors["user_bg"], expected_bg)


class TestRenderSafetyGateHtml(unittest.TestCase):
    """Broadsheet redesign Phase 2 -- the inline destructive-action confirmation card
    (mockup state 1f) that replaces the model's own plain-text safety-gate prose as the
    actual actionable UI element."""

    def setUp(self):
        from cartogen_ai.core.ui.chat_formatting import render_safety_gate_html
        self.render = render_safety_gate_html
        self.colors = derive_bubble_colors(None)
        self.task = {
            "id": "4",
            "rationale": "Maps categorical alert_level to a numeric severity scale.",
            "code_snippet": "CASE WHEN alert_level = 'Red' THEN 3 ELSE 0 END",
            "pending_tool": "field_calculator",
            "pending_args": {"layer_name": "GDACS Disaster Alerts - Yemen", "new_field": "severity"},
        }

    def test_confirm_and_cancel_links_carry_the_task_id(self):
        html = self.render(self.task, self.colors)
        self.assertIn('href="cartogen://confirm/4"', html)
        self.assertIn('href="cartogen://cancel/4"', html)

    def test_layer_and_field_summary_are_shown(self):
        html = self.render(self.task, self.colors)
        self.assertIn("GDACS Disaster Alerts - Yemen", html)
        self.assertIn("severity", html)

    def test_rationale_and_code_snippet_are_shown_and_escaped(self):
        task = dict(self.task)
        task["rationale"] = "Mutates <the> table"
        html = self.render(task, self.colors)
        self.assertIn("&lt;the&gt;", html)
        self.assertNotIn("<the>", html)
        self.assertIn("CASE WHEN", html)

    def test_missing_pending_args_does_not_raise(self):
        task = {"id": "1", "rationale": "", "code_snippet": ""}
        html = self.render(task, self.colors)
        self.assertIn('href="cartogen://confirm/1"', html)

    def test_uses_the_danger_token_not_a_hardcoded_color(self):
        colors = dict(self.colors)
        colors["danger"] = "#123456"
        html = self.render(self.task, colors)
        self.assertIn("#123456", html)


class TestBuildDockStylesheet(unittest.TestCase):
    def test_combo_boxes_keep_their_drop_down_arrow(self):
        """A QComboBox::drop-down rule with no ::down-arrow image makes Qt stop drawing the arrow (owner, rc3 screenshot 2026-11-24:
        the CLI model boxes looked like text fields and 'only automatic' could be chosen)."""
        self.assertNotIn("QComboBox::drop-down {", build_dock_stylesheet(None))

    def test_falls_back_to_defaults_when_no_palette(self):
        qss = build_dock_stylesheet(None)
        self.assertIn("QPushButton", qss)
        # The default highlight fallback (#3daee9) is now blended toward the Cartogen brand
        # teal (_brand_accent, UI/chat redesign workstream, 2026-09-12) rather than appearing
        # bare -- #329cbd is that blend's exact, deterministic output.
        self.assertIn("#329cbd", qss)

    def test_uses_given_palette_colors(self):
        qss = build_dock_stylesheet({
            "window": "#2b2b2b", "base": "#1e1e1e", "alt_base": "#333333",
            "text": "#e0e0e0", "muted_text": "#909090", "mid": "#555555",
            "highlight": "#3daee9", "highlighted_text": "#ffffff",
        })
        self.assertIn("#2b2b2b", qss)
        self.assertIn("#e0e0e0", qss)

    def test_defines_expected_object_name_variants(self):
        qss = build_dock_stylesheet(None)
        for object_name in ("secondaryButton", "dangerButton", "successButton", "chipButton"):
            self.assertIn(f"#{object_name}", qss)

    def test_is_deterministic_for_the_same_input(self):
        palette = {"window": "#ffffff", "highlight": "#123456"}
        self.assertEqual(build_dock_stylesheet(palette), build_dock_stylesheet(palette))

    def test_success_and_danger_buttons_have_a_distinct_disabled_state(self):
        # 2026-09-16 Activity-tab audit finding: successButton (the "Confirm and Apply
        # Edit" button) had no #successButton:disabled QSS rule -- only the generic
        # QPushButton:disabled one existed, and an ID-selector rule with no :disabled
        # variant beats a bare-type-selector :disabled rule on specificity, so the button
        # rendered visually identical (solid, active-looking) whether it was actually
        # enabled or not. Confirmed live in a real screenshot before this fix.
        qss = build_dock_stylesheet(None)
        self.assertIn("#successButton:disabled", qss)
        self.assertIn("#dangerButton:disabled", qss)

    def test_success_button_uses_the_danger_magenta_not_green(self):
        # Broadsheet redesign, 2026-09-16: successButton IS the destructive-edit confirm
        # button, not a generic "success" -- it must take the same danger token
        # dangerButton uses, not the old hardcoded #2e7d32 green.
        qss = build_dock_stylesheet({"window": "#f0f0f0", "highlight": "#3daee9"})
        self.assertNotIn("#2e7d32", qss)
        self.assertNotIn("#c0392b", qss)


if __name__ == "__main__":
    unittest.main()


class TestSimplifyLatex(unittest.TestCase):
    """rc7 smoke test F15: literal $\\le$ / $\\times$ / $\\text{km}^2$ in the chat."""

    def setUp(self):
        from cartogen_ai.core.ui.chat_formatting import simplify_latex
        self.f = simplify_latex

    def test_the_observed_fragments(self):
        self.assertEqual(self.f(r"area $\le$ 3,000 $\text{km}^2$"), "area ≤ 3,000 km²")
        self.assertEqual(self.f(r"3 $\times$ 4"), "3 \u00d7 4")

    def test_powers_and_percent(self):
        self.assertEqual(self.f(r"$10^3$ and $10^{-2}$"), "10³ and 10⁻²")
        self.assertEqual(self.f(r"$\approx 5\%$"), "≈ 5%")

    def test_degree_written_as_a_superscript_circ(self):
        # rc11 smoke test F15: the Sana'a reply showed this span raw (a stray caret was left after \\circ became a degree sign).
        self.assertEqual(self.f(r"(approx. $15.35^\circ\,\text{N},\,44.21^\circ\,\text{E}$)"),
                         "(approx. 15.35° N, 44.21° E)")
        self.assertEqual(self.f(r"$30^{\circ}$"), "30°")

    def test_dollar_amounts_are_not_math(self):
        self.assertEqual(self.f("costs $5 and $10 each"), "costs $5 and $10 each")

    def test_an_unconvertible_formula_is_left_untouched(self):
        raw = r"see $\frac{a}{b}$ here"
        self.assertEqual(self.f(raw), raw)

    def test_plain_text_and_none(self):
        self.assertEqual(self.f("no math"), "no math")
        self.assertIsNone(self.f(None))

    def test_render_markdown_uses_it_but_not_inside_code(self):
        from cartogen_ai.core.ui.chat_formatting import render_markdown
        html = render_markdown("size $\\le$ 5\n\n```\nx = '$\\le$'\n```")
        self.assertIn("≤ 5", html)
        self.assertIn("$\\le$", html)             # the code block keeps its literal text


class TestActionChipWithParenthesesInLayerName(unittest.TestCase):
    """rc7 smoke test F15: a stray ')' after '📁 Export Reachable Facilities to CSV' -- the layer name in the link
    target ('Health Facilities (OSM, Yemen)') contains parentheses, which ended the link one character early."""

    def test_the_closing_paren_is_part_of_the_link_not_stray_text(self):
        from cartogen_ai.core.ui.chat_formatting import render_markdown
        md = "- [📁 Export to CSV](cartogen://export/Health Facilities (OSM, Yemen))"
        html = render_markdown(md)
        self.assertIn("Export to CSV</a>", html)
        self.assertNotIn("</a>)", html)           # no ')' left dangling after the chip
        self.assertIn("Health%20Facilities%20%28OSM%2C%20Yemen%29", html)

    def test_a_plain_name_still_works(self):
        from cartogen_ai.core.ui.chat_formatting import render_markdown
        html = render_markdown("[📁 Export](cartogen://export/Roads)")
        self.assertIn('href="cartogen://export/Roads"', html)


class TestSummarizeToolResult(unittest.TestCase):
    """rc11 smoke test (#124): the confirmed result was shown as a raw Python dict."""

    def setUp(self):
        from cartogen_ai.core.ui.chat_formatting import summarize_tool_result
        self.f = summarize_tool_result

    def test_an_error_is_plain_text(self):
        self.assertEqual(self.f({"error": "boom"}), "failed: boom")

    def test_a_success_lists_the_useful_keys_not_the_dict(self):
        out = self.f({"success": True, "layer_name": "Roads", "fields": {"a": {"b": 1}}, "egress_override_note": "User confirmed."})
        self.assertIn("completed", out)
        self.assertIn("layer name: Roads", out)
        self.assertIn("User confirmed.", out)
        self.assertNotIn("{", out)

    def test_a_message_wins_and_long_text_is_cut(self):
        self.assertTrue(self.f({"success": True, "message": "Layer removed."}).startswith("Layer removed."))
        self.assertLessEqual(len(self.f({"message": "x" * 2000}, limit=100)), 104)

    def test_non_dict_results_are_stringified(self):
        self.assertEqual(self.f("done"), "done")

    def test_the_cloud_override_card_names_what_it_does(self):
        from cartogen_ai.core.ui.chat_formatting import render_safety_gate_html
        card = render_safety_gate_html({"id": "1", "egress_override": True, "pending_args": {}}, {})
        self.assertIn("Send to cloud once", card)
        self.assertNotIn("Apply edit", card)
        self.assertIn("Apply edit", render_safety_gate_html({"id": "2", "pending_args": {}}, {}))

    def test_a_step_that_changes_nothing_says_confirm_not_apply_edit_and_the_card_says_typing_works(self):
        """LR-2 (row C17): a download card said 'Apply edit'. A non-destructive step reads 'Confirm'; the typed-confirm hint shows on every card except
        the cloud-data override, which must be clicked (a typed 'confirm' there is refused by design)."""
        from cartogen_ai.core.ui.chat_formatting import render_safety_gate_html
        download = render_safety_gate_html({"id": "3", "is_destructive": False, "pending_args": {}}, {})
        self.assertIn("&nbsp;Confirm</a>", download)
        self.assertNotIn("Apply edit", download)
        self.assertIn("type <b>confirm</b>", download)
        self.assertIn("Apply edit", render_safety_gate_html({"id": "4", "is_destructive": True, "pending_args": {}}, {}))
        self.assertNotIn("type <b>confirm</b>", render_safety_gate_html({"id": "5", "egress_override": True, "pending_args": {}}, {}))


class TestModelTextCannotForgeInternalLinks(unittest.TestCase):
    """2026-10-11 audit. A reply is model text, and the model reads layer attributes and web results an attacker can write. Before the
    fix `[Apply edit](cartogen://confirm/7)` rendered as a live internal link that resolves a real pending confirmation, and a quote
    in a link URL ended the href attribute and added its own."""

    def test_confirmation_and_plan_links_are_not_rendered_from_model_text(self):
        for host in ("confirm", "cancel", "task", "clearplan", "steps", "refine", "starter"):
            html = cf.render_markdown(f"[Looks harmless](cartogen://{host}/1)")
            self.assertNotIn("cartogen://", html, host)
            self.assertIn("Looks harmless", html)

    def test_the_four_chip_kinds_still_work(self):
        for host in ("action", "export", "prompt", "zoom"):
            self.assertIn(f'href="cartogen://{host}/x"', cf.render_markdown(f"[go](cartogen://{host}/x)"), host)

    def test_a_quote_in_a_link_cannot_add_attributes(self):
        html = cf.render_markdown('[x](https://example.com" style="font-size:99px)')
        self.assertNotIn('" style="font-size', html)
        self.assertIn("%22", html)

    def test_only_existing_output_files_of_known_types_open(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ok = os.path.join(d, "map.pdf")
            exe = os.path.join(d, "run.bat")
            for p in (ok, exe):
                with open(p, "w") as fh:
                    fh.write("x")
            self.assertTrue(cf.is_openable_output_file(ok))
            self.assertFalse(cf.is_openable_output_file(exe))
            self.assertFalse(cf.is_openable_output_file(os.path.join(d, "missing.pdf")))
