"""Design tokens for the Cartogen dock (UI-01, UI-02; dock UI spec, "Design tokens").

One place for the panel's colours, type sizes and spacing, shared by the dock, its cards and its dialogs. Pure: no Qt or QGIS import, so every
value and every contrast rule here is unit tested (tests/test_dock_ui_tokens.py).

How the colours are chosen at run time (spec, "How tokens are chosen at run time"):
- the mode is dark when the live palette's Window colour has relative luminance under 0.5, otherwise light; the dock has no theme toggle;
- neutral surfaces come from the live QGIS palette (native first), the brand teal and the status colours are fixed per mode;
- every colour that carries text is held to 4.5:1 and every control edge or meaningful icon to 3:1 on the surfaces it is drawn on; a colour
  that falls short is stepped toward the text colour until it passes (logged once by the caller, never silently dropped);
- muted text is never the palette's Disabled role (V4).
"""


def _blend_hex(hex_a, hex_b, t):
    """Linear-interpolates between two '#RRGGBB' colors; t=0 -> hex_a, t=1 -> hex_b."""
    a, b = hex_a.lstrip("#"), hex_b.lstrip("#")
    ar, ag, ab = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    br, bg, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    r = round(ar + (br - ar) * t)
    g = round(ag + (bg - ag) * t)
    bl = round(ab + (bb - ab) * t)
    return f"#{r:02x}{g:02x}{bl:02x}"


# V4 (task list phase 6, register A19): WCAG 2.x contrast. Muted text came from the palette's Disabled role, which reads as greyed-out and
# measured below 4.5:1 on the light theme's bubble backgrounds. Every text colour the panel derives is now held to MIN_TEXT_CONTRAST on the
# backgrounds it is drawn on: a colour that falls short is moved toward the theme's own text colour until it passes.
MIN_TEXT_CONTRAST = 4.5


