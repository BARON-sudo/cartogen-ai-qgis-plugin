"""The composer (UI-06, UI-07; dock UI spec, "Composer" and "The one Stop control").

A growing text box (2 to 6 lines, then it scrolls), Attach (a menu: a file, or the current map view) and Layers under it, and ONE square
teal button that is Send while idle and Stop while a task runs. Today's row of seven 30 px buttons, the separate Stop button and the map
toggle are gone; New chat moved to the header's History menu.

The one button: the rest of the chat code still speaks of `send_btn` and `stop_btn` (setEnabled / isEnabled) the way it always has, and
RunControl turns those two flags into the one visible button, so no send or stop path changed:
- send enabled                               -> Send (arrow), "Send prompt"; shown disabled while the box is empty, with the reason as tooltip;
- send disabled, stop enabled                -> Stop (square), "Stop task", "Stop after the current step";
- send disabled, stop disabled, after a Stop -> "Stopping", disabled until the task really ends (today's honest rule, _stop_current_task);
- send disabled, stop disabled, otherwise    -> Send, disabled ("Working…"), e.g. while a prompt refinement is fetched.
The box stays editable during a run, so the next message can be drafted; Enter does not send until the task has ended (send_message keeps the
text and says so, OI-97).
"""
from qgis.PyQt.QtCore import QCoreApplication, QObject, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSizePolicy, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from . import design_tokens
from .dock_status import run_button_state
from .icons import themed_icon


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


class ChatInputEdit(QTextEdit):
    """Multi-line input that sends on Enter and inserts a newline on Shift+Enter. Grows from 2 to 6 text lines, then scrolls. Plain-text paste."""
    sendRequested = pyqtSignal()
    placeholderChanged = pyqtSignal(str)

    MIN_LINES = 2
    MAX_LINES = 6
    NARROW_WIDTH = 360

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setTabChangesFocus(True)          # Tab leaves the box (Part B §9 UX verification, 2026-09-20)
        self.setAcceptRichText(False)
        self._requested_placeholder = ""
        self.escape_handler = None             # set by the dock: returns True when Esc stopped a task or closed the reply banner
        self.textChanged.connect(self._fit_height)
        self._fit_height()

    @staticmethod
    def long_hint():
        return _tr("Ask about your map…")

    @staticmethod
    def short_hint():
        return _tr("Ask about your map…")

    def setPlaceholderText(self, text):  # noqa: N802 (Qt override)
        self._requested_placeholder = text
        super().setPlaceholderText(text)
        self.placeholderChanged.emit(text)

    def _line_height(self):
        return self.fontMetrics().lineSpacing()

    def _height_for_lines(self, lines):
        margins = self.contentsMargins()
        return int(lines * self._line_height() + 2 * self.document().documentMargin() + margins.top() + margins.bottom() + 2 * self.frameWidth())

    @property
    def MIN_HEIGHT(self):  # noqa: N802 (kept for callers of the old constant)
        return self._height_for_lines(self.MIN_LINES)

    @property
    def MAX_HEIGHT(self):  # noqa: N802
        return self._height_for_lines(self.MAX_LINES)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()

    def _fit_height(self):
        self.document().setTextWidth(self.viewport().width())
        doc_height = int(self.document().size().height()) + 2 * self.frameWidth()
        self.setFixedHeight(max(self.MIN_HEIGHT, min(self.MAX_HEIGHT, doc_height)))

    def event(self, event):
        """The box takes Esc for itself (ShortcutOverride), so the dock-wide Esc shortcut does not swallow it: keyPressEvent below then stops
        a running task, closes the reply banner, or clears what is typed."""
        from qgis.PyQt.QtCore import QEvent
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.sendRequested.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self.escape_handler is not None and self.escape_handler():
                return
            if self.toPlainText():             # otherwise Esc clears what is typed, as before
                self.clear()
                return
        super().keyPressEvent(event)


