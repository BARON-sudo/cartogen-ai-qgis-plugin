"""
Vector Geoprocessing & Spatial Tool implementations for Cartogen AI.
"""

import contextlib
import difflib
import math
import os
import random
import re
from ._layer_lookup import find_layer
from ._scope import add_scope, unfiltered_count
from ._memory_layer import with_crs
from ._attribute_values import attribute_values
from ... import _background_processing as _bg
from ... import _chunked as _ck
from .registry import register_tool

try:
    from qgis.core import (
        QgsProject, QgsExpression, QgsMeshLayer, QgsRasterLayer, QgsVectorLayer,
        QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureRequest, QgsGeometry,
        QgsPalLayerSettings, QgsTextFormat, QgsTextBufferSettings, QgsVectorLayerSimpleLabeling, QgsWkbTypes,
        QgsField, QgsPointXY, QgsSpatialIndex, QgsUnitTypes, QgsLabelObstacleSettings,
        QgsProcessingFeatureSourceDefinition, QgsDistanceArea, Qgis
    )
    from qgis.PyQt.QtCore import QMetaType, Qt
    from qgis.PyQt.QtGui import QColor, QFont
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    QFont = None

try:
    import processing
except ImportError:
    processing = None
    # Best-effort second look: QGIS ships `processing` inside its plugins dir, which is not
    # always on sys.path at import time. Silence is intended here, hence suppress rather than
    # a bare ExceptHandler (which would read as a swallowed error).
    with contextlib.suppress(Exception):
        import sys
        for p in list(sys.path):
            cand = os.path.join(p, "plugins")
            if os.path.isdir(cand) and cand not in sys.path:
                sys.path.append(cand)
        import processing

try:
    from qgis.utils import iface
except ImportError:
    iface = None

from ._qgis_enum_compat import resolve_qgis_enum
from ...validators.expression_screen import screen_expression
from ...validators.subset_literals import sql_safe_booleans
from ...logger import log_event
import contextlib
from ...net import build_request as _net_build_request
from ._layer_checks import degrees_value_problem, require_valid_layer


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


def _run_responsive(alg, params):
    """processing.run(alg, params) that keeps QGIS responsive and honours Stop (audit 2026-12-09, AUD-21, PLAN-077 step 4).

    Measured 2026-12-09 on 239,379 real Census block groups in the QGIS 4.2.2 image: spatial_join 69.5 s, dissolve_layer 38.9 s, buffer_analysis 35.6 s and
    simplify_geometry 10.2 s, each a plain synchronous processing.run on the GUI thread (a frozen window, Stop not heard). A native (C++) algorithm is safe
    in QGIS's task runner, so it goes through _background_processing.run_algorithm, as raster_tools._run already does. Python-implemented algorithms stay
    synchronous (they crashed the live job on a worker thread, see is_thread_safe_algorithm). Off the GUI thread (tests, the kill-switch setting) it is
    exactly processing.run. Raises _bg.AnalysisCancelledError on Stop: callers must let it through."""
    if not _bg.is_thread_safe_algorithm(alg) or not _bg.can_run_in_background():
        return processing.run(alg, params)
    from qgis.core import QgsProcessingContext
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    return _bg.run_algorithm(alg, params, context, fallback=lambda a, p, context=None: processing.run(a, p), label=alg.split(":")[-1])


def _run_and_add(alg, params, new_name):
    """Shared Processing-run-and-register helper behind ~18 vector tools
    (intersect_layers, union_layers, spatial_join, buffer_analysis,
    dissolve, clip, difference, etc.). Point 22 of
    docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md flagged this
    function by name as the flagship unhandled case: a spatial operation
    that runs without error but produces an empty output layer (e.g. two
    layers that don't actually overlap) previously returned a bare
    {"success": True} identical to a real result, with nothing surfacing
    the zero-feature outcome to the caller. Fixed once here rather than in
    each of the ~18 call sites, so every one of them picks it up
    automatically -- the same "extend the shared function" fix shape
    point 4's diagnose_topology extension already used."""
    try:
        output = _run_responsive(alg, params)
        new_layer = output["OUTPUT"]
        if hasattr(new_layer, "setName"):
            new_layer.setName(new_name)
            QgsProject.instance().addMapLayer(new_layer)
        result = {"success": True, "layer_name": new_name}
        if hasattr(new_layer, "featureCount"):
            try:
                count = int(new_layer.featureCount())
            except (TypeError, ValueError):
                count = None
            if count is not None:
                result["feature_count"] = count
                if count == 0:
                    result["warning"] = (
                        f"'{new_name}' was created but has 0 features -- the operation ran "
                        "without error but produced an empty result (e.g. no overlap "
                        "between the inputs, or every feature was filtered out). Do not "
                        "report this as a successful result without checking the inputs "
                        "first."
                    )
        return result
    except _bg.AnalysisCancelledError:
        return {"error": f"Stopped before {alg} finished. Nothing was added to the project.", "cancelled": True}
    except Exception as e:
        return {"error": f"{alg} failed: {e}"}


@register_tool(
    "get_layers",
    "Get all layers in current QGIS project with name, type, ID, CRS, feature count, and field "
    "names in one call -- covers most basic inspection needs (a vector layer's field names, a "
    "rough size check via feature_count) without a separate get_attributes round trip per layer. "
    "Point 21 of docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md. feature_count/fields are "
    "omitted for layers that don't have them (e.g. a raster has no attribute table).",
    {"type": "object", "properties": {}, "required": []},
)
def get_layers():
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    result = []
    for layer_id, layer in QgsProject.instance().mapLayers().items():
        crs = layer.crs() if hasattr(layer, "crs") else None
        entry = {
            "name": layer.name(),
            "type": layer.type().name if hasattr(layer.type(), "name") else str(layer.type()),
            "id": layer_id,
            "crs": crs.authid() if crs else None,
        }
        # Vector-only: a raster layer has neither an attribute table nor a
        # feature count, so these are only added when actually present
        # rather than reported as empty/zero.
        if hasattr(layer, "fields"):
            entry["fields"] = list(layer.fields().names())
        if hasattr(layer, "featureCount"):
            entry["feature_count"] = layer.featureCount()
        result.append(_model_view_entry(entry, layer))
    return result


def bbox_orders(west, south, east, north):
    """The same WGS84 box in both orders this plugin's tools want, with names so the order cannot be guessed. Pure.

    fetch_osm_features / fetch_building_footprints take [south, west, north, east]; search_stac_satellite_imagery takes
    [west, south, east, north]. rc18 hand test N4/N5 (2026-10-06): with no way to ask QGIS for a layer's extent in degrees the model
    recalled a bounding box from memory (Damascus, for a fixture in Jordan) and passed it to both tools."""
    w, s_, e, n = (round(float(v), 6) for v in (west, south, east, north))
    return {"west": w, "south": s_, "east": e, "north": n,
            "bbox_south_west_north_east": [s_, w, n, e], "bbox_west_south_east_north": [w, s_, e, n]}


@register_tool(
    "get_layer_extent",
    "Get a layer's extent, in its own CRS and transformed to WGS84 degrees. Use this -- never a remembered or estimated bounding box -- "
    "whenever a tool needs a bbox in degrees (fetch_osm_features, fetch_building_footprints, search_stac_satellite_imagery, fetch_worldpop_population). "
    "The result gives the box in BOTH orders, named: bbox_south_west_north_east for the OSM and building-footprint tools, "
    "bbox_west_south_east_north for the STAC search. Pass layer_name='canvas' for the current map view.",
    {"type": "object", "properties": {"layer_name": {"type": "string", "description": "A layer name, or 'canvas' for the current map view."}},
     "required": ["layer_name"]},
    # Plain-language styling requests share no words with the style tools' names ("make the clinics stand out",
    # "colour the districts by how many people live there"); measured before this entry: several got no style tool at all.
    keywords=[
        "extent", "bounding box", "bbox", "wgs84", "in degrees", "lat/lon", "search_stac_satellite_imagery",
        "fetch_building_footprints", "fetch_osm_features", "fetch_worldpop_population", "sentinel", "satellite scenes",
        "building footprints", "inside it",
    ],
)
def get_layer_extent(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    from qgis.core import QgsCoordinateReferenceSystem as _Crs, QgsCoordinateTransform as _Xf
    if str(layer_name).strip().lower() == "canvas":
        try:
            from qgis.utils import iface
            canvas = iface.mapCanvas()
            rect, crs = canvas.extent(), canvas.mapSettings().destinationCrs()
        except Exception as e:
            return {"error": f"Could not read the map canvas: {e}"}
        label = "the current map view"
    else:
        layer = _find_layer_by_name(layer_name)
        if layer is None:
            return {"error": f"Layer '{layer_name}' not found"}
        rect, crs, label = layer.extent(), layer.crs(), f"layer '{layer_name}'"
    if rect is None or rect.isNull() or rect.isEmpty():
        return {"error": f"{label} has no extent (it may be empty)."}
    if not crs.isValid():
        return {"error": f"{label} has no valid CRS, so its extent cannot be expressed in degrees. Ask the user which CRS it uses (or to set it in the layer's properties); do not guess one."}
    try:
        wgs = _Xf(crs, _Crs("EPSG:4326"), QgsProject.instance()).transformBoundingBox(rect)
    except Exception as e:
        return {"error": f"Could not transform the extent of {label} to WGS84: {e}"}
    return {"success": True, "source": label, "source_crs": crs.authid(),
              "native_extent": {"xmin": rect.xMinimum(), "ymin": rect.yMinimum(), "xmax": rect.xMaximum(), "ymax": rect.yMaximum()},
              "wgs84": bbox_orders(wgs.xMinimum(), wgs.yMinimum(), wgs.xMaximum(), wgs.yMaximum()),
              "note": "Use the bbox that matches the tool's order. Degrees; the box is the transformed rectangle, slightly larger than a rotated area needs."}


def _entry_with_schema_withheld(entry):
    """`entry` with its field names withheld and a note saying why: what the model sees when a layer's protection level cannot be read. Pure."""
    if not isinstance(entry, dict):
        return entry
    masked = dict(entry)
    if "fields" in masked:
        masked["fields"] = []
    masked["schema_hidden"] = True
    masked["schema_note"] = ("Field names withheld: this layer's protection level could not be read, so it is treated as protected. "
                             "Ask the user to check the layer's sensitivity before using its fields.")
    return masked


def _model_view_entry(entry, layer):
    """The layer entry as the model may see it: field names withheld for a protected layer when the cloud gate is
    enforcing (F21). See models/model_view.py."""
    try:
        from ...models import model_view, sensitivity
        return model_view.apply_to_layer_entry(entry, sensitivity.get_layer_sensitivity(layer).get("level"))
    except Exception as e:
        # The entry used to come back UNFILTERED here, so a failed sensitivity lookup sent a protected layer's field names to the model (F21 is the
        # rule that withholds them). The owner chose to fail closed (2026-11-22): the names are withheld whenever the level cannot be read.
        log_event("swallowed_exception", tag="Tools", tool="model_view_entry", error_class=type(e).__name__, error=True)
        return _entry_with_schema_withheld(entry)


@register_tool("get_attributes", "Get the field/attribute names of a layer; with `first`, also the attribute values of its first N features (at most 20).", {"type": "object", "properties": {"layer_name": {"type": "string"}, "first": {"type": "integer", "description": "How many features' values to return, 1 to 20"}}, "required": ["layer_name"]},
    keywords=[
        "list the fields", "what fields", "show the fields", "field names", "column names", "list the columns", "which columns", "what attributes", "list the attributes",
    ],
)
def get_attributes(layer_name, first=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if not hasattr(layer, "fields"):
        return {"error": f"Layer '{layer_name}' has no attribute fields"}
    return attribute_values(layer, first) if first else list(layer.fields().names())


@register_tool("run_query", "Filter layer features using a QGIS expression.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "expression": {"type": "string"}}, "required": ["layer_name", "expression"]},
    keywords=[
        "filter the layer", "filter layer", "filter by expression", "show only the features", "show only features",
        "only the features where", "subset of the layer",
    ],
)
def run_query(layer_name, expression):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    blocked = screen_expression(expression)
    if blocked:
        return {"error": blocked}
    expr = QgsExpression(expression)
    if expr.hasParserError():
        return {"error": f"Invalid expression: {expr.parserErrorString()}"}

    previous = layer.subsetString()
    # A bare TRUE/FALSE is read by OGR SQL as a field name ("TRUE" not recognised as an available field, rc21 card C27).
    if not layer.setSubsetString(sql_safe_booleans(expression)):
        layer.setSubsetString(previous)
        return {"error": "Failed to apply filter (layer may not support subset strings)"}
    count = layer.featureCount()
    return {"success": True, "message": f"Filter applied to '{layer_name}'", "count": count, "unfiltered_total": unfiltered_count(layer),
            "filter_note": "The filter stays on the layer: later counts, statistics and exports of it cover only these features until it is cleared."}


# R14 (merged register N12): a buffer on a latitude/longitude layer is applied in DEGREES. 1.20.0 only warned, after making the layer, so "5 km"
# sent as 5000 came out about 550 km wide on the second try and 5000 degrees on the first. Above this many degrees the number cannot be a
# degree distance anyone meant (2 degrees is about 220 km), so it is refused before anything is made.
MAX_GEOGRAPHIC_BUFFER_DEGREES = 2.0


def geographic_buffer_refusal(layer, layer_name, distance):
    """The refusal for a degree distance no one means on a geographic layer, or None. Never raises."""
    try:
        crs = layer.crs()
        if not (crs.isValid() and crs.isGeographic()) or abs(float(distance)) <= MAX_GEOGRAPHIC_BUFFER_DEGREES:
            return None
        authid = crs.authid() or "a latitude/longitude CRS"
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="geographic_buffer_refusal", error_class=type(exc).__name__, error=True)
        return None
    return (f"'{layer_name}' is in {authid}, so distance={distance:g} would be applied in DEGREES (over {MAX_GEOGRAPHIC_BUFFER_DEGREES:g} degrees "
            "is more than 220 km). Nothing was made. Reproject the layer to a projected CRS in metres (reproject_layer, a local UTM zone) and "
            "buffer that with the distance in metres.")


@register_tool(
    "buffer_analysis",
    "Create a buffer polygon layer around features. `distance` is interpreted in the layer's "
    "OWN CRS units, not automatically converted -- meters for a typical projected/UTM CRS, but "
    "DEGREES for a geographic CRS (e.g. EPSG:4326/WGS84). Buffering a WGS84 layer by 500 "
    "expecting 500 meters actually buffers by 500 degrees (most of the way around the globe), "
    "not a small error but a silently nonsensical result. If the target layer's CRS is "
    "geographic, reproject it to an appropriate projected/UTM CRS first (or check "
    "get_layers()'s crs field before calling this); on a geographic layer a distance over 2 is refused, because 2 degrees is "
    "already about 220 km. To buffer only SPECIFIC features "
    "(e.g. 'buffer around alerts X and Y', not the whole layer), first select them -- "
    "select_by_attribute for one value, or highlight_features with an expression like "
    "\"event_id IN ('X','Y')\" for several -- then call this with only_selected=True. "
    "Without only_selected=True, this always buffers every feature in the layer, "
    "regardless of any current selection.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "distance": {
                "type": "number",
                "description": "Buffer distance in the layer's own CRS units (meters for a projected CRS, degrees for a geographic one -- see this tool's own description).",
            },
            "only_selected": {
                "type": "boolean",
                "description": "If true, buffer only the layer's currently-selected features instead of the whole layer. Errors if nothing is selected, rather than silently falling back to the full layer.",
            },
            "output_name": {
                "type": "string",
                "description": "Name for the new buffer layer, used exactly as given when the user asked for a specific name. Omit to get '<layer>_buffer_<distance>'.",
            },
        },
        "required": ["layer_name", "distance"],
    },
    keywords=[
        "buffer", "buffers", "distance around", "within a distance of", "area around", "zone around", "radius around",
        "ring around",
        "shrink the", "grow the", "expand the polygons", "negative buffer", "metres around",
        "meters around",
    ],
)
def buffer_analysis(layer_name, distance, only_selected=False, output_name=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    if not isinstance(distance, (int, float)) or isinstance(distance, bool) or not math.isfinite(distance):
        return {"error": "distance must be a finite number."}

    refusal = geographic_buffer_refusal(layer, layer_name, distance)
    if refusal:
        return {"error": refusal}

    if only_selected and layer.selectedFeatureCount() == 0:
        # Same fail-loudly-not-silently-wrong choice as export_tools.py's _write_vector:
        # a caller explicitly asking to buffer "just these features" getting the WHOLE
        # layer back instead, with no error, is a much worse failure mode than an
        # explicit error here -- confirmed live 2026-09-24: "buffer 5 km around active
        # GDACS alerts X,Y" with no selected-only option meant the model had no way to
        # scope the buffer to just those 2 alerts at all.
        return {
            "error": "only_selected=True was requested, but the layer has no features "
            "currently selected. Select the target features first (select_by_attribute "
            "or highlight_features), or omit only_selected to buffer the whole layer "
            "intentionally."
        }

    try:
        buffer_input = (
            QgsProcessingFeatureSourceDefinition(layer.id(), selectedFeaturesOnly=True)
            if only_selected else layer
        )
        params = {
            "INPUT": buffer_input,
            "DISTANCE": distance,
            "SEGMENTS": 5,
            "END_CAP_STYLE": 0,
            "JOIN_STYLE": 0,
            "MITER_LIMIT": 2,
            "DISSOLVE": False,
            "OUTPUT": "memory:",
        }
        output = _run_responsive("native:buffer", params)
        new_layer = output["OUTPUT"]
        # rc17 hand test D11 (2026-10-06): "name the result smoke_points_buffer_500m" came out as smoke_points_buffer_500 because
        # the tool had no way to be told a name.
        new_name = str(output_name).strip() if output_name and str(output_name).strip() else f"{layer_name}_buffer_{distance}"
        new_layer.setName(new_name)

        # Map Intelligence Engine: local role-based insertion (below source layer) & component symbology (20% fill, 100% stroke)
        from ..map_intelligence import process_map_output
        intel_res = process_map_output(
            new_layer,
            output_role="proximity_buffer",
            source_layer_id=layer.id() if hasattr(layer, "id") else None,
        )

        result = {
            "success": True,
            "layer_name": new_name,
            "action_chips": intel_res.get("action_chips", []),
            "only_selected_features": bool(only_selected),
            "input_feature_count": layer.selectedFeatureCount() if only_selected else layer.featureCount(),
        }
        if intel_res.get("findings"):
            result["map_quality_findings"] = intel_res["findings"]
        # Point 3 of docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md,
        # confirmed live against real QGIS 4.2.2: native:buffer's DISTANCE is
        # applied in the input layer's own CRS units with no conversion --
        # buffering an EPSG:4326 point by 500 (meaning 500 meters) actually
        # produced a buffer 1000 degrees wide (500 on each side), not ~1km.
        # No computed-UTM-from-AOI reprojection exists to silently "fix" this
        # (a real, separate feature -- not invented here), so this is an
        # honest warning, not a guessed correction.
        try:
            if layer.crs().isGeographic():
                result["warning"] = (
                    f"'{layer_name}' is in a geographic CRS ({layer.crs().authid()}), so "
                    f"distance={distance} was applied in DEGREES, not meters -- the output is "
                    "very likely not the buffer you intended. Reproject the layer to a "
                    "projected/UTM CRS first, then re-run this with a distance in meters."
                )
        except Exception as e:
            log_event("swallowed_exception", tag="Tools", tool="buffer_crs_warning",
                      error_class=type(e).__name__, error=True)
        return result
    except _bg.AnalysisCancelledError:
        return {"error": "Stopped before the buffer finished. Nothing was added to the project.", "cancelled": True}
    except Exception as e:
        return {"error": f"Buffer analysis failed: {e}"}


@register_tool("highlight_features", "Select features in a layer matching expression.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "expression": {"type": "string"}}, "required": ["layer_name", "expression"]},
    keywords=[
        "select by expression", "select features where", "select the features where", "select all features where",
        "select where", "districts where", "points where", "roads where", "features where", "records where", " is over ",
        " is greater than ", " is less than ", " is more than ", " is above ", " is below ", "highlight the features",
        "highlight features",
    ],
)
def highlight_features(layer_name, expression):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    blocked = screen_expression(expression)
    if blocked:
        return {"error": blocked}
    expr = QgsExpression(expression)
    if expr.hasParserError():
        return {"error": f"Invalid expression: {expr.parserErrorString()}"}

    layer.selectByExpression(expression)
    count = layer.selectedFeatureCount()
    return {"success": True, "count": count}


@register_tool("remove_layer", "Remove layer from QGIS project. Destructive action requiring UI confirmation.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "remove the layer", "delete the layer", "remove layer", "delete layer", "drop the layer", "get rid of the layer",
        "take the layer off", "close the layer",
    ],
)
def remove_layer(layer_name: str, confirmed: bool = False):
    if not confirmed:
        return {
            "status": "PREVIEW_REQUIRED",
            "requires_confirmation": True,
            "is_destructive": True,
            "tool_name": "remove_layer",
            "arguments": {"layer_name": layer_name, "confirmed": True},
            "code_snippet": f"QgsProject.instance().removeMapLayer('{layer_name}')",
            "rationale": f"Destructive Action Preview: Remove layer '{layer_name}' permanently from project.",
            "message": f"Confirmation required before removing layer '{layer_name}'."
        }

    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    QgsProject.instance().removeMapLayer(layer.id())
    return {"success": True, "message": f"Removed layer '{layer_name}'"}


