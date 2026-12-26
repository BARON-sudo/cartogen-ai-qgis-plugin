"""
Centralized QgsSettings and QgsProject property keys for Cartogen AI.
Adheres to the standard 'cartogen_ai/' namespace to guarantee isolation
from other QGIS plugins and ensure consistent settings management.
"""

# Provider and Core Engine
SETTINGS_PROVIDER = "cartogen_ai/provider"
SETTINGS_API_KEY = "cartogen_ai/api_key"  # pragma: allowlist secret (the settings key NAME; keys live in the Auth Manager)
SETTINGS_ACCOUNT_BASE_URL = "cartogen_ai/account_base_url"

# Providers a build offers. Fixed at release time (change this tuple and publish a new version to
# widen it). OpenAI and Claude clients stay in the code but are untested, so the plugin-directory
# build neither lists them in Settings nor runs them; see normalize_provider().
ENABLED_PROVIDERS = ("openrouter", "gemini", "ollama")      # "cartogen" (hosted) is not offered: no gateway is deployed, so it could never work (release 1.20 rule: nothing half done is shown)
DEFAULT_PROVIDER = "openrouter"


# CLI bridge providers (PLAN-038): a locally installed Claude Code / Codex / Antigravity CLI used as the model on the
# user's own login. EXPERIMENTAL and UNVERIFIED against a real signed-in CLI, so they are deliberately NOT in
# ENABLED_PROVIDERS: they appear (Settings, and in normalize_provider below) only when the user switches on
# SETTINGS_EXPERIMENTAL_CLI, which is off by default.
CLI_PROVIDERS = ("claude_cli", "codex_cli", "agy_cli")
# PLAN-088: "router_cli" routes one chat across several of the CLIs above. It is not in CLI_PROVIDERS because it has no page in the
# connections dialog yet (held for the next release, see the plan); it is reachable only by saving the provider setting by hand, and
# only while the experimental-CLI switch is on. Its one setting (cli_path_setting_key("router_cli")) lists the backends, e.g.
# `claude_cli; claude_cli@~/.claude-b; codex_cli`; see providers/router.py parse_backend_spec.
ROUTER_PROVIDER = "router_cli"
SETTINGS_EXPERIMENTAL_CLI = "cartogen_ai/experimental_cli_providers"
SETTINGS_CLAUDE_CLI_MODEL = "cartogen_ai/claude_cli_model"
SETTINGS_CODEX_CLI_MODEL = "cartogen_ai/codex_cli_model"
SETTINGS_AGY_CLI_MODEL = "cartogen_ai/agy_cli_model"


def cli_path_setting_key(provider):
    """Where a CLI provider's executable path is kept. A plain setting, not the credential store: a path is not a secret."""
    return f"cartogen_ai/{provider}_path"


def cli_providers_enabled():
    """True only when the user has switched on the experimental CLI providers. False outside QGIS and on any error."""
    try:
        from qgis.core import QgsSettings
        value = QgsSettings().value(SETTINGS_EXPERIMENTAL_CLI, False)
    except Exception:
        return False
    return value is True or str(value).strip().lower() in ("true", "1")


def normalize_provider(value):
    """The provider to actually use for a saved setting. A value from an earlier version that
    is no longer enabled (e.g. "openai") falls back to the default instead of silently running
    an untested client; the saved setting itself is left alone. The experimental CLI providers
    count as enabled only while their opt-in switch is on."""
    if value in ENABLED_PROVIDERS:
        return value
    if (value in CLI_PROVIDERS or value == ROUTER_PROVIDER) and cli_providers_enabled():
        return value
    return DEFAULT_PROVIDER


# Provider-specific Model Configuration
SETTINGS_OPENROUTER_MODEL = "cartogen_ai/openrouter_model"
SETTINGS_GEMINI_MODEL = "cartogen_ai/gemini_model"
SETTINGS_OLLAMA_MODEL = "cartogen_ai/ollama_model"
SETTINGS_OPENAI_MODEL = "cartogen_ai/openai_model"
SETTINGS_CLAUDE_MODEL = "cartogen_ai/claude_model"
SETTINGS_CARTOGEN_MODEL = "cartogen_ai/cartogen_model"
SETTINGS_CARTOGEN_GATEWAY_URL = "cartogen_ai/cartogen_gateway_url"

# Persistence & State
SETTINGS_CHAT_HISTORY = "cartogen_ai/chat_history"
SETTINGS_PERSIST_CHAT_HISTORY = "cartogen_ai/persist_chat_history"
SETTINGS_GLOBAL_MEMORY = "cartogen_ai/global_memory"
SETTINGS_PERSIST_PROJECT_MEMORY = "cartogen_ai/persist_project_memory"
SETTINGS_ONBOARDING_COMPLETED = "cartogen_ai/onboarding_completed"
SETTINGS_HELP_LAST_SHOWN_VERSION = "cartogen_ai/help_last_shown_version"

