"""
Core CartogenAi class for Cartogen AI: the tool-calling orchestration loop.
Integrates Multi-LLM provider clients, Spatial Memory Engine, and Task List Manager.
Thread-safe tool dispatching, session usage tracking, and conversation history
management live in their own files now (tool_dispatcher.py, usage_tracker.py,
history_manager.py -- extracted 2026-09-20, Phase 11 architecture restructuring, see
docs/IMPLEMENTATION_TRACKER.md §4) and CartogenAi composes them rather than owning
their logic directly. Renamed from agent.py in the same pass, once those three
extractions already existed, to match docs/IMPLEMENTATION_TRACKER.md's own plan naming
-- a plain filename change with no behavior difference.
"""

import json
import time
import uuid

try:
    from qgis.PyQt.QtCore import QThread
    from qgis.core import QgsSettings
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    class QThread:  # type: ignore[no-redef]
        @staticmethod
        def currentThread():
            return None
    class QgsSettings:  # type: ignore[no-redef]
        def value(self, k, default=""): return default
        def setValue(self, k, v): pass

from ...infrastructure.providers import (
    OpenRouterClient, GeminiClient, OllamaClient, OpenAIClient, ClaudeClient, CartogenClient,
)
from ...infrastructure.providers.base import DEFAULT_MAX_TOKENS
from ...infrastructure.providers.cli_bridge import AgyCliClient, ClaudeCliClient, CodexCliClient
from ...infrastructure.providers.router import EmptyRouterClient, build_router
from ...infrastructure.providers.cartogen import FALLBACK_MODELS as CARTOGEN_FALLBACK_MODELS
from ..canvas_pause import renders_paused
from ..model_selector import AUTO_SENTINEL, classify_complexity, is_cheap_tier, pick_model_for_complexity
from .tool_dispatcher import ToolDispatcher
from .usage_tracker import UsageTracker
from . import call_metrics, loop_guard, result_gate, source_record, superseded, workflow_file
from .history_manager import HistoryManager
from .memory import SpatialMemoryManager
from .task_manager import AgentTaskManager
from .prompts import build_system_prompt
from .tools import TOOL_REGISTRY, TOOLS_SCHEMA
from .tools._snapshot_registry import get_snapshot_fn
from .tools.task_tools import bind_agent_context
from .tools.transaction_tools import bind_transaction_log
from .. import tool_operations
from . import api_trace, arg_repair, evidence, look_followup, step_runner, tool_result as tool_results
from ..models.transactions import TurnTransactionLog
from ..models.plan_gate import PlanValidationGate
from ..models import egress_gate
from ..services import canvas_capture, coordinate_provenance, learning, response_guard
from . import onboarding_profile
from ..logger import log_event
from ...infrastructure.settings_keys import (
    SETTINGS_PROVIDER, normalize_provider, SETTINGS_GEMINI_MODEL, SETTINGS_OLLAMA_MODEL,
    CLI_PROVIDERS, ROUTER_PROVIDER, cli_path_setting_key, SETTINGS_CLAUDE_CLI_MODEL, SETTINGS_CODEX_CLI_MODEL, SETTINGS_AGY_CLI_MODEL,
    SETTINGS_OPENAI_MODEL, SETTINGS_CLAUDE_MODEL, SETTINGS_CARTOGEN_MODEL,
    SETTINGS_CARTOGEN_GATEWAY_URL, SETTINGS_OPENROUTER_MODEL,
    SETTINGS_PROJECT_INSPECTOR_ENABLED,
    SETTINGS_COMPACT_TOOL_SCHEMAS,
    SETTINGS_PLAN_VALIDATION_GATE_ENABLED,
    SETTINGS_MAX_TOOL_ITERATIONS,
    SETTINGS_MAX_TURN_TOKENS,
    SETTINGS_API_TRACE_ENABLED,
    SETTINGS_EVIDENCE_ENABLED,
    provider_model_list_key,
)
import contextlib


# Tools that only do HTTP I/O, or local file/CPU work (chart rendering, table
# extraction), and never touch qgis.core/Qt objects. These are safe to run
# directly on whatever thread called them (agent.run() already executes on a
# background QgsTask thread -- see task_runner.py) instead of bouncing through
# the BlockingQueuedConnection dispatch that every other tool needs for
# main-thread PyQGIS safety. Routing these through it too would just freeze
# the QGIS GUI for the duration of each request/render.
def _second_surface_first_basin(basin_layer):
    """Main thread: the outlet record of a basin layer, for the second-surface check's download. ({'lat','lon'}, or {'error'})."""
    from qgis.core import QgsProject
    from .tools.watershed_second_surface import _first_basin
    first, err = _first_basin(QgsProject.instance(), basin_layer)
    return {"error": err} if err else first


NETWORK_ONLY_TOOLS = frozenset({
    "search_web", "geocode_and_enrich", "geocode_batch", "search_hdx_datasets", "find_hdx_official_datasets", "find_hdx_security_datasets", "find_copernicus_ems_activations", "fetch_internet_outage_events", "fetch_atlas14_rainfall", "get_usgs_peak_flows", "fetch_soilgrids_texture",
    "fetch_osm_features", "search_stac_satellite_imagery", "fetch_fts_funding_data",
    "generate_chart", "extract_pdf_tables", "extract_word_tables", "aggregate_data", "search_fact_checks", "web_research",
})

# Bookkeeping tools excluded from auto-advancing the task plan on success (see
# auto_advance_if_unambiguous) -- these ARE the plan-tracking mechanism, so treating
# their own success as "a step's real work finished" would double-advance/misfire.
TASK_MANAGEMENT_TOOLS = frozenset({
    "create_plan", "set_task_preview", "update_task",
    "store_project_memory", "store_global_memory",
})

# Tools that mix a fast QGIS-state touch (QgsProject, QgsSettings/QgsAuthManager)
# with slow network I/O in one call. Routing them through the plain main-thread
# dispatch above would block the QGIS GUI for the duration of the HTTP
# request(s). Instead, _execute_two_phase_tool runs only the fast QGIS-touching
# part on the main thread, and the network part on the calling (background) thread.
# find_tools lookups: schemas kept per lookup and per turn (see AgentOrchestrator._offer_found_tools for the measured reason)
MAX_FOUND_TOOLS_PER_CALL = 5
MAX_FOUND_TOOLS_PER_TURN = 12

TWO_PHASE_TOOLS = frozenset({
    "add_layer_from_path", "fetch_geoboundaries", "fetch_hdx_admin_boundaries", "fetch_building_footprints", "load_hdx_resource", "fetch_hapi_data", "load_copernicus_ems_activation", "fetch_usgs_gauges", "fetch_usgs_basin_outline", "fetch_nhd_flowlines", "fetch_worldcover", "check_watershed_second_surface", "fetch_national_stream_network", "fetch_dem",
    "fetch_worldpop_population", "gemini_grounded_search", "openai_grounded_search",
    "fetch_nasa_active_fires", "fetch_nasa_eonet_events", "fetch_gdacs_disaster_alerts",
    "fetch_usgs_earthquakes", "fetch_ucdp_conflict_events", "find_incident_reports", "generate_situation_dashboard",
    "ingest_osm_features", "extract_features_from_imagery", "load_stac_assets",
})


MAX_HISTORY_MESSAGES = 10
# Cross-turn history digest: trimmed messages are collapsed into a compact micro-summary
# capped at 600 chars (approx 120-150 tokens) to prevent context inflation across turns.
_HISTORY_DIGEST_MARKER = "[Earlier conversation digest -- older turns summarized, not verbatim]"
_HISTORY_DIGEST_MAX_CHARS = 600
# Was "Task completed successfully!" -- an empty model response means the
# model asserted nothing at all, so claiming success here was an unearned
# claim with zero evidence, directly contradicting prompt rules 12/15 (never
# state something as fact/success without a basis). Neutral instead.
EMPTY_RESPONSE_FALLBACK = "The model returned an empty response for this turn."
# Sent once when the model's final message is blank after tools ran this turn (row C26 request 11, rc21 PC run). It names no tool and no result, so it cannot steer the answer.
EMPTY_ANSWER_NUDGE = ("You have not written an answer yet. Using the tool results above, answer the person's last question now in plain words: say what was found, what it rests on and its limits. "
                      "If a tool failed or returned nothing, say that plainly.")
# Code-level backstop for the tool-result narrative-mismatch bug: prompt rule 15
# tells the model not to claim success/failure that contradicts its own last
# tool result, but nothing enforced that in code. If any of these words appear
# in the final answer, we trust the model already acknowledged the failure and
# leave its text alone -- this is a deliberately loose check (a false negative
# here just means no correction gets appended, not a wrong one).
FAILURE_ACK_KEYWORDS = (
    "error", "fail", "unable", "couldn't", "could not", "issue", "problem",
    "wasn't able", "was not able", "did not", "didn't",
    # a reply that says a request was refused, blocked or is waiting on a confirmation HAS acknowledged it; without these the backstop appended "an error that isn't reflected above"
    # to correct refusals (2026-11-20 live run, rows C25, C26, E1, E5)
    "refus", "cannot", "can't", "blocked", "not ready", "declin", "rejected", "pending",
)
# A plan+search+geocode+create_plan/update_task bookkeeping sequence for a
# realistic multi-step request can plausibly run 12-15 tool calls even with
# add_point_layer batching multi-location adds into one call (e.g. plan, search,
# a few geocode lookups, the bulk add, a couple of task updates). 10 was too
# tight and caused "Maximum iterations reached" on legitimate requests before
# they could produce a final answer.
MAX_ITERATIONS = 20
# Provisional per-request token budget (input + output, all calls of one request; cached input counts at 10 percent, BUD-1), applied when the user has not set one. Chosen from
# the evidence on hand, not from a calibrated optimum: the rc22 hand-test logs show tool calls per request of 1,1,1,1,2,2,2,2,5,8,10,
# 11,14,15 (median 2, p90 11, max 15 -- the two 14-15 call requests were simple tasks that wandered), and the footers showed about
# 21,700-26,000 tokens per model call (5.49M tokens over 253 calls). 450,000 is ~17 calls at the upper figure: above every request
# observed, so it should not cut normal work, yet it stops a runaway at roughly the same point as the round cap instead of far past
# it. The budget is checked BEFORE each request against the observed size of the last call. 0 in Settings = no limit.
# Recalibrate from the model_call records (call_metrics) of successful single scenarios; see docs/COST_AND_ROUTING_PLAN_2026-10-09.md.
DEFAULT_TURN_TOKEN_BUDGET = 450_000

# Rate-limit resilience for large/complex requests (2026-09-12): up to MAX_ITERATIONS calls to
# client.complete() used to fire back-to-back with zero pacing -- a genuinely complex multi-step
# request (buffer this, then clip that, then style each, then export) could burst 15-20 API
# calls in a few seconds, well past most free/low-tier providers' requests-per-minute limits.
# Small/typical turns (<=3 tool-call rounds) pay nothing at all; only once a turn is genuinely
# getting large does it start spacing its own remaining calls out, proportional to how large it's
# getting -- throttling exactly the requests that are actually at risk, not every request.
PACING_THRESHOLD_ITERATIONS = 3
PACING_DELAY_SECONDS = 1.2

# Dynamic max_tokens scaling by iteration (2026-09-19, cost/performance pass): every
# client.complete() call in the loop below used to request the same DEFAULT_MAX_TOKENS
# (providers/base.py) regardless of what that particular call was actually likely to produce.
# A mid-turn tool-dispatch response (just a tool_calls block, little/no prose) genuinely never
# needs anywhere near the full budget, but the FIRST call of a turn is deliberately exempted
# from any cut -- it's the single most common shape a turn takes (a plain question with no
# tool call at all), and that's exactly the response most likely to be a long free-text
# synthesis needing the full budget, so capping it would risk truncating a normal one-shot
# answer. Every call after that is known to be a continuation of an already-in-progress
# tool-calling turn -- still allowed a materially smaller budget (half, not a hard 1-tool-call
# minimum) since even half of DEFAULT_MAX_TOKENS remains far larger than any real final-
# synthesis reply this plugin has produced, keeping the truncation risk low while still
# recovering real savings on the iterations that are, in practice, mostly short tool calls.
INTERMEDIATE_MAX_TOKENS = DEFAULT_MAX_TOKENS // 2


def _max_tokens_for_iteration(iteration_index):
    """See INTERMEDIATE_MAX_TOKENS's own comment -- iteration 0 always gets the full budget,
    every later iteration of the same turn gets the reduced one."""
    return DEFAULT_MAX_TOKENS if iteration_index == 0 else INTERMEDIATE_MAX_TOKENS

# Live-reported, 2026-09-19: on two separate runs of the identical "Health facilities
# beyond one hour's travel" request -- even WITH a correct task_directive already in the
# system prompt naming calculate_service_area/travel_time_matrix/etc. -- the model instead
# spent its whole MAX_ITERATIONS budget calling execute_pyqgis_script over and over trying
# to probe the filesystem/interpreter for a "real" data file (os/sys/QDir/pathlib imports,
# all correctly rejected by the sandbox), never once calling a directed tool, and failed
# the turn outright. A prompt-level fix ("LAST RESORT ONLY" is already execute_pyqgis_
# script's own tool description) clearly isn't reliable enough on its own -- this is a
# deterministic, code-level circuit breaker for the specific pattern that actually
# recurred: N consecutive execute_pyqgis_script calls in the SAME turn, every one rejected
# by the safety sandbox, is a strong signal the model is flailing rather than making
# progress. 3 was chosen as tight enough to interrupt this pattern well before it can burn
# through a 20-call budget, loose enough that a single legitimate blocked attempt (the
# model tries something reasonable, gets told no, tries a different approach) never
# triggers it.
SANDBOX_FLAILING_THRESHOLD = 3

# Mid-turn context compaction (same rate-limit/size-resilience work): the in-flight `messages`
# list for ONE turn keeps every prior tool call's result appended in full and re-sends the whole
# thing on every subsequent client.complete() call -- for a large task this grows the per-call
# payload unbounded, worsening both token-rate-limit exposure and the separate risk of hitting a
# provider's context-length ceiling outright. Only the most recent N tool results are kept in
# full; older ones (that succeeded -- see _compact_old_tool_results) get replaced with a short
# placeholder. This list (messages) is turn-local -- see run()'s own comment on
# conversation_history -- so compaction here never touches persisted conversation memory, only
# what gets sent for the REST of the turn already in flight.
MAX_FULL_TOOL_RESULTS_PER_TURN = 8
# Real live report, 2026-09-16: a Gemini 400 "input token count exceeds the maximum number of
# tokens allowed 1048576" after only 5 tool calls -- well under MAX_FULL_TOOL_RESULTS_PER_TURN,
# so the count-based window above never even kicked in. Root cause: inspect_canvas_visually
# (tools/multimodal_remote_sensing.py) returns a full base64-encoded PNG of the map canvas as
# its "image_b64" field -- a single call can easily be hundreds of thousands of tokens on its
# own, dwarfing every other tool's JSON output by orders of magnitude, and (unlike the 8-result
# window) needs no accumulation of many tool calls to blow the budget -- one is enough. The
# model only needs to see an image result once, right after the call that produced it; keeping
# it in full for every subsequent iteration of the same turn is pure waste. See
# _compact_old_tool_results's own updated comment for the size-based rule this adds.
_LARGE_TOOL_RESULT_CHAR_THRESHOLD = 20000
_COMPACTED_TOOL_RESULT_PLACEHOLDER = json.dumps({
    "note": "Result omitted from this request to keep it within size/rate limits -- "
            "this action already completed successfully earlier in this turn.",
})


def _accepts_confirmed(func):
    """True if `func` can take a `confirmed` keyword. Only the destructive-action tools declare
    it; the cloud-data override (agent/egress gate) confirms calls to ANY tool, most of which
    (execute_pyqgis_script, get_attributes, export_to_csv ...) do not. Injecting confirmed=True
    into those raised TypeError, so a user's Confirm click could never complete -- found in the
    rc7 smoke test, 2026-09-30 (tracker F02). The egress gate itself is bypassed by
    user_confirmed=True, so the tool has no use for the flag."""
    import inspect
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return "confirmed" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