@register_tool("rename_layer", "Rename layer in QGIS project.", {"type": "object", "properties": {"old_name": {"type": "string"}, "new_name": {"type": "string"}}, "required": ["old_name", "new_name"]},
    keywords=[
        "rename the layer", "rename layer", "change the name of the layer", "call the layer", "name the layer",
    ],
)
def rename_layer(old_name, new_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(old_name)
    if layer is None:
        return {"error": f"Layer '{old_name}' not found"}
    if not isinstance(new_name, str) or not new_name.strip():
        return {"error": "new_name must not be empty."}
    layer.setName(new_name.strip())
    return {"success": True, "message": f"Renamed '{old_name}' to '{new_name.strip()}'"}


def _extent_to_canvas_crs(canvas, extent, source_crs):
    """Transforms extent from source_crs into the canvas's own destination
    CRS. canvas.setExtent() expects the extent already in the canvas's CRS,
    but a layer's .extent()/a feature's boundingBox() is in the LAYER's own
    CRS, which is very often different from the canvas/project CRS -- e.g. a
    freshly fetched WGS84 (degrees) boundary layer against a Web Mercator
    (meters) OSM-basemap project, a near-universal setup. Passing the raw
    layer-CRS extent straight into setExtent() silently produces a wildly
    wrong view: degree-magnitude numbers applied as if they were Web
    Mercator meters lands the canvas near the map's coordinate origin
    instead of the actual layer -- confirmed as the cause of exactly this
    symptom in live use. Returns the extent unchanged if source_crs already
    matches the canvas CRS. If the transform itself fails it returns None
    (rc20 audit A13: it used to hand back the untransformed extent, which is
    exactly the wrong-place zoom described above, reported as success), so
    callers must report an error instead of zooming."""
    canvas_crs = canvas.mapSettings().destinationCrs()
    if not source_crs.isValid() or source_crs == canvas_crs:
        return extent
    try:
        transform = QgsCoordinateTransform(source_crs, canvas_crs, QgsProject.instance())
        return transform.transformBoundingBox(extent)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_extent_to_canvas_crs", error_class=type(_exc).__name__, error=True)
        return None


@register_tool("zoom_to_layer", "Zoom canvas to extent of layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "zoom to the layer", "zoom to layer", "zoom to the extent of", "zoom in on the layer", "show me the layer",
        "center the map on the layer", "fit the map to", "zoom to all",
    ],
)
def zoom_to_layer(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if iface is None:
        return {"error": "QGIS interface not available"}
    canvas = iface.mapCanvas()
    extent = _extent_to_canvas_crs(canvas, layer.extent(), layer.crs())
    if extent is None:
        return {"error": f"Could not transform '{layer_name}' from {layer.crs().authid()} into the map CRS, so the view was not changed."}
    canvas.setExtent(extent)
    canvas.refresh()
    return {"success": True, "message": f"Zoomed to '{layer_name}'"}


@register_tool("toggle_visibility", "Show or hide a layer in layer tree.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "visible": {"type": "boolean"}}, "required": ["layer_name"]},
    keywords=[
        "hide the layer", "show the layer", "turn off the layer", "turn on the layer", "make the layer visible",
        "make the layer invisible", "switch off the layer", "switch on the layer", "untick the layer", "tick the layer",
        "hide it", "unhide",
        "hide the ", "hide layer", "hide a layer", "turn off the ", "turn on the ",
        "switch off the ", "switch on the ", "layer again", "make it visible", "make the layer visible",
    ],
)
def toggle_visibility(layer_name, visible=True):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
    if node is None:
        return {"error": f"Layer tree node for '{layer_name}' not found"}
    node.setItemVisibilityChecked(bool(visible))
    return {"success": True, "message": f"Layer '{layer_name}' visibility set to {bool(visible)}"}


def _is_safe_url(file_path):
    """Rejects URLs that resolve to loopback/private/link-local/reserved
    addresses -- including 169.254.169.254, the cloud-provider metadata
    endpoint -- before anything fetches them. file_path is LLM-controlled (the
    model names the URL in a tool call), so without this a prompt-injected
    instruction could point add_layer_from_path at an internal service or a
    metadata endpoint (SSRF). Returns an error string, or None if the URL is
    safe to fetch.

    This is the EARLY check (a clear message before anything is downloaded, and the per-redirect vetting). It is not what stops DNS
    rebinding: a name can answer differently the second time it is looked up. The connection itself is bound to a vetted address by
    net.stream_following(pin_addresses=True), which _SafeOpener uses (external audit of 1.20.0, 2026-12-18)."""
    import socket
    import ipaddress
    from urllib.parse import urlparse
    from ... import net as _net

    parsed = urlparse(file_path)
    if parsed.scheme not in ("http", "https"):
        return f"Unsupported URL scheme '{parsed.scheme}'."
    host = parsed.hostname
    if not host:
        return "URL has no host."

    try:
        addr = ipaddress.ip_address(host)
        addrs = [addr]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host, None)]
        except (socket.gaierror, OSError) as e:
            return f"Could not resolve host '{host}': {e}"

    for addr in addrs:
        reason = _net.blocked_address_reason(addr)
        if reason:
            return reason
    return None


_MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024  # 200MB -- generous for GeoJSON/small rasters, not unbounded
_MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024  # 2GB on disk after unzipping a downloaded archive


class _SafeOpener:
    """What `_build_safe_opener().open(req, timeout=...)` returns callers: a streaming GET through QGIS's network stack (proxy,
    authentication and SSL settings apply) that re-validates every redirect target with _is_safe_url before requesting it.

    Why the check is per hop (confirmed live earlier with a local redirect server): a client that follows a 3xx on its own fetches
    whatever it points at, so a URL that passed _is_safe_url at call time could 302 to the cloud metadata endpoint. Redirects are
    therefore followed by net.stream_following, one vetted hop at a time. Replaced the urllib build_opener/HTTPRedirectHandler pair
    (QGIS directory recommendation, tracker task 71). Since the 2026-12-18 audit the connection is also pinned to the vetted address
    (net.stream_following(pin_addresses=True)), which uses urllib for every hop when no proxy is configured; with a proxy the first request still
    uses QGIS's stack and later hops urllib (see net._stream_open_once). The CI live job covers net.py."""

    def open(self, req, timeout=60):
        from ... import net as _net
        return _net.stream_following(req, timeout=timeout, check_url=_is_safe_url, pin_addresses=True)


def _build_safe_opener():
    return _SafeOpener()


def _prefetch_url_to_temp(file_path):
    """If file_path is an http(s) URL, downloads it to a local temp file (pure
    network I/O, no qgis.core access -- safe to run on a background thread)
    and returns (temp_path, True). Otherwise returns (file_path, False)
    unchanged. Caller is responsible for deleting the temp file when done.
    Used by agent_orchestrator.py's two-phase dispatch to keep the download off the QGIS
    main GUI thread; add_layer_from_path also calls this itself so it still
    works correctly when invoked directly (e.g. outside the agent, in tests).

    Every redirect hop is re-validated (see _SafeRedirectHandler) and the
    response body is capped at _MAX_DOWNLOAD_BYTES, streamed rather than
    read() in one shot -- file_path is LLM-controlled, so neither the final
    destination nor the response size can be trusted just because the
    initial URL passed _is_safe_url."""
    if not (file_path.startswith(("http://", "https://"))):
        return file_path, False

    unsafe_reason = _is_safe_url(file_path)
    if unsafe_reason:
        raise ValueError(f"Refusing to fetch URL: {unsafe_reason}")

    import os
    import tempfile

    clean = file_path.split("?")[0]
    ext = os.path.splitext(clean)[1] or ""
    req = _net_build_request(file_path, headers={"User-Agent": "QGIS-AI-Assistant"})
    opener = _build_safe_opener()
    fd, tmp_path = tempfile.mkstemp(suffix=ext)
    try:
        # os.fdopen wraps the fd first, before the network call, so the raw fd from mkstemp is closed even
        # when opener.open() raises: a combined `with` enters (and on error exits) its items in this order.
        with os.fdopen(fd, "wb") as f, opener.open(req, timeout=60) as response:
            total = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > _MAX_DOWNLOAD_BYTES:
                    raise ValueError(
                        f"Download exceeded the {_MAX_DOWNLOAD_BYTES // (1024 * 1024)}MB size limit -- refusing to continue."
                    )
                f.write(chunk)
    except Exception:
        with contextlib.suppress(OSError):
            os.remove(tmp_path)
        raise
    return tmp_path, True


_SPATIALITE_EXTS = {".sqlite", ".db"}


def _ensure_spatialite_index(layer):
    """SpatiaLite has no automatic spatial-indexing verification -- a table loaded without
    one (e.g. exported by a tool that never ran CreateSpatialIndex) silently falls back to
    a full table scan for every spatial predicate/join against it, with nothing surfacing
    that to the caller. QgsVectorDataProvider.createSpatialIndex() is the standard PyQGIS
    way to check-and-create one: a no-op returning True if the provider doesn't support
    indexes or one already exists, best-effort creation otherwise. Returns a note if index
    creation was attempted and failed, or None if nothing needed reporting (already
    indexed, or the provider doesn't support spatial indexes at all)."""
    try:
        provider = layer.dataProvider()
        if provider is None:
            return None
        ok = provider.createSpatialIndex()
    except Exception as e:
        return f"Could not verify/create a spatial index on this SpatiaLite layer: {e}"
    if not ok:
        return "Could not create a spatial index on this SpatiaLite layer -- spatial queries against it may be slow on large tables."
    return None


def _ensure_shapefile_encoding(layer, shp_path):
    """A .shp has no built-in text encoding of its own -- a sibling .cpg file (or the
    now-legacy .dbf codepage byte) is the only place that's ever recorded, and plenty of
    real-world shapefiles (especially older exports) have neither. Without one, GDAL/OGR
    falls back to a platform-dependent default (commonly Windows-1252 on Windows), which
    silently corrupts non-Latin-script attribute values (Arabic, Cyrillic, etc. --
    directly relevant to this project's humanitarian/OCHA data). When no .cpg is present,
    explicitly sets the layer's provider encoding to UTF-8 instead of leaving it to that
    default -- UTF-8 won't help a shapefile that was actually written in some OTHER
    non-UTF-8 encoding with no .cpg to say so, but it's a materially safer default than
    Windows-1252 for the common case of a UTF-8-exported shapefile missing its .cpg.
    Returns a human-readable note on what happened, or None if a .cpg was found (nothing
    to override -- GDAL already knows the real encoding)."""
    cpg_path = os.path.splitext(shp_path)[0] + ".cpg"
    if os.path.isfile(cpg_path):
        return None
    try:
        layer.dataProvider().setEncoding("UTF-8")
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_ensure_shapefile_encoding", error_class=type(_exc).__name__, error=True)
        return "No .cpg file found and could not override the provider encoding -- attribute values in a non-UTF-8/non-ASCII script may be garbled."
    return "No .cpg file found alongside this shapefile -- assumed UTF-8 instead of the platform default. If attribute text looks garbled, the shapefile may actually be in a different encoding (e.g. Windows-1256 for Arabic)."


_GEOJSON_TYPES = {
    "FeatureCollection", "Feature", "Point", "MultiPoint", "LineString",
    "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection",
}


