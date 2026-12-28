"""
Renamed from cartogen_ai.py (see that file's own MOVED stub for why): a file
literally named cartogen_ai.py at the plugin root collided with the
cartogen_ai.core namespace package under src/. Both the repo root and src/
end up on sys.path (see __init__.py's bootstrap comment), and when Python
resolves the top-level name "cartogen_ai" it finds this regular module before
it finishes collecting src/cartogen_ai/ as a namespace portion -- a regular
module/package anywhere on sys.path always wins over a namespace portion,
regardless of sys.path order. Confirmed live: `python -m unittest discover`
failed 31 tests importing `cartogen_ai.core.agent.*` because "cartogen_ai"
resolved to this file (then its qgis.PyQt import failed, since qgis isn't
installed outside a real QGIS session) instead of the namespace package.
Renaming this file is what fixes it -- see docs/archive/MULTITIER_REPO_ARCHITECTURE_SPEC.md
§3 for the full writeup, and docs/BUG_TRACKER.md for the incident entry.
"""
import os.path
import re

from qgis.PyQt.QtCore import Qt, QCoreApplication, QLocale, QTranslator, QTimer
from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from qgis.PyQt.QtWidgets import QDialog, QVBoxLayout

from qgis.core import QgsSettings, QgsProject, QgsApplication
from cartogen_ai.infrastructure.settings_keys import (
    SETTINGS_API_KEY,
    SETTINGS_AUTO_OPEN_DOCK,
    SETTINGS_HELP_LAST_SHOWN_VERSION,
)
import contextlib

from cartogen_ai.core import i18n
from cartogen_ai.core.logger import log_event, log_exception_frames, log_info, log_warning, startup_state_fields

SETTINGS_KEY = SETTINGS_API_KEY
HELP_LAST_SHOWN_VERSION_KEY = SETTINGS_HELP_LAST_SHOWN_VERSION


def _dock_area_right():
    area = getattr(Qt, "RightDockWidgetArea", None)
    if area is not None:
        return area
    return Qt.DockWidgetArea.RightDockWidgetArea


def _theme_icon(name):
    """A QGIS theme icon for a menu entry (PLAN-116). QgsApplication.getThemeIcon returns an empty icon for an unknown name instead of
    raising, and anything else going wrong only costs the picture, never the menu entry."""
    try:
        return QgsApplication.getThemeIcon(name)
    except Exception:
        return QIcon()


def _read_plugin_version(plugin_dir):
    """Mirrors plugin_upload.py's get_plugin_version() exactly (duplicated, not
    imported -- plugin_upload.py is itself excluded from the release zip by
    EXCLUDE_FILES, so it may not be present at runtime; same small-helper-per-file
    convention this codebase already uses for _find_layer_by_name). Read at runtime
    rather than hardcoded so the menu label can never drift from metadata.txt."""
    metadata_path = os.path.join(plugin_dir, "metadata.txt")
    if os.path.exists(metadata_path):
        with open(metadata_path, encoding="utf-8") as f:
            for line in f:
                match = re.match(r"^version\s*=\s*(.+)$", line.strip())
                if match:
                    return match.group(1).strip()
    return "0.1.0"