class _ButtonFlag:
    """Stands in for the old separate Send or Stop QPushButton: the chat code sets and reads its enabled flag; RunControl shows the result
    on the one real button. click() runs the same slot the old button ran."""

    def __init__(self, control, name):
        self._control, self._name, self._enabled, self._slots = control, name, name == "send", []
        self.clicked = self   # `.clicked.connect(slot)` keeps working

    def connect(self, slot):
        self._slots.append(slot)

    def setEnabled(self, enabled):  # noqa: N802 (Qt-style name, as the old button)
        enabled = bool(enabled)
        if enabled != self._enabled:
            self._enabled = enabled
            self._control.refresh()

    def isEnabled(self):  # noqa: N802
        return self._enabled

    def setToolTip(self, _text):  # noqa: N802 (the one button writes its own tooltip)
        return None

    def click(self):
        if self._enabled:
            for slot in list(self._slots):
                slot()


class RunControl(QObject):
    """The one Send/Stop button and the two flags behind it."""
    busyChanged = pyqtSignal(bool)

    def __init__(self, button, has_text, tokens):
        super().__init__(button)
        self.button, self._has_text, self._tokens = button, has_text, tokens
        self.send_btn = _ButtonFlag(self, "send")
        self.stop_btn = _ButtonFlag(self, "stop")
        self.ready = True
        self._stopping = False
        self._busy = False
        self.mode = "send"
        button.clicked.connect(self._pressed)
        self.refresh()

    def _pressed(self):
        if self.mode == "stop":
            self._stopping = True
            self.stop_btn.click()
            self.refresh()
        elif self.mode == "send":
            self.send_btn.click()

    def stop_if_running(self):
        """Esc while a task runs: the same as pressing Stop. Returns True when it stopped something."""
        if self.mode == "stop":
            self._pressed()
            return True
        return False

    def refresh(self):
        if self.send_btn.isEnabled():
            self._stopping = False
        mode, enabled, name, tip = run_button_state(self.send_btn.isEnabled(), self.stop_btn.isEnabled(), self._stopping, self._has_text(), self.ready)
        name, tip = _tr(name), _tr(tip)
        self.mode = mode
        button = self.button
        button.setEnabled(enabled)
        button.setAccessibleName(name)
        button.setAccessibleDescription(_tr("Stop takes effect after the current step"))
        button.setToolTip(tip)
        icon = {"send": "send", "stop": "stop", "stopping": "spinner"}[mode]
        size = design_tokens.SPACE["send_icon"]
        button.setIcon(themed_icon(icon, self._tokens["on_primary"], size))
        button.setIconSize(QSize(size, size))
        busy = not self.send_btn.isEnabled()
        if busy != self._busy:
            self._busy = busy
            self.busyChanged.emit(busy)

    def is_busy(self):
        return self._busy


