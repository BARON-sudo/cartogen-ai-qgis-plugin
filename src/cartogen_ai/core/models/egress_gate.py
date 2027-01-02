"""
Cloud-provider egress gate -- the technical half of the DPO determination recorded in SECURITY.md
("DPIA determination and deployment constraints", 2026-09-24).

Scope, design and the decisions still open are in docs/OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md;
read that first. In short: when the selected provider is NOT local, a tool call that touches a
protected layer is blocked (or, in warn mode, allowed with a warning) instead of letting that
layer's data flow into the request to the provider.

What this is, and is not:
- It prevents ACCIDENTS. Its mode lives in QgsSettings on the user's own machine, which that user
  can edit, so it does not stop someone who means to bypass it. Real organizational enforcement
  needs a managed configuration deployed outside this plugin.
- It is OFF by default. Nothing changes for anyone until a mode is chosen in Settings.
- This module is deliberately Qt-free and pure so it is unit-testable without QGIS, matching
  plan_gate.py. The QGIS-backed lookups (a layer's tag, its lineage) are passed in by the caller.

Routes covered: tool calls (the pre-dispatch check) and file attachments (attachment_decision()).
The scope doc's other routes turned out, on inspection, to need no separate gate: the prompt refiner
sends only the user's own typed text; cross-turn history stores only the user message and the
assistant's final prose, never tool results; and every registered tool that reads feature values names
its layer in its arguments (tests/test_egress_gate_coverage.py keeps that true). What is NOT covered:
the model repeating in its prose what it saw earlier, and text the user types or pastes.
"""

import ipaddress
import re
from urllib.parse import urlparse
from ..logger import log_event

MODE_OFF = "off"
MODE_WARN = "warn"
MODE_ENFORCE = "enforce"
MODES = (MODE_OFF, MODE_WARN, MODE_ENFORCE)

# Levels that are protected regardless of mode strictness (see models/sensitivity.py).
PROTECTED_LEVELS = frozenset({"RESTRICTED", "SENSITIVE"})
# Levels an owner has explicitly declared safe to leave the machine.
OPEN_LEVELS = frozenset({"PUBLIC", "INTERNAL"})

# Tools whose arguments name a layer but which never read its data into their result: tagging a
# layer must work on a cloud provider (otherwise a layer could never be classified while on one),
# and the sensitivity tools return only the level/reason. Kept deliberately minimal -- each entry is
# a claim about what the tool returns, so an over-cautious list costs some friction while an
# over-generous one silently opens a route for data to leave.
EXEMPT_TOOLS = frozenset({"set_layer_sensitivity", "get_layer_sensitivity"})

# execute_pyqgis_script names layers as string literals inside the script, not as arguments, so
# the argument scan cannot see which it reads. The conservative rule is to treat every layer in
# the project as touched.
#
# GitHub #149 (audit F13): run_monitoring_workflow is the same case. It takes only the NAME of a stored preset; the steps (and the
# layers they read) are looked up inside the tool and called straight from the tool registry, so neither the argument scan nor
# the per-call gate ever sees them. Until each nested step goes through the gate it is treated as touching the whole project.
#
# schedule_recurring_workflow is the same case one step removed: each tick runs the stored steps and posts a change summary into
# the chat, and the chat history goes to the model on the next turn, so scheduling a preset over a protected layer is an egress
# decision at the moment it is scheduled, not only when a tick happens to run.
WORKFLOW_TOOLS = frozenset({"run_monitoring_workflow", "schedule_recurring_workflow"})
WHOLE_PROJECT_TOOLS = frozenset({"execute_pyqgis_script"}) | WORKFLOW_TOOLS

# inspect_canvas_visually sends a PICTURE of the map to the model (PLAN-032), so what it exposes is whatever layer is visible, not what its
# arguments name. The caller passes the visible layer names; when it cannot, the whole project is treated as touched (the safe direction).
VISIBLE_LAYER_TOOLS = frozenset({"inspect_canvas_visually"})

# execute_read_only_sql names its layers INSIDE the query text ("SELECT * FROM \"restricted\""), where the exact-string scan
# cannot see them (#149). Layer names found in the query are the touched layers; a query that names none and has no database
# connection runs against the project, so it counts as touching all of it.
SQL_TOOLS = frozenset({"execute_read_only_sql"})

