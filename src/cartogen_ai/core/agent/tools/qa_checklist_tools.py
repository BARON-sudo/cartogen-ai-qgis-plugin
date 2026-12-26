"""Automated per-map-product QA checklist for Cartogen AI -- point 26 of
docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md, confirmed distinct
from this plugin's own docs/RELEASE_SMOKE_TEST.md (that document verifies
the *plugin's tools* work in a real QGIS session before a release; this
tool checks one specific *map product's* readiness, no automated
equivalent of which existed anywhere).

Pure assembly, no new tracked state: reads dataset_status (point 2) for
data readiness, list_layout_items (point 15) for cartographic
completeness, sensitivity.py (point 24) for disclosure classification,
and get_provenance_record (point 17) for export/provenance -- the same
"read from what already exists rather than tracking it a second time"
approach point 17's own provenance sidecar used.

v1.8.0 workstream 2: the disclosure section used to be a static reminder
("no automated classification exists yet") even though point 24's real
classification (models/sensitivity.py, set_layer_sensitivity/
get_layer_sensitivity) already existed -- this checklist simply never
read it. Fixed by reading the layer's real sensitivity tag directly.

v1.8.0 workstream 3: two more informational categories, both reading
already-live state rather than tracking anything new -- classification_
sanity (does the layer have anything other than QGIS's own default
single-symbol renderer, on a layer that also has a numeric field a
choropleth/graduated style could apply to) and export_integrity (when an
output_path is given, does that exported file actually exist on disk with
real content). Neither of these two blocks dataset_status.py's
CARTOGRAPHY_READY -> PUBLICATION_READY gate -- only the existing
cartography/disclosure sections do (see that module's _AUTOMATED_CHECK_
TRANSITIONS entry for "map_qa")."""

import os

from ._layer_lookup import find_layer
from ...logger import log_event
from ... import _chunked as _ck
from .registry import register_tool
from ._paths import resolve_output_path
from ...models import sensitivity as _sens
from .dataset_status_tools import get_dataset_status
from .provenance_tools import get_provenance_record
from .layout_export_checks import ELEMENT_LABELS, MANDATORY_LAYOUT_ELEMENTS, current_profile, missing_elements
from .layout_tools import list_layout_items

try:
    from qgis.core import QgsProject, QgsSingleSymbolRenderer
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


_MANDATORY_LAYOUT_ELEMENTS = MANDATORY_LAYOUT_ELEMENTS   # shared with the layout export report (layout_export_checks.py)


def _required_elements(layout_name):
    """The required_elements of the profile stored on the layout, or None (no profile, or the layout cannot be looked up)."""
    try:
        from .layout_tools import _find_layout_by_name
        return current_profile(_find_layout_by_name(layout_name))[0].get("required_elements")
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_required_elements", error_class=type(_exc).__name__, error=True)
        return None