def _describe_unreadable_download(path):
    """Best guess at why GDAL rejected a downloaded file, from its first bytes.

    Without this, a URL that serves the wrong content fails with only "Invalid layer".
    For example, a GitHub /blob/ page URL returns HTML instead of the raw file, and an
    API may return an error JSON or a zip. The model then has nothing to correct
    against. Reported live (2026-09-24, QGIS 4.2.2): "Invalid layer:
    C:\\...\\Temp\\tmp_2kgn_72.geojson" after a URL load, with no hint of the cause.

    Only returns a short classification plus, for JSON, up to 5 top-level key names.
    It never includes body content. The result goes to the model as a tool error and
    is not logged. Returns None if nothing recognizable was found."""
    import json
    import os

    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    if size == 0:
        return "The downloaded file is empty."
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith(b"pk\x03\x04"):
        return ("The download is a zip archive, not a single geodata file. Load a direct link "
                "to the file inside it, or a URL that serves the file itself.")
    if text.startswith((b"<!doctype html", b"<html")) or b"<html" in text[:512]:
        return ("The URL returned an HTML web page, not geodata. For GitHub, use the "
                "raw.githubusercontent.com link (the 'Raw' button), not the /blob/ page URL. "
                "For other sites, use the direct download link.")
    if text.startswith((b"<?xml", b"<")):
        return ("The URL returned XML that GDAL could not read as a layer. It may be a "
                "server error/exception report rather than data.")
    if text.startswith((b"{", b"[")):
        if size > 5 * 1024 * 1024:
            return None
        try:
            with open(path, "rb") as f:
                doc = json.loads(f.read().decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            return "The download looks like JSON but is not valid JSON (possibly truncated)."
        if isinstance(doc, dict) and doc.get("type") in _GEOJSON_TYPES:
            if doc.get("type") == "FeatureCollection" and not doc.get("features"):
                return "The download is a GeoJSON FeatureCollection with no features."
            return None
        if isinstance(doc, dict):
            keys = ", ".join(sorted(str(k)[:40] for k in doc)[:5])
            return (f"The download is JSON but not GeoJSON (no FeatureCollection/Feature/geometry "
                    f"'type'). Top-level keys: {keys or 'none'}. It may be an API error response "
                    f"or a wrapper around the real data URL.")
        return "The download is a JSON array, not a GeoJSON object."
    return None


# Raster file types opened with QgsRasterLayer. rc42 added .vrt .hgt .bil .dem .grd (previously only the first nine, so a VRT or an
# SRTM .hgt was tried as a vector and reported "Invalid layer"). Additive: every earlier extension is still here.
RASTER_EXTENSIONS = (".tif", ".tiff", ".geotiff", ".img", ".asc", ".jp2", ".png", ".jpg", ".jpeg", ".vrt", ".hgt", ".bil", ".dem", ".grd",
                     # Package C: formats GDAL reads as rasters when the build has the driver (ECW and MrSID often do not; then the layer is
                     # reported invalid as before). NetCDF and GRIB can also be meshes: see MESH_EXTENSIONS.
                     ".ecw", ".sid", ".nc", ".grb", ".grb2", ".grib", ".grib2", ".hdf", ".h5")
# Tried with the MDAL mesh provider when the file has no raster bands (a NetCDF/GRIB holding an unstructured mesh) or is a mesh-only format.
MESH_EXTENSIONS = (".nc", ".grb", ".grb2", ".grib", ".grib2", ".2dm", ".slf")


_ZIP_MEMBER_RANK = {".gpkg": 4, ".shp": 3, ".geojson": 2, ".kml": 1}
_ZIP_MEMBER_SKIP = ("clipping_boundary", "readme", "license", "licence", "metadata", "config")


def zip_geodata_members(local_path):
    """The geodata files inside a .zip, best first, as the names GDAL's /vsizip/ takes. [] when it cannot be read or holds none. Pure file read, no QGIS.

    A HOT OpenStreetMap export zip (HDX 'hotosm_<iso>_health_facilities_*_geojson.zip') holds the data file (health_facilities.geojson or .gpkg, checked against the live HDX files 2026-12-18) next to README.txt, config.yaml and a 110 KB
    metadata.json, so opening the bare archive leaves GDAL with several candidates and it reports the layer invalid (Alaa's run of the 2026-12-18 build: 'The download is a zip archive, not a single geodata file').
    Choosing the one data file and opening it by its inner name is the fix. Boundary, readme and licence files and folder entries are never chosen; a GeoPackage beats a
    shapefile beats GeoJSON beats KML, and points beat other geometries when the name says so."""
    import zipfile
    try:
        with zipfile.ZipFile(local_path) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
    except (OSError, zipfile.BadZipFile):
        return []
    candidates = []
    for n in names:
        base = n.lower().rsplit("/", 1)[-1]
        rank = _ZIP_MEMBER_RANK.get("." + base.rsplit(".", 1)[-1]) if "." in base else None
        if rank and not any(k in base for k in _ZIP_MEMBER_SKIP):
            candidates.append((rank, base, n))
    admin = sum(1 for _r, base, _n in candidates if _ADMIN_LEVEL_MEMBER.search(base)) >= 2
    return [n for _k, n in sorted(((-rank, _admin_member_order(base) if admin else (0 if "point" in base else 1)), n) for rank, base, n in candidates)]


# An OCHA COD-AB archive (HDX 'cod-ab-<iso>', e.g. yem_admin_boundaries.geojson.zip) holds one polygon file per admin level next to a points file (one point per unit of every
# level) and a lines file. rc24 four-row rerun (2026-12-23, row C30, request t3): "points beat other geometries" opened the points file for a request for the Yemen boundaries,
# so the 'boundaries' layer was 358 points of levels 0 to 2. In such an archive the polygon files come first, admin 1 before admin 2, 0 and the deeper levels.
_ADMIN_LEVEL_MEMBER = re.compile(r"adm(?:in)?[ _-]?(\d)(?!\d)")
_ADMIN_LEVEL_ORDER = {1: 0, 2: 1, 0: 2}


def _admin_member_order(base):
    """Sort key of a member of an admin-boundary archive: the admin polygon files by level (1, 2, 0, then deeper), the points and lines files last. Pure."""
    if re.search(r"point|line", base):
        return 9
    level = _ADMIN_LEVEL_MEMBER.search(base)
    return _ADMIN_LEVEL_ORDER.get(int(level.group(1)), 3) if level else 5


def zip_member_named(local_path, wanted):
    """The member of a .zip whose file name, with or without its extension, is `wanted` (case-insensitive), or None. Lets the caller open another data file of
    an archive than the one chosen by default (sublayer=...). Pure file read."""
    want = str(wanted or "").strip().lower()
    if not want:
        return None
    for member in zip_geodata_members(local_path):
        base = member.lower().rsplit("/", 1)[-1]
        if want in (base, base.rsplit(".", 1)[0]):
            return member
    return None


def zip_archive_note(local_path, opened_member):
    """'This zip holds N data files (...); 'x' was opened ...' when an archive holds more than one data file, else None. Pure file read."""
    members = zip_geodata_members(local_path)
    if len(members) < 2:
        return None
    short = [m.rsplit("/", 1)[-1] for m in members]
    opened = str(opened_member or members[0]).rsplit("/", 1)[-1]
    return (f"This zip holds {len(short)} data files ({', '.join(short[:12])}{', ...' if len(short) > 12 else ''}); '{opened}' was opened. "
            "If the person wanted another one (another admin level, the points or the lines), load it again with that file's name as sublayer (load_hdx_resource: file_in_archive).")


def archive_source(local_path, ext, member=None):
    """OGR source string for a file: a .zip is read in place through GDAL's /vsizip/ (a zipped shapefile or GeoPackage opens without
    unzipping to disk, read-only, so a hostile archive cannot write anywhere); a .kmz is tried as itself first because the KML
    drivers read it directly. Everything else is the path unchanged. Added rc42 (coverage audit 2026-10-14, 'open a zipped
    shapefile'); before it a .zip was sent to the vector reader as a plain file and reported invalid. When the zip holds more than one file the
    best geodata file is named inside the archive (zip_geodata_members); a zip with one member, or none this can pick, is opened as before."""
    if ext == ".zip" and not str(local_path).startswith("/vsi"):
        base = "/vsizip/" + str(local_path).replace("\\", "/")
        if member:
            return f"{base}/{member}"
        members = zip_geodata_members(local_path)
        return f"{base}/{members[0]}" if members else base
    return local_path


def _keep_downloaded_archive(local_path, source, layer_name=None):
    """(source, None) for a layer made from a DOWNLOADED zip, read from a kept copy, or (None, reason). See _kept_downloads.keep_archive.

    History: added 2026-12-18 after the 4,199 HOT health facilities counted 0 in every governorate (tests/test_l1_yemen_chat_path_live.py): the
    layer read /vsizip/ of a zip the caller then deleted. That version still fell back to the deleted zip whenever unpacking failed, went over
    the 2 GiB cap or did not find the member (register R01/A04, 1.20.1); it now keeps the zip itself in those cases, and fails instead of
    pointing into the temporary download."""
    from . import _kept_downloads as kd
    return kd.keep_archive(local_path, source, layer_name, _MAX_UNPACKED_BYTES)


def _other_sublayers_note(layer):
    """When a vector file holds several layers, say so: the first was opened and the user may have meant another (coverage audit
    2026-10-14, 'choose one layer inside a multi-layer container'). Never raises; None when there is nothing to add."""
    try:
        subs = layer.dataProvider().subLayers() if layer.isValid() else []
        names = [str(s).split("!!::!!")[1] for s in subs if len(str(s).split("!!::!!")) > 1]
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_other_sublayers_note", error_class=type(_exc).__name__, error=True)
        return None
    if len(names) < 2:
        return None
    return (f"This file holds {len(names)} layers ({', '.join(names[:12])}{', ...' if len(names) > 12 else ''}); "
            f"the first was opened. Ask for another by name (sublayer=...) if you meant a different one.")


@register_tool("add_layer_from_path", "Load vector or raster file from a local path or remote URL (e.g. a GeoJSON download link).", {"type": "object", "properties": {"file_path": {"type": "string"}, "layer_name": {"type": "string"}, "sublayer": {"type": "string", "description": "name of ONE layer/table inside a multi-layer file (GeoPackage, FileGDB, KML, GPX, SpatiaLite), or of one data file inside a .zip (e.g. yem_admin2); omit to open the first and be told what else the file holds"}}, "required": ["file_path"]},
    # QGIS-vocabulary audit 2026-10-14 (docs/QGIS_COVERAGE_GAP_ANALYSIS_2026-10-14.md): the foundation tools had NO alias at all and were found
    # only through accidental word overlap with their names and descriptions, which is what broke in rc23. Plain phrases, as people say them.
    keywords=[
        "add the shapefile", "add a shapefile", "add the geopackage", "import the gpx", "import the kml", "import the geojson",
        "import the file", "import the shapefile", "open the file", "load the file", "open the shapefile", "load the shapefile",
        "add the raster", "load the raster", "add the dem", "open the geotiff", "load the geojson", "add the geojson",
        "add the gpx", "add the kml", "add this file", "load this file", ".shp", ".gpkg", ".geojson", ".tif", ".kml", ".gpx",
        "from this url", "from the url", "download link", "create layer for", "add a layer", "add layer", "load a layer",
        "load layer", "open a layer", "zipped shapefile", "zip file", "zipped file", "open the zip", "load the zip", ".zip",
        ".kmz", "kmz file", "table from the geopackage", "table of the geopackage", "layer from the geopackage",
        "layer inside the geopackage", "one layer of the file",
    ],
)
def add_layer_from_path(file_path, layer_name=None, source_label=None, sublayer=None):
    """source_label is the original URL when agent_orchestrator.py has already downloaded
    it and file_path is the local temp copy. Without it, the default layer name and
    error messages came from the temp file ("tmp_2kgn_72") instead of the URL the model
    asked for. It is not in the tool schema, so the model can't set it: the dispatcher
    filters args to schema properties."""
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    import os

    # Downloads here if called directly with a URL (e.g. in tests, or outside the
    # agent). When dispatched through agent_orchestrator.py's two-phase handling, file_path has
    # already been swapped to a local temp path there, so this is a no-op.
    try:
        local_path, is_temp = _prefetch_url_to_temp(file_path)
    except Exception as e:
        return {"error": f"Download failed: {e}"}
    try:
        if not is_temp and not os.path.exists(local_path):
            return {"error": f"File not found: {file_path}"}

        label = source_label or file_path
        downloaded = is_temp or bool(source_label)
        clean_path = label.split("?")[0]
        name = layer_name or os.path.splitext(os.path.basename(clean_path.rstrip("/")))[0] or "layer"
        ext = os.path.splitext(clean_path)[1].lower()
        raster_exts = set(RASTER_EXTENSIONS)

        encoding_note = None
        sublayer_note = None
        # R01 (1.20.1): a downloaded file is copied to the kept-downloads folder BEFORE the layer is made, and the layer reads that copy. The
        # temporary download is deleted after this call (the finally below, or the two-phase caller), so a layer built on it lost its file and
        # read zero features once OGR/GDAL reopened it (native Linux, Baron's audit A01). A zip is kept by _keep_downloaded_archive below.
        from . import _kept_downloads as kd
        read_path = local_path
        kept = None
        if downloaded and ext != ".zip":
            kept, keep_reason = kd.keep_file(local_path, name, ext=ext or None)
            if kept is None:
                return {"error": f"{kd.KEEP_FAILED} ({keep_reason})"}
            read_path = kept
        if ext in raster_exts or ext in MESH_EXTENSIONS:
            layer = QgsRasterLayer(read_path, name) if ext in raster_exts else None
            if ext in MESH_EXTENSIONS and (layer is None or not layer.isValid() or layer.bandCount() == 0):
                mesh = QgsMeshLayer(read_path, name, "mdal")
                if mesh.isValid() or layer is None:
                    layer = mesh
        else:
            member = zip_member_named(local_path, sublayer) if ext == ".zip" and sublayer else None      # sublayer names a FILE inside the zip (PLAN-113)
            source = archive_source(read_path, ext, member)
            if ext == ".zip" and source.startswith("/vsizip/"):
                sublayer_note = zip_archive_note(local_path, source.rsplit("/", 1)[-1])
            if downloaded and ext == ".zip":
                source, keep_reason = _keep_downloaded_archive(local_path, source, name)
                if source is None:
                    return {"error": f"{kd.KEEP_FAILED} ({keep_reason})"}
                kept = source
            layer = QgsVectorLayer(source, name, "ogr")
            if layer_name is None and source != read_path and layer.isValid():
                layer.setName(os.path.splitext(os.path.basename(clean_path.rstrip("/")))[0] or "layer")
            if sublayer and not member:
                layer = QgsVectorLayer(f"{source}|layername={sublayer}", layer_name or str(sublayer), "ogr")
            elif not sublayer_note:
                sublayer_note = _other_sublayers_note(layer)
            if ext == ".shp":
                encoding_note = _ensure_shapefile_encoding(layer, read_path)

        if not layer.isValid():
            error = f"Invalid layer: {label}"
            if downloaded:
                reason = _describe_unreadable_download(local_path)
                error += f" -- {reason}" if reason else " -- the downloaded file could not be read as a vector or raster layer."
                kd.drop_kept(kept)
            return {"error": error}
        if downloaded and kd.reads_path(layer.source(), local_path):
            # Last check before success (R01): the caller deletes local_path next, so a layer still reading it would lose its data.
            kd.drop_kept(kept)
            return {"error": f"Internal check failed: the layer from {label} still reads the temporary download, so it was not added."}

        QgsProject.instance().addMapLayer(layer)
        result = {"success": True, "layer_name": layer.name()}
        if encoding_note:
            result["encoding_note"] = encoding_note
        if sublayer_note:
            result["sublayer_note"] = sublayer_note
        if ext in _SPATIALITE_EXTS:
            spatial_index_note = _ensure_spatialite_index(layer)
            if spatial_index_note:
                result["spatial_index_note"] = spatial_index_note
        return result
    finally:
        if is_temp:
            with contextlib.suppress(OSError):
                os.remove(local_path)


# Ordered by confidence -- checked in this order, first exact (case-insensitive)
# name match wins. Bare "x"/"y" are last resort since those names are common
# for non-coordinate columns too; only used when nothing more specific matches.
_LAT_NAME_PRIORITY = ["latitude", "lat", "y"]
_LON_NAME_PRIORITY = ["longitude", "long", "lon", "lng", "x"]
_WKT_NAME_PRIORITY = ["wkt", "geom", "geometry", "the_geom"]


def _sniff_csv_header(file_path, delimiter=","):
    """Reads just the first row of a CSV for its column names. Deliberately
    doesn't use pandas (unlike the file-attachment preview elsewhere) so
    geometry-column auto-detection still works even when that optional
    dependency isn't installed, or when the CSV wasn't attached through the
    chat UI at all (e.g. the user just names a path in a message)."""
    import csv
    with open(file_path, encoding="utf-8-sig", errors="ignore", newline="") as f:
        reader = csv.reader(f, delimiter=delimiter)
        return next(reader, [])


def _sniff_excel_header(file_path, sheet_name=None):
    """Reads just the column names of an Excel sheet -- the Excel analogue of
    _sniff_csv_header, needed so geometry-column auto-detection covers Excel
    too (it previously only ran for CSV, so a spreadsheet with lat/lon
    columns was always loaded as a plain non-spatial table). Requires
    pandas/openpyxl -- these are optional, qpip-managed dependencies."""
    import pandas as pd
    # sheet_name=None is a pandas special case meaning "read every sheet into
    # a dict" -- pass 0 (first sheet) instead when none was specified.
    df = pd.read_excel(file_path, sheet_name=sheet_name or 0, nrows=0)
    return list(df.columns)


def _detect_geometry_fields(header):
    """Best-effort match against common lat/lon/WKT column naming
    conventions. Only returns a mapping when a name matches exactly
    (case-insensitively) -- ambiguous headers are left for the caller to
    resolve explicitly (FIELD_SUGGESTION) rather than silently guessing wrong
    and creating a mislocated layer."""
    lower_map = {str(h).strip().lower(): h for h in header}

    for name in _WKT_NAME_PRIORITY:
        if name in lower_map:
            return {"wkt_field": lower_map[name]}

    lat = next((lower_map[n] for n in _LAT_NAME_PRIORITY if n in lower_map), None)
    lon = next((lower_map[n] for n in _LON_NAME_PRIORITY if n in lower_map), None)
    if lat and lon:
        return {"x_field": lon, "y_field": lat}
    return None


def _validate_wgs84_coordinates(x_values, y_values):
    """Pure Python, no QGIS needed -- sanity-checks a sample of x/y values
    against valid WGS84 longitude/latitude ranges before a point layer is
    built from them. Catches a common, otherwise-silent failure mode: an
    auto-detected or manually-specified x_field/y_field pair that's actually
    swapped, or pointed at the wrong columns entirely -- which would
    otherwise build a layer that loads without any error and just plots
    every point in the wrong place. Only meaningful for EPSG:4326 (the
    default and overwhelmingly common case); the caller skips this for any
    other CRS since valid ranges vary."""
    if not x_values or not y_values:
        return None
    pairs = list(zip(x_values, y_values, strict=False))
    bad = [(x, y) for x, y in pairs if not (-180 <= x <= 180 and -90 <= y <= 90)]
    if len(bad) > len(pairs) / 2:
        return (
            f"{len(bad)}/{len(pairs)} sampled coordinate pairs are outside valid WGS84 "
            f"longitude/latitude ranges (e.g. x={bad[0][0]}, y={bad[0][1]}) -- x_field/y_field may "
            "be swapped, pointed at the wrong columns, or the data isn't in EPSG:4326 degrees "
            "(pass the correct crs if it's already projected, e.g. UTM meters)."
        )
    return None


def _sample_xy_values(file_path, ext, x_field, y_field, delimiter, sheet_name, limit=20):
    """Reads up to `limit` (x, y) pairs directly from the source file, for
    _validate_wgs84_coordinates -- deliberately independent of the QGIS
    layer-loading path below so the sanity check runs BEFORE a layer is
    actually built, not after. Any read failure just yields an empty sample
    (validation is skipped, not treated as fatal -- this is a heuristic
    safety net, not a required step)."""
    xs, ys = [], []
    try:
        if ext == ".csv":
            import csv
            with open(file_path, encoding="utf-8-sig", errors="ignore", newline="") as f:
                reader = csv.DictReader(f, delimiter=delimiter)
                for i, row in enumerate(reader):
                    if i >= limit:
                        break
                    try:
                        xs.append(float(row[x_field]))
                        ys.append(float(row[y_field]))
                    except (KeyError, TypeError, ValueError):
                        continue
        else:
            import pandas as pd
            df = pd.read_excel(file_path, sheet_name=sheet_name or 0, nrows=limit)
            for _, row in df.iterrows():
                try:
                    xs.append(float(row[x_field]))
                    ys.append(float(row[y_field]))
                except (KeyError, TypeError, ValueError):
                    continue
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_sample_xy_values", error_class=type(_exc).__name__, error=True)
        return [], []
    return xs, ys


def _qvariant_type_for_dtype(dtype):
    """Maps a pandas column dtype to the closest QVariant field type, for
    building a QgsFields schema out of a DataFrame. Falls back to String for
    anything not clearly numeric/boolean/datetime -- safe default, since
    QGIS can always display a value as text even if a tighter type would
    have been possible.

    Uses pandas' own is_*_dtype predicates rather than raw np.issubdtype --
    confirmed live that np.issubdtype raises TypeError on pandas' newer
    extension dtypes (e.g. the Arrow-backed/nullable string dtype), which
    aren't plain numpy dtypes at all. pandas' predicates handle both numpy
    and pandas extension dtypes correctly."""
    import pandas as pd
    if pd.api.types.is_bool_dtype(dtype):
        return QMetaType.Type.Bool
    if pd.api.types.is_integer_dtype(dtype):
        return QMetaType.Type.LongLong
    if pd.api.types.is_float_dtype(dtype):
        return QMetaType.Type.Double
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return QMetaType.Type.QDateTime
    return QMetaType.Type.QString


def _load_excel_as_geometry_layer(file_path, name, sheet_name, x_field, y_field, wkt_field, crs):
    """Builds a real in-memory point/geometry QGIS layer from an Excel
    sheet's x/y or WKT column(s) -- the Excel analogue of the CSV path's
    'delimitedtext' provider, which can't be reused here since it expects a
    plain-text CSV, not an Excel binary file. Reads the full sheet via
    pandas rather than QGIS's OGR Excel driver so attribute typing can be
    inferred from pandas dtypes and geometries built explicitly per row."""
    try:
        import pandas as pd
    except ImportError:
        return {"error": "pandas and openpyxl are required to load Excel geometry columns. Install via qpip, or in the OSGeo4W Shell: python -m pip install pandas openpyxl"}

    try:
        df = pd.read_excel(file_path, sheet_name=sheet_name or 0)
    except Exception as e:
        return {"error": f"Could not read Excel file: {e}"}

    missing = [c for c in (x_field, y_field, wkt_field) if c and c not in df.columns]
    if missing:
        return {"error": f"Column(s) not found in sheet: {missing}. Available columns: {list(df.columns)}"}

    geom_field_names = {f for f in (x_field, y_field, wkt_field) if f}
    attr_cols = [c for c in df.columns if c not in geom_field_names]

    if wkt_field:
        wkb_geom_type = None
        for val in df[wkt_field]:
            if isinstance(val, str) and val.strip():
                probe = QgsGeometry.fromWkt(val)
                if not probe.isNull():
                    wkb_geom_type = QgsWkbTypes.displayString(probe.wkbType())
                    break
        if wkb_geom_type is None:
            return {"error": f"No valid WKT geometry found in column '{wkt_field}'."}
        uri = f"{wkb_geom_type}?crs={crs}"
    else:
        uri = f"Point?crs={crs}"

    layer = QgsVectorLayer(uri, name, "memory")
    if not layer.isValid():
        return {"error": f"Could not create a memory layer for '{name}' (uri: {uri})."}
    provider = layer.dataProvider()
    provider.addAttributes([QgsField(str(col), _qvariant_type_for_dtype(df[col].dtype)) for col in attr_cols])
    layer.updateFields()

    features = []
    skipped = 0
    for _, row in df.iterrows():
        geom = None
        if wkt_field:
            val = row[wkt_field]
            if isinstance(val, str) and val.strip():
                g = QgsGeometry.fromWkt(val)
                if not g.isNull():
                    geom = g
        else:
            try:
                x, y = float(row[x_field]), float(row[y_field])
                # An empty spreadsheet cell reads as NaN, which float() accepts: that built a point with NaN coordinates instead of skipping the row.
                geom = QgsGeometry.fromPointXY(QgsPointXY(x, y)) if math.isfinite(x) and math.isfinite(y) else None
            except (TypeError, ValueError):
                geom = None

        if geom is None:
            skipped += 1
            continue

        feat = QgsFeature(layer.fields())
        feat.setGeometry(geom)
        for col in attr_cols:
            val = row[col]
            if pd.isna(val):
                val = None
            elif hasattr(val, "isoformat"):
                val = val.isoformat()
            feat.setAttribute(str(col), val)
        features.append(feat)

    if not features:
        return {"error": "No valid geometries could be built from the given field(s) -- check x_field/y_field/wkt_field point to the right columns."}

    provider.addFeatures(features)
    layer.updateExtents()
    return {"layer": layer, "skipped_rows": skipped, "total_rows": len(df)}


def _detect_geometry_columns(file_path, ext, delimiter, sheet_name):
    """(detected coordinate columns or None, early result or None). The early result is an error, or the FIELD_SUGGESTION that lists the columns when
    none can be told confidently. Split out of load_tabular_data_as_layer (LR-21, no behaviour change)."""
    try:
        header = _sniff_csv_header(file_path, delimiter) if ext == ".csv" else _sniff_excel_header(file_path, sheet_name)
    except ImportError:
        return None, {"error": "pandas and openpyxl are required to read Excel files. Install via qpip, or in the OSGeo4W Shell: python -m pip install pandas openpyxl"}
    except Exception as e:
        return None, {"error": f"Could not read file header: {e}"}
    detected = _detect_geometry_fields(header)
    if detected:
        return detected, None
    if header:
        return None, {
            "status": "FIELD_SUGGESTION",
            "message": (
                "Couldn't confidently auto-detect coordinate columns for a point layer. Call "
                "again with x_field/y_field (or wkt_field) set to one of the columns below to "
                "create a point layer, or call again with as_table=true to load the FULL "
                "file as a non-spatial attribute table instead."
            ),
            "columns": header,
        }
    return None, None


def _open_tabular_layer(file_path, ext, name, sheet_name, x_field, y_field, wkt_field, crs, delimiter):
    """(layer, None), or (None, the error result) when the Excel geometry loader fails. Which loader runs depends on the columns given. Split out
    of load_tabular_data_as_layer (LR-21, no behaviour change)."""
    if ext in (".xlsx", ".xls") and (wkt_field or (x_field and y_field)):
        excel_res = _load_excel_as_geometry_layer(file_path, name, sheet_name, x_field, y_field, wkt_field, crs)
        if "error" in excel_res:
            return None, excel_res
        return excel_res["layer"], None
    if wkt_field or (x_field and y_field):
        from qgis.PyQt.QtCore import QUrl, QUrlQuery
        url = QUrl.fromLocalFile(file_path)
        query = QUrlQuery()
        query.addQueryItem("type", "csv")
        query.addQueryItem("delimiter", delimiter)
        if wkt_field:
            query.addQueryItem("wktField", wkt_field)
        else:
            query.addQueryItem("xField", x_field)
            query.addQueryItem("yField", y_field)
        query.addQueryItem("crs", crs)
        url.setQuery(query)
        return QgsVectorLayer(url.toString(), name, "delimitedtext"), None
    path_spec = file_path
    if ext in (".xlsx", ".xls") and sheet_name:
        path_spec = f"{file_path}|layername={sheet_name}"
    return QgsVectorLayer(path_spec, name, "ogr"), None


def _already_loaded_result(layer):
    """The "nothing was added" result when the project already holds a layer of this name from the same source, else None. Split out of
    load_tabular_data_as_layer (LR-21, no behaviour change).

    1.18.2 hand test D5 (2026-10-26): the same CSV was loaded three times in one turn until the loop guard stopped it. Each call silently added
    another copy and said "success", so the model never learned the table was already there. A second identical load now adds nothing and says so.

    rc9 Windows run, row C1 (2026-11-28): the guard answered 'already loaded' correctly, then the model called again with layer_name 'smoke_inform_2' and got a second copy, because the
    guard only looked at layers of the SAME NAME. The source string carries the file and the coordinate fields, so the same source under any name is the same table."""
    for existing in QgsProject.instance().mapLayers().values():
        if existing.source() == layer.source():
            return {
                "success": True,
                "already_loaded": True,
                "layer_name": existing.name(),
                "feature_count": existing.featureCount(),
                "is_spatial": existing.isSpatial(),
                "note": f"'{existing.name()}' is already in the project from this file; nothing was added. Use that layer.",
            }
    return None


@register_tool(
    "load_tabular_data_as_layer",
    "Load the FULL contents of a CSV or Excel (.xlsx/.xls) file as a real QGIS layer -- not a "
    "preview or a summary. Use this whenever the user has attached, downloaded, or referenced a "
    "spreadsheet/CSV file and wants the actual data in the project, not just a description of it. "
    "If the file has coordinate columns (e.g. latitude/longitude) or a WKT geometry column, pass "
    "x_field/y_field or wkt_field to create a real point/geometry layer; if omitted, this tool "
    "tries to auto-detect common column names on its own (for both CSV and Excel) and reports what "
    "it used -- if it can't confidently guess, it returns FIELD_SUGGESTION with the real column "
    "names instead of guessing wrong. A file with no coordinate columns (a forecast, survey or 3W table) is "
    "loaded as a plain non-spatial attribute table by passing as_table=true; omitting the coordinate arguments "
    "alone just returns the suggestion again.",
    {
        "type": "object",
        "properties": {
            "file_path": {"type": "string", "description": "Absolute path to the .csv/.xlsx/.xls file."},
            "layer_name": {"type": "string"},
            "x_field": {"type": "string", "description": "Longitude/X column name."},
            "y_field": {"type": "string", "description": "Latitude/Y column name."},
            "wkt_field": {"type": "string", "description": "Column containing WKT geometry strings."},
            "sheet_name": {"type": "string", "description": "Sheet name for Excel files with multiple sheets. Defaults to the first sheet."},
            "crs": {"type": "string", "description": "CRS of x_field/y_field coordinates. Defaults to EPSG:4326."},
            "delimiter": {"type": "string", "description": "CSV field delimiter. Defaults to ','."},
            "as_table": {"type": "boolean", "description": "true: load as a plain attribute table with no geometry (a forecast, survey or 3W file). Skips coordinate detection."},
        },
        "required": ["file_path"],
    },

    keywords=[
        "survey results in", "load the csv", "import the csv", "the csv with the", "results in smoke", "spreadsheet of",
        # HT-3 (2026-11-23): a request that names a table file (".../msna_fixture.csv") got the survey tool but no way to load the file, so the model could not
        # aggregate what it could not open. A file extension in the request now offers this loader, whatever the verb.
        ".csv", ".xlsx", ".xls",
    ],
)
def load_tabular_data_as_layer(file_path, layer_name=None, x_field=None, y_field=None, wkt_field=None, sheet_name=None, crs="EPSG:4326", delimiter=",",
                               as_table=False):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    import os
    if not os.path.exists(file_path):
        return {"error": f"File not found: {file_path}"}

    ext = os.path.splitext(file_path)[1].lower()
    if ext not in (".csv", ".xlsx", ".xls"):
        return {"error": f"Unsupported file type '{ext}' for this tool -- use add_layer_from_path for other vector/raster formats."}

    name = layer_name or os.path.splitext(os.path.basename(file_path))[0] or "layer"
    auto_detected = None

    if not (x_field or y_field or wkt_field or as_table):
        detected, early = _detect_geometry_columns(file_path, ext, delimiter, sheet_name)
        if early:
            return early
        if detected:
            x_field = detected.get("x_field")
            y_field = detected.get("y_field")
            wkt_field = detected.get("wkt_field")
            auto_detected = detected

    if x_field and y_field and crs.upper() == "EPSG:4326":
        xs, ys = _sample_xy_values(file_path, ext, x_field, y_field, delimiter, sheet_name)
        coord_warning = _validate_wgs84_coordinates(xs, ys)
        if coord_warning:
            return {"error": coord_warning}

    try:
        layer, early = _open_tabular_layer(file_path, ext, name, sheet_name, x_field, y_field, wkt_field, crs, delimiter)
        if early:
            return early

        if not layer.isValid():
            return {"error": f"Could not load '{file_path}' as a layer -- check the file and field names are correct."}

        # 1.18.2 hand test D5 (2026-10-26): the same CSV was loaded three times in one turn until the loop guard stopped it. Each call
        # silently added another copy and said "success", so the model never learned the table was already there. A second identical
        # load now adds nothing and says so.
        already = _already_loaded_result(layer)
        if already:
            return already

        QgsProject.instance().addMapLayer(layer)
        if layer.isSpatial():
            with contextlib.suppress(Exception):
                from .output_style import style_points_default
                if layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry:
                    style_points_default(layer)   # one consistent point look instead of a random default colour
                    from .output_style import style_auto_labels
                    style_auto_labels(layer)      # facility names when the layer is small enough to read
        result = {
            "success": True,
            "layer_name": layer.name(),
            "feature_count": layer.featureCount(),
            "is_spatial": layer.isSpatial(),
        }
        if auto_detected:
            result["auto_detected_geometry"] = auto_detected
        return result
    except Exception as e:
        return {"error": f"Failed to load '{file_path}': {e}"}


@register_tool(
    "apply_labels",
    "Apply text labels to a vector layer, either from a single field (target_field) or a QGIS "
    "expression combining multiple fields/literals (expression) -- e.g. a governorate name, P-code, "
    "and a count combined into one label like \"Sa'dah [YE22 | 4 Orgs]\" via "
    "\"adm1_name || ' [' || adm1_pcode || ' | ' || org_count || ' Orgs]'\" -- instead of hand-writing "
    "QgsPalLayerSettings code via execute_pyqgis_script for a combined label. Pass exactly one of "
    "target_field/expression. Applies a white text halo/buffer by default so labels stay legible over "
    "dense polygons or dark rasters, and -- for point layers -- an 8-position ordered placement with "
    "collision avoidance instead of an arbitrary single position.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "target_field": {"type": "string", "description": "A single field to label from. Omit if using expression instead."},
            "expression": {"type": "string", "description": "A QGIS expression combining multiple fields/literals into one label. Omit if using target_field instead."},
            "font_size": {"type": "number", "description": "Label text point size. Defaults to 10 -- pass a larger value for higher-hierarchy features (e.g. a capital vs. a village) and a smaller one for dense point layers."},
            "priority": {"type": "number", "description": "PAL anti-collision priority, 0 (lowest) to 10 (highest). Defaults to 5. Higher-priority labels win when two labels would otherwise overlap."},
        },
        "required": ["layer_name"],
    },
    keywords=[
        "with their names", "as labels", "with the names as labels", "label of the minutes", "with a label", "with the camp names", "with the town names",
        "put the names", "show the names", "names on the map", "write the names", "name next to", "label each",
        "show the name of each",
    ],
)
def apply_labels(layer_name, target_field=None, expression=None, font_size=10, priority=5):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    if not target_field and not expression:
        return {"error": "Pass either target_field or expression."}
    if target_field and expression:
        return {"error": "Pass only one of target_field or expression, not both."}

    # Validate the label source BEFORE constructing any QGIS style objects below, so a
    # bad expression/missing field returns cleanly without partially building (and
    # discarding) a QgsPalLayerSettings/QgsTextFormat pair.
    if expression:
        blocked = screen_expression(expression)
        if blocked:
            return {"error": blocked}
        parsed = QgsExpression(expression)
        if parsed.hasParserError():
            return {"error": f"Invalid expression: {parsed.parserErrorString()}"}
        label_source = f"expression '{expression}'"
    else:
        field_names = [f.name() for f in layer.fields()]
        if target_field not in field_names:
            return {"error": f"Field '{target_field}' not found on layer '{layer_name}'. Available fields: {field_names}"}
        label_source = f"field '{target_field}'"

    settings = QgsPalLayerSettings()
    text_format = QgsTextFormat()
    if QFont is not None:
        with contextlib.suppress(Exception):
            text_format.setFont(QFont("Source Sans 3", int(font_size)))
    text_format.setColor(QColor("#1C1C1E"))
    text_format.setSize(font_size)

    # OGC SE 1.1.0-style halo/buffer -- 0.8mm, 80%-opacity white, round join -- so labels
    # stay legible over dense polygon fills or dark satellite/hillshade rasters instead of
    # sitting directly on top of them with no contrast separation.
    buffer_settings = QgsTextBufferSettings()
    buffer_settings.setEnabled(True)
    buffer_settings.setSize(0.8)
    buffer_settings.setSizeUnit(QgsUnitTypes.RenderUnit.RenderMillimeters)
    buffer_settings.setColor(QColor(255, 255, 255, 204))
    buffer_settings.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    text_format.setBuffer(buffer_settings)
    settings.setFormat(text_format)

    settings.priority = priority
    settings.obstacleSettings().setIsObstacle(True)

    # Geometry-specific placement and obstacle strategy (QGIS 4.2 cookbook)
    point_geometry = resolve_qgis_enum(QgsWkbTypes, "GeometryType", "PointGeometry")
    line_geometry = resolve_qgis_enum(QgsWkbTypes, "GeometryType", "LineGeometry")
    polygon_geometry = resolve_qgis_enum(QgsWkbTypes, "GeometryType", "PolygonGeometry")

    if point_geometry is not None and layer.geometryType() == point_geometry:
        ordered_positions = resolve_qgis_enum(QgsPalLayerSettings, "Placement", "OrderedPositionsAroundPoint")
        if ordered_positions is not None:
            settings.placement = ordered_positions
    elif line_geometry is not None and layer.geometryType() == line_geometry:
        curved = resolve_qgis_enum(QgsPalLayerSettings, "Placement", "Curved")
        if curved is not None:
            settings.placement = curved
    elif polygon_geometry is not None and layer.geometryType() == polygon_geometry:
        horizontal = resolve_qgis_enum(QgsPalLayerSettings, "Placement", "Horizontal")
        if horizontal is not None:
            settings.placement = horizontal
        settings.fitInPolygonOnly = True
        # For polygons, boundary obstacle prevents label suppression across adjacent areas
        poly_boundary = resolve_qgis_enum(QgsLabelObstacleSettings, "ObstacleType", "PolygonBoundary")
        if poly_boundary is not None:
            settings.obstacleSettings().setType(poly_boundary)

    # Scale-aware visibility heuristics to prevent massive label clouds
    fc = layer.featureCount() if hasattr(layer, "featureCount") else 0
    if isinstance(fc, (int, float)) and fc > 500:
        settings.scaleVisibility = True
        settings.minimumScale = 150000

    if expression:
        settings.fieldName = expression
        settings.isExpression = True
    else:
        settings.fieldName = target_field
        settings.isExpression = False

    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()

    return {
        "success": True,
        "message": f"Labels applied to '{layer_name}' using {label_source} (halo enabled, priority={priority}).",
    }