# create_virtual_layer (package C) is the same case: its layers are named inside the SQL text ("SELECT ... FROM \"restricted\""), so the
# exact-string scan saw none of them. Found by the 2026-10-16 integration audit: a virtual layer built over a RESTRICTED layer was neither
# gated nor tagged with that layer as its source, so the derived layer looked open. Unlike execute_read_only_sql it can only read project
# layers, so a query that names none touches none (no "whole project" fallback). {tool: name of the SQL argument}
PROJECT_SQL_TOOLS = {"create_virtual_layer": "sql"}

_MAX_LINEAGE_DEPTH = 8
_MAX_ARG_DEPTH = 6


def is_local_endpoint(url) -> bool:
    """True only when the endpoint is on this machine or a private network: `localhost`, or an IP
    literal that is loopback, private (RFC 1918 / ULA) or link-local.

    Deliberately conservative and does NO DNS lookup. A hostname other than `localhost` is treated
    as non-local, because resolving it here would be slow, spoofable, and could change between the
    check and the request; a LAN-hosted server should be addressed by its IP. Malformed input, an
    empty URL and anything unrecognised are non-local -- the safe direction for a privacy gate.
    `http://localhost@evil.example/` and `http://127.0.0.1.evil.example/` are both non-local
    (urllib takes the real host after the `@`; the second is a hostname, not an IP literal).
    Reserved non-routable ranges that Python's `ipaddress` calls private (documentation ranges and
    the like) count as local; they cannot reach a public server."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        host = urlparse(url if "://" in url else "//" + url).hostname
    except ValueError:
        return False
    if not host:
        return False
    host = host.strip("[]").lower()
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local)


def is_protected(level, strict: bool) -> bool:
    """RESTRICTED/SENSITIVE are always protected. An UNTAGGED layer (level None) is protected only
    in strict (fail-closed) mode. PUBLIC/INTERNAL are explicit owner declarations and never are."""
    if level in PROTECTED_LEVELS:
        return True
    if level is None:
        return bool(strict)
    return False


_PROTECTION_ORDER = ("SENSITIVE", "RESTRICTED", None, "INTERNAL", "PUBLIC")


def most_protective_level(levels):
    """The most protective of several levels. Two loaded layers can share a name (GitHub #150: duplicate names must not open a
    protected output), and the gate looks layers up by name, so it must judge the name by its strictest layer, not the first one
    QGIS happens to list. Order: SENSITIVE, RESTRICTED, untagged, INTERNAL, PUBLIC. An empty input is untagged."""
    levels = list(levels)
    if not levels:
        return None
    return min(levels, key=lambda lv: _PROTECTION_ORDER.index(lv) if lv in _PROTECTION_ORDER else 2)


def is_loosening(current_level, new_level, strict: bool) -> bool:
    """True when re-tagging a layer from `current_level` to `new_level` would move it from
    protected to open. Such a change must not be something the model can do to itself: if it could,
    it could simply tag a sensitive layer PUBLIC and unblock the very call the gate just stopped."""
    return is_protected(current_level, strict) and new_level in OPEN_LEVELS


def collect_layer_names(value, known_names, _depth=0):
    """Every string in `value` (recursing through dicts and lists) that is exactly the name of a
    loaded layer. Matching on the *value* rather than on parameter names means this does not depend
    on each tool naming its layer parameter the same way, and it sees layer names nested inside a
    Processing `params` dict."""
    found = set()
    if _depth > _MAX_ARG_DEPTH:
        return found
    if isinstance(value, str):
        if value in known_names:
            found.add(value)
    elif isinstance(value, dict):
        for v in value.values():
            found |= collect_layer_names(v, known_names, _depth + 1)
    elif isinstance(value, (list, tuple, set)):
        for v in value:
            found |= collect_layer_names(v, known_names, _depth + 1)
    return found


_SQL_TOKEN = re.compile(r"\"([^\"]+)\"|'([^']+)'|`([^`]+)`|\[([^\]]+)\]|([A-Za-z_][\w$]*)")


def sql_layer_names(sql, known_names):
    """Loaded layers whose names appear in a SQL query, as quoted or bare identifiers (case-insensitive). Over-matches on
    purpose (a string literal equal to a layer name counts): for a privacy gate a false match costs a prompt, a miss leaks. Pure."""
    if not isinstance(sql, str) or not sql:
        return set()
    by_lower = {}
    for name in known_names:
        by_lower.setdefault(str(name).lower(), []).append(name)
    found = set()
    for m in _SQL_TOKEN.finditer(sql):
        token = next((g for g in m.groups() if g), None)
        if token is not None:
            found.update(by_lower.get(token.lower(), ()))
    return found


def argument_layer_names(tool_name, arguments, known_names):
    """(layer names a call touches, whether they could not be determined). The one rule the gate and the lineage tagger share, so
    both see list-valued and nested arguments and the layers named inside SQL. Pure."""
    names = collect_layer_names(arguments, known_names)
    if tool_name in SQL_TOOLS:
        args = arguments if isinstance(arguments, dict) else {}
        names |= sql_layer_names(args.get("sql_query"), known_names)
        if not args.get("connection_name") and not names:
            return set(known_names), True
    sql_argument = PROJECT_SQL_TOOLS.get(tool_name)
    if sql_argument and isinstance(arguments, dict):
        names |= sql_layer_names(arguments.get(sql_argument), known_names)
    return names, False


def protection_chain(name, get_level, get_sources, strict, seen=None, depth=0):
    """(path, level, why) for a protected `name`, else None. `path` runs from `name` down to the layer whose own tag protects it
    (just [name] when its own tag does), `level` is that tag (None only for the strict-mode 'untagged' case) and `why` its short reason.

    An explicit PUBLIC/INTERNAL tag on the layer itself wins outright -- that is how an anonymized/aggregated output is declared
    releasable even though it was derived from a protected source. Lineage only matters for a layer with no tag of its own (non-strict
    mode; in strict mode an untagged layer is protected without needing to look at its ancestors). PLAN-016 item 2: the export gate uses
    this same function (agent/protection.py), so the cloud gate and the export gate cannot disagree about what a derived layer is."""
    seen = set() if seen is None else seen
    level = get_level(name)
    if level in OPEN_LEVELS:
        return None
    if is_protected(level, strict):
        return [name], level, ("tagged " + level if level else "untagged (strict mode)")
    if depth >= _MAX_LINEAGE_DEPTH or name in seen:
        return None
    seen.add(name)
    for source in get_sources(name) or []:
        found = protection_chain(source, get_level, get_sources, strict, seen, depth + 1)
        if found:
            return [name, *found[0]], found[1], found[2]
    return None


def reason_from_chain(path, why):
    """'derived from 'a' (derived from 'b' (tagged SENSITIVE))' for a path [name, a, b] and the tag's `why`. Pure."""
    reason = why
    for i in range(len(path) - 2, -1, -1):
        reason = f"derived from '{path[i + 1]}' ({reason})"
    return reason


