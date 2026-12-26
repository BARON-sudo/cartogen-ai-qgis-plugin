"""A card's row of buttons, and its More menu in narrow layouts (UI-17; dock UI spec, "Responsive layout", Cards).

Regular and Wide: every button in one row. Narrow (under 360 px): the primary button and a "More" button whose menu holds the others.
Compact (360 to 479 px): the same, but only when the buttons would not fit in one row. The menu runs the same actions as the buttons, and
the More button keeps an accessible name, so the keyboard and a screen reader reach every action in every mode.
"""
from qgis.PyQt.QtCore import QCoreApplication, pyqtSignal
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QHBoxLayout, QMenu, QPushButton, QToolButton, QWidget

from . import design_tokens


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


def collapse(mode, needed_width, available_width):
    """True when the secondary buttons go into the More menu. Pure."""
    if mode == "narrow":
        return True
    if mode == "compact":
        return needed_width > available_width
    return False


class CardButtons(QWidget):
    """Buttons named by `actions` (English labels, the first is primary). Emits triggered(label)."""
    triggered = pyqtSignal(str)

    def __init__(self, actions, target="", parent=None):
        super().__init__(parent)
        self.setObjectName("cardButtons")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(design_tokens.SPACE["button_gap"])
        self.buttons = {}
        for index, action in enumerate(actions):
            button = QPushButton(_tr(action), self)
            button.setObjectName("cardPrimary" if index == 0 else "cardSecondary")
            button.setAutoDefault(False)
            button.setDefault(False)
            button.setAccessibleName(_tr(action))
            if target:
                button.setAccessibleDescription(target)
            button.clicked.connect(lambda _checked=False, a=action: self.triggered.emit(a))
            layout.addWidget(button)
            self.buttons[action] = button
        self.more = QToolButton(self)
        self.more.setObjectName("cardMore")
        self.more.setText(_tr("More"))
        self.more.setAccessibleName(_tr("More actions"))
        if target:
            self.more.setAccessibleDescription(target)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.more)
        for action in actions[1:]:
            item = QAction(_tr(action), self.menu)
            item.triggered.connect(lambda _checked=False, a=action: self.triggered.emit(a))
            self.menu.addAction(item)
        self.more.setMenu(self.menu)
        self.more.hide()
        layout.addWidget(self.more)
        layout.addStretch(1)
        self._actions = list(actions)
        self.collapsed = False

    def needed_width(self):
        gap = design_tokens.SPACE["button_gap"]
        return sum(b.sizeHint().width() for b in self.buttons.values()) + gap * max(0, len(self.buttons) - 1)

    def apply_mode(self, mode, available_width):
        self.collapsed = len(self._actions) > 1 and collapse(mode, self.needed_width(), available_width)
        for action in self._actions[1:]:
            self.buttons[action].setVisible(not self.collapsed)
        self.more.setVisible(self.collapsed)