def _relative_luminance(hex_colour):
    h = hex_colour.lstrip("#")
    channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(fg, bg):
    """WCAG contrast ratio of two '#RRGGBB' colours, 1 to 21. Pure."""
    a, b = _relative_luminance(fg), _relative_luminance(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def readable_on(fg, backgrounds, toward, minimum=MIN_TEXT_CONTRAST):
    """`fg`, or the first blend of `fg` toward `toward` (the theme's text colour) that reaches `minimum` on every background; `toward` itself
    when no blend does. Pure."""
    for step in range(21):
        candidate = _blend_hex(fg, toward, step / 20)
        if all(contrast_ratio(candidate, bg) >= minimum for bg in backgrounds):
            return candidate
    return toward


TEXT_CONTRAST = MIN_TEXT_CONTRAST
EDGE_CONTRAST = 3.0

# Reference values from Baron's interface proposal v1 (Dec 25, 2026), with the spec's five replacements and the added danger colours.
LIGHT = {
    "surface": "#FFFFFF", "panel": "#F8FAFB", "ink": "#172B36", "muted": "#506571", "quiet": "#6D7C85", "line": "#D4DCE0",
    "control_border": "#7A888E", "teal": "#087E83", "teal_tint": "#E4F3F1", "primary_fill": "#087E83", "on_primary": "#FFFFFF",
    "primary_edge": "", "user_bubble": "#EDF2F4", "user_bubble_border": "#E1E8EB", "result_strip": "#F6FAF9",
    "success": "#1E6C50", "success_tint": "#E8F5EE", "warning_text": "#9B5B16",
    "warning_bg": "#FFF4E3", "warning_border": "#DABA91", "warning_edge": "#B57422",
    "warning_heading": "#774414", "warning_body": "#674B2F", "warning_label": "#68533D",
    "danger": "#B3261E", "danger_bg": "#FDECEA", "danger_fill": "#B3261E", "on_danger": "#FFFFFF",
    "mark_tile": "#F0FAF9",
}
DARK = {
    "surface": "#26353E", "panel": "#223039", "ink": "#E3EAED", "muted": "#BAC7CD", "quiet": "#9CB0B8", "line": "#43535C",
    "control_border": "#8596A0", "teal": "#63D0CB", "teal_tint": "#28494C", "primary_fill": "#087E83", "on_primary": "#FFFFFF",
    "primary_edge": "#63D0CB", "user_bubble": "#223039", "user_bubble_border": "#43535C", "result_strip": "#223039",
    "success": "#8AD8BA", "success_tint": "#284C40", "warning_text": "#FFD29A",
    "warning_bg": "#453622", "warning_border": "#43535C", "warning_edge": "#D6A35C",
    "warning_heading": "#FFDFB7", "warning_body": "#FFDFB7", "warning_label": "#FFDFB7",
    "danger": "#FF8A80", "danger_bg": "#3B1B1A", "danger_fill": "#FF8A80", "on_danger": "#2A0A08",
    "mark_tile": "#28494C",
}

# token -> (minimum ratio, which surfaces it must pass on). Text roles first, then edges and icons.
_TEXT_ON_SURFACES = ("ink", "muted", "teal", "success", "warning_text", "danger")
_EDGE_ON_SURFACES = ("control_border", "quiet")


def is_dark(palette_dict):
    """True when the live palette's Window colour has relative luminance under 0.5. Pure."""
    window = (palette_dict or {}).get("window")
    return bool(window) and _relative_luminance(window) < 0.5


def tokens_for(palette_dict=None):
    """The dock's colour tokens for the live palette (a dict of '#rrggbb', as theme.extract_theme_palette returns), or the light reference
    values when there is no palette. Returns (tokens, adjusted) where `adjusted` names every fixed colour that had to be moved to meet its
    contrast target on this palette's surfaces, so the caller can log it once. Pure."""
    dark = is_dark(palette_dict)
    tokens = dict(DARK if dark else LIGHT)
    adjusted = []
    if palette_dict:
        # Native first: the neutral surfaces, body text and decorative lines follow the running QGIS theme.
        tokens["surface"] = palette_dict.get("base") or tokens["surface"]
        tokens["panel"] = palette_dict.get("window") or tokens["panel"]
        tokens["line"] = palette_dict.get("mid") or tokens["line"]
        live_text = palette_dict.get("text")
        if live_text:
            tokens["ink"] = live_text
    surfaces = (tokens["surface"], tokens["panel"])
    toward_ink = "#FFFFFF" if dark else "#000000"
    for name in _TEXT_ON_SURFACES:
        target = toward_ink if name == "ink" else tokens["ink"]
        fixed = readable_on(tokens[name], surfaces, target, TEXT_CONTRAST)
        if fixed.lower() != tokens[name].lower():
            adjusted.append(name)
            tokens[name] = fixed
    for name in _EDGE_ON_SURFACES:
        fixed = readable_on(tokens[name], surfaces, tokens["ink"], EDGE_CONTRAST)
        if fixed.lower() != tokens[name].lower():
            adjusted.append(name)
            tokens[name] = fixed
    tokens["dark"] = dark
    tokens["focus"] = tokens["teal"]
    tokens["teal_hover"] = _blend_hex(tokens["primary_fill"], "#000000", 0.12)
    tokens["teal_pressed"] = _blend_hex(tokens["primary_fill"], "#000000", 0.22)
    tokens["danger_hover"] = _blend_hex(tokens["danger_fill"], "#000000", 0.12)
    return tokens, adjusted


def tokens(palette_dict=None):
    """tokens_for without the adjustment list. Pure."""
    return tokens_for(palette_dict)[0]


# Type scale (UI-02, V9): sizes are points relative to the application font (QApplication.font().pointSizeF(), "base"), set with QFont,
# never pixel sizes in style sheets. token -> (points added to base, weight name, smallest allowed point size).
TYPE_SCALE = {
    "welcome": (6, "semibold", 8.0),
    "metric": (5, "semibold", 8.0),
    "title": (3, "bold", 8.0),
    "body": (0, "regular", 8.0),
    "card_title": (0, "semibold", 8.0),
    "small": (-1, "regular", 8.0),
    "caption": (-1, "regular", 8.0),       # the proposal's 10 px hint line is raised to "small": never under 8 pt
    "mono": (-1, "regular", 8.0),
}
ARABIC_MIN_POINTS = 9.0
LINE_HEIGHT = {"message": 1.45, "bubble": 1.4, "other": 1.43, "arabic": 1.5}
WEIGHTS = {"regular": 400, "semibold": 600, "bold": 700}


def point_size(token, base_points, arabic=False):
    """The point size of a type token for an application font of `base_points`. Pure."""
    delta, _weight, floor = TYPE_SCALE[token]
    base = base_points if base_points and base_points > 0 else 9.0
    size = max(floor, base + delta)
    return max(size, ARABIC_MIN_POINTS) if arabic else size


def weight(token):
    """The CSS-style numeric weight of a type token (400, 600, 700). Pure."""
    return WEIGHTS[TYPE_SCALE[token][1]]


# Spacing, radius and size (logical pixels, from the proposal).
SPACE = {
    "side": 14, "side_narrow": 8,
    "header_top": 12, "header_bottom": 9, "mark_gap": 8, "icon_button_gap": 3, "provider_row_bottom": 11,
    "context_v": 8, "context_gap": 7,
    "conversation_v": 16, "item_gap": 15, "name_gap": 5, "card_gap": 10,
    "bubble_v": 9, "bubble_h": 11, "bubble_radius": 5,
    "card_padding": 11, "card_radius": 4, "card_edge": 3, "card_label_width": 72, "row_gap": 6,
    "button_v": 6, "button_h": 9, "button_radius": 4, "button_gap": 6, "button_icon": 12, "button_icon_gap": 4,
    "tool_button_v": 5, "tool_button_h": 7,
    "composer_top": 10, "composer_bottom": 11, "composer_radius": 5, "composer_rest_height": 36,
    "icon_button": 29, "send_icon": 17, "mark_tile": 25, "mark_glyph": 18, "min_target": 28,
    "focus_width": 2, "focus_offset": 2, "icon": 15, "step_icon": 13,
}
MAX_CONTENT_WIDTH = 720

# Breakpoints on the dock's own content width in logical pixels (UI-17): display scaling moves none of them.
BREAKPOINTS = (("narrow", 0), ("compact", 360), ("regular", 480), ("wide", 800))
MIN_DOCK_WIDTH = 320


def layout_mode(width):
    """'narrow' (320 to 359), 'compact' (360 to 479), 'regular' (480 to 799) or 'wide' (800 and up) for a content width. Pure."""
    mode = BREAKPOINTS[0][0]
    for name, start in BREAKPOINTS:
        if width >= start:
            mode = name
    return mode


def passes(fg, bg, minimum=TEXT_CONTRAST):
    """True when `fg` on `bg` reaches `minimum`. Pure."""
    return contrast_ratio(fg, bg) >= minimum