class CartogenAi:
    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.translator = None
        self._accessible_names = None       # V6: names the controls of every Cartogen window when it is shown (installed in initGui)

        try:
            settings = QgsSettings()
            locale = i18n.locale_to_use(settings.value("locale/overrideFlag", False, type=bool), settings.value("locale/userLocale", ""),
                                        QLocale().name())
            locale_path = i18n.first_existing(i18n.candidates(self.plugin_dir, locale))
            if locale_path:
                translator = QTranslator()
                if translator.load(locale_path):
                    self.translator = translator
                    QCoreApplication.installTranslator(translator)
                else:
                    log_event("translation_file_unreadable", tag="CartogenAi", error=True)
        except Exception as e:
            log_event("locale_init_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

        self.actions = []
        self._menu_separators = []          # PLAN-116: the group dividers in Plugins > Cartogen AI; kept apart from self.actions (no signal to undo)
        self._mcp_action = None
        self.menu = self.tr("&Cartogen AI")
        self.dock_widget = None
        self.toolbar_action = None
        self._help_dialog = None
        self._mcp_server = None             # PLAN-034: the local MCP server; None until a person starts it from the menu
        self._mcp_dispatcher = None
        self._agent = None
        self._agent_key = None
        self._first_use_timer = None
        self._processing_provider = None

    def tr(self, message):
        return QCoreApplication.translate("CartogenAi", message)

    def _warn_about_old_copy(self):
        """Tell the user once per session when a pre-rc25 install ("cartogen-ai") still sits beside this one. Never raises."""
        try:
            from ._module_ownership import legacy_copies
            old = legacy_copies(self.plugin_dir)
            if old:
                message = (self.tr("An older Cartogen AI install is still present (%s). Two copies load together; "
                                   "uninstall or delete the old folder and restart QGIS.") % os.path.basename(old[0]))
                log_warning(message, tag="CartogenAi")
                self.iface.messageBar().pushWarning("Cartogen AI", message)
        except Exception as e:
            log_event("old_copy_check_skipped", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def _check_environment(self):
        """PLAN-053: log what this machine runs (versions only, nothing personal) and tell the user once when it is outside the range the plugin
        was built for. Never raises and never stops the plugin loading: a warning is all this does."""
        try:
            from cartogen_ai.core import environment
            found = environment.detect()
            problems = environment.findings(found)
            log_event("environment", tag="CartogenAi", findings=len(problems), **found)
            message = environment.startup_message(problems)
            if message:
                log_warning(message, tag="CartogenAi")
                self.iface.messageBar().pushWarning("Cartogen AI", message)
        except Exception as e:
            log_event("environment_check_skipped", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def initGui(self):
        log_info("initGui()", tag="CartogenAi")
        try:
            from cartogen_ai.core.ui.accessibility import accessible_names_filter
            self._accessible_names = accessible_names_filter()
            QCoreApplication.instance().installEventFilter(self._accessible_names)
        except Exception as e:
            log_event("accessible_names_filter_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
        self._warn_about_old_copy()
        self._check_environment()
        # icon.svg -- a copy of branding/cartogen-mark.svg, the actual brand mark, not the flat
        # icon.png this replaced. Deliberately copied to the plugin ROOT rather than referencing
        # branding/ directly: plugin_upload.py's EXCLUDE_DIRS excludes the whole branding/
        # folder from the release zip (the guidelines HTML/lockup SVGs genuinely have no
        # runtime function) -- pointing this at branding/cartogen-mark.svg would have silently
        # shipped a plugin with no toolbar icon at all, since QIcon() on a missing path just
        # produces an empty icon rather than raising. icon.svg has a real runtime function
        # (unlike the rest of branding/), so it ships from the root like icon.png always has.
        # Qt loads SVG natively via its SVG icon engine (scales cleanly at any toolbar/HiDPI
        # size). UI/chat redesign workstream, 2026-09-12.
        icon_path = os.path.join(self.plugin_dir, "icon.svg")
        action = QAction(QIcon(icon_path), self.tr("Cartogen AI"), self.iface.mainWindow())
        action.setCheckable(True)
        action.triggered.connect(self.toggle_dock)
        self.iface.addToolBarIcon(action)
        self.iface.addPluginToMenu(self.menu, action)
        self.actions.append(action)
        self.toolbar_action = action
        log_info("toolbar action installed", tag="CartogenAi")

        # PLAN-116 (owner request 2026-12-24, "organize the menu"): Plugins > Cartogen AI is built in groups, top to bottom:
        #   the panel toggle above | Connections..., Settings... (set it up) | Open workflow file..., MCP server (local)... (work with
        #   files and other programs) | Help. The labels are the ones the docs, Help and the hand-test rows already name, so only the order,
        #   the dividers, three QGIS theme icons and the tick on the MCP entry while it runs are new. The order used to follow the order the
        #   entries were added over time (Help sat between Settings and the MCP server).
        self._add_menu_separator()

        # Connections (PLAN-041): the model connection -- API keys, Ollama, a signed-in CLI -- has its own window, reachable here as well
        # as from Settings. It opens the panel first, because choosing a connection also has to refresh the panel's quick-switch dropdown.
        connections_action = QAction(self.tr("Connections..."), self.iface.mainWindow())
        connections_action.triggered.connect(self.show_connections)
        self.iface.addPluginToMenu(self.menu, connections_action)
        self.actions.append(connections_action)

        # Smoke run 2026-12-15 (rows G8, A2, W13): the dock is wider than a small screen and its Settings button sits off the right edge, with no way to reach it; the
        # cards also already told the tester to use Plugins > Cartogen AI > Settings, which did not exist. Same pattern as Connections above.
        settings_action = QAction(_theme_icon("/mActionOptions.svg"), self.tr("Settings..."), self.iface.mainWindow())
        settings_action.triggered.connect(self.show_settings)
        self.iface.addPluginToMenu(self.menu, settings_action)
        self.actions.append(settings_action)

        self._add_menu_separator()

        # PLAN-048 stage 3: open a workflow file someone else made. Person-initiated only; there is deliberately no tool that does this.
        workflow_action = QAction(_theme_icon("/mActionFileOpen.svg"), self.tr("Open workflow file..."), self.iface.mainWindow())
        workflow_action.triggered.connect(self.open_workflow_file)
        self.iface.addPluginToMenu(self.menu, workflow_action)
        self.actions.append(workflow_action)

        # PLAN-034 : a local MCP server (reads at once, changes only after a yes) for other AI clients. Off at every start; a person turns it on here.
        # Ticked while it runs (PLAN-116), because "choose this menu item again to stop it" is what the start dialog tells the person.
        mcp_action = QAction(self.tr("MCP server (local)..."), self.iface.mainWindow())
        mcp_action.setCheckable(True)
        mcp_action.triggered.connect(self.toggle_mcp_server)
        self.iface.addPluginToMenu(self.menu, mcp_action)
        self.actions.append(mcp_action)
        self._mcp_action = mcp_action

        self._add_menu_separator()

        # Help moved here from a permanent 3rd dock tab, per a 2026-09-12 real-session user
        # report: a reference document doesn't need to occupy dock space at all times. The
        # version number itself lives ONLY inside the Help dialog's own content (see
        # show_help() / help_tab_widget.py) -- an earlier version of this also put a disabled
        # "Cartogen AI vX.Y.Z" entry directly in this menu, but direct follow-up feedback the
        # same day said that was one place too many; removed rather than kept as a second,
        # redundant spot. Last in the menu, where QGIS and most desktop programs keep Help.
        help_action = QAction(_theme_icon("/mActionHelpContents.svg"), self.tr("Help"), self.iface.mainWindow())
        help_action.triggered.connect(self.show_help)
        self.iface.addPluginToMenu(self.menu, help_action)
        self.actions.append(help_action)
        self.initProcessing()

        # The agent instance and dock widget are cached/reused across QGIS
        # project switches (see _get_agent()), so without this the chat panel
        # would keep showing the previous project's conversation after the
        # user opens a different .qgz. QgsProject.instance() is a singleton,
        # so it's safe to connect once here.
        project = QgsProject.instance()
        project.readProject.connect(self._on_project_changed)
        project.cleared.connect(self._on_project_changed)
        project.projectSaved.connect(self._on_project_file_named)        # 1.20.1 test run: notes follow a new project's first Save As

        # Deferred rather than called directly here: initGui() runs during QGIS's own plugin
        # load sequence, and popping a modal dialog synchronously inside it risks competing
        # with whatever QGIS itself is still doing at that exact moment. QTimer.singleShot(0)
        # runs it on the next pass of the Qt event loop instead, once QGIS has finished
        # settling -- the same "defer heavy/UI work out of initGui()" caution this codebase
        # already follows elsewhere.
        timer = QTimer(self.iface.mainWindow() if self.iface else None)
        timer.setSingleShot(True)
        timer.timeout.connect(self._maybe_show_first_use_dialogs)
        self._first_use_timer = timer
        timer.start(0)

    def _add_menu_separator(self):
        """A divider between groups in Plugins > Cartogen AI (PLAN-116). A separator QAction is what QGIS's own addPluginToMenu() accepts."""
        separator = QAction(self.iface.mainWindow())
        separator.setSeparator(True)
        self.iface.addPluginToMenu(self.menu, separator)
        self._menu_separators.append(separator)

    def initProcessing(self):
        """Registers Cartogen AI's Processing algorithms with QGIS Processing Framework."""
        if self._processing_provider is None:
            try:
                from cartogen_ai.processing.provider import CartogenProcessingProvider
                self._processing_provider = CartogenProcessingProvider()
                QgsApplication.processingRegistry().addProvider(self._processing_provider)
                log_info("Processing provider registered", tag="CartogenAi")
            except Exception as e:
                log_event("processing_provider_registration_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

        # F18: say once, in the QGIS log, which behaviour-changing settings are on -- a persisted plan-validation
        # gate from an earlier evaluation once made every export fail its first call without anyone knowing why.
        try:
            log_event("startup_settings", **startup_state_fields(QgsSettings().value))
        except Exception as e:
            log_event("startup_settings_log_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def _maybe_show_first_use_dialogs(self):
        """First-use onboarding (role/experience/communication-style profile, real-session
        feature request 2026-09-12) plus Help auto-show (first use, and once again after any
        version update -- clarified via AskUserQuestion the same day). Onboarding runs first
        (a brief, one-time "who are you" moment) and only ever once; Help re-shows on every
        version bump, since that's meant as a lightweight "what's available" refresher, not a
        one-time gate."""
        from cartogen_ai.core.agent import onboarding_profile
        if not onboarding_profile.is_onboarding_completed():
            from cartogen_ai.core.ui.onboarding_dialog import OnboardingDialog
            OnboardingDialog(self.iface.mainWindow()).exec()

        settings = QgsSettings()
        current_version = _read_plugin_version(self.plugin_dir)
        last_shown_version = settings.value(HELP_LAST_SHOWN_VERSION_KEY, "")
        if last_shown_version != current_version:
            self.show_help()
            settings.setValue(HELP_LAST_SHOWN_VERSION_KEY, current_version)
        self._first_use_timer = None
        self._auto_open_dock()

    def _auto_open_dock(self):
        """Opens the panel at startup (default on; Settings > "Open the Cartogen AI panel when QGIS starts").

        The dock is created lazily on the first toolbar click, so QGIS has nothing of ours to restore from its saved window
        layout and, until now, the panel stayed closed after every restart (rc10 smoke test, 2026-10-01: "the plugin should
        load automatically"). Runs after the first-use dialogs, from the same deferred timer, so it never competes with
        QGIS's own startup. No-op when the setting is off or the dock already exists."""
        try:
            if self.dock_widget is not None:
                return
            if not QgsSettings().value(SETTINGS_AUTO_OPEN_DOCK, True, type=bool):
                return
            self.toggle_dock(True)
        except Exception as e:
            log_event("auto_open_of_the_panel_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def _on_project_file_named(self, *_args):
        """The open project was saved, perhaps under a new name: its notes move with it (memory.SpatialMemoryManager.adopt_file_name).
        Haiku run 2026-12-28 (C46A): this used to follow fileNameChanged, which QGIS also sends while it OPENS a project, so the notes of
        the unsaved session were moved into the project being opened, in the middle of QgsProject.read(). Only a save moves them now."""
        if self._agent is not None:
            try:
                self._agent.memory_manager.adopt_file_name()
            except (AttributeError, RuntimeError, OSError) as e:
                log_event("memory_adopt_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def _on_project_changed(self, *_args):
        # #147 (audit F11): first thing, before any reload -- a turn still running for the previous project must stop and must
        # not write into this one (core/agent/project_session.py).
        try:
            from cartogen_ai.core.agent import project_session
            project_session.invalidate()
        except Exception as e:
            log_event("project_session_invalidate_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
        # Haiku run 2026-12-28 (C46A): QGIS closed while it reopened a just-saved project with the panel open. Not reproduced here, but the
        # handlers below changed the layer tree and rebuilt the panel from inside QgsProject.clear()/read(), while QGIS's own layer tree
        # view and canvas were still being updated. They now run once, right after QGIS has finished; a clear followed by a read runs
        # them once. Stopping a running turn (above) stays immediate.
        if not getattr(self, "_project_refresh_pending", False):
            self._project_refresh_pending = True
            QTimer.singleShot(0, self._refresh_after_project_change)

    def _refresh_after_project_change(self):
        self._project_refresh_pending = False
        if getattr(self, "_unloaded", False):
            return
        # F07: repair duplicate/orphan layer-tree nodes saved by rc7 (only removes nodes; see heal_layer_tree).
        try:
            from cartogen_ai.core.agent.map_intelligence import heal_layer_tree
            healed = heal_layer_tree()
            if healed["orphans_removed"] or healed["duplicates_removed"]:
                log_info(f"repaired layer tree: {healed}", tag="CartogenAi")
        except Exception as e:
            log_event("layer_tree_repair_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
        if self._agent is not None:
            try:
                self._agent.reload_chat_history()
            except Exception as e:
                log_event("chat_history_reload_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
        if self.dock_widget is not None:
            try:
                self.dock_widget.refresh_chat_for_project_change()
            except Exception as e:
                log_event("chat_display_refresh_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def unload(self):
        log_info("unload()", tag="CartogenAi")
        self._unloaded = True                    # a project refresh queued before the unload must not touch the removed panel
        if self._accessible_names is not None:
            with contextlib.suppress(Exception):
                QCoreApplication.instance().removeEventFilter(self._accessible_names)
            self._accessible_names = None
        self._stop_mcp_server()
        with contextlib.suppress(Exception):
            from cartogen_ai.core.agent import project_session
            project_session.invalidate()
            project_session.retire_plugin()      # tasks started before this point must not call back into the destroyed UI (#167)
        # Audit F31 (#167): the translator installed in __init__ was never removed, so a reload stacked a second one and the
        # old one outlived the plugin.
        if self.translator is not None:
            try:
                QCoreApplication.removeTranslator(self.translator)
            except Exception as e:
                log_event("removetranslator_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            self.translator = None
        # ...and the script-isolation worker is a child process that otherwise outlives an unload.
        try:
            from cartogen_ai.core.agent.services import script_isolation
            script_isolation.shutdown_worker()
        except Exception as e:
            log_event("isolation_worker_shutdown_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
        if self._first_use_timer is not None:
            with contextlib.suppress(Exception):
                self._first_use_timer.stop()
            self._first_use_timer = None

        with contextlib.suppress(TypeError, RuntimeError):
            project = QgsProject.instance()
            project.readProject.disconnect(self._on_project_changed)
            project.cleared.disconnect(self._on_project_changed)
            project.projectSaved.disconnect(self._on_project_file_named)

        try:
            from cartogen_ai.core.agent.scheduler import get_scheduler
            get_scheduler().stop_all()
        except Exception as e:
            log_event("scheduler_stop_all_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

        if self._processing_provider is not None:
            try:
                QgsApplication.processingRegistry().removeProvider(self._processing_provider)
                log_info("Processing provider removed", tag="CartogenAi")
            except Exception as e:
                log_event("processing_provider_removal_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            self._processing_provider = None

        if self.dock_widget is not None:
            # QGIS-002, 2026-09-13 audit: an in-flight AgentQgsTask used to keep running on
            # its background thread after this point, against a dock widget scheduled for
            # deletion below -- the direct trigger for QGIS-001's finished()-callback crash
            # (a user unloading/reloading the plugin mid-request, e.g. via QGIS's own Plugin
            # Reloader, was a plausible, ordinary way to hit it). Cooperative cancellation
            # (see ChatTabWidget.cancel_active_task's own docstring) -- not guaranteed
            # instant, but stops it from starting its NEXT step against a doomed widget.
            try:
                self.dock_widget.chat_tab_widget.cancel_active_task()
            except Exception as e:
                log_event("cancel_active_task_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            # R34 (task list phase 5, register N26/N27): cancel and wait briefly for the agent task and any abandoned analysis, then drop the
            # main-thread invoker, so no plugin task or Qt object keeps running after unload. Before, unload only asked the active task to stop.
            try:
                from cartogen_ai.core import _background_processing
                from cartogen_ai.core.services import task_runner
                task_runner.shutdown(wait_s=3.0)
                _background_processing.shutdown(wait_s=3.0)
            except Exception as e:
                log_event("background_shutdown_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            try:
                self.iface.removeDockWidget(self.dock_widget)
                self.dock_widget.deleteLater()
            except Exception as e:
                log_event("removedockwidget_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            self.dock_widget = None

        if self._help_dialog is not None:
            try:
                self._help_dialog.close()
                self._help_dialog.deleteLater()
            except Exception as e:
                log_event("closing_help_dialog_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)
            self._help_dialog = None

        # P1 lifecycle bug, 2026-09-20 audit: removePluginMenu/removeToolBarIcon only
        # pull the action out of QGIS's menu/toolbar widgets -- they don't disconnect
        # its triggered signal or destroy the QAction. Actions are parented to
        # iface.mainWindow() (see initGui()), so an undisconnected/undeleted action
        # survives unload as a live child of the main window, keeping this whole
        # CartogenAi instance reachable through its bound triggered slot. Live probe
        # confirmed before this fix: main-window action count and receiver count were
        # unchanged across a real load->unload cycle. disconnect() before deleteLater()
        # so a signal fired during the deletion itself can't still reach the old slot.
        # Dividers go first (PLAN-116): QGIS deletes the Cartogen AI submenu only when it is empty after a removePluginMenu() call,
        # so a divider left until after the last real entry would leave an empty submenu behind.
        for separator in self._menu_separators:
            with contextlib.suppress(RuntimeError):
                self.iface.removePluginMenu(self.menu, separator)
                separator.deleteLater()
        self._menu_separators = []
        self._mcp_action = None
        for action in self.actions:
            self.iface.removePluginMenu(self.menu, action)
            self.iface.removeToolBarIcon(action)
            with contextlib.suppress(TypeError, RuntimeError):
                action.triggered.disconnect()
            action.deleteLater()
        self.actions = []
        self.toolbar_action = None

    def _get_agent(self):
        from cartogen_ai.infrastructure.auth import CredentialManager, credential_fingerprint
        settings = QgsSettings()
        from cartogen_ai.infrastructure.settings_keys import normalize_provider
        # The provider the chip and Connections show (both normalize the setting). A saved CLI provider with the CLI switch off used to
        # build its fingerprint from the raw value, so the panel and the agent could name different providers (Haiku run 2026-12-28).
        provider = normalize_provider(settings.value("cartogen_ai/provider", "openrouter"))
        key = CredentialManager.get_credential(provider)
        agent_hash = credential_fingerprint(provider, key)

        if self._agent is None or getattr(self, "_agent_key", None) != agent_hash:
            try:
                from cartogen_ai.core.agent.agent_orchestrator import CartogenAi as AgentCore
                self._agent = AgentCore()
                self._agent_key = agent_hash
            except Exception as e:
                log_exception_frames("agent_init_failed", e, tag="CartogenAi")
                self._agent = None
                self._agent_key = None
                return None
        return self._agent

    def _ensure_dock(self):
        """Returns (ok, just_created). just_created matters to toggle_dock:
        iface.addDockWidget() makes a newly added dock visible immediately, so
        the caller must not then run its normal visible->hide toggle check
        against a dock that only just appeared -- that was the actual cause of
        needing two clicks after a fresh install (click 1 created-and-then-
        immediately-hid the panel; click 2 was what actually showed it)."""
        if self.dock_widget is not None:
            return True, False
        try:
            from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
            log_info("creating dock widget...", tag="CartogenAi")
            self.dock_widget = CartogenAiDockWidget(
                agent_provider=self._get_agent,
                parent=self.iface.mainWindow(),
            )
            # Connected before addDockWidget so it also catches the initial
            # visibility change addDockWidget itself triggers, not just later
            # user-driven show()/hide() calls.
            self.dock_widget.visibilityChanged.connect(self._on_dock_visibility)
            self.dock_widget.helpRequested.connect(self.show_help)          # the header's Settings menu > Help (UI-04)
            self.iface.addDockWidget(_dock_area_right(), self.dock_widget)
            log_info("dock widget added to right area", tag="CartogenAi")
            return True, True
        except Exception as e:
            log_exception_frames("ensure_dock_failed", e, tag="CartogenAi")
            self.iface.messageBar().pushWarning(
                "Cartogen AI",
                f"Failed to open panel: {e}",
            )
            return False, False

    def show_settings(self):
        ok, _just_created = self._ensure_dock()
        if not ok:
            return
        self.dock_widget.show()
        self.dock_widget.raise_()
        self.dock_widget.open_settings()

    def show_connections(self):
        ok, _just_created = self._ensure_dock()
        if not ok:
            return
        self.dock_widget.show()
        self.dock_widget.raise_()
        self.dock_widget.open_connections()

    def _stop_mcp_server(self):
        if self._mcp_server is not None:
            with contextlib.suppress(Exception):
                self._mcp_server.stop()
        self._mcp_server = None
        self._mcp_dispatcher = None

    def toggle_mcp_server(self, *_args):
        """The menu entry's slot: start or stop the server, then set the entry's tick to what is really running (PLAN-116) -- a cancelled
        start or a failed one must not leave it ticked, since Qt ticks a checkable action before the slot runs."""
        try:
            self._toggle_mcp_server()
        finally:
            self._sync_mcp_action()

    def _sync_mcp_action(self):
        if self._mcp_action is not None:
            with contextlib.suppress(RuntimeError):
                self._mcp_action.setChecked(bool(self._mcp_server is not None and self._mcp_server.running))

    def _toggle_mcp_server(self):
        """Starts or stops the local MCP server (PLAN-034). Starting needs a yes to a plain warning; the address and the one-time token are shown once
        and are not saved anywhere. Reads run at once; every change a client asks for waits for a yes in a dialog (core/ui/mcp_approval.py)."""
        from qgis.PyQt.QtWidgets import QApplication, QMessageBox
        if self._mcp_server is not None and self._mcp_server.running:
            self._stop_mcp_server()
            self.iface.messageBar().pushInfo("Cartogen AI", self.tr("MCP server stopped."))
            return
        answer = QMessageBox.question(
            self.iface.mainWindow(), self.tr("Start the MCP server?"),
            self.tr("This lets another AI program on THIS computer (for example Claude Code or Claude Desktop) work with your open QGIS project.\n\n"
                    "It can look at layer names, field names, feature counts, numeric statistics, extents, metadata and QA status; layers marked "
                    "RESTRICTED or SENSITIVE are never returned. Whatever it reads is sent to that program's own AI service.\n\n"
                    "It can also ask to run a short list of analysis and styling tools. Each of those asks YOU first, every time, and nothing runs "
                    "unless you press Allow once. Cartogen AI's Undo does not cover those changes.\n\nIt stops when you choose this menu item again "
                    "or close QGIS. Start it?"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        from cartogen_ai.core.agent.mcp_server import McpServer
        from cartogen_ai.core.agent.tool_dispatcher import ToolDispatcher
        dispatcher = ToolDispatcher(None)          # created here, on the main thread, so its slots run here

        def run_on_main(func, arg):
            result = []
            dispatcher.request_callable.emit(func, arg, result)
            return result[0] if result else None

        from cartogen_ai.core.ui import mcp_approval
        server = McpServer(run_on_main, approve=lambda name, text: mcp_approval.ask(self.iface.mainWindow(), name, text))
        try:
            url = server.start()
        except OSError as e:
            QMessageBox.warning(self.iface.mainWindow(), self.tr("MCP server"), self.tr("Could not start the server: %s") % e)
            return
        self._mcp_server, self._mcp_dispatcher = server, dispatcher
        command = f'claude mcp add --transport http cartogen {url} --header "Authorization: Bearer {server.token}"'
        box = QMessageBox(self.iface.mainWindow())
        box.setWindowTitle(self.tr("MCP server running"))
        box.setText(self.tr("Address: %s\n\nThe token below works only until you stop the server or close QGIS. Do not share it.") % url)
        box.setInformativeText(self.tr("For Claude Code, run:\n\n%s") % command)
        copy_button = box.addButton(self.tr("Copy command"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() == copy_button:
            QApplication.clipboard().setText(command)

    def open_workflow_file(self):
        """Opens a shared workflow file (PLAN-048): pick the file, see it checked, read every step, map its layer roles to your own layers, then Run.
        The file is validated before anything is shown and nothing runs until the Run button; the chat then runs the steps through the usual gates."""
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        path, _filter = QFileDialog.getOpenFileName(self.iface.mainWindow(), self.tr("Open a workflow file"), "",
                                                    self.tr("Cartogen workflow (*.cgworkflow.json);;JSON (*.json)"))
        if not path:
            return
        from cartogen_ai.core import tool_operations
        from cartogen_ai.core.agent import workflow_file
        from cartogen_ai.core.agent.tools.registry import TOOLS_SCHEMA
        from cartogen_ai.core.agent.tools.workflow_file_tools import project_layers
        from cartogen_ai.core.ui.workflow_import_dialog import WorkflowImportDialog
        try:
            if os.path.getsize(path) > workflow_file.MAX_BYTES:
                raw = None
            else:
                with open(path, "rb") as fh:
                    raw = fh.read()
        except OSError as e:
            QMessageBox.warning(self.iface.mainWindow(), self.tr("Workflow file"), self.tr("Could not read the file: %s") % e)
            return
        if raw is None:
            document, problems, warnings = None, [f"The file is larger than {workflow_file.MAX_BYTES:,} bytes."], []
        else:
            document, problems, warnings = workflow_file.validate(raw, workflow_file.schemas_from(TOOLS_SCHEMA), tool_operations.get_tool_operation_type)
        dialog = WorkflowImportDialog(self.iface.mainWindow(), os.path.basename(path), document, problems, warnings, project_layers(),
                                      tool_operations.get_tool_operation_type)
        if not dialog.exec() or document is None:
            return
        ok, _just_created = self._ensure_dock()
        if not ok:
            return
        self.dock_widget.show()
        self.dock_widget.raise_()
        self.dock_widget.run_workflow(document, dialog.mapping(), dialog.start_at())

    def show_help(self):
        """Opens Help in its own dialog rather than the dock -- independent of whether the
        dock has ever been created, and of the dock's own lifecycle (a dock the user has
        hidden shouldn't need to be shown just to read Help). Non-modal (exec() would block
        the rest of QGIS) and reused across clicks rather than rebuilt each time, matching
        how the toolbar toggle/dock_widget pattern above avoids recreating widgets."""
        if self._help_dialog is None:
            from cartogen_ai.core.ui.help_tab_widget import HelpTabWidget
            version = _read_plugin_version(self.plugin_dir)
            dialog = QDialog(self.iface.mainWindow())
            dialog.setWindowTitle(self.tr("Cartogen AI Help"))
            dialog.resize(520, 560)
            layout = QVBoxLayout(dialog)
            layout.addWidget(HelpTabWidget(parent=dialog, version=version))
            self._help_dialog = dialog
        self._help_dialog.show()
        self._help_dialog.raise_()
        self._help_dialog.activateWindow()

    def _on_dock_visibility(self, visible):
        if self.toolbar_action is not None:
            self.toolbar_action.setChecked(visible)

    def toggle_dock(self, checked=False):
        log_info(f"toggle_dock(checked={checked})", tag="CartogenAi")
        ok, just_created = self._ensure_dock()
        if not ok:
            if self.toolbar_action is not None:
                self.toolbar_action.setChecked(False)
            return

        if just_created:
            # Already visible from addDockWidget -- just make sure it's on
            # top and the toolbar button reflects that, don't toggle it.
            self.dock_widget.show()
            self.dock_widget.raise_()
            if self.toolbar_action is not None:
                self.toolbar_action.setChecked(True)
            return

        if self.dock_widget.isVisible():
            self.dock_widget.hide()
        else:
            self.dock_widget.show()
            self.dock_widget.raise_()
