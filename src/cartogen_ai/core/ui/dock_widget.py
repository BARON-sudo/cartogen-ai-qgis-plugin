"""
Dock Widget UI for Cartogen AI.
Broadsheet redesign Phase 1 (mockup state 1k, "no tabs, one scroll"): this hosts ONE
continuous-scroll widget (ChatTabWidget), not the old Chat/Activity QTabWidget split.
Non-blocking execution threads and file attachment handling live in ChatTabWidget.
Task/plan progress (2026-09-17 second pass, see chat_tab_widget.py's own docstring)
renders as an ordinary block inside ChatTabWidget's own chat log now, not a separate
docked widget -- an intermediate design (plan_strip_widget.py, a sticky strip above the
chat) was live-user-rejected in turn as reading like a debug overlay.

CartogenAiDockWidget is the outer QDockWidget: it owns the cross-widget signals, the
agent_provider callable, and the header (title/provider switcher/Memory button/settings
button). The old separate Activity tab (tasks_tab_widget.py) is deleted -- its live plan
moved into chat_tab_widget.py's in-chat plan card, its Task Inspector into
task_inspector_dialog.py (opened per-task), and its Project Notes/Memory section into
memory_dialog.py (opened from the new header button). Help moved out of the dock's own
tabs and into the QGIS Plugins menu (see plugin_main.py) per a 2026-09-12 real-session
user report; its HelpTabWidget class (help_tab_widget.py) is unchanged, just no longer
permanently embedded here.
docs/archive/DOCK_WIDGET_SPLIT_PLAN_2026-08-21.md has the original tab-split rationale
(superseded by this Phase 1 change, kept for history per CONTRIBUTING.md's frozen-docs
rule) and what still needs verifying in a real QGIS session (this file cannot be
imported or run outside one -- no QGIS_AVAILABLE fallback -- so nothing here has run
since the split; see docs/RELEASE_SMOKE_TEST.md before shipping)."""

from qgis.PyQt.QtCore import Qt, pyqtSignal, QSize, QCoreApplication
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QComboBox, QSizePolicy,
)
from qgis.core import QgsSettings
from ...infrastructure.settings_keys import SETTINGS_PROVIDER, normalize_provider

from .chat_formatting import build_dock_stylesheet
from .theme import extract_theme_palette
from .dock_constants import PROVIDER_CHOICES, CLI_PROVIDER_LABELS
from .icons import themed_icon
from .chat_tab_widget import ChatTabWidget
from ..logger import log_event


