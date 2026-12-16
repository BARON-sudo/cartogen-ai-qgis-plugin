"""Smart router over several CLI backends in one chat (PLAN-088).

A `RouterProvider` has the same `complete()` as every other provider, so the orchestrator, tool loop, previews and egress gate do not know
it is there. Each model call picks one backend, and on a limit, sign-in, timeout or crash it moves to the next one, so one account hitting
its cap does not end the chat. The canonical message list stays the orchestrator's; every backend gets the same OpenAI-shaped history, so
switching backend mid-chat changes who answers and nothing else. A backend is never asked for half a call: a failed call is repeated whole.

How a call picks (mode "smart", the default):
  * Mid tool loop (the last message is a tool result) the backend that made the previous call goes first when healthy: its own reasoning
    and the tool results it asked for stay with one model.
  * A complex request (model_selector.classify_complexity) goes by priority, so quality never depends on a speed measurement. Backends with
    the same priority (two accounts of one CLI) share load: fewest calls in flight first, then lowest measured latency.
  * A simple request goes to the backend measured fastest, with a margin so two close backends do not flip every turn. A backend with no
    measurement yet is tried first once, to get one.
  * A backend in cool-down is skipped unless every backend is.
Mode "priority" ignores speed and load and takes the configured order.

Status: UNVERIFIED against real signed-in CLIs, like cli_bridge.py. The routing and failover logic is pure and unit-tested with fake
backends. Whether two accounts of one CLI really stay separate through CLAUDE_CONFIG_DIR / CODEX_HOME was not run (no login in CI).
"""
import contextlib
import re
import threading
import time

from ...core import cancel_signal
from ...core.logger import log_event
from ...core.model_selector import classify_complexity
from .base import BaseAiProvider

# Cool-down seconds by failure kind. A quota usually clears slowly; a timeout is often one slow prompt, so it is short.
COOLDOWN_SECONDS = {"quota": 300, "auth": 900, "missing": 3600, "timeout": 60, "other": 30}
LATENCY_ALPHA = 0.3        # weight of the newest measurement in the running average
SPEED_MARGIN = 0.85        # a challenger must be this fraction of the current best latency to take a simple request from it

_PATTERNS = (
    ("cancelled", re.compile(r"cancel", re.I)),
    ("missing", re.compile(r"not found\.? install|could not start the cli|check the executable path", re.I)),
    ("quota", re.compile(r"rate.?limit|usage limit|quota|too many requests|\b429\b|limit reached|try again (in|later)|capacity|overloaded|\b529\b", re.I)),
    ("auth", re.compile(r"signed in|sign in|log ?in|unauthori[sz]ed|authentication|\b401\b|\b403\b|not logged", re.I)),
    ("timeout", re.compile(r"timed out|timeout|time limit", re.I)),
)


def classify_error(text):
    """"quota", "auth", "missing", "timeout", "cancelled" or "other" for a backend's error text. Pure."""
    for kind, pattern in _PATTERNS:
        if pattern.search(text or ""):
            return kind
    return "other"


class Backend:
    """One routed backend: a client plus its health and speed record. Shared across chat turns so a cool-down outlives one call."""

    def __init__(self, name, client, priority):
        self.name = name
        self.client = client
        self.priority = priority
        self.latency = None              # running average of seconds per successful call
        self.cooldown_until = 0.0
        self.in_flight = 0
        self.failures = 0

    def healthy(self, now):
        return now >= self.cooldown_until


def _last_user_text(messages):
    for m in reversed(messages or []):
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                return " ".join(str(p.get("text", "")) for p in c if isinstance(p, dict))
            return str(c or "")
    return ""


def _is_tool_continuation(messages):
    return bool(messages) and isinstance(messages[-1], dict) and messages[-1].get("role") == "tool"


