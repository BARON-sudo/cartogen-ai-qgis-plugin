"""
Centralized Logging Infrastructure for Cartogen AI.

Routes diagnostic, warning, and error messages to QgsMessageLog when running inside QGIS,
falling back gracefully to standard Python logging / sys.stderr in headless or test environments.
"""

import collections
import contextlib
import os
import re
import sys
import time
import traceback

# P1 fix, 2026-09-20 audit: log_info/log_warning/log_error used to forward
# whatever string a caller built -- including tool arguments and tool results,
# which can embed a provider API key (e.g. a script argument or a config dict
# a tool was handed), a bearer token, or a password. Centralized here so every
# call site is covered without having to remember to sanitize at each one.
# Deliberately pattern-based rather than an allowlist of "safe fields": the
# callers in agent_orchestrator.py/task_runner.py pass free-form strings
# (str(arguments), str(tool_result)), not structured data, so there's no
# schema to allowlist against -- this catches the shapes real secrets take.
_REDACTED = "***REDACTED***"
_SECRET_PATTERNS = [
    # Provider API key formats seen in this codebase's own providers/ clients.
    re.compile(r"sk-(?:or-v1-)?[A-Za-z0-9_-]{10,}"),  # OpenRouter / OpenAI-style
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),  # Google / Gemini
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),  # Anthropic / Claude
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE),
    # Generic key=value / "key": "value" pairs whose key name says it's a
    # credential -- covers tool args/results carrying a dict-shaped secret
    # under a name this codebase itself uses (api_key, password, token, ...).
    re.compile(
        r"(?i)([\"']?(?:api[_-]?key|apikey|password|passwd|secret|token|auth[_-]?token)[\"']?\s*[:=]\s*[\"']?)"
        r"[^\s\"',}]+"
    ),
]


def _redact(message: str) -> str:
    text = str(message)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda m: m.group(1) + _REDACTED, text) if pattern.groups else pattern.sub(_REDACTED, text)
    return text


try:
    from qgis.core import QgsMessageLog, Qgis, QgsSettings
    QGIS_LOG_AVAILABLE = True
except ImportError:
    QGIS_LOG_AVAILABLE = False
    class Qgis:  # type: ignore[no-redef]
        Info = 0
        Warning = 1
        Critical = 2
        Success = 3

TAG = "CartogenAI"


# The most recent log lines, redacted exactly like what goes to QGIS. DEF-9: the hand-test evidence collector tried to read the plugin's lines through QGIS's
# messageReceived signal and recorded nothing on QGIS 4 (a live run delivered no line through any form that carries the text), so the plugin keeps its own
# short memory and the collector asks for it. Metadata-only by the logging rules above; it never leaves the process and holds at most 2000 lines.
_RECENT: collections.deque = collections.deque(maxlen=2000)


def _remember(level: str, tag: str, message: str) -> None:
    """Never raises: remembering a line must not stop it being logged."""
    with contextlib.suppress(Exception):
        _RECENT.append((time.time(), level, str(tag), message))


def recent_lines(since=None):
    """[(epoch seconds, 'INFO'|'WARNING'|'CRITICAL', tag, message)] for the remembered lines, oldest first; only those at or after `since` when given."""
    return [line for line in list(_RECENT) if since is None or line[0] >= since]


def log_destination(tag, message):
    """(Log Messages tab, text) for a message logged under `tag`. QGIS opens one Log Messages tab per tag, and the plugin logs under about
    twenty-seven (Tools, Agent, Providers, CredentialManager, ... and one spelled CartogenAi), so the tab the hand-test README says to save,
    CartogenAI, did not hold the model_call lines (tag Agent) the cost table is built from, and two look-alike tabs appeared (1.18.0 hand run,
    PLAN-021 WP-C). Everything now goes to the one tab and a component name other than the tab name leads the text. Pure."""
    return TAG, (message if str(tag).lower() == TAG.lower() else f"[{tag}] {message}")



def log_info(message: str, tag: str = TAG) -> None:
    """Logs an informational message to QgsMessageLog."""
    message = _redact(message)
    _remember("INFO", tag, message)
    if QGIS_LOG_AVAILABLE:
        with contextlib.suppress(Exception):
            _tab, _text = log_destination(tag, message)
            QgsMessageLog.logMessage(_text, _tab, Qgis.MessageLevel.Info)
            return
    print(f"[{tag}] {message}", file=sys.stdout)


def log_warning(message: str, tag: str = TAG) -> None:
    """Logs a warning message to QgsMessageLog."""
    message = _redact(message)
    _remember("WARNING", tag, message)
    if QGIS_LOG_AVAILABLE:
        with contextlib.suppress(Exception):
            _tab, _text = log_destination(tag, message)
            QgsMessageLog.logMessage(_text, _tab, Qgis.MessageLevel.Warning)
            return
    print(f"[{tag}] WARNING: {message}", file=sys.stderr)