@register_tool(
    "generate_map_product_qa_checklist",
    "Assembles a QA checklist for one map product -- a layer, optionally paired with a print "
    "layout -- covering data readiness, cartographic completeness, disclosure/sensitivity, and "
    "export/provenance. Reads from what's already tracked (dataset_status, layout item ids, "
    "provenance) rather than re-deriving or guessing any of it. Point 26 of "
    "docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md -- distinct from this plugin's own "
    "docs/RELEASE_SMOKE_TEST.md, which verifies the plugin's tools work in a live QGIS session, "
    "not an individual map product's readiness.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "layout_name": {
                "type": "string",
                "description": "Optional print layout built for this product (from create_print_layout) -- checked for the mandatory MAP_MAIN/TITLE/LEGEND/SCALEBAR/NORTH_ARROW elements. Omit to skip the cartography section.",
            },
            "output_path": {
                "type": "string",
                "description": "Optional exported file path (e.g. create_print_layout's own output_path) to verify it actually exists on disk with real content. Omit to skip the export-integrity section.",
            },
        },
        "required": ["layer_name"],
    },
)
def generate_map_product_qa_checklist(layer_name, layout_name=None, output_path=None):
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    categories = {}

    status_res = get_dataset_status(layer_name)
    if status_res.get("status") is None:
        categories["data"] = {
            "tracked": False,
            "note": "No QA-gate status tracked for this layer -- see set_dataset_status/advance_dataset_status.",
        }
    else:
        categories["data"] = {
            "tracked": True,
            "status": status_res["status"],
            "checks": status_res.get("checks", {}),
        }

    if layout_name:
        items_res = list_layout_items(layout_name)
        if not items_res.get("success"):
            categories["cartography"] = {"error": items_res.get("error")}
        else:
            ids_present = {item["id"] for item in items_res["items"]}
            required = _required_elements(layout_name) or list(_MANDATORY_LAYOUT_ELEMENTS)      # a profile's list (PLAN-014 phase 2b), else the five
            categories["cartography"] = {
                "layout_name": layout_name,
                "mandatory_elements_present": [ELEMENT_LABELS.get(i, i) for i in required if i in ids_present],
                "mandatory_elements_missing": missing_elements(ids_present, required),
            }
    else:
        categories["cartography"] = {
            "note": "No layout_name given -- skipped. Pass the print layout built for this product to check mandatory elements.",
        }

    # v1.8.0 workstream 2: reads the layer's real sensitivity tag (point 24,
    # models/sensitivity.py) instead of a static "no classification exists"
    # reminder -- that classification has existed since point 24 shipped,
    # this checklist just never read it until now.
    sensitivity_record = dict(_sens.get_layer_sensitivity(layer))
    if sensitivity_record.get("level") is None:
        # PLAN-016 item 2: a layer made from a protected one is protected through lineage, like in the cloud gate and the export gate.
        from ..protection import effective_sensitivity
        try:
            pool = list(QgsProject.instance().mapLayers().values())
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="generate_map_product_qa_checklist", error_class=type(_exc).__name__, error=True)
            pool = [layer]
        sensitivity_record = effective_sensitivity(layer, pool)
    level = sensitivity_record.get("level")
    if level is None:
        categories["disclosure"] = {
            "tracked": False,
            "level": None,
            "note": (
                "This layer has no sensitivity classification set (set_layer_sensitivity). "
                "Not the same as PUBLIC -- unclassified. Confirm this layer doesn't need "
                "obfuscate_sensitive_points or a sensitivity tag before sharing."
            ),
        }
    else:
        categories["disclosure"] = {
            "tracked": True,
            "level": level,
            "reason": sensitivity_record.get("reason"),
            "warning": _sens.export_warning_for(layer)
            or (f"Derived from '{sensitivity_record['derived_from']}' ({level}): treat this layer as {level} before sharing."
                if sensitivity_record.get("derived_from") else None),
            "derived_from": sensitivity_record.get("derived_from"),
        }

    prov_res = get_provenance_record(layer_name)
    if prov_res.get("success"):
        categories["export_provenance"] = {
            "tracked": True,
            "tool_execution_count": len(prov_res.get("lineage", [])),
            "qgis_version": prov_res.get("qgis_version"),
        }
    else:
        categories["export_provenance"] = {"tracked": False, "note": prov_res.get("error", "Provenance unavailable.")}

    # v1.8.0 workstream 3: informational only, does not gate the
    # CARTOGRAPHY_READY -> PUBLICATION_READY advance. Cannot reliably
    # distinguish "still QGIS's random single-symbol default" from "a
    # single symbol was deliberately chosen" (both are the same renderer
    # type) -- framed as a question worth checking, not a definitive
    # pass/fail, matching this project's own convention against overclaiming
    # certainty it doesn't have.
    # Does any feature have a real int/float value in some field -- avoids
    # relying on QVariant type-name strings, which vary in exact spelling
    # across QGIS versions.
    has_numeric_field = False
    classification_error = None
    if hasattr(layer, "getFeatures"):
        try:
            has_numeric_field = any(
                isinstance(feat.attribute(idx), (int, float))
                for feat in _ck.features(layer, "Qa checklist: reading features")
                for idx in range(feat.fields().count())
            )
        except Exception as exc:
            # PLAN-010: this used to set has_numeric_field=False, so a provider timeout or a dead layer was reported below as "No concern
            # found". An unreadable layer is "could not check", not "checked and clean". Only the exception type is logged (no data values).
            classification_error = type(exc).__name__
            log_event("qa_classification_check_failed", error_class=classification_error)

    renderer = layer.renderer() if hasattr(layer, "renderer") else None
    try:
        is_default_shaped_renderer = isinstance(renderer, QgsSingleSymbolRenderer) if renderer is not None else False
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="generate_map_product_qa_checklist", error_class=type(_exc).__name__, error=True)
        # Never let this informational-only check break the whole
        # checklist -- e.g. QgsSingleSymbolRenderer unavailable for any
        # reason degrades to "no concern found" rather than a crash.
        is_default_shaped_renderer = False
    if classification_error is not None:
        categories["classification_sanity"] = {
            "status": "unknown",
            "note": f"Classification check could not be completed (reading the layer's features failed: {classification_error}). Not a pass.",
        }
    elif is_default_shaped_renderer and has_numeric_field:
        categories["classification_sanity"] = {
            "note": (
                "This layer renders with a single symbol (QGIS's own default for an unstyled "
                "layer) but has at least one numeric field -- worth checking whether a "
                "categorized/graduated/rule-based style would communicate the data better. "
                "Not a definitive failure: a single symbol may have been deliberately chosen. "
                "Call recommend_visualization_method to check."
            ),
        }
    else:
        categories["classification_sanity"] = {"note": "No concern found -- either not a single-symbol renderer, or no numeric field to style by."}

    if output_path:
        exists = os.path.isfile(output_path)
        size = os.path.getsize(output_path) if exists else 0
        categories["export_integrity"] = {
            "output_path": output_path,
            "exists": exists,
            "size_bytes": size,
            "passed": exists and size > 0,
        }

    return {"success": True, "layer_name": layer_name, "categories": categories}


# Supplies the map_qa check to the dataset status model, which may not import the tools (PLAN-040); looked up at call time so patches apply.
from ...models import dataset_status as _dataset_status  # noqa: E402

_dataset_status.register_check_runner(
    "map_qa", lambda layer_name, layout_name=None: generate_map_product_qa_checklist(layer_name, layout_name=layout_name))
