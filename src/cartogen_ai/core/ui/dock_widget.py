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

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import QDockWidget, QFrame, QWidget, QVBoxLayout
from qgis.core import QgsSettings
from ...infrastructure.settings_keys import SETTINGS_PROVIDER, normalize_provider

from .chat_formatting import build_dock_stylesheet
from .theme import extract_theme_palette
from .dock_constants import PROVIDER_CHOICES, CLI_PROVIDER_LABELS
from .chat_tab_widget import ChatTabWidget
from . import design_tokens, dock_status
from .dock_header import DockHeader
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
    # The header's Settings menu ends with Help; plugin_main.py connects this to its show_help (Help lives in the Plugins menu too).
    helpRequested = pyqtSignal()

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
        self._apply_layout_mode()
        self._clamp_to_screen_if_floating()

    def _apply_layout_mode(self):
        """UI-17: Narrow, Compact, Regular or Wide by the dock's own content width in logical pixels (so display scaling moves no breakpoint).
        The header hides the name and shortens the status in Narrow mode; the composer drops its labels and hint line."""
        header = getattr(self, "header", None)
        if header is None:
            return
        mode = design_tokens.layout_mode(self.widget().width() if self.widget() else self.width())
        if mode == getattr(self, "_layout_mode", None):
            return
        self._layout_mode = mode
        header.apply_mode(mode)
        self.chat_tab_widget.composer.apply_mode(mode)
        self.chat_tab_widget.conversation.apply_mode(mode)            # cards: More menu, stacked rows; Wide: 720 px at the leading edge
        self.context_row.apply_mode(mode)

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
        container.setMinimumWidth(design_tokens.MIN_DOCK_WIDTH)          # UI-17: the dock works from 320 px
        main_layout = QVBoxLayout(container)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        palette = extract_theme_palette()
        self._tokens, adjusted = design_tokens.tokens_for(palette)
        if adjusted:
            log_event("dock_tokens_adjusted", tag="DockWidget", count=len(adjusted))

        # UI-04: the header (mark, name, History and Settings menus; provider chip and data-location status). Memory and Sensitivity moved
        # into the Settings menu; New chat moved from the composer into History.
        self.header = DockHeader(self._tokens, container)
        self.header.clearSavedChatRequested.connect(self.clear_saved_chat)
        self.header.memoryRequested.connect(self.open_memory)
        self.header.privacyRequested.connect(self.open_layer_sensitivity)
        self.header.connectionsRequested.connect(self.open_connections)
        self.header.settingsRequested.connect(self.open_settings)
        self.header.helpRequested.connect(self.helpRequested.emit)
        self.header.providerChosen.connect(self._on_provider_switch)
        self.header.statusPressed.connect(lambda: self.open_settings(focus="privacy"))
        main_layout.addWidget(self.header)
        main_layout.addWidget(self._divider())
        from .context_row import ContextRow
        self.context_row = ContextRow(self._tokens, container)              # UI-15: which layers the next question uses, by layer ID
        main_layout.addWidget(self.context_row)
        main_layout.addWidget(self._divider())
        self._pending_provider = None
        self.data_status = None
        from .welcome import NoticeBanner
        self.notice_banner = NoticeBanner(self._tokens, container)          # UI-09: the notice slot, usually empty
        main_layout.addWidget(self.notice_banner)

        self.chat_tab_widget = ChatTabWidget(dock=self)
        main_layout.addWidget(self.chat_tab_widget)
        self.chat_tab_widget.composer.run.busyChanged.connect(self._on_busy_changed)
        self.header.newChatRequested.connect(self.chat_tab_widget.start_new_chat)
        self.context_row.changeRequested.connect(self.chat_tab_widget._open_layer_context_picker)
        self._watch_project_layers()
        conversation = self.chat_tab_widget.conversation
        conversation.focus_return = self.chat_tab_widget.input_edit           # a closed card hands focus back to the text box
        conversation.cardsChanged.connect(self.refresh_tab_order)

        # Esc anywhere in the dock stops a running task (spec, "Interaction rules and keyboard"); it never takes a QGIS shortcut away.
        self._esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), container)
        self._esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc_shortcut.activated.connect(self.chat_tab_widget.composer.handle_escape)

        container.setStyleSheet(build_dock_stylesheet(palette))
        self._refresh_header()
        self._apply_layout_mode()
        self.refresh_tab_order()

    def refresh_tab_order(self):
        """UI-18, the spec's tab order: provider chip, status, History, Settings; Change; the notice's buttons; the conversation; the cards oldest first (a
        card's own controls in reading order); New messages; text box, Attach, Layers, Send or Stop. Rebuilt whenever a card comes or goes."""
        from .accessibility import focusable_in, set_tab_order
        header, composer, conversation = self.header, self.chat_tab_widget.composer, self.chat_tab_widget.conversation
        cards = [w for card in conversation.cards() for w in focusable_in(card)]
        return set_tab_order([header.provider_chip, header.status_btn, header.history_btn, header.settings_btn, self.context_row.change,
                              self.notice_banner.fix, self.notice_banner.dismiss, conversation, *cards, conversation.new_messages_btn,
                              composer.input_edit, composer.attach_btn, composer.layer_context_btn, composer.run_button])

    def _watch_project_layers(self):
        """The context row follows the project: a layer added, removed or renamed updates it at once, and a removed layer leaves the
        selection (spec, Context row)."""
        from qgis.core import QgsProject
        project = QgsProject.instance()
        project.layersAdded.connect(self.refresh_context_row)
        project.layersRemoved.connect(self._on_layers_removed)
        root = project.layerTreeRoot()
        if root is not None:
            root.nameChanged.connect(self.refresh_context_row)
        self.refresh_context_row()

    def _on_layers_removed(self, layer_ids):
        selection = self.chat_tab_widget._layer_context_selection
        for layer_id in layer_ids:
            selection.pop(layer_id, None)
        self.refresh_context_row()

    def refresh_context_row(self, *_args):
        import contextlib
        from .context_row import project_layers
        with contextlib.suppress(RuntimeError):          # the panel was closed while QGIS still sent the project signal
            self.context_row.show_context(project_layers(), self.chat_tab_widget._layer_context_selection)

    def _divider(self):
        line = QFrame(self)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {self._tokens['line']}; border: none;")
        return line

    @staticmethod
    def _provider_choices(current):
        """The quick switcher's list. With the experimental CLI providers switched on, every one of them stays in it: Haiku run 2026-12-28
        (C52A) picked Ollama and Codex CLI was gone from the menu, because only the CLI provider in use was added. Pure apart from the setting."""
        from ...infrastructure.settings_keys import cli_providers_enabled
        choices = list(PROVIDER_CHOICES)
        extra = list(CLI_PROVIDER_LABELS) if cli_providers_enabled() else [current]
        for value in extra:
            if value in CLI_PROVIDER_LABELS and all(v != value for _label, v in choices):
                choices.append((CLI_PROVIDER_LABELS[value], value))
        return choices

    def _refresh_header(self, agent=None):
        """UI-04/UI-05: the chip shows the active provider and model, the status what the egress gate will do with them (same inputs)."""
        from ..models import egress_gate
        provider = normalize_provider(QgsSettings().value(SETTINGS_PROVIDER, "openrouter"))
        choices = self._provider_choices(provider)
        self.header.set_providers(choices, provider)
        label = next((lbl for lbl, value in choices if value == provider), provider)
        if agent is None and self._agent_provider:
            agent = self._agent_provider()          # plugin_main._get_agent catches and logs its own failures and returns None
        client = getattr(agent, "client", None)
        endpoint = getattr(client, "base_url", None)
        key = self.provider_model_key(provider)
        model = getattr(client, "model", None) or (str(QgsSettings().value(key, "") or "") if key else "")
        connected = dock_status.provider_connected(provider, self._has_key(provider), agent is not None)
        status = dock_status.status_for_endpoint(endpoint, egress_gate.read_mode(), connected)
        self.header.set_provider(label, model, endpoint, status, connected)
        self.data_status = status
        welcome = getattr(self.chat_tab_widget, "_welcome", None)
        if welcome is not None:
            welcome.apply_tokens(self._tokens, status["key"])
        self.chat_tab_widget.composer.run.ready = connected
        self.chat_tab_widget.composer.run.refresh()

    @staticmethod
    def _has_key(provider):
        try:
            from ...infrastructure.auth import CredentialManager
            return bool(CredentialManager.get_credential(provider))
        except Exception as e:
            log_event("header_key_check_failed", tag="DockWidget", error_class=type(e).__name__, error=True)
            return True               # unknown: never claim "not connected" on a failed read

    def refresh_chat_for_project_change(self):
        """Called by CartogenAi (see plugin_main.py) when QgsProject fires
        readProject/cleared -- the dock and its cached agent instance persist
        across project switches, so the visible chat log needs to be reloaded
        to match the newly-active project's saved history instead of showing
        the previous project's conversation."""
        self.chat_tab_widget.refresh_chat_for_project_change()
        self.chat_tab_widget._layer_context_selection = {}          # layer ids belong to the project that was open
        self.refresh_context_row()

    @staticmethod
    def provider_model_key(provider):
        """The settings key that holds `provider`'s model, or None. Pure."""
        return f"cartogen_ai/{provider}_model" if provider else None

    def _on_provider_switch(self, provider_value):
        """The chip's quick switcher. While a task runs the switch waits for it to end ("Switch after this task"); the chip itself shows the
        change, so no chat message is posted (spec, "Header")."""
        if not provider_value:
            return
        if self.chat_tab_widget.composer.run.is_busy():
            self._pending_provider = provider_value
            self.header.set_switch_state("after_task")
            return
        self._pending_provider = None
        self.header.set_switch_state("switching")
        QgsSettings().setValue(SETTINGS_PROVIDER, provider_value)
        agent = None
        if self._agent_provider:
            try:
                agent = self._agent_provider()
            except Exception as e:
                log_event("agent_refresh_after_provider_switch_failed", tag="DockWidget", error_class=type(e).__name__, error=True)
        self.header.set_switch_state("")
        self._refresh_header(agent)

    def _on_busy_changed(self, busy):
        if not busy and self._pending_provider:
            self._on_provider_switch(self._pending_provider)

    def clear_saved_chat(self):
        """History > Clear saved chat for this project: asks first, then deletes the conversation saved in the project file."""
        from .dock_actions import confirm_and_clear_saved_chat
        confirm_and_clear_saved_chat(self)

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

    def open_settings(self, focus=None):
        """Settings; focus="privacy" opens it at the data-protection setting (the header status)."""
        from .settings_dialog import CartogenAiSettingsDialog
        dialog = CartogenAiSettingsDialog(self, focus=focus)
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
        self._refresh_header()
