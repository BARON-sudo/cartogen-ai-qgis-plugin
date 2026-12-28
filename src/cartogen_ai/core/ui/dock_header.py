"""The dock header (UI-04, UI-05; dock UI spec, "Header").

Row 1: the Cartogen mark in its teal-edged tile, the name, then History and Settings as 29 px icon buttons with menus. Row 2: the provider chip
("Ollama · llama3.1", opens the quick switcher) and the data-location status ("Local only", "Cloud · asks before protected layers"...).
Memory and Sensitivity moved from the header into the Settings menu, which frees the room the provider name needs: the provider is never cut,
only the model is elided in the middle (V1). No emoji anywhere (V5); every control has an accessible name (V6).

The widget only shows and signals. The dock decides what each signal does and feeds it the provider and status (dock_status.py, pure).
"""
from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QActionGroup, QFont
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from . import design_tokens
from .dock_status import chip_tooltip, provider_chip_parts, provider_short_name
from .icons import themed_icon


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


def scaled_font(token, base_font=None, arabic=False):
    """A QFont for a type token (design_tokens.TYPE_SCALE), in points relative to the application font. Needs Qt."""
    from qgis.PyQt.QtWidgets import QApplication
    font = QFont(base_font if base_font is not None else QApplication.font())
    base = font.pointSizeF() if font.pointSizeF() > 0 else 9.0
    font.setPointSizeF(design_tokens.point_size(token, base, arabic))
    font.setWeight({400: QFont.Weight.Normal, 600: QFont.Weight.DemiBold, 700: QFont.Weight.Bold}[design_tokens.weight(token)])
    return font


