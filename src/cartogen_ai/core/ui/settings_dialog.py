
from qgis.PyQt.QtCore import Qt, pyqtSignal, QCoreApplication
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QApplication,
    QLineEdit, QComboBox, QFormLayout, QDialogButtonBox, QWidget, QCheckBox, QHBoxLayout, QPushButton, QSpinBox,
    QScrollArea, QFrame, QToolButton, QPlainTextEdit, QMessageBox,
)
from qgis.core import QgsSettings

from ..agent.agent_orchestrator import DEFAULT_TURN_TOKEN_BUDGET
from ..agent.chat_persistence import PERSIST_DEFAULT, PERSIST_SETTING_KEY
from ..agent.memory import PERSIST_PROJECT_MEMORY_KEY

from ..models.model_view import SCHEMA_DISCLOSURE
from ..personas.selection import write_selection
from ..services.prompt_refiner import PROMPT_REFINEMENT_ENABLED_KEY, PROMPT_PREVIEW_ENABLED_KEY, get_persona_selection
from .persona_picker import PersonaPicker
from .chat_formatting import build_dock_stylesheet, readable_colour, BRAND_TEAL
from ...infrastructure.settings_keys import (
    SETTINGS_API_TRACE_ENABLED,
    SETTINGS_EVIDENCE_ENABLED,
    SETTINGS_PROVIDER as PROVIDER_KEY,
    normalize_provider,
    SETTINGS_PROJECT_INSPECTOR_ENABLED as PROJECT_INSPECTOR_ENABLED_KEY,
    SETTINGS_PLAN_VALIDATION_GATE_ENABLED as PLAN_VALIDATION_GATE_ENABLED_KEY,
    SETTINGS_EGRESS_GATE_MODE as EGRESS_GATE_MODE_KEY,
    SETTINGS_EGRESS_GATE_STRICT as EGRESS_GATE_STRICT_KEY,
    SETTINGS_MODEL_SCRIPTS_ENABLED as MODEL_SCRIPTS_ENABLED_KEY,
    SETTINGS_MODEL_SCRIPTS_IN_PROTECTED as MODEL_SCRIPTS_IN_PROTECTED_KEY,
    SETTINGS_PROXY_BLOCKS_INTERNAL as PROXY_BLOCKS_INTERNAL_KEY,
    SETTINGS_MAX_TOOL_ITERATIONS as MAX_TOOL_ITERATIONS_KEY,
    SETTINGS_MAX_TURN_TOKENS as MAX_TURN_TOKENS_KEY,
    SETTINGS_LAYOUT_MASTHEAD_COLOR as LAYOUT_MASTHEAD_COLOR_KEY,
    SETTINGS_LAYOUT_DISCLAIMER_ENABLED as LAYOUT_DISCLAIMER_ENABLED_KEY,
    SETTINGS_LAYOUT_DISCLAIMER_TEXT as LAYOUT_DISCLAIMER_TEXT_KEY,
    SETTINGS_AUTO_OPEN_DOCK as AUTO_OPEN_DOCK_KEY,
    SETTINGS_LOCAL_DATA_ASK_ABOVE_MB as LOCAL_DATA_ASK_ABOVE_MB_KEY,
    SETTINGS_OVERPASS_MIRRORS as OVERPASS_MIRRORS_KEY,
)
from .connections_catalog import PROVIDERS, _CLI_PROVIDERS
from .theme_palette import extract_theme_palette as _extract_theme_palette
from ..logger import log_event