class CartogenAiDockWidget(QDockWidget):
    receiveMessageSignal = pyqtSignal(str, str)
    statusSignal = pyqtSignal(str)
    usageSignal = pyqtSignal(str)
    planUpdatedSignal = pyqtSignal(dict)
    toolStepSignal = pyqtSignal(str, str, str)
    # The refinement call hits the network -- must never block the UI thread,
    # same reasoning as settings_dialog.py's modelsFetchedSignal/_fetch_models.
    # Emitted from the background worker thread in ChatTabWidget._start_refinement();
    # Qt auto-queues delivery to ChatTabWidget._on_refinement_fetched on the main
    # thread since this widget lives there. Payload is (original_text, result_dict),
    # where result_dict is either a valid parsed refinement dict or {"error": ...}.
    refinementFetchedSignal = pyqtSignal(str, dict)

    def __init__(self, agent_provider=None, parent=None):
        super().__init__("Cartogen AI", parent)
        self.setObjectName("CartogenAiDockWidget")
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)
        self._agent_provider = agent_provider

        self.init_ui()
        from .accessibility import name_controls
        name_controls(self)          # V6: every control of the panel, the chat area included, has an accessible name

        # Connected after init_ui() so chat_tab_widget (and its plan_strip) exist.
        self.receiveMessageSignal.connect(self.chat_tab_widget._add_message)
        self.statusSignal.connect(self.chat_tab_widget._set_status)
        self.usageSignal.connect(self.chat_tab_widget._set_usage_label)
        self.toolStepSignal.connect(self.chat_tab_widget._add_tool_step)
        self.refinementFetchedSignal.connect(self.chat_tab_widget._on_refinement_fetched)
        self.planUpdatedSignal.connect(self.chat_tab_widget._on_live_plan_updated)

        from ..agent.scheduler import get_scheduler
        get_scheduler().workflow_tick_completed.connect(self.chat_tab_widget._on_scheduled_workflow_tick)

        # Run only after the connect() calls above, not from ChatTabWidget.__init__ itself
        # (where it used to live) -- real live report, 2026-09-15, confirmed via a Python
        # Console screenshot showing an entirely empty chat log right after dock creation:
        # the automatic welcome message never appeared at all, first use, every time.
        # Root cause: _populate_initial_chat() emits receiveMessageSignal to show the
        # welcome/restored-history message, but when it ran inside init_ui() (called from
        # ChatTabWidget's own __init__, several lines above receiveMessageSignal.connect()
        # here), that signal had zero slots connected yet -- connect() can't happen until
        # self.chat_tab_widget exists, which requires ChatTabWidget.__init__ to have already
        # returned. A Qt signal emitted with no connected slots is just silently dropped, so
        # the welcome message vanished into nothing, every single time, while every later
        # emit (sent after this constructor fully returns) worked correctly -- exactly the
        # "only ever missing at first use" pattern reported.
        self.chat_tab_widget._populate_initial_chat()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_header_mode()
        self._clamp_to_screen_if_floating()

    # rc14 live run (2026-12-15, rows G7, G8, V2): "the Cartogen panel is wider than the screen, so Settings and Stop were off the right edge". The header row (title, provider
    # selector, Memory, Sensitivity, Settings) set the dock's minimum width to 605 px at a 9 pt font and more at a larger font or display scale, and a dock cannot be made narrower
    # than its minimum, so on a smaller screen the right-hand buttons were simply not reachable. The row can now shrink: below the width the full labels need, the three buttons
    # show their icons only (the label stays as a tooltip) and the selector gives up its spare width, which brings the minimum down to about 330 px.
    _HEADER_ICON_ONLY_WIDTH = 34
    _HEADER_COMBO_MIN_WIDTH = 96

    def _init_responsive_header(self, title, header_layout):
        buttons = (self.memory_btn, self.sensitivity_btn, self.settings_btn)
        self._header_labels = {button: button.text() for button in buttons}
        for button in buttons:
            button.setToolTip(self._header_labels[button].strip())
            button.setMinimumWidth(self._HEADER_ICON_ONLY_WIDTH)
        self.provider_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.provider_combo.setMinimumContentsLength(8)
        self.provider_combo.setMinimumWidth(self._HEADER_COMBO_MIN_WIDTH)
        # V1: the selector takes the row's spare width, so the full provider name shows when there is room.
        self.provider_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._refresh_provider_tooltip()
        spacing = header_layout.spacing() if header_layout.spacing() >= 0 else 6
        # what the row needs when every label is shown, measured once with the labels on
        self._header_full_width = (title.sizeHint().width() + self.provider_combo.sizeHint().width() + sum(b.sizeHint().width() for b in buttons)
                                   + spacing * (len(buttons) + 2) + 12)
        self._header_compact = False

    def _apply_header_mode(self):
        """Icon-only buttons when the dock is narrower than the full row needs; the labels come back when it is wide enough again. Does nothing before the header exists."""
        full = getattr(self, "_header_full_width", None)
        if full is None:
            return
        compact = self.width() < full
        if compact == self._header_compact:
            return
        self._header_compact = compact
        for button, label in self._header_labels.items():
            button.setText("" if compact else label)

    def _clamp_to_screen_if_floating(self):
        """Defensive guard against a floating dock ending up taller/wider than the available
        screen, or partly off-screen (real-session report, 2026-09-12: a long chat response
        left the input row not visible -- extensive headless testing across several hypotheses
        (small windows, bloated Activity-tab content, the exact reported multi-tool-call
        scenario) never reproduced a layout defect; the input row was always correctly present
        and positioned in every test. A floating window that's grown or drifted past the
        available screen height is a known Qt/Windows failure mode that produces exactly this
        symptom -- the input row is still there in the layout, just rendered below the visible
        screen area, invisible and unreachable without a manual resize this guard makes
        unnecessary). Only acts while floating -- a docked panel is already bounded by the main
        QGIS window's own geometry -- and only changes geometry that genuinely doesn't fit;
        idempotent, so this is safe to call from every resizeEvent without risk of runaway
        recursion (a window already inside the available geometry computes no change here)."""
        if not self.isFloating():
            return
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None:
            from qgis.PyQt.QtWidgets import QApplication
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        geo = self.geometry()
        new_width = min(geo.width(), available.width())
        new_height = min(geo.height(), available.height())
        new_x = max(available.left(), min(geo.x(), available.right() - new_width))
        new_y = max(available.top(), min(geo.y(), available.bottom() - new_height))
        if (new_width, new_height, new_x, new_y) != (geo.width(), geo.height(), geo.x(), geo.y()):
            self.setGeometry(new_x, new_y, new_width, new_height)

    def init_ui(self):
        container = QWidget(self)
        self.setWidget(container)
        main_layout = QVBoxLayout(container)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(4)

        # Header
        header_layout = QHBoxLayout()
        title = QLabel(QCoreApplication.translate("CartogenAI", "<b>Cartogen AI</b>"))

        # Quick provider switcher — lets you jump providers (e.g. after hitting a rate
        # limit) without opening the full Settings dialog each time.
        self.provider_combo = QComboBox()
        for label, value in PROVIDER_CHOICES:
            self.provider_combo.addItem(label, value)
        current_provider = normalize_provider(QgsSettings().value(SETTINGS_PROVIDER, "openrouter"))
        if current_provider in CLI_PROVIDER_LABELS:
            self.provider_combo.addItem(CLI_PROVIDER_LABELS[current_provider], current_provider)
        idx = self.provider_combo.findData(current_provider)

        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_switch)

        # secondaryButton is outlined/transparent (build_dock_stylesheet), not accent-filled
        # like the input row's iconButton trio -- so this icon takes the palette's normal text
        # color, not highlighted_text. UI/chat redesign workstream, 2026-09-12: replaces the
        # plain "⚙" emoji with the same theme-reactive SVG convention as chat_tab_widget.py's
        # icons (ui/icons.py).
        _header_palette = extract_theme_palette()
        _settings_icon_fg = (_header_palette or {}).get("text", "#000000")
        # Broadsheet redesign Phase 1: Memory moved from a permanent Activity-tab section
        # into its own dialog (memory_dialog.py, mockup state 1o), opened from a header
        # button alongside Settings -- same "← back" dialog pattern Settings already uses.
        self.memory_btn = QPushButton(QCoreApplication.translate("CartogenAI", " Memory"))
        self.memory_btn.setIcon(themed_icon("notes", _settings_icon_fg))
        self.memory_btn.setIconSize(QSize(14, 14))
        self.memory_btn.setObjectName("secondaryButton")
        self.memory_btn.clicked.connect(self.open_memory)
        self.settings_btn = QPushButton(QCoreApplication.translate("CartogenAI", " Settings"))
        self.settings_btn.setIcon(themed_icon("settings", _settings_icon_fg))
        self.settings_btn.setIconSize(QSize(14, 14))
        self.settings_btn.setObjectName("secondaryButton")
        self.settings_btn.clicked.connect(self.open_settings)
        # IMPLEMENTATION_TRACKER.md §1.4 decision 3 (2026-09-28): before this button, the only
        # way to classify a layer's sensitivity was to ask the AI to call set_layer_sensitivity
        # in chat -- no direct UI control existed at all. Same header-button-opens-a-dialog
        # pattern as Memory/Settings, not a new top-level menu or a QGIS layer-tree context-menu
        # hook (that would risk interfering with QGIS's own native context menu).
        self.sensitivity_btn = QPushButton(QCoreApplication.translate("CartogenAI", " Sensitivity"))
        self.sensitivity_btn.setIcon(themed_icon("shield", _settings_icon_fg))
        self.sensitivity_btn.setIconSize(QSize(14, 14))
        self.sensitivity_btn.setObjectName("secondaryButton")
        self.sensitivity_btn.clicked.connect(self.open_layer_sensitivity)
        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self.provider_combo)
        header_layout.addWidget(self.memory_btn)
        header_layout.addWidget(self.sensitivity_btn)
        header_layout.addWidget(self.settings_btn)
        main_layout.addLayout(header_layout)
        self._init_responsive_header(title, header_layout)
        self.memory_btn.setAccessibleName(self._header_labels[self.memory_btn].strip())       # V6: the label goes when the panel is narrow
        self.sensitivity_btn.setAccessibleName(self._header_labels[self.sensitivity_btn].strip())
        self.settings_btn.setAccessibleName(self._header_labels[self.settings_btn].strip())
        self.provider_combo.setAccessibleName(QCoreApplication.translate("CartogenAI", "AI provider"))

        # Broadsheet redesign Phase 1 (mockup 1k, "no tabs, one scroll"): ChatTabWidget is
        # now the dock's single continuous-scroll content, not one of two QTabWidget tabs.
        # Task/plan progress renders as a block inside its own chat_browser (see that
        # widget's docstring) -- unlike the old Activity tab's many stacked sections,
        # nothing here needed the extra QScrollArea wrapper that tab required to stop
        # forcing the whole dock taller than the screen.
        self.chat_tab_widget = ChatTabWidget(dock=self)
        main_layout.addWidget(self.chat_tab_widget)

        # Help used to be a permanent 3rd tab here (HelpTabWidget still exists as a class --
        # see plugin_main.py's show_help(), which now opens it in a QDialog from the QGIS
        # Plugins menu instead). Per the same user report: a reference document doesn't need
        # to occupy dock space at all times, and moving it to the menu also gave a natural
        # home for a plugin-version entry (see plugin_main.py).

        # Modern, theme-adaptive QSS pass over every widget in this dock --
        # see chat_formatting.build_dock_stylesheet for the actual rules and
        # why it's built from the live palette instead of hardcoded colors.
        # A handful of buttons keep meaning-carrying colors (success green on
        # Confirm, danger red on the two Clear buttons) via objectName
        # variants defined in that same stylesheet, set on each button above.
        container.setStyleSheet(build_dock_stylesheet(extract_theme_palette()))

    def refresh_chat_for_project_change(self):
        """Called by CartogenAi (see plugin_main.py) when QgsProject fires
        readProject/cleared -- the dock and its cached agent instance persist
        across project switches, so the visible chat log needs to be reloaded
        to match the newly-active project's saved history instead of showing
        the previous project's conversation."""
        self.chat_tab_widget.refresh_chat_for_project_change()

    @staticmethod
    def provider_model_key(provider):
        """The settings key that holds `provider`'s model, or None. Pure."""
        return f"cartogen_ai/{provider}_model" if provider else None

    def _refresh_provider_tooltip(self):
        """V1 (task list phase 6, register A18): the selector is cut at narrow widths, so its tooltip and accessible description name the
        full provider and the model in use."""
        provider, label = self.provider_combo.currentData(), self.provider_combo.currentText()
        key = self.provider_model_key(provider)
        model = str(QgsSettings().value(key, "") or "") if key else ""
        tip = (QCoreApplication.translate("CartogenAI", "Provider: {provider}. Model: {model}.").format(provider=label, model=model) if model
               else QCoreApplication.translate("CartogenAI", "Provider: {provider}. Model: the provider's default.").format(provider=label))
        self.provider_combo.setToolTip(tip)
        self.provider_combo.setAccessibleDescription(tip)

    def _on_provider_switch(self, index):
        provider_value = self.provider_combo.currentData()
        provider_label = self.provider_combo.currentText()
        if not provider_value:
            return
        QgsSettings().setValue(SETTINGS_PROVIDER, provider_value)
        if self._agent_provider:
            try:
                self._agent_provider()
            except Exception as e:
                log_event("agent_refresh_after_provider_switch_failed", tag="DockWidget", error_class=type(e).__name__, error=True)
        self._refresh_provider_tooltip()
        self.receiveMessageSignal.emit("ai", f"Switched active provider to **{provider_label}**.")

    def open_memory(self):
        """Broadsheet redesign Phase 1, mockup state 1o: Project Notes & Memory as its own
        dialog, same pattern as open_settings below -- replaces the old Activity tab's
        always-docked Memory/Learned-Preferences sections."""
        from .memory_dialog import CartogenAiMemoryDialog
        dialog = CartogenAiMemoryDialog(self)
        dialog.exec()

    def open_layer_sensitivity(self):
        """§1.4 decision 3 (2026-09-28): a direct UI path to set_layer_sensitivity, alongside
        asking the AI to do it in chat -- same pattern as open_memory/open_settings below."""
        from .layer_sensitivity_dialog import LayerSensitivityDialog
        dialog = LayerSensitivityDialog(self)
        dialog.exec()

    def open_settings(self):
        from .settings_dialog import CartogenAiSettingsDialog
        dialog = CartogenAiSettingsDialog(self)
        dialog.connection_saved.connect(self._refresh_after_connection_change)          # a connection saved from inside Settings counts even if Settings is cancelled
        if dialog.exec():
            self.statusSignal.emit("Settings saved")
            self._refresh_after_connection_change()

    def run_workflow(self, document, mapping, start_at=1):
        """Runs a workflow file the person opened from Plugins > Cartogen AI > Open workflow file (PLAN-048); the chat tab does the work."""
        self.chat_tab_widget.run_workflow(document, mapping, start_at)

    def open_connections(self):
        """The Connections window (PLAN-041): API keys, models, Ollama and CLI logins. Also reachable from Plugins > Cartogen AI."""
        from .connections_dialog import CartogenAiConnectionsDialog
        dialog = CartogenAiConnectionsDialog(self)
        if dialog.exec():
            self.statusSignal.emit("Connections saved")
            self._refresh_after_connection_change()

    def _refresh_after_connection_change(self):
        # Keep the quick-switch dropdown in sync without re-triggering _on_provider_switch.
        provider_value = normalize_provider(QgsSettings().value(SETTINGS_PROVIDER, "openrouter"))
        idx = self.provider_combo.findData(provider_value)
        if idx < 0 and provider_value in CLI_PROVIDER_LABELS:
            self.provider_combo.blockSignals(True)
            self.provider_combo.addItem(CLI_PROVIDER_LABELS[provider_value], provider_value)
            self.provider_combo.blockSignals(False)
            idx = self.provider_combo.findData(provider_value)

        if idx >= 0:
            self.provider_combo.blockSignals(True)
            self.provider_combo.setCurrentIndex(idx)
            self.provider_combo.blockSignals(False)
        if hasattr(self, '_agent_provider'):
            try:
                self._agent_provider()
            except Exception as e:
                log_event("agent_refresh_after_settings_save_failed", tag="DockWidget", error_class=type(e).__name__, error=True)