def log_error(message: str, tag: str = TAG) -> None:
    """Logs an error message to QgsMessageLog."""
    message = _redact(message)
    _remember("CRITICAL", tag, message)
    if QGIS_LOG_AVAILABLE:
        with contextlib.suppress(Exception):
            _tab, _text = log_destination(tag, message)
            QgsMessageLog.logMessage(_text, _tab, Qgis.MessageLevel.Critical)
            return
    print(f"[{tag}] ERROR: {message}", file=sys.stderr)


# Structured, metadata-only logging -- product policy decision, 2026-09-20 audit
# (strict option chosen over regex-redacted free-form content): call sites that
# used to log raw prompt/response/tool-argument/tool-result text (even truncated
# and secret-redacted) now log ONLY safe structured fields through log_event
# below. _redact above stays in place on log_info/log_warning/log_error as
# defense-in-depth for anything else that still logs a free-form string, but it
# is deliberately no longer the primary control for tool/turn logging.
_SAFE_EVENT_FIELDS = {
    "tool", "status", "duration_ms", "correlation_id", "provider", "error_class", "count",
    # Startup state of behaviour-changing settings (F18) -- on/off or a mode name, never user content.
    "plan_validation_gate", "egress_gate_mode", "persist_chat",
    # classify_facilities_by_access phase timings -- counts and milliseconds only. rc11 smoke test: the event was
    # logged with these fields but this allowlist dropped them, so the line read just "classify_facilities_timing"
    # and the 124 s could not be broken down.
    "facilities", "reached_layers", "service_area_ms", "prepare_ms", "nearest_ms", "build_ms", "replace_ms",
    # isolated-script reconciliation: how many parts of a script's work could not be applied (a count)
    "problems",
    # model_call (core/agent/call_metrics.py): sizes, timings and tool NAMES of each request -- never prompt text, arguments or
    # results. est_* are character-count estimates; input/cached/output tokens are provider-reported (or absent).
    "call_index", "model", "latency_ms", "input_tokens", "cached_tokens", "output_tokens", "tool_count", "tool_calls", "outcome",
    "est_system_tokens", "est_tools_tokens", "est_history_tokens", "est_user_tokens", "tool_names",
    # network (core/net.py, providers/base.py): host NAMES, never a path, query, header or body. The first rc32/rc33 versions of the
    # http_redirect and provider_auth_refused lines lost these fields because they were missing here (2026-10-11 field log).
    "sender", "host", "qgis_proxy", "from_host", "to_host", "other_site", "key_source", "key_length",
    # environment (core/environment.py, PLAN-053): version strings and the OS family name of the machine, a count of findings. No user name, host name, path or locale.
    "os", "os_release", "arch", "python", "qgis", "qt", "gdal", "findings",
    # cli_bridge flag fallback (PLAN-053 stage 2): the names of command-line OPTIONS a CLI rejected (never their values) and the CLI's own version line.
    "flags", "cli_version",
    # Fields that call sites already passed and this list silently dropped, so the lines read without their numbers (audit 2026-12-18; found by
    # tests/test_log_event_fields.py). Every value is a count, a flag, a rounded ratio, an HTTP status or method, a router backend or CLI name,
    # or a fixed word chosen in code (a stage, a reason, an exception class name): never text a person typed, a name, a path or a coordinate.
    "layer_count", "backend", "urllib_error_class", "ok", "chars", "restored", "source", "reason", "chars_before", "chars_after", "via",
    "write", "http_status", "stale_tables_dropped", "setting", "why", "features", "new_layers", "updated_memory_layers", "stage", "method",
    "scale", "columns", "dropped", "measured", "fits", "reframed", "has_full", "has_vectors", "vectors_to_canvas", "canvas_to_full",
    "scenes", "bands", "loaded", "failed",
}


def log_event(event: str, tag: str = TAG, error=False, **fields) -> None:
    """Structured, metadata-only logging for tool calls and agent turns --
    the default for anything that used to log raw content. Only pass safe
    fields: tool name, status, duration_ms, correlation_id, provider,
    error_class, counts -- NEVER raw prompt/response/tool-argument/tool-result
    content, file paths, coordinates, feature attributes, or personal data.
    Unrecognized field names are dropped (not silently passed through) so a
    future call site can't accidentally widen what gets logged just by
    passing a new kwarg -- extend _SAFE_EVENT_FIELDS deliberately instead."""
    parts = [event]
    for key, value in fields.items():
        if key not in _SAFE_EVENT_FIELDS:
            continue
        parts.append(f"{key}={value}")
    line = " ".join(parts)
    (log_error if error else log_info)(line, tag=tag)


_MAX_LOGGED_FRAMES = 8


def log_exception_frames(event: str, exc: BaseException | None = None, tag: str = TAG) -> None:
    """Logs where an unexpected exception was raised, to the QGIS Log Messages panel, without what it said.

    Why: the callback and dispatch sites that guard a Qt slot used to print the whole traceback. Inside QGIS that writes to
    stderr, which a person never sees (the Python console must be open at that moment) and which a bug report therefore never
    contains, and it prints the exception MESSAGE, which can carry a layer name, a path or a value, against the metadata-only rule
    above. This logs the exception class and the innermost frames as `file.py:line in function` (base names, no path, no source
    line, no message), so a failure can be located from the log alone. With `exc` omitted the exception being handled is used.
    Never raises: logging a failure must not become a second failure."""
    try:
        if exc is None:
            exc = sys.exc_info()[1]
        if exc is None:
            log_event(event, tag=tag, error=True)
            return
        frames = traceback.extract_tb(exc.__traceback__)[-_MAX_LOGGED_FRAMES:]
        where = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} in {f.name}" for f in reversed(frames))
        log_error(f"{event} error_class={type(exc).__name__} at {where}" if where else f"{event} error_class={type(exc).__name__}", tag=tag)
    except Exception:
        with contextlib.suppress(Exception):
            log_error(event, tag=tag)


