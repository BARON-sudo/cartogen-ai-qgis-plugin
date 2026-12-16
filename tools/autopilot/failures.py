"""What went wrong, and what to do about it. Pure: no files, no clock, no network, so every rule is unit-tested.

Every kind here has a matching entry in docs/autopilot_playbook.json (tests/test_autopilot.py checks they stay in step), and that file is what the agent and the owner read.
"""
import random
import re
from dataclasses import dataclass

# Kinds of failure. A string enum keeps them readable in autopilot_state.json.
USAGE_LIMIT = "usage_limit"            # the provider's quota for a period is spent (Codex "usage limit", Gemini RESOURCE_EXHAUSTED / "exhausted your capacity")
RATE_LIMIT = "rate_limit"              # too many requests per minute: wait and retry the same provider
OUTAGE = "outage"                      # 5xx, overloaded (529), network down, DNS, TLS reset
AUTH = "auth"                          # key missing, expired or refused: nothing to retry
REFUSAL = "refusal"                    # the model declined the step or the desktop blocked an action
BAD_REQUEST = "bad_request"            # a 400 that retrying cannot fix (wrong tool type, image too large)
QGIS_CRASH = "qgis_crash"              # QGIS exited or the crash handler is on screen
QGIS_HUNG = "qgis_hung"                # "Not Responding" for longer than the row allows
OFFSCREEN_DIALOG = "offscreen_dialog"  # a window outside the visible screen (a modal dialog the agent cannot click)
NO_RESULT = "no_result"                # the agent stopped without recording a result line
NO_EVIDENCE = "no_evidence"            # a result line but the watcher's evidence never appeared
CONTAMINATED = "contaminated"          # test files changed, a leftover project or setting from an earlier row
AGENT_STUCK = "agent_stuck"            # the same screen and action repeated, or the step budget is spent
TIMEOUT = "timeout"                    # the row ran past its wall-clock budget
UNKNOWN = "unknown"

ALL_KINDS = (USAGE_LIMIT, RATE_LIMIT, OUTAGE, AUTH, REFUSAL, BAD_REQUEST, QGIS_CRASH, QGIS_HUNG, OFFSCREEN_DIALOG, NO_RESULT, NO_EVIDENCE, CONTAMINATED, AGENT_STUCK, TIMEOUT, UNKNOWN)

# Order matters: the first rule that matches wins, so the specific ones come before the generic ones.
_RULES = (
    (USAGE_LIMIT, re.compile(r"usage limit|hit your (?:usage )?limit|quota (?:exceeded|exhausted|will reset)|RESOURCE_EXHAUSTED|exhausted your capacity|credit balance (?:is )?too low|out of credits|monthly (?:spend|usage) limit|billing_limit|"
                             r"you(?:'ve| have) reached your .{0,40}limit|try again (?:at|after|in) \d", re.I)),
    (AUTH, re.compile(r"invalid x-api-key|authentication[_ ]error|unauthori[sz]ed|\b401\b|\b403\b|permission_denied|api key (?:not valid|missing|expired)|not logged in|please (?:log ?in|sign in)", re.I)),
    (RATE_LIMIT, re.compile(r"rate[_ -]?limit|\b429\b|too many requests", re.I)),
    (OUTAGE, re.compile(r"overloaded|\b52[0-9]\b|\b50[0-4]\b|service unavailable|bad gateway|gateway time-?out|connection (?:reset|refused|aborted|error)|timed? ?out|temporary failure in name resolution|"
                        r"getaddrinfo|ssl|network is unreachable|APIConnectionError|ECONNRESET|ETIMEDOUT", re.I)),
    (BAD_REQUEST, re.compile(r"invalid_request_error|\b400\b|does not support tool types|image .{0,30}(?:too large|exceeds)", re.I)),
    (REFUSAL, re.compile(r"stop_reason.{0,5}refusal|\brefusal\b|blocked by the claude app|not allowed to|can't help with that|safety (?:check|classifier)", re.I)),
    (QGIS_CRASH, re.compile(r"qgiscrashhandler|qgis (?:has )?(?:crashed|closed|exited)|access violation|segmentation fault|fatal python error|stack trace.*qgis", re.I)),
    (QGIS_HUNG, re.compile(r"not responding|qgis (?:is )?(?:frozen|hung)", re.I)),
)


def classify(text="", http_status=None, timed_out=False):
    """The failure kind of one CLI or desktop error. An HTTP status decides first (it is exact), then the words. Pure."""
    if timed_out:
        return TIMEOUT
    if http_status is not None:
        if http_status == 429:
            return USAGE_LIMIT if re.search(_RULES[0][1], text or "") else RATE_LIMIT
        if http_status in (401, 403):
            return AUTH
        if http_status == 400:
            return BAD_REQUEST if not re.search(_RULES[0][1], text or "") else USAGE_LIMIT
        if http_status >= 500 or http_status == 408:
            return OUTAGE
    for kind, pattern in _RULES:
        if pattern.search(text or ""):
            return kind
    return UNKNOWN


@dataclass(frozen=True)
class Action:
    """What the runner does for a kind. `retries` counts attempts of the SAME row on the SAME provider before the next step in `then`."""
    name: str                 # retry | wait_retry | failover | restart_qgis | clean_restart | fix_screen | park | skip_row | stop_run
    retries: int
    base_s: float             # first wait before retrying
    cap_s: float              # longest single wait
    then: str                 # what to do when the retries are spent
    restart_qgis: bool = False