def _protection_reason(name, get_level, get_sources, strict, seen, depth):
    """Why `name` is protected, or None if it is not (the text the cloud gate shows)."""
    found = protection_chain(name, get_level, get_sources, strict, seen, depth)
    return reason_from_chain(found[0], found[2]) if found else None


def find_protected(names, get_level, get_sources, strict):
    """{layer_name: reason} for every name in `names` that is protected."""
    protected = {}
    for name in sorted(names):
        reason = _protection_reason(name, get_level, get_sources, strict, set(), 0)
        if reason:
            protected[name] = reason
    return protected


def touched_layer_names(tool_name, arguments, project_layer_names, visible_layer_names=None):
    """The project layers a call reads: every layer for a whole-project tool, the visible ones for a picture of the map, else the ones its
    arguments name (inside SQL too). Pure."""
    known = set(project_layer_names)
    if tool_name in WHOLE_PROJECT_TOOLS:
        return known
    if tool_name in VISIBLE_LAYER_TOOLS:
        return known if visible_layer_names is None else (known & set(visible_layer_names)) | argument_layer_names(tool_name, arguments, known)[0]
    return argument_layer_names(tool_name, arguments, known)[0]


def untagged_layer_names(*, mode, provider_is_local, strict, tool_name, arguments, project_layer_names, get_level, get_sources,
                         visible_layer_names=None):
    """Owner decision 2026-12-26 (register R29, phase 6b): "warn the user and ask the confirmation of the user". The layers a call reads that have
    no sensitivity tag of their own and no protected source, when their data would go to a cloud provider. agent_orchestrator asks the person on
    a confirm card before the first call that sends such a layer, and does not ask again about that layer in the same conversation. Empty when
    the gate is Off, the provider is local, or strict mode already protects untagged layers (it blocks them). A layer tagged PUBLIC or INTERNAL is
    a declaration and is not asked about. Pure."""
    if mode not in (MODE_WARN, MODE_ENFORCE) or provider_is_local or strict or tool_name in EXEMPT_TOOLS:
        return []
    touched = touched_layer_names(tool_name, arguments, project_layer_names, visible_layer_names)
    return sorted(name for name in touched
                  if get_level(name) is None and not _protection_reason(name, get_level, get_sources, strict, set(), 0))


