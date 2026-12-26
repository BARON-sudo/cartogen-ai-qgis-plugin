"""V6 (task list phase 6, register A21): accessible names on every control of the plugin's own windows.

The plugin set no accessible name anywhere, so a screen reader announced an icon-only button (send, stop, the header buttons on a narrow
panel) as "button". Each focusable control now gets a name when it has none: its visible text, else its tooltip, else its placeholder,
else its object name made readable. Names are set when a Cartogen window is first shown (an application event filter, installed on load
and removed on unload), so every dialog is covered without each one remembering to call this."""
import re

_TAGS = re.compile(r"<[^>]+>")


def readable_name(text="", tooltip="", placeholder="", object_name=""):
    """The first non-empty of the visible text, tooltip, placeholder and object name, as plain words (no markup, no '&' mnemonic, no leading
    symbols, first sentence only, at most 80 characters). Pure."""
    for raw in (text, tooltip, placeholder):
        plain = _TAGS.sub("", str(raw or "")).replace("&&", "\x00").replace("&", "").replace("\x00", "&").strip(" .…:")
        if plain:
            first = re.split(r"(?<=[.!?])\s", plain, maxsplit=1)[0]
            return first[:80].strip(" .")
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(object_name or "")).replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else ""


def name_controls(root):
    """Sets an accessible name on every focusable control under `root` (and `root` itself) that has none; returns how many were set."""
    from qgis.PyQt.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget
    controls = (QAbstractButton, QComboBox, QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
    count = 0
    for widget in [root, *root.findChildren(QWidget)]:
        if not isinstance(widget, controls) or widget.accessibleName():
            continue
        text = widget.text() if hasattr(widget, "text") and callable(widget.text) and not isinstance(widget, (QTextEdit, QPlainTextEdit)) else ""
        if isinstance(widget, QComboBox):
            text = widget.currentText()
        placeholder = widget.placeholderText() if hasattr(widget, "placeholderText") else ""
        name = readable_name(text, widget.toolTip(), placeholder, widget.objectName())
        if name:
            widget.setAccessibleName(name)
            count += 1
    return count


def accessible_names_filter():
    """An application event filter that names the controls of a Cartogen top-level window when it is shown. Qt is imported here so the
    pure helper above loads without QGIS."""
    from qgis.PyQt.QtCore import QEvent, QObject
    from qgis.PyQt.QtWidgets import QWidget

    class AccessibleNamesFilter(QObject):
        def eventFilter(self, obj, event):  # noqa: N802 (Qt override)
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow() and type(obj).__module__.startswith("cartogen_ai"):
                name_controls(obj)
            return False

    return AccessibleNamesFilter()


def announce(widget, text):
    """Tells a screen reader `text` (a new card, a step change, task stopped or failed; dock UI spec, Accessibility). PyQt6 does not expose
    QAccessible, so the announcement event cannot be sent from Python; the spec's fallback is used: a hidden status label is renamed, and
    QWidget.setAccessibleName itself sends Qt's name-changed event. The last text is kept on the widget as `_last_announcement` (for tests)."""
    from qgis.PyQt.QtWidgets import QLabel
    widget._last_announcement = text
    label = getattr(widget, "_announcer", None)
    if label is None:
        label = QLabel(widget)
        label.setObjectName("announcer")
        label.resize(0, 0)
        widget._announcer = label
    label.setAccessibleName(text)
    return text


def focusable_in(widget):
    """The widgets under `widget` (itself first) that take Tab focus, in creation order, which is their reading order. Hidden ones are kept
    (Qt skips them while hidden), so a card's More button or folded buttons keep their place when the layout mode changes. Needs Qt."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QWidget
    found = [widget, *widget.findChildren(QWidget)]
    return [w for w in found if (w.focusPolicy() & Qt.FocusPolicy.TabFocus) == Qt.FocusPolicy.TabFocus]


def set_tab_order(widgets):
    """Chains `widgets` with QWidget.setTabOrder in the given order, skipping None. Returns the chain (for tests)."""
    import itertools

    from qgis.PyQt.QtWidgets import QWidget
    chain = [w for w in widgets if w is not None]
    for first, second in itertools.pairwise(chain):
        QWidget.setTabOrder(first, second)
    return chain


def unnamed_focusable(root):
    """Every visible, enabled control under `root` that Tab reaches and that has no accessible name (spec, Accessibility: the walk test
    fails on any). A tooltip is not a name. Needs Qt."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QWidget
    return [w for w in root.findChildren(QWidget)
            if w.isVisible() and w.isEnabled() and (w.focusPolicy() & Qt.FocusPolicy.TabFocus) == Qt.FocusPolicy.TabFocus
            and not w.accessibleName().strip()]
