"""One look for the plugin's windows (dock UI spec, change table "Theme and colours": one tokens module that both the dock and the dialogs
use). The Settings, Connections, Memory and Layer sensitivity windows take their colours, borders, button styles and focus ring from
core/ui/design_tokens.py, the same values as the panel, instead of build_dock_stylesheet's theme blend and hard-coded greys.

Buttons are named by role through object names the windows already set: settingsOkButton, primaryAction and successButton are the one
primary action (teal fill); secondaryButton, settingsCancelButton and plain buttons are outlined; dangerButton is outlined in the danger
colour. A label with the property role=muted is secondary text. Nothing here changes what a window does.
"""
from qgis.PyQt.QtGui import QColor, QPalette

from . import design_tokens
from .dock_header import scaled_font

PRIMARY_NAMES = ("settingsOkButton", "primaryAction", "successButton")
SECONDARY_NAMES = ("secondaryButton", "settingsCancelButton", "environmentCopyButton")


def dialog_stylesheet(t):
    """The window style sheet for tokens `t`. Pure."""
    radius = design_tokens.SPACE["button_radius"]
    primary = ", ".join(f"QPushButton#{name}" for name in PRIMARY_NAMES)
    primary_hover = ", ".join(f"QPushButton#{name}:hover" for name in PRIMARY_NAMES)
    primary_edge = f"1px solid {t['primary_edge']}" if t.get("primary_edge") else "none"
    # Spin boxes keep the platform style: a border rule on QSpinBox drops its arrow buttons' drawing (seen in the first render).
    fields = "QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget, QTableWidget, QTreeWidget"
    fields_focus = ", ".join(f"{name}:focus" for name in fields.split(", "))
    return f"""
QDialog {{ background-color: {t['panel']}; color: {t['ink']}; }}
QDialog QLabel {{ color: {t['ink']}; background: transparent; }}
QDialog QLabel[role="muted"], QDialog QLabel#secondaryLabel {{ color: {t['muted']}; }}
QDialog QLabel[role="sectionNumber"] {{ color: {t['teal']}; }}
QDialog QLabel[role="success"] {{ color: {t['success']}; }}
QDialog QLabel[role="warning"] {{ color: {t['warning_text']}; }}
QDialog QLabel[role="danger"] {{ color: {t['danger']}; }}
QDialog QScrollArea, QDialog QScrollArea > QWidget > QWidget {{ background: transparent; }}
QPushButton {{ background-color: transparent; color: {t['ink']}; border: 1px solid {t['control_border']}; border-radius: {radius}px;
    padding: 5px 12px; }}
QPushButton:hover {{ background-color: {t['teal_tint']}; }}
QPushButton:disabled {{ color: {t['quiet']}; border-color: {t['line']}; }}
{primary} {{ background-color: {t['primary_fill']}; color: {t['on_primary']}; border: {primary_edge}; font-weight: 600; }}
{primary_hover} {{ background-color: {t['primary_fill']}; }}
QPushButton#dangerButton {{ color: {t['danger']}; border: 1px solid {t['danger']}; background-color: transparent; }}
QPushButton#dangerButton:hover {{ background-color: {t['danger_bg']}; }}
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus {{ outline: none; border: 2px solid {t['focus']}; }}
{fields} {{ background-color: {t['surface']}; color: {t['ink']}; border: 1px solid {t['control_border']}; border-radius: 4px;
    padding: 3px 6px; selection-background-color: {t['teal']}; selection-color: {t['on_primary']}; }}
{fields_focus} {{ border: 2px solid {t['focus']}; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background-color: {t['teal_tint']}; color: {t['ink']}; }}
QHeaderView::section {{ background-color: {t['panel']}; color: {t['muted']}; border: none; border-bottom: 1px solid {t['line']};
    padding: 4px 6px; }}
QToolButton {{ color: {t['ink']}; border: none; }}
""".strip()


def apply(dialog, palette=None):
    """Styles `dialog` from the tokens of the live QGIS palette (or `palette`) and sets link colours to the panel's teal. Returns the
    tokens. Needs Qt."""
    from .theme import extract_theme_palette
    tokens, _adjusted = design_tokens.tokens_for(palette or extract_theme_palette())
    dialog.setStyleSheet(dialog_stylesheet(tokens))
    from qgis.PyQt.QtWidgets import QLabel
    pal = dialog.palette()
    pal.setColor(QPalette.ColorRole.Link, QColor(tokens["teal"]))
    pal.setColor(QPalette.ColorRole.LinkVisited, QColor(tokens["teal"]))
    dialog.setPalette(pal)
    for label in dialog.findChildren(QLabel):       # under a style sheet a label's links ignore the palette, so the colour goes on the link
        text = label.text()
        if "<a " in text and "<a style=" not in text:
            label.setText(text.replace("<a ", f'<a style="color: {tokens["teal"]};" '))
    dialog._tokens = tokens
    return tokens


def mark(label, role="muted", size="small"):
    """Gives `label` a text role (muted, success, warning, danger, sectionNumber) and a type-scale size. Returns the label."""
    label.setProperty("role", role)
    label.setStyleSheet("")
    if size:
        label.setFont(scaled_font(size))
    return label
