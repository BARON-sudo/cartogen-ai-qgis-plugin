"""The welcome block and the notice banner (UI-09; dock UI spec, "Welcome state" and "Notice slot").

Welcome: "What are we mapping?", one line, three starter rows (a full-width button each: icon, title, one-line hint, an arrow), and a privacy
note worded by the data-location status. Pressing a row puts its prompt in the composer and focuses it; nothing is sent. The block replaces
the long welcome message and goes away when the first message is sent.

Notice banner: setup and dependency notices move out of the chat into one compact line above the conversation, with "How to fix" (the
platform's own steps, written by deps.get_dependency_warning_message) and a dismiss button.
"""
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QMessageBox, QPushButton, QSizePolicy, QToolButton, QVBoxLayout

from . import design_tokens
from .dock_header import scaled_font
from .icons import themed_icon
from .card_model import notice_details, notice_summary, privacy_note, privacy_note_short


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


# (icon, title, hint, prompt put in the composer)
STARTERS = (
    ("map", "Load a map layer", "Boundaries, OSM or a local dataset", "Load the administrative boundaries for "),
    ("chart", "Analyze an existing layer", "Buffer, join, statistics or exposure", "Analyze the layer "),
    ("print", "Create a map or report", "Style, labels and print layout", "Create a print map of "),
)


class StarterRow(QPushButton):
    """A full-width outlined row: icon, title, hint, arrow at the trailing edge."""

    def __init__(self, icon, title, hint, tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("starterRow")
        self.setAccessibleName(_tr(title))
        self.setAccessibleDescription(_tr(hint) + ". " + _tr("Puts a prompt in the box; nothing is sent."))
        self.setAutoDefault(False)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 7, 10, 7)
        row.setSpacing(9)
        glyph = QLabel(self)
        glyph.setPixmap(themed_icon(icon, tokens["teal"], 15).pixmap(15, 15))
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title = QLabel(_tr(title), self)
        self.title.setFont(scaled_font("card_title"))
        self.hint = QLabel(_tr(hint), self)
        self.hint.setFont(scaled_font("small"))
        self.hint.setStyleSheet(f"color: {tokens['muted']};")
        text.addWidget(self.title)
        text.addWidget(self.hint)
        arrow = QLabel(self)
        arrow.setPixmap(themed_icon("chevron-end", tokens["quiet"], 13).pixmap(13, 13))
        row.addWidget(glyph, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addLayout(text)
        row.addStretch(1)
        row.addWidget(arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        for child in (glyph, self.title, self.hint, arrow):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self):  # noqa: N802 (Qt override: the row is as tall as its title and hint, at least the 28 px target)
        hint = self.layout().sizeHint()
        hint.setHeight(max(hint.height(), design_tokens.SPACE["min_target"]))
        return hint

    def minimumSizeHint(self):  # noqa: N802
        """The row's height, but not its text's width: a long hint must not widen the conversation (at 320 px a hint that set the minimum
        width made the block wider, which hid the hint, which narrowed it again, without end)."""
        hint = self.sizeHint()
        hint.setWidth(min(hint.width(), 160))
        return hint

    def show_hint(self, shown):
        """The hint as a second line, or (when room is short) as the tooltip only."""
        self.hint.setVisible(shown)
        self.setToolTip("" if shown else self.hint.text())
        self.updateGeometry()


class WelcomeBlock(QFrame):
    starterChosen = pyqtSignal(str)
    reviewRequested = pyqtSignal()

    def __init__(self, tokens, status_key, parent=None):
        super().__init__(parent)
        self.setObjectName("welcomeBlock")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, design_tokens.SPACE["card_gap"], 0, 0)
        layout.setSpacing(6)
        # The block's height is set from its height for the width it has (fit_height); word-wrapped labels would otherwise raise the
        # minimum to their rough two-line estimate.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.heading = QLabel(_tr("What are we mapping?"), self)
        self.heading.setFont(scaled_font("welcome"))
        self.heading.setWordWrap(True)
        self.line = QLabel(_tr("Ask a question or start from your current map."), self)
        self.line.setWordWrap(True)
        self.line.setStyleSheet(f"color: {tokens['muted']};")
        layout.addWidget(self.heading)
        layout.addWidget(self.line)
        self.rows = []
        for icon, title, hint, prompt in STARTERS:
            row = StarterRow(icon, title, hint, tokens, self)
            row.clicked.connect(lambda _checked=False, p=prompt: self.starterChosen.emit(p))
            layout.addWidget(row)
            self.rows.append(row)
        note_row = QHBoxLayout()
        note_row.setContentsMargins(8, 6, 8, 6)
        note_row.setSpacing(7)
        self.note_icon = QLabel(self)
        self.note = QLabel(_tr(privacy_note(status_key)), self)
        self.note.setWordWrap(True)
        self.note.setFont(scaled_font("small"))
        self.review = QToolButton(self)
        self.review.setText(_tr("Review"))
        self.review.setAutoRaise(True)
        self.review.setAccessibleName(_tr("Review the data protection setting"))
        self.review.clicked.connect(self.reviewRequested.emit)
        note_row.addWidget(self.note_icon, 0, Qt.AlignmentFlag.AlignTop)
        note_row.addWidget(self.note, 1)
        note_row.addWidget(self.review, 0, Qt.AlignmentFlag.AlignTop)
        self.note_box = QFrame(self)
        self.note_box.setObjectName("privacyNote")
        self.note_box.setLayout(note_row)
        layout.addWidget(self.note_box)
        self.apply_tokens(tokens, status_key)

    def fit_height(self, available, width=None):
        """UI-09: the block takes at most 60 % of the conversation. When it would take more, the starter hints become tooltips, then the
        line under the heading goes; the heading, the three starters and the privacy note always stay.

        ConversationView.fit_cards calls this on every resize with a width that already allows for the scroll bar. Refitting on the
        block's own width made a loop at 320 px (hints hidden, the scroll bar goes, the block widens, hints shown, the bar comes back)
        that ended in a crash."""
        if width:
            self._width = width
        self._available = available
        limit = int(available * 0.6)
        for row in self.rows:
            row.show_hint(True)
        self.line.setVisible(True)
        self.note.setText(_tr(privacy_note(self._status_key)))
        if self._natural_height() > limit:
            for row in self.rows:
                row.show_hint(False)
        if self._natural_height() > limit:
            self.line.setVisible(False)
        if self._natural_height() > limit:
            self.note.setText(_tr(privacy_note_short(self._status_key)))
        self.setFixedHeight(self._natural_height())
        QTimer.singleShot(0, self._settle)

    def _settle(self):
        """Labels report their new heights only after Qt has processed the text and visibility changes; take the height again then."""
        try:
            height = self._natural_height()
            if height != self.height():
                self.setFixedHeight(height)
        except RuntimeError:
            pass            # the block was removed before the timer fired

    def _natural_height(self):
        """The block's height at its current width, word wrap included."""
        width = getattr(self, "_width", None) or (self.width() if self.width() > 50 else 320)
        self.layout().invalidate()          # visibility changes made just before must count
        return self.layout().totalHeightForWidth(width) if self.layout().hasHeightForWidth() else self.layout().sizeHint().height()

    def apply_tokens(self, tokens, status_key):
        self._status_key = status_key
        self.note.setText(_tr(privacy_note(status_key)))
        icon = "local" if status_key == "local" else "shield"
        self.note_icon.setPixmap(themed_icon(icon, tokens["teal"], 15).pixmap(15, 15))
        self.setStyleSheet(
            f"QPushButton#starterRow {{ background: {tokens['surface']}; border: 1px solid {tokens['line']}; border-radius: 4px; text-align: left; }}"
            f"QPushButton#starterRow:hover {{ background: {tokens['teal_tint']}; }}"
            f"QPushButton#starterRow:focus {{ border: 2px solid {tokens['focus']}; }}"
            f"QFrame#privacyNote {{ background: {tokens['panel']}; border: 1px solid {tokens['line']}; border-radius: 4px; }}"
            f"QFrame#welcomeBlock QLabel {{ background: transparent; border: none; }}"
            # 1.20.1 test run, QGIS's Night Mapping theme: the theme's own label colour (#aaa) on the note's panel was 3.2:1; the muted token is 4.5:1
            f"QFrame#privacyNote QLabel {{ color: {tokens['muted']}; }}")