@register_tool("clip_layer", "Clip vector layer by mask layer.", {"type": "object", "properties": {"input_layer": {"type": "string"}, "mask_layer": {"type": "string"}}, "required": ["input_layer", "mask_layer"]},
    keywords=[
        "clip the", "clip layer", "cut the layer to", "crop the layer", "clip to the boundary", "clip by the boundary",
        "cut the ", "cut out", "trim the ", "crop the", "crop to",
        "cut to the",
    ],
)
def clip_layer(input_layer, mask_layer):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(input_layer)
    b = _find_layer_by_name(mask_layer)
    if a is None:
        return {"error": f"Layer '{input_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{mask_layer}' not found"}

    crs_info = verify_crs_compatibility(input_layer, mask_layer)
    res = _run_and_add(
        "native:clip",
        {"INPUT": a, "OVERLAY": b, "OUTPUT": "memory:"},
        f"{input_layer}_clipped",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    return res


@register_tool("intersect_layers", "Intersection of two vector layers.", {"type": "object", "properties": {"layer1": {"type": "string"}, "layer2": {"type": "string"}}, "required": ["layer1", "layer2"]},
    keywords=[
        "intersect the", "intersection of", "where the two layers overlap", "overlap of the", "common area of",
        "inside the flood", "that are inside the", "overlap between", "where the layers overlap",
    ],
)
def intersect_layers(layer1, layer2):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(layer1)
    b = _find_layer_by_name(layer2)
    if a is None:
        return {"error": f"Layer '{layer1}' not found"}
    if b is None:
        return {"error": f"Layer '{layer2}' not found"}

    crs_info = verify_crs_compatibility(layer1, layer2)
    res = _run_and_add(
        "native:intersection",
        {"INPUT": a, "OVERLAY": b, "OUTPUT": "memory:"},
        f"{layer1}_intersect_{layer2}",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    return res


@register_tool("union_layers", "Geometric union of two vector layers.", {"type": "object", "properties": {"layer1": {"type": "string"}, "layer2": {"type": "string"}}, "required": ["layer1", "layer2"]},
    keywords=[
        "union of", "union the", "overlay union",
    ],
)
def union_layers(layer1, layer2):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(layer1)
    b = _find_layer_by_name(layer2)
    if a is None:
        return {"error": f"Layer '{layer1}' not found"}
    if b is None:
        return {"error": f"Layer '{layer2}' not found"}

    crs_info = verify_crs_compatibility(layer1, layer2)
    res = _run_and_add(
        "native:union",
        {"INPUT": a, "OVERLAY": b, "OUTPUT": "memory:"},
        f"{layer1}_union_{layer2}",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    return res


@register_tool(
    "difference_layers",
    "Subtract one vector layer from another (A minus B) -- e.g. 'everything outside the flood "
    "zone'. Set symmetric=true for a symmetric difference (everything in A or B but not in both) "
    "instead.",
    {
        "type": "object",
        "properties": {
            "input_layer": {"type": "string", "description": "Layer to subtract from (A)."},
            "overlay_layer": {"type": "string", "description": "Layer to subtract (B)."},
            "symmetric": {"type": "boolean", "description": "True for symmetric difference. Defaults to false."},
        },
        "required": ["input_layer", "overlay_layer"],
    },
    keywords=[
        "difference of", "difference between the layers", "erase the", "cut out the", "subtract the", "everything outside",
        "remove the lake area", "cut out the area of", "take away the area",
    ],
)
def difference_layers(input_layer, overlay_layer, symmetric=False):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(input_layer)
    b = _find_layer_by_name(overlay_layer)
    if a is None:
        return {"error": f"Layer '{input_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{overlay_layer}' not found"}

    crs_info = verify_crs_compatibility(input_layer, overlay_layer)
    alg = "native:symmetricaldifference" if symmetric else "native:difference"
    suffix = "symdiff" if symmetric else "diff"
    res = _run_and_add(
        alg,
        {"INPUT": a, "OVERLAY": b, "OUTPUT": "memory:"},
        f"{input_layer}_{suffix}_{overlay_layer}",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    return res


@register_tool(
    "convex_hull",
    "Generate the convex hull polygon(s) enclosing a layer's features -- the smallest convex "
    "polygon containing all of them. Useful for catchment/coverage-area style analysis (e.g. the "
    "outer boundary of a set of service points).",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "convex hull", "smallest polygon around", "outline around the points", "hull of the",
    ],
)
def convex_hull(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _run_and_add(
        "native:convexhull",
        {"INPUT": layer, "OUTPUT": "memory:"},
        f"{layer_name}_convex_hull",
    )


@register_tool(
    "voronoi_polygons",
    "Generate Voronoi polygons (Thiessen polygons) from a point layer -- each polygon covers the "
    "area closest to its point. Common for coverage/catchment analysis (e.g. 'which points are "
    "closest to each facility').",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "buffer_percent": {"type": "number", "description": "Extends the diagram past the point extent by this percentage, to avoid clipped edge polygons. Defaults to 0."},
        },
        "required": ["layer_name"],
    },
)
def voronoi_polygons(layer_name, buffer_percent=0):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if layer.geometryType() != QgsWkbTypes.GeometryType.PointGeometry:
        return {"error": "voronoi_polygons only supports point layers."}
    return _run_and_add(
        "native:voronoipolygons",
        {"INPUT": layer, "BUFFER": buffer_percent, "OUTPUT": "memory:"},
        f"{layer_name}_voronoi",
    )


@register_tool(
    "delaunay_triangulation",
    "Generate a Delaunay triangulation from a point layer -- a mesh of non-overlapping triangles "
    "connecting the points, useful as a basis for terrain interpolation or network-like proximity "
    "analysis.",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
)
def delaunay_triangulation(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if layer.geometryType() != QgsWkbTypes.GeometryType.PointGeometry:
        return {"error": "delaunay_triangulation only supports point layers."}
    return _run_and_add(
        "native:delaunaytriangulation",
        {"INPUT": layer, "OUTPUT": "memory:"},
        f"{layer_name}_delaunay",
    )


@register_tool(
    "find_nearest_features",
    "For each feature in input_layer, find the nearest feature(s) in near_layer and join it "
    "(plus the nearest feature's attributes) -- e.g. 'nearest hospital to each village'. The 'distance' field is in the "
    "layer's own CRS units; distance_m is added in real metres (ellipsoidal) whenever those units are not metres, so use "
    "distance_m when the layers are in latitude/longitude. Creates a new layer; input_layer and near_layer are unchanged.",
    {
        "type": "object",
        "properties": {
            "input_layer": {"type": "string", "description": "Layer whose features get a nearest-match added, e.g. villages."},
            "near_layer": {"type": "string", "description": "Layer to search for the nearest feature in, e.g. hospitals."},
            "neighbors": {"type": "integer", "description": "How many nearest matches per feature. Defaults to 1."},
        },
        "required": ["input_layer", "near_layer"],
    },

    keywords=[
        "closest health centre", "closest health center", "closest clinic", "nearest clinic", "closest hospital",
        "nearest hospital", "nearest health", "closest to each", "nearest to each",
    ],
)
def find_nearest_features(input_layer, near_layer, neighbors=1):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if neighbors < 1:
        return {"error": "neighbors must be at least 1."}
    a = _find_layer_by_name(input_layer)
    b = _find_layer_by_name(near_layer)
    if a is None:
        return {"error": f"Layer '{input_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{near_layer}' not found"}

    crs_info = verify_crs_compatibility(input_layer, near_layer)
    res = _run_and_add(
        "native:joinbynearest",
        {
            "INPUT": a,
            "INPUT_2": b,
            "FIELDS_TO_COPY": [],
            "NEIGHBORS": neighbors,
            "MAX_DISTANCE": None,
            "OUTPUT": "memory:",
        },
        f"{input_layer}_nearest_{near_layer}",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    if isinstance(res, dict) and res.get("success"):
        # Self-audit round 2 (2026-10-26), the same class as the route-risk buffer in degrees: native:joinbynearest writes 'distance' in
        # the input layer's CRS units, so on an EPSG:4326 layer "distance in meters" was a number of degrees.
        res.update(_add_metre_distance(res.get("layer_name"), a))
    return res


def _add_metre_distance(result_name, source_layer):
    """Adds distance_m (ellipsoidal metres between each feature and its nearest match) to a joinbynearest result when the source CRS is
    not metric. Returns the keys to merge into the tool result (a note, or a warning when it could not be added). Never raises."""
    try:
        layer = _find_layer_by_name(result_name) if result_name else None
        if layer is None:
            return {}
        crs = source_layer.crs()
        if crs.isValid() and not crs.isGeographic() and crs.mapUnits() == Qgis.DistanceUnit.Meters:
            return {}
        names = [f.name() for f in layer.fields()]
        needed = ("feature_x", "feature_y", "nearest_x", "nearest_y")
        if any(n not in names for n in needed):
            return {"distance_warning": "'distance' is in the layer's CRS units (degrees for latitude/longitude); distance_m could not be added."}
        area = QgsDistanceArea()
        area.setSourceCrs(crs, QgsProject.instance().transformContext())
        ellipsoid = QgsProject.instance().ellipsoid()
        area.setEllipsoid(ellipsoid if ellipsoid and ellipsoid != "NONE" else "WGS84")
        from ._edit_session import add_numeric_field, edit_command
        with edit_command(layer, "Cartogen: distance in metres"):
            idx = add_numeric_field(layer, "distance_m")
            for feat in layer.getFeatures():
                values = [feat[n] for n in needed]
                if any(v is None for v in values):
                    continue
                metres = area.measureLine(QgsPointXY(values[0], values[1]), QgsPointXY(values[2], values[3]))
                layer.changeAttributeValue(feat.id(), idx, round(float(metres), 2))
        return {"distance_note": f"distance_m holds real metres; 'distance' is in the CRS units of {crs.authid()}."}
    except Exception as e:
        log_event("swallowed_exception", tag="Tools", tool="nearest_distance_m", error_class=type(e).__name__, error=True)
        return {"distance_warning": "'distance' is in the layer's CRS units (degrees for latitude/longitude); distance_m could not be added."}


@register_tool(
    "convert_to_singlepart",
    "Split multipart geometries (e.g. a MultiPolygon feature representing several separate "
    "islands) into one single-part feature per part. Useful cleanup before per-feature analysis "
    "like calculate_area or centroid, which otherwise treat all parts as one feature.",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
)
def convert_to_singlepart(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _run_and_add(
        "native:multiparttosingleparts",
        {"INPUT": layer, "OUTPUT": "memory:"},
        f"{layer_name}_singlepart",
    )


@register_tool(
    "simplify_geometry",
    "Simplify (generalize) a layer's geometries by removing vertices within tolerance of a "
    "straight line -- reduces file size/complexity for display at smaller scales or for web "
    "export. Larger tolerance means more simplification.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "tolerance": {"type": "number", "description": "Simplification tolerance in the layer's map units."},
        },
        "required": ["layer_name", "tolerance"],
    },
    keywords=[
        "simplify", "generalize", "generalise", "reduce the vertices", "reduce the number of vertices", "reduce detail",
        "less detailed", "make the boundaries simpler", "generalise the", "generalize the", "simplify the",
    ],
)
def simplify_geometry(layer_name, tolerance):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if not math.isfinite(tolerance) or tolerance <= 0:
        return {"error": "tolerance must be positive."}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    problem = degrees_value_problem(layer, tolerance, "the tolerance")
    if problem:
        return {"error": problem}
    return _run_and_add(
        "native:simplifygeometries",
        {"INPUT": layer, "METHOD": 0, "TOLERANCE": tolerance, "OUTPUT": "memory:"},
        f"{layer_name}_simplified",
    )


_STATS_KEYS = ("count", "sum", "mean", "median", "min", "max", "stdev", "range")


def _compute_field_statistics(values):
    """Pure Python, no QGIS needed -- takes a plain list of numbers (already
    extracted from a layer's features) and returns the same summary stats
    QgsStatisticalSummary would, so this logic is directly unit-testable."""
    if not values:
        return None
    n = len(values)
    total = sum(values)
    mean = total / n
    sorted_vals = sorted(values)
    mid = n // 2
    median = sorted_vals[mid] if n % 2 else (sorted_vals[mid - 1] + sorted_vals[mid]) / 2
    variance = sum((x - mean) ** 2 for x in values) / n
    return {
        "count": n,
        "sum": total,
        "mean": mean,
        "median": median,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "stdev": variance ** 0.5,
        "range": sorted_vals[-1] - sorted_vals[0],
    }


@register_tool(
    "field_statistics",
    "Compute summary statistics (count, sum, mean, median, min, max, stdev, range) for a numeric "
    "field across every feature in a layer -- a flat project-wide summary, not per-zone (use "
    "zonal_statistics for that).",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "field": {"type": "string"},
        },
        "required": ["layer_name", "field"],
    },
    keywords=[
        "count the people with the population column", "sum of the population column", "total of the pop column",
        "statistics of the", "statistics for the", "summary statistics", "basic statistics", "mean of the", "average of the",
        "sum of the", "minimum of", "maximum of", "unique values", "how many unique", "min and max",
        "average values of", "average of each column", "mean of each column", "summary of the columns", "column statistics",
        "statistics of each column", "min and max of",
    ],
)
def field_statistics(layer_name, field):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if field not in [f.name() for f in layer.fields()]:
        return {"error": f"Field '{field}' not found in '{layer_name}'"}

    # NaN would poison the sum, mean and the sort behind the median, and a bool is an int in Python but not a number in a field.
    values = [float(feat[field]) for feat in _ck.features(layer, "Vector: reading features")
              if isinstance(feat[field], (int, float)) and not isinstance(feat[field], bool) and math.isfinite(feat[field])]
    stats = _compute_field_statistics(values)
    if stats is None:
        return {"error": f"No numeric values found in field '{field}'."}
    stats["success"] = True
    stats["layer_name"] = layer_name
    stats["field"] = field
    return add_scope(stats, layer, layer.featureCount())   # R12: statistics over a filtered layer say so, with the unfiltered total


_SELECT_PREDICATES = {
    "intersects": 0, "contains": 1, "equals": 3, "touches": 4,
    "overlaps": 5, "within": 6, "crosses": 7,
}
_SELECT_METHODS = {"new": 0, "add": 1, "remove": 2, "intersect": 3}


@register_tool(
    "select_by_location",
    "Select features in target_layer based on their spatial relationship to reference_layer "
    "(e.g. select all points within a polygon boundary). Use method to combine with an existing "
    "selection instead of replacing it (e.g. 'add' after a select_by_attribute call to build up a "
    "combined selection, or 'intersect' to narrow one down).",
    {
        "type": "object",
        "properties": {
            "target_layer": {"type": "string", "description": "Layer whose features get selected."},
            "reference_layer": {"type": "string", "description": "Layer to test spatial relationship against."},
            "predicate": {
                "type": "string",
                "description": "Spatial relationship: 'intersects' (default), 'contains', 'within', 'touches', 'overlaps', 'crosses', 'equals'.",
            },
            "method": {
                "type": "string",
                "description": "'new' (default, replaces current selection), 'add', 'remove', or 'intersect' with the current selection.",
            },
        },
        "required": ["target_layer", "reference_layer"],
    },
    keywords=[
        "fall inside", "fall within", "which towns fall", "inside the flood extent", "are inside the flood", "select the villages inside", "those circles",
        "select by location", "select the points inside", "select points inside", "select features inside",
        "select features within", "select the features within", "select the features that intersect",
        "select features that intersect", "select the ones inside", "intersecting the",
        "that are over water", "that fall inside the", "that touch the", "that intersect the",
    ],
)
def select_by_location(target_layer, reference_layer, predicate="intersects", method="new"):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    predicate_val = _SELECT_PREDICATES.get((predicate or "intersects").lower())
    if predicate_val is None:
        return {"error": f"Unknown predicate '{predicate}'. Use one of: {list(_SELECT_PREDICATES)}"}
    method_val = _SELECT_METHODS.get((method or "new").lower())
    if method_val is None:
        return {"error": f"Unknown method '{method}'. Use one of: {list(_SELECT_METHODS)}"}

    a = _find_layer_by_name(target_layer)
    b = _find_layer_by_name(reference_layer)
    if a is None:
        return {"error": f"Layer '{target_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{reference_layer}' not found"}

    try:
        processing.run(
            "native:selectbylocation",
            {"INPUT": a, "PREDICATE": [predicate_val], "INTERSECT": b, "METHOD": method_val},
        )
        return {"success": True, "layer_name": target_layer, "selected_count": a.selectedFeatureCount()}
    except Exception as e:
        return {"error": f"select_by_location failed: {e}"}


@register_tool(
    "invert_selection",
    "Invert the current feature selection on a layer -- previously unselected features become "
    "selected and vice versa.",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "invert the selection", "invert selection", "reverse the selection", "select the opposite", "select everything else",
        "select the rest",
    ],
)
def invert_selection(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    try:
        layer.invertSelection()
        return {"success": True, "layer_name": layer_name, "selected_count": layer.selectedFeatureCount()}
    except Exception as e:
        return {"error": f"invert_selection failed: {e}"}


@register_tool("dissolve_layer", "Dissolve vector features optionally grouped by field.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "field": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "into one study area", "one study area polygon", "merge them into one polygon", "into a single polygon", "into one polygon",
        "dissolve", "merge the polygons by", "aggregate the polygons", "combine the polygons by",
    ],
)
def dissolve_layer(layer_name, field=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    params = {
        "INPUT": layer,
        "FIELD": [field] if field else [],
        "OUTPUT": "memory:",
    }
    return _run_and_add("native:dissolve", params, f"{layer_name}_dissolved")


@register_tool("merge_layers", "Merge multiple vector layers into one.", {"type": "object", "properties": {"layer_names_list": {"type": "array", "items": {"type": "string"}}}, "required": ["layer_names_list"]},
    keywords=[
        "merge the", "merge layers", "merge these layers", "combine the layers", "combine layers", "append the layers",
        "put the layers together",
    ],
)
def merge_layers(layer_names_list):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if not isinstance(layer_names_list, list) or len(layer_names_list) < 2:
        return {"error": "Provide a list of at least 2 layer names"}
    layers = []
    for name in layer_names_list:
        layer = _find_layer_by_name(name)
        if layer is None:
            return {"error": f"Layer '{name}' not found"}
        layers.append(layer)
    return _run_and_add(
        "native:mergevectorlayers",
        {"LAYERS": layers, "OUTPUT": "memory:"},
        "merged_layer",
    )


@register_tool(
    "spatial_join",
    "Join attributes from one layer to another by spatial location. mode='attributes' (default) copies the attributes of the FIRST "
    "join feature each target feature touches. To COUNT how many join features fall in each target polygon (how many facilities in "
    "each district), pass mode='count': the target polygons come back with a count field, one count per polygon.",
    {"type": "object", "properties": {
        "target_layer": {"type": "string"},
        "join_layer": {"type": "string"},
        "mode": {"type": "string", "enum": ["attributes", "count"],
                 "description": "attributes (default): copy the first touching feature's attributes. count: one count of join features per target polygon."},
    }, "required": ["target_layer", "join_layer"]},
    keywords=[
        "count them per district", "count them in each", "how many in each district", "number of facilities per district", "facilities each district has", "facilities per district",
        "spatial join", "join by location", "join based on location", "join the attributes by location",
        "which polygon each point", "assign the district to each", "tag each point with",
        "attach the name", "attach the district", "add the district name to each", "which district each point is in", "copy the attributes from",
        "transfer the attributes",
    ],
)
def spatial_join(target_layer, join_layer, mode="attributes"):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(target_layer)
    b = _find_layer_by_name(join_layer)
    if a is None:
        return {"error": f"Layer '{target_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{join_layer}' not found"}

    crs_info = verify_crs_compatibility(target_layer, join_layer)
    if mode == "count":
        res = _count_join_features(a, b, target_layer, join_layer)
        if isinstance(res, dict) and crs_info.get("warning"):
            res["crs_warning"] = crs_info["warning"]
        return res
    if mode not in (None, "", "attributes"):
        return {"error": f"mode must be 'attributes' or 'count', not '{mode}'."}
    res = _run_and_add(
        "native:joinattributesbylocation",
        {
            "INPUT": a,
            "JOIN": b,
            "PREDICATE": [0],
            "JOIN_FIELDS": [],
            "METHOD": 1,
            "DISCARD_NONMATCHING": False,
            "PREFIX": "",
            "OUTPUT": "memory:",
        },
        f"{a.name()}_joined",
    )
    if isinstance(res, dict) and crs_info.get("warning"):
        res["crs_warning"] = crs_info["warning"]
    return res


def count_field_name(polygon_layer, base="count"):
    """A field name for the count that the polygon layer does not use yet: count, count_2, ... Pure apart from reading the field names."""
    taken = {f.name().lower() for f in polygon_layer.fields()}
    name, n = base, 2
    while name.lower() in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def _count_join_features(polygons, points, target_layer, join_layer):
    """R11 (merged register N9): "how many in each district" was routed to the attribute join, which copies ONE matching feature's
    attributes (METHOD 1) and counts nothing, so the reply's counts were invented or wrong. Counting is native:countpointsinpolygon:
    one count per polygon, every polygon kept, zero where none fall inside."""
    try:
        if polygons.geometryType() != QgsWkbTypes.GeometryType.PolygonGeometry:
            return {"error": f"mode='count' counts join features inside polygons, and '{target_layer}' is not a polygon layer."}
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="spatial_join_count", error_class=type(exc).__name__, error=True)
    field = count_field_name(polygons)
    res = _run_and_add("native:countpointsinpolygon",
                       {"POLYGONS": polygons, "POINTS": points, "WEIGHT": "", "CLASSFIELD": "", "FIELD": field, "OUTPUT": "memory:"},
                       f"{polygons.name()}_{points.name()}_count")      # the layers' names, never an ID the person gave to tell two apart
    if isinstance(res, dict) and res.get("success"):
        res["count_field"] = field
        new = QgsProject.instance().mapLayersByName(res["layer_name"])
        if new:
            counts = [int(f[field] or 0) for f in new[-1].getFeatures()]
            res["polygons"] = len(counts)
            res["total_counted"] = sum(counts)
            res["polygons_with_none"] = sum(1 for c in counts if c == 0)
    return res


