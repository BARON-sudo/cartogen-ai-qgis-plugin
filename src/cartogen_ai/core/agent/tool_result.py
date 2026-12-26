"""One place that says what a tool result is.

A tool may return a dict (most do) or a plain list (get_layers, get_attributes and other read tools). Code that handled results
used to test `isinstance(result, dict)` on its own, and the #138 rewrite of the dispatcher treated every non-dict as a failure:
in the rc15 hand test (2026-10-06) get_layers and get_attributes came back as "Execution failed unexpectedly." Callers now ask
these helpers instead of re-deriving the rule, so a new result shape is a change here, not a hunt through the dispatcher.
Pure: no QGIS, no Qt."""

MISSING_RESULT_ERROR = "Execution failed unexpectedly."


def ensure_result(result):
    """The result unchanged, or the standard error dict when nothing came back (None).

    Only a MISSING result is a failure. Lists, strings and numbers are legitimate results and pass through."""
    return {"error": MISSING_RESULT_ERROR} if result is None else result


def error_of(result):
    """The error text of a failed result, or None. Only a dict carrying an "error" key is a failure."""
    if isinstance(result, dict) and "error" in result:
        return result["error"]
    return None


def is_error(result):
    return isinstance(result, dict) and "error" in result


def status_of(result):
    """The result's own `status` (for example PREVIEW_REQUIRED), or None for anything that has none."""
    return result.get("status") if isinstance(result, dict) else None


def error_class_of(result, default="ToolError"):
    """The error class a failed result names, for metadata-only logging."""
    return result.get("error_class", default) if isinstance(result, dict) else default


# R19 (merged register N15, task list phase 4): the ONE rule for whether a call did what it was asked. Before, each caller had its own: the
# dispatcher counted only an "error" key as a failure, so {"success": False} and a script that applied only part of its changes counted as
# done; the Confirm card said "Confirmed & executed" for anything without "error"; mid-turn compaction (R18) replaced such results with
# "completed successfully". Every caller now asks outcome_of.
PENDING_STATUSES = frozenset({"PREVIEW_REQUIRED", "EGRESS_BLOCKED"})     # the same set as response_guard.NOT_RUN_STATUSES
SUCCEEDED, FAILED, PENDING, PARTIAL = "succeeded", "failed", "pending", "partial"


def outcome_of(result):
    """'failed', 'pending', 'partial' or 'succeeded'. Pure.

    failed: nothing came back, an "error" key, or success False. pending: it did not run yet (waits on a card) or was blocked. partial: it ran
    but only part of its changes were applied. Anything else (a dict, a list, a string, a number) succeeded."""
    if result is None:
        return FAILED
    if not isinstance(result, dict):
        return SUCCEEDED
    if "error" in result or result.get("success") is False:
        return FAILED
    if result.get("status") in PENDING_STATUSES or result.get("requires_confirmation") is True:
        return PENDING
    if result.get("partially_applied"):
        return PARTIAL
    return SUCCEEDED


def succeeded(result):
    return outcome_of(result) == SUCCEEDED


def problem_of(result):
    """The sentence that says why a call did not fully succeed, or None when it did. Pure."""
    outcome = outcome_of(result)
    if outcome == SUCCEEDED:
        return None
    if not isinstance(result, dict):
        return MISSING_RESULT_ERROR
    if outcome == PENDING:
        return "waiting for the person's confirmation (it has not run)" if result.get("status") != "EGRESS_BLOCKED" else "blocked before it ran"
    return result.get("error") or result.get("warning") or ("only part of it was applied" if outcome == PARTIAL else "it reported that it did not succeed")