class NoticeBanner(QFrame):
    """One compact, dismissible line for a setup or dependency notice."""

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("noticeBanner")
        self._details = ""
        row = QHBoxLayout(self)
        row.setContentsMargins(design_tokens.SPACE["side"], 6, design_tokens.SPACE["side"], 6)
        row.setSpacing(7)
        self.icon = QLabel(self)
        self.icon.setPixmap(themed_icon("info", tokens["warning_text"], 15).pixmap(15, 15))
        self.text = QLabel(self)
        self.text.setFont(scaled_font("small"))
        self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)      # one line, cut at the end; the steps are behind How to fix
        self.fix = QPushButton(_tr("How to fix"), self)
        self.fix.setAutoDefault(False)
        self.fix.setAccessibleName(_tr("How to fix"))
        self.fix.clicked.connect(self._show_steps)
        self.dismiss = QToolButton(self)
        self.dismiss.setIcon(themed_icon("close", tokens["muted"], 12))
        self.dismiss.setAutoRaise(True)
        self.dismiss.setAccessibleName(_tr("Dismiss the notice"))
        self.dismiss.setToolTip(_tr("Dismiss"))
        self.dismiss.clicked.connect(self.hide)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.text, 1)
        row.addWidget(self.fix, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.dismiss, 0, Qt.AlignmentFlag.AlignTop)
        self.setStyleSheet(f"QFrame#noticeBanner {{ background: {tokens['warning_bg']}; border-bottom: 1px solid {tokens['warning_border']}; }}"
                           f"QFrame#noticeBanner QLabel {{ color: {tokens['warning_heading']}; background: transparent; }}")
        self.hide()

    def show_notice(self, message):
        self._details = notice_details(message)
        self._summary = notice_summary(message)
        self.text.setText(self._summary)
        self.text.setToolTip(self._summary)
        self.setAccessibleName(notice_summary(message))
        self.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        summary = getattr(self, "_summary", "")
        if summary:
            self.text.setText(self.text.fontMetrics().elidedText(summary, Qt.TextElideMode.ElideRight, max(0, self.text.width())))

    def _show_steps(self):
        QMessageBox.information(self, _tr("How to fix"), self._details)