@register_tool(
    "join_by_attribute",
    "Join attributes from one layer to another by a shared field value (not location -- use "
    "spatial_join for that). If target_field/join_field are omitted, suggests fuzzy-matched "
    "candidate field pairs instead of running the join -- call again with the fields once you've "
    "picked one. method='first' (default) copies the FIRST matching row only and says how many keys had more than one match "
    "(those extra rows are not in the result); method='one_to_many' gives one target feature per matching row instead. To combine "
    "several rows per key (a sum or a count), summarise the table first (statistics by category), then join.",
    {
        "type": "object",
        "properties": {
            "target_layer": {"type": "string"},
            "join_layer": {"type": "string"},
            "target_field": {"type": "string", "description": "Field on target_layer to join on. Omit to get fuzzy-matched suggestions."},
            "join_field": {"type": "string", "description": "Field on join_layer to join on. Omit to get fuzzy-matched suggestions."},
            "method": {"type": "string", "enum": ["first", "one_to_many"],
                       "description": "first (default): one feature per target feature, with the first matching row. one_to_many: one feature per matching row."},
        },
        "required": ["target_layer", "join_layer"],
    },
    keywords=[
        "join the table", "join a table", "join the csv", "join by field", "join by attribute", "attribute join", "join on the",
        "join the spreadsheet", "add the columns from", "table join",
    ],
)
def join_by_attribute(target_layer, join_layer, target_field=None, join_field=None, method="first"):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(target_layer)
    b = _find_layer_by_name(join_layer)
    if a is None:
        return {"error": f"Layer '{target_layer}' not found"}
    if b is None:
        return {"error": f"Layer '{join_layer}' not found"}

    target_fields = [f.name() for f in a.fields()]
    join_fields = [f.name() for f in b.fields()]

    if not target_field or not join_field:
        suggestions = []
        for tf in target_fields:
            matches = difflib.get_close_matches(tf, join_fields, n=1, cutoff=0.6)
            if matches:
                suggestions.append({"target_field": tf, "join_field": matches[0]})
        if not suggestions:
            return {
                "error": "No target_field/join_field specified and no confident fuzzy match found "
                f"between fields. Target layer fields: {target_fields}. Join layer fields: {join_fields}. "
                "Specify target_field and join_field explicitly."
            }
        return {
            "status": "FIELD_SUGGESTION",
            "message": "No join fields specified -- here are fuzzy-matched candidates. Call again "
            "with target_field/join_field set to run the join.",
            "suggestions": suggestions,
        }

    if target_field not in target_fields:
        return {"error": f"Field '{target_field}' not found on '{target_layer}'. Available: {target_fields}"}
    if join_field not in join_fields:
        return {"error": f"Field '{join_field}' not found on '{join_layer}'. Available: {join_fields}"}

    if method not in (None, "", "first", "one_to_many"):
        return {"error": f"method must be 'first' or 'one_to_many', not '{method}'."}
    one_to_many = method == "one_to_many"
    # R15 (merged register N11): the join below always ran with METHOD 1 (first match only), but the warning said it "may duplicate
    # features (1-to-many)": the opposite of what happened. With several rows per key the extra rows were DROPPED and the reply was told
    # it had duplicates. The warning now says what this run did, and one_to_many is offered as a real choice.
    cardinality_warning = None
    # best-effort; don't block the join if the cardinality check itself fails
    with contextlib.suppress(Exception):
        repeated = extra_rows_count(b, join_field)
        if repeated:
            cardinality_warning = cardinality_message(repeated, join_field, join_layer, target_layer, one_to_many)

    matched, total, target_sample, join_sample = _join_key_overlap(a, target_field, b, join_field)
    if total and matched == 0:
        # Haiku L4 run 2026-12-20: two joins on adm1_pcode ("IRQ.001") against HAPI's code ("IQG01") matched nothing, yet each reported success with a clean "18 features, geometry valid" check;
        # the model then labelled every governorate "No data" before it noticed. A join that matches nothing is a wrong key, so it is refused with the values it would have compared.
        return {"error": f"The join matches nothing: none of the {total} values of '{target_field}' on '{target_layer}' appear in '{join_field}' on '{join_layer}', so every joined value would be empty. "
                         f"'{target_field}' holds e.g. {target_sample}; '{join_field}' holds e.g. {join_sample}. Pick fields that carry the same code (a different P-code scheme is the usual cause: look "
                         "for another code field such as adm1_srcid) or join on the area name; nothing was added."}

    res = _run_and_add(
        "native:joinattributestable",
        {
            "INPUT": a,
            "FIELD": target_field,
            "INPUT_2": b,
            "FIELD_2": join_field,
            "FIELDS_TO_COPY": [],
            "METHOD": 0 if one_to_many else 1,     # 0: a feature per matching row; 1: the first matching row only
            "DISCARD_NONMATCHING": False,
            "PREFIX": "",
            "OUTPUT": "memory:",
        },
        f"{target_layer}_attrjoined",
    )
    if isinstance(res, dict):
        res["join_method"] = "one_to_many" if one_to_many else "first"
    if isinstance(res, dict) and cardinality_warning:
        res["cardinality_warning"] = cardinality_warning
    if isinstance(res, dict) and total:
        res["features_matched"] = matched
        if matched < total:
            res["unmatched_warning"] = (f"{total - matched} of {total} features of '{target_layer}' found no partner in '{join_layer}' (their joined fields are empty). Say how many matched; "
                                        f"e.g. '{target_field}' values without a partner: {_unmatched_sample(a, target_field, b, join_field)}.")
    return res


