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