def evaluate(*, mode, provider_is_local, tool_name, arguments, project_layer_names,
             get_level, get_sources, strict, visible_layer_names=None):
    """The decision for one tool call. Returns None when the call may proceed untouched, else
    {"action": "block" | "warn", "layers": {name: reason}, "result": <dict to hand the model>}."""
    if mode not in (MODE_WARN, MODE_ENFORCE) or provider_is_local or tool_name in EXEMPT_TOOLS:
        return None
    touched = touched_layer_names(tool_name, arguments, project_layer_names, visible_layer_names)
    protected = find_protected(touched, get_level, get_sources, strict)
    if not protected:
        return None
    action = "block" if mode == MODE_ENFORCE else "warn"
    return {
        "action": action,
        "layers": protected,
        "result": _block_result(tool_name, protected) if action == "block" else None,
        "warning": _warning_text(tool_name, protected),
    }


def evaluate_attachment(*, mode, provider_is_local, strict, file_name):
    """The decision for sending an attached file's content to the provider.

    A file has no sensitivity tag, so it is treated exactly like an UNTAGGED layer: protected only in
    strict (fail-closed) mode. Outside strict mode an attachment is not gated -- consistent with how
    an untagged layer is treated, and stated as a gap in SECURITY.md rather than guessed at by
    inspecting the file's content (see the scope doc's G4 for why content detection was rejected).
    Returns None (send it) or {"action": "block" | "warn", "message": str}."""
    if mode not in (MODE_WARN, MODE_ENFORCE) or provider_is_local:
        return None
    if not is_protected(None, strict):
        return None
    if mode == MODE_ENFORCE:
        return {"action": "block", "message": (
            f"**Not sent: {file_name}.** Strict cloud data protection is on, so an attached file -- which has "
            "no sensitivity tag -- is treated as protected and can't be sent to a cloud AI "
            "provider. Switch to a local provider (e.g. Ollama) to analyze it, or turn off strict "
            "mode in Settings if this file is safe to share.")}
    return {"action": "warn", "message": (
        "**Note:** strict cloud data protection is on and a cloud AI provider is selected, so "
        f"{file_name} is being sent to it with no sensitivity check -- attached files carry no tag.")}


def attachment_decision(client, file_name):
    """evaluate_attachment() with the mode, strictness and the client's endpoint read in. Never
    raises. If something unexpected fails in enforce mode it blocks, matching the tool-call path."""
    mode = read_mode()
    if mode == MODE_OFF:
        return None
    try:
        return evaluate_attachment(
            mode=mode,
            provider_is_local=is_local_endpoint(getattr(client, "base_url", None)),
            strict=read_strict(),
            file_name=file_name,
        )
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="attachment_decision", error_class=type(_exc).__name__, error=True)
        if mode == MODE_ENFORCE:
            return {"action": "block", "message": (
                f"**Not sent: {file_name}.** The data-protection check could not be completed, and this "
                "deployment blocks rather than guesses.")}
        return None


def result_warning(egress, result):
    """True when a Warn-mode decision should be attached to a tool's result. A call that failed or was refused (success False, or an error)
    returned only its error to the model, so nothing of the layer went out: the reply must not say that its data "may have been sent"
    (1.20.1 test run, row C48 step 6: a refused script was named as having sent a SENSITIVE layer). Pure."""
    if not (isinstance(egress, dict) and egress.get("action") == "warn" and egress.get("warning")):
        return False
    if not isinstance(result, dict):
        return True                     # a plain-text result went to the model as it is
    return not (result.get("success") is False or result.get("error"))


def note_warning(egress, result, turn_warnings):
    """After a tool call in Warn mode: the model's note on the result (egress_warning) and the person's note for the reply (appended to
    `turn_warnings`), only when result_warning says the call's data went out. Before the 1.20.1 test run the person's note was added before
    the call ran, so a refused call was named too."""
    if result_warning(egress, result):
        turn_warnings.append(egress["warning"])
        if isinstance(result, dict):
            result["egress_warning"] = egress["warning"]


