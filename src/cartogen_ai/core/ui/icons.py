"""
Theme-reactive SVG icons for the Cartogen dock (UI-03; dock UI spec, "Icons").

Every icon is bundled SVG drawn the interface proposal's way: a 20-unit view box, stroke 1.7, round caps and joins, no fill (the stop square
and the "more" dots are the only filled shapes), tinted from a design token at run time. No emoji or font-dependent symbol is used in the
panel's chrome (A20, V5), so nothing can show as a missing-glyph box on Linux or macOS.

icon_svg() is pure string work and unit tested; themed_icon() renders for the screen's device pixel ratio (UI-17: sharp at 125 to 200 %
scaling) and mirrors the icons that have a direction when the panel is laid out right to left (UI-19).
"""
import math

_STROKE = 'fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"'


def _path(d):
    return f'<path d="{d}" {_STROKE}/>'


def _circle(cx, cy, r):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" {_STROKE}/>'


def _gear():
    """A gear: a ring, a hub and eight evenly spaced teeth."""
    teeth = []
    for i in range(8):
        a = i * math.pi / 4
        x1, y1 = 10 + 5.2 * math.cos(a), 10 + 5.2 * math.sin(a)
        x2, y2 = 10 + 7.4 * math.cos(a), 10 + 7.4 * math.sin(a)
        teeth.append(f"M{x1:.2f} {y1:.2f}L{x2:.2f} {y2:.2f}")
    return _circle(10, 10, 5.2) + _circle(10, 10, 2.1) + _path(" ".join(teeth))


# Each entry is SVG body markup (no outer <svg>) with {color} as the one substitution point.
_ICON_TEMPLATES = {
    # From the proposal
    "history": _path("M3.6 10a6.4 6.4 0 1 0 1.9-4.6 M3.4 3.6v3.1h3.1 M10 6.6V10l2.4 1.5"),
    "gear": _gear(),
    "chevron-down": _path("M6 8l4 4 4-4"),
    "layers": _path("M10 3.2l7 3.9-7 3.9-7-3.9z M3 11.1l7 3.9 7-3.9"),
    "map": _path("M3 5.2l4.6-1.6 4.8 1.6 4.6-1.6v11.2l-4.6 1.6-4.8-1.6L3 16.4z M7.6 3.6v11.2 M12.4 5.2v11.2"),
    "chart": _path("M3.5 16.5h13 M5.8 13.8V9.5 M10 13.8V5.5 M14.2 13.8v-3.6"),
    "print": _path("M6 7.2V3.5h8v3.7 M5.6 13.8H3.5V7.2h13v6.6h-2.1 M6 11.2h8v5.3H6z"),
    "send": _path("M3.8 10h11.4 M11 5.8l4.2 4.2-4.2 4.2"),
    "attach": _path("M13.4 5.6l-6.2 6.2a2.1 2.1 0 0 0 3 3l6.2-6.2a3.7 3.7 0 0 0-5.3-5.3L4.8 9.6"),
    "tick": _path("M4.4 10.6l3.6 3.6 7.6-8.4"),
    "stop": '<rect x="5.6" y="5.6" width="8.8" height="8.8" rx="1.6" fill="{color}"/>',
    "clock": _circle(10, 10, 6.6) + _path("M10 6.6V10l2.4 1.5"),
    "shield": _path("M10 2.6l6.1 2.5v4.5c0 4-2.8 6.8-6.1 7.9-3.3-1.1-6.1-3.9-6.1-7.9V5.1z"),
    "alert": _path("M10 3.4l7.1 12.6H2.9z M10 8.4v3.6 M10 14.2v.1"),
    "locate": _circle(10, 10, 5) + _circle(10, 10, 1.4) + _path("M10 2.4v2.6 M10 15v2.6 M2.4 10h2.6 M15 10h2.6"),
    "search": _circle(8.6, 8.6, 5.1) + _path("M12.4 12.4l4.2 4.2"),
    "more": "".join(f'<circle cx="{x}" cy="10" r="1.35" fill="{{color}}"/>' for x in (4.6, 10, 15.4)),
    "help": _circle(10, 10, 7.1) + _path("M7.9 8a2.1 2.1 0 1 1 2.9 1.9c-.5.3-.8.7-.8 1.2v.6 M10 14v.1"),
    # Added by the spec
    "error": _circle(10, 10, 7.1) + _path("M7.6 7.6l4.8 4.8 M12.4 7.6l-4.8 4.8"),
    "info": _circle(10, 10, 7.1) + _path("M10 9.2v4.8 M10 6.2v.1"),
    "open-file": _path("M11 3.4H5.4v13.2h9.2V7z M11 3.4V7h3.6 M8 13l4-4 M9.2 9h2.8v2.8"),
    "folder": _path("M3 5.4h4.9l1.6 2H17v8.8H3z"),
    "local": _path("M4 4.8h12v8.4H4z M2.4 15.6h15.2"),
    "cloud": _path("M6.2 15.4a3.5 3.5 0 0 1-.4-7 4.6 4.6 0 0 1 8.8.9 3.1 3.1 0 0 1-.3 6.1z"),
    "spinner": _path("M10 3a7 7 0 1 1-7 7"),
    "close": _path("M5.6 5.6l8.8 8.8 M14.4 5.6l-8.8 8.8"),
    "chevron-end": _path("M8 6l4 4-4 4"),
    "circle": _circle(10, 10, 5.6),
    "dash": _path("M6 10h8"),
    # The dock header's mark (spec, "Header": the proposal's folded-map glyph with a roof line). The plugin's multicolour contour mark in
    # branding/ stays the toolbar and About icon.
    "mark": _path("M5 7.2L10 3.6l5 3.6 M3.6 9.6l4.2-1.4 4.4 1.4 4.2-1.4v7.4l-4.2 1.4-4.4-1.4-4.2 1.4z M7.8 8.2v7.4 M12.2 9.6V17"),
    # Kept from the older 24-unit set (redrawn to this grid) for the dialogs that still use them.
    "notes": _path("M5 3.4h10v13.2H5z M7.6 7.4h4.8 M7.6 10.4h4.8 M7.6 13.4h3"),
    "newchat": _path("M4 4.2h12v8.6H9.2L6 15.8v-3H4z M10 6.4v4 M8 8.4h4"),
}
# Names the older code used for the same pictures.
_ALIASES = {"settings": "gear"}

