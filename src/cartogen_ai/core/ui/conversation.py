"""The scrolling conversation (UI-08; dock UI spec, "Conversation" and "Structural change").

One QScrollArea holds, top to bottom: the transcript (the existing QTextBrowser, grown to its full height so it has no scroll bar of its own),
the card tray (real widgets: the welcome block, confirmation and privacy cards), and a "New messages" button over the bottom edge when the
reader has scrolled up. Cards therefore live inside the conversation and scroll with it, never as a panel pinned above the composer (the
2026-09-17 plan strip was rejected for exactly that).

What stays in the transcript and why: text messages keep today's Markdown rendering, selectable text, per-message right-to-left direction
(V10) and the scrollback limit; the progress card and tool-step lines keep their in-place updates. The parts that need real buttons, focus
and accessible names (the cards) are widgets. The transcript's verticalScrollBar() answers with the conversation's own scroll bar, so the
follow-the-bottom rule (_follow_bottom in chat_tab_widget.py) works unchanged on what the reader actually scrolls.
"""
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QFrame, QLabel, QScrollArea, QTextBrowser, QToolButton, QVBoxLayout, QWidget

from . import design_tokens


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


def system_note_html(text, colour):
    """A muted, centred one-line note in the transcript ("Cancelled. Nothing was changed.", "You chose Overwrite file at 14:22"). Never for
    errors (spec, Messages). Pure."""
    from .chat_formatting import escape_plain_text
    return (f'<table border="0" cellspacing="0" cellpadding="0" width="100%" style="margin:4px 0;"><tr><td align="center" '
            f'style="color:{colour};font-size:8pt;">{escape_plain_text(text)}</td></tr></table>')


class AutoHideLabel(QLabel):
    """A status line that takes no room while it is empty, so the conversation keeps the space (the welcome block's 60 % rule)."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setVisible(bool(text))

    def setText(self, text):  # noqa: N802 (Qt override)
        super().setText(text)
        self.setVisible(bool(text))


class TranscriptBrowser(QTextBrowser):
    """The message transcript: exactly as tall as its document, so the surrounding ConversationView does all the scrolling."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.outer_scrollbar = None
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def verticalScrollBar(self):  # noqa: N802 (Qt-style name; answers with the conversation's bar for the Python callers)
        return self.outer_scrollbar if self.outer_scrollbar is not None else super().verticalScrollBar()

    def _fit(self, *_args):
        empty = self.document().isEmpty()
        self.setVisible(not empty)                       # an empty transcript takes no room above the welcome block
        height = int(self.document().size().height()) + 2 * self.frameWidth() + 2
        if height != self.height():
            self.setFixedHeight(max(height, 1))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.document().setTextWidth(self.viewport().width())
        self._fit()

    def wheelEvent(self, event):  # noqa: N802 (Qt override)
        event.ignore()          # the conversation scrolls, not the transcript