def startup_state_fields(read_setting):
    """The on/off state of the settings that silently change behaviour, for one startup log line.

    rc7 smoke test F18: the plan-validation gate was ON in the operator's profile although they believed
    it untouched, which made every export make a wasted first call; nothing said so anywhere. `read_setting`
    is QgsSettings().value-like: (key, default) -> value. Never raises."""
    from ..infrastructure import settings_keys as k

    def flag(key, default):
        try:
            v = read_setting(key, default)
            return "ON" if str(v).lower() in ("true", "1", "yes") else "OFF"
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="flag", error_class=type(_exc).__name__, error=True)
            return "unknown"

    def text(key, default):
        try:
            return str(read_setting(key, default))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="text", error_class=type(_exc).__name__, error=True)
            return "unknown"

    return {
        "plan_validation_gate": flag(k.SETTINGS_PLAN_VALIDATION_GATE_ENABLED, False),
        "egress_gate_mode": text(k.SETTINGS_EGRESS_GATE_MODE, "warn"),
        "persist_chat": flag(k.SETTINGS_PERSIST_CHAT_HISTORY, True),
    }


_DIAGNOSTIC_SETTING = "cartogen_ai/debug_verbose_logging_until"
_diagnostic_state = {"warning_shown": False}   # holder rather than a global (ruff PLW0603)
_DEFAULT_DIAGNOSTIC_DURATION_SECONDS = 3600  # 1 hour


def enable_diagnostic_logging(duration_seconds: int = _DEFAULT_DIAGNOSTIC_DURATION_SECONDS) -> None:
    """Turns on log_diagnostic() output for the next duration_seconds (default
    1 hour), then it automatically expires on its own. Second-review correction,
    2026-09-20: a plain boolean toggle doesn't meet the "explicit, TIME-BOUND
    diagnostic mode" policy -- a developer could flip it on and forget to flip
    it back off, leaving raw-content logging silently active indefinitely.
    Storing an expiry timestamp instead means it can only ever be on for a
    bounded window, no matter what. Call this from QGIS's own Python console
    when actively debugging; there is no Settings UI toggle for it by design."""
    if not QGIS_LOG_AVAILABLE:
        return
    with contextlib.suppress(Exception):
        QgsSettings().setValue(_DIAGNOSTIC_SETTING, time.time() + duration_seconds)


def disable_diagnostic_logging() -> None:
    """Ends diagnostic logging immediately, without waiting for it to expire."""
    if not QGIS_LOG_AVAILABLE:
        return
    with contextlib.suppress(Exception):
        QgsSettings().remove(_DIAGNOSTIC_SETTING)


def _diagnostic_logging_enabled() -> bool:
    """Explicit, local-only, OFF-by-default, TIME-BOUND escape hatch for
    raw-content diagnostic logging. log_event above is always metadata-only;
    this exists only for a developer actively debugging a specific issue on
    their own machine, never on by default and never synced/shared. See
    enable_diagnostic_logging's docstring for why this checks an expiry
    timestamp rather than a persistent boolean."""
    if not QGIS_LOG_AVAILABLE:
        return False
    try:
        expiry = QgsSettings().value(_DIAGNOSTIC_SETTING, 0.0, type=float)
        return bool(expiry) and time.time() < expiry
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_diagnostic_logging_enabled", error_class=type(_exc).__name__, error=True)
        return False


def log_diagnostic(message: str, tag: str = TAG) -> None:
    """Explicit, temporary, local-only, time-bound raw-content diagnostic
    logging. Does nothing unless enable_diagnostic_logging() has been called
    and its window hasn't expired yet (see _diagnostic_logging_enabled's
    docstring) -- silently a no-op otherwise, so it's safe to leave calls to
    this in place without them ever logging anything by default. The first
    time it actually emits in a process, it logs a visible warning that raw
    content is being logged locally, so this is never a silent exception to
    the metadata-only default. Still passes through _redact (via
    log_warning/log_info) as defense-in-depth against known secret shapes,
    even in this explicit debugging mode."""
    if not _diagnostic_logging_enabled():
        return
    if not _diagnostic_state["warning_shown"]:
        log_warning(
            "Verbose diagnostic logging is ON -- raw prompt/response/tool "
            "content may now be logged locally to QgsMessageLog, which can "
            "include sensitive data (coordinates, file paths, personal "
            "information). This window expires automatically; call "
            "disable_diagnostic_logging() to end it immediately instead.",
            tag=tag,
        )
        _diagnostic_state["warning_shown"] = True
    log_info(f"[DIAGNOSTIC] {message}", tag=tag)