class CartogenAiSettingsDialog(QDialog):
    # Emitted when the Connections window, opened from here, is saved. The Connections window writes the chosen connection to the settings itself, so the
    # panel's dropdown must follow even if this Settings window is then cancelled (hand run 2026-11-04, rows A2/A3: Connections said Claude Code, the panel
    # still showed Codex CLI, because the dock refreshed only when Settings itself was accepted).
    connection_saved = pyqtSignal()

    def __init__(self, parent=None, focus=None):
        super().__init__(parent)
        self.setWindowTitle(QCoreApplication.translate("CartogenAI", "Cartogen AI — Settings"))
        self.setMinimumWidth(420)
        self.settings = QgsSettings()
        self._collapsibles = []
        self.init_ui()
        if focus == "privacy":            # the dock header's data-location status opens Settings at the data-protection setting (UI-05)
            self._scroll_area.ensureWidgetVisible(self.egress_gate_mode_combo)
            self.egress_gate_mode_combo.setFocus()

    def init_ui(self):

        # Real live report, 2026-09-15: "the setting window unable to save NASA free Api key,
        # and the window is too long can not press ok or cancel" -- confirmed via screenshot.
        # Every field used to go straight into one QVBoxLayout on the dialog itself, so the
        # dialog auto-sized to fit ALL of it (account row, provider picker, privacy note, the
        # per-provider key/model page, the FIRMS key, 4 checkboxes, persona picker, profile
        # button) with nothing capping its height -- on a screen too short for that (a laptop, or
        # a QGIS window not maximized), the bottom of the dialog -- OK/Cancel -- ends up entirely
        # off-screen with no way to reach it, so the FIRMS key the user typed could never
        # actually be saved: accept() only runs when OK is clicked. Fixed by putting everything
        # except the button row inside a QScrollArea, and keeping the button row fixed outside
        # it in its own outer layout, so OK/Cancel always stay reachable regardless of content
        # height or screen size.
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll_area = self._scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        scroll_area.setWidget(content)
        outer_layout.addWidget(scroll_area)

        screen = QApplication.primaryScreen()
        if screen is not None:
            self.setMaximumHeight(max(300, int(screen.availableGeometry().height() * 0.85)))


        self._add_connection_row(layout)
        self._create_section_columns()
        self._build_behaviour_and_history_options()
        self._build_experimental_options()
        self._build_limits_and_layout_options()
        self._build_cloud_data_protection()
        self._assemble_sections(layout)
        self._add_buttons_and_style(outer_layout)

    def _add_connection_row(self, layout):
        """The row that says which connection is in use and opens the Connections window."""
        # The connections (hosted API keys, Ollama, a CLI login, NASA FIRMS) have their own window since PLAN-041; this row says which one
        # is in use and opens it. Choosing a connection is saved by that window's own OK, not by this window's.
        connection_row = QHBoxLayout()
        self.connection_summary_label = QLabel()
        self.connection_summary_label.setWordWrap(True)
        self.connection_summary_label.setStyleSheet("font-size: 9pt;")
        connection_row.addWidget(self.connection_summary_label, 1)
        self.open_connections_button = QPushButton(QCoreApplication.translate("CartogenAI", "Connections…"))
        self.open_connections_button.setToolTip(QCoreApplication.translate("CartogenAI", "API keys, models, Ollama, and signed-in CLIs such as Claude Code or Codex."))
        self.open_connections_button.clicked.connect(self._open_connections)
        connection_row.addWidget(self.open_connections_button)
        layout.addLayout(connection_row)
        self._update_connection_summary()


    def _create_section_columns(self):
        """The empty column of widgets each numbered section will hold; the build methods below fill them."""
        # PLAN-039 slice 2: the old "03 What gets kept and shown" mixed privacy, behaviour, print-layout and diagnostic settings, and put
        # the cloud data protection gate (the most consequential switch here) below the print-layout colour. Widgets are still built where
        # they always were; each goes into the column of the section it belongs to, and the sections are laid out in order below.
        privacy_gate_col = QVBoxLayout()
        privacy_keep_col = QVBoxLayout()
        behaviour_col = QVBoxLayout()
        experimental_col = QVBoxLayout()
        layouts_col = QVBoxLayout()
        diag_col = QVBoxLayout()
        layout_form = QFormLayout()
        self._privacy_gate_col = privacy_gate_col
        self._privacy_keep_col = privacy_keep_col
        self._behaviour_col = behaviour_col
        self._experimental_col = experimental_col
        self._layouts_col = layouts_col
        self._diag_col = diag_col
        self._layout_form = layout_form


    def _build_behaviour_and_history_options(self):
        """What is saved into the project, the diagnostic recording switches, and the prompt options."""
        privacy_keep_col = self._privacy_keep_col
        behaviour_col = self._behaviour_col
        diag_col = self._diag_col
        # S2: opt-in, default OFF -- chat history used to always be written
        # into the project (.qgz) file with no way to turn it off. A project
        # file is a shareable artifact (emailed, committed, uploaded), so
        # saving the conversation into it by default risked carrying
        # sensitive content (humanitarian incident/security details, internal
        # notes) along with the map without the user ever choosing that.
        self.auto_open_dock_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Open the Cartogen AI panel when QGIS starts"))
        self.auto_open_dock_checkbox.setChecked(bool(self.settings.value(AUTO_OPEN_DOCK_KEY, True, type=bool)))
        behaviour_col.addWidget(self.auto_open_dock_checkbox)

        self.persist_history_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Save the conversation in the project file"))
        self.persist_history_checkbox.setChecked(
            bool(self.settings.value(PERSIST_SETTING_KEY, PERSIST_DEFAULT, type=bool)))
        self.persist_history_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "On by default. The full conversation for this project is saved inside its .qgz file and kept "
            "for the life of the project, so it is still there -- and exportable -- next time you open it "
            "(very long projects are bounded; the oldest messages are dropped first). The project file "
            "may be shared, emailed, or committed elsewhere, and the conversation travels with it: turn "
            "this off for projects that discuss sensitive material. Turning it off deletes what this project "
            "already holds, after asking you first.")
        )
        privacy_keep_col.addWidget(self.persist_history_checkbox)

        # GDPR review finding F6 (docs/GDPR_COMPLIANCE_REVIEW.docx): project-scoped
        # memory notes had no equivalent opt-in at all -- always written to a sidecar
        # .sqlite file next to the project and a QgsProject custom property embedded
        # in the .qgz, both shareable artifacts, same risk as chat history above.
        self.persist_project_memory_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Save project notes/memory in the project file and sidecar database"))
        self.persist_project_memory_checkbox.setChecked(
            bool(self.settings.value(PERSIST_PROJECT_MEMORY_KEY, False, type=bool))
        )
        self.persist_project_memory_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, project-scoped AI memory notes are saved inside this project's .qgz file and a "
            "sidecar .sqlite database next to it, so they're still there next time you open it. Both "
            "files may be shared, emailed, or committed elsewhere -- the notes travel with them. "
            "Turning this off does not remove notes already saved from before this was disabled.")
        )
        privacy_keep_col.addWidget(self.persist_project_memory_checkbox)

        self.evidence_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Save an evidence folder for each request (testing and review)"))
        self.evidence_checkbox.setChecked(bool(self.settings.value(SETTINGS_EVIDENCE_ENABLED, False, type=bool)))
        self.evidence_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, every request writes a folder 'cartogen_evidence/<time>_<n>' next to the project (or in the QGIS profile "
            "folder for an unsaved project) holding the request, every tool call with its REAL arguments and results, timings, the "
            "layers created, the final reply, a map-canvas screenshot and copies of any files written, with SHA-256 hashes. "
            "Unlike the logs, this includes raw values such as coordinates and attribute data, so do not share the folder "
            "without checking it. Nothing is uploaded. Off by default."))
        diag_col.addWidget(self.evidence_checkbox)

        self.api_trace_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Record every model request and reply to a local folder (diagnostics)"))
        self.api_trace_checkbox.setChecked(bool(self.settings.value(SETTINGS_API_TRACE_ENABLED, False, type=bool)))
        self.api_trace_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, every call to the model provider is written as one line to 'api_calls_<date>.jsonl' in a private folder of your "
            "QGIS user profile ('<profile>/cartogen_ai/api_trace', readable by your account only), not next to your project. It holds the "
            "system instruction (kept once per distinct text), the messages sent, the tool names offered, the reply and the token usage: "
            "RAW text, including layer and field names, attribute values and tool results, so do not share the folder. Files older than "
            "7 days are deleted each time a trace starts; delete the folder yourself to purge it at once. Nothing is uploaded. "
            "Off by default. Use tools/summarize_api_trace.py to read it."))
        diag_col.addWidget(self.api_trace_checkbox)

        # Roadmap feature per docs/archive/PROMPT_REFINEMENT_LAYER_SPEC.md -- opt-in,
        # default OFF (§9: the spec's own honest cost tradeoff in §8 means
        # this shouldn't silently change every user's per-message cost
        # profile until real usage data justifies flipping the default).
        self.prompt_refinement_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Suggest clarified prompt rewrites before sending"))
        self.prompt_refinement_checkbox.setChecked(
            bool(self.settings.value(PROMPT_REFINEMENT_ENABLED_KEY, False, type=bool))
        )
        self.prompt_refinement_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, a longer or ambiguous message shows two AI-rewritten alternatives to pick "
            "from, edit, or skip before it's sent. Off by default -- this adds one small extra "
            "API call per refined message (roughly 300-650 tokens, see "
            "docs/archive/API_COST_OPTIMIZATION_REVIEW.md and docs/archive/PROMPT_REFINEMENT_LAYER_SPEC.md §8).")
        )
        behaviour_col.addWidget(self.prompt_refinement_checkbox)

        # Default ON, unlike the checkbox above: this one costs nothing (it
        # renders text that has already been composed locally) and exists so
        # that the register's enrichment -- assumed defaults, attachment
        # handling, the task directive added to the system prompt -- is never
        # applied to a message without the user seeing it first.
        self.prompt_preview_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Show the prompt and reasoning before sending"))
        self.prompt_preview_checkbox.setChecked(
            bool(self.settings.value(PROMPT_PREVIEW_ENABLED_KEY, True, type=bool))
        )
        self.prompt_preview_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, a message that matches a task in the Humanitarian Mapping Task Register "
            "shows the exact text that will be sent -- including any values assumed on your "
            "behalf and what each attached file will be read as -- with the reasoning behind "
            "it, before anything reaches the API. No extra API call. On by default.")
        )
        behaviour_col.addWidget(self.prompt_preview_checkbox)


    def _build_experimental_options(self):
        """The two opt-in experimental switches."""
        experimental_col = self._experimental_col
        # IMPLEMENTATION_TRACKER.md §1.5, option (b), narrow experiment -- opt-in, default OFF.
        # Same "don't silently change every user's cost/friction profile" reasoning as the
        # refinement checkbox above: this adds project layout/theme/metadata info to every
        # system prompt when on -- see project_inspector.py's module docstring.
        self.project_inspector_checkbox = QCheckBox(
            QCoreApplication.translate("CartogenAI", "Include print layouts, map themes, and project metadata in context")
        )
        self.project_inspector_checkbox.setChecked(
            bool(self.settings.value(PROJECT_INSPECTOR_ENABLED_KEY, False, type=bool))
        )
        self.project_inspector_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, the assistant sees this project's saved print layouts, map themes, and "
            "title/abstract/author/keywords metadata on every turn, without needing a separate "
            "tool call to look them up. Off by default -- this is a narrow, experimental "
            "addition (IMPLEMENTATION_TRACKER.md §1.5) that adds a small amount of extra prompt "
            "content on every turn, whether or not the current request needs it.")
        )
        experimental_col.addWidget(self.project_inspector_checkbox)

        # IMPLEMENTATION_TRACKER.md §1.6, option (b), narrow experiment -- opt-in, default OFF.
        # Same "don't silently change every user's cost/friction profile" reasoning as the
        # refinement checkbox above: this adds one extra required tool call (create_plan)
        # before any DELETE/PUBLISH-classified tool -- see plan_gate.py's module docstring.
        self.plan_validation_gate_checkbox = QCheckBox(
            QCoreApplication.translate("CartogenAI", "Require a stated plan before destructive or export/report actions")
        )
        self.plan_validation_gate_checkbox.setChecked(
            bool(self.settings.value(PLAN_VALIDATION_GATE_ENABLED_KEY, False, type=bool))
        )
        self.plan_validation_gate_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on, the assistant must state a plan (create_plan) before removing a layer, "
            "replacing the project, running a script, or exporting/printing/reporting anything -- "
            "once per turn, not before every individual call. Off by default -- this is a narrow, "
            "experimental safety gate (IMPLEMENTATION_TRACKER.md §1.6) that adds friction to "
            "exactly the operation types that already carry the most real-world consequence if "
            "wrong, at the cost of one extra tool call before the first one of them each turn.")
        )
        experimental_col.addWidget(self.plan_validation_gate_checkbox)


    def _build_limits_and_layout_options(self):
        """Request limits, download size and the print-layout look."""
        behaviour_col = self._behaviour_col
        layouts_col = self._layouts_col
        layout_form = self._layout_form
        # rc7 smoke test F10/F22: limits that keep one request's cost and download size in the user's hands.
        limits_form = QFormLayout()
        self.max_tool_iterations_spin = QSpinBox()
        self.max_tool_iterations_spin.setRange(1, 100)
        self.max_tool_iterations_spin.setValue(self._int_setting(MAX_TOOL_ITERATIONS_KEY, 20, 1, 100))
        self.max_tool_iterations_spin.setToolTip(
            QCoreApplication.translate("CartogenAI", "The most tool-call rounds one request may use before the assistant stops and says so. Default 20."))
        limits_form.addRow(QCoreApplication.translate("CartogenAI", "Max tool-call rounds per request:"), self.max_tool_iterations_spin)
        self.max_turn_tokens_spin = QSpinBox()
        self.max_turn_tokens_spin.setRange(0, 5_000_000)
        self.max_turn_tokens_spin.setSingleStep(10_000)
        self.max_turn_tokens_spin.setSpecialValueText("no limit")
        self.max_turn_tokens_spin.setValue(self._int_setting(MAX_TURN_TOKENS_KEY, DEFAULT_TURN_TOKEN_BUDGET, 0, 5_000_000))
        self.max_turn_tokens_spin.setToolTip(
            QCoreApplication.translate("CartogenAI", "Stops a request once the model calls in it have used this many tokens (input + output; input the provider served from its cache counts at 10 percent). "
            "0 = no limit. The default (450,000) is a provisional guardrail from observed use, not an optimum; the chat footer shows what each request used, so you can pick a number from real use."))
        limits_form.addRow(QCoreApplication.translate("CartogenAI", "Max tokens per request:"), self.max_turn_tokens_spin)
        self.layout_masthead_edit = QLineEdit()
        self.layout_masthead_edit.setPlaceholderText(QCoreApplication.translate("CartogenAI", "#1f2d3a (default slate)"))
        self.layout_masthead_edit.setMaxLength(7)
        self.layout_masthead_edit.setText(str(self.settings.value(LAYOUT_MASTHEAD_COLOR_KEY, "") or ""))
        self.layout_masthead_edit.setToolTip(
            QCoreApplication.translate("CartogenAI", "Title-bar colour on exported print layouts, as #rrggbb. Empty or invalid = the default slate. "
            "Light colours automatically get dark title text."))
        layout_form.addRow(QCoreApplication.translate("CartogenAI", "Print layout title colour:"), self.layout_masthead_edit)
        self.layout_disclaimer_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Add a boundary / data-sensitivity line to the footer of print layouts"))
        self.layout_disclaimer_checkbox.setChecked(bool(self.settings.value(LAYOUT_DISCLAIMER_ENABLED_KEY, True, type=bool)))
        layout_form.addRow(QCoreApplication.translate("CartogenAI", "Layout disclaimer:"), self.layout_disclaimer_checkbox)
        self.layout_disclaimer_edit = QLineEdit()
        self.layout_disclaimer_edit.setMaxLength(300)
        self.layout_disclaimer_edit.setPlaceholderText(QCoreApplication.translate("CartogenAI", "empty = the standard Cartogen AI disclaimer; enter your organisation's wording here"))
        self.layout_disclaimer_edit.setText(str(self.settings.value(LAYOUT_DISCLAIMER_TEXT_KEY, "") or ""))
        self.layout_disclaimer_edit.setToolTip(
            QCoreApplication.translate("CartogenAI", "The exact boundary and data-sensitivity wording your organisation requires on a published map. "
            "Empty uses the standard Cartogen AI disclaimer (about four lines). Keep your own to a few lines: the footer grows to fit, taking height from the bottom of the map, but the space on the page is limited."))
        layout_form.addRow(QCoreApplication.translate("CartogenAI", "Disclaimer wording:"), self.layout_disclaimer_edit)
        self.local_data_ask_spin = QSpinBox()
        self.local_data_ask_spin.setRange(0, 100_000)
        self.local_data_ask_spin.setSuffix(QCoreApplication.translate("CartogenAI", " MB"))
        self.local_data_ask_spin.setSpecialValueText("always ask")
        self.local_data_ask_spin.setValue(self._int_setting(LOCAL_DATA_ASK_ABOVE_MB_KEY, 50, 0, 100_000))
        self.local_data_ask_spin.setToolTip(
            QCoreApplication.translate("CartogenAI", "Downloads larger than this (or of unknown size, or on a metered connection) ask you first. "
            "Default 50 MB; 'always ask' asks for every download."))
        limits_form.addRow(QCoreApplication.translate("CartogenAI", "Ask before downloads larger than:"), self.local_data_ask_spin)
        self.overpass_mirrors_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Try backup OpenStreetMap servers when the main one is busy"))
        self.overpass_mirrors_checkbox.setChecked(self.settings.value(OVERPASS_MIRRORS_KEY, True, type=bool))
        self.overpass_mirrors_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "OpenStreetMap's main data server sometimes answers 'busy' or 'bad gateway'. When this is on, the plugin tries two public backup servers "
            "(overpass.kumi.systems and overpass.private.coffee) after the main one fails, and the area you asked about is sent to whichever answers. "
            "Turn it off to send OpenStreetMap queries to the main server only: a busy server then means an error instead of a retry elsewhere."))
        limits_form.addRow(QCoreApplication.translate("CartogenAI", "Backup servers:"), self.overpass_mirrors_checkbox)
        behaviour_col.addLayout(limits_form)
        layouts_col.addLayout(layout_form)


    def _build_cloud_data_protection(self):
        """The cloud data protection gate and the model-written scripts switch."""
        privacy_gate_col = self._privacy_gate_col
        # Cloud-provider egress gate (docs/OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md) -- OFF by
        # default. A safeguard against ACCIDENTS: the setting lives in this user's own QgsSettings,
        # so it does not stop someone determined to bypass it (see egress_gate.py's docstring).
        egress_form = QFormLayout()
        self.egress_gate_mode_combo = QComboBox()
        self.egress_gate_mode_combo.addItem(QCoreApplication.translate("CartogenAI", "Off"), "off")
        self.egress_gate_mode_combo.addItem(QCoreApplication.translate("CartogenAI", "Warn only"), "warn")
        self.egress_gate_mode_combo.addItem(QCoreApplication.translate("CartogenAI", "Block"), "enforce")
        egress_index = self.egress_gate_mode_combo.findData(
            self.settings.value(EGRESS_GATE_MODE_KEY, "warn")
        )
        self.egress_gate_mode_combo.setCurrentIndex(egress_index if egress_index >= 0 else 0)
        self.egress_gate_mode_combo.setToolTip(
            QCoreApplication.translate("CartogenAI", "Protects layers you have tagged RESTRICTED or SENSITIVE (and layers derived from "
            "them) from being sent to a cloud AI provider. 'Block' stops the tool call; 'Warn "
            "only' lets it run and tells you. It only applies while a cloud provider is selected "
            "-- a local Ollama server on this machine or your own network is never restricted. "
            "Warn only by default for a new profile (it speaks up only about layers you tagged). This guards against mistakes, not against someone determined to "
            "bypass it. See SECURITY.md, 'DPIA determination and deployment constraints'.")
        )
        egress_form.addRow(QCoreApplication.translate("CartogenAI", "Cloud data protection:"), self.egress_gate_mode_combo)
        self.model_scripts_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Allow the assistant to run scripts it writes"))
        self.model_scripts_checkbox.setChecked(str(self.settings.value(MODEL_SCRIPTS_ENABLED_KEY, True)).lower() not in ("false", "0"))
        self.model_scripts_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "When on (the default), the assistant may write a PyQGIS script and run it in a separate process with a restricted namespace. "
            "That is process separation, not an operating-system sandbox: the script runs as your user account. Untick it for sensitive "
            "projects; the assistant then uses its dedicated tools only. See SECURITY.md, section 1b."))
        egress_form.addRow(QCoreApplication.translate("CartogenAI", "Model-written scripts:"), self.model_scripts_checkbox)
        # R20 (owner decision 2026-12-26): off by default in a project with a RESTRICTED or SENSITIVE layer.
        self.model_scripts_protected_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Also in projects with protected layers"))
        self.model_scripts_protected_checkbox.setChecked(
            str(self.settings.value(MODEL_SCRIPTS_IN_PROTECTED_KEY, False)).lower() in ("true", "1"))
        self.model_scripts_protected_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "Off by default: in a project where any layer is tagged RESTRICTED or SENSITIVE (or comes from "
            "such a layer), the assistant does not run scripts it writes and uses its dedicated tools only. Tick it to allow scripts there too."))
        self.model_scripts_protected_checkbox.setEnabled(self.model_scripts_checkbox.isChecked())
        self.model_scripts_checkbox.toggled.connect(self.model_scripts_protected_checkbox.setEnabled)
        egress_form.addRow("", self.model_scripts_protected_checkbox)
        # R30: behind a proxy, a download address the assistant named is refused until this is ticked.
        self.proxy_policy_checkbox = QCheckBox(QCoreApplication.translate("CartogenAI", "Our proxy blocks internal addresses"))
        self.proxy_policy_checkbox.setChecked(str(self.settings.value(PROXY_BLOCKS_INTERNAL_KEY, False)).lower() in ("true", "1"))
        self.proxy_policy_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "Only matters when QGIS or the system uses a network proxy. Then the proxy, not Cartogen, decides "
            "which machine a download address reaches, so a file address the assistant names is refused unless your administrator "
            "confirms that the proxy refuses internal and cloud-metadata addresses. Tick it only with that confirmation."))
        egress_form.addRow(QCoreApplication.translate("CartogenAI", "Network proxy:"), self.proxy_policy_checkbox)
        privacy_gate_col.addLayout(egress_form)

        # Decision 1 of docs/OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md §7's six deployment
        # decisions, recorded 2026-09-28: the code default stays Off (reversible, no surprise
        # for a fresh install), but a deployment that has completed the DPIA sign-off for
        # protection/incident/displacement data should not stay on that default -- surfaced as
        # guidance here rather than auto-switched, matching this project's existing
        # document-don't-silently-decide pattern for the Ollama-only posture (SECURITY.md).
        egress_recommendation = QLabel(
            QCoreApplication.translate("CartogenAI", "Recommended: set this to “Block” once your deployment has completed the "
            "DPIA sign-off for protection, incident, or displacement data (see SECURITY.md, "
            "“DPIA determination and deployment constraints”). Warn only is the default for a new "
            "profile: it changes nothing until you tag a layer. This plugin cannot detect on its own "
            "whether your deployment's DPIA is complete, so it is not switched automatically.")
        )
        egress_recommendation.setWordWrap(True)
        egress_recommendation.setStyleSheet("color: gray; font-size: 8pt;")
        privacy_gate_col.addWidget(egress_recommendation)

        # #93: what the setting does NOT hide, stated where the setting is.
        schema_disclosure = QLabel(SCHEMA_DISCLOSURE)
        schema_disclosure.setWordWrap(True)
        schema_disclosure.setStyleSheet("color: gray; font-size: 8pt;")
        privacy_gate_col.addWidget(schema_disclosure)

        self.egress_gate_strict_checkbox = QCheckBox(
            QCoreApplication.translate("CartogenAI", "Treat layers with no sensitivity tag as protected")
        )
        self.egress_gate_strict_checkbox.setChecked(
            bool(self.settings.value(EGRESS_GATE_STRICT_KEY, False, type=bool))
        )
        self.egress_gate_strict_checkbox.setToolTip(
            QCoreApplication.translate("CartogenAI", "Strict mode: on a cloud provider, only layers explicitly tagged PUBLIC or INTERNAL "
            "may be used; an untagged layer counts as protected. Safer, but every layer must be "
            "classified before the cloud assistant can work with it. Off by default -- without "
            "it, a layer you forgot to tag is NOT protected.")
        )
        privacy_gate_col.addWidget(self.egress_gate_strict_checkbox)


    def _assemble_sections(self, layout):
        """Put the columns into the numbered sections of the scrolling page, in reading order."""
        privacy_gate_col = self._privacy_gate_col
        privacy_keep_col = self._privacy_keep_col
        behaviour_col = self._behaviour_col
        experimental_col = self._experimental_col
        layouts_col = self._layouts_col
        diag_col = self._diag_col
        layout.addWidget(self._section_header("01", QCoreApplication.translate("CartogenAI", "Privacy and data protection")))
        layout.addWidget(self._section_note(
            QCoreApplication.translate("CartogenAI", "What may leave this machine, and what is saved into files that can be shared. Settings here are the ones to review first.")))
        layout.addLayout(privacy_gate_col)
        layout.addLayout(privacy_keep_col)

        layout.addWidget(self._section_header("02", QCoreApplication.translate("CartogenAI", "How the assistant works")))
        layout.addWidget(self._section_note(QCoreApplication.translate("CartogenAI", "Prompts, limits and downloads. The experimental options are off by default.")))
        layout.addLayout(behaviour_col)
        layout.addWidget(self._collapsible(
            QCoreApplication.translate("CartogenAI", "Experimental options"), experimental_col,
            expanded=self.project_inspector_checkbox.isChecked() or self.plan_validation_gate_checkbox.isChecked()))

        layout.addWidget(self._section_header("03", QCoreApplication.translate("CartogenAI", "Who the assistant writes for")))

        # R1-3: two persona dropdowns and the readiness panel (one widget shared with the onboarding dialog). The old name of the primary dropdown is kept for code that still reads it.
        primary_persona, secondary_persona = get_persona_selection()
        self.persona_picker = PersonaPicker(self, primary_persona, secondary_persona)
        self.user_profile_combo = self.persona_picker.primary_combo
        layout.addWidget(self.persona_picker)

        # Not to be confused with "Refinement Persona" just above -- this is the separate
        # onboarding profile (role/experience/communication style, agent/onboarding_profile.py),
        # shown once at first use and re-editable here. Opens its own dialog rather than being
        # inlined as more combo rows in this already-dense dialog.
        self.edit_onboarding_profile_btn = QPushButton(QCoreApplication.translate("CartogenAI", "Edit My Profile…"))
        self.edit_onboarding_profile_btn.setObjectName("secondaryButton")
        self.edit_onboarding_profile_btn.setToolTip(
            QCoreApplication.translate("CartogenAI", "Your role, QGIS experience level, and preferred communication style -- helps "
            "Cartogen AI tailor its tone and detail level. Saved as a local .md file you can "
            "also edit by hand.")
        )
        self.edit_onboarding_profile_btn.clicked.connect(self._open_onboarding_profile)
        layout.addWidget(self.edit_onboarding_profile_btn)

        layout.addWidget(self._section_header("04", QCoreApplication.translate("CartogenAI", "Print layouts")))
        layout.addWidget(self._section_note(QCoreApplication.translate("CartogenAI", "How exported maps look and what their footer says.")))
        layout.addLayout(layouts_col)

        layout.addWidget(self._section_header("05", QCoreApplication.translate("CartogenAI", "Diagnostics")))
        layout.addWidget(self._section_note(
            QCoreApplication.translate("CartogenAI", "For testing and support. These write raw request data to local folders; nothing is uploaded.")))
        layout.addWidget(self._collapsible(
            QCoreApplication.translate("CartogenAI", "Diagnostic recording"), diag_col,
            expanded=self.evidence_checkbox.isChecked() or self.api_trace_checkbox.isChecked()))
        layout.addWidget(self._collapsible(QCoreApplication.translate("CartogenAI", "This computer"), self._build_environment_section()))


    def _add_buttons_and_style(self, outer_layout):
        """OK and Cancel stay outside the scroll area so they are always reachable; then the dialog's own stylesheet."""
        # Buttons -- deliberately added to outer_layout, NOT layout/scroll_area, so OK/Cancel
        # stay fixed and reachable at the bottom of the dialog regardless of how tall the
        # scrollable content above grows. See init_ui's opening comment for the live bug this fixes.
        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.button_box.setContentsMargins(12, 8, 12, 12)
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setObjectName("settingsOkButton")
        self.button_box.button(QDialogButtonBox.StandardButton.Cancel).setObjectName("settingsCancelButton")
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        outer_layout.addWidget(self.button_box)

        # Real live report, 2026-09-16: a first pass at this redesign left OK/Cancel as the
        # shared build_dock_stylesheet's default QPushButton rule -- large, rounded, and
        # colored from _brand_accent(), which BLENDS the live QGIS theme's own accent toward
        # the brand teal rather than using it outright, so on a theme with a strong native
        # blue it read as generic Windows-blue, not the design proposal's teal. Confirmed via
        # a real screenshot: the result looked nothing like the approved mockup. This extra,
        # narrowly-scoped stylesheet (appended after, so it wins) pins OK/Cancel and the
        # active provider pill to the actual brand teal constant, and trims their padding
        # closer to the mockup's compact pills -- scoped to object names unique to this
        # dialog so it can't affect the chat dock's own Send/Stop buttons, which still use
        # the shared, theme-blended style on purpose.
        self.setStyleSheet(build_dock_stylesheet(_extract_theme_palette()) + f"""
QPushButton#settingsOkButton, QPushButton#settingsCancelButton {{
    padding: 5px 16px;
    font-size: 9pt;
    border-radius: 4px;
}}
QPushButton#settingsOkButton {{
    background-color: {BRAND_TEAL};
    color: #ffffff;
}}
QPushButton#settingsCancelButton {{
    background-color: transparent;
    color: {BRAND_TEAL};
    border: 1px solid {BRAND_TEAL};
}}
""")


    def _build_environment_section(self):
        """PLAN-053 stage 3: what this computer runs, in the words of a bug report, with a Copy button. Reads versions only (no process is started, so
        opening Settings never waits); the command-line tools' versions are in the Connections window."""
        from .. import environment
        from .. import release_notes
        column = QVBoxLayout()
        self.environment_report = QPlainTextEdit()
        self.environment_report.setObjectName("environmentReportText")
        self.environment_report.setReadOnly(True)
        self.environment_report.setMaximumHeight(130)
        try:
            self.environment_report.setPlainText(environment.report_text(environment.detect(), release_notes.WHATS_NEW_VERSION))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_build_environment_section", error_class=type(_exc).__name__, error=True)
            self.environment_report.setPlainText("This computer could not be described.")
        column.addWidget(self.environment_report)
        self.environment_copy_button = QPushButton(QCoreApplication.translate("CartogenAI", "Copy"))
        self.environment_copy_button.setObjectName("environmentCopyButton")
        self.environment_copy_button.setToolTip(QCoreApplication.translate("CartogenAI", "Copy this text to paste into a bug report. It holds versions only: no folder, user or computer name."))
        self.environment_copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.environment_report.toPlainText()))
        column.addWidget(self.environment_copy_button)
        return column

    def _section_note(self, text):
        """A one-line, grey description under a section heading, saying what the section governs."""
        note = QLabel(text)
        note.setWordWrap(True)
        note.setStyleSheet("color: gray; font-size: 8pt;")
        return note

    def _collapsible(self, title, content_layout, expanded=False):
        """A heading with a show/hide arrow above `content_layout`. It opens by itself when anything inside is already switched on, so a
        setting that is in effect is never hidden. Everything inside stays a normal attribute, so Save reads it whether open or not."""
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        toggle = QToolButton()
        toggle.setText(title)
        toggle.setCheckable(True)
        toggle.setChecked(expanded)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; font-size: 9pt; }")
        body = QWidget()
        body.setLayout(content_layout)
        body.setVisible(expanded)

        def on_toggled(on):
            body.setVisible(on)
            toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

        toggle.toggled.connect(on_toggled)
        holder_layout.addWidget(toggle)
        holder_layout.addWidget(body)
        self._collapsibles.append((title, toggle, body))
        return holder

    def _section_header(self, number, title):
        """Visual design proposal, 2026-09-16 (adapted from Settings Window.pdf's option 1c):
        a small serif numeral beside a section title, the same device used for the chat
        panel's capability index. Purely a scan aid for a dialog that has grown to 4 real,
        distinct groups (connection, keys, what's kept, who it writes for) -- the numbering
        isn't claiming any ordering dependency between them, just giving each one a landmark."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 10, 0, 2)
        row_layout.setSpacing(8)
        no_label = QLabel(number)
        no_label.setStyleSheet(
            f"color: {readable_colour('#a3255a', _extract_theme_palette())}; font-weight: 700; font-size: 10pt; "      # V4
            "font-family: Georgia, 'Times New Roman', serif;"
        )
        title_label = QLabel(title)
        title_label.setStyleSheet("font-weight: 700; font-size: 9.5pt;")
        row_layout.addWidget(no_label)
        row_layout.addWidget(title_label)
        row_layout.addStretch(1)
        return row

    def _open_connections(self):
        from .connections_dialog import CartogenAiConnectionsDialog
        dialog = CartogenAiConnectionsDialog(self)
        if dialog.exec():
            self._update_connection_summary()
            self.connection_saved.emit()

    def _update_connection_summary(self):
        provider = normalize_provider(self.settings.value(PROVIDER_KEY, "openrouter"))
        entry = next((e for e in PROVIDERS + _CLI_PROVIDERS if e["value"] == provider), None)
        label = entry["provider_label"] if entry else provider
        self.connection_summary_label.setText(f"Connection in use: {label}")

    def _open_onboarding_profile(self):
        from .onboarding_dialog import OnboardingDialog
        dialog = OnboardingDialog(self)
        dialog.exec()
        # Smoke run 2026-12-15, row R1 step 6: after Save in the onboarding window, Settings still showed the old persona, and pressing OK here would have written
        # that stale choice over the new one (accept() stores this picker's value). The onboarding window saves the persona itself, so re-read it into this picker.
        from ..personas.selection import read_selection
        self.persona_picker.set_selection(*read_selection(self.settings))

    def _int_setting(self, key, default, low, high):
        """An int setting clamped to [low, high]; the default when unset or unreadable."""
        try:
            raw = self.settings.value(key, None)
            if raw in (None, ""):
                return default
            return min(max(int(float(raw)), low), high)
        except (TypeError, ValueError):
            return default

    def _confirm_chat_saving_off(self):
        """R06 (owner decision 2026-12-26): turning off 'Save the conversation in the project file' deletes the chat the open project already
        holds, after a warning the person confirms. False means they said No: the option stays on and the dialog stays open."""
        was_on = bool(self.settings.value(PERSIST_SETTING_KEY, PERSIST_DEFAULT, type=bool))
        if not was_on or self.persist_history_checkbox.isChecked():
            return True
        from ..agent import chat_persistence
        count = chat_persistence.stored_chat_count()
        if not count:
            return True
        reply = QMessageBox.question(
            self, QCoreApplication.translate("CartogenAI", "Stop saving the conversation"),
            chat_persistence.turn_off_warning(count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            self.persist_history_checkbox.setChecked(True)
            return False
        result = chat_persistence.clear_saved_chat_history()
        log_event("chat_saving_turned_off", tag="Settings", status="deleted" if result.get("success") else "delete_failed", error=not result.get("success"))
        return True

    def accept(self):
        if not self._confirm_chat_saving_off():
            return
        self.settings.setValue(PERSIST_SETTING_KEY, self.persist_history_checkbox.isChecked())
        self.settings.setValue(PERSIST_PROJECT_MEMORY_KEY, self.persist_project_memory_checkbox.isChecked())
        self.settings.setValue(SETTINGS_EVIDENCE_ENABLED, self.evidence_checkbox.isChecked())
        self.settings.setValue(SETTINGS_API_TRACE_ENABLED, self.api_trace_checkbox.isChecked())
        self.settings.setValue(PROMPT_REFINEMENT_ENABLED_KEY, self.prompt_refinement_checkbox.isChecked())
        self.settings.setValue(PROMPT_PREVIEW_ENABLED_KEY, self.prompt_preview_checkbox.isChecked())
        self.settings.setValue(PROJECT_INSPECTOR_ENABLED_KEY, self.project_inspector_checkbox.isChecked())
        self.settings.setValue(PLAN_VALIDATION_GATE_ENABLED_KEY, self.plan_validation_gate_checkbox.isChecked())
        self.settings.setValue(MAX_TOOL_ITERATIONS_KEY, self.max_tool_iterations_spin.value())
        self.settings.setValue(MAX_TURN_TOKENS_KEY, self.max_turn_tokens_spin.value())
        self.settings.setValue(AUTO_OPEN_DOCK_KEY, self.auto_open_dock_checkbox.isChecked())
        self.settings.setValue(LAYOUT_MASTHEAD_COLOR_KEY, self.layout_masthead_edit.text().strip())
        self.settings.setValue(LAYOUT_DISCLAIMER_ENABLED_KEY, self.layout_disclaimer_checkbox.isChecked())
        self.settings.setValue(LAYOUT_DISCLAIMER_TEXT_KEY, self.layout_disclaimer_edit.text().strip())
        self.settings.setValue(LOCAL_DATA_ASK_ABOVE_MB_KEY, self.local_data_ask_spin.value())
        self.settings.setValue(OVERPASS_MIRRORS_KEY, self.overpass_mirrors_checkbox.isChecked())
        self.settings.setValue(EGRESS_GATE_MODE_KEY, self.egress_gate_mode_combo.currentData())
        self.settings.setValue(EGRESS_GATE_STRICT_KEY, self.egress_gate_strict_checkbox.isChecked())
        self.settings.setValue(MODEL_SCRIPTS_ENABLED_KEY, self.model_scripts_checkbox.isChecked())
        self.settings.setValue(MODEL_SCRIPTS_IN_PROTECTED_KEY, self.model_scripts_protected_checkbox.isChecked())
        self.settings.setValue(PROXY_BLOCKS_INTERNAL_KEY, self.proxy_policy_checkbox.isChecked())
        write_selection(self.settings, *self.persona_picker.selection())      # R1-2/R1-3: primary and secondary persona; also mirrors the old key

        super().accept()