# Icons with a direction mirror when the panel is right to left (spec, "Right-to-left and Arabic"); check, warning, map, layers, settings and
# the mark do not.
DIRECTIONAL = frozenset({"send", "chevron-end", "more", "history", "attach"})


def known_icons():
    """Every icon name icon_svg() accepts, aliases included. Pure."""
    return sorted(set(_ICON_TEMPLATES) | set(_ALIASES))


def icon_svg(name, color_hex):
    """A complete, standalone SVG document (20-unit view box) for the named icon in `color_hex`. Pure."""
    key = _ALIASES.get(name, name)
    if key not in _ICON_TEMPLATES:
        raise ValueError(f"Unknown icon name: {name!r}. Known icons: {known_icons()}")
    body = _ICON_TEMPLATES[key].format(color=color_hex)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="20" height="20">{body}</svg>'


def should_mirror(name, right_to_left):
    """True when `name` has a direction and the layout is right to left. Pure."""
    return bool(right_to_left) and _ALIASES.get(name, name) in DIRECTIONAL


def themed_icon(name, color_hex, size=15, device_pixel_ratio=None, right_to_left=None):
    """The named icon in `color_hex` as a QIcon of `size` logical pixels, rendered at size times the screen's device pixel ratio (and marked
    with that ratio, so it stays sharp at 125 to 200 % scaling) and mirrored when it has a direction and the application is right to left.
    Needs Qt; call it from UI code only."""
    from qgis.PyQt.QtCore import QByteArray, QRectF, Qt
    from qgis.PyQt.QtGui import QGuiApplication, QIcon, QPainter, QPixmap, QTransform
    from qgis.PyQt.QtSvg import QSvgRenderer

    app = QGuiApplication.instance()
    if device_pixel_ratio is None:
        device_pixel_ratio = app.devicePixelRatio() if app is not None else 1.0
    if right_to_left is None:
        right_to_left = app is not None and QGuiApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
    ratio = max(1.0, float(device_pixel_ratio or 1.0))
    physical = max(1, round(size * ratio))
    renderer = QSvgRenderer(QByteArray(icon_svg(name, color_hex).encode("utf-8")))
    pixmap = QPixmap(physical, physical)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if should_mirror(name, right_to_left):
        painter.setTransform(QTransform(-1, 0, 0, 1, physical, 0))
    renderer.render(painter, QRectF(0, 0, physical, physical))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return QIcon(pixmap)