_JOIN_SCAN_LIMIT = 200000


def extra_rows_count(layer, field):
    """How many rows of `layer` repeat a `field` value an earlier row already has: rows minus distinct values. 0 when every value is unique."""
    total = layer.featureCount()
    unique = len(layer.uniqueValues(layer.fields().indexOf(field)))
    return max(0, total - unique) if total > 0 else 0


def cardinality_message(extra, join_field, join_layer, target_layer, one_to_many):
    """What a join with repeated keys did, in the words of the method that ran. Pure."""
    if one_to_many:
        return (f"'{join_field}' is not unique on '{join_layer}' ({extra} row(s) repeat a value of an earlier row), so a matching feature of "
                f"'{target_layer}' appears once per matching row: the result can have more features than '{target_layer}'.")
    return (f"'{join_field}' is not unique on '{join_layer}' ({extra} row(s) repeat a value of an earlier row). Only the FIRST matching row "
            "was copied for each feature; the other rows are not in the result. Run again with method='one_to_many' for one feature per row, or summarise the "
            "table by that field first if the rows should be added up.")


def _join_key_overlap(target, target_field, joined, join_field, sample=3):
    """(matched, total, target sample, join sample): how many target features carry a non-empty `target_field` value that exists in `join_field` of `joined`, compared as text the way the join does.
    (0, 0, [], []) when it cannot be told (a provider that fails, or a layer over the scan limit): the join then runs as before. Never raises."""
    try:
        if target.featureCount() > _JOIN_SCAN_LIMIT or joined.featureCount() > _JOIN_SCAN_LIMIT:
            return 0, 0, [], []
        keys = {str(v) for v in joined.uniqueValues(joined.fields().indexOf(join_field)) if v not in (None, "") and not _is_null(v)}
        values = [str(f[target_field]) for f in target.getFeatures() if f[target_field] not in (None, "") and not _is_null(f[target_field])]
        return sum(1 for v in values if v in keys), len(values), sorted(set(values))[:sample], sorted(keys)[:sample]
    except Exception as e:
        log_event("swallowed_exception", tag="Tools", tool="join_key_overlap", error_class=type(e).__name__, error=True)
        return 0, 0, [], []


def _is_null(value):
    """True for a QGIS NULL (a QVariant null that compares unequal to None), without importing Qt at module load."""
    try:
        from qgis.core import NULL
        return value == NULL
    except ImportError:
        return False


def _unmatched_sample(target, target_field, joined, join_field, sample=5):
    keys = {str(v) for v in joined.uniqueValues(joined.fields().indexOf(join_field)) if v not in (None, "")}
    missing = sorted({str(f[target_field]) for f in target.getFeatures() if f[target_field] not in (None, "") and str(f[target_field]) not in keys})
    return ", ".join(missing[:sample])


def _add_calculated_field(layer, field_name, expression_text=None, value_fn=None):
    """Writes a field on `layer` (a new one is numeric; an existing text field is filled as text), from a QGIS expression or from `value_fn(feature)`.

    GitHub #143 / #144 (audit F07, F08): the first version started and committed its own edit session even on a layer the user
    was already editing (committing their unrelated edits, or rolling them back on an error), added the field straight to the
    provider, and ignored the result of every write, so a malformed expression wrote NULLs and a read-only layer "succeeded".
    Now: the expression is parsed and prepared BEFORE anything changes; an evaluation error aborts the whole write; every call
    is checked; the changes are one edit command (see _edit_session.py); a layer the user already has in edit mode keeps its
    session and the result says the values are unsaved."""
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if layer is None:
        return {"error": "Layer is None"}
    from ._edit_session import EditError, add_numeric_field, add_text_field, edit_command, is_text_field, set_value
    try:
        expression = None
        context = None
        if value_fn is None:
            blocked = screen_expression(expression_text)
            if blocked:
                return {"error": blocked}
            expression = QgsExpression(expression_text)
            if expression.hasParserError():
                return {"error": f"Invalid expression: {expression.parserErrorString()}"}
            context = layer.createExpressionContext()
            if not expression.prepare(context) or expression.hasEvalError():
                return {"error": f"Expression cannot be used on this layer: {expression.evalErrorString()}"}

        written = 0
        with edit_command(layer, "Cartogen AI: write field " + field_name) as owned:
            # A NEW field is numeric (as before); an EXISTING text field is filled as text instead of being refused as "non-numeric".
            field_idx = add_text_field(layer, field_name) if is_text_field(layer, field_name) else add_numeric_field(layer, field_name)
            for feature in _ck.features(layer, "Vector: reading features"):
                if value_fn is not None:
                    value = value_fn(feature)
                else:
                    context.setFeature(feature)
                    value = expression.evaluate(context)
                    if expression.hasEvalError():
                        raise EditError(f"the expression failed on feature {feature.id()}: {expression.evalErrorString()}")
                set_value(layer, feature.id(), field_idx, value)
                written += 1
        result = {"success": True, "layer_name": layer.name(), "field": field_name, "features_updated": written}
        if not owned:
            result["note"] = ("The layer is already in edit mode, so the new values are in your edit session and are NOT "
                              "saved: save or discard the layer edits yourself.")
        return result
    except EditError as e:
        return {"error": f"Field calculation failed, nothing was changed: {e}"}
    except Exception as e:
        return {"error": f"Field calculation failed: {e}"}