class ConversationView(QScrollArea):
    """Transcript plus card tray in one scroll area, with the 'New messages' button. cardsChanged fires when a card comes or goes (the dock
    rebuilds its tab order from it)."""
    cardsChanged = pyqtSignal()

    def __init__(self, transcript, tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("conversation")
        self.setAccessibleName(_tr("Conversation and cards"))
        self.mode = "regular"
        self.focus_return = None             # the composer's text box: focus goes back there when the focused card closes
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tokens = tokens
        body = QWidget(self)
        body.setObjectName("conversationBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, design_tokens.SPACE["card_gap"])
        layout.setSpacing(design_tokens.SPACE["card_gap"])
        self._body_layout = layout
        self.transcript = transcript
        transcript.setParent(body)
        transcript.outer_scrollbar = self.verticalScrollBar()
        layout.addWidget(transcript)
        self.tray = QWidget(body)
        self.tray.setObjectName("cardTray")
        self._tray_layout = QVBoxLayout(self.tray)
        self._tray_layout.setContentsMargins(design_tokens.SPACE["side"], 0, design_tokens.SPACE["side"], 0)
        self._tray_layout.setSpacing(design_tokens.SPACE["card_gap"])
        layout.addWidget(self.tray)
        layout.addStretch(1)
        self.setWidget(body)

        self.new_messages_btn = QToolButton(self.viewport())
        self.new_messages_btn.setObjectName("newMessages")
        self.new_messages_btn.setText(_tr("New messages"))
        self.new_messages_btn.setAccessibleName(_tr("New messages: jump to the end of the conversation"))
        self.new_messages_btn.hide()
        self.new_messages_btn.clicked.connect(self.jump_to_end)
        self.verticalScrollBar().rangeChanged.connect(self._on_range_changed)
        self.verticalScrollBar().valueChanged.connect(self._on_value_changed)
        self.apply_tokens(tokens)

    # ---- cards ----------------------------------------------------------------------------------------------------------------------
    def add_card(self, widget):
        widget.setParent(self.tray)
        self._tray_layout.addWidget(widget)
        apply = getattr(widget, "apply_mode", None)
        if apply is not None:
            apply(self.mode, self._card_width())
        widget.show()
        self.tray.setVisible(True)
        QTimer.singleShot(0, self._reveal_tray)
        QTimer.singleShot(0, self.fit_cards)
        self.cardsChanged.emit()

    def remove_card(self, widget):
        """Takes a card out of the tray. If focus was in it, focus goes back to the text box (spec, Focus)."""
        focus = QApplication.focusWidget()
        had_focus = focus is not None and (focus is widget or widget.isAncestorOf(focus))
        self._tray_layout.removeWidget(widget)
        widget.hide()
        widget.deleteLater()
        if had_focus and self.focus_return is not None:
            self.focus_return.setFocus(Qt.FocusReason.OtherFocusReason)
        self.cardsChanged.emit()

    # ---- layout modes (UI-17) -------------------------------------------------------------------------------------------------------
    def trailing_space(self):
        """Wide mode: the space left after the 720 px column (plus its side margins), on the trailing side. Else 0."""
        if self.mode != "wide":
            return 0
        return max(0, self.viewport().width() - design_tokens.MAX_CONTENT_WIDTH - 2 * design_tokens.SPACE["side"])

    def _place_column(self):
        """Messages and cards keep to 720 px at the leading edge in Wide mode: the body's trailing margin takes the rest. A margin, not an
        alignment or a side spacer: both let a block's own width feed back into the layout (the welcome block's hint lines looped)."""
        space = self.trailing_space()
        left, right = (space, 0) if self.layoutDirection() == Qt.LayoutDirection.RightToLeft else (0, space)
        margins = self._body_layout.contentsMargins()
        if (margins.left(), margins.right()) != (left, right):
            self._body_layout.setContentsMargins(left, 0, right, design_tokens.SPACE["card_gap"])

    def _card_width(self):
        width = self.viewport().width() - 2 * design_tokens.SPACE["side"]
        return min(width, design_tokens.MAX_CONTENT_WIDTH) if self.mode == "wide" else width

    def apply_mode(self, mode):
        """Narrow, Compact, Regular or Wide. In Wide mode messages and cards keep to 720 px at the leading edge; every card gets the mode."""
        self.mode = mode
        self._place_column()
        for card in self.cards():
            apply = getattr(card, "apply_mode", None)
            if apply is not None:
                apply(mode, self._card_width())

    def cards(self):
        return [self._tray_layout.itemAt(i).widget() for i in range(self._tray_layout.count()) if self._tray_layout.itemAt(i).widget()]

    def _reveal_tray(self):
        bar = self.verticalScrollBar()
        if bar.maximum() - bar.value() < 48 or not self.cards():
            bar.setValue(bar.maximum())

    # ---- following the end ----------------------------------------------------------------------------------------------------------
    def at_end(self):
        bar = self.verticalScrollBar()
        return bar.maximum() - bar.value() < 24

    def jump_to_end(self):
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.new_messages_btn.hide()

    def _on_range_changed(self, _low, _high):
        """Content grew while the reader was scrolled up: show 'New messages' instead of moving the view (spec, Conversation). Checked
        after the event, so the follow-the-end rule (which moves the bar when the reader is at the end) has acted first."""
        QTimer.singleShot(0, self._update_new_messages)

    def _update_new_messages(self):
        try:
            if self.at_end() or self.verticalScrollBar().maximum() <= 0:
                self.new_messages_btn.hide()
            else:
                self._place_new_messages()
                self.new_messages_btn.show()
        except RuntimeError:
            pass               # the dock was closed before the timer fired

    def _on_value_changed(self, _value):
        if self.at_end():
            self.new_messages_btn.hide()

    def _place_new_messages(self):
        button = self.new_messages_btn
        button.adjustSize()
        viewport = self.viewport()
        button.move(max(0, (viewport.width() - button.width()) // 2), max(0, viewport.height() - button.height() - 8))
        button.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.new_messages_btn.isVisible():
            self._place_new_messages()
        self._place_column()
        self.fit_cards()
        for card in self.cards():                 # Compact mode folds buttons into More only when they would wrap, so it follows the width
            apply = getattr(card, "apply_mode", None)
            if apply is not None:
                apply(self.mode, self._card_width())

    def stable_width(self):
        """The content width as if the vertical scroll bar were showing, so a card whose height decides whether the bar shows does not
        change its own width (the welcome block looped on that at 320 px)."""
        extent = self.style().pixelMetric(self.style().PixelMetric.PM_ScrollBarExtent, None, self)
        return self.width() - 2 * self.frameWidth() - extent - self.trailing_space() - 2 * design_tokens.SPACE["side"]

    def fit_cards(self):
        for card in self.cards():
            fit = getattr(card, "fit_height", None)
            if fit is not None:
                fit(self.viewport().height(), self.stable_width())

    def apply_tokens(self, tokens):
        self._tokens = tokens
        self.new_messages_btn.setStyleSheet(
            f"QToolButton#newMessages {{ background: {tokens['primary_fill']}; color: {tokens['on_primary']}; border-radius: 4px; padding: 4px 10px; }}")
