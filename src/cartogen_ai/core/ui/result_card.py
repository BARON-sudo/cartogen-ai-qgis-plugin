"""The result card (UI-14; dock UI spec, "Result card").

After a turn that changed something, one card per changed layer or written file (at most three) shows what happened, built only from the
checked receipt (core/agent/receipt.py), never from the reply text. Variants: Success, Success with warnings, Partial, Failure. Buttons act
on the receipt's own layer ID or file path: Zoom to layer, Details, Print map; Open file, Show in folder; Retry, Copy error. Print and Retry
put a request in the message box and never send it. When the next message is sent the live cards leave the tray and stay in the transcript
as quiet blocks with no buttons, so nothing can be pressed on a stale result.
"""
import os

from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QSizePolicy, QVBoxLayout

from ..agent import receipt as rc
from ..logger import log_event
from . import bidi, design_tokens, result_model
from .card_actions import CardButtons
from .dock_header import scaled_font
from .icons import themed_icon

_ICON = {"success": "tick", "warning": "alert", "partial": "alert", "failure": "error"}


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


class ResultCard(QFrame):
    """One result card. Emits actionRequested(action) with the button's English label."""
    actionRequested = pyqtSignal(str)

    def __init__(self, receipt, tokens, mismatch=False, parent=None):
        super().__init__(parent)
        self.receipt, self.mismatch, self._tokens = receipt, mismatch, tokens
        self.kind = result_model.variant(receipt)
        self.right_to_left = QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
        shape = bidi.isolate_ltr if self.right_to_left else str            # UI-19: file names and codes keep their order in RTL
        self.setObjectName("resultCard")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        space = design_tokens.SPACE
        outer = QVBoxLayout(self)
        outer.setContentsMargins(space["card_padding"] + space["card_edge"], space["card_padding"], space["card_padding"], space["card_padding"])
        outer.setSpacing(space["row_gap"])
        head = QHBoxLayout()
        head.setSpacing(6)
        self.icon = QLabel(self)
        self.heading = QLabel(shape(result_model.title(receipt)), self)
        self.heading.setObjectName("resultHeading")
        self.heading.setWordWrap(True)
        self.heading.setFont(scaled_font("card_title"))
        self.heading.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.heading.setAccessibleName(result_model.accessible_name(receipt))
        head.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.heading, 1)
        outer.addLayout(head)
        self.line_labels = []
        shown = list(result_model.lines(receipt))
        if mismatch:
            shown.insert(0, ("warning", result_model.MISMATCH_LINE))
        for kind, text in shown:
            label = QLabel(shape(text), self)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setProperty("lineKind", kind)
            label.setFont(scaled_font("metric" if kind == "metric" else "body"))
            outer.addWidget(label)
            self.line_labels.append((kind, label))
        self.button_row = CardButtons(result_model.actions(receipt), result_model.subject(receipt), self)
        self.button_row.triggered.connect(self.actionRequested.emit)
        self.buttons = self.button_row.buttons
        outer.addWidget(self.button_row)
        self.setAccessibleName(result_model.accessible_name(receipt))
        self.setAccessibleDescription(result_model.accessible_description(receipt))
        self.apply_tokens(tokens)

    def focus_heading(self):
        self.heading.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_mode(self, mode, width):
        """UI-17: in Narrow mode (and Compact when they would wrap) the secondary buttons go into More."""
        self.button_row.apply_mode(mode, width - 2 * design_tokens.SPACE["card_padding"] - design_tokens.SPACE["card_edge"])

    def apply_tokens(self, tokens):
        self._tokens = tokens
        edge = {"failure": tokens["danger"], "partial": tokens["warning_edge"], "warning": tokens["warning_edge"]}.get(self.kind, tokens["teal"])
        heading = tokens["danger"] if self.kind == "failure" else tokens["ink"]
        colours = {"danger": tokens["danger"], "warning": tokens["warning_text"], "verified": tokens["success"], "metric": tokens["ink"],
                   "plain": tokens["muted"]}
        space = design_tokens.SPACE
        self.setStyleSheet(
            f"QFrame#resultCard {{ background: {tokens['surface']}; border: 1px solid {tokens['line']};"
            f" border-{bidi.leading_side(self.right_to_left)}: {space['card_edge']}px solid {edge}; border-radius: {space['card_radius']}px; }}"
            f"QFrame#resultCard QLabel {{ background: transparent; border: none; }}"
            f"QLabel#resultHeading {{ color: {heading}; }}"
            f"QLabel#resultHeading:focus {{ border: 2px solid {tokens['focus']}; }}"
            f"QPushButton#cardPrimary {{ background: {tokens['primary_fill']}; color: {tokens['on_primary']}; border-radius: 4px; padding: 6px 9px;"
            f" border: {'1px solid ' + tokens['primary_edge'] if tokens.get('primary_edge') else 'none'}; }}"
            f"QPushButton#cardSecondary, QToolButton#cardMore {{ background: transparent; color: {tokens['ink']};"
            f" border: 1px solid {tokens['control_border']};"
            f" border-radius: 4px; padding: 6px 9px; }}"
            f"QPushButton:focus, QToolButton#cardMore:focus {{ outline: none; border: 2px solid {tokens['focus']}; }}")
        for kind, label in self.line_labels:
            label.setStyleSheet(f"color: {colours.get(kind, tokens['muted'])};")
        self.icon.setPixmap(themed_icon(_ICON[self.kind], edge if self.kind != "success" else tokens["success"], 15).pixmap(15, 15))