def _si_measure_fn(layer, kind):
    """value_fn(feature) -> the feature's area in square metres ('area') or length in metres ('length'), measured on the
    project ellipsoid and converted explicitly. The old `$area` / `$length` expressions follow the PROJECT's measurement unit
    settings, so a project set to km2 wrote 1.23 into a field named area_sqm for a 1,230,907 m2 polygon (audit F05, #141)."""
    from qgis.core import Qgis, QgsDistanceArea
    da = QgsDistanceArea()
    da.setSourceCrs(layer.crs(), QgsProject.instance().transformContext())
    ellipsoid = QgsProject.instance().ellipsoid()
    da.setEllipsoid(ellipsoid if ellipsoid and ellipsoid != "NONE" else "WGS84")

    def area(feature):
        geom = feature.geometry()
        if geom is None or geom.isEmpty():
            return None
        return da.convertAreaMeasurement(da.measureArea(geom), Qgis.AreaUnit.SquareMeters)

    def length(feature):
        geom = feature.geometry()
        if geom is None or geom.isEmpty():
            return None
        return da.convertLengthMeasurement(da.measureLength(geom), Qgis.DistanceUnit.Meters)

    return area if kind == "area" else length


def measures_already_written(pairs, rel_tol=1e-6):
    """True when every (stored value, measured value) pair agrees, so writing the field again would change nothing. Pure. False for no pairs or for a
    missing value on either side (an empty field is not yet written)."""
    pairs = list(pairs)
    if not pairs:
        return False
    for stored, measured in pairs:
        try:
            stored_f, measured_f = float(stored), float(measured)
        except (TypeError, ValueError):
            return False
        if abs(stored_f - measured_f) > max(rel_tol * max(abs(stored_f), abs(measured_f)), 1e-6):
            return False
    return True


def _already_measured(layer_name, field_name, kind):
    """The result for a calculate_area / calculate_length call that would change nothing: the field is there and already holds every feature's measure.
    None when the layer or field is missing or any value differs, so the call asks for confirmation as before.

    rc24 four-row rerun (2026-12-23, row L1, requests t10 to t12): the person confirmed calculate_area ('features updated: 22'), then the model called it again in
    each of the next two turns, each call asked for confirmation again, and the density figures were never given. A write that would change nothing is
    not a mutation, so it needs no confirmation: the model is told the field is ready and to read it."""
    if not QGIS_AVAILABLE:
        return None
    try:
        layer = _find_layer_by_name(layer_name)
        if layer is None or layer.fields().indexOf(field_name) < 0:
            return None
        measure = _si_measure_fn(layer, kind)
        pairs = [(feature[field_name], measure(feature)) for feature in layer.getFeatures()]
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_already_measured", error_class=type(_exc).__name__, error=True)
        return None
    if not measures_already_written(pairs):
        return None
    return {"success": True, "layer_name": layer.name(), "field": field_name, "already_done": True, "features_checked": len(pairs),
            "message": (f"'{field_name}' on '{layer.name()}' already holds the {kind} of all {len(pairs)} features, so nothing was changed and no confirmation "
                        "is needed. Do not call this again: read the values (get_attributes) and use them.")}


@register_tool("calculate_area", "Calculate polygon area in square meters and write it into a new "
    "'area_sqm' field on the layer. Destructive action requiring UI confirmation -- same underlying "
    "operation as field_calculator (in-place attribute mutation on the live layer).",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]})
def calculate_area(layer_name, confirmed: bool = False):
    # docs/archive/DESTRUCTIVE_TOOLS_AUDIT_2026-08-21.md: this calls the exact same
    # _add_calculated_field primitive as field_calculator (layer.startEditing()
    # / changeAttributeValue() / commitChanges() on the live, already-loaded
    # layer) -- field_calculator gates that operation behind confirmation, so
    # this must too for the two to be consistent, per prompts.py rule 9's own
    # stated invariant ("attribute mutations ... require user confirmation").
    if not confirmed:
        done = _already_measured(layer_name, "area_sqm", "area")
        if done is not None:
            return done
        return {
            "status": "PREVIEW_REQUIRED",
            "requires_confirmation": True,
            "is_destructive": True,
            "tool_name": "calculate_area",
            "arguments": {"layer_name": layer_name, "confirmed": True},
            "code_snippet": "layer.startEditing()\n# Add/update field 'area_sqm' = ellipsoidal area in square metres across features\nlayer.commitChanges()",
            "rationale": f"Data Mutation Preview: Add/update field 'area_sqm' on layer '{layer_name}' with each feature's area.",
            "message": f"Confirmation required before mutating attribute field 'area_sqm' on '{layer_name}'.",
        }
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _add_calculated_field(layer, "area_sqm", value_fn=_si_measure_fn(layer, "area"))


@register_tool("calculate_length", "Calculate line length in meters and write it into a new "
    "'length_m' field on the layer. Destructive action requiring UI confirmation -- same underlying "
    "operation as field_calculator (in-place attribute mutation on the live layer).",
    {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "how long is each", "length of each", "length of the roads", "total length", "length in kilometres",
        "length in meters",
    ],
)
def calculate_length(layer_name, confirmed: bool = False):
    if not confirmed:
        done = _already_measured(layer_name, "length_m", "length")
        if done is not None:
            return done
        return {
            "status": "PREVIEW_REQUIRED",
            "requires_confirmation": True,
            "is_destructive": True,
            "tool_name": "calculate_length",
            "arguments": {"layer_name": layer_name, "confirmed": True},
            "code_snippet": "layer.startEditing()\n# Add/update field 'length_m' = ellipsoidal length in metres across features\nlayer.commitChanges()",
            "rationale": f"Data Mutation Preview: Add/update field 'length_m' on layer '{layer_name}' with each feature's length.",
            "message": f"Confirmation required before mutating attribute field 'length_m' on '{layer_name}'.",
        }
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _add_calculated_field(layer, "length_m", value_fn=_si_measure_fn(layer, "length"))


@register_tool("centroid", "Generate centroid points for polygon layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "centroid", "centroids", "center point of", "centre point of", "middle point of",
    ],
)
def centroid(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _run_and_add(
        "native:centroids",
        {"INPUT": layer, "ALL_PARTS": False, "OUTPUT": "memory:"},
        f"{layer_name}_centroids",
    )


@register_tool("reproject_layer", "Reproject layer to target CRS code (e.g. 'EPSG:4326').", {"type": "object", "properties": {"layer_name": {"type": "string"}, "crs_code": {"type": "string"}}, "required": ["layer_name", "crs_code"]},
    keywords=[
        "reproject", "re-project", "change the projection", "transform the layer to", "convert the layer to epsg", "to utm",
        "to epsg", "change the crs of the layer to", "convert to utm",
        "different coordinate system", "another coordinate system", "other coordinate system", "convert to another crs", "switch the crs",
        "change the crs",
    ],
)
def reproject_layer(layer_name, crs_code):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    target_crs = QgsCoordinateReferenceSystem(crs_code)
    if not target_crs.isValid():
        return {"error": f"Invalid CRS: '{crs_code}'"}
    return _run_and_add(
        "native:reprojectlayer",
        {"INPUT": layer, "TARGET_CRS": target_crs, "OUTPUT": "memory:"},
        f"{layer_name}_{crs_code.replace(':', '_')}",
    )


@register_tool("fix_geometries", "Fix invalid geometries in vector layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "fix geometries", "fix invalid", "repair the geometries", "repair invalid", "invalid geometries",
        "make the geometries valid", "fix the geometry errors",
        "repair the broken", "fix the broken", "invalid polygons", "repair geometry",
    ],
)
def fix_geometries(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    return _run_and_add(
        "native:fixgeometries",
        {"INPUT": layer, "OUTPUT": "memory:"},
        f"{layer_name}_fixed",
    )


@register_tool("select_by_attribute", "Select features matching specific field value.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "field": {"type": "string"}, "value": {"type": "string"}}, "required": ["layer_name", "field", "value"]},
    keywords=[
        "select the features named", "select features named", "select the district named", "select by name",
        "select by attribute", "select the feature with", "select the districts named",
    ],
)
def select_by_attribute(layer_name, field, value):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if field not in [f.name() for f in layer.fields()]:
        return {"error": f"Field '{field}' not found in '{layer_name}'"}

    col_quoted = QgsExpression.quotedColumnRef(field)
    val_quoted = QgsExpression.quotedValue(value)
    expr = f"{col_quoted} = {val_quoted}"
    layer.selectByExpression(expr)
    return {"success": True, "count": layer.selectedFeatureCount(), "layer_name": layer_name, "expression": expr}


@register_tool("field_calculator", "Calculate or add field using QGIS expression. Destructive action requiring UI confirmation.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "new_field": {"type": "string"}, "expression": {"type": "string"}}, "required": ["layer_name", "new_field", "expression"]},
    keywords=[
        "calculate a field", "calculate the field", "add a field", "new field", "field calculator", "update the field",
        "fill the field", "set the field", "calculate a new field", "with an expression", "using an expression",
        "from an expression", "compute a field", "add a column", "new column",
        "number them", "unique id", "unique number", "sequential number", "number each",
    ],
)
def field_calculator(layer_name, new_field, expression, confirmed: bool = False):
    if not confirmed:
        return {
            "status": "PREVIEW_REQUIRED",
            "requires_confirmation": True,
            "is_destructive": True,
            "tool_name": "field_calculator",
            "arguments": {"layer_name": layer_name, "new_field": new_field, "expression": expression, "confirmed": True},
            "code_snippet": f"layer.startEditing()\nfield_idx = layer.fields().indexOf('{new_field}')\n# Calculate expression '{expression}' across features\nlayer.commitChanges()",
            "rationale": f"Data Mutation Preview: Add/update field '{new_field}' on layer '{layer_name}' using expression '{expression}'.",
            "message": f"Confirmation required before mutating attribute field '{new_field}' on '{layer_name}'."
        }

    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    return _add_calculated_field(layer, new_field, expression)


@register_tool("get_feature_count", "Get total feature count in a layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "how many features", "feature count", "count the features", "number of features", "how many records", "how many rows",
    ],
)
def get_feature_count(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    count = layer.featureCount()
    return add_scope({"layer_name": layer_name, "feature_count": count}, layer, count)   # R12: say when a filter or selection is active


@register_tool("open_attribute_table", "Open attribute table GUI for layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "open the attribute table", "show the attribute table", "attribute table of", "open the table",
    ],
)
def open_attribute_table(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if iface is None:
        return {"error": "QGIS interface not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    iface.showAttributeTable(layer)
    return {"success": True, "layer_name": layer_name}


@register_tool(
    "zoom_to_feature",
    "Zoom map canvas to a single feature, identified either by feature_id or by an "
    "attribute expression (e.g. \"governorate_name = 'Ma\\'rib'\"). Use expression when "
    "the feature_id isn't already known -- this looks it up and zooms in one call, "
    "instead of hand-writing PyQGIS to query for it first.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "feature_id": {"type": "integer", "description": "Feature ID to zoom to. Provide this or expression, not both."},
            "expression": {"type": "string", "description": "QGIS expression selecting exactly one feature by attribute, e.g. \"name = 'Ma\\'rib'\". Provide this or feature_id, not both."},
        },
        "required": ["layer_name"],
    },
    keywords=[
        "zoom to the feature", "zoom to feature", "zoom to the district", "zoom to the selected", "zoom to selection",
        "zoom to the selection", "zoom to where", "zoom to the city of",
    ],
)
def zoom_to_feature(layer_name, feature_id=None, expression=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    # Screen first: the live CI run of the expression-screen test found this tool reporting "interface not available" for a denied
    # expression, i.e. the safety check sat behind an unrelated precondition. A refusal must not depend on what else is missing.
    blocked = screen_expression(expression) if expression else None
    if blocked:
        return {"error": blocked}
    if iface is None:
        return {"error": "QGIS interface not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    if feature_id is None and not expression:
        return {"error": "Provide either feature_id or expression."}
    if feature_id is not None and expression:
        return {"error": "Provide only one of feature_id or expression, not both."}

    if expression:
        blocked = screen_expression(expression)
        if blocked:
            return {"error": blocked}
        expr = QgsExpression(expression)
        if expr.hasParserError():
            return {"error": f"Invalid expression: {expr.parserErrorString()}"}
        matches = list(layer.getFeatures(QgsFeatureRequest(expr)))
        if not matches:
            return {"error": f"No feature in '{layer_name}' matches expression: {expression}"}
        if len(matches) > 1:
            return {"error": f"Expression matched {len(matches)} features in '{layer_name}' -- expected exactly one. Narrow the expression or use feature_id."}
        feature = matches[0]
        fid = feature.id()
    else:
        try:
            fid = int(feature_id)
        except (TypeError, ValueError):
            return {"error": f"feature_id must be an integer, got {feature_id!r}"}
        feature = layer.getFeature(fid)
        if not feature.isValid():
            return {"error": f"Feature id {fid} not found in '{layer_name}'"}

    geom = feature.geometry()
    if geom is None or geom.isEmpty():
        return {"error": "Feature has no geometry"}
    canvas = iface.mapCanvas()
    extent = _extent_to_canvas_crs(canvas, geom.boundingBox(), layer.crs())
    if extent is None:
        return {"error": f"Could not transform the feature from {layer.crs().authid()} into the map CRS, so the view was not changed."}
    canvas.setExtent(extent)
    canvas.refresh()
    layer.selectByIds([fid])
    return {"success": True, "layer_name": layer_name, "feature_id": fid}


@register_tool("get_crs", "Get CRS authid, description, and units for layer.", {"type": "object", "properties": {"layer_name": {"type": "string"}}, "required": ["layer_name"]},
    keywords=[
        "what crs", "which crs", "what is the crs", "what projection", "which projection", "what coordinate system",
        "which coordinate system", "crs of the layer",
    ],
)
def get_crs(layer_name):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    crs = layer.crs()
    return {
        "layer_name": layer_name,
        "authid": crs.authid(),
        "description": crs.description(),
        "is_geographic": crs.isGeographic(),
        "units": crs.mapUnits(),
    }


@register_tool(
    "diagnose_topology",
    "Diagnose self-intersections, slivers, exact-duplicate geometries, and (for polygon layers) "
    "overlapping features in a vector layer. Pass min_area to also flag polygons smaller than a "
    "given threshold (in the layer's CRS units squared) as small_polygons, distinct from exact "
    "zero-area slivers. Does NOT check for gaps between polygons meant to tile an area (e.g. "
    "missing coverage inside an admin boundary) -- that needs a reference boundary to diff "
    "against that this tool has no way to infer, and a heuristic based on dissolving the layer "
    "and looking for interior holes would misfire as a false gap on almost any real humanitarian "
    "admin-boundary layer (a coastline, an unmapped buffer zone, a deliberately excluded area are "
    "all real holes, not QA failures) -- that remains open, see point 4 of "
    "docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "min_area": {
                "type": "number",
                "description": "Optional. Flags polygons with 0 < area < min_area (in the layer's CRS units squared) as small_polygons, separate from exact zero-area slivers.",
            },
        },
        "required": ["layer_name"],
    },

    keywords=[
        "overlaps and gaps", "check the topology", "topology errors", "gaps and overlaps", "slivers",
    ],
)
def diagnose_topology(layer_name, min_area=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}

    is_polygon = QgsWkbTypes.geometryType(layer.wkbType()) == QgsWkbTypes.GeometryType.PolygonGeometry

    invalid_count = 0
    zero_area_count = 0
    small_polygon_count = 0
    total_count = layer.featureCount()
    wkt_to_fids = {}
    polygon_geoms_by_fid = {}

    for feature in _ck.features(layer, "Vector: reading features"):
        geom = feature.geometry()
        if geom is None or geom.isEmpty():
            invalid_count += 1
            continue
        # QgsGeometry has isGeosValid(); isGeomValid() does not exist (found 2026-10-16 by checking the call against the QGIS 4.2 API
        # reference: the unit test used a MagicMock, which accepts any method name, so it never noticed)
        if not geom.isGeosValid():
            invalid_count += 1
        # The comparison was `geom.type() == 2`. QGIS 4 returns the Qgis.GeometryType enum, which is not equal to the plain int 2, so the
        # zero-area, small-polygon and overlap counts could never fire there (found by the 2026-12-19 line-by-line read; no test covered them).
        is_polygon_geom = geom.type() == QgsWkbTypes.GeometryType.PolygonGeometry
        if is_polygon_geom and geom.area() == 0:  # Polygon geometry with zero area
            zero_area_count += 1
        elif is_polygon_geom and min_area is not None and 0 < geom.area() < min_area:
            small_polygon_count += 1

        wkt_to_fids.setdefault(geom.asWkt(), []).append(feature.id())
        if is_polygon_geom:
            polygon_geoms_by_fid[feature.id()] = geom

    # Duplicate geometries: exact WKT match across two or more features. Counts
    # every duplicate BEYOND the first in each group (3 identical features ->
    # 2 duplicates), not the number of groups.
    duplicate_count = sum(len(fids) - 1 for fids in wkt_to_fids.values() if len(fids) > 1)

    # Overlapping features: real area-sharing overlap (QgsGeometry.overlaps,
    # the same OGC predicate already surfaced as a select_by_location option),
    # not mere touching. Spatial-index bbox prefilter is the same
    # QgsSpatialIndex(layer.getFeatures()) + index.intersects(bbox) pattern
    # already used by obfuscate_sensitive_points's admin_unit_snap path in
    # this file -- .overlaps() itself is standard, long-stable GEOS-backed
    # QgsGeometry API, but unlike .intersects()/.contains() (already
    # exercised elsewhere in this file) it isn't independently exercised
    # elsewhere in this codebase, so flagging that plainly rather than
    # implying it's been proven the same way.
    overlapping_pairs = 0
    if is_polygon and polygon_geoms_by_fid:
        index = QgsSpatialIndex(layer.getFeatures())
        checked_pairs = set()
        for fid, geom in polygon_geoms_by_fid.items():
            for candidate_fid in index.intersects(geom.boundingBox()):
                if candidate_fid == fid:
                    continue
                pair_key = tuple(sorted((fid, candidate_fid)))
                if pair_key in checked_pairs:
                    continue
                checked_pairs.add(pair_key)
                candidate_geom = polygon_geoms_by_fid.get(candidate_fid)
                if candidate_geom is not None and geom.overlaps(candidate_geom):
                    overlapping_pairs += 1

    issues = []
    if invalid_count > 0:
        issues.append("Use fix_geometries tool to repair invalid geometries.")
    if zero_area_count > 0 or small_polygon_count > 0:
        issues.append("Review zero-area/small slivers -- fix_geometries does not remove these on its own.")
    if duplicate_count > 0:
        issues.append(f"{duplicate_count} duplicate geometr{'y' if duplicate_count == 1 else 'ies'} found -- consider a dissolve or manual dedup.")
    if overlapping_pairs > 0:
        issues.append(f"{overlapping_pairs} overlapping polygon pair(s) found -- review for digitizing errors.")

    result = {
        "success": True,
        "layer_name": layer_name,
        "total_features": total_count,
        "invalid_geometries": invalid_count,
        "zero_area_slivers": zero_area_count,
        "duplicate_geometries": duplicate_count,
        "recommendation": " ".join(issues) if issues else "Geometries are clean.",
    }
    if is_polygon:
        result["overlapping_feature_pairs"] = overlapping_pairs
    if min_area is not None:
        result["small_polygons"] = small_polygon_count
    return result