class Composer(QWidget):
    """The composer strip: reply banner, map-view chip, text box, Attach and Layers, the one Send/Stop button and the hint line."""
    attachFileRequested = pyqtSignal()
    layersRequested = pyqtSignal()
    replyCancelled = pyqtSignal()

    def __init__(self, tokens, edition=None, parent=None):
        super().__init__(parent)
        self.setObjectName("composer")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)      # spare height goes to the conversation, never here
        self._tokens = tokens
        self._mode = "regular"
        space = design_tokens.SPACE
        outer = QVBoxLayout(self)
        outer.setContentsMargins(space["side"], space["composer_top"], space["side"], space["composer_bottom"])
        outer.setSpacing(6)

        # Reply mode (spec, "Reply mode"): names what Cartogen is waiting for; the placeholder alone disappears as soon as you type.
        self.reply_banner = QWidget(self)
        banner_row = QHBoxLayout(self.reply_banner)
        banner_row.setContentsMargins(0, 0, 0, 0)
        self.reply_label = QLabel(self.reply_banner)
        self.reply_label.setWordWrap(True)
        self.reply_cancel = QToolButton(self.reply_banner)
        self.reply_cancel.setText(_tr("Cancel"))
        self.reply_cancel.setAutoRaise(True)
        self.reply_cancel.setAccessibleName(_tr("Cancel the reply"))
        self.reply_cancel.clicked.connect(self.replyCancelled.emit)
        banner_row.addWidget(self.reply_label, 1)
        banner_row.addWidget(self.reply_cancel)
        self.reply_banner.hide()
        outer.addWidget(self.reply_banner)

        self.map_chip = QToolButton(self)
        self.map_chip.setObjectName("mapViewChip")
        self.map_chip.setText(_tr("Map view"))
        self.map_chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.map_chip.setAccessibleName(_tr("Remove the map view from the next message"))
        self.map_chip.hide()
        outer.addWidget(self.map_chip, 0, Qt.AlignmentFlag.AlignLeading)

        self.box = QWidget(self)
        self.box.setObjectName("composerBox")
        box_layout = QVBoxLayout(self.box)
        box_layout.setContentsMargins(9, 9, 9, 7)
        box_layout.setSpacing(7)
        self.input_edit = ChatInputEdit(self.box)
        self.input_edit.setObjectName("composerText")
        self.input_edit.setFrameShape(QTextEdit.Shape.NoFrame)
        self.input_edit.setAccessibleName(_tr("Ask Cartogen"))
        self.input_edit.setAccessibleDescription(_tr("Enter to send, Shift+Enter for a new line"))
        self.input_edit.setPlaceholderText(ChatInputEdit.long_hint())
        box_layout.addWidget(self.input_edit)

        tools = QHBoxLayout()
        tools.setSpacing(space["button_gap"])
        self.attach_btn = self._tool_button("attach", _tr("Attach"), _tr("Attach a file or the map view"))
        attach_menu = QMenu(self.attach_btn)
        attach_menu.addAction(_tr("Attach file…")).triggered.connect(self.attachFileRequested.emit)
        # The one-shot "show the model the map" switch (RM-B / PLAN-032), now inside Attach. A checkable action: isChecked/setChecked work as
        # the old map button did, and the next message clears it (chat_tab_widget._with_map_request).
        self.map_btn = QAction(_tr("Include current map view"), attach_menu)
        self.map_btn.setCheckable(True)
        self.map_btn.setToolTip(_tr("Your next message also asks the model to look at the current map. Protected layers that are visible are "
                                    "checked first, as for any picture of the map."))
        self.map_btn.toggled.connect(self.map_chip.setVisible)
        attach_menu.addAction(self.map_btn)
        self.attach_btn.setMenu(attach_menu)
        self.attach_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.map_chip.clicked.connect(lambda: self.map_btn.setChecked(False))
        self.layer_context_btn = self._tool_button("layers", _tr("Layers"), _tr("Choose context layers"))
        self.layer_context_btn.clicked.connect(self.layersRequested.emit)
        self.run_button = QToolButton(self.box)
        self.run_button.setObjectName("runButton")
        self.run_button.setFixedSize(space["icon_button"], space["icon_button"])
        self.run_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tools.addWidget(self.attach_btn)
        tools.addWidget(self.layer_context_btn)
        tools.addStretch(1)
        tools.addWidget(self.run_button)
        box_layout.addLayout(tools)
        outer.addWidget(self.box)

        hint_row = QHBoxLayout()
        hint_row.setContentsMargins(0, 0, 0, 0)
        from .dock_header import scaled_font
        self.hint_label = QLabel(_tr("Enter to send · Shift+Enter for new line"), self)
        self.hint_label.setFont(scaled_font("caption"))
        self.edition_label = QLabel(edition if edition is not None else _tr("Community"), self)
        self.edition_label.setFont(scaled_font("caption"))
        self.edition_label.setToolTip(_tr("The edition in use: free, no sign-in."))
        self.hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)     # never sets the panel's minimum width
        hint_row.addWidget(self.hint_label, 1)
        hint_row.addWidget(self.edition_label)
        outer.addLayout(hint_row)

        self.run = RunControl(self.run_button, lambda: bool(self.input_edit.toPlainText().strip()), tokens)
        self.send_btn, self.stop_btn = self.run.send_btn, self.run.stop_btn
        self.input_edit.textChanged.connect(self.run.refresh)
        self.input_edit.escape_handler = self.handle_escape
        self.input_edit.placeholderChanged.connect(self._on_placeholder)
        self.apply_tokens(tokens)

    def _tool_button(self, icon, label, name):
        button = QToolButton(self.box)
        button.setText(label)
        button.setIcon(themed_icon(icon, self._tokens["ink"], design_tokens.SPACE["button_icon"]))
        button.setIconSize(QSize(design_tokens.SPACE["button_icon"], design_tokens.SPACE["button_icon"]))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setMinimumHeight(design_tokens.SPACE["min_target"])
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return button

    # ---- reply mode -----------------------------------------------------------------------------------------------------------------
    def show_reply_banner(self, waiting_for):
        """One line naming what Cartogen is waiting for, with Cancel. Hidden again by hide_reply_banner()."""
        self.reply_label.setText(waiting_for)
        self.reply_banner.setAccessibleName(waiting_for)
        self.reply_banner.show()

    def _on_placeholder(self, text):
        """A placeholder other than the default means Cartogen asked something (requirement, preview, local data, job split): the banner
        names it, because the placeholder alone disappears as soon as you type."""
        if text and text != ChatInputEdit.long_hint():
            waiting = text.replace("(Enter to send)", "").strip().rstrip(".").rstrip("…").rstrip(".")
            self.show_reply_banner(_tr("Waiting for your reply: {what}").format(what=waiting))
        else:
            self.hide_reply_banner()

    def hide_reply_banner(self):
        self.reply_banner.hide()

    def handle_escape(self):
        """Esc in the dock: stop a running task; otherwise close the reply banner. True when it did either."""
        if self.run.stop_if_running():
            return True
        if self.reply_banner.isVisible():
            self.replyCancelled.emit()
            return True
        return False

    # ---- layout ---------------------------------------------------------------------------------------------------------------------
    def apply_mode(self, mode):
        """Narrow: Attach and Layers icon-only, hint line hidden, 8 px padding. Wide: the strip is capped at 720 px."""
        self._mode = mode
        narrow = mode == "narrow"
        for button in (self.attach_btn, self.layer_context_btn):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if narrow else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.hint_label.setVisible(not narrow)
        side = design_tokens.SPACE["side_narrow" if narrow else "side"]
        margins = self.layout().contentsMargins()
        self.layout().setContentsMargins(side, margins.top(), side, margins.bottom())
        self.box.setMaximumWidth(design_tokens.MAX_CONTENT_WIDTH if mode == "wide" else 16777215)

    def apply_tokens(self, tokens):
        self._tokens = tokens
        edge = f"border: 1px solid {tokens['primary_edge']};" if tokens.get("primary_edge") else "border: none;"
        self.box.setStyleSheet(
            f"QWidget#composerBox {{ background: {tokens['surface']}; border: 1px solid {tokens['control_border']}; border-radius: 5px; }}"
            f"QTextEdit#composerText {{ background: transparent; border: none; color: {tokens['ink']}; }}"
            f"QToolButton#runButton {{ background: {tokens['primary_fill']}; {edge} border-radius: 4px; }}"
            f"QToolButton#runButton:hover {{ background: {tokens['teal_hover']}; }}"
            f"QToolButton#runButton:disabled {{ background: {tokens['line']}; }}"
            f"QToolButton#runButton:focus {{ border: 2px solid {tokens['focus']}; }}")
        muted = f"color: {tokens['muted']};"
        self.hint_label.setStyleSheet(muted)
        self.edition_label.setStyleSheet(muted)
        self.reply_label.setStyleSheet(f"color: {tokens['warning_text']};")
        self.map_chip.setIcon(themed_icon("close", tokens["muted"], 12))
        self.map_chip.setStyleSheet(f"QToolButton#mapViewChip {{ border: 1px solid {tokens['control_border']}; border-radius: 4px; padding: 2px 6px; }}")
        if hasattr(self, "run"):
            self.run.refresh()