class RouterProvider(BaseAiProvider):
    def __init__(self, backends, mode="smart", clock=time.monotonic, status_callback=None):
        if not backends:
            raise ValueError("RouterProvider needs at least one backend.")
        self.backends = list(backends)
        self.mode = mode if mode in ("smart", "priority") else "smart"
        self._clock = clock
        self._status_callback = status_callback
        self._last_used = None
        self._lock = threading.Lock()
        self.model = None   # the orchestrator may assign one; each backend keeps its own model, so this is ignored

    def set_status_callback(self, callback):
        self._status_callback = callback
        for b in self.backends:
            with contextlib.suppress(Exception):
                b.client.set_status_callback(callback)

    def _emit_status(self, text):
        if self._status_callback:
            with contextlib.suppress(Exception):
                self._status_callback(text)

    # ---- choosing ---------------------------------------------------------------------------------------------------------------
    def order(self, messages):
        """Backends in the order to try them for this call. Pure given the clock and the records."""
        now = self._clock()
        with self._lock:
            by_priority = sorted(self.backends, key=lambda b: (b.priority, self.backends.index(b)))
            healthy = [b for b in by_priority if b.healthy(now)]
            cooling = sorted((b for b in by_priority if not b.healthy(now)), key=lambda b: b.cooldown_until)
            if not healthy:
                return cooling          # everything is cooling: try the one that recovers first, rather than refuse outright
            ranked = healthy
            if self.mode == "smart":
                if classify_complexity(_last_user_text(messages)) == "complex":
                    ranked = sorted(healthy, key=lambda b: (b.priority, b.in_flight, b.latency if b.latency is not None else 0.0))
                else:
                    ranked = self._fastest_first(healthy)
            if _is_tool_continuation(messages) and self._last_used in ranked:
                ranked = [self._last_used] + [b for b in ranked if b is not self._last_used]
            return ranked + cooling

    @staticmethod
    def _fastest_first(healthy):
        unmeasured = [b for b in healthy if b.latency is None]
        if unmeasured:
            return unmeasured + [b for b in healthy if b.latency is not None]
        ranked = sorted(healthy, key=lambda b: (b.latency, b.priority))
        # Hysteresis: the best-priority backend keeps simple requests unless a rival is clearly faster.
        top = healthy[0]
        if ranked[0] is not top and ranked[0].latency > top.latency * SPEED_MARGIN:
            ranked.remove(top)
            ranked.insert(0, top)
        return ranked

    # ---- calling ----------------------------------------------------------------------------------------------------------------
    def complete(self, messages, tools=None, max_tokens=None):
        errors = []
        for backend in self.order(messages):
            with self._lock:
                backend.in_flight += 1
            started = self._clock()
            try:
                result = backend.client.complete(messages, tools=tools, max_tokens=max_tokens)
            except Exception as e:  # a client should return {"error"}; a crash is still a reason to try the next one
                result = {"error": f"{backend.name} failed ({type(e).__name__})."}
            finally:
                with self._lock:
                    backend.in_flight -= 1
            elapsed = self._clock() - started
            error = result.get("error") if isinstance(result, dict) else "no result"
            if not error:
                with self._lock:
                    backend.latency = elapsed if backend.latency is None else LATENCY_ALPHA * elapsed + (1 - LATENCY_ALPHA) * backend.latency
                    backend.failures = 0
                    self._last_used = backend
                if len(self.backends) > 1:
                    self._emit_status(f"Answered by {backend.name}")
                result["routed_via"] = backend.name
                log_event("router_call", provider="router_cli", status="ok", backend=backend.name, duration_ms=int(elapsed * 1000))
                return result
            kind = classify_error(error)
            if kind == "cancelled" or cancel_signal.is_cancelled():
                return result            # the user pressed Stop: not a backend fault, and no reason to try another
            with self._lock:
                backend.failures += 1
                backend.cooldown_until = self._clock() + COOLDOWN_SECONDS[kind]
            log_event("router_failover", provider="router_cli", status="retry", backend=backend.name, error_class=kind, error=True)
            errors.append(f"{backend.name}: {error}")
            self._emit_status(f"{backend.name} unavailable ({kind}); trying the next backend")
        return {"error": "No backend could answer. " + " | ".join(errors)[:600]}


def parse_backend_spec(text):
    """`claude_cli; claude_cli@~/.claude-b; codex_cli` -> (mode, [(provider, profile_dir_or_None), ...]) in priority order.
    An entry is `provider` or `provider@folder` (a second account's login folder). A leading `mode=priority` entry fixes the order and
    turns speed and load balancing off. Unknown providers are dropped. Pure."""
    mode, entries = "smart", []
    for raw in (text or "").replace("\n", ";").split(";"):
        part = raw.strip()
        if not part:
            continue
        if part.lower().startswith("mode="):
            mode = part.split("=", 1)[1].strip().lower()
            continue
        provider, _, folder = part.partition("@")
        provider = provider.strip()
        if provider in ("claude_cli", "codex_cli", "agy_cli"):
            entries.append((provider, folder.strip() or None))
    return (mode if mode in ("smart", "priority") else "smart"), entries


def build_router(spec_text, make_client):
    """Builds a RouterProvider from a spec string. `make_client(provider, profile_dir)` returns one backend's client (the orchestrator
    supplies it so models and program paths come from the usual settings). Two entries of one provider get names like `claude_cli #2`."""
    mode, entries = parse_backend_spec(spec_text)
    seen, prio, backends = {}, {}, []
    for rank, (provider, folder) in enumerate(entries, start=1):
        seen[provider] = seen.get(provider, 0) + 1
        name = provider if seen[provider] == 1 else f"{provider} #{seen[provider]}"
        # Two accounts of one CLI share a priority so they share load; a different CLI gets the next priority by list position.
        backends.append(Backend(name, make_client(provider, folder), prio.setdefault(provider, rank)))
    return RouterProvider(backends, mode=mode)



class EmptyRouterClient(BaseAiProvider):
    """Stands in when the backend list is empty or names no known CLI, so the chat says what to fix instead of failing at startup."""
    model = None

    def complete(self, messages, tools=None, max_tokens=None):
        return {"error": "The multi-CLI router has no backends. In Settings, list them in the backends field, e.g. `claude_cli; codex_cli`."}
