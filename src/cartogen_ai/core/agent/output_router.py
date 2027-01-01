"""Make the answer come back in the shape the task promised.

task_matcher.output_contract() says what a request should turn into -- a
styled layer, a print layout, an HTML dashboard, a CSV, a written report.
Saying it is not the same as getting it: a model handed a dashboard task will
quite happily add three layers, describe them, and stop, because from its side
the question has been answered. The user is then told they will get an HTML
file and gets chat prose instead. That gap is what this module closes.

The approach is deliberately not "call the renderer ourselves". The renderers
need arguments -- which layer, which field, which output path -- that only the
model, holding the conversation, knows. Guessing them would produce a
confidently wrong artifact, which in humanitarian work is worse than none.

So instead: after a turn finishes, compare the contract against the tools that
actually ran. If the renderer never ran, send ONE follow-up turn naming
exactly what is still owed. The model has the full context by then and calls
the renderer with real arguments. If it still does not, we stop -- one
follow-up, never a loop.

Everything here is pure: it takes a contract and a list of tool names, and
returns strings and booleans. No QGIS, no Qt, no network -- so all of it is
unit tested for real rather than mocked.
"""

import re

from . import file_io

# A contract with no renderer is satisfied the moment the turn ends: guidance
# is prose, and an analysis contract is satisfied by numeric results in chat/canvas.
_NO_RENDER = ("guidance", "analysis")

# One follow-up per turn. This is the whole loop guard: the caller records that
# a follow-up was issued and passes already_retried=True the second time.
MAX_FOLLOWUPS = 1


# Tools that put a layer on the canvas. By name prefix, plus the tools whose names do not follow a prefix: find_incident_reports
# builds the "Incident reports" layer but starts with find_, so a hand test on 2026-10-12 (Yemen, last 30 days) got the layer and
# was still told "the step that writes it did not run".
_LAYER_CREATOR_PREFIXES = ("add_", "create_", "fetch_", "load_", "geocode_", "interpolate_", "buffer_", "clip_", "merge_",
                           "intersect_", "union_", "dissolve_", "spatial_join", "extract_features_from_imagery", "georeference_image")
_LAYER_CREATOR_TOOLS = frozenset({"find_incident_reports"})


# Styling tools. A request like "style the raster with a colour ramp" has a layer contract, and the style was applied by
# apply_raster_stretch, which is not in the contract's own render list. rc40 hand test OI-128: the missing-deliverable follow-up
# told the model to call apply_categorized_style, and the model re-ran apply_raster_stretch in plain stretch mode, which replaced
# the ramp that had just been applied with a grey one.
_STYLE_TOOLS = frozenset({"apply_raster_stretch", "apply_categorized_style", "apply_graduated_style", "apply_graduated_symbol_style",
                          "apply_rule_based_style", "apply_heatmap_style", "apply_point_cluster_style", "apply_labels"})


# C47A, v5 Haiku run 2027-01-02: "Make an A3 landscape map of the districts with the sources ... and export it as PDF" was met by print_map's
# picture of the map view (a PNG): no page, no footer, no layout to open. A request that names a page size, an orientation or what goes on the
# page needs a print layout. An atlas or an export of a layout that exists is a layout delivered too.
_PAGE = re.compile(r"\ba[0-5]\b|\blayout\b|\blegend\b|\bsources?\b|\bfooter\b|\bcredits?\b|\btitle\b|\bportrait\b|\blandscape\b|\bscale ?bar\b", re.I)
_LAYOUT_EXPORTS = frozenset({"export_layout", "export_layout_atlas"})


def layout_render(kind, query, render):
    """The render list for a layout contract: create_print_layout alone when the words describe a page (see _PAGE)."""
    return ["create_print_layout"] if kind == "layout" and _PAGE.search(query or "") else render


def named_format(query):
    """The file type the request names (".pdf", ".png", ".jpg"), or None."""
    found = re.search(r"\b(pdf|png|jpe?g)\b", (query or "").lower())
    return "." + found.group(1).replace("jpeg", "jpg") if found else None


def _creates_layer(tool):
    return tool in _LAYER_CREATOR_TOOLS or tool.startswith(_LAYER_CREATOR_PREFIXES)


def required_renderers(contract):
    """The tools that would satisfy this contract. Any one of them is enough."""
    if not contract:
        return []
    return list(contract.get("render") or [])