def _layer_list(protected):
    return "; ".join(f"'{n}' ({r})" for n, r in protected.items())


def _warning_text(tool_name, protected):
    return (
        f"'{tool_name}' involved protected data ({_layer_list(protected)}) while a non-local AI provider is selected, so that "
        "data may have been sent to it."
    )


def _invalid_setting_note():
    """A sentence for a block caused by a protection setting that is not a known mode (R29), else "". Haiku run 2026-12-28, C49A: with the
    value "blok" the call was blocked, as it should be, but the reply did not say why a Warn-mode user was suddenly blocked."""
    from ...infrastructure.settings_keys import SETTINGS_EGRESS_GATE_MODE
    try:
        import qgis.core  # noqa: F401
    except ImportError:
        return ""
    value = _read_setting(SETTINGS_EGRESS_GATE_MODE, MODE_WARN, on_unreadable=MODE_ENFORCE)
    if value in MODES:
        return ""
    return (" The Cloud data protection setting holds a value Cartogen does not recognise, so it blocks as the safest choice; tell the user "
            "to choose Warn only, Block or Off under Cloud data protection in Settings.")


def _block_result(tool_name, protected):
    return {
        "status": "EGRESS_BLOCKED",
        "requires_local_provider": True,
        "tool_name": tool_name,
        "layers": sorted(protected),
        "message": (
            f"Blocked before running: '{tool_name}' would send protected data ({_layer_list(protected)}) to a cloud AI provider, "
            "and this deployment restricts that to local inference. Do not retry this call with "
            "different arguments to get around this. Tell the user plainly that it needs a local "
            "provider (e.g. Ollama), or that the analysis should use only layers marked PUBLIC or "
            "INTERNAL (for example an aggregated or anonymized derivative they have released)." + _invalid_setting_note()
        ),
    }


def untagged_decision(tool_name, names):
    """The block decision for a call that would send untagged layers (`names`) to a cloud provider before the person has confirmed them. It goes
    through preview_required like any overridable block, so only the card's button can let it through. Pure."""
    layers = dict.fromkeys(names, "no sensitivity tag")
    return {"action": "block", "layers": layers, "untagged": True, "result": _block_result(tool_name, layers),
            "warning": _warning_text(tool_name, layers)}


def preview_required(tool_name, arguments, decision, downloads=False):
    """Wraps a normal block decision (one with known `layers` -- not a check-failure block,
    see below) as a PREVIEW_REQUIRED response, so agent_orchestrator.py's `_real_execute_tool`
    can hand it to the EXISTING destructive-action confirm/cancel machinery
    (task_manager.set_task_preview, chat_tab_widget.py's _resolve_pending_confirmation, the
    Activity tab's Confirm button) instead of a new UI.

    This is IMPLEMENTATION_TRACKER.md §1.4 decision 2 (override policy), answered 2026-09-28:
    yes, a blocked call can be overridden -- but ONLY via that existing Confirm-button path,
    the same trust boundary SECURITY.md §5 already documents for `confirmed=True` (a UI click,
    never something the model can inject into its own tool-call arguments). No new free-text
    justification field was added: the deliberate confirm click on a card that names exactly
    which layers are involved already IS the audit record, matching how `remove_layer`/
    `field_calculator` confirmations work today (neither requires a note either). A malformed
    egress-gate CHECK FAILURE (`check_failed_decision` below, empty `layers`) is deliberately
    NOT wrapped this way -- there is nothing concrete to show the user to confirm, so that case
    stays a hard, non-overridable block."""
    layers = decision.get("layers") or {}
    # PLAN-055 gap A: the Apply button runs a confirmed call on the UI thread, so a download tool freezes QGIS for as long as the download takes. The
    # owner chose to say so on the card rather than move Apply to a worker. `downloads` is passed by the caller (this module may not import the agent).
    download_note = (" This tool downloads data: after you confirm, QGIS may pause until the download finishes (it can take a while for a large area)."
                     if downloads else "")
    if decision.get("untagged"):
        rationale = (
            f"'{tool_name}' would send layers with no sensitivity tag ({', '.join(repr(n) for n in sorted(layers))}) to the currently-selected "
            "cloud AI provider. Confirm only if this data may leave this computer. You won't be asked again about these layers in this "
            "conversation. To stop this question for a layer, give it a tag with the Sensitivity button: PUBLIC or INTERNAL to allow it, "
            "RESTRICTED or SENSITIVE to protect it." + download_note)
        return {"status": "PREVIEW_REQUIRED", "rationale": rationale, "code_snippet": "", "is_destructive": True, "egress_override": True,
                "arguments": dict(arguments)}
    return {
        "status": "PREVIEW_REQUIRED",
        "rationale": (
            f"'{tool_name}' would send protected data ({_layer_list(layers)}) to the currently-selected cloud AI provider, "
            "which this deployment's cloud data protection setting blocks by default. "
            "Confirming overrides that block for this one call only -- do this only if you "
            "(the user) have decided this specific data may leave this machine. Switching to a "
            "local provider (e.g. Ollama) in Settings avoids needing to override anything. "
            "Separately from this call: the names, field names, field types, CRS and feature counts of every layer in the project "
            "are always visible to the cloud model, whatever you decide here (rc40 hand test, #93)." + _invalid_setting_note() + download_note
        ),
        "code_snippet": "",
        "is_destructive": True,
        "egress_override": True,        # only the card button may approve this (never a typed word)
        "arguments": dict(arguments),
    }