# Cloud-provider egress gate (docs/OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md) -- mode is
# "off" / "warn" (default for a new profile since 2026-12-19) / "enforce"; strict additionally treats UNTAGGED layers as protected.
SETTINGS_EGRESS_GATE_MODE = "cartogen_ai/egress_gate_mode"
SETTINGS_EGRESS_GATE_STRICT = "cartogen_ai/egress_gate_strict"
# Model-written PyQGIS scripts (execute_pyqgis_script). True (default) keeps today's behaviour; False refuses the tool, for sensitive deployments
# (external audit of 1.20.0, owner decision 2026-12-19). Process separation is not an OS sandbox: see SECURITY.md section 1b.
SETTINGS_MODEL_SCRIPTS_ENABLED = "cartogen_ai/model_scripts_enabled"
# R20 (task list phase 4, owner decision 2026-12-26: "A project with a protected layer"): in a project where any layer is RESTRICTED or SENSITIVE
# (its own tag or through lineage), model scripts are off unless this is ticked. False (default) = off in such projects.
SETTINGS_MODEL_SCRIPTS_IN_PROTECTED = "cartogen_ai/model_scripts_in_protected_projects"
# Shown in Settings > Privacy. R30 (task list phase 5, register A10): behind a proxy the proxy resolves names, so a URL the model named cannot be pinned to the address
# that was checked, and only the proxy's own policy keeps it from internal services. True = an administrator confirmed that the proxy refuses
# internal and cloud-metadata addresses. False (default) = model-named downloads are refused while a proxy is in use.
SETTINGS_PROXY_BLOCKS_INTERNAL = "cartogen_ai/proxy_blocks_internal_addresses"
# V3 (task list phase 6): the set of missing optional packages the notice was last shown for, so it is shown once per set.
SETTINGS_DEP_NOTICE_SEEN = "cartogen_ai/dependency_notice_seen"

# Prompt Refiner Settings
SETTINGS_PROMPT_REFINEMENT_ENABLED = "cartogen_ai/prompt_refinement_enabled"
SETTINGS_PROMPT_PREVIEW_ENABLED = "cartogen_ai/prompt_preview_enabled"

# Project Inspector snapshot (IMPLEMENTATION_TRACKER.md §1.5, option (b)) -- OFF by default. See
# core/services/project_inspector.py's module docstring for why this is feature-flagged
# separately from map_context.py's always-on summary.
SETTINGS_PROJECT_INSPECTOR_ENABLED = "cartogen_ai/project_inspector_enabled"

# Compact tool schemas (LR-24, PLAN-078) -- OFF by default. Lower-ranked offered tools are sent as name, first sentence and parameter
# shapes (core/services/schema_compaction.py, about -34 % schema characters per call, measured offline). Stays off until a model run
# (tools/eval_tool_choice.py --compact) shows tool choice does not get worse; owner decision 2026-12-10.
SETTINGS_COMPACT_TOOL_SCHEMAS = "cartogen_ai/compact_tool_schemas"

# Plan-validation gate (IMPLEMENTATION_TRACKER.md §1.6, option (b)) -- OFF by default. See
# core/models/plan_gate.py's module docstring for why this is feature-flagged rather than
# always-on: it's a real narrow experiment awaiting live-LLM evaluation, not a settled default.
SETTINGS_PLAN_VALIDATION_GATE_ENABLED = "cartogen_ai/plan_validation_gate_enabled"
SETTINGS_USER_PROFILE = "cartogen_ai/user_profile"
# PLAN-023 R1-2: the persona choice (see core/personas/selection.py). The old key above is kept as a mirror of the primary persona.
SETTINGS_PERSONA_PRIMARY = "cartogen_ai/persona_primary"
SETTINGS_PERSONA_SECONDARY = "cartogen_ai/persona_secondary"
SETTINGS_PROMPT_REFINEMENT_MODEL = "cartogen_ai/prompt_refinement_model"

# Custom Project & Layer Properties (stored via QgsProject/QgsMapLayer custom properties)
PROJECT_PROPERTY_MEMORY = "cartogen_ai/project_memory"
PROJECT_PROPERTY_DATASET_STATUS = "cartogen_ai/dataset_status"
PROJECT_PROPERTY_LINEAGE = "cartogen_ai/lineage"
PROJECT_PROPERTY_SENSITIVITY = "cartogen_ai/sensitivity"
PROJECT_PROPERTY_CONFIDENCE = "cartogen_ai/confidence"
PROJECT_PROPERTY_FETCHED_AT = "cartogen_ai/fetched_at"
PROJECT_PROPERTY_ANALYSIS_ID = "cartogen_ai/analysis_id"

# Workflow Settings Prefixes
SETTINGS_WORKFLOW_PREFIX = "cartogen_ai/workflows/"
SETTINGS_WORKFLOW_RUNS_PREFIX = "cartogen_ai/workflow_runs/"


