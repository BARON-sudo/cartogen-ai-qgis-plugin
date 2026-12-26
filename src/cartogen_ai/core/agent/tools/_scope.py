"""R12 (merged register N10, task list phase 3): say which features a count, a statistic or an export covered.

What broke: a layer filter (QGIS's "Filter..." / a subset string, also set by run_query) quietly limits every count, statistic and export to
the filtered features, and a selection quietly limited an export with no instruction, while the reply read as if it covered the whole layer.
Now the result says so, with the unfiltered total, and an export with no instruction writes every feature the layer shows.

Main thread (reads layers). Never raises: an unreadable scope gives no note, not a failure."""
import contextlib

from ...logger import log_event


def unfiltered_count(layer):
    """The layer's feature count with its filter removed, read from a clone so the layer itself is not touched, or None."""
    try:
        if not layer.subsetString():
            return int(layer.featureCount())
        copy = layer.clone()
        copy.setSubsetString("")
        return int(copy.featureCount())
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="unfiltered_count", error_class=type(exc).__name__, error=True)
        return None


def layer_scope(layer):
    """{'filter': str or None, 'selected': int, 'unfiltered_total': int or None}."""
    scope = {"filter": None, "selected": 0, "unfiltered_total": None}
    with contextlib.suppress(Exception):
        subset = layer.subsetString()
        scope["filter"] = subset or None
    with contextlib.suppress(Exception):
        scope["selected"] = int(layer.selectedFeatureCount() or 0)
    if scope["filter"]:
        scope["unfiltered_total"] = unfiltered_count(layer)
    return scope


def scope_note(scope, counted, used_selection=False):
    """One or two sentences for the result, or None when the whole layer was covered. Pure."""
    parts = []
    if used_selection:
        parts.append(f"Only the {counted} selected feature(s) were used.")
    elif scope.get("selected"):
        parts.append(f"{scope['selected']} feature(s) are selected, but all {counted} were used, not just the selection.")
    if scope.get("filter"):
        total = scope.get("unfiltered_total")
        of = f" of {total}" if total is not None else ""
        parts.append(f"The layer has a filter ({scope['filter']}), so only the {counted}{of} features it lets through were used.")
    return " ".join(parts) or None


def add_scope(result, layer, counted, used_selection=False):
    """Put the scope fields and note on `result` (a dict). Returns it."""
    scope = layer_scope(layer)
    note = scope_note(scope, counted, used_selection)
    if scope["filter"]:
        result["filter"] = scope["filter"]
        result["unfiltered_total"] = scope["unfiltered_total"]
    if scope["selected"]:
        result["selected_count"] = scope["selected"]
    if note:
        result["scope_note"] = note
    return result
