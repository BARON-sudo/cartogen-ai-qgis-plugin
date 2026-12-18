"""
Centralized Logging Infrastructure for Cartogen AI.

Routes diagnostic, warning, and error messages to QgsMessageLog when running inside QGIS,
falling back gracefully to standard Python logging / sys.stderr in headless or test environments.
"""

import collections
import contextlib
import re
import sys
import time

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
    # log_exception: where in the plugin's code an exception was raised (file name, line number, function name). Never the message.
    "site",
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


def exception_site(exc):
    """`file.py:123 in function` for the innermost frame of `exc`'s traceback, or "" when it has none. Names code, never data: an
    exception's own text can hold a prompt, a path or a coordinate, its frame location cannot."""
    tb = getattr(exc, "__traceback__", None)
    if tb is None:
        return ""
    while tb.tb_next is not None:
        tb = tb.tb_next
    code = tb.tb_frame.f_code
    return f"{code.co_filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{tb.tb_lineno} in {code.co_name}"


def log_exception(event: str, exc: BaseException, tag: str = TAG) -> None:
    """The structured replacement for `traceback.print_exc()`: logs the exception CLASS and the code site, nothing else.

    External audit of 1.20.0 (2026-12-18): five call sites printed the full traceback to stderr, bypassing this module's metadata-only
    rule. A traceback prints the exception message, and a message can quote model output, a file path or a feature attribute (the same
    reason core/logger.py never logs tool results). The class plus `exception_site` is what a developer needs to find the line."""
    log_event(event, tag=tag, error=True, error_class=type(exc).__name__, site=exception_site(exc))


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
        "egress_gate_mode": text(k.SETTINGS_EGRESS_GATE_MODE, "off"),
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
