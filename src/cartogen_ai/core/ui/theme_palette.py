"""The live QGIS application's palette as a plain dict, for the panel's and the windows' stylesheets (theme.extract_theme_palette uses this one)."""
import os

from qgis.PyQt.QtWidgets import QApplication

# QPalette.ColorRole numbers, as a QGIS theme's palette.txt writes them ("10:#535353" is the Window colour).
_FILE_ROLES = {"text": 0, "mid": 5, "base": 9, "window": 10, "highlight": 12, "highlighted_text": 13, "alt_base": 16, "muted_text": 20}


def _luminance(hex_colour):
    """0 (black) to 1 (white) for '#rgb' or '#rrggbb'; None for anything else. Pure."""
    value = str(hex_colour or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        return None
    try:
        r, g, b = (int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return None
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def parse_palette_file(text):
    """{role number: '#colour'} from the text of a QGIS theme's palette.txt (lines 'number:#colour'). Pure."""
    roles = {}
    for line in str(text or "").splitlines():
        number, _, colour = line.partition(":")
        if number.strip().isdigit() and colour.strip().startswith("#"):
            roles[int(number)] = colour.strip()
    return roles


def merge_theme_file(live, file_roles):
    """`live` with the colours of the active QGIS theme's own palette file put in, when the file is dark and the live palette is still light. Pure.

    Second Haiku run, 2026-12-28 (C56B): with Night Mapping switched on while QGIS ran, QGIS's own windows turned dark but Settings and Memory stayed light on
    Windows, because the application palette they are built from still read light there (a run in the cloud saw it turn dark). The theme's palette file is
    what QGIS itself applies, so it is the colour source when the two disagree. Muted text still comes from the PlaceholderText role of the file."""
    file_l = _luminance((file_roles or {}).get(_FILE_ROLES["window"]))
    live_l = _luminance((live or {}).get("window"))
    if not live or file_l is None or file_l >= 0.5 or (live_l is not None and live_l < 0.5):
        return live
    merged = dict(live)
    for key, role in _FILE_ROLES.items():
        if role in file_roles:
            merged[key] = file_roles[role]
    return merged


def _active_theme_file_roles():
    """The colours in the active QGIS UI theme's palette.txt, or {} (the default theme, no file, or no QGIS). Never raises."""
    try:
        from qgis.core import QgsApplication, QgsSettings
        name = str(QgsSettings().value("UI/UITheme", "default") or "default")
        folder = QgsApplication.uiThemes().get(name) if name != "default" else None
        path = os.path.join(folder, "palette.txt") if folder else ""
        if not path or not os.path.isfile(path):
            return {}
        with open(path, encoding="utf-8") as fh:
            return parse_palette_file(fh.read())
    except (OSError, ImportError, AttributeError, TypeError, RuntimeError, UnicodeDecodeError):   # an unreadable theme folder leaves the live palette as it is
        return {}


def extract_theme_palette():
    """Reads the live QGIS application's palette so a stylesheet follows whatever theme QGIS is actually running, with the active QGIS theme's own palette
    file as the source when the live palette did not follow it (merge_theme_file). Returns None when there is no application yet."""
    from qgis.PyQt.QtGui import QPalette
    app = QApplication.instance()
    if app is None:
        return None
    p = app.palette()
    live = {
        "window": p.color(QPalette.ColorRole.Window).name(),
        "alt_base": p.color(QPalette.ColorRole.AlternateBase).name(),
        "base": p.color(QPalette.ColorRole.Base).name(),
        "text": p.color(QPalette.ColorRole.WindowText).name(),
        "highlight": p.color(QPalette.ColorRole.Highlight).name(),
        "highlighted_text": p.color(QPalette.ColorRole.HighlightedText).name(),
        # V4: a normal role, not the Disabled one; chat_formatting.readable_on holds it to 4.5:1.
        "muted_text": p.color(QPalette.ColorRole.PlaceholderText).name(),
        "mid": p.color(QPalette.ColorRole.Mid).name(),
    }
    return merge_theme_file(live, _active_theme_file_roles())