class DockHeader(QWidget):
    newChatRequested = pyqtSignal()
    clearSavedChatRequested = pyqtSignal()
    memoryRequested = pyqtSignal()
    privacyRequested = pyqtSignal()
    connectionsRequested = pyqtSignal()
    settingsRequested = pyqtSignal()
    helpRequested = pyqtSignal()
    providerChosen = pyqtSignal(str)
    statusPressed = pyqtSignal()

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("dockHeader")
        self._tokens = tokens
        self._mode = "regular"
        self._provider_label, self._model, self._endpoint = "", "", ""
        self._status = None
        self._chip_override = ""
        self._build()

    # ---- building -------------------------------------------------------------------------------------------------------------------
    def _icon_button(self, icon, name, description):
        button = QToolButton(self)
        button.setIcon(themed_icon(icon, self._tokens["ink"], design_tokens.SPACE["icon"]))
        button.setIconSize(QSize(design_tokens.SPACE["icon"], design_tokens.SPACE["icon"]))
        button.setFixedSize(design_tokens.SPACE["icon_button"], design_tokens.SPACE["icon_button"])
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setToolTip(name)
        button.setAccessibleName(name)
        button.setAccessibleDescription(description)
        button.setObjectName("headerIconButton")
        return button

    def _build(self):
        space = design_tokens.SPACE
        outer = QVBoxLayout(self)
        outer.setContentsMargins(space["side"], space["header_top"], space["side"], space["provider_row_bottom"])
        outer.setSpacing(space["header_bottom"])

        identity = QHBoxLayout()
        identity.setSpacing(space["mark_gap"])
        self.mark = QLabel(self)
        self.mark.setObjectName("brandMark")
        self.mark.setFixedSize(space["mark_tile"], space["mark_tile"])
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setPixmap(themed_icon("mark", self._tokens["teal"], space["mark_glyph"]).pixmap(space["mark_glyph"], space["mark_glyph"]))
        self.mark.setAccessibleName("Cartogen AI")
        self.name_label = QLabel(_tr("Cartogen AI"), self)
        self.name_label.setObjectName("brandName")
        self.name_label.setFont(scaled_font("title"))
        self.history_btn = self._icon_button("history", _tr("Conversation history"), _tr("New chat or clear saved chat"))
        self.settings_btn = self._icon_button("gear", _tr("Cartogen settings"), _tr("Settings, connections, memory, sensitivity, help"))
        identity.addWidget(self.mark)
        identity.addWidget(self.name_label)
        identity.addStretch(1)
        identity.addWidget(self.history_btn)
        identity.addSpacing(space["icon_button_gap"] - identity.spacing())
        identity.addWidget(self.settings_btn)
        outer.addLayout(identity)

        history_menu = QMenu(self.history_btn)
        self.new_chat_action = history_menu.addAction(_tr("New chat"))
        self.new_chat_action.triggered.connect(self.newChatRequested.emit)
        self.clear_chat_action = history_menu.addAction(_tr("Clear saved chat for this project…"))
        self.clear_chat_action.triggered.connect(self.clearSavedChatRequested.emit)
        self.history_btn.setMenu(history_menu)

        settings_menu = QMenu(self.settings_btn)
        for label, signal in ((_tr("Memory"), self.memoryRequested), (_tr("Privacy (layer sensitivity)"), self.privacyRequested),
                              (_tr("Connections"), self.connectionsRequested)):
            settings_menu.addAction(label).triggered.connect(signal.emit)
        settings_menu.addSeparator()
        settings_menu.addAction(_tr("Settings")).triggered.connect(self.settingsRequested.emit)
        settings_menu.addAction(_tr("Help")).triggered.connect(self.helpRequested.emit)
        self.settings_btn.setMenu(settings_menu)

        provider_row = QHBoxLayout()
        provider_row.setSpacing(space["button_gap"])
        self.provider_chip = QToolButton(self)
        self.provider_chip.setObjectName("providerChip")
        self.provider_chip.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.provider_chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.provider_chip.setFont(scaled_font("small"))
        self.provider_chip.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # The chip takes the room left beside the status and elides the model itself (_refresh_chip_text), so a long model name never
        # sets the panel's minimum width.
        self.provider_chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.provider_chip.setMinimumWidth(96)
        # Haiku run 2026-12-28 (C50A): Qt shows a tooltip only while its window is the active one, so hovering the chip while another
        # program had the focus showed nothing. The chip and the status keep their tooltips either way.
        self.provider_chip.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self._provider_menu = QMenu(self.provider_chip)
        self._provider_group = QActionGroup(self._provider_menu)
        self._provider_group.setExclusive(True)
        self.provider_chip.setMenu(self._provider_menu)
        self.status_btn = QToolButton(self)
        self.status_btn.setObjectName("dataLocation")
        self.status_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.status_btn.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.status_btn.setAutoRaise(True)
        self.status_btn.setFont(scaled_font("small"))
        self.status_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.status_btn.setIconSize(QSize(13, 13))
        self.status_btn.clicked.connect(self.statusPressed.emit)
        provider_row.addWidget(self.provider_chip, 1, Qt.AlignmentFlag.AlignLeading)
        provider_row.addStretch(0)
        provider_row.addWidget(self.status_btn, 0, Qt.AlignmentFlag.AlignTrailing)
        outer.addLayout(provider_row)
        self.apply_tokens(self._tokens)

    # ---- state ----------------------------------------------------------------------------------------------------------------------
    def set_providers(self, choices, current):
        """Fills the quick switcher with (label, value) pairs and checks `current`. Choosing one emits providerChosen(value)."""
        self._provider_menu.clear()
        for action in list(self._provider_group.actions()):
            self._provider_group.removeAction(action)
        for label, value in choices:
            action = self._provider_menu.addAction(provider_short_name(label))
            action.setCheckable(True)
            action.setChecked(value == current)
            action.setData(value)
            self._provider_group.addAction(action)
            action.triggered.connect(lambda _checked=False, v=value: self.providerChosen.emit(v))

    def checked_provider(self):
        for action in self._provider_group.actions():
            if action.isChecked():
                return action.data()
        return None

    def set_provider(self, label, model, endpoint, status, connected=True):
        """Shows the active provider and model on the chip and the data-location status beside it."""
        self._provider_label, self._model, self._endpoint, self._status = label, model or "", endpoint or "", status
        self._chip_override = "" if connected else _tr("Choose a provider")
        provider, model_text = provider_chip_parts(label, self._model)
        detail = (_tr("Model {model}, {where}. Press to switch provider.").format(
            model=model_text or _tr("the provider's default"), where=_tr("local endpoint") if status and status["key"] == "local" else _tr("cloud")))
        self.provider_chip.setAccessibleName(_tr("Model provider: {provider}").format(provider=provider) if connected else _tr("Choose a provider"))
        self.provider_chip.setAccessibleDescription(detail)
        self.provider_chip.setToolTip(chip_tooltip(label, self._model, endpoint) if connected else _tr("No provider is set up yet."))
        self._refresh_status()
        self._refresh_chip_text()

    def set_switch_state(self, state):
        """'' (normal), 'switching' (chip disabled while the agent is rebuilt) or 'after_task' (a switch waits for the running task)."""
        self.provider_chip.setEnabled(state != "switching")
        self._chip_override = {"switching": _tr("Switching…"), "after_task": _tr("Switch after this task")}.get(state, "")
        if not self._chip_override and self._status is not None and self._status["key"] == "not_connected":
            self._chip_override = _tr("Choose a provider")
        self._refresh_chip_text()

    def _refresh_status(self):
        status = self._status
        if not status:
            return
        tokens = self._tokens
        colour = tokens[status["colour_token"]]
        narrow = self._mode == "narrow"
        self.status_btn.setText(_tr(status["short"] if narrow else status["text"]))
        self.status_btn.setIcon(themed_icon(status["icon"], colour, 13))
        self.status_btn.setStyleSheet(f"QToolButton#dataLocation {{ color: {colour}; }}")
        self.status_btn.setAccessibleName(_tr("Data location: {status}").format(status=_tr(status["text"])))
        self.status_btn.setAccessibleDescription(_tr(status["description"]))
        self.status_btn.setToolTip(_tr(status["description"]) + " " + _tr("Press to open the data protection setting."))

    def _refresh_chip_text(self):
        """The provider stays whole; only the model is elided in the middle to fit the room left beside the status."""
        if self._chip_override:
            self.provider_chip.setText(self._chip_override)
            return
        provider, model = provider_chip_parts(self._provider_label, self._model)
        metrics = self.provider_chip.fontMetrics()
        margins = self.layout().contentsMargins() if self.layout() else None
        side = (margins.left() + margins.right()) if margins else 2 * design_tokens.SPACE["side"]
        room = self.width() - side - self.status_btn.sizeHint().width() - design_tokens.SPACE["button_gap"] - 28
        if not model:
            self.provider_chip.setText(provider)
            return
        prefix = f"{provider} · "
        left = room - metrics.horizontalAdvance(prefix)
        if left < metrics.horizontalAdvance("…") * 3:
            self.provider_chip.setText(provider)
            return
        self.provider_chip.setText(prefix + metrics.elidedText(model, Qt.TextElideMode.ElideMiddle, left))

    def apply_mode(self, mode):
        """design_tokens.layout_mode(width): the name hides in Narrow mode and the status shows one word."""
        self._mode = mode
        self.name_label.setVisible(mode != "narrow")
        side = design_tokens.SPACE["side_narrow" if mode == "narrow" else "side"]
        margins = self.layout().contentsMargins()
        self.layout().setContentsMargins(side, margins.top(), side, margins.bottom())
        self._refresh_status()
        self._refresh_chip_text()

    def apply_tokens(self, tokens):
        self._tokens = tokens
        edge = tokens["teal"]
        self.mark.setStyleSheet(f"QLabel#brandMark {{ background: {tokens['mark_tile']}; border: 1px solid {edge}; border-radius: 4px; }}")
        self.provider_chip.setStyleSheet(
            f"QToolButton#providerChip {{ border: 1px solid {tokens['control_border']}; border-radius: 4px; padding: 3px 8px; color: {tokens['ink']}; }}"
            f"QToolButton#providerChip::menu-indicator {{ subcontrol-position: right center; }}"
            f"QToolButton#providerChip:focus {{ border: 2px solid {tokens['focus']}; }}")
        self._refresh_status()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_chip_text()