def check_failed_decision(tool_name):
    """The decision used when the gate's own machinery raised in enforce mode: block, and say why."""
    return {
        "action": "block",
        "layers": {},
        "result": {
            "status": "EGRESS_BLOCKED",
            "requires_local_provider": True,
            "tool_name": tool_name,
            "layers": [],
            "message": (
                f"'{tool_name}' was blocked because the data-protection check could not be completed, and "
                "this deployment blocks rather than guesses. Tell the user; a local provider "
                "(e.g. Ollama) is not subject to this check."
            ),
        },
        "warning": None,
    }


def _read_setting(key, default, type_=None, on_unreadable=None):
    """`default` when QGIS is not there or the setting is unset. When QGIS IS there but the read itself raises, the answer is unknown, not "unset": with
    `on_unreadable` given it returns that (the protective value) and logs the error class (DEF-8, owner decision 2026-11-22: fail closed)."""
    try:
        from qgis.core import QgsSettings
    except ImportError:
        return default
    try:
        s = QgsSettings()
        return s.value(key, default, type=type_) if type_ else s.value(key, default)
    except Exception as exc:
        if on_unreadable is None:
            return default
        from ..logger import log_event
        log_event("egress_setting_unreadable", setting=str(key).rsplit("/", 1)[-1], error_class=type(exc).__name__, error=True)
        return on_unreadable


def read_mode() -> str:
    """The configured mode: WARN if unset inside QGIS (a fresh profile; owner decision 2026-12-19 after the external audit of 1.20.0, which found
    "Off" the default), ENFORCE if QGIS cannot read its settings or holds a value that is not a mode (blocks rather than guesses; R29), OFF when
    QGIS is not there.
    Warn only speaks up when a layer tagged RESTRICTED or SENSITIVE is about to go to a cloud provider; untagged layers behave as before. A profile that
    saved "Off" in Settings keeps it. Not seen on a real QGIS failure; offline test only."""
    from ...infrastructure.settings_keys import SETTINGS_EGRESS_GATE_MODE
    try:
        import qgis.core  # noqa: F401
        unset_default = MODE_WARN
    except ImportError:
        unset_default = MODE_OFF
    value = _read_setting(SETTINGS_EGRESS_GATE_MODE, unset_default, on_unreadable=MODE_ENFORCE)
    if value in MODES:
        return value
    # R29 (task list phase 5, register A08): a stored value that is not a known mode (a typo in a deployed profile, a value from a newer build)
    # read as Off, the loosest mode. Inside QGIS it now reads as Block, like an unreadable setting; outside QGIS there is nothing to protect.
    if unset_default == MODE_OFF:
        return MODE_OFF
    from ..logger import log_event
    log_event("egress_setting_invalid", status="enforce")
    return MODE_ENFORCE


def read_strict() -> bool:
    """Strict mode as configured; ON when QGIS cannot read its settings, so an unreadable setting never loosens the gate."""
    from ...infrastructure.settings_keys import SETTINGS_EGRESS_GATE_STRICT
    return bool(_read_setting(SETTINGS_EGRESS_GATE_STRICT, False, bool, on_unreadable=True))