POLICY = {
    USAGE_LIMIT: Action("failover", 0, 0, 0, "park"),                      # waiting minutes does not help a quota: switch provider, else park the run until the reset time
    RATE_LIMIT: Action("wait_retry", 6, 5.0, 120.0, "failover"),
    OUTAGE: Action("wait_retry", 6, 10.0, 300.0, "failover"),
    AUTH: Action("stop_run", 0, 0, 0, "stop_run"),                          # a key problem needs the owner once; every other row would fail the same way
    REFUSAL: Action("skip_row", 0, 0, 0, "skip_row"),                       # do not look for a way round (the prompt says the same)
    BAD_REQUEST: Action("stop_run", 0, 0, 0, "stop_run"),                   # a bug in the harness or a wrong model name: stop rather than burn calls
    QGIS_CRASH: Action("restart_qgis", 2, 3.0, 30.0, "skip_row", restart_qgis=True),
    QGIS_HUNG: Action("restart_qgis", 1, 3.0, 30.0, "skip_row", restart_qgis=True),
    OFFSCREEN_DIALOG: Action("fix_screen", 2, 1.0, 5.0, "clean_restart", restart_qgis=False),
    NO_RESULT: Action("clean_restart", 1, 2.0, 10.0, "skip_row", restart_qgis=True),
    NO_EVIDENCE: Action("clean_restart", 1, 2.0, 10.0, "skip_row", restart_qgis=True),
    CONTAMINATED: Action("clean_restart", 1, 1.0, 5.0, "skip_row", restart_qgis=True),
    AGENT_STUCK: Action("clean_restart", 1, 2.0, 10.0, "skip_row", restart_qgis=True),
    TIMEOUT: Action("clean_restart", 1, 2.0, 10.0, "skip_row", restart_qgis=True),
    UNKNOWN: Action("retry", 1, 5.0, 30.0, "skip_row"),
}
# Kinds that say something about the provider, not about the row: they must never be counted as the row failing.
PROVIDER_KINDS = frozenset({USAGE_LIMIT, RATE_LIMIT, OUTAGE, AUTH, BAD_REQUEST})


def backoff_delay(attempt, base_s, cap_s, rng=None, jitter=0.25):
    """Exponential wait with jitter: base * 2**attempt, capped, +-jitter. attempt starts at 0. Pure given `rng`."""
    rng = rng or random
    raw = min(cap_s, base_s * (2 ** max(0, attempt)))
    return max(0.0, raw * (1 + rng.uniform(-jitter, jitter)))


_RETRY_AFTER = re.compile(r"retry[- ]after[\"':= ]+(\d+(?:\.\d+)?)", re.I)
_IN_UNITS = re.compile(r"(?:try again|retry|resets?|available|quota will reset) (?:again )?(?:in|after) (?:(\d+) ?d(?:ays?)?)? ?(?:(\d+) ?h(?:ours?|rs?)?)? ?(?:(\d+) ?m(?:in(?:ute)?s?)?)? ?(?:(\d+) ?s(?:ec(?:ond)?s?)?)?", re.I)
_AT_CLOCK = re.compile(r"(?:try again|resets?|available)(?: again)? (?:at|after) (\d{1,2}):(\d{2})\s*(am|pm)?", re.I)


def parse_wait_seconds(text, now_minutes_of_day=None):
    """How long the provider says to wait, in seconds, or None. Understands 'retry-after: 30', 'try again in 2h 15m' and 'try again at 3:45 PM'
    (the last needs `now_minutes_of_day`, minutes since local midnight; wraps to the next day). Pure."""
    text = text or ""
    m = _RETRY_AFTER.search(text)
    if m:
        return float(m.group(1))
    m = _IN_UNITS.search(text)
    if m and any(m.groups()):
        d, h, mi, s = (int(g) if g else 0 for g in m.groups())
        return float(d * 86400 + h * 3600 + mi * 60 + s)
    m = _AT_CLOCK.search(text)
    if m and now_minutes_of_day is not None:
        hour, minute, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        diff = (hour * 60 + minute - now_minutes_of_day) % (24 * 60)
        return float(diff * 60 or 24 * 3600)
    return None


def decide(kind, attempts_same, providers_left, wait_hint_s=None, max_park_s=6 * 3600):
    """The next step: (step, wait_seconds). `attempts_same` counts earlier tries of this kind for this row on this provider; `providers_left` is how many other healthy providers exist.
    steps: retry | failover | restart_qgis | clean_restart | fix_screen | park | skip_row | stop_run. Pure and deterministic (the jitter is added by the caller via backoff_delay)."""
    action = POLICY.get(kind, POLICY[UNKNOWN])
    if attempts_same < action.retries:
        step = {"wait_retry": "retry"}.get(action.name, action.name)
        return step, backoff_delay(attempts_same, action.base_s, action.cap_s, _NoJitter())
    nxt = action.then
    if nxt == "failover" and providers_left <= 0:
        nxt = "park" if kind in (USAGE_LIMIT, RATE_LIMIT, OUTAGE) else "skip_row"
    if action.name == "failover" and attempts_same >= action.retries and providers_left > 0:
        return "failover", 0.0
    if nxt == "park":
        if wait_hint_s is not None and wait_hint_s > max_park_s:
            return "park", float(wait_hint_s)               # still park, the runner records the reset time and exits so a scheduled task can resume it
        return "park", float(wait_hint_s or max_park_s)
    return nxt, 0.0


class _NoJitter:
    @staticmethod
    def uniform(_a, _b):
        return 0.0