def satisfied(contract, executed_tools):
    """True when the turn already produced what the contract promised."""
    if not contract:
        return True
    if contract.get("kind") in _NO_RENDER:
        return True
    needed = required_renderers(contract)
    if not needed:
        return True
    ran = set(executed_tools or [])
    if contract.get("kind") == "layer":
        # A layer contract is met by anything that puts a layer on the canvas,
        # not only by the two styling tools in `render` -- styling an
        # unstyleable layer is not a failure to deliver.
        return any(_creates_layer(t) or t in _STYLE_TOOLS or t in needed for t in ran)
    if contract.get("kind") == "layout" and ran & _LAYOUT_EXPORTS:
        return True
    return any(t in ran for t in needed)


def followup_instruction(contract, executed_tools, already_retried=False, has_layers=None):
    """The one extra turn to send, or None when nothing is owed.

    Returns a plain instruction, not a scolding: it names the deliverable, the
    tool that produces it, and the file type the user was promised.
    """
    if already_retried or satisfied(contract, executed_tools):
        return None
    # rc7 smoke test F10: the nudge forced an export_layer call nobody asked for because a task
    # *match* implied a deliverable. Only an output the user named themselves is owed.
    if not contract.get("explicit"):
        return None
    kind = contract.get("kind")
    needed = required_renderers(contract)
    if not needed and kind != "layer":
        return None

    # If the deliverable is a layer and no layer creation tool was executed (or the project has no layers),
    # we must explicitly instruct the agent to CREATE the layer rather than asking it to style a non-existent layer!
    if kind == "layer":
        ran_creator = any(_creates_layer(t) for t in (executed_tools or []))
        has_canvas_layer = (has_layers is True) or (ran_creator and has_layers is not False)
        if not has_canvas_layer:
            # This text used to end "...generate an operational/representative sample dataset on the canvas...". Hand test 2026-10-12
            # (RC37-A1, "check the internet for recent incidents near Amman"): after every source returned nothing the model put four
            # invented incidents on the map as a "planning baseline". Inventing records is never the fix for "no data": say what was
            # searched and found, and leave the layer empty or absent.
            return (
                "The deliverable for this task is a layer on the QGIS canvas, and no layer has been created yet. "
                "If real data exists: Call an appropriate layer creation tool now (such as add_point_layer, add_vector_layer, "
                "geocode_and_enrich, fetch_osm_features, fetch_gdacs_disaster_alerts, fetch_usgs_earthquakes, "
                "find_incident_reports or execute_pyqgis_script) to create and display it. "
                "If every source returned nothing, or a feed is unavailable, do NOT invent, sample, simulate or illustrate records "
                "to fill the layer: tell the user plainly which sources you tried and what each returned, and that no layer was "
                "made because there was nothing real to show."
            )

    writer = (needed[0] if kind == "layout" and needed else None) or file_io.writer_for(kind) or (needed[0] if needed else "apply_categorized_style")
    fmt = contract.get("format")
    artifact = f"a {fmt.lstrip('.').upper()} file" if fmt and kind == "layout" else file_io.artifact_sentence(kind)
    return (
        f"The deliverable for this task is {artifact}, and it has not been produced yet. "
        "Using the layers and results already in the project from the previous "
        f"step, call {writer} now to produce it. Do not redo the analysis, and do not "
        "answer in prose instead -- if a required argument is genuinely missing, "
        "say which one and stop."
    )


def delivery_note(contract, executed_tools):
    """One line for the chat log saying what the user actually ended up with.

    Honest in both directions: it says 'not produced' when it was not, rather
    than describing the intended artifact as though it exists.
    """
    if not contract:
        return ""
    kind = contract.get("kind")
    artifact = file_io.artifact_sentence(kind)
    if kind in _NO_RENDER:
        return f"Delivered: {artifact}."
    if satisfied(contract, executed_tools):
        return f"Delivered: {artifact}."
    return (f"Expected {artifact} for this task, but the step that writes it did not run.")


def describe_contract(contract):
    """What the user is told BEFORE the call, alongside the prompt preview."""
    if not contract:
        return ""
    kind = contract.get("kind")
    line = f"Output: {kind} -- {file_io.artifact_sentence(kind)}."
    if contract.get("overridden"):
        line += " (You asked for this explicitly; it overrides the task default.)"
    return line