class ResultCardController:
    """Shows a turn's result cards in the ConversationView's tray and freezes them into the transcript when the next message is sent."""
    LIMIT = 3

    def __init__(self, conversation, tokens, append_html, stage_prompt, lookup=None):
        self._conversation, self._tokens = conversation, tokens
        self._append_html, self._stage_prompt = append_html, stage_prompt
        self._lookup = lookup or rc.qgis_lookup
        self.cards = []
        self.last_request = ""
        self._existing_ids = None

    def show_receipts(self, receipts, reply_text=""):
        """Adds one card per receipt (at most LIMIT); returns the cards added. Focus is left where it is; the first card is announced."""
        added = []
        for receipt in [r for r in receipts if r][: self.LIMIT]:
            card = ResultCard(receipt, self._tokens, mismatch=result_model.reply_contradicts(reply_text, receipt))
            card.actionRequested.connect(lambda action, c=card: self.act(c, action))
            self._conversation.add_card(card)
            self.cards.append(card)
            added.append(card)
        if added:
            from .accessibility import announce
            announce(self._conversation, added[0].accessibleName())
            log_event("result_card_shown", tag="ResultCard", count=len(added), status=added[0].kind)
        return added

    def show_turn(self, turn_calls, reply_text="", request=""):
        """The cards for a finished turn, from the calls the agent recorded with their real results (never from history)."""
        self.last_request = request or self.last_request
        try:
            receipts = rc.turn_receipts(turn_calls, self._lookup, limit=self.LIMIT, existing_ids=self._existing_ids)
        except (RuntimeError, OSError, AttributeError, TypeError, ValueError, KeyError) as exc:  # no card is better than a wrong one
            log_event("result_card_failed", tag="ResultCard", error_class=type(exc).__name__, error=True)
            return []
        return self.show_receipts(receipts, reply_text)

    def show_confirmed(self, tool_name, arguments, result):
        """The card for a step the user confirmed on a gate card. None when the step made nothing a card describes."""
        receipt = rc.build_receipt(tool_name, arguments, result)
        if receipt is None:
            return None
        try:
            receipt = rc.verify_receipt(receipt, self._lookup)
        except (RuntimeError, OSError, AttributeError, TypeError, ValueError, KeyError) as exc:
            log_event("result_card_failed", tag="ResultCard", error_class=type(exc).__name__, error=True)
            return None
        cards = self.show_receipts([receipt])
        return cards[0] if cards else None

    def snapshot_layers(self):
        """The layer IDs in the project as a request starts, so the turn's cards say "Added" only for layers it really added."""
        from qgis.core import QgsProject
        self._existing_ids = set(QgsProject.instance().mapLayers())

    def freeze_all(self):
        """The next message was sent: each live card becomes a quiet block in the transcript with no buttons. Takes the layer snapshot."""
        self.snapshot_layers()
        for card in self.cards:
            self._conversation.remove_card(card)
            self._append_html(result_model.frozen_html(card.receipt, self._tokens))
            card.deleteLater()
        self.cards = []

    def discard_all(self):
        for card in self.cards:
            self._conversation.remove_card(card)
            card.deleteLater()
        self.cards = []

    def apply_tokens(self, tokens):
        self._tokens = tokens
        for card in self.cards:
            card.apply_tokens(tokens)

    # ---- actions --------------------------------------------------------------------------------------------------------------------
    def act(self, card, action):
        receipt = card.receipt
        subject = result_model.subject(receipt)
        log_event("result_card_action", tag="ResultCard", tool=str(receipt.get("tool") or ""), status=action)
        if action == "Zoom to layer":
            self._zoom(receipt)
        elif action == "Print map":
            self._stage_prompt("result_card", f"Make a print map of {receipt.get('layer_name') or subject}")
        elif action in ("Retry", "Retry the rest"):
            prefix = "Finish the rest of: " if action == "Retry the rest" else "Try again: "
            self._stage_prompt("result_card", prefix + (self.last_request or subject))
        elif action == "Copy error":
            QApplication.clipboard().setText(bidi.strip_isolates(receipt.get("error") or ""))
        elif action in ("Open file", "Show in folder"):
            self._open(receipt.get("output_path") or "", folder=action == "Show in folder", card=card)
        elif action == "Details":
            self._details(card)

    def _zoom(self, receipt):
        from qgis.core import QgsProject
        from qgis.utils import iface

        from .canvas_highlight import zoom_to_layers
        layer = QgsProject.instance().mapLayer(receipt.get("layer_id") or "")
        if layer is not None:
            zoom_to_layers(iface, [layer])

    def _open(self, path, folder, card):
        target = os.path.dirname(path) if folder else path
        if not path or not os.path.exists(target):
            QMessageBox.information(card, _tr("Result"), _tr("The file is not there any more."))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    def _details(self, card):
        receipt = card.receipt
        parts = [result_model.title(receipt), ""] + [text for _kind, text in result_model.lines(receipt)]
        extra = [("Tool", receipt.get("tool")), ("Layer ID", receipt.get("layer_id")), ("File", receipt.get("output_path")),
                 ("SHA-256", receipt.get("sha256")), ("Storage", receipt.get("storage"))]
        parts += [""] + [f"{name}: {value}" for name, value in extra if value]
        checks = receipt.get("checks") or {}
        if checks:
            parts.append(_tr("Checks") + ": " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in checks.items()))
        box = QMessageBox(QMessageBox.Icon.Information, _tr("Result details"), "\n".join(str(p) for p in parts), parent=card)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        QTimer.singleShot(0, box.activateWindow)
        box.exec()