@register_tool("verify_crs_compatibility", "Check if two layers share compatible Coordinate Reference Systems.", {"type": "object", "properties": {"layer1": {"type": "string"}, "layer2": {"type": "string"}}, "required": ["layer1", "layer2"]},
    keywords=[
        "line up", "same projection", "same coordinate system", "compatible projections", "crs match",
        "do the layers match",
    ],
)
def verify_crs_compatibility(layer1, layer2):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    a = _find_layer_by_name(layer1)
    b = _find_layer_by_name(layer2)
    if a is None:
        return {"error": f"Layer '{layer1}' not found"}
    if b is None:
        return {"error": f"Layer '{layer2}' not found"}

    crs_a = a.crs()
    crs_b = b.crs()
    match = (crs_a == crs_b)

    return {
        "success": True,
        "compatible": match,
        "layer1_crs": crs_a.authid(),
        "layer2_crs": crs_b.authid(),
        "units1": crs_a.mapUnits(),
        "units2": crs_b.mapUnits(),
        "warning": "" if match else f"CRS mismatch: '{layer1}' ({crs_a.authid()}) vs '{layer2}' ({crs_b.authid()}). Consider reproject_layer before spatial operations."
    }


def _uniform_disk_offset(radius, rng):
    """Returns a (dx, dy) offset uniformly distributed within a disk of the
    given radius. Uses sqrt(u) for the radius draw, not a bare uniform draw --
    a bare `uniform(0, radius)` radius paired with a uniform angle would
    concentrate points near the center, since area scales with r^2, not r.
    That's exactly backwards for a Do No Harm displacement, which needs to
    spread the true location out roughly evenly across the disk, not cluster
    the obfuscated point near where it actually was. rng is an injected
    random.Random instance so this is fully deterministic and testable."""
    if radius <= 0:
        return 0.0, 0.0
    angle = rng.uniform(0, 2 * math.pi)
    r = radius * math.sqrt(rng.random())
    return r * math.cos(angle), r * math.sin(angle)


def _grid_snap(x, y, cell_size):
    """Snaps (x, y) to the centroid of the cell_size x cell_size grid cell it
    falls in -- every point sharing a cell collapses to an identical output
    location, destroying individual-point linkage. Square, not hexagonal:
    achieves the same privacy effect without hex-coordinate math this
    codebase has no way to verify without a live QGIS session or an external
    geometry library (no shapely/H3 dependency anywhere in this codebase)."""
    cell_x = math.floor(x / cell_size)
    cell_y = math.floor(y / cell_size)
    return (cell_x + 0.5) * cell_size, (cell_y + 0.5) * cell_size


def _geometry_points(geom):
    """The points of a Point or MultiPoint geometry as [QgsPointXY], one per part. A point feature has one."""
    return list(geom.asMultiPoint()) if geom.isMultipart() else [geom.asPoint()]


def _admin_unit_centroid(geom, index, admin_features_by_id, to_admin, to_layer):
    """The centroid (in the point layer's CRS) of the admin polygon containing `geom`, or None when no polygon matches or the CRS transform
    fails. The match runs in the admin layer's CRS (`to_admin` moves the point there, `to_layer` brings the centroid back; both None when the
    two layers share a CRS), because the spatial index and polygons are in that CRS (PLAN-010)."""
    probe = QgsGeometry(geom)
    try:
        if to_admin is not None:
            probe.transform(to_admin)
    except Exception as _exc:  # QgsCsException: the point cannot be expressed in the admin CRS, so it cannot be matched
        log_event("swallowed_exception", tag="Tools", tool="_admin_unit_centroid", error_class=type(_exc).__name__, error=True)
        return None
    for fid in index.intersects(probe.boundingBox()):
        candidate = admin_features_by_id[fid].geometry()
        if candidate.contains(probe) or candidate.intersects(probe):
            centroid = candidate.centroid().asPoint()
            point = QgsPointXY(centroid.x(), centroid.y())
            if to_layer is None:
                return point
            try:
                return to_layer.transform(point)
            except Exception as _exc:
                log_event("swallowed_exception", tag="Tools", tool="_admin_unit_centroid", error_class=type(_exc).__name__, error=True)
                return None
    return None


def _obfuscation_size_problem(layer, method, radius, cell_size):
    """Degrees-versus-metres refusal for the blur size of a jitter or grid_snap run on a latitude/longitude layer, else None."""
    if method == "jitter" and radius:
        return degrees_value_problem(layer, radius, "the radius")
    if method == "grid_snap" and cell_size:
        return degrees_value_problem(layer, cell_size, "the cell size")
    return None


def _obfuscation_inputs(method, radius, cell_size, admin_layer_name):
    """(admin polygon layer or None, None) when the options the method needs are present and usable, else (None, the problem). Split out of
    obfuscate_sensitive_points (LR-21, no behaviour change)."""
    if method == "jitter":
        if not radius or not math.isfinite(radius) or radius <= 0:
            return None, "radius (a positive number) is required for method='jitter'."
        return None, None
    if method == "grid_snap":
        if not cell_size or not math.isfinite(cell_size) or cell_size <= 0:
            return None, "cell_size (a positive number) is required for method='grid_snap'."
        return None, None
    if not admin_layer_name:
        return None, "admin_layer_name is required for method='admin_unit_snap'."
    admin_layer = _find_layer_by_name(admin_layer_name)
    if admin_layer is None:
        return None, f"Layer '{admin_layer_name}' not found"
    if QgsWkbTypes.geometryType(admin_layer.wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        return None, f"'{admin_layer_name}' is not a polygon layer."
    return admin_layer, None


def _admin_snap_setup(method, admin_layer, layer):
    """(spatial index, features by id, transform to the admin CRS, transform back) for admin_unit_snap; all None for the other methods. Split out
    of obfuscate_sensitive_points (LR-21, no behaviour change)."""
    if method != "admin_unit_snap":
        return None, None, None, None
    index = QgsSpatialIndex(admin_layer.getFeatures())
    admin_features_by_id = {f.id(): f for f in _ck.features(admin_layer, "Vector: reading features")}
    to_admin = to_layer = None
    # PLAN-010: the polygons are indexed and matched in THEIR CRS, so a point in another CRS was tested against the wrong coordinates (no
    # match, or the wrong unit) and the centroid was written into the point layer's CRS untransformed. Match in the admin CRS, write back
    # in the point layer's CRS.
    if admin_layer.crs() != layer.crs():
        to_admin = QgsCoordinateTransform(layer.crs(), admin_layer.crs(), QgsProject.instance())
        to_layer = QgsCoordinateTransform(admin_layer.crs(), layer.crs(), QgsProject.instance())
    return index, admin_features_by_id, to_admin, to_layer


def _obfuscated_point(pt, method, radius, cell_size, rng, admin):
    """The moved point for one input point, or None when admin_unit_snap finds no polygon for it. `admin` is (index, features by id, to admin,
    to layer). Split out of obfuscate_sensitive_points (LR-21, no behaviour change)."""
    if method == "jitter":
        dx, dy = _uniform_disk_offset(radius, rng)
        return QgsPointXY(pt.x() + dx, pt.y() + dy)
    if method == "grid_snap":
        nx, ny = _grid_snap(pt.x(), pt.y(), cell_size)
        return QgsPointXY(nx, ny)
    index, admin_features_by_id, to_admin, to_layer = admin
    return _admin_unit_centroid(QgsGeometry.fromPointXY(pt), index, admin_features_by_id, to_admin, to_layer)


# Smoke run 2026-12-15, row E2: the card asks for the "radius" method and the reply said "jitter", which reads as a different method. The result now carries the
# plain-words description so the reply can say what was done, in the words the user used.
_OBFUSCATION_METHOD_WORDS = {
    "jitter": "radius method: each point moved by a random offset within the stated radius (also called jitter)",
    "grid_snap": "grid method: each point moved to the centroid of its grid cell",
    "admin_unit_snap": "admin-unit method: each point moved to the centroid of the admin area it falls in",
}


# Column names that usually hold the exact place a point was moved away from. The tool copies every attribute across, so a column like these
# gives the original location back to anyone who opens the "obfuscated" layer or its table export.
_LOCATION_COLUMN_WORDS = ("lat", "lon", "lng", "long", "coord", "gps", "address", "street", "village", "location", "wkt", "geom", "easting", "northing", "mgrs", "plus_code")


def _location_like_fields(field_names):
    """The attribute names that probably carry the exact location (see _LOCATION_COLUMN_WORDS); matched on whole name parts, case-insensitively."""
    found = []
    for name in field_names:
        parts = re.split(r"[^a-z0-9]+", str(name).lower())
        joined = "".join(parts)
        if any(part and (part in _LOCATION_COLUMN_WORDS or (len(part) > 3 and part.startswith(("lati", "longi", "coord", "addres")))) for part in parts) \
                or joined in ("x", "y", "xcoord", "ycoord", "pluscode") or any(word in joined for word in ("latitude", "longitude", "coordinate", "geom")):
            found.append(str(name))
    return found


@register_tool(
    "obfuscate_sensitive_points",
    "Displace or aggregate sensitive point locations (e.g. GBV survivors, individual IDP "
    "households, protection incidents) before they're mapped, exported, or included in any "
    "report -- a Do No Harm safeguard, and increasingly an explicit donor/ECHO compliance "
    "requirement. Recommend this as a step before add_incident_point/add_point_layer output or "
    "export_layer involving protection-flagged data goes anywhere -- never apply it silently or "
    "automatically without the user choosing to. Three methods: 'jitter' (random displacement "
    "within radius; radius is in the LAYER'S OWN CRS UNITS, not meters -- for a geographic CRS "
    "like EPSG:4326 a radius intended as '500 meters' would actually mean 500 DEGREES and "
    "scatter points across the globe, so reproject to a projected CRS first if a specific "
    "real-world distance matters), 'grid_snap' (collapses every point sharing a grid cell to "
    "that cell's centroid -- the strongest protection of the three, since it destroys "
    "individual-point identity rather than just displacing it; cell_size is also in the layer's "
    "own CRS units), or 'admin_unit_snap' (moves each point to the centroid of the admin-boundary "
    "polygon it falls within, from a separate polygon layer). The method and its parameter are "
    "always included in the output so they're disclosable in any report alongside the map. A MultiPoint feature is "
    "obfuscated part by part and written as one output point per part, with the same attributes.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string", "description": "Point layer with sensitive locations."},
            "method": {"type": "string", "description": "One of: 'jitter', 'grid_snap', 'admin_unit_snap'."},
            "radius": {"type": "number", "description": "Required for 'jitter': max displacement, in the layer's own CRS units."},
            "cell_size": {"type": "number", "description": "Required for 'grid_snap': grid cell size, in the layer's own CRS units."},
            "admin_layer_name": {"type": "string", "description": "Required for 'admin_unit_snap': polygon layer of admin units to snap to."},
            "output_layer_name": {"type": "string", "description": "Optional name for the new layer; defaults to '{layer_name}_obfuscated'."},
            "seed": {"type": "integer", "description": "Optional random seed for 'jitter', for reproducible output."},
        },
        "required": ["layer_name", "method"],
    },
)
def obfuscate_sensitive_points(layer_name, method, radius=None, cell_size=None, admin_layer_name=None, output_layer_name=None, seed=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    method = (method or "").lower()
    if method not in ("jitter", "grid_snap", "admin_unit_snap"):
        return {"error": "method must be one of: 'jitter', 'grid_snap', 'admin_unit_snap'."}

    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.GeometryType.PointGeometry:
        if not layer.isSpatial():
            # 1.18.3 hand test D8: a CSV loaded as a plain table has no geometry; say how to get points instead of "not a point layer".
            return {"error": f"'{layer_name}' has no geometry (it is a plain table). Load the file again with its longitude and latitude "
                             "columns as x_field and y_field to get a point layer, then run obfuscate_sensitive_points on that."}
        return {"error": f"'{layer_name}' is not a point layer -- obfuscate_sensitive_points only handles point geometries."}

    problem = _obfuscation_size_problem(layer, method, radius, cell_size)
    if problem:
        return {"error": problem}
    admin_layer, problem = _obfuscation_inputs(method, radius, cell_size, admin_layer_name)
    if problem:
        return {"error": problem}

    out_name = output_layer_name or f"{layer_name}_obfuscated"
    crs = layer.crs().authid()
    new_layer = with_crs(QgsVectorLayer(f"Point?crs={crs}", out_name, "memory"), layer.crs())
    require_valid_layer(new_layer)
    provider = new_layer.dataProvider()
    provider.addAttributes(layer.fields())
    new_layer.updateFields()

    index, admin_features_by_id, to_admin, to_layer = _admin_snap_setup(method, admin_layer, layer)

    rng = random.Random(seed)  # noqa: S311  # nosec B311 (seeded sampling for reproducibility, not security)
    new_features = []
    unmatched_count = 0

    for feat in _ck.features(layer, "Vector: reading features"):
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        # PLAN-012 item 1: a MultiPoint feature has several points; asPoint() raises on it (QGIS 4.2 live CI: "MultiPoint geometry cannot be
        # converted to a point"). Each part is obfuscated on its own and written as its own feature with the same attributes.
        for pt in _geometry_points(geom):
            new_pt = _obfuscated_point(pt, method, radius, cell_size, rng, (index, admin_features_by_id, to_admin, to_layer))
            if new_pt is None:
                unmatched_count += 1
                continue

            new_feat = QgsFeature(new_layer.fields())
            new_feat.setGeometry(QgsGeometry.fromPointXY(new_pt))
            new_feat.setAttributes(feat.attributes())
            new_features.append(new_feat)

    provider.addFeatures(new_features)
    new_layer.updateExtents()
    QgsProject.instance().addMapLayer(new_layer)
    from .humanitarian_style import style_obfuscated_points
    style_obfuscated_points(new_layer)

    result = {
        "success": True,
        "layer_name": out_name,
        "method": method,
        "feature_count": len(new_features),
    }
    result["method_description"] = _OBFUSCATION_METHOD_WORDS[method]
    location_columns = _location_like_fields(f.name() for f in layer.fields())
    if location_columns:
        # The points moved, but every attribute was copied: these columns can still hold the exact place. Said here so it is not shared by mistake.
        result["warning"] = (f"The output keeps every attribute of '{layer_name}', including {', '.join(location_columns)}, which may hold the original location. "
                             "Remove or generalise those columns (delete_field) before this layer is shared or exported.")
    if method == "jitter":
        result["radius"] = radius
        if seed is not None:
            # The seed is deliberately NOT echoed: the method and radius are disclosed with the map, and a disclosed seed lets anyone
            # regenerate the offsets and subtract them, which undoes the protection (found by the 2026-12-19 line-by-line read).
            result["seed_note"] = ("A fixed seed was used, so the offsets can be reproduced by anyone who knows it and then removed. "
                                   "Keep the seed private and do not publish it with the map.")
    elif method == "grid_snap":
        result["cell_size"] = cell_size
    else:
        result["admin_layer_name"] = admin_layer_name
        if unmatched_count:
            result["unmatched_points_skipped"] = unmatched_count
    return result


# Supplies the geometry_validity check to the dataset status model, which may not import the tools (PLAN-040). The lambda looks
# diagnose_topology up when called so tests that patch it here still work.
from ...models import dataset_status as _dataset_status  # noqa: E402

_dataset_status.register_check_runner("geometry_validity", lambda layer_name: diagnose_topology(layer_name))  # noqa: PLW0108 (late lookup so patches apply)