def auth_id_setting_key(provider: str) -> str:
    """Returns the QgsSettings key used to store the QgsAuthManager config ID."""
    return f"cartogen_ai/auth_id_{provider}"


def fallback_credential_key(provider: str) -> str:
    """Returns the plaintext fallback QgsSettings key for a given provider."""
    return f"cartogen_ai/{provider}_key"


def provider_model_list_key(provider: str) -> str:
    """Returns the QgsSettings key used to cache available models for a provider."""
    return f"cartogen_ai/{provider}_model_list"


def workflow_preset_key(preset_name: str) -> str:
    """Returns the QgsSettings key used for a saved workflow preset."""
    return f"cartogen_ai/workflows/{preset_name}"


# Kill-switch for running long network analyses on a worker thread (default on). If it ever
# misbehaves in the field, setting this to false in QGIS's advanced settings restores the old
# synchronous behaviour without a new release. See core/agent/tools/_background_processing.py.
SETTINGS_BACKGROUND_NETWORK_ANALYSIS = "cartogen_ai/network_analysis_in_background"

# How many tool schemas the router offers the model per request (default 28, bounded 12-60). Every model call resends them, so this
# is the main per-request token cost; 40 -> 28 cut the mean offered-schema size from ~14.3k to ~9.4k tokens with no change on the
# routing test suites (measured offline 2026-10-18; NOT yet measured against live model answers). Raise it if the model reports a tool
# missing. See core/services/tool_router.py.
SETTINGS_TOOL_ROUTER_TOP_K = "cartogen_ai/tool_router_top_k"

# Kill-switch for sending hosted-AI requests (Gemini, OpenAI, Claude, OpenRouter) through QGIS's network stack (default on). Set to
# false in QGIS's advanced settings to send them with the Python `requests` library instead, as before 1.16.0-rc28. Added after a
# 2026-10-11 field report of Gemini answering 403 to the QGIS-stack request while the same key worked outside QGIS. See
# infrastructure/providers/base.py _use_qgis_network.
SETTINGS_HOSTED_VIA_QGIS_NETWORK = "cartogen_ai/hosted_requests_via_qgis"

# Size in MB above which a Geofabrik extract is offered as a choice instead of downloaded silently
# (rc7 smoke test F22: a 103 MB extract was fetched with no question). Default 50 (owner decision
# 2026-09-30; it was a fixed 150 before). Adjustable in QGIS's advanced settings.
SETTINGS_LOCAL_DATA_ASK_ABOVE_MB = "cartogen_ai/local_data_ask_above_mb"
SETTINGS_OVERPASS_MIRRORS = "cartogen_ai/overpass_mirrors"      # default on: try two backup OpenStreetMap (Overpass) servers when the main one is busy; the area asked about goes to them (DEF-7)

# Per-turn limits (rc7 smoke test F10: a session used ~1.86M tokens over 102 calls). The tool-call cap defaults to
# the long-standing MAX_ITERATIONS (20); the token budget defaults to 0 = no limit, because no measured figure
# says what a "too expensive" turn is -- set it in QGIS's advanced settings or Settings to stop a runaway turn.
SETTINGS_MAX_TOOL_ITERATIONS = "cartogen_ai/max_tool_iterations"
SETTINGS_MAX_TURN_TOKENS = "cartogen_ai/max_turn_tokens"

# Opt-in per-request evidence folder (arguments, results, timings, created layers, canvas screenshot, output files). Off by default: the
# folder holds raw arguments and results, which can include coordinates and attribute values, unlike the metadata-only logs.
SETTINGS_EVIDENCE_ENABLED = "cartogen_ai/evidence_enabled"
SETTINGS_API_TRACE_ENABLED = "cartogen_ai/api_trace_enabled"   # raw model requests and replies to a local folder; off by default

# Print-layout masthead colour as #rrggbb (rc9: the default slate is the developer's pick and has not been judged on a
# real basemap; an invalid value falls back to it). Light colours automatically get dark title text.
SETTINGS_LAYOUT_MASTHEAD_COLOR = "cartogen_ai/layout_masthead_color"
SETTINGS_LAYOUT_DISCLAIMER_ENABLED = "cartogen_ai/layout_disclaimer_enabled"   # boundary / data-sensitivity line in the layout footer; on by default
SETTINGS_LAYOUT_DISCLAIMER_TEXT = "cartogen_ai/layout_disclaimer_text"           # empty = the neutral default; the organisation supplies its own wording

# Open the assistant panel automatically when QGIS starts (default on). The dock is created lazily on the first toolbar click, so
# without this it never reappeared after a restart (rc10 smoke test, 2026-10-01).
SETTINGS_AUTO_OPEN_DOCK = "cartogen_ai/auto_open_dock"
