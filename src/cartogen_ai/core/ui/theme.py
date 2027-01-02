"""Live-QGIS-palette theme extraction, used by both dock_widget.py (the container
stylesheet) and chat_tab_widget.py (per-message bubble colors). Pulled out of
dock_widget.py during the tab-widget split (docs/archive/DOCK_WIDGET_SPLIT_PLAN_2026-08-21.md)
specifically so chat_tab_widget.py doesn't have to import it back from dock_widget.py,
which would be circular now that dock_widget.py imports ChatTabWidget."""

from .chat_formatting import derive_bubble_colors


def extract_theme_palette():
    """The live QGIS palette as a dict, so chat bubble colors follow whatever theme QGIS is really running (OS dark mode, a QGIS theme, a custom stylesheet)
    instead of a guessed static light/dark split. One source for the panel and the windows: theme_palette.extract_theme_palette, which also reads the active
    QGIS theme's own palette file when the live palette did not follow it (second Haiku run, 2026-12-28, C56B). Muted text is the PlaceholderText role."""
    from .theme_palette import extract_theme_palette as live_palette
    return live_palette()


def theme_colors():
    return derive_bubble_colors(extract_theme_palette())