class CartogenAi:
    def __init__(self):
        # Guards conversation_history against a genuine cross-thread race: run() executes
        # on the background QgsTask thread (see task_runner.py), but chat_tab_widget.py's
        # image-attachment handler (_analyze_attached_image or similar) appends to
        # agent.conversation_history directly from the main Qt thread while a turn could
        # still be in flight on the background thread. Created first, before anything else
        # in __init__, so it's always available no matter which of this method's several
        # conversation_history assignments below runs. See history_manager.py for why the
        # RLock (not Lock) lives there now, alongside the history list itself.
        self._history_manager = HistoryManager()

        from ...infrastructure.auth import CredentialManager
        settings = QgsSettings()
        provider_name = normalize_provider(settings.value(SETTINGS_PROVIDER, "openrouter"))
        key = CredentialManager.get_credential(provider_name)

        # When a model setting is the "auto" sentinel, use the provider's normal
        # default as a safe starting model, but remember to re-pick per request
        # in run() based on query complexity (see _apply_auto_model_selection).
        self._auto_model_provider = None
        # The model the client was built with while in auto mode: what "complex" requests use, and
        # what every request goes back to after a cheaper pick for a simple one.
        self._auto_default_model = None

        def resolve_model(model_key, safe_starting_model, default_to_auto=True):
            # "Nothing saved yet" defaults to the auto sentinel (not
            # safe_starting_model) -- so a fresh install with no explicit model
            # choice gets complexity-based auto-routing out of the box instead
            # of silently pinning to the priciest configured model forever.
            # safe_starting_model is still used as the model to actually
            # construct the client with while in auto mode, and as the
            # fallback if a stored value is somehow empty. Anyone who has
            # already picked a specific model keeps exactly that -- this only
            # changes behavior for installs that never touched the setting.
            # default_to_auto=False (Ollama only) opts out: local models aren't
            # a cost concern, and complexity-based naming heuristics don't
            # translate to an arbitrary local model catalog the way they do
            # for hosted providers.
            fallback = AUTO_SENTINEL if default_to_auto else safe_starting_model
            raw = settings.value(model_key, fallback)
            if raw == AUTO_SENTINEL:
                self._auto_model_provider = provider_name
                self._auto_default_model = safe_starting_model
                return safe_starting_model
            return raw or safe_starting_model

        cli_classes = {
            "claude_cli": (ClaudeCliClient, SETTINGS_CLAUDE_CLI_MODEL),
            "codex_cli": (CodexCliClient, SETTINGS_CODEX_CLI_MODEL),
            "agy_cli": (AgyCliClient, SETTINGS_AGY_CLI_MODEL),
        }

        def make_cli_client(name, profile_dir=None):
            cli_class, cli_model_key = cli_classes[name]
            cli_model = settings.value(cli_model_key, AUTO_SENTINEL)
            return cli_class(executable=settings.value(cli_path_setting_key(name), "") or None,
                             model=None if cli_model in (None, "", AUTO_SENTINEL) else str(cli_model), profile_dir=profile_dir)

        if provider_name == "gemini":
            gemini_model = resolve_model(SETTINGS_GEMINI_MODEL, "gemini-flash-latest")
            self.client = GeminiClient(api_key=key, model=gemini_model)
        elif provider_name == "ollama":
            url = key if key else "http://localhost:11434/v1/chat/completions"
            if not url.endswith("chat/completions"):
                url = url.rstrip("/") + "/v1/chat/completions"
            ollama_model = resolve_model(SETTINGS_OLLAMA_MODEL, "llama3.1", default_to_auto=False)
            self.client = OllamaClient(endpoint_url=url, model=ollama_model)
        elif provider_name == "openai":
            openai_model = resolve_model(SETTINGS_OPENAI_MODEL, "gpt-5.6")
            self.client = OpenAIClient(api_key=key, model=openai_model)
        elif provider_name == "claude":
            claude_model = resolve_model(SETTINGS_CLAUDE_MODEL, "claude-opus-5")
            self.client = ClaudeClient(api_key=key, model=claude_model)
        elif provider_name in CLI_PROVIDERS:
            # Experimental CLI bridge (PLAN-038): the model is a locally installed vendor CLI on the user's own login. No auto
            # routing (the CLI picks its own default when no model is named), and the executable path is a plain setting, not a
            # credential. The client has no base_url, so the egress gate treats it as a non-local provider, which is correct: the
            # prompt leaves the machine through the vendor's service.
            self.client = make_cli_client(provider_name)
        elif provider_name == ROUTER_PROVIDER:
            # PLAN-088: several CLI backends in one chat. The backend list is the router's own "program" setting.
            try:
                self.client = build_router(settings.value(cli_path_setting_key(ROUTER_PROVIDER), "") or "", make_cli_client)
            except ValueError:
                self.client = EmptyRouterClient()
        elif provider_name == "cartogen":
            cartogen_model = resolve_model(SETTINGS_CARTOGEN_MODEL, CARTOGEN_FALLBACK_MODELS[0])
            # No gateway is deployed anywhere this repo can reach yet (see
            # providers/cartogen.py's module docstring) -- gateway_url stays None
            # (client falls back to its own GATEWAY_BASE_URL placeholder) unless
            # someone has explicitly set this for local/self-hosted testing.
            gateway_url = settings.value(SETTINGS_CARTOGEN_GATEWAY_URL, None) or None
            self.client = CartogenClient(api_key=key, model=cartogen_model, base_url=gateway_url)
        else:
            # OpenRouter already has its own multi-model fallback chain (see
            # openrouter.py FALLBACK_MODELS + 429/404 handling), which plays the
            # same role the generic complexity-based auto-selector plays for
            # every other provider. So "auto" here deliberately means "leave
            # that chain alone" rather than routing through
            # _auto_model_provider, which would otherwise overwrite
            # self.client.model with a single picked model on every request
            # and silently disable OpenRouter's own fallback behavior.
            openrouter_model = settings.value(SETTINGS_OPENROUTER_MODEL, AUTO_SENTINEL)
            if openrouter_model and openrouter_model != AUTO_SENTINEL:
                self.client = OpenRouterClient(api_key=key, model=openrouter_model)
            else:
                self.client = OpenRouterClient(api_key=key)


        self.memory_manager = SpatialMemoryManager()
        self.task_manager = AgentTaskManager()

        # Bind active task and memory managers to task tool execution handlers
        bind_agent_context(self.task_manager, self.memory_manager)

        # Turn-scoped operation log + best-effort undo (point 20 of the QGIS
        # production-architecture review) -- reset at the start of every run()
        # call, see transactions.py's own docstring for exactly what it covers.
        self._transaction_log = TurnTransactionLog()
        bind_transaction_log(self._transaction_log)

        # IMPLEMENTATION_TRACKER.md §1.6, option (b): plan-validation gate for DELETE/PUBLISH
        # tool calls, feature-flagged off by default (SETTINGS_PLAN_VALIDATION_GATE_ENABLED).
        # Same turn-scoped reset lifecycle as _transaction_log above -- see plan_gate.py.
        self._plan_gate = PlanValidationGate()

        # F21: what the cloud model may see about a protected layer (field names) follows the same egress-gate
        # settings and provider as the gate itself; read lazily so a Settings change applies on the next call.
        from ..models import model_view
        model_view.set_policy_provider(self._model_view_policy)

        # Usage-pattern tracking (self-learning mechanism 3, 2026-09-02): one
        # provider-usage sample per session, since CartogenAi() is constructed
        # once per session (see _get_agent() in plugin_main.py). Feeds both the
        # formatted memory context surfaced to the model and
        # learning.maybe_infer_preferences()'s passive preference detection
        # (mechanism 1), called after tool executions below.
        learning.record_provider_usage(self.memory_manager, provider_name)

        # Last successful tool call this session -- (name, args) or None. Used by
        # run() to attach a detected correction (mechanism 2) to the action it's
        # actually correcting, rather than just the bare user text.
        self._last_tool_call = None

        # CartogenAi() is always constructed synchronously from the main Qt
        # thread (via _get_agent() in plugin_main.py), so touching QgsProject
        # here to restore project-bound chat history is safe.
        from .chat_persistence import load_chat_history
        self.conversation_history = load_chat_history()
        # Plain text of what this conversation actually contained (user messages, project summary, tool results), kept
        # UNCOMPACTED because mid-turn compaction shrinks old tool results in `messages`. response_guard checks the final
        # answer's numbers, place names and terrain claims against it (GitHub #75). Bounded; cleared with the history.
        self._grounding_texts = []
        self.dispatcher = ToolDispatcher(self)

        # Session-scoped token usage totals -- see usage_tracker.py's own docstring for
        # the "why" (docs/archive/ENGINEERING_PRODUCT_UX_REVIEW_2026-08-20.md SS3.2).
        self._usage_tracker = UsageTracker()

    @property
    def tools_schema(self):
        return TOOLS_SCHEMA

    def _get_call_log(self):
        """Per-call measurement log (call_metrics.CallLog); lazy for the same reason as _get_usage_tracker."""
        log = self.__dict__.get("_call_log")
        if log is None:
            log = call_metrics.CallLog()
            self._call_log = log
        return log

    def get_turn_call_records(self):
        """The measured/estimated records of the turn that just ran (call_metrics), oldest first."""
        return self._get_call_log().turn_records(self.__dict__.get("_current_turn_id"))

    def get_turn_usage_detail_text(self):
        """'This turn: 5 calls, 131,878 input (51,200 cached) + 2,100 output tokens; last call 27,400 input', observed only."""
        return call_metrics.turn_usage_line(self.get_turn_call_records())

    def _record_model_call(self, turn_id, call_index, tools, messages, started, usage, outcome, tool_calls=0, model=None,
                           response=None, error=None):
        """Builds, stores and logs one call record. Never raises: measurement must not break a turn."""
        with contextlib.suppress(Exception):
            client = getattr(self, "client", None)
            record = call_metrics.new_record(
                turn_id, call_index, model or getattr(client, "model", None), type(client).__name__, tools, messages, started)
            call_metrics.finish_record(record, usage, call_metrics.monotonic() - started, tool_calls, outcome)
            self._get_call_log().add(record)
            log_event("model_call", tag="Agent", error=(outcome not in ("ok", "cancelled")),
                      **{k: record[k] for k in ("call_index", "model", "latency_ms", "input_tokens", "cached_tokens", "output_tokens",
                                                 "tool_count", "tool_calls", "outcome", "est_system_tokens", "est_tools_tokens",
                                                 "est_history_tokens", "est_user_tokens") if record.get(k) is not None},
                      tool_names=",".join(record["tool_names"]) if call_index == 0 else "")
        trace = self._api_trace()
        if trace is not None:
            client = getattr(self, "client", None)
            trace.record(turn_id, call_index, type(client).__name__, model or getattr(client, "model", None), messages, tools,
                         response=response, usage=usage, latency_ms=int((call_metrics.monotonic() - started) * 1000),
                         outcome=outcome, error=error)

    def _api_trace(self):
        """The raw model-call trace (core/agent/api_trace.py) when the user switched it on in Settings, else None. Never raises."""
        try:
            if str(QgsSettings().value(SETTINGS_API_TRACE_ENABLED, False)).lower() not in ("true", "1"):    # QSettings may hand back text
                return None
            trace = self.__dict__.get("_api_trace_obj")
            if trace is None:
                from .tools._paths import resolve_output_path
                trace = api_trace.ApiTrace(resolve_output_path(api_trace.relative_folder()))
                self._api_trace_obj = trace
            return trace
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_api_trace", error_class=type(_exc).__name__, error=True)
            return None

    def _get_usage_tracker(self):
        """Mirrors _get_history_lock()'s own lazy-init pattern (see its docstring):
        tests that construct CartogenAi via __new__() to skip __init__ entirely still
        get a working tracker on first access instead of an AttributeError."""
        tracker = self.__dict__.get("_usage_tracker")
        if tracker is None:
            tracker = UsageTracker()
            self._usage_tracker = tracker
        return tracker

    @property
    def session_usage(self):
        return self._get_usage_tracker().usage

    def _get_history_manager(self):
        """__init__ always creates _history_manager, but several tests in this codebase
        construct CartogenAi via CartogenAi.__new__(CartogenAi) to skip __init__ entirely
        (avoiding real QGIS/API-key setup) and hand-assign only the attributes they need --
        confirmed in tests/test_agent_runner.py. Lazily creating it here on first use
        (instead of every call site assuming __init__ ran) means those test doubles keep
        working without each one needing to know a new attribute exists. A benign race on
        first creation (two threads both finding none yet) isn't a practical concern here
        -- real usage always goes through __init__ first, which sets it before the instance
        is ever handed to another thread."""
        manager = self.__dict__.get("_history_manager")
        if manager is None:
            manager = HistoryManager()
            self._history_manager = manager
        return manager

    def _get_history_lock(self):
        return self._get_history_manager().lock

    @property
    def conversation_history(self):
        return self._get_history_manager().history

    @conversation_history.setter
    def conversation_history(self, value):
        self._get_history_manager().history = value

    def clear_history(self):
        with self._get_history_lock():
            self.conversation_history = []
        self._grounding_texts = []
        self._recent_tools = ((), 0)       # a new conversation does not inherit the last one's tools
        self.task_manager.clear_plan()

    def _accumulate_usage(self, usage):
        """Adds one API call's token usage into the session running total.
        See usage_tracker.UsageTracker.accumulate for the real logic -- this
        stays a thin delegator (rather than being removed) because
        chat_tab_widget.py and test_new_tools.py's usage-reporting suite call
        it directly on the agent object."""
        self._get_usage_tracker().accumulate(usage)

    def get_turn_usage_text(self):
        """'This turn ~N tokens (K calls)' for the turn that just ran, or None. See UsageTracker.turn_text."""
        return self._get_usage_tracker().turn_text()

    def _turn_limits(self):
        """(max tool-call rounds, max tokens) for one request. Settings override; a bad value falls back to the
        defaults (MAX_ITERATIONS, DEFAULT_TURN_TOKEN_BUDGET). The round cap is clamped to 1-100; a stored 0 means no token limit."""
        cap, budget = MAX_ITERATIONS, DEFAULT_TURN_TOKEN_BUDGET
        try:
            settings = QgsSettings()
            raw_cap = settings.value(SETTINGS_MAX_TOOL_ITERATIONS, None)
            raw_budget = settings.value(SETTINGS_MAX_TURN_TOKENS, None)
            if raw_cap not in (None, ""):
                cap = min(max(int(raw_cap), 1), 100)
            if raw_budget not in (None, ""):
                budget = max(int(raw_budget), 0)
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_turn_limits", error_class=type(_exc).__name__, error=True)
            cap, budget = MAX_ITERATIONS, DEFAULT_TURN_TOKEN_BUDGET
        return cap, budget

    def get_session_usage_text(self):
        """Short, human-readable summary of this session's token usage for
        ui/dock_widget.py's usage_label. See usage_tracker.UsageTracker.summary_text
        for the real logic and its full rationale -- this stays a thin delegator for
        the same reason as _accumulate_usage above."""
        return self._get_usage_tracker().summary_text()

    def reload_chat_history(self):
        """Re-reads project-bound chat history from QgsProject. Call this after
        the active QGIS project changes (readProject/cleared signals) -- the
        agent instance is cached and reused across projects (see _get_agent()
        in plugin_main.py), so without this its conversation_history would
        stay stuck on whichever project was active when it was constructed.
        Must be called from the main Qt thread (QgsProject is not thread-safe). The
        reassignment itself is still lock-protected, alongside every other
        conversation_history mutation -- see history_manager.py's own docstring."""
        from .chat_persistence import load_chat_history
        new_history = load_chat_history()
        with self._get_history_lock():
            self.conversation_history = new_history
        self.reset_project_scoped_state()

    def reset_project_scoped_state(self):
        """Drops what belongs to the PREVIOUS project: the task plan and any pending confirmation preview, the tools carried over
        from the last turn, the grounding texts, the last tool call and a pending stray-fragment flag.

        rc22 live smoke (H5, T4, J4, V4, A4/A5): the agent instance is cached across projects, and only the chat history was
        reloaded, so a plan or a pending "Apply" from the earlier project resurfaced in a fresh project's chat and a plain "Yes"
        resumed the old request (an INFORM styling plan in the JIAF project; a print layout from an earlier fragment instead of the
        requested export). Called from reload_chat_history, i.e. on every project switch."""
        with contextlib.suppress(Exception):
            self.task_manager.clear_plan()
            self.task_manager.plan_history = []
        with contextlib.suppress(Exception):
            self._transaction_log.clear()
        self._recent_tools = ((), 0)
        self._grounding_texts = []
        self._last_tool_call = None
        self._stray_fragment_turn = False

    def _is_project_inspector_enabled(self) -> bool:
        """§1.5 option (b), OFF by default. Mirrors prompt_refiner.is_refinement_enabled()'s
        exact shape (QGIS_AVAILABLE guard, try/except, never raises)."""
        if not QGIS_AVAILABLE:
            return False
        try:
            return bool(QgsSettings().value(SETTINGS_PROJECT_INSPECTOR_ENABLED, False, type=bool))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_is_project_inspector_enabled", error_class=type(_exc).__name__, error=True)
            return False

    def _is_compact_schemas_enabled(self) -> bool:
        """LR-24 compact tool schemas (services/schema_compaction.py), OFF by default until a measured model run shows no loss in tool
        choice (owner decision 2026-12-10). Same shape as _is_project_inspector_enabled; never raises."""
        if not QGIS_AVAILABLE:
            return False
        try:
            return bool(QgsSettings().value(SETTINGS_COMPACT_TOOL_SCHEMAS, False, type=bool))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_is_compact_schemas_enabled", error_class=type(_exc).__name__, error=True)
            return False

    def _compact_turn_tools(self, active_tools):
        """The turn's tools with the lower-ranked ones in short form when the setting is on, else unchanged. Records which were compacted
        so _expand_called_tool can restore one the model calls. Logs sizes only (metadata), never schema text."""
        from ..services import schema_compaction
        self._compacted_tools = set()
        if not self._is_compact_schemas_enabled():
            return active_tools
        tools, self._compacted_tools = schema_compaction.compact_offered(active_tools)
        log_event("tool_schemas_compacted", tag="Agent", count=len(self._compacted_tools),
                  chars_before=schema_compaction.size(active_tools), chars_after=schema_compaction.size(tools))
        return tools

    def _expand_called_tool(self, active_tools, name):
        """A compacted tool the model has just called is sent in full for the rest of the turn (its notes matter for a retry or a second call)."""
        from ..services import schema_compaction
        tools, self._compacted_tools = schema_compaction.expand(active_tools, name, TOOLS_SCHEMA, getattr(self, "_compacted_tools", set()))
        return tools

    def _model_view_policy(self):
        """(gate mode, provider is local, strict) for models/model_view.py."""
        base_url = getattr(getattr(self, "client", None), "base_url", None)
        return egress_gate.read_mode(), egress_gate.is_local_endpoint(base_url), egress_gate.read_strict()

    def _egress_gate_decision(self, name, filtered_args):
        """Cloud-provider egress gate (docs/OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md): would
        this call send protected layer data to a non-local provider? Returns None (proceed) or
        egress_gate.evaluate()'s decision dict. Off by default -- returns before touching anything
        else, so it costs nothing and needs no per-instance state when the mode is "off".

        If the check itself fails in enforce mode the call is BLOCKED rather than let through: a
        privacy gate that silently fails open is worse than one that occasionally over-blocks."""
        mode = egress_gate.read_mode()
        if mode == egress_gate.MODE_OFF:
            return None
        try:
            from qgis.core import QgsProject
        except ImportError:
            return None
        try:
            from .protection import lookups
            project = QgsProject.instance()

            all_layers = list(project.mapLayers().values())
            get_level, get_sources = lookups(all_layers)      # one lineage-following lookup, shared with the export gate (PLAN-016 item 2)

            # A client with no readable endpoint (OpenRouter's, for one) counts as non-local --
            # the safe direction for a privacy gate.
            base_url = getattr(getattr(self, "client", None), "base_url", None)
            return egress_gate.evaluate(
                mode=mode,
                provider_is_local=egress_gate.is_local_endpoint(base_url),
                tool_name=name,
                arguments=filtered_args,
                project_layer_names=[lyr.name() for lyr in project.mapLayers().values()],
                get_level=get_level,
                get_sources=get_sources,
                strict=egress_gate.read_strict(),
                visible_layer_names=self._visible_layer_names(project) if name in egress_gate.VISIBLE_LAYER_TOOLS else None,
            )
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_egress_gate_decision", error_class=type(_exc).__name__, error=True)
            if mode == egress_gate.MODE_ENFORCE:
                return egress_gate.check_failed_decision(name)
            return None

    @staticmethod
    def _visible_layer_names(project):
        """Names of the layers whose checkbox is on in the layer tree: what a picture of the map shows (PLAN-032). MAIN THREAD."""
        return [node.layer().name() for node in project.layerTreeRoot().findLayers() if node.isVisible() and node.layer() is not None]

    def _detach_canvas_image(self, tool_result, image_messages):
        """Takes the map picture out of a tool result (it would cost hundreds of thousands of tokens as text) and queues it, with its legend and
        layer list, as a user image message for after this round's tool messages (PLAN-032). Returns the result without the picture."""
        client = getattr(self, "client", None)
        vision = canvas_capture.provider_supports_vision(type(client).__name__, getattr(client, "model", None))
        clean, message = canvas_capture.split_image(tool_result, vision)
        image_messages.extend([message] if message else [])
        return clean

    @staticmethod
    def _add_image_messages(messages, image_messages):
        """Adds this round's picture message(s) after the tool messages, first replacing any older picture so only the newest is sent again."""
        if image_messages:
            canvas_capture.compact_old_images(messages)
            messages.extend(image_messages)

    def _is_plan_gate_enabled(self) -> bool:
        """§1.6 option (b), OFF by default. Mirrors prompt_refiner.is_refinement_enabled()'s
        exact shape (QGIS_AVAILABLE guard, try/except, never raises)."""
        if not QGIS_AVAILABLE:
            return False
        try:
            return bool(QgsSettings().value(SETTINGS_PLAN_VALIDATION_GATE_ENABLED, False, type=bool))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_is_plan_gate_enabled", error_class=type(_exc).__name__, error=True)
            return False

    def _register_preview_task(self, name, args, res):
        """Registers the dedicated, confirmable safety task for a PREVIEW_REQUIRED result --
        one code path for the destructive-action gate AND the cloud-data override, so the two
        can never disagree about what "Confirm" does."""
        # Register a DEDICATED preview safety task -- never reuse tasks[0] of
        # whatever plan happens to already be active. Real live bug, 2026-09-16:
        # this used to only start a fresh plan `if not self.task_manager.tasks`,
        # so when a plan from an earlier, unrelated turn was still active (the
        # common case -- plans aren't cleared between turns), the preview state
        # got glued onto tasks[0], silently overwriting an already-DONE task's
        # status/result with this gate's PREVIEW_READY state. add_task() appends
        # instead, so a pending confirmation can never collide with an existing
        # task that already means something else.
        # rc11 smoke test (#125): a vague reply made the model retry the same action through another tool, and every blocked
        # attempt left its own pending preview -- one typed "confirm" then ran a leftover from an earlier attempt. Only the
        # newest preview stays pending; older ones are closed so a confirmation always means the card on screen.
        for older in self.task_manager.tasks:
            if older.get("status") == "PREVIEW_READY" and older.get("pending_tool"):
                self.task_manager.update_task(older["id"], "FAILED", "Superseded by a newer confirmation request")
        if not self.task_manager.tasks:
            self.task_manager.create_plan(
                f"Safety Gate Preview: {name}",
                [f"Preview {name} operation"]
            )
            preview_task = self.task_manager.tasks[0]
        else:
            preview_task = self.task_manager.add_task(f"Preview {name} operation")["task"]
        self.task_manager.set_task_preview(
            task_id=preview_task["id"],
            code_snippet=res.get("code_snippet", ""),
            rationale=res.get("rationale", ""),
            is_destructive=res.get("is_destructive", True)
        )
        # Attach pending execution arguments to the SAME dedicated task object
        # (set_task_preview mutates self.task_manager.tasks in place, so
        # preview_task -- taken from that same list -- reflects it here too).
        preview_task["pending_tool"] = name
        preview_task["pending_args"] = res.get("arguments", {**args, "confirmed": True})
        preview_task["egress_override"] = bool(res.get("egress_override"))

    def _is_stray_fragment_turn(self, user_query):
        """True when this turn's message is a stray fragment (task_matcher.is_stray_fragment) and nothing is waiting for a reply:
        no pending confirmation card, and the assistant's last message did not ask a question. Never raises."""
        try:
            from . import task_matcher
            if any(t.get("status") == "PREVIEW_READY" for t in self.task_manager.tasks):
                return False
            previous = ""
            for message in reversed(self._read_history_snapshot()):
                if isinstance(message, dict) and message.get("role") == "assistant" and isinstance(message.get("content"), str):
                    previous = message["content"]
                    break
            return task_matcher.is_stray_fragment(user_query, previous)
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_is_stray_fragment_turn", error_class=type(_exc).__name__, error=True)
            return False

    def _egress_precheck(self, name, args, filtered_args, user_confirmed):
        """The egress gate's verdict for one call, shared by every dispatch path so none can skip it. Returns (blocked result or None, the gate's
        decision or None, whether a person's confirmation overrode a block). A block registers the confirmable card, exactly as before. MAIN THREAD
        when it can reach QgsProject (the callers marshal it). PLAN-051: _execute_two_phase_tool used to have no call to this at all."""
        egress = self._egress_gate_decision(name, filtered_args)
        egress_overridable = egress is not None and egress["action"] == "block" and bool(egress.get("layers"))
        egress_override_applied = egress_overridable and user_confirmed
        if egress is not None and egress["action"] == "block" and not egress_override_applied:
            log_event("egress_blocked", tag="Agent", tool=name, layer_count=len(egress.get("layers") or {}))
            if egress_overridable:
                # The confirmable task MUST be registered here: without it nothing confirmable exists, a typed "confirm" reaches the model
                # instead of the plugin, and the model improvises (rc7 smoke test F02/F03, 2026-09-30).
                blocked = egress_gate.preview_required(name, filtered_args, egress, downloads=name in TWO_PHASE_TOOLS)
                self._register_preview_task(name, args, blocked)
                return blocked, egress, False
            return egress["result"], egress, False
        if egress_override_applied:
            log_event("egress_override_confirmed", tag="Agent", tool=name, layer_count=len(egress["layers"]))
        return None, egress, bool(egress_override_applied)

    def _stray_fragment_block(self, name, user_confirmed):
        """The refusal for a tool that would change something on a stray-fragment turn, else None (GitHub #130: a stray pasted fragment such as
        "template: access_map" is not a request, but a real model improvised calls for it and created a layout). Such a turn may still READ the project
        (the model can ask what the user wants), but nothing may be created, changed, deleted or written until the user says what they want. A
        human-confirmed card still runs. One check for both dispatch paths: _execute_two_phase_tool did not ask it until PLAN-055 gap B, so a fragment
        could still make the model fetch and add layers. Pure given the turn flag."""
        if (getattr(self, "_stray_fragment_turn", False) and not user_confirmed
                and tool_operations.get_tool_operation_type(name) in (
                    tool_operations.CREATE, tool_operations.MODIFY, tool_operations.DELETE, tool_operations.PUBLISH)):
            log_event("stray_fragment_blocked", tag="Agent", tool=name)
            return {"error": ("The user's last message is a short fragment, not a request, so nothing was changed. "
                              "Ask the user what they want to do with it before creating, editing or exporting anything."),
                    "blocked": True}
        return None

    def _real_execute_tool(self, name, arguments, user_confirmed: bool = False):
        func = TOOL_REGISTRY.get(name)
        if func is None:
            return {"error": f"Unknown tool: {name}"}
        try:
            args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
        except (TypeError, ValueError) as e:
            return {"error": f"Invalid tool arguments: {e}"}
        # A well-formed JSON document that isn't an object (a bare string, list, or number)
        # decodes successfully -- json.loads has no way to reject that on its own. A
        # double-JSON-encoded tool-call arguments string (a known real-world quirk: the
        # model's own arguments field is itself a JSON-encoded string, so parsing it once
        # yields a plain string, not the intended object) hits exactly this shape. Without
        # this check, the next line's args.items() raises an uncaught 'str' object has no
        # attribute 'items' -- same bug class as the already-fixed usage-parsing crashes
        # (extract_openai_style_usage, providers/base.py), just a different call site.
        if not isinstance(args, dict):
            return {"error": f"Invalid tool arguments: expected an object, got {type(args).__name__}."}

        # Dispatcher-level schema enforcement: filter out any argument keys not in the registered tool schema
        schema_props = {}
        for item in TOOLS_SCHEMA:
            fn_def = item.get("function", {})
            if fn_def.get("name") == name:
                schema_props = fn_def.get("parameters", {}).get("properties", {})
                break

        # Strip unadvertised arguments (prevents model self-approval via injected parameters)
        filtered_args = arg_repair.repair_path_arguments({k: v for k, v in args.items() if k in schema_props})
        if user_confirmed and _accepts_confirmed(func):
            filtered_args["confirmed"] = True

        blocked_fragment = self._stray_fragment_block(name, user_confirmed)
        if blocked_fragment is not None:
            return blocked_fragment

        # §1.6 option (b) plan-validation gate: checked BEFORE the call, not after --
        # blocking here means the DELETE/PUBLISH tool's own side effects never happen at
        # all, rather than happening and then being reported as needing a plan retroactively.
        gate_response = self._plan_gate.check(name, self._is_plan_gate_enabled())
        if gate_response is not None:
            return gate_response

        # Egress gate: also BEFORE the call, for the same reason -- a blocked call must never
        # execute, since executing is what reads the protected layer -- UNLESS a human has
        # already confirmed the override via the SAME UI Confirm-button path destructive
        # actions use (user_confirmed=True never comes from the model; see filtered_args'
        # own "confirmed" handling above). IMPLEMENTATION_TRACKER.md §1.4 decision 2.
        blocked, egress, egress_override_applied = self._egress_precheck(name, args, filtered_args, user_confirmed)
        if blocked is not None:
            return blocked

        try:
            layers_before = self._loaded_layer_ids()
            res = func(**filtered_args)
            if egress is not None and egress["action"] == "warn" and isinstance(res, dict):
                res["egress_warning"] = egress["warning"]
            if egress_override_applied and isinstance(res, dict):
                res["egress_override_note"] = (
                    "User confirmed sending protected data ({}) to a cloud provider for this call.".format(", ".join(sorted(egress["layers"])))
                )
            if name == "create_plan" and isinstance(res, dict) and res.get("success"):
                self._plan_gate.mark_plan_created()
            if isinstance(res, dict):
                if res.get("status") == "PREVIEW_REQUIRED":
                    self._register_preview_task(name, args, res)

                elif res.get("success"):
                    self.memory_manager.log_spatial_action(name, str(args))
                    learning.record_tool_usage(self.memory_manager, name)
                    learning.maybe_infer_preferences(self.memory_manager)
                    self._last_tool_call = (name, args)
                    self._tag_created_layers(name, args, res, layers_before)
                    if name not in TASK_MANAGEMENT_TOOLS:
                        self.task_manager.auto_advance_if_unambiguous(f"{name} succeeded", tool_name=name)
            # One exit for every dispatch path: a tool that returns nothing is reported as a failure here, so the inline and the
            # dispatcher-thread paths no longer disagree (the model used to see a bare null on one of them).
            return tool_results.ensure_result(res)
        except TypeError as e:
            message = f"Invalid arguments for {name}: {e}"
            if "required positional argument" in str(e):
                # DEF-12: execute_pyqgis_script arrived with no `script` and the model saw only Python's wording. An argument that is
                # absent is most often a reply cut off at the length limit while writing a long value, so say so.
                message += (" -- a required argument was not sent. If your last reply was cut off while writing a long value, "
                            "send a shorter one, or use a dedicated tool for this task.")
            return {"error": message, "error_class": type(e).__name__}
        except Exception as e:
            return {"error": f"Tool {name} failed: {e}", "error_class": type(e).__name__}

    def _on_dispatcher_thread(self):
        """True if the calling thread is already the dispatcher's own thread (normally
        the main Qt thread)."""
        try:
            return QThread.currentThread() == self.dispatcher.thread()
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_on_dispatcher_thread", error_class=type(_exc).__name__, error=True)
            return False

    def _live_layer_ids(self):
        """The live QgsProject's current layer ids, for transactions.py's
        before/after diff. Empty set with no error when QGIS isn't available
        or no project is open -- callers treat that as "nothing new ever
        detected", not a failure."""
        try:
            from qgis.core import QgsProject
        except ImportError:
            return set()
        try:
            return set(QgsProject.instance().mapLayers().keys())
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_live_layer_ids", error_class=type(_exc).__name__, error=True)
            return set()

    @staticmethod
    def _project_layer_facts(_unused=None):
        """Facts about the open project's layers (main thread); None outside QGIS, which skips preflight (an empty dict is a real,
        empty project). See discovery.gather_facts."""
        from . import discovery
        return discovery.gather_facts()

    def _evidence_start(self, user_query):
        """Create this request's evidence recorder when the user switched evidence on in Settings, else None. Never raises."""
        self._evidence = None
        try:
            if str(QgsSettings().value(SETTINGS_EVIDENCE_ENABLED, False)).lower() not in ("true", "1"):     # QSettings may hand back text
                return
            from .tools._paths import resolve_output_path
            self._evidence = evidence.EvidenceRecorder(
                resolve_output_path(evidence.relative_folder(f"t{getattr(self, '_turn_counter', 0) + 1}")), user_query)
            self._evidence.context = evidence.project_context(getattr(self, "client", None))
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="evidence_start", error_class=type(e).__name__, error=True)

    def _evidence_finish(self, final_text):
        recorder = getattr(self, "_evidence", None)
        self._evidence = None
        if recorder is None:
            return
        try:
            usage = self.get_turn_usage_detail_text() if hasattr(self, "get_turn_usage_detail_text") else ""
            recorder.finish(final_text, usage_line=usage or "",
                            screenshot_fn=lambda path: self._run_on_main_thread(self._save_canvas, path) is True)
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="evidence_finish", error_class=type(e).__name__, error=True)

    @staticmethod
    def _save_canvas(path):
        """Main thread: save the map canvas as an image. False when there is no canvas (headless)."""
        try:
            from qgis.utils import iface
        except ImportError:
            return False
        if iface is None:
            return False
        iface.mapCanvas().saveAsImage(path)
        return True

    @staticmethod
    def _layer_names(_unused=None):
        try:
            from qgis.core import QgsProject
        except ImportError:
            return []
        return sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())

    def _note_turn_call(self, name, arguments, result):
        """Remember (tool, arguments, result) for this turn so look_followup can see which map hints were never acted on."""
        try:
            args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
        except (TypeError, ValueError):
            args = {}
        calls = getattr(self, "_turn_calls", None)
        if calls is not None:
            calls.append((name, args if isinstance(args, dict) else {}, result))

    def _check_point_provenance(self, name, arguments, result):
        """Flags point positions the model typed that appear in neither the user's words nor any earlier tool result (see
        services/coordinate_provenance.py). Adds a note to the result the model reads and counts them for the final reply.
        Runs before this call's own result enters the grounding text, so a call cannot ground itself. Never raises."""
        try:
            if name not in coordinate_provenance.TOOLS or not isinstance(result, dict):
                return result
            args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
            total, bad = coordinate_provenance.check_call(name, args, result, "\n".join(getattr(self, "_grounding_texts", [])))
            if bad:
                self._turn_unverified_points = getattr(self, "_turn_unverified_points", 0) + len(bad)
                result["unverified_coordinates"] = [{"x": p[0], "y": p[1], "label": p[2]} for p in bad[:10]]
                result["coordinate_provenance_note"] = coordinate_provenance.result_note(total, bad)
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="point_provenance", error_class=type(e).__name__, error=True)
        return result

    def _exec_recorded(self, name, arguments):
        """_execute_tool, plus an evidence entry (real arguments, result, timing, layers created) when evidence is on."""
        recorder = getattr(self, "_evidence", None)
        if recorder is None:
            result = self._check_point_provenance(name, arguments, self._execute_tool(name, arguments))
            self._note_turn_call(name, arguments, result)
            return result
        before = self._run_on_main_thread(self._layer_names, None)
        started = time.monotonic()
        result = self._check_point_provenance(name, arguments, self._execute_tool(name, arguments))
        elapsed = (time.monotonic() - started) * 1000
        self._note_turn_call(name, arguments, result)
        try:
            after = self._run_on_main_thread(self._layer_names, None)
            new = [n for n in (after if isinstance(after, list) else []) if n not in (before if isinstance(before, list) else [])]
            try:
                args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
            except (TypeError, ValueError):
                args = str(arguments)
            recorder.record_call(name, args, result, elapsed, new)
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="evidence_record", error_class=type(e).__name__, error=True)
        return result

    def _run_steps(self, arguments, active_tools, turn_tool_log, turn_pending, guard, tool_step_callback, should_stop,
                   correlation_id, provider_name, image_messages=None, max_steps=step_runner.MAX_STEPS):
        """Run a validated chain of tool calls inside ONE model round trip (see step_runner's docstring for why).

        Every inner call goes through _execute_tool exactly like a call the model made on its own, so confirmations, the egress gate,
        undo snapshots and the stale-turn check all still apply; it is also recorded in turn_tool_log / turn_pending / the loop guard
        so the final-text reconciliation and the guards see what really ran. The chain stops at the first error, the first call
        waiting for the user's Confirm, a Stop request or a guard stop. Mutates turn_tool_log and turn_pending in place."""
        steps, problem = step_runner.parse_steps(arguments)
        schemas = {t.get("function", {}).get("name"): t.get("function", {}).get("parameters", {}) for t in active_tools}
        if problem is None:
            problem = step_runner.validate_steps(steps, schemas, tool_operations.get_tool_operation_type, max_steps)
        if problem is None:
            facts = getattr(self, "_turn_facts", None)
            if facts is None:
                facts = self._run_on_main_thread(self._project_layer_facts, None)
            if isinstance(facts, dict) and not isinstance(facts.get("error"), str):    # None / error dict = no QGIS: skip preflight
                problem = step_runner.preflight(steps, facts, tool_operations.get_tool_operation_type)
        if problem:
            return {"error": problem, "completed": 0}
        results, summaries = [], []
        total = len(steps)
        for index, step in enumerate(steps, 1):
            tool = step["tool"]
            last = index == total
            if should_stop is not None and should_stop():
                return step_runner.final_result(total, summaries, stopped="Stopped by the user.")
            resolved, problem = step_runner.resolve_arguments(step.get("arguments", {}), results)
            if problem:
                return step_runner.final_result(total, [*summaries, step_runner.step_summary(index, tool, {"error": problem}, False, 300)],
                                                stopped=f"Step {index} ({tool}): {problem}")
            log_event("tool_call", tag="Agent", tool=tool, status="running", correlation_id=correlation_id, provider=provider_name)
            if tool_step_callback is not None:
                with contextlib.suppress(Exception):
                    tool_step_callback(tool, "running", None)
            started = time.monotonic()
            result = response_guard.annotate_not_run(self._exec_recorded(tool, json.dumps(resolved, default=str)))
            if image_messages is not None:
                result = self._detach_canvas_image(result, image_messages)       # PLAN-032: a map picture inside a chain reaches the model as a picture too
            failed = tool_results.is_error(result)
            turn_tool_log.append((tool, failed, tool_results.error_of(result)))
            guard.record_call(tool, resolved, failed, tool_results.error_of(result) or "", tool_operations.get_tool_operation_type(tool))
            status = tool_results.status_of(result)
            if status in response_guard.NOT_RUN_STATUSES:
                turn_pending.append(tool)
            elif not failed and tool in turn_pending:
                turn_pending[:] = [n for n in turn_pending if n != tool]
            log_event("tool_call", tag="Agent", tool=tool, status="failed" if failed else "done",
                      duration_ms=int((time.monotonic() - started) * 1000), correlation_id=correlation_id, provider=provider_name,
                      **({"error_class": tool_results.error_class_of(result), "error": True} if failed else {}))
            if tool_step_callback is not None:
                with contextlib.suppress(Exception):
                    tool_step_callback(tool, "failed" if failed else "done", tool_results.error_of(result))
            self._remember_grounding(json.dumps(result, default=str))
            results.append(result)
            not_run = status in response_guard.NOT_RUN_STATUSES
            summaries.append(step_runner.step_summary(index, tool, result, not (failed or not_run),
                                                      step_runner.LAST_RESULT_CHARS if last else step_runner.RESULT_CHARS))
            if failed:
                return step_runner.final_result(total, summaries, stopped=f"Step {index} ({tool}) failed: {tool_results.error_of(result)}")
            if not_run:
                return step_runner.final_result(total, summaries, stopped=f"Step {index} ({tool}) is waiting for the user's confirmation.",
                                                status=status)
            if guard.stop:
                return step_runner.final_result(total, summaries, stopped="Stopped by the loop guard.")
        return step_runner.final_result(total, summaries)

    def execute_confirmed(self, name, arguments):
        """What the Apply button runs (PLAN-051, hand-test row W1): the tool with a person's confirmation, wrapped like an ordinary call. The button
        used to call _real_execute_tool directly, so a confirmed write had no result checks and no transaction record (no Undo). MAIN THREAD (the UI).
        The after-steps never hide the tool's own result."""
        try:
            parsed = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
        except (TypeError, ValueError):
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        operation_type = tool_operations.get_tool_operation_type(name)
        ids_before, snapshot = self._capture_before(name, parsed)
        started = time.monotonic()
        with renders_paused():      # canvas drawing on worker threads must not race the tool's project changes (core/canvas_pause.py)
            result = self._real_execute_tool(name, arguments, user_confirmed=True)
        # Metadata only, like the loop's own tool_call line. Before 2026-11-26 an Apply left NO line in the log, so the owner's C28 row (Apply on a 5 MB boundary download, 'completed' and
        # no layer) could not be told apart from "never ran": the only trace was the chat message, which is not saved with the project.
        with contextlib.suppress(Exception):
            failed = tool_results.is_error(result)
            log_event("tool_call", tag="Agent", tool=name, status="failed" if failed else "done", via="apply",
                      duration_ms=int((time.monotonic() - started) * 1000),
                      **({"error_class": tool_results.error_class_of(result), "error": True} if failed else {}))
        try:
            if name in NETWORK_ONLY_TOOLS or name in TWO_PHASE_TOOLS:
                result = source_record.attach(name, parsed, result)
            self._record_after(name, operation_type, result, ids_before, snapshot)
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="execute_confirmed", error_class=type(e).__name__, error=True)
        return result_gate.attach_checks(name, result, operation_type)

    def _execute_tool(self, name, arguments):
        """Single entry point for every tool call in run()'s loop, regardless
        of which of the three dispatch paths below actually executes it --
        wrapping here (rather than duplicating the same before/after capture
        in _real_execute_tool AND _execute_two_phase_tool) is what lets
        transactions.py's TurnTransactionLog see every call uniformly,
        including the four fetch_* tools that only add their layer via
        _execute_two_phase_tool's separate main-thread callback.

        v1.7.0: also takes a _snapshot_registry.py snapshot BEFORE dispatch,
        for the priority subset of MODIFY/DELETE tools that module covers --
        must happen before the call runs, since the whole point is capturing
        state the call is about to overwrite/remove. A tool with no
        registered snapshot function, or whose snapshot_fn finds nothing to
        snapshot (e.g. layer not found), gets snapshot=None, which record()
        already treats as "fall back to the existing new-layer-diff
        mechanism" -- no different from before this change for every other
        tool.

        Real live crash, 2026-09-16, finally caught with a real traceback (every earlier
        report of the same "Error: 'str' object has no attribute 'get'" text this session had
        none): `arguments` arrives here as the RAW, still-JSON-encoded string from the model's
        tool call -- run()'s loop reads it straight off fn.get("arguments", "{}") with no
        parsing. _real_execute_tool/_execute_two_phase_tool each parse it into a dict
        internally before using it, but snapshot_fn(arguments) below was called with the raw
        string, BEFORE either of those ever runs -- and outside the try/except a few lines
        down, which only wraps the dispatch call, not this. _snapshot_style
        (_snapshot_registry.py) does `arguments.get("layer_name")`, assuming a dict, and
        apply_categorized_style is registered with exactly that snapshot function -- any turn
        that calls it (traceback confirmed: apply_categorized_style, after 15 unrelated
        successful tool calls in the same turn) hit this every time, regardless of what else
        ran first. Parsing once here, the same way the two dispatch targets already do
        (isinstance guard first, so re-parsing an already-dict value later is a no-op), fixes
        the actual reported bug -- the isinstance guard added to _compact_old_tool_results
        earlier this session was a real, separate gap, not this one."""
        if self._turn_is_stale():
            return self._stale_turn_result()
        try:
            parsed_arguments = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
            if not isinstance(parsed_arguments, dict):
                parsed_arguments = {}
        except (TypeError, ValueError):
            parsed_arguments = {}
        operation_type = tool_operations.get_tool_operation_type(name)

        # Mandatory Humanitarian Analysis Contract Gate:
        # Blocks execution if critical humanitarian parameters are missing, forcing clarification.
        try:
            from ..validators.humanitarian_contract import check_contract_for_tool
            contract_check = check_contract_for_tool(name, parsed_arguments)
            if contract_check is not None:
                return contract_check
        except Exception as e:
            # A gate that cannot run is not a gate that passed: leave a trace rather than
            # letting a broken validator silently disable a humanitarian safety check.
            log_event("humanitarian_contract_check_failed", tag="Agent", tool=name,
                      error_class=type(e).__name__, error=True)

        # #138 (audit F02): the before-state (project layer ids + undo snapshot) and the after-state used to be read here, on
        # the calling context, which for a turn is the AgentQgsTask worker thread -- only the tool body itself was marshalled
        # to the main thread. QgsProject / layer access from the worker is not safe. Now the whole command (before-state,
        # tool, after-state, transaction record) is ONE unit on the main thread for ordinary tools. Network-only and two-phase
        # tools must keep their slow part on the worker, so only their project-state reads/writes are marshalled.
        if name in NETWORK_ONLY_TOOLS or name in TWO_PHASE_TOOLS:
            before = self._run_on_main_thread(lambda _a: self._capture_before(name, parsed_arguments), None)
            if not (isinstance(before, tuple) and len(before) == 2):
                before = (set(), None)
            result = source_record.attach(name, parsed_arguments, self._guarded_dispatch(name, arguments))     # PLAN-044: pure, worker thread is fine

            def after(_a):
                self._record_after(name, operation_type, result, before[0], before[1])
                result_gate.attach_checks(name, result, operation_type)       # PLAN-031: the fetch tools that create a layer are checked too
            self._run_on_main_thread(after, None)
            return result

        def command(_unused):
            # Audit A04: the entry check above ran on the worker; a project switch can land between it and this queued command.
            # This runs on the main thread, where the project signals are handled, so the check and the dispatch cannot interleave.
            if self._turn_is_stale():
                return self._stale_turn_result()
            ids_before, snap = self._capture_before(name, parsed_arguments)
            res = self._guarded_dispatch(name, arguments)
            self._record_after(name, operation_type, res, ids_before, snap)
            return result_gate.attach_checks(name, res, operation_type)     # PLAN-031: checks on a result that wrote a layer; never raises

        result = self._run_on_main_thread(command, None)
        # Only a MISSING result is a failure. #138 (rc12) tested isinstance(result, dict) here, but get_layers, get_attributes and
        # other read tools legitimately return a list: every one of them came back as "Execution failed unexpectedly." in the rc15
        # hand test (2026-10-06, 0 ms, tool body never reported as run). _run_on_main_thread already turns an exception into an
        # {"error": ...} dict, so None is the only value that means nothing came back.
        return tool_results.ensure_result(result)

    def _capture_before(self, name, parsed_arguments):
        """(layer ids, undo snapshot) before a tool runs. MAIN THREAD ONLY. A snapshot function that raises is reported, not
        swallowed silently: the call then has no snapshot, which transactions.py already treats as 'fall back to the new-layer
        diff', i.e. undo of that call is limited -- visible in the log instead of a crash of the whole turn."""
        ids = self._live_layer_ids()
        snapshot_fn = get_snapshot_fn(name)
        snapshot = None
        if snapshot_fn:
            try:
                snapshot = snapshot_fn(parsed_arguments)
            except Exception as e:
                log_event("snapshot", tag="Agent", tool=name, status="failed", error_class=type(e).__name__, error=True)
        return ids, snapshot

    def _record_after(self, name, operation_type, result, ids_before, snapshot):
        """Records the call in the turn's transaction log. MAIN THREAD ONLY (reads the live project)."""
        ids_after = self._live_layer_ids()
        self._transaction_log.record(name, operation_type, result, ids_before, ids_after, snapshot=snapshot)
        self._tag_fetched_layer_source(result)

    @staticmethod
    def _tag_fetched_layer_source(result):
        """PLAN-044: a fetch result that carries a source record stores it on the layer it created, so provenance and reports can read it. MAIN THREAD."""
        record = result.get("data_source") if isinstance(result, dict) else None
        names = result_gate.output_layer_names(result)
        # load_stac_assets lists its layers as dicts under "layers" (one per band), not as layer_name.
        for entry in result.get("layers", []) if isinstance(result, dict) and isinstance(result.get("layers"), list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("layer"), str) and entry["layer"] not in names:
                names.append(entry["layer"])
        if not record or not names or not result_gate.QGIS_AVAILABLE:
            return
        for name in names:
            for layer in result_gate.QgsProject.instance().mapLayersByName(name):
                source_record.tag_layer(layer, record)

    def _guarded_dispatch(self, name, arguments):
        # Real live crash, 2026-09-13: a turn ended in a bare chat bubble reading
        # "Error: 'str' object has no attribute 'get'" -- an uncaught AttributeError
        # that escaped run()'s tool-call loop entirely (task_runner.py's outer
        # try/except is what actually caught it, surfacing the raw Python exception
        # text with no context). Root-caused via direct code reading, not guessed:
        # _real_execute_tool wraps its own func(**filtered_args) call in a broad
        # except Exception, but _execute_two_phase_tool (TWO_PHASE_TOOLS' dispatch
        # path -- the 3 hazard-monitoring fetch tools among them) has NO equivalent
        # wrapping at all, and this call site (the one place ALL THREE dispatch
        # paths funnel through) had none either. Confirmed a real, reachable trigger:
        # fetch_nasa_eonet_events_network_phase/fetch_gdacs_disaster_alerts_network_
        # phase/fetch_hdx_admin_boundaries_network_phase (hazard_monitoring_tools.py,
        # humanitarian_tools.py) each call `data.get(...)` on a freshly-`json.loads`'d
        # API response OUTSIDE their own try/except's coverage -- if the external API
        # (GDACS's own docs warn its data "may require further validation") ever
        # returns valid JSON that isn't a dict (a bare string/list/null error body),
        # that .get() raises uncaught, with nothing anywhere in the call chain to
        # catch it. Fixed at BOTH the specific sites (proper isinstance guards, see
        # each file) AND here, as the general safety net every tool call -- present
        # or future -- gets for free: any exception that reaches this point, from
        # any dispatch path, becomes a normal {"error": ...} result instead of
        # silently ending the whole turn.
        try:
            return self._execute_tool_dispatch(name, arguments)
        except Exception as e:
            result = {"error": f"Tool {name} failed unexpectedly: {e}", "error_class": type(e).__name__}
            with contextlib.suppress(Exception):           # PLAN-053 stage 3: a QGIS-version-looking failure says which QGIS, Qt, OS and Python this was; a courtesy, the failure itself is always returned
                from .. import environment
                note = environment.api_mismatch_note(e, environment.detect())
                if note:
                    result["environment"] = note
            return result

    def _execute_tool_dispatch(self, name, arguments):
        if name in NETWORK_ONLY_TOOLS:
            return self._real_execute_tool(name, arguments)
        if name in TWO_PHASE_TOOLS:
            return self._execute_two_phase_tool(name, arguments)

        if self._on_dispatcher_thread():
            return self._real_execute_tool(name, arguments)

        result = []
        # Emit signal to main thread and block until execution returns
        self.dispatcher.request_execution.emit(name, arguments, result)
        if result:
            return result[0]
        return tool_results.ensure_result(None)

    def _get_schema_props(self, name):
        for item in TOOLS_SCHEMA:
            fn_def = item.get("function", {})
            if fn_def.get("name") == name:
                return fn_def.get("parameters", {}).get("properties", {})
        return {}

    def _run_on_main_thread(self, func, arg):
        # No dispatcher (no QGIS/Qt, e.g. the offline tests): there is no other thread to marshal to, run inline.
        if getattr(self, "dispatcher", None) is None or self._on_dispatcher_thread():
            try:
                return func(arg)
            except Exception as e:
                return {"error": str(e)}

        result = []
        self.dispatcher.request_callable.emit(func, arg, result)
        if result:
            return result[0]
        return tool_results.ensure_result(None)

    def _log_tool_success(self, name, args, res):
        """Mirrors _real_execute_tool's success-path side effects (spatial memory
        log + layer lineage tagging) for TWO_PHASE_TOOLS, which don't go through
        _real_execute_tool directly. Kept as a separate small helper rather than
        refactoring _real_execute_tool itself, to avoid touching that already
        security-critical, well-tested code path."""
        if not (isinstance(res, dict) and res.get("success")):
            return
        self.memory_manager.log_spatial_action(name, str(args))
        self._tag_created_layers(name, args, res)
        learning.record_tool_usage(self.memory_manager, name)
        learning.maybe_infer_preferences(self.memory_manager)
        self._last_tool_call = (name, args)
        # TWO_PHASE_TOOLS are never task-management tools, so no exclusion check needed here
        # (unlike the equivalent call in _real_execute_tool's success branch).
        self.task_manager.auto_advance_if_unambiguous(f"{name} succeeded", tool_name=name)

    def _execute_two_phase_with_cleanup(self, name, filtered_args):
        """The humanitarian boundary/footprint fetches: background download, main-thread layer
        creation, then the temp file is removed whether or not layer creation worked."""
        from .tools import humanitarian_tools as ht
        # RM-C: always False here. A model call that meets a large file gets an Apply card back (humanitarian_tools.large_download_gate); only the
        # person's Apply reaches the registered function with confirmed=True. The schema no longer offers the flag, so the model cannot send it.
        large = False
        if name == "fetch_geoboundaries":
            fetch_result = ht.fetch_geoboundaries_network_phase(
                filtered_args.get("iso3", ""), filtered_args.get("admin_level", "ADM1"), large)
            add_phase = ht.add_geoboundaries_layer_main_thread_phase
        elif name == "fetch_hdx_admin_boundaries":
            fetch_result = ht.fetch_hdx_admin_boundaries_network_phase(
                filtered_args.get("iso3", ""), filtered_args.get("admin_level", "ADM1"), large)
            add_phase = ht.add_hdx_admin_boundaries_layer_main_thread_phase
        else:
            fetch_result = ht.fetch_building_footprints_network_phase(
                filtered_args.get("country_name", ""), filtered_args.get("bbox", []),
                filtered_args.get("max_features", 5000), large)
            add_phase = ht.add_building_footprints_layer_main_thread_phase
        try:
            res = self._run_current_turn_on_main_thread(add_phase, fetch_result)
        finally:
            local_path = fetch_result.get("local_path")
            if local_path:
                import os
                with contextlib.suppress(OSError):
                    os.remove(local_path)
        self._log_tool_success(name, filtered_args, res)
        return res

    def _execute_load_hdx_resource(self, dataset="", resource=None, layer_name=None):
        """load_hdx_resource: the HDX lookup and download on this (background) thread, the layer on the main thread, the temp file removed either way. `confirmed` is
        always False here: a large file gets an Apply card and only the person's Apply reaches the registered function with confirmed=True (same rule as the boundary fetches)."""
        from .tools import hdx_resource_tool as hr
        filtered_args = {"dataset": dataset, "resource": resource, "layer_name": layer_name}
        fetch_result = hr.load_hdx_resource_network_phase(dataset, resource, False)
        try:
            res = self._run_current_turn_on_main_thread(lambda r: hr.add_hdx_resource_layer_main_thread_phase(r, layer_name), fetch_result)
        finally:
            local_path = fetch_result.get("local_path") if isinstance(fetch_result, dict) else None
            if local_path:
                import os
                with contextlib.suppress(OSError):
                    os.remove(local_path)
        self._log_tool_success("load_hdx_resource", filtered_args, res)
        return res

    def _execute_two_phase_tool(self, name, arguments):
        """TWO_PHASE_TOOLS dispatch with the egress gate in front (PLAN-051, hand-test row W11: this path used to skip the gate, so a fetch over a
        RESTRICTED layer went out with no card). The check is marshalled to the main thread because it reads the project; a check that fails
        blocks. A person's override reaches these tools through execute_confirmed -> _real_execute_tool, which already passed the gate."""
        try:
            args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
        except (TypeError, ValueError) as e:
            return {"error": f"Invalid tool arguments: {e}"}
        if not isinstance(args, dict):
            return {"error": f"Invalid tool arguments: expected an object, got {type(args).__name__}."}
        schema_props = self._get_schema_props(name)
        filtered_args = {k: v for k, v in args.items() if k in schema_props}
        blocked_fragment = self._stray_fragment_block(name, False)
        if blocked_fragment is not None:
            return blocked_fragment
        # generate_situation_dashboard is a PUBLISH tool (it writes an HTML file), so moving it onto this path must not drop the plan gate
        # that _real_execute_tool applies before every DELETE/PUBLISH call; the other tools here are not gated, and the check is a pure lookup.
        if PlanValidationGate.requires_plan(name):
            gate_response = self._plan_gate.check(name, self._is_plan_gate_enabled())
            if gate_response is not None:
                return gate_response
        verdict = self._run_on_main_thread(lambda _a: self._egress_precheck(name, args, filtered_args, False), None)
        if not (isinstance(verdict, tuple) and len(verdict) == 3):
            log_event("swallowed_exception", tag="Agent", tool="egress_precheck", error=True)
            return {"error": f"'{name}' was not run: the data-protection check could not be completed, and this deployment blocks rather than guesses."}
        blocked, egress, _applied = verdict
        if blocked is not None:
            return blocked
        result = self._run_two_phase_tool(name, arguments)
        if isinstance(result, dict) and result.get("status") == "PREVIEW_REQUIRED":
            # RM-C: a card a two-phase tool returns (large download, Sentinel scenes) was handed to the model but never registered as a pending
            # confirmation, and the Apply button is built only from registered tasks, so it had no button. Register it the way _real_execute_tool does.
            self._run_on_main_thread(lambda _a: self._register_preview_task(name, args, result), None)
        if egress is not None and egress["action"] == "warn" and isinstance(result, dict):
            result["egress_warning"] = egress["warning"]
        return result

    def _run_two_phase_tool(self, name, arguments):  # noqa: C901 (one dispatch over the tool names; each branch is that tool's own phases)
        """Handles TWO_PHASE_TOOLS (see module-level comment): runs the network
        fetch on the calling thread (background, when invoked from run()), then
        bounces only the fast, local-disk-only QGIS layer-creation step to the
        main thread via the dispatcher's BlockingQueuedConnection."""
        try:
            args = arguments if isinstance(arguments, dict) else json.loads(arguments or "{}")
        except (TypeError, ValueError) as e:
            return {"error": f"Invalid tool arguments: {e}"}
        # See _real_execute_tool's identical check for why this is needed even though
        # json.loads already succeeded above.
        if not isinstance(args, dict):
            return {"error": f"Invalid tool arguments: expected an object, got {type(args).__name__}."}

        # Same dispatcher-level schema enforcement as _real_execute_tool
        schema_props = self._get_schema_props(name)
        filtered_args = arg_repair.repair_path_arguments({k: v for k, v in args.items() if k in schema_props})

        if name == "add_layer_from_path":
            from .tools.vector_tools import _prefetch_url_to_temp, add_layer_from_path
            file_path = filtered_args.get("file_path", "")
            try:
                local_path, is_temp = _prefetch_url_to_temp(file_path)
            except Exception as e:
                return {"error": f"Download failed: {e}"}
            try:
                res = self._run_current_turn_on_main_thread(
                    # sublayer was left out of this call until 2026-10-28 (DEF-20): the schema offered it and the tool honoured it, but
                    # this branch never forwarded it, so a named layer of a GeoPackage always opened as the first one.
                    lambda a: add_layer_from_path(a["file_path"], a.get("layer_name"), a.get("source_label"), a.get("sublayer")),
                    {"file_path": local_path, "layer_name": filtered_args.get("layer_name"),
                     "source_label": file_path if is_temp else None, "sublayer": filtered_args.get("sublayer")},
                )
            finally:
                if is_temp:
                    import os
                    with contextlib.suppress(OSError):
                        os.remove(local_path)
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "extract_features_from_imagery":
            # The model checkpoint is fetched here, on the background thread; only the inference and layer creation run on the
            # main thread (rc15/rc17 hand tests: the in-tool download froze QGIS for ~43 s).
            from .tools.imagery_extraction import ensure_checkpoint, extract_features_from_imagery
            checkpoint = ensure_checkpoint()
            if "error" in checkpoint:
                return checkpoint
            res = self._run_current_turn_on_main_thread(
                lambda a: extract_features_from_imagery(**a), {**filtered_args, "model_path": checkpoint.get("path")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name in ("fetch_geoboundaries", "fetch_hdx_admin_boundaries", "fetch_building_footprints"):
            return self._execute_two_phase_with_cleanup(name, filtered_args)
        if name == "load_hdx_resource":
            return self._execute_load_hdx_resource(**filtered_args)


        if name == "fetch_worldpop_population":
            from .tools.humanitarian_tools import (
                fetch_worldpop_population_network_phase, add_worldpop_population_layer_main_thread_phase,
                resolve_extent_bbox,
            )
            wp_bbox = filtered_args.get("bbox")
            if filtered_args.get("extent_layer") and wp_bbox is None:
                # Needs QgsProject, so it runs on the main thread before the (background) download.
                try:
                    wp_bbox = self._run_current_turn_on_main_thread(resolve_extent_bbox, filtered_args["extent_layer"])
                except ValueError as e:
                    return {"error": str(e)}
            # Where a whole-country file is cached (F19 fallback); asks QgsProject, so it runs on the main thread.
            try:
                from .tools.humanitarian_tools import worldpop_cache_dir
                wp_cache_dir = self._run_current_turn_on_main_thread(worldpop_cache_dir, None)
            except Exception as _exc:
                log_event("swallowed_exception", tag="Tools", tool="_run_two_phase_tool", error_class=type(_exc).__name__, error=True)
                wp_cache_dir = None
            fetch_result = fetch_worldpop_population_network_phase(
                filtered_args.get("iso3", ""), filtered_args.get("year"), wp_bbox,
                bool(filtered_args.get("allow_whole_country")), wp_cache_dir,
            )
            # No cleanup here, deliberately -- unlike fetch_geoboundaries above,
            # the downloaded file must stay on disk for as long as the raster
            # layer exists (see add_worldpop_population_layer_main_thread_phase).
            res = self._run_current_turn_on_main_thread(add_worldpop_population_layer_main_thread_phase, fetch_result)
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "load_stac_assets":
            # PLAN-023 R3-2: the catalogue search and the window downloads run here on the worker thread; only the area lookup and the layer creation are
            # marshalled to the main thread (the same split as fetch_worldpop_population). `confirmed` is never in filtered_args (it is not in the tool's schema, so
            # a model cannot send it): a call from the model always ends in the preview card, and the person's Apply runs the registered function via execute_confirmed.
            from .tools import stac_load_tool as stac
            prepared = self._run_current_turn_on_main_thread(lambda a: stac.prepare_request(a["layer_name"], a["bbox"]),
                                                             {"layer_name": filtered_args.get("layer_name"), "bbox": filtered_args.get("bbox")})
            if "error" in prepared:
                return prepared
            fetch_result = stac.load_stac_assets_network_phase(
                filtered_args.get("start_date"), filtered_args.get("end_date"), filtered_args.get("assets"), prepared["bbox"], prepared["folder"],
                filtered_args.get("max_cloud", 20), filtered_args.get("limit", 1), filtered_args.get("item_ids"), False)
            res = self._run_current_turn_on_main_thread(stac.add_stac_layers_main_thread_phase, fetch_result)
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_nasa_active_fires":
            from .tools.hazard_monitoring_tools import (
                fetch_nasa_active_fires_network_phase, add_nasa_active_fires_layer_main_thread_phase,
            )
            fetch_result = fetch_nasa_active_fires_network_phase(
                filtered_args.get("bbox"), filtered_args.get("days", 1), filtered_args.get("min_confidence", "nominal"),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_nasa_active_fires_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "NASA Active Fires")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_nasa_eonet_events":
            from .tools.hazard_monitoring_tools import (
                fetch_nasa_eonet_events_network_phase, add_nasa_eonet_events_layer_main_thread_phase,
            )
            fetch_result = fetch_nasa_eonet_events_network_phase(
                filtered_args.get("bbox"), filtered_args.get("category"),
                filtered_args.get("days", 20), filtered_args.get("status", "open"),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_nasa_eonet_events_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "NASA EONET Events")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "generate_situation_dashboard":
            # The three source fetches run here on the worker thread; only the layer steps and the HTML write go to the main thread
            # (the dashboard used to run whole on the GUI thread: three sequential HTTP fetches).
            from .tools.hazard_monitoring_tools import (
                generate_situation_dashboard_network_phase, build_situation_dashboard_main_thread_phase,
            )
            fetched = generate_situation_dashboard_network_phase(
                filtered_args.get("bbox"), filtered_args.get("include_fires", True),
                filtered_args.get("include_eonet", True), filtered_args.get("include_disasters", True),
                filtered_args.get("include_earthquakes", True),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: build_situation_dashboard_main_thread_phase(a["fetched"], a["output_path"], a["title"]),
                {"fetched": fetched, "output_path": filtered_args.get("output_path"), "title": filtered_args.get("title")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "find_incident_reports":
            from .tools.incident_search_tools import (
                find_incident_reports_network_phase, add_incident_reports_layer_main_thread_phase,
            )
            fetch_result = find_incident_reports_network_phase(
                filtered_args.get("country"), filtered_args.get("bbox"), filtered_args.get("days", 30),
                filtered_args.get("sources"), filtered_args.get("max_reports", 200),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_incident_reports_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "Incident reports")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_usgs_earthquakes":
            from .tools.event_data_tools import (
                fetch_usgs_earthquakes_network_phase, add_usgs_earthquakes_layer_main_thread_phase,
            )
            fetch_result = fetch_usgs_earthquakes_network_phase(
                filtered_args.get("bbox"), filtered_args.get("days", 7),
                filtered_args.get("min_magnitude", 4.5), filtered_args.get("max_events", 1000),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_usgs_earthquakes_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "USGS Earthquakes")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "load_copernicus_ems_activation":
            from .tools.copernicus_ems_tools import add_ems_layers_main_thread_phase, load_copernicus_ems_activation_network_phase
            fetch_result = load_copernicus_ems_activation_network_phase(filtered_args.get("code"), filtered_args.get("product_type"), filtered_args.get("include_vectors", True))
            res = self._run_current_turn_on_main_thread(lambda a: add_ems_layers_main_thread_phase(a["fetch_result"], a["layer_prefix"]),
                                                        {"fetch_result": fetch_result, "layer_prefix": filtered_args.get("layer_prefix")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_usgs_gauges":
            from .tools.us_hydrology_data_tools import add_gauges_layer_main_thread_phase, fetch_usgs_gauges_network_phase
            fetch_result = fetch_usgs_gauges_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 20))
            res = self._run_current_turn_on_main_thread(lambda a: add_gauges_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_usgs_basin_outline":
            from .tools.us_hydrology_data_tools import add_basin_outline_layer_main_thread_phase, fetch_usgs_basin_outline_network_phase
            fetch_result = fetch_usgs_basin_outline_network_phase(filtered_args.get("site_no"))
            res = self._run_current_turn_on_main_thread(lambda a: add_basin_outline_layer_main_thread_phase(a["fetch_result"], a["layer_name"], a["compare_with"]),
                                                        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name"), "compare_with": filtered_args.get("compare_with")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_national_stream_network":
            from .tools.national_stream_tools import add_stream_layer_main_thread_phase, fetch_national_stream_network_network_phase, national_cache_dir
            cache_dir = self._run_current_turn_on_main_thread(lambda a: national_cache_dir(), {})
            fetch_result = fetch_national_stream_network_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 20), cache_dir)
            res = self._run_current_turn_on_main_thread(lambda a: add_stream_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "check_watershed_second_surface":
            from .tools.watershed_second_surface import check_main_thread_phase, check_network_phase
            first = self._run_current_turn_on_main_thread(lambda a: _second_surface_first_basin(a["basin_layer"]), {"basin_layer": filtered_args.get("basin_layer")})
            if isinstance(first, dict) and first.get("error"):
                self._log_tool_success(name, filtered_args, first)
                return first
            fetch_result = check_network_phase(first["lat"], first["lon"], filtered_args.get("radius_km", 30))      # the tile download runs on this (worker) thread
            res = self._run_current_turn_on_main_thread(lambda a: check_main_thread_phase(a["fetch_result"], a["basin_layer"]),
                                                        {"fetch_result": fetch_result, "basin_layer": filtered_args.get("basin_layer")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_dem":
            from .tools.dem_tools import dem_download, dem_finish, dem_prepare
            prep = self._run_current_turn_on_main_thread(
                lambda a: dem_prepare(a["layer_name"], a["west"], a["south"], a["east"], a["north"], a["lat"], a["lon"], a["radius_km"], a["output_path"]),
                {"layer_name": filtered_args.get("layer_name"), "west": filtered_args.get("west"), "south": filtered_args.get("south"), "east": filtered_args.get("east"),
                 "north": filtered_args.get("north"), "lat": filtered_args.get("lat"), "lon": filtered_args.get("lon"), "radius_km": filtered_args.get("radius_km"),
                 "output_path": filtered_args.get("output_path")})
            dl = dem_download(prep)          # the tile download runs on this (worker) thread, not the GUI thread
            res = self._run_current_turn_on_main_thread(lambda a: dem_finish(a["prep"], a["dl"], a["output_name"]),
                                                        {"prep": prep, "dl": dl, "output_name": filtered_args.get("output_name")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_worldcover":
            from .tools.land_soil_data_tools import worldcover_download, worldcover_finish, worldcover_prepare
            prep = self._run_current_turn_on_main_thread(lambda a: worldcover_prepare(a["lat"], a["lon"], a["radius_km"], a["mask_layer"], a["output_path"]),
                                                         {"lat": filtered_args.get("lat"), "lon": filtered_args.get("lon"), "radius_km": filtered_args.get("radius_km"),
                                                          "mask_layer": filtered_args.get("mask_layer"), "output_path": filtered_args.get("output_path")})
            dl = worldcover_download(prep)          # the tile download runs on this (worker) thread, not the GUI thread
            res = self._run_current_turn_on_main_thread(lambda a: worldcover_finish(a["prep"], a["dl"], a["mask_layer"], a["output_name"]),
                                                        {"prep": prep, "dl": dl, "mask_layer": filtered_args.get("mask_layer"), "output_name": filtered_args.get("output_name")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_nhd_flowlines":
            from .tools.us_hydrology_data_tools import add_flowlines_layer_main_thread_phase, fetch_nhd_flowlines_network_phase
            fetch_result = fetch_nhd_flowlines_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 10),
                                                             filtered_args.get("include_canals", False), filtered_args.get("include_artificial_paths", True))
            res = self._run_current_turn_on_main_thread(lambda a: add_flowlines_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_hapi_data":
            from .tools.hapi_tools import add_hapi_layer_main_thread_phase, fetch_hapi_data_network_phase
            fetch_result = fetch_hapi_data_network_phase(
                filtered_args.get("theme"), filtered_args.get("country"), filtered_args.get("admin_level", 1), filtered_args.get("start_date"),
                filtered_args.get("end_date"), filtered_args.get("commodity"),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_hapi_layer_main_thread_phase(a["fetch_result"], a["layer_name"], a["boundary_layer"], a["boundary_code_field"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name"), "boundary_layer": filtered_args.get("boundary_layer"),
                 "boundary_code_field": filtered_args.get("boundary_code_field")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_ucdp_conflict_events":
            from .tools.event_data_tools import (
                fetch_ucdp_conflict_events_network_phase, add_ucdp_conflict_events_layer_main_thread_phase,
            )
            fetch_result = fetch_ucdp_conflict_events_network_phase(
                filtered_args.get("country"), filtered_args.get("bbox"), filtered_args.get("start_date"),
                filtered_args.get("end_date"), filtered_args.get("min_deaths", 0), filtered_args.get("max_events", 1000),
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_ucdp_conflict_events_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "UCDP Conflict Events")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "fetch_gdacs_disaster_alerts":
            from .tools.hazard_monitoring_tools import (
                fetch_gdacs_disaster_alerts_network_phase, add_gdacs_disaster_alerts_layer_main_thread_phase,
            )
            fetch_result = fetch_gdacs_disaster_alerts_network_phase(
                filtered_args.get("bbox"), filtered_args.get("min_alert_level", "Orange"),
                # country was dropped here, so a "Yemen" request fetched the whole world (1.18.4 smoke N7c and A7: 86 alerts, none in Yemen);
                # the function itself has filtered by country since 2026-09-15, but this two-phase path never passed it on.
                filtered_args.get("country"),
                filtered_args.get("days"),      # smoke run D1: "last week" was ignored because this two-phase path never passed a date range on either
            )
            res = self._run_current_turn_on_main_thread(
                lambda a: add_gdacs_disaster_alerts_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "GDACS Disaster Alerts")},
            )
            self._log_tool_success(name, filtered_args, res)
            return res

        if name == "gemini_grounded_search":
            # Reversed order vs the other two-phase tools: the QGIS-touching part
            # (reading provider/model/credential from QgsSettings/QgsAuthManager)
            # is fast and goes first on the main thread; the slow network call
            # to Gemini goes second, on the calling (background) thread.
            from .tools.system_tools import resolve_gemini_search_config
            from ...infrastructure.providers.gemini import grounded_search
            config = self._run_current_turn_on_main_thread(lambda _: resolve_gemini_search_config(), None)
            if "error" in config:
                return config
            return grounded_search(config["api_key"], filtered_args.get("query", ""), model=config["model"])

        if name == "openai_grounded_search":
            # Same two-phase split as gemini_grounded_search above.
            from .tools.system_tools import resolve_openai_search_config
            from ...infrastructure.providers.openai import grounded_search
            config = self._run_current_turn_on_main_thread(lambda _: resolve_openai_search_config(), None)
            if "error" in config:
                return config
            return grounded_search(config["api_key"], filtered_args.get("query", ""))

        if name == "ingest_osm_features":
            from .tools.humanitarian_tools import (
                add_osm_layer_main_thread_phase, ingest_osm_features_network_phase, osm_fallback_context,
            )
            osm_context = self._run_current_turn_on_main_thread(lambda a: osm_fallback_context(), {})          # QGIS values read here, on the main thread; the worker below must not touch them
            fetch_result = ingest_osm_features_network_phase(
                key=filtered_args.get("key", ""),
                value=filtered_args.get("value", ""),
                bbox=filtered_args.get("bbox"),
                center_lat=filtered_args.get("center_lat"),
                center_lon=filtered_args.get("center_lon"),
                radius_km=filtered_args.get("radius_km"),
                layer_name=filtered_args.get("layer_name"),
                context=osm_context,
            )
            try:
                res = self._run_current_turn_on_main_thread(add_osm_layer_main_thread_phase, fetch_result)
            finally:
                local_path = fetch_result.get("local_path")
                if local_path and not fetch_result.get("keep_local_file"):
                    import os
                    with contextlib.suppress(OSError):
                        os.remove(local_path)
            self._log_tool_success(name, filtered_args, res)
            return res

        return {"error": f"Unknown two-phase tool: {name}"}

    @staticmethod
    def _is_digest_message(msg):
        # See history_manager.py's module docstring for why the threshold constants stay
        # module-level globals here rather than living on HistoryManager itself --
        # test_agent_runner.py monkeypatches them directly on this module.
        return HistoryManager.is_digest_message(msg, _HISTORY_DIGEST_MARKER)

    @staticmethod
    def _summarize_dropped_messages(dropped):
        return HistoryManager.summarize_dropped_messages(dropped)

    def _trim_history(self):
        self._get_history_manager().trim(MAX_HISTORY_MESSAGES, _HISTORY_DIGEST_MARKER, _HISTORY_DIGEST_MAX_CHARS)

    _turn_project_session = None

    @staticmethod
    def _stale_turn_result():
        return {"error": "The project changed while this request was running, so the tool was not run. "
                         "Ask again in the project you now have open.", "project_changed": True}

    def _run_current_turn_on_main_thread(self, fn, arg):
        """_run_on_main_thread for a step that creates or changes project state for the running turn. The staleness check is made
        ON the main thread immediately before fn runs (audit A04): a check made earlier, on the worker, cannot stop a project
        switch that is queued ahead of this callback, and a slow download makes that window long."""
        def guarded(a):
            if self._turn_is_stale():
                return self._stale_turn_result()
            return fn(a)
        return self._run_on_main_thread(guarded, arg)

    def _turn_is_stale(self):
        """True when the running turn was started in a project that has since been cleared or replaced (project_session.py)."""
        from . import project_session
        return project_session.is_stale(self._turn_project_session)

    def _append_history(self, *messages):
        """Appends one or more messages to conversation_history and trims it, all under
        one lock acquisition -- see history_manager.HistoryManager.append for the real
        logic. Also the method chat_tab_widget.py's image-attachment handler (main
        thread) goes through instead of touching conversation_history.append() directly,
        so a turn finishing concurrently on the background QgsTask thread can't
        interleave with it mid-mutation."""
        if self._turn_is_stale():
            return  # #147: a turn from the previous project must not write into the one open now
        self._get_history_manager().append(messages, MAX_HISTORY_MESSAGES, _HISTORY_DIGEST_MARKER, _HISTORY_DIGEST_MAX_CHARS)

    def _read_history_snapshot(self):
        """Returns a shallow copy of conversation_history, taken under the lock -- see
        history_manager.HistoryManager.snapshot for the real logic. The safe replacement
        for reading self.conversation_history directly while building a turn's outgoing
        message list (run()'s messages.extend(...) call), which could otherwise observe
        a torn read against a concurrent _append_history() call from another thread."""
        return self._get_history_manager().snapshot()

    def _compact_old_tool_results(self, messages):
        """Mid-turn context compaction -- see history_manager.HistoryManager.
        compact_old_tool_results for the real logic and its full rationale (why a
        count-based AND a size-based rule both exist, and the live "'str' object has no
        attribute 'get'" bug this was hardened against). Kept as a thin delegator on the
        agent since it's called from several points in run() below by that name."""
        HistoryManager.compact_old_tool_results(
            messages, MAX_FULL_TOOL_RESULTS_PER_TURN, _LARGE_TOOL_RESULT_CHAR_THRESHOLD,
            _COMPACTED_TOOL_RESULT_PLACEHOLDER,
        )

    def _apply_auto_model_selection(self, user_query):
        """If the active provider's model setting is "auto", choose the model for this request.

        Auto is a cost saver, not a performance escalator. It never selects a model in the
        "capable" tier: a simple request may get a smaller model from the live list fetched in
        Settings, and every other request uses the built-in default. What counts as "smaller" is
        inferred from the model's NAME (mini, flash, haiku, ...), which is not price information,
        so this does not guarantee a lower bill on every provider or account; actual billed cost
        is measured separately (docs/IMPLEMENTATION_TRACKER.md, API-cost plan item 2).

        Found 2026-09-25 (cost review), when the provider fix in providers/base.py made these
        picks take effect for the first time -- before that, Gemini/OpenAI/OpenRouter/Cartogen
        discarded them and always sent the configured model: the escalation target is a guess
        from the name ("pro", "max", "ultra"), and on a real list it was a research-agent model,
        or a top-priced "-pro" model. The built-in default is already the user's (or the plugin's)
        choice of capable model. A model that is already a small one is left alone, so a Gemini
        flash default never moves sideways to another flash.

        The model is assigned on every request, not only when a smaller one is found: without
        that, the smaller model picked for one simple request would stay selected for the next
        complex one. Never invents a model, and if the picker finds nothing suitable (no live list
        fetched, or only special-purpose models) the default is used. Tool-calling support is not
        checked -- only chat eligibility and special-purpose exclusion (a tracked follow-up)."""
        if not self._auto_model_provider:
            return
        try:
            default = self._auto_default_model or getattr(self.client, "model", None)
            if not default:
                return
            target = default
            complexity = classify_complexity(user_query)
            if complexity == "simple" and not is_cheap_tier(default):
                settings = QgsSettings()
                raw_list = settings.value(provider_model_list_key(self._auto_model_provider), "")
                model_ids = json.loads(raw_list) if raw_list else []
                if model_ids:
                    picked = pick_model_for_complexity(model_ids, "simple")
                    if picked and is_cheap_tier(picked):
                        target = picked
            self.client.model = target
            if target != default and hasattr(self.client, "_emit_status"):
                self.client._emit_status(f"Auto-selected {target} ({complexity} request)")
        except Exception as e:
            log_event("auto_model_selection_failed", tag="CartogenAi", error_class=type(e).__name__, error=True)

    def _reconcile_final_text_with_tool_log(self, final_text, turn_tool_log):
        """Code-level backstop for the tool-result narrative-mismatch bug (see
        prompt rule 15): if any tool call made in this turn ended in an
        unresolved error and the model's final answer doesn't acknowledge any
        failure, append a factual correction instead of silently returning a
        false-success claim. Deterministic, no extra API call -- this doesn't
        replace rule 15, it's a cheap safety net for when the model doesn't
        follow it.

        Originally only checked the LAST call in the turn -- verified live
        that this missed the actual common shape of the bug: an EARLIER call
        fails, the model recovers with a different tool, and the final answer
        claims success while never mentioning the earlier failure at all. Now
        scans every call; an error is only treated as "resolved" (and not
        flagged) if a LATER call to that same tool name in the same turn
        succeeded -- a plain retry-then-success shouldn't generate a spurious
        warning about the first attempt."""
        if not turn_tool_log:
            return final_text
        lower_text = (final_text or "").lower()
        if any(kw in lower_text for kw in FAILURE_ACK_KEYWORDS):
            return final_text

        unresolved = []
        for i, (name, is_error, error_msg) in enumerate(turn_tool_log):
            if not is_error:
                continue
            resolved_later = any(
                later_name == name and not later_is_error
                for later_name, later_is_error, _ in turn_tool_log[i + 1:]
            )
            if not resolved_later:
                unresolved.append((name, error_msg))

        if not unresolved:
            return final_text
        if len(unresolved) == 1:
            name, error_msg = unresolved[0]
            note = (
                f"⚠️ Note: a tool call in this turn (`{name}`) actually returned "
                f"an error that isn't reflected above: {error_msg}"
            )
        else:
            lines = "\n".join(f"- `{name}`: {error_msg}" for name, error_msg in unresolved)
            note = (
                f"⚠️ Note: {len(unresolved)} tool calls in this turn returned errors that "
                f"aren't reflected above:\n{lines}"
            )
        return f"{final_text}\n\n{note}"

    @staticmethod
    def _loaded_layer_ids():
        """Ids of the layers loaded right now, or None when QGIS is not available. Taken just before a tool runs, so the lineage tagger
        can tell the layers a call READ from the layer it just CREATED."""
        try:
            from qgis.core import QgsProject
            return frozenset(QgsProject.instance().mapLayers().keys())
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_loaded_layer_ids", error_class=type(_exc).__name__, error=True)
            return None

    def _tag_created_layers(self, name, args, res, layers_before=None):
        """Records which layers a successful call read and tags every layer its result says it created (GitHub #150): sources are
        found by value, including list and nested arguments and SQL, and every created layer is tagged, not only `layer_name`.

        `layers_before` (ids loaded before the call) keeps the output's own name out of the sources. rc48 hand test OI-150 (2026-10-24), then
        a CI reproduction: when the caller names the output (`new_layer_name="merged_test"`), that name is already a loaded layer by the time
        this runs, so it was counted as one of the call's INPUTS; the rule that a result echoing its input must not be tagged as derived from
        itself then skipped it, and a merge of a SENSITIVE layer came out with no lineage and read as open to the cloud gate. Without
        `layers_before` (two-phase tools) the old behaviour is kept."""
        from .lineage import created_layer_names, derive_sources, source_layer_ids, tag_layer_lineage
        try:
            from qgis.core import QgsProject
        except ImportError:
            return
        try:
            project = QgsProject.instance()
            all_layers = list(project.mapLayers().values())
            read_layers = [lyr for lyr in all_layers if layers_before is None or lyr.id() in layers_before]
            known = [lyr.name() for lyr in all_layers]
            sources = derive_sources(name, args, [lyr.name() for lyr in read_layers])
            source_ids = source_layer_ids(sources, read_layers)
            superseded_now = []
            # A re-run names its output like the earlier result, so by now that name is one of the call's "sources" (it is a loaded layer
            # called that) and the result was skipped as an echo of its own input: no lineage and no "(superseded)" rename. Live trace
            # 2026-11-20, row D2: buffer_analysis run twice with output_name 'smoke_points_4326_buffer_1deg' left two layers with one
            # name. A name that a layer ADDED BY THIS CALL carries is an output whatever else shares it; the sources recorded in the
            # lineage stay as they were (the older layers are still read-side, which is the cautious reading for the egress gate).
            added = {lyr.name() for lyr in all_layers if layers_before is not None and lyr.id() not in layers_before}
            echo_skip = [src for src in sources if src not in added]
            for created in created_layer_names(res, echo_skip, known):
                # The layer THIS call made, not the first of the same name (PLAN-072): with duplicate names the first could be an older result.
                layer = superseded.pick_new_layer(project.mapLayersByName(created), layers_before)
                if layer is None:
                    continue
                extra = getattr(self, "_workflow_context", None)       # set only while a workflow file runs (PLAN-048)
                if extra:
                    tag_layer_lineage(layer, name, args, sources, source_ids, extra=extra)
                else:
                    tag_layer_lineage(layer, name, args, sources, source_ids)
                if superseded.enabled():
                    superseded_now += superseded.mark_older(project, layer, name, layers_before)
            if superseded_now and isinstance(res, dict):
                res["superseded_layers"] = superseded_now
                res["superseded_note"] = superseded.note(superseded_now)
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="lineage_tagging",
                      error_class=type(e).__name__, error=True)

    _GROUNDING_PER_ITEM_CHARS = 60000
    _GROUNDING_TOTAL_CHARS = 400000

    def _remember_grounding(self, text):
        """Keeps `text` as evidence for the claim check, newest last, within a fixed total size. Never raises."""
        with contextlib.suppress(Exception):
            # setdefault, not a bare attribute: tests (and any subclass) build agents without running __init__.
            texts = self.__dict__.setdefault("_grounding_texts", [])
            texts.append(str(text)[:self._GROUNDING_PER_ITEM_CHARS])
            total = sum(len(t) for t in texts)
            while total > self._GROUNDING_TOTAL_CHARS and len(texts) > 1:
                total -= len(texts.pop(0))

    def _guard_unbacked_data(self, final_text, turn_tool_log, turn_pending):
        """Appends a visible warning when the final answer contains a data table but a call this
        turn is still pending (waiting for the user, or blocked) or ended in an unresolved error --
        the table cannot have come from that call. Also counts a gate task still awaiting
        Confirm from an earlier turn. See services/response_guard.py (rc7 smoke test F03)."""
        pending = list(turn_pending)
        with contextlib.suppress(Exception):
            pending += [t.get("pending_tool") for t in self.task_manager.tasks
                        if t.get("status") == "PREVIEW_READY" and t.get("pending_tool")]
        failed = []
        for i, (name, is_error, _msg) in enumerate(turn_tool_log):
            if is_error and not any(n == name and not e for n, e, _ in turn_tool_log[i + 1:]):
                failed.append(name)
        data_tool_ran = any((not is_error) and name not in response_guard.NO_DATA_TOOLS
                            for name, is_error, _msg in turn_tool_log)
        final_text = response_guard.apply_unbacked_data_warning(
            final_text, pending, failed, data_tool_ran, backed_by_success=data_tool_ran and not pending,
            evidence="\n".join(getattr(self, "_grounding_texts", [])))
        # #75: claims around real numbers that no tool returned (place names, national totals, terrain, file sizes).
        final_text = response_guard.apply_ungrounded_claims_note(
            final_text, "\n".join(getattr(self, "_grounding_texts", [])),
            data_tool_ran and not pending)   # a call still waiting on the user produced no data; the other guard covers it
        # #228 (T3): a styling claim needs a styling call that succeeded in this turn.
        final_text = response_guard.apply_unconfirmed_style_note(
            final_text, turn_tool_log, "\n".join(getattr(self, "_grounding_texts", [])))
        final_text = coordinate_provenance.apply_final_note(final_text, getattr(self, "_turn_unverified_points", 0))
        final_text = response_guard.apply_failed_checks_note(final_text, response_guard.failed_checks(getattr(self, "_turn_calls", None)))
        if pending:
            # F14: the app shows its own confirmation card for a pending call; drop the model's look-alike.
            final_text = response_guard.strip_confirmation_prose(final_text)
        return final_text

    def _sandbox_flailing_nudge(self, turn_tool_log):
        """Returns a corrective message to inject mid-turn, or None, when the most recent
        SANDBOX_FLAILING_THRESHOLD entries in turn_tool_log are all execute_pyqgis_script
        calls rejected by the safety sandbox specifically (an execute_pyqgis_script call
        that fails for some OTHER reason -- a real bug in the script, a missing layer --
        does not count; that's the model iterating on its own code, not flailing against a
        wall it can't get through). See SANDBOX_FLAILING_THRESHOLD's own comment for the
        live report this closes. Pure/deterministic, same "cheap code-level backstop, not a
        second agent" shape as _reconcile_final_text_with_tool_log above."""
        recent = turn_tool_log[-SANDBOX_FLAILING_THRESHOLD:]
        if len(recent) < SANDBOX_FLAILING_THRESHOLD:
            return None
        if not all(
            name == "execute_pyqgis_script" and is_error
            and isinstance(error_msg, str) and "rejected for safety" in error_msg
            for name, is_error, error_msg in recent
        ):
            return None
        return (
            f"You've made {SANDBOX_FLAILING_THRESHOLD} execute_pyqgis_script calls in a row, "
            "every one rejected by the safety sandbox. Stop trying to probe the filesystem or "
            "interpreter internals through it -- execute_pyqgis_script is a last resort, not a "
            "way to explore what data exists. If this task's directive already named specific "
            "tools to use, call those now. If you need data that isn't already in the project, "
            "use a registered acquisition tool (geocode_and_enrich/geocode_batch for named "
            "places, fetch_osm_features/search_hdx_datasets for real-world datasets) instead of "
            "searching for a local file that may not exist."
        )

    @staticmethod
    def _named_tool_drift_nudge(user_query, turn_tool_log, threshold=4):
        """A corrective message when the user NAMED a tool and `threshold` other tool calls have passed without it being called, else None.

        rc17 hand test B3: "call search_stac_satellite_imagery ..." took 15 tool calls (SQL, reports, severity, web search) before the
        named tool ran once, then the answer lost the result. Pure; the caller injects it at most once per turn."""
        from .task_matcher import named_tools
        wanted = named_tools(user_query)
        if not wanted or len(turn_tool_log) < threshold:
            return None
        called = {name for name, _err, _msg in turn_tool_log}
        if wanted & called:
            return None
        names = ", ".join(f"`{n}`" for n in sorted(wanted))
        return (f"The user's request named {names}, and {len(turn_tool_log)} other tool calls have run without it. Stop the unrelated "
                f"calls and call {names} now with the user's own inputs; if it cannot be called, say why in one sentence.")

    def run(self, user_query, map_context=None, should_stop=None, tool_step_callback=None):
        """Runs one request (see _run_impl for the full contract). Publishes should_stop and the
        status callback for the duration, so a long-running tool -- a network analysis over a
        national road network takes minutes -- can notice Stop and say what it is doing
        (cancel_signal.py). Before this, should_stop was only checked between tool calls, so a
        running tool could not be stopped and QGIS froze until it finished."""
        from .. import cancel_signal
        from . import project_session
        # #147 (audit F11): bind this turn to the project that is open now. A project clear/read bumps the generation, which
        # both stops the turn at its next checkpoint (via the combined should_stop, also polled by long tools) and makes
        # _execute_tool / _append_history refuse to touch whatever project is open by then.
        captured = project_session.current()
        self._turn_project_session = captured

        def stop_or_stale():
            return project_session.is_stale(captured) or bool(should_stop is not None and should_stop())

        token = cancel_signal.begin(stop_or_stale, getattr(self.client, "_emit_status", None))
        self._evidence_start(user_query)
        try:
            reply = self._run_impl(user_query, map_context, stop_or_stale, tool_step_callback)
            self._evidence_finish(reply)
            return reply
        finally:
            self._evidence = None
            cancel_signal.end(token)
            self._turn_project_session = None
            self._stray_fragment_turn = False

    @staticmethod
    def _serialize_tool_result(tool_result):
        try:
            return json.dumps(tool_result, default=str)
        except Exception as e:
            return json.dumps({"error": f"Could not serialize tool result: {e}"})

    @staticmethod
    def _offer_found_tools(active_tools, tool_result, base_names=None):
        """The model asked for tools its list did not cover: offer them for the rest of this turn (deduplicated), at most
        MAX_FOUND_TOOLS_PER_CALL per lookup and MAX_FOUND_TOOLS_PER_TURN over the whole turn. `base_names` is the router's own list
        for this turn, so the cap counts only what lookups added. Why a cap: a real 24-call run (owner, 2026-11-01: hospitals per
        district on a printable map) called find_tools five times; every lookup kept up to eight schemas for the rest of the turn, so
        the tool list grew from 28 to about 65 (about 260 tokens each), every later model call re-sent them, and the turn hit its
        450,000-token budget before it finished. That is consistent with the run's token use, not proven (no per-call log)."""
        offered = {t.get("function", {}).get("name") for t in active_tools}
        base = set(base_names) if base_names is not None else set(offered)
        room = MAX_FOUND_TOOLS_PER_TURN - len(offered - base)
        added = 0
        for wanted in tool_result.get("tool_names") or []:
            if added >= room or added >= MAX_FOUND_TOOLS_PER_CALL:     # already-offered names do not count against either limit
                break
            schema = next((t for t in TOOLS_SCHEMA if t.get("function", {}).get("name") == wanted), None)
            if schema is not None and wanted not in offered:
                active_tools = [*list(active_tools), schema]
                offered.add(wanted)
                added += 1
        return active_tools

    @staticmethod
    def _begin_wrap_up(guard, guard_stop, active_tools, messages, iteration_index, correlation_id):
        """A read-only turn (web search, inspection) never "changes" anything, so a stall there is not a loop: ask for the answer once,
        with no tools offered. Returns (guard_stop, active_tools): (None, []) when wrapping up, else both unchanged."""
        if not (guard_stop and guard.can_wrap_up()):
            return guard_stop, active_tools
        guard.release_for_wrap_up()
        log_event("turn_guard_stop", tag="Agent", status="wrap_up", count=iteration_index + 1, correlation_id=correlation_id)
        messages.append({"role": "user", "content": loop_guard.WRAP_UP_NUDGE})
        return None, []

    @staticmethod
    def _request_answer_round(due, active_tools, wrap_up_sent, messages, iteration_index, correlation_id):
        """Asks for one tool-less answer round when `due` (the (nudge, status) pair from loop_guard.answer_round_due): DEF-21, the last
        allowed round or a data source that is down. Returns (tools for the next call, whether an answer round has been requested)."""
        if not due:
            return active_tools, wrap_up_sent
        nudge, status = due
        messages.append({"role": "user", "content": nudge})
        log_event("turn_guard_stop", tag="Agent", status=status, count=iteration_index + 1, correlation_id=correlation_id)
        return [], True

    @staticmethod
    def _limit_reached_text(guard):
        """The stop text when the round cap ends the turn anyway (the model kept asking for tools on its tool-less last round)."""
        text = (
            "[Agent stopped] Reached the tool-call limit for this request before finishing. This usually "
            "means the request needed many individual actions (e.g. one call per item in a long list). Try "
            "rephrasing so it can be done in bulk (e.g. \"create one layer with all of them\"), or break the "
            "request into smaller pieces."
        )
        done = list(dict.fromkeys(guard.done))
        if done:
            text += "\nDone so far: " + ", ".join(f"`{n}`" for n in done[:12]) + (" ..." if len(done) > 12 else "") + "."
        return text

    def _end_of_round_nudges(self, messages, user_query, turn_tool_log, nudged):
        """Each course-correction fires at most once per turn (tracked in `nudged`)."""
        candidates = (
            ("sandbox", lambda: self._sandbox_flailing_nudge(turn_tool_log)),
            ("missing_file", lambda: loop_guard.missing_file_nudge(turn_tool_log)),
            ("drift", lambda: self._named_tool_drift_nudge(user_query, turn_tool_log)),
        )
        for key, make in candidates:
            if key in nudged:
                continue
            text = make()
            if text:
                messages.append({"role": "user", "content": text})
                nudged.add(key)

    def _prepare_turn_prompt(self, user_query, map_context):
        """Routes tools for this turn and builds the system prompt (plus chain-input discovery);
        split out of _run_impl purely to keep that loop's complexity reviewable."""
        from ..services.tool_router import ToolRouter, configured_top_k
        router = ToolRouter(TOOLS_SCHEMA)
        self._turn_counter = getattr(self, "_turn_counter", 0) + 1
        recent_names, recent_turn = getattr(self, "_recent_tools", ((), 0))
        # Only the last two turns count: a tool from twenty messages ago is not "what we were in the middle of".
        carry_over = recent_names if self._turn_counter - recent_turn <= 2 else ()
        from ..services.prompt_refiner import get_persona_selection

        # Multi-turn dialogue: a short reply ("YEM", "yes", "60 min", "hospitals") has too few
        # words for keyword routing, so the previous user prompt is prepended to the router query.
        router_query = user_query
        history = self._read_history_snapshot()
        if len(user_query.split()) < 10 and history:
            prev_user_msgs = [m.get("content", "") for m in history
                              if isinstance(m, dict) and m.get("role") == "user"
                              and isinstance(m.get("content"), str)]
            if prev_user_msgs:
                router_query = f"{prev_user_msgs[-1]} {user_query}"

        active_tools = router.filter_relevant_tools(
            router_query, top_k=configured_top_k(), carry_over_tools=carry_over, personas=get_persona_selection())
        active_tool_names = {
            t.get("function", {}).get("name", "") for t in active_tools if isinstance(t, dict)
        }

        # get_formatted_onboarding_context() does its own file read + QGIS_AVAILABLE guard and
        # never raises (see onboarding_profile.py) -- no try/except needed at this call site,
        # matching how map_context is passed through unguarded too.
        user_profile_ctx = onboarding_profile.get_formatted_onboarding_context()

        # §1.5 option (b): a deterministic Project Inspector snapshot (Layouts/Themes/Metadata),
        # run BEFORE the first LLM call of this turn -- exactly the "Project Inspector" stage's
        # own description: a snapshot step, not a reasoning step. Feature-flagged off by default,
        # same as plan_gate.py's §1.6 sibling; see project_inspector.py's module docstring for
        # why this is kept separate from map_context (already always-on) rather than merged into it.
        project_inspector_ctx = None
        if self._is_project_inspector_enabled():
            from ..services.project_inspector import inspect_project
            project_inspector_ctx = inspect_project()

        system_prompt_content = build_system_prompt(
            self.task_manager, self.memory_manager, map_context, user_profile_ctx=user_profile_ctx,
            active_tool_names=active_tool_names, project_inspector_ctx=project_inspector_ctx,
        )
        # Input discovery for pre-built chains: what the open project can bind to each chain slot, read once per turn on the main
        # thread and reused by run_steps' preflight. Added to the system prompt, not the user's message, so it is not stored as
        # something the user said.
        self._turn_facts = None
        try:
            from . import capabilities, chains as chain_mod, discovery
            fitting = chain_mod.chains_for([c for c, _t, _v in capabilities.needed_capabilities(user_query)])
            if fitting and "run_steps" in active_tool_names:
                facts = self._run_on_main_thread(discovery.gather_facts, None)
                if isinstance(facts, dict) and not isinstance(facts.get("error"), str):
                    self._turn_facts = facts
                    check = discovery.chain_context(user_query, facts, fitting)
                    if check:
                        system_prompt_content += "\n\n" + check
        except Exception as e:
            log_event("swallowed_exception", tag="Agent", tool="chain_context", error_class=type(e).__name__, error=True)
        return active_tools, active_tool_names, system_prompt_content

    def _stopped_reply(self, user_message, should_stop):
        """The stop reply (recorded in the history) when the user has pressed Stop, else None."""
        if should_stop is None or not should_stop():
            return None
        final_text = "[Agent stopped] Stopped by user."
        self._append_history(user_message, {"role": "assistant", "content": final_text})
        return final_text

    def run_workflow_steps(self, steps, workflow=None, should_stop=None, tool_step_callback=None):
        """Runs the steps of a workflow file a person has read and approved (PLAN-048 stage 3): NO model call. Each step goes through the same
        `_run_steps` chain the model's own run_steps uses, which sends it through `_execute_tool`, so write confirmations, the egress gate,
        sensitivity, the result gate, undo snapshots and the stale-project check all apply. The chain stops at the first error, the first call
        waiting for the person's Confirm (the usual card is registered), a Stop request or a guard stop, and says which steps did not run.
        `steps` are already validated and mapped (workflow_file, workflow_import); `workflow` = {"name", "fingerprint"} is recorded in the lineage
        of every layer the run creates. Runs on a worker thread. Returns _run_steps' result dict."""
        from .. import cancel_signal
        from . import project_session
        from .tools.registry import TOOLS_SCHEMA
        captured = project_session.current()
        self._turn_project_session = captured

        def stop_or_stale():
            return project_session.is_stale(captured) or bool(should_stop is not None and should_stop())

        wanted = {s.get("tool") for s in steps}
        active_tools = [t for t in TOOLS_SCHEMA if t.get("function", {}).get("name") in wanted]
        self._transaction_log.reset()
        self._plan_gate.reset()
        self._stray_fragment_turn = False
        self._turn_calls = []
        self._turn_unverified_points = 0
        self._workflow_context = {"workflow": dict(workflow)} if workflow else None
        token = cancel_signal.begin(stop_or_stale, getattr(self.client, "_emit_status", None))
        try:
            return self._run_steps({"steps": steps}, active_tools, [], [], loop_guard.LoopGuard(), tool_step_callback, stop_or_stale,
                                   uuid.uuid4().hex[:8], "workflow_file", None, max_steps=workflow_file.MAX_STEPS)
        finally:
            self._workflow_context = None
            cancel_signal.end(token)

    @staticmethod
    def _reply_text(message):
        """The model's final answer: its content, or the neutral empty-response line when the content is missing or only whitespace."""
        content = message.get("content")
        if content is None or (isinstance(content, str) and not content.strip()):
            return EMPTY_RESPONSE_FALLBACK
        return content

    @staticmethod
    def _log_tool_outcome(name, tool_result, is_error, duration_ms, correlation_id, provider_name):
        """The metadata-only log line for a finished tool call (name, status, duration, correlation id, provider and, on failure, an error class;
        never argument or result content: structured-logging policy, 2026-09-20)."""
        if is_error:
            log_event("tool_call", tag="Agent", tool=name, status="failed", duration_ms=duration_ms, correlation_id=correlation_id,
                      provider=provider_name, error_class=tool_results.error_class_of(tool_result), error=True)
        else:
            log_event("tool_call", tag="Agent", tool=name, status="done", duration_ms=duration_ms, correlation_id=correlation_id,
                      provider=provider_name)

    def _learn_from_correction(self, user_query):
        """Correction detection (self-learning mechanism 2, 2026-09-02): when this new message reads as a correction of the last tool call this
        session made, remember a rule from it. A plain-text heuristic with a known imperfection (see learning.py's module docstring): a miss
        remembers nothing extra, a false hit stores an overly specific rule that the memory panel's Forget control removes."""
        if learning.detect_correction(user_query) and self._last_tool_call:
            last_name, last_args = self._last_tool_call
            learning.record_correction_rule(self.memory_manager, user_query, last_name, last_args)

    def _new_loop_guard(self):
        """The turn's loop guard; with the guard switched off (loop_guard_enabled False) every limit is raised out of reach."""
        if getattr(self, "loop_guard_enabled", True):
            return loop_guard.LoopGuard()
        return loop_guard.LoopGuard(max_identical_calls=10 ** 9, max_consecutive_failures=10 ** 9, max_failures=10 ** 9, stall_rounds=10 ** 9)

    def _turn_budget_would_be_exceeded(self, iteration_index, max_turn_tokens, turn_id):
        """True when the tokens already spent this turn plus the observed size of the last call (the next call cannot be smaller, the history only
        grows) no longer fit the turn's budget. Checked BEFORE a request, not merely "already over"; never on the first round."""
        if not max_turn_tokens or iteration_index <= 0:
            return False
        return loop_guard.budget_exceeded(self._get_usage_tracker().turn_budget_tokens(), max_turn_tokens,
                                          call_metrics.next_call_budget_estimate(self._get_call_log().turn_records(turn_id)))

    def _run_impl(self, user_query, map_context=None, should_stop=None, tool_step_callback=None):
        """should_stop, if given, is a zero-arg callable returning True once the
        user has asked to abort (task_runner.py passes the running QgsTask's
        isCanceled()). Checked once per loop iteration -- this can't interrupt
        an in-flight API call or tool execution, but it does stop the agent
        from starting another one, which was previously not possible at all.

        tool_step_callback, if given, is called as tool_step_callback(name,
        status, error) around every individual tool call in the loop below --
        status is "running" right before execution and "done"/"failed" right
        after. This is what lets the UI show live per-step progress during a
        multi-tool-call turn (previously nothing was visible between "Thinking..."
        and the final answer, no matter how many tools ran in between). Wrapped
        in try/except so a UI-side rendering bug can never break the actual
        agent loop -- worst case is a missed visual update, not a failed turn."""
        # Structured-logging policy, 2026-09-20: every tool-call log line for this
        # turn carries the same correlation_id so a QgsMessageLog reader can group
        # them without any of the log content itself being the user's actual query.
        correlation_id = uuid.uuid4().hex[:8]
        provider_name = type(getattr(self, "client", None)).__name__
        # New turn -- the log starts a fresh turn but keeps a few undoable entries from earlier ones, so "undo the last operation" typed as
        # the next message works (rc46, transactions.py). A project switch clears them (reset_project_scoped_state).
        self._transaction_log.reset()
        # New turn -- a plan made last turn must not silently satisfy this turn's gate
        # (§1.6 option (b), plan_gate.py).
        self._plan_gate.reset()
        self._apply_auto_model_selection(user_query)
        user_message = {"role": "user", "content": user_query}
        self._stray_fragment_turn = self._is_stray_fragment_turn(user_query)

        # Correction detection (self-learning mechanism 2, 2026-09-02): a plain-
        # text heuristic over this new message, checked against the last tool
        # call this session actually made. Deliberately conservative and known-
        # imperfect -- see learning.py's module docstring for the honest caveat
        # (there's no ground truth for "the user meant this as a correction"
        # short of asking them). False negatives just mean nothing extra gets
        # remembered; false positives store an overly specific rule, which the
        # memory panel's Forget control (memory_dialog.py) lets the user remove.
        self._learn_from_correction(user_query)
        # Router runs BEFORE build_system_prompt now (2026-09-12, prompt modularization --
        # following v1.13.1's fix to the same shape of problem on the tool-schema side): which
        # of the 47 base-prompt rules actually need sending depends on which tools this turn can
        # even reach, so the router's selection has to exist first. Nothing else depended on the
        # old ordering (confirmed by reading this whole function before reordering it).
        active_tools, _active_tool_names, system_prompt_content = self._prepare_turn_prompt(user_query, map_context)
        base_tool_names = {t.get("function", {}).get("name") for t in active_tools}     # what the router chose; find_tools additions are capped against it
        active_tools = self._compact_turn_tools(active_tools)       # LR-24: no change unless the compact-schemas setting is on

        self._remember_grounding(user_query)
        self._remember_grounding(map_context)
        messages = [{"role": "system", "content": system_prompt_content}]
        messages.extend(self._read_history_snapshot())
        messages.append(user_message)

        self._get_usage_tracker().begin_turn()
        turn_id = self._get_call_log().next_turn_id()
        self._current_turn_id = turn_id
        max_rounds, max_turn_tokens = self._turn_limits()
        final_text = None
        # (name, is_error, error_message) for every tool call made in THIS turn --
        # feeds _reconcile_final_text_with_tool_log's code-level backstop below.
        turn_tool_log = []
        self._turn_calls = []
        self._turn_unverified_points = 0
        look_nudged = False
        empty_nudged = False        # one-shot: a blank final reply after tool calls gets one request to answer (see EMPTY_ANSWER_NUDGE)
        # Tools whose call this turn did NOT run (waiting for the user's Confirm, or blocked) and
        # have not since succeeded -- feeds response_guard's unbacked-data warning below.
        turn_pending = []
        # One-shot flag for _sandbox_flailing_nudge below -- the nudge is a single course-
        # correction attempt, not a repeating scold on every iteration if the model keeps
        # flailing anyway (MAX_ITERATIONS' own hard cutoff still applies either way).
        nudged = set()   # which one-shot nudges have fired (sandbox, missing_file (#231), drift)

        token_budget_hit = False
        wrap_up_sent = False            # a tool-less answer round was requested (last round, or a data source that is down)
        data_source_is_down = False
        guard = self._new_loop_guard()
        guard_stop = None
        for iteration_index in range(max_rounds):
            # Checked BEFORE the request: tokens already spent this turn plus the observed size of the last call (the next call
            # cannot be smaller, the history only grows) must fit the budget -- not merely "already over".
            if self._turn_budget_would_be_exceeded(iteration_index, max_turn_tokens, turn_id):
                token_budget_hit = True
                break
            if should_stop is not None and should_stop():
                final_text = "[Agent stopped] Stopped by user."
                self._append_history(user_message, {"role": "assistant", "content": final_text})
                return final_text
            # Pacing (2026-09-12, see PACING_THRESHOLD_ITERATIONS's own comment): a normal,
            # small turn (<=3 tool-call rounds) never reaches here -- only once a turn is
            # genuinely getting large does it start spacing its own remaining API calls out,
            # reducing the chance of ever tripping a provider's requests-per-minute limit in
            # the first place, proportional to how large the task actually is.
            if iteration_index >= PACING_THRESHOLD_ITERATIONS:
                time.sleep(PACING_DELAY_SECONDS)
            # The final round answers instead of calling more tools (DEF-21): otherwise the turn ends right after that round's tool
            # calls with nothing said about what exists. Skipped when a wrap-up round was already sent for another reason.
            active_tools, wrap_up_sent = self._request_answer_round(
                loop_guard.answer_round_due(iteration_index, max_rounds, data_source_is_down, wrap_up_sent),
                active_tools, wrap_up_sent, messages, iteration_index, correlation_id)
            call_started = call_metrics.monotonic()
            try:
                result = self.client.complete(
                    messages, tools=active_tools, max_tokens=_max_tokens_for_iteration(iteration_index)
                )
            except Exception as e:
                # A request dropped because the user pressed Stop (net.py polls it) is a stop, not an API failure. DEF-32 follow-up: the
                # 2026-11-09 fix covered only the {"error": ...} reply below; a client that RAISES when Stop or an unload cuts its request
                # still wrote outcome "exception" at error level, the same CRITICAL model_call line row V1 reported. Ask first, then record.
                stopped = self._stopped_reply(user_message, should_stop)
                self._record_model_call(turn_id, iteration_index, active_tools, messages, call_started, None,
                                        "cancelled" if stopped else "exception", error=str(e))
                return stopped or f"[API error] {e}"

            if not isinstance(result, dict):
                self._record_model_call(turn_id, iteration_index, active_tools, messages, call_started, None, "bad_response")
                return "[API error] Unexpected response from model client."
            if "error" in result:
                # DEF-32 (round-3 smoke row V1): a request that ended because Stop was pressed or the plugin was unticked is a stop, not a provider
                # failure: it was logged as CRITICAL provider_error and shown as "[API error] The CLI request was cancelled."
                stopped = self._stopped_reply(user_message, should_stop)
                self._record_model_call(turn_id, iteration_index, active_tools, messages, call_started, None,
                                        "cancelled" if stopped else "provider_error", error=result.get("error"))
                return stopped or f"[API error] {result['error']}"
            self._accumulate_usage(result.get("usage"))
            _reply = result.get("message") if isinstance(result.get("message"), dict) else {}
            self._record_model_call(turn_id, iteration_index, active_tools, messages, call_started, result.get("usage"), "ok",
                                    tool_calls=len(_reply.get("tool_calls") or []), model=result.get("model"), response=_reply)

            message = result.get("message")
            if not isinstance(message, dict):
                return "[API error] Missing message in model response."
            messages.append(message)

            tool_calls = message.get("tool_calls")
            if not tool_calls and not look_nudged:
                nudge = look_followup.nudge_for(user_query, self._turn_calls)
                if nudge:                                   # one deterministic follow-up; see look_followup's docstring
                    look_nudged = True
                    log_event("look_followup", tag="Agent", status="nudged", correlation_id=correlation_id)
                    messages.append({"role": "user", "content": nudge})
                    continue
            if not tool_calls and turn_tool_log and not empty_nudged and self._reply_text(message) == EMPTY_RESPONSE_FALLBACK:
                # rc21 PC run, row C26 request 11 (2026-12-18): 'Where are the significantly high pollution readings?' ended with the tool's work done and no
                # answer: the model's last message was blank, and the person got the neutral empty-response line. The cause in that run was not seen (no model
                # transcript was kept); a blank reply after tool results is a known provider behaviour. Ask once for the answer, with the blank message left out of
                # the history (some providers reject an empty assistant turn); a second blank reply falls through to the neutral line below.
                empty_nudged = True
                messages.pop()
                log_event("empty_answer_nudge", tag="Agent", status="nudged", correlation_id=correlation_id)
                messages.append({"role": "user", "content": EMPTY_ANSWER_NUDGE})
                continue
            if not tool_calls:
                final_text = self._reply_text(message)
                final_text = self._reconcile_final_text_with_tool_log(final_text, turn_tool_log)
                final_text = self._guard_unbacked_data(final_text, turn_tool_log, turn_pending)
                self._append_history(user_message, {"role": "assistant", "content": final_text})
                return final_text

            image_messages = []         # map pictures this round's tools produced, sent after the tool messages (PLAN-032)
            for call in tool_calls:
                # QGIS-003, 2026-09-13 audit: should_stop was only checked once per LLM
                # round, at the top of the OUTER loop -- a multi-tool-call batch in one
                # response (common: buffer -> clip -> export style requests) couldn't be
                # interrupted mid-batch; the Stop button's own docstring claimed it "stops
                # before the next LLM call/tool step," but the "tool step" half overstated
                # what actually happened. Checked here too, so a stop request takes effect
                # before the NEXT tool call in the same batch, not just the next LLM call.
                if should_stop is not None and should_stop():
                    final_text = "[Agent stopped] Stopped by user."
                    self._append_history(user_message, {"role": "assistant", "content": final_text})
                    return final_text
                fn = call.get("function", {}) if isinstance(call, dict) else {}
                name = fn.get("name", "")
                arguments = fn.get("arguments", "{}")
                # Permanent, lightweight trace of every tool call the agent makes -- added
                # specifically to diagnose a reported (but never reproduced with a raw trace)
                # bug where the model's final text claimed a "backend issue" and offered a
                # manual script even though the actual tool call had succeeded. If that
                # recurs, this sequence in the QGIS Python Console will show whether an
                # earlier call in the same turn errored and the model silently recovered
                # from it without updating its final summary to match.
                #
                # Structured-logging policy, 2026-09-20 audit (strict option chosen): this
                # used to log the tool's actual arguments/result content (secret-redacted,
                # but still free-form -- names, coordinates, file paths, feature attributes
                # could all appear here). log_event below logs ONLY tool name, status,
                # duration, correlation_id, provider, and (on failure) an error class --
                # never argument/result content. See core/logger.py's log_event docstring.
                # Use log_diagnostic() (off by default) if raw content is ever needed while
                # actively debugging a specific issue locally.
                log_event("tool_call", tag="Agent", tool=name, status="running",
                           correlation_id=correlation_id, provider=provider_name)
                if tool_step_callback is not None:
                    with contextlib.suppress(Exception):
                        tool_step_callback(name, "running", None)
                _tool_start = time.monotonic()
                active_tools = self._expand_called_tool(active_tools, name)
                if name == "run_steps":
                    tool_result = self._run_steps(arguments, active_tools, turn_tool_log, turn_pending, guard, tool_step_callback,
                                                  should_stop, correlation_id, provider_name, image_messages)
                else:
                    tool_result = self._exec_recorded(name, arguments)
                _duration_ms = int((time.monotonic() - _tool_start) * 1000)
                # Put "this call did not run" into the data the model reasons over, not only
                # in a rule it may not weigh (rc7 smoke test F03: it invented the missing rows).
                tool_result = response_guard.mark_external_text(name, response_guard.annotate_not_run(tool_result))
                is_error = tool_results.is_error(tool_result)
                turn_tool_log.append((name, is_error, tool_results.error_of(tool_result)))
                guard.record_call(name, arguments, is_error, tool_results.error_of(tool_result) or "",
                                  tool_operations.get_tool_operation_type(name))
                data_source_is_down = data_source_is_down or loop_guard.data_source_down(tool_result)
                if name == "find_tools" and not is_error and isinstance(tool_result, dict):
                    active_tools = self._offer_found_tools(active_tools, tool_result, base_tool_names)
                self._recent_tools = (tuple(dict.fromkeys(n for n, _e, _m in turn_tool_log))[-8:], self._turn_counter)
                _status = tool_results.status_of(tool_result)
                if _status in response_guard.NOT_RUN_STATUSES:
                    turn_pending.append(name)
                elif not is_error and name in turn_pending:
                    turn_pending = [n for n in turn_pending if n != name]
                self._log_tool_outcome(name, tool_result, is_error, _duration_ms, correlation_id, provider_name)
                if tool_step_callback is not None:
                    with contextlib.suppress(Exception):
                        tool_step_callback(name, "failed" if is_error else "done", tool_results.error_of(tool_result))
                tool_result = self._detach_canvas_image(tool_result, image_messages)
                serialized = self._serialize_tool_result(tool_result)
                self._remember_grounding(serialized)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", "") if isinstance(call, dict) else "",
                    "name": name,
                    "content": serialized,
                })

            self._add_image_messages(messages, image_messages)
            guard_stop = guard.end_round() or guard.stop
            guard_stop, active_tools = self._begin_wrap_up(guard, guard_stop, active_tools, messages, iteration_index, correlation_id)
            if guard_stop:
                final_text = guard.partial_report(guard_stop)
                log_event("turn_guard_stop", tag="Agent", status=guard_stop["reason"], count=iteration_index + 1,
                          correlation_id=correlation_id)
                self._append_history(user_message, {"role": "assistant", "content": final_text})
                return final_text

            # Mid-turn context compaction (see MAX_FULL_TOOL_RESULTS_PER_TURN's own comment) --
            # once per iteration, after this iteration's own tool results are appended, so a
            # large task's per-call payload to the model stays bounded for the rest of the turn.
            self._compact_old_tool_results(messages)

            self._end_of_round_nudges(messages, user_query, turn_tool_log, nudged)

        # Save this attempt to history even though it didn't finish -- otherwise a retry
        # starts with zero memory of what was already tried and can repeat the exact same
        # doomed step-per-item approach (e.g. one tool call per item in a long list)
        # instead of the more efficient path rule 14 in the system prompt asks for.
        if token_budget_hit:
            final_text = guard.partial_report({"reason": "token_budget", "detail": (
                "this request reached its token budget ({} tokens, setting cartogen_ai/max_turn_tokens; the next call would "
                "have passed it)".format(f"{max_turn_tokens:,}"))}).replace(
                "before spending more of your API credit.", "before sending another request.")
            final_text += " To allow more, raise the budget in Settings."
            self._append_history(user_message, {"role": "assistant", "content": final_text})
            return final_text
        final_text = self._limit_reached_text(guard)
        self._append_history(user_message, {"role": "assistant", "content": final_text})
        return final_text
