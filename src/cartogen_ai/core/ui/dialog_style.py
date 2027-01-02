"""One look for the plugin's windows (dock UI spec, change table "Theme and colours": one tokens module that both the dock and the dialogs
use). The Settings, Connections, Memory and Layer sensitivity windows take their colours, borders, button styles and focus ring from
core/ui/design_tokens.py, the same values as the panel, instead of build_dock_stylesheet's theme blend and hard-coded greys.

They are also built from the same few parts as the panel (owner, Dec 26: "simplify the UI complexity, unify the UI elements"):
WindowHeader (the panel header's mark tile, title and one muted line, with an optional control on the right), card() (the panel's card:
a bordered surface with a semibold title and a muted line), Disclosure (a closed "more about this" group for long explanations) and
footer() (the window's closing buttons, the primary one last). Every window is header, cards, footer.

Buttons are named by role through object names the windows already set: settingsOkButton, primaryAction and successButton are the one
primary action (teal fill); secondaryButton, settingsCancelButton and plain buttons are outlined; dangerButton is outlined in the danger
colour. A label with the property role=muted is secondary text. Nothing here changes what a window does.
"""
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from . import design_tokens
from .dock_header import scaled_font
from .icons import themed_icon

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
QFrame#windowCard {{ background-color: {t['surface']}; border: 1px solid {t['line']}; border-radius: {design_tokens.SPACE['card_radius']}px; }}
QFrame#windowCard QLabel {{ background: transparent; border: none; }}
QWidget#windowHeader {{ background-color: {t['panel']}; border-bottom: 1px solid {t['line']}; }}
QLabel#windowMark {{ background-color: {t['mark_tile']}; border-radius: 5px; }}
QWidget#windowFooter {{ border-top: 1px solid {t['line']}; }}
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
    if hasattr(dialog, "setSizeGripEnabled"):          # a visible corner to resize by (Haiku run 2026-12-28, C56A: "can't resize by its edge")
        dialog.setSizeGripEnabled(True)
    for header in dialog.findChildren(WindowHeader):
        header.apply_tokens(tokens)
    return tokens


def mark(label, role="muted", size="small"):
    """Gives `label` a text role (muted, success, warning, danger) and a type-scale size. Returns the label."""
    label.setProperty("role", role)
    label.setStyleSheet("")
    if size:
        label.setFont(scaled_font(size))
    return label


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


class WindowHeader(QWidget):
    """The top of every window, drawn like the panel header: an icon in the mark tile, the window's title, one muted line under it, and
    an optional control on the right (Settings puts its Connections button there)."""

    def __init__(self, icon, title, subtitle="", right=None, parent=None):
        super().__init__(parent)
        self.setObjectName("windowHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        space = design_tokens.SPACE
        row = QHBoxLayout(self)
        row.setContentsMargins(space["side"], space["header_top"], space["side"], space["header_bottom"] + 2)
        row.setSpacing(space["mark_gap"] + 2)
        self.mark = QLabel(self)
        self.mark.setObjectName("windowMark")
        self.mark.setFixedSize(space["mark_tile"] + 7, space["mark_tile"] + 7)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon = icon
        holder = QWidget(self)
        text = QVBoxLayout(holder)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        self.title = QLabel(title, self)
        self.title.setFont(scaled_font("title"))
        self.subtitle = mark(QLabel(subtitle, self))
        self.subtitle.setWordWrap(True)
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(holder, 1)       # the muted line takes the free width, so it wraps only when the window is narrow
        self._row = row
        if right is not None:
            self.addWidget(right)

    def addWidget(self, widget):  # noqa: N802 (named like the Qt layout call it stands for)
        """Puts `widget` at the trailing end of the header (the panel header's place for the provider chip)."""
        self._row.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_subtitle(self, text):
        self.subtitle.setText(text)

    def apply_tokens(self, tokens):
        glyph = design_tokens.SPACE["mark_glyph"]
        self.mark.setPixmap(themed_icon(self._icon, tokens["teal"], glyph).pixmap(glyph, glyph))


def card(title="", note="", parent=None):
    """The panel's card for a window: a bordered surface, a semibold title, an optional muted line. Returns (frame, layout) and the caller
    adds its rows to the layout."""
    frame = QFrame(parent)
    frame.setObjectName("windowCard")
    frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)   # never squeezed below what its rows need
    space = design_tokens.SPACE
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(space["card_padding"] + 2, space["card_padding"], space["card_padding"] + 2, space["card_padding"] + 2)
    layout.setSpacing(space["row_gap"] + 2)
    if title:
        heading = QLabel(title, frame)
        heading.setFont(scaled_font("card_title"))
        heading.setAccessibleName(title)
        layout.addWidget(heading)
        frame.setAccessibleName(title)
    if note:
        line = mark(QLabel(note, frame))
        line.setWordWrap(True)
        layout.addWidget(line)
    return frame, layout


class Disclosure(QWidget):
    """A closed group for a long explanation or rarely used settings: a row with an arrow and a title that opens it. The same element in
    every window (Settings used its own arrow buttons before)."""

    def __init__(self, title, content, expanded=False, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.toggle = QToolButton(self)
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(expanded)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.toggle.setFont(scaled_font("card_title"))
        self.toggle.setAccessibleName(title)
        self.body = QWidget(self)
        if isinstance(content, QWidget):
            inner = QVBoxLayout(self.body)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.addWidget(content)
        else:
            self.body.setLayout(content)
        self.body.setVisible(expanded)
        self.toggle.toggled.connect(self._on_toggled)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)

    def _on_toggled(self, on):
        self.body.setVisible(on)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)


def note_label(text, parent=None):
    """A muted, wrapping paragraph: the one way a window shows explanatory text."""
    label = mark(QLabel(text, parent))
    label.setWordWrap(True)
    return label


def footer(*buttons, parent=None):
    """The window's closing row: a line above, the buttons on the trailing side, the primary one (last argument) last."""
    widget = QWidget(parent)
    widget.setObjectName("windowFooter")
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    row = QHBoxLayout(widget)
    space = design_tokens.SPACE
    row.setContentsMargins(space["side"], 9, space["side"], 11)
    row.setSpacing(space["button_gap"])
    row.addStretch(1)
    for button in buttons:
        if hasattr(button, "setAutoDefault"):
            button.setAutoDefault(False)
        row.addWidget(button)
    return widget


def scroll_page(parent=None):
    """The scrolling page under a window header: no frame, no sideways scroll, cards stacked with the panel's card gap. Returns
    (scroll_area, layout)."""
    from qgis.PyQt.QtWidgets import QScrollArea
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    layout = QVBoxLayout(content)
    space = design_tokens.SPACE
    layout.setContentsMargins(space["side"], space["side"], space["side"], space["side"])
    layout.setSpacing(space["card_gap"])
    area.setWidget(content)
    return area, layout
