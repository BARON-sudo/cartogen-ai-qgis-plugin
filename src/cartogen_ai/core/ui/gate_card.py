"""The confirmation and privacy cards as real widgets (UI-10, UI-11; dock UI spec, "Confirmation card and privacy card").

Replaces render_safety_gate_html's table with links. A card has a heading that takes focus when it appears (so a screen reader reads it), a
sentence, rows of facts from the pending call, an act-named primary button and Cancel, and a footer with the expiry time. Nothing is the
default button, so Enter in the composer never presses it. After a press the card shrinks to one line ("You chose Overwrite file at 14:22")
and leaves the tray for the transcript. One pending decision at a time: a newer card cancels the older one and says so.

The press runs the same path as before: chat_tab_widget._resolve_pending_confirmation, which a typed "confirm" also uses. A privacy card
(egress override) can only be approved with its button, as before.
"""
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import bidi, card_model, design_tokens
from .dock_header import scaled_font
from .icons import themed_icon


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


class GateCard(QFrame):
    """One confirmation or privacy card. Emits pressed(task_id, confirmed)."""
    pressed = pyqtSignal(str, bool)

    def __init__(self, task, tokens, max_age_seconds, where=None, parent=None):
        super().__init__(parent)
        self.task_id = str(task.get("id", ""))
        self.kind = card_model.card_kind(task)
        self.label = card_model.confirm_label(task)
        self._task, self._tokens, self._max_age = task, tokens, max_age_seconds
        self.right_to_left = QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
        shape = bidi.isolate_ltr if self.right_to_left else str            # UI-19: file names and codes keep their order in RTL
        self.setObjectName("gateCard")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        space = design_tokens.SPACE
        outer = QVBoxLayout(self)
        outer.setContentsMargins(space["card_padding"] + space["card_edge"], space["card_padding"], space["card_padding"], space["card_padding"])
        outer.setSpacing(space["row_gap"])

        heading_row = QHBoxLayout()
        heading_row.setSpacing(6)
        self.icon = QLabel(self)
        heading_text = _tr("Protected data would go to the cloud") if self.kind == "privacy" else _tr("Confirmation required")
        self.heading = QLabel(heading_text, self)
        self.heading.setObjectName("gateHeading")
        self.heading.setFont(scaled_font("card_title"))
        self.heading.setFocusPolicy(Qt.FocusPolicy.StrongFocus)          # focus lands here when the card appears
        self.heading.setAccessibleName(heading_text)
        heading_row.addWidget(self.icon)
        heading_row.addWidget(self.heading, 1)
        outer.addLayout(heading_row)

        self.sentence = QLabel(shape(card_model.card_sentence(task)), self)
        self.sentence.setWordWrap(True)
        self.sentence.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(self.sentence)

        self._rows = QWidget(self)
        rows_layout = QVBoxLayout(self._rows)
        rows_layout.setContentsMargins(0, 2, 0, 2)
        rows_layout.setSpacing(space["row_gap"])
        self.row_labels, self.row_layouts = [], []
        for label, value in card_model.card_rows(task, where=where):
            row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
            row.setSpacing(7)
            self.row_layouts.append(row)
            name = QLabel(_tr(label), self._rows)
            name.setFixedWidth(space["card_label_width"])
            name.setFont(scaled_font("small"))
            text = QLabel(shape(str(value)), self._rows)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.addWidget(name, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(text, 1)
            rows_layout.addLayout(row)
            self.row_labels.append((name, text))
        outer.addWidget(self._rows)

        buttons = QHBoxLayout()
        buttons.setSpacing(space["button_gap"])
        self.primary = QPushButton(_tr(self.label), self)
        self.primary.setObjectName("cardPrimary")
        self.primary.setAutoDefault(False)
        self.primary.setDefault(False)
        target = next((value for label, value in card_model.card_rows(task) if label in ("File", "Layer")), "")
        self.primary.setAccessibleName(_tr(self.label))
        self.primary.setAccessibleDescription(str(target))
        self.primary.clicked.connect(lambda: self._press(True))
        self.cancel = QPushButton(_tr("Cancel"), self)
        self.cancel.setObjectName("cardSecondary")
        self.cancel.setAutoDefault(False)
        self.cancel.setAccessibleName(_tr("Cancel"))
        self.cancel.setAccessibleDescription(_tr("Changes nothing"))
        self.cancel.clicked.connect(lambda: self._press(False))
        buttons.addWidget(self.primary)
        buttons.addWidget(self.cancel)
        buttons.addStretch(1)
        outer.addLayout(buttons)

        self.footer = QLabel(card_model.footer_text(task), self)
        self.footer.setWordWrap(True)
        self.footer.setFont(scaled_font("small"))
        outer.addWidget(self.footer)
        self.expiry = QLabel(card_model.expiry_text(task, max_age_seconds), self)
        self.expiry.setFont(scaled_font("small"))
        outer.addWidget(self.expiry)

        self.setAccessibleName(f"{heading_text}: {self.label}")
        self.setAccessibleDescription(card_model.card_sentence(task))
        self.closed = False
        self.apply_tokens(tokens)
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setInterval(15000)
        self._expiry_timer.timeout.connect(self.check_expiry)
        self._expiry_timer.start()

    # ---- behaviour ------------------------------------------------------------------------------------------------------------------
    def _press(self, confirmed):
        if self.closed:
            return
        if confirmed and card_model.is_expired(self._task, self._max_age):
            self.expire()
            return
        self.primary.setEnabled(False)
        self.cancel.setEnabled(False)
        self.pressed.emit(self.task_id, confirmed)

    def check_expiry(self):
        if not self.closed and card_model.is_expired(self._task, self._max_age):
            self.expire()

    def expire(self):
        """Buttons off, the footer says why (spec: no action from a stale card)."""
        self.primary.setEnabled(False)
        self.cancel.setEnabled(False)
        self.expiry.setText(_tr(card_model.EXPIRED))
        self._expiry_timer.stop()

    def close_with(self, line):
        """The card is done: buttons off and one line says what happened. The controller then moves that line to the transcript."""
        self.closed = True
        self._expiry_timer.stop()
        self.primary.setEnabled(False)
        self.cancel.setEnabled(False)
        self.setAccessibleName(line)

    def focus_heading(self):
        self.heading.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_mode(self, mode, _width=None):
        """UI-17: in Narrow mode each row's label sits above its value. Both buttons stay in view: Cancel is never behind a menu."""
        narrow = mode == "narrow"
        for row, (name, _text) in zip(self.row_layouts, self.row_labels, strict=True):
            row.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
            if narrow:
                name.setMinimumWidth(0)
                name.setMaximumWidth(16777215)
            else:
                name.setFixedWidth(design_tokens.SPACE["card_label_width"])

    def apply_tokens(self, tokens):
        self._tokens = tokens
        if self.kind == "privacy" or card_model.confirm_style(self._task) != "accent":
            bg, border, edge, heading, body, label = (tokens["warning_bg"], tokens["warning_border"], tokens["warning_edge"],
                                                      tokens["warning_heading"], tokens["warning_body"], tokens["warning_label"])
        else:
            bg, border, edge, heading, body, label = (tokens["surface"], tokens["line"], tokens["teal"], tokens["ink"], tokens["ink"], tokens["muted"])
        style = card_model.confirm_style(self._task)
        fill, on_fill = {"danger": (tokens["danger_fill"], tokens["on_danger"]), "accent": (tokens["primary_fill"], tokens["on_primary"]),
                         "warning": (tokens["danger_fill"], tokens["on_danger"])}[style]
        edge_rule = f"border: 1px solid {tokens['primary_edge']};" if style == "accent" and tokens.get("primary_edge") else "border: none;"
        radius = design_tokens.SPACE["card_radius"]
        self.setStyleSheet(
            f"QFrame#gateCard {{ background: {bg}; border: 1px solid {border};"
            f" border-{bidi.leading_side(self.right_to_left)}: {design_tokens.SPACE['card_edge']}px solid {edge};"
            f" border-radius: {radius}px; }}"
            f"QFrame#gateCard QLabel {{ color: {body}; background: transparent; border: none; }}"
            f"QFrame#gateCard QLabel#gateHeading {{ color: {heading}; }}"
            f"QPushButton#cardPrimary {{ background: {fill}; color: {on_fill}; {edge_rule} border-radius: 4px; padding: 6px 9px; }}"
            f"QPushButton#cardPrimary:disabled {{ background: {tokens['line']}; color: {tokens['muted']}; }}"
            f"QPushButton#cardSecondary {{ background: transparent; color: {tokens['ink']}; border: 1px solid {tokens['control_border']};"
            f" border-radius: 4px; padding: 6px 9px; }}"
            f"QPushButton:focus {{ outline: none; border: 2px solid {tokens['focus']}; }}"
            f"QLabel#gateHeading:focus {{ border: 2px solid {tokens['focus']}; }}")
        for name, _text in self.row_labels:
            name.setStyleSheet(f"color: {label};")
        icon = "shield" if self.kind == "privacy" else "alert"
        self.icon.setPixmap(themed_icon(icon, heading, 15).pixmap(15, 15))


class GateCardController:
    """Shows, closes and replaces gate cards in a ConversationView; keeps the one-pending-decision rule."""

    def __init__(self, conversation, tokens, max_age_seconds, on_press, add_note):
        self._conversation, self._tokens, self._max_age = conversation, tokens, max_age_seconds
        self._on_press, self._add_note = on_press, add_note
        self._cards = {}

    def open_cards(self):
        return dict(self._cards)

    def show(self, task, where=None):
        """Adds a card for `task` (focus moves to its heading). An older open card is cancelled first, and says so."""
        for task_id in list(self._cards):
            if task_id != str(task.get("id")):
                self.close(task_id, card_model.CANCELLED_REPLACED)
        if str(task.get("id")) in self._cards:
            return self._cards[str(task.get("id"))]
        card = GateCard(task, self._tokens, self._max_age, where=where)
        card.pressed.connect(self._on_press)
        self._cards[card.task_id] = card
        self._conversation.add_card(card)
        QTimer.singleShot(0, card.focus_heading)
        from .accessibility import announce
        announce(self._conversation, card.accessibleName())
        return card

    def close(self, task_id, line):
        """Shrinks the card to `line`, moves that line into the transcript and removes the card. No-op for a card that is not open."""
        card = self._cards.pop(str(task_id), None)
        if card is None:
            return False
        card.close_with(line)
        self._conversation.remove_card(card)
        self._add_note(line)
        return True

    def label_of(self, task_id):
        card = self._cards.get(str(task_id))
        return card.label if card else None

    def discard_all(self):
        """New chat or a project change: the cards go with the cleared conversation, with no line left behind."""
        for task_id in list(self._cards):
            card = self._cards.pop(task_id)
            card.close_with("")
            self._conversation.remove_card(card)

    def close_all(self, line):
        for task_id in list(self._cards):
            self.close(task_id, line)
