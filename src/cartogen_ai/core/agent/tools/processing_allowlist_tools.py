"""
run_allowlisted_processing_algorithm -- a Tier 2 slice of the tiered
allow-list model point 19's "larger question" describes
(docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md), sitting between
this codebase's ~150 declarative tools (Tier 1) and execute_pyqgis_script's
denylist sandbox (Tier 4, "LAST RESORT ONLY" per point 1's routing fix).
Runs exactly one Processing algorithm from a hard-coded allow-list
(_processing_allowlist.py, derived from this codebase's own existing
processing.run() call sites) with a caller-supplied flat params dict --
never executes Python code at all, so it has none of execute_pyqgis_script's
attack surface (no eval/exec, no denylist to bypass) while covering the
common "I need one Processing algorithm not wrapped by a dedicated tool"
case that would otherwise reach for raw script execution.

Deliberately does NOT touch or loosen execute_pyqgis_script's existing
sandbox in any way -- this is a new, narrower, safer path offered as a
preference, not a replacement.
"""

import contextlib
import difflib
import re
from ._layer_lookup import find_layer
from .registry import register_tool
from ._layer_checks import degrees_value_problem
from ... import _background_processing as _bg
from ._processing_allowlist import (ALLOWED_ALGORITHM_IDS, FILE_VECTOR_ALGORITHM_IDS, GRASS_ALGORITHM_IDS, INFO_REPORT_ALGORITHM_IDS, MUTATES_INPUT_ALGORITHM_IDS,
                                    RASTER_OUTPUT_ALGORITHM_IDS, parameter_violation)
from ...logger import log_event

try:
    from qgis.core import QgsApplication, QgsMeshLayer, QgsProcessingContext, QgsProject, QgsRasterLayer, QgsVectorLayer, QgsWkbTypes  # noqa: F401 -- QgsMeshLayer is looked up by name in layer_kind_violation
    import processing
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

# Any params key matching one of these (case-insensitive) is forced to an
# in-memory/temporary sink regardless of what value is supplied -- this
# tool's whole point is a bounded, in-memory Processing call, not a way to
# write to an arbitrary file path the way a dedicated, audited export tool
# (export_layer, write_provenance_sidecar) already does deliberately and
# visibly. Matches the exact "OUTPUT": "memory:" convention every existing
# processing.run() call in this codebase already uses.
_OUTPUT_KEY_SUFFIXES = ("output", "output_lines")
_SAFE_OUTPUT_VALUE = "memory:"
_SAFE_RASTER_OUTPUT_VALUE = "TEMPORARY_OUTPUT"   # a temporary file: rasters cannot go to "memory:"
REPORT_EXCERPT_CHARS = 4000     # PLAN-006 E2a: the most of an information report the model is given
MEMORY_COPY_LIMIT = 50000      # PLAN-005 rule R1: a file-backed vector result up to this many features is copied into a memory layer
# LR-7 (live run 2026-11-20, row C16): a bar chart request took 23 tool calls and left a list-unique-values table, a statistics-by-category table and
# two basic-statistics tables in the project, none asked for. These algorithms only REPORT: when the caller does not name the result, their table is
# read back to the model and not added to the project. Naming the result (new_layer_name) keeps it as a table, as before.
REPORT_TABLE_ALGORITHM_IDS = frozenset({
    "native:basicstatisticsforfields", "native:listuniquevalues", "qgis:statisticsbycategories", "native:statisticsbycategories",
    "native:rasterlayeruniquevaluesreport", "native:rasterlayerzonalstats",
})
TABLE_PREVIEW_ROWS = 50
TABLE_PREVIEW_CELL_CHARS = 120
MAX_STATISTICS = 40            # PLAN-005 rule R3: at most this many plain values from a result dictionary reach the model
MAX_STATISTIC_TEXT = 200


def keeps_table_out_of_project(alg_id, caller_named_it, is_spatial):
    """True when a report algorithm's unnamed, geometry-less result should be read back instead of added to the project. Pure."""
    return alg_id in REPORT_TABLE_ALGORITHM_IDS and not caller_named_it and not is_spatial


def table_preview(field_names, rows, cap=TABLE_PREVIEW_ROWS, cell_chars=TABLE_PREVIEW_CELL_CHARS):
    """{'fields', 'rows', 'row_count', 'truncated'}: the first `cap` rows of a table as plain lists, long text cut at `cell_chars`. Pure."""
    rows = list(rows)

    def cell(value):
        if value is None or isinstance(value, (bool, int, float)):
            return value
        text = str(value)
        return text if len(text) <= cell_chars else text[:cell_chars] + "..."
    return {"fields": list(field_names), "rows": [[cell(v) for v in row] for row in rows[:cap]], "row_count": len(rows), "truncated": len(rows) > cap}


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


def unknown_parameters(supplied_keys, defined_names):
    """Sorted parameter names the caller supplied that the algorithm does not define (case-sensitive, as Processing is). Pure.
    GitHub #163 (audit F27): these used to be passed straight through, so a typo was either silently ignored or surfaced as an
    unrelated Processing error."""
    defined = set(defined_names)
    return sorted(k for k in supplied_keys if k not in defined)


def _algorithm_definition(alg_id):
    """(parameter names, destination parameter names, raster destination names, output definitions) of the algorithm in the
    running registry, or None when it cannot be asked (no registry, unknown id). Callers fall back to the old behaviour then."""
    try:
        algorithm = QgsApplication.processingRegistry().algorithmById(alg_id)
        if algorithm is None:
            return None
        params = list(algorithm.parameterDefinitions())
        names = {p.name() for p in params}
        folder_destinations = {p.name() for p in params if p.isDestination() and str(p.type()) == "folderDestination"}
        destinations = {p.name() for p in params if p.isDestination()} - folder_destinations         # an optional folder output (pointstopath's OUTPUT_TEXT_DIR) must not get the "memory:" sink
        raster_destinations = {p.name() for p in params if p.isDestination() and "raster" in str(p.type()).lower()}
        layer_lists = {p.name() for p in params if str(p.type()) == "multilayer"}
        # a report (HTML) destination is a FILE, not a sink: "memory:" is not valid for it (PLAN-005 wave E1)
        file_destinations = {p.name() for p in params if p.isDestination() and str(p.type()) == "fileDestination"}
        return names, destinations, raster_destinations, list(algorithm.outputDefinitions()), layer_lists, _expected_layer_kinds(params), file_destinations, folder_destinations
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_algorithm_definition", error_class=type(_exc).__name__, error=True)
        return None


def harvest_outputs(output, definition=None, path_outputs=False):
    """[(key, value)] for every output of a finished algorithm that is a layer or a raster file path, in algorithm order. Pure
    given plain values: a value is a layer when it has setName(), or a raster path when the output is declared a raster. GitHub #163:
    only the key 'OUTPUT' used to be looked at, so multi-output algorithms lost their other results."""
    if not isinstance(output, dict):
        return []
    raster_keys = set()
    vector_keys = set()
    order = list(output.keys())
    if definition is not None:
        raster_keys = {d.name() for d in definition[3] if "raster" in str(d.type()).lower()}
        vector_keys = {d.name() for d in definition[3] if "vector" in str(d.type()).lower()} if path_outputs else set()
        declared = [d.name() for d in definition[3]]
        order = [k for k in declared if k in output] + [k for k in output if k not in declared]
    found = []
    for key in order:
        value = output[key]
        if hasattr(value, "setName") or (isinstance(value, str) and (key in raster_keys or key in vector_keys or (definition is None and key == "OUTPUT")) and value):
            found.append((key, value))
    return found


def scalar_results(output, skip_keys=()):
    """{key: value} for the plain numbers and short texts in an algorithm's result dictionary, in dictionary order. Pure.

    PLAN-005 rule R3: this is all the model learns from a statistics algorithm. A layer, a file path (the keys in `skip_keys`), a list, a dict
    or a long text is never passed on, and at most MAX_STATISTICS values are. The numbers are the algorithm's own (MEAN, COUNT, VOLUME ...)."""
    if not isinstance(output, dict):
        return {}
    found = {}
    for key, value in output.items():
        if key in skip_keys or hasattr(value, "setName") or isinstance(value, (list, tuple, dict, set, bytes)):
            continue
        if isinstance(value, (int, float)) or (isinstance(value, str) and 0 < len(value) <= MAX_STATISTIC_TEXT):   # a bool is an int
            found[str(key)] = value
        if len(found) >= MAX_STATISTICS:
            break
    return found


def _resolve_params(params, raster_output=False, destination_keys=None, raster_keys=None, layer_list_keys=None, temp_file_vectors=False,
                    file_keys=None, folder_keys=None):
    """Any string value that matches a layer currently loaded in the
    project is resolved to that QgsMapLayer object -- the same shape every
    existing processing.run() call in this codebase already uses
    ("INPUT": a_real_layer_object, not a name string). A string that
    doesn't match a loaded layer is passed through literally (e.g. a
    genuine text param, or "memory:"/"TEMPORARY_OUTPUT" for an output
    key). Non-string values (numbers, bools, lists) pass through
    unchanged -- this tool never accepts nested objects or code, only
    JSON-primitive params, so there's nothing here to execute.

    Confirmed live against QGIS 4.2.2: unlike this codebase's other
    processing.run() call sites, which always build their own OUTPUT key
    explicitly, a caller here may omit it entirely -- and Processing does
    NOT default it, it fails outright ("no value specified for parameter
    OUTPUT"). If the caller's params has neither OUTPUT nor OUTPUT_LINES
    at all, one is added ("OUTPUT": "memory:") -- every allow-listed
    algorithm's real call site (see _processing_allowlist.py) uses one of
    these two keys for its sink, so this default covers the whole list."""
    resolved = {}
    has_output_key = False
    for key, value in params.items():
        if folder_keys and key in folder_keys:
            continue            # a FOLDER output is never set: a caller's path is dropped and "memory:" is not a folder (pointstopath's OUTPUT_TEXT_DIR failed on Windows, 2026-11-20 row C15)
        key_lower = key.lower()
        if destination_keys is not None:
            is_destination = key in destination_keys
        else:
            is_destination = any(key_lower == suffix or key_lower.endswith("_" + suffix) for suffix in _OUTPUT_KEY_SUFFIXES)
        if is_destination:
            as_raster = (key in raster_keys) if raster_keys is not None else raster_output
            as_file = bool(file_keys) and key in file_keys
            resolved[key] = _SAFE_RASTER_OUTPUT_VALUE if (as_raster or as_file or temp_file_vectors) else _SAFE_OUTPUT_VALUE
            has_output_key = True
            continue
        if isinstance(value, str):
            layer = _find_layer_by_name(value)
            resolved[key] = layer if layer is not None else value
        elif isinstance(value, list) and layer_list_keys and key in layer_list_keys:
            # a multiple-layer parameter (stack of rasters, layers to merge): each name that is a loaded layer becomes that layer. Only
            # for parameters the algorithm declares as layer lists, so a list of FIELD names is never mistaken for layer names.
            resolved[key] = [(_find_layer_by_name(v) or v) if isinstance(v, str) else v for v in value]
        else:
            resolved[key] = value
    if destination_keys is not None:
        # every destination the algorithm defines gets a safe sink, whether or not the caller named it (a second output such as
        # OUTPUT_LINES used to be left unset, so Processing failed or wrote to its own default)
        for key in destination_keys:
            if key not in resolved:
                as_raster = (key in raster_keys) if raster_keys is not None else raster_output
                as_file = bool(file_keys) and key in file_keys
                resolved[key] = _SAFE_RASTER_OUTPUT_VALUE if (as_raster or as_file or temp_file_vectors) else _SAFE_OUTPUT_VALUE
    elif not has_output_key:
        resolved["OUTPUT"] = _SAFE_RASTER_OUTPUT_VALUE if raster_output else _SAFE_OUTPUT_VALUE
    return resolved


def _expected_layer_kinds(parameters):
    """{parameter name: "raster" | "vector" | "mesh"} for the layer parameters whose kind the algorithm fixes. A single-layer parameter says so
    by its type; a layer-list parameter by its layer type. Anything that accepts any layer is left out."""
    kinds = {}
    for p in parameters:
        if p.isDestination():
            continue
        kind = str(p.type())
        if kind == "raster":
            kinds[p.name()] = "raster"
        elif kind in ("source", "vector"):
            kinds[p.name()] = "vector"
        elif kind == "mesh":
            kinds[p.name()] = "mesh"
        elif kind == "multilayer":
            text = str(getattr(p, "layerType", lambda: "")()).lower()
            for word in ("raster", "mesh", "vector"):
                if word in text:
                    kinds[p.name()] = word
                    break
    return kinds


def layer_kind_violation(alg_id, resolved_params, kinds):
    """A message when a parameter that needs one kind of layer was given another (a raster where a table is needed, a vector in a stack of
    rasters), else None. Pure given the layer classes.

    rc45 smoke run: native:reclassifybylayer was given a raster as its reclassification TABLE and native:cellstackpercentile and
    cellstackpercentrankfromvalue ran for 3 to 10 minutes until Stop; CI had already found that vector layers handed to the cell-stack tools
    crash QGIS. Processing's own parameter check lets a wrongly-typed layer through to code that assumes the right type, so the kind is checked
    here before anything runs, for every algorithm and every layer parameter, not only raster stacks."""
    if not kinds:
        return None
    classes = {"raster": globals().get("QgsRasterLayer"), "vector": globals().get("QgsVectorLayer"), "mesh": globals().get("QgsMeshLayer")}
    for key, kind in sorted(kinds.items()):
        value = resolved_params.get(key)
        wanted = classes.get(kind)
        if value is None or wanted is None:
            continue
        for item in (value if isinstance(value, list) else [value]):
            if isinstance(item, (str, wanted)):
                continue                      # an unresolved name or path is Processing's to judge; a layer of the right kind is fine
            other = next((k for k, c in classes.items() if c is not None and k != kind and isinstance(item, c)), None)
            if other and hasattr(item, "name"):
                return (f"parameter '{key}' of '{alg_id}' needs a {kind} layer, but '{item.name()}' is a {other} layer. "
                        "Nothing was run; choose a layer of the right kind.")
    return None


def _raster_list_violation(alg_id, resolved_params, layer_list_keys):
    """A message when a raster-family algorithm is given a layer list that holds something other than raster layers, else None.

    CI run 38883595535 (package D/E probe): handing vector layers to native:cellstackpercentile, cellstackpercentrankfromrasterlayer and
    cellstackpercentrankfromvalue crashed the QGIS process (SIGSEGV) and hung native:rasterrank. Processing's own parameter check lets such a
    list through, and a crash would take the user's whole QGIS session with it, so the list is checked here. Every layer-list parameter in
    the raster family is a stack of rasters."""
    from ._processing_allowlist import RASTER_ALGORITHM_IDS
    # GRASS raster (r.*) and imagery (i.*) algorithms take stacks of rasters too; the vector ones (v.*) take vector lists and are not checked
    raster_stack = alg_id in RASTER_ALGORITHM_IDS or alg_id.startswith(("grass:r.", "grass:i."))
    if not raster_stack or not layer_list_keys:
        return None
    for key in layer_list_keys:
        values = resolved_params.get(key)
        if isinstance(values, list):
            bad = [v if isinstance(v, str) else getattr(v, "name", lambda: "a layer")() for v in values if not isinstance(v, QgsRasterLayer)]
            if bad:
                return (f"parameter '{key}' of '{alg_id}' must list raster layers only; these are not rasters or not loaded: "
                        f"{', '.join(map(str, bad))}.")
    return None


_HEATMAP_IDS = ("native:heatmapkerneldensityestimation", "qgis:heatmapkerneldensityestimation")


def heatmap_violation(alg_id, resolved_params):
    """A message when a kernel-density heatmap was asked for on a layer that is not points, or with a radius or cell size that is implausible in
    degrees, else None. Pure given the layer and numbers.

    Round-3 live smoke (rows D2 and E5, DEF-34): hotspot_analysis refused a 1-degree radius with the conversion, so the model ran this
    algorithm through the allowlist instead and got a heatmap with RADIUS 1 in degrees; and the same algorithm ran on a polygon layer
    (smoke_zones) and made a raster. The dedicated tool's guards were bypassed because `_geometry_limits` checks only qgis: ids, which is
    right for the algorithms it was tested on and says nothing about this one, so the heatmap gets its own check."""
    if alg_id not in _HEATMAP_IDS:
        return None
    layer = resolved_params.get("INPUT")
    if not hasattr(layer, "geometryType") or not hasattr(layer, "name"):
        return None                                # a name or path is Processing's to judge
    kind = layer.geometryType()
    kind = getattr(kind, "value", kind)
    if kind != 0:                                  # 0 is points; 1 lines, 2 polygons
        return (f"'{alg_id}' needs a point layer, but '{layer.name()}' is not a point layer. Nothing was run. Use centroids of the features as "
                "points (the centroids algorithm), or another analysis for lines and polygons.")
    for key, label in (("RADIUS", "the radius"), ("PIXEL_SIZE", "the cell size")):
        if key in resolved_params:
            problem = degrees_value_problem(layer, resolved_params[key], label)
            if problem:
                return problem + " Nothing was run."
    return None


_CELL_SIZE_RASTERIZERS = {"native:meshrasterize": "PIXEL_SIZE"}      # algorithms that turn a layer into a raster at a cell size the caller gives


def cell_size_violation(alg_id, resolved_params):
    """A message when the cell size asked for is larger than the whole input layer, else None. Pure given the layer and numbers.

    Round-3 live smoke (row B6, DEF-30): native:meshrasterize with PIXEL_SIZE 5 on a mesh 0.01 degrees wide. Older builds answered 'ran successfully with no new layer'; QGIS 4.2.2 answers
    'Could not write raster block: writeBlock() called on read-only provider' (re-run 2026-11-28), which says nothing about the cell size. One cell larger than the data cannot make a raster, so say so
    before running. Judged only when the cell size is in the layer's own units (no output CRS given, the same one, or a layer with no CRS), so a metres cell size on a degrees layer is never refused by mistake."""
    key = _CELL_SIZE_RASTERIZERS.get(alg_id)
    layer = resolved_params.get("INPUT")
    if not key or key not in resolved_params or not hasattr(layer, "extent"):
        return None
    try:
        cell = float(resolved_params[key])
        extent = layer.extent()
        width, height = float(extent.width()), float(extent.height())
        crs = layer.crs()
        layer_crs_known = bool(crs.isValid())
        authid = crs.authid() if layer_crs_known else ""
    except (TypeError, ValueError, AttributeError):
        return None
    output_crs = resolved_params.get("CRS_OUTPUT")
    output_text = output_crs if isinstance(output_crs, str) else getattr(output_crs, "authid", lambda: "")()
    if layer_crs_known and output_text and output_text != authid:
        return None                                  # different units possible: not this guard's to judge
    size = max(width, height)
    if cell <= 0 or size <= 0 or cell <= size:
        return None
    name = layer.name() if hasattr(layer, "name") else "the layer"
    return (f"The cell size {cell:g} is larger than the whole of '{name}', which spans only {width:g} x {height:g} in its own units, so the raster would have no cells. "
            f"Use a smaller cell size, for example {size / 100:g}. Nothing was run.")


def _check_raster_lists(alg_id, resolved_params, layer_list_keys, kinds=None):
    """Raises ValueError (reported as "'<alg>' failed: ...") when a layer list or a single layer is of the wrong kind; the algorithm is not run."""
    problem = (_raster_list_violation(alg_id, resolved_params, layer_list_keys) or layer_kind_violation(alg_id, resolved_params, kinds)
               or geometry_violation(alg_id, resolved_params, _geometry_limits(alg_id)) or heatmap_violation(alg_id, resolved_params)
               or cell_size_violation(alg_id, resolved_params))
    if problem:
        raise ValueError(problem)


_GEOMETRY_WORDS = {"vectorpoint": "Point", "vectorline": "Line", "vectorpolygon": "Polygon"}
_GEOMETRY_CODES = {0: "Point", 1: "Line", 2: "Polygon"}      # QgsProcessing::SourceType: TypeVectorPoint, TypeVectorLine, TypeVectorPolygon


def _source_geometry(data_type):
    """"Point", "Line" or "Polygon" for one declared source type, or None for anything else (any geometry, a table, a raster). QGIS 4.2.2 CI
    returned plain integers from dataTypes() (1 for lines), so integers are read as well as named enums."""
    name = getattr(data_type, "name", None)
    if isinstance(name, str):
        return _GEOMETRY_WORDS.get(name.lower().replace("_", ""))
    with contextlib.suppress(TypeError, ValueError):
        return _GEOMETRY_CODES.get(int(data_type))
    return None


def _geometry_limits(alg_id):
    """{parameter name: {"Point"/"Line"/"Polygon"}} for the source parameters that accept only some geometry types, else {}. A parameter that
    also accepts any geometry or a table is left out."""
    limits = {}
    if not alg_id.startswith("qgis:"):
        # CI run 40045990390: with every id checked, the all-algorithms probes failed for 11 GRASS and 3 native algorithms that ran fine on
        # other geometry types (GRASS imports any vector, and these native ones convert). Only the Python-implemented qgis: algorithms were seen
        # to die on the wrong type (rc48 B3), so only those are checked.
        return limits
    with contextlib.suppress(Exception):
        algorithm = QgsApplication.processingRegistry().algorithmById(alg_id)
        for p in algorithm.parameterDefinitions():
            if p.isDestination() or str(p.type()) != "source":
                continue
            kinds = [_source_geometry(t) for t in p.dataTypes()]
            if kinds and all(kinds):
                limits[p.name()] = set(kinds)
    return limits


def geometry_violation(alg_id, resolved_params, limits):
    """A message when a layer parameter that takes only some geometry types was given another (a polygon layer where lines are needed), else
    None. rc48 B3: qgis:linestopolygons run on a polygon layer died with a raw "setExteriorRing unexpected type QgsPolygon" TypeError, and the
    model then spent 28 calls trying other algorithms; a clear refusal on the first call lets it pick the right one. Pure given the layers."""
    if not limits:
        return None
    for key, allowed in sorted(limits.items()):
        value = resolved_params.get(key)
        if not hasattr(value, "geometryType") or not hasattr(value, "name"):
            continue                               # a name or path is Processing's to judge
        actual = None
        with contextlib.suppress(Exception):
            actual = QgsWkbTypes.geometryDisplayString(value.geometryType())
        if actual in ("Point", "Line", "Polygon") and actual not in allowed:
            wanted = " or ".join(sorted(a.lower() for a in allowed))
            return (f"parameter '{key}' of '{alg_id}' needs a {wanted} layer, but '{value.name()}' is a {actual.lower()} layer. Nothing was run; "
                    f"choose a {wanted} layer, or another algorithm for a {actual.lower()} layer.")
    return None


# rc45 smoke run: five native algorithms sat at "working on the road network" for 3 to 10 minutes on tiny test data before the tester pressed
# Stop. A run that long on a person's data is a hang, not an analysis; this bounds the wait. Large real analyses that need longer can use a
# dedicated tool (network analysis has no limit).
MAX_RUNTIME_S = 300.0

# Free-form-expression algorithms are not approved (they evaluate text as code); each has a dedicated, screened tool.
_DEDICATED_INSTEAD = {"gdal:rastercalculator": "raster_calculator", "qgis:rastercalc": "raster_calculator", "native:rastercalc": "raster_calculator",
                      "native:rastercalculator": "raster_calculator"}


def _not_approved_error(alg_id):
    """The refusal for an id that is not on the approved list, or None when it is approved."""
    if alg_id in ALLOWED_ALGORITHM_IDS:
        return None
    if alg_id in _DEDICATED_INSTEAD:
        # rc45 smoke run: asked for dem > 100 as a new layer, the model tried gdal:rastercalculator, was told it is not approved, and sent the
        # user to the QGIS menu, although the checked raster_calculator tool does exactly this.
        return {"error": f"'{alg_id}' is not approved; use the dedicated tool {_DEDICATED_INSTEAD[alg_id]} instead.",
                "use_tool": _DEDICATED_INSTEAD[alg_id]}
    return {
        "error": f"'{alg_id}' is not on the allowed algorithm list. Call find_processing_algorithm with a few words to search the "
                 f"{len(ALLOWED_ALGORITHM_IDS)} approved algorithms. "
                 "Use execute_pyqgis_script as a last resort if genuinely nothing else covers this."
    }


def _run_allowlisted(alg_id, resolved_params):
    """processing.run(alg_id, params), off the GUI thread when that is safe (rc20 audit A14, #221).

    An algorithm that changes the user's own layer (a selection) stays synchronous: edits to a project layer are only safe on the
    GUI thread, and so do Python-implemented algorithms (gdal:, qgis:), which crashed CI on a worker thread. A native algorithm that
    creates new data goes through QGIS's task runner, so a long one no longer shows "Not Responding" and Stop works. Outside a real GUI thread (tests, the kill-switch setting) this is exactly processing.run."""
    if alg_id in MUTATES_INPUT_ALGORITHM_IDS:
        return processing.run(alg_id, resolved_params)
    if not _bg.is_thread_safe_algorithm(alg_id) or not _bg.can_run_in_background():
        return _bg.run_synchronously_with_repaint(
            alg_id, lambda feedback: processing.run(alg_id, resolved_params) if feedback is None
            else processing.run(alg_id, resolved_params, feedback=feedback))
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    return _bg.run_algorithm(alg_id, resolved_params, context,
                             fallback=lambda a, p, context=None: processing.run(a, p), label=alg_id.split(":")[-1],
                             max_runtime_s=MAX_RUNTIME_S)


# The registration decorator must sit directly on run_allowlisted_processing_algorithm. PR #249 (rc24) put _run_allowlisted between
# the two, so the registry held the helper and every model call failed with "_run_allowlisted() got an unexpected keyword argument
# 'params'" (found in the 2026-10-13 hand test, row RC37-F4); direct calls from tests still worked, which hid it.
def centre_point_of_interest(alg_id, params, extent):
    """(params, note): r.sunmask.datetime's east and north (the point whose sun position is used; both required, no default) put back to the centre of
    the elevation layer when they are missing, not numbers, or outside its extent. rc48 B15 (API trace, 2026-10-23): the model passed east=2.0,
    north=2.0 for a DEM in metres and GRASS answered "Incorrect parameter value for east" on both runs. `extent` is (xmin, ymin, xmax, ymax) or
    None. r.sunmask.position is left alone: its two coordinates are optional there. Pure."""
    if alg_id != "grass:r.sunmask.datetime" or extent is None or not isinstance(params, dict):
        return params, None
    try:
        east, north = float(params.get("east")), float(params.get("north"))
        if extent[0] <= east <= extent[2] and extent[1] <= north <= extent[3]:
            return params, None
    except (TypeError, ValueError):
        pass
    fixed = dict(params)
    fixed["east"] = str(round((extent[0] + extent[2]) / 2, 6))
    fixed["north"] = str(round((extent[1] + extent[3]) / 2, 6))
    return fixed, (f"east and north were missing or outside the elevation layer, so the centre of the layer ({fixed['east']}, {fixed['north']}) "
                   f"was used as the point whose sun position is calculated.")


_RADIUS_HINT = {"grass:r.circle": " r.circle only fills cells between min and max (metres); without max the rings are not drawn, so pass max (and min)."}


def single_value_message(alg_id, value):
    """The warning for a raster whose cells all hold one value. rc48 B7: grass:r.circle without `max` ran fine but wrote a one-value raster, the
    styling tools then failed with "no data range", and the model re-ran the same algorithm until the loop guard stopped it. Saying so in the
    algorithm's own reply sends it back to the parameters instead. Pure."""
    return (f"The output raster holds a single value ({value:g}) in every cell, so it cannot be coloured or classified. Check the inputs and the "
            f"required size or distance parameters before running it again with the same arguments." + _RADIUS_HINT.get(alg_id, ""))


_EMPTY_HINT_ALGORITHM_IDS = frozenset({"native:extractbyexpression", "native:extractbylocation"})
_SCAN_FEATURE_CAP = 50_000         # features read to look for a typed value in every text field
_NEAR_CUTOFF = 0.75                # difflib ratio for "close to" (Taiz / Taizz / Ta'izz score above it)


def expression_literals(expression):
    """The quoted text values in a QGIS expression ('Taiz' in "ADM2_EN" = 'Taiz'), with '' unescaped, in order, no repeats. Pure."""
    out = []
    for raw in re.findall(r"'((?:[^']|'')*)'", str(expression or "")):
        value = raw.replace("''", "'")
        if value.strip() and value not in out:
            out.append(value)
    return out


def literal_matches(literal, counts_by_field):
    """Where a typed value really lives. `counts_by_field` is {field: {value: how many features hold it}}. Returns {"exact": [(field, n), ...] (the same text, any case),
    "near": [(field, value), ...] (close spellings, at most three per field)}. Pure.

    DEF-22 (owner's Taiz run, 2026-11-01): the cause of two 0-feature results was never known. The likeliest one is a value typed against the WRONG FIELD: 'Taiz' is a governorate, so
    "ADM2_EN" = 'Taiz' on a districts layer matches nothing while "ADM1_EN" = 'Taiz' matches the whole governorate. The first hint only listed some values of the field in the expression."""
    want = str(literal).strip().lower()
    exact, near = [], []
    for field, counts in counts_by_field.items():
        lowered = {}
        for value, n in counts.items():
            lowered.setdefault(str(value).strip().lower(), []).append((str(value), n))
        if want in lowered:
            exact.append((field, sum(n for _v, n in lowered[want])))
            continue
        near.extend((field, lowered[close][0][0]) for close in difflib.get_close_matches(want, list(lowered), n=3, cutoff=_NEAR_CUTOFF))
    return {"exact": exact, "near": near}


def empty_extract_hint(alg_id, facts):
    """Why an extraction returned nothing, from plain facts gathered off the layers (pure, so it is testable without QGIS).

    DEF-22, owner's Taiz run (2026-11-01): native:extractbyexpression for the Taiz districts and native:extractbylocation for the facilities
    both returned 0 features, the reply only said "check the inputs", and the model went on to try other routes. The log held no arguments,
    so the cause is unknown; what the reply can do is show the model what the layer actually holds, so it can correct a misspelt value or
    a wrong field. facts: input_name, input_count, fields (list), expression, values {field: [distinct values]}, other_name, other_count,
    crs_input, crs_other, extents_intersect (True/False/None)."""
    parts = []
    name = facts.get("input_name") or "the input layer"
    if facts.get("input_count") == 0:
        return f"{name} has 0 features, so nothing could be extracted: the input is empty, not the filter."
    if alg_id == "native:extractbyexpression":
        parts.append(f"The expression matched none of the {facts.get('input_count', '?')} features in {name}.")
        for field, values in (facts.get("values") or {}).items():
            shown = ", ".join(repr(v) for v in values[:12])
            more = " ..." if len(values) > 12 else ""
            parts.append(f"Values of field '{field}': {shown}{more}.")
        if not facts.get("values") and facts.get("fields"):
            parts.append("Fields available: " + ", ".join(facts["fields"][:30]) + ".")
        for literal, found in (facts.get("literals") or {}).items():
            fields_used = set(facts.get("values") or {})
            elsewhere = [(f, n) for f, n in found.get("exact", []) if f not in fields_used]
            if elsewhere and not [1 for f, _n in found.get("exact", []) if f in fields_used]:
                places = "; ".join(f"field '{f}' ({n} feature{'s' if n != 1 else ''})" for f, n in elsewhere[:4])
                parts.append(f"'{literal}' is not a value of the field(s) in the expression, but it IS a value of {places}: the filter probably names the wrong field.")
            elif found.get("near"):
                alike = "; ".join(f"'{v}' in field '{f}'" for f, v in found["near"][:4])
                parts.append(f"No feature holds exactly '{literal}'. Close spellings: {alike}.")
            elif not found.get("exact"):
                parts.append(f"'{literal}' is not a value of any text field of {name}.")
        parts.append("Check the spelling and case of the value and that the field name is quoted with double quotes.")
    elif alg_id in ("native:extractbylocation", "native:selectbylocation"):
        other = facts.get("other_name") or "the comparison layer"
        parts.append(f"No feature of {name} ({facts.get('input_count', '?')} features) satisfied the spatial test against {other} "
                     f"({facts.get('other_count', '?')} features).")
        if facts.get("other_count") == 0:
            parts.append(f"{other} is empty, so nothing can match: fix that layer first.")
        if facts.get("extents_intersect") is False:
            parts.append("The two layers' extents do not overlap at all.")
        if facts.get("crs_input") and facts.get("crs_other") and facts["crs_input"] != facts["crs_other"]:
            parts.append(f"The layers use different coordinate systems ({facts['crs_input']} and {facts['crs_other']}).")
    return " ".join(parts)


def _gather_empty_extract_facts(alg_id, params):
    """The facts empty_extract_hint needs, read from the resolved layer objects in `params`. Any failure returns what was read so far."""
    facts = {}
    with contextlib.suppress(Exception):
        layer = params.get("INPUT")
        facts.update(input_name=layer.name(), input_count=layer.featureCount(), fields=[f.name() for f in layer.fields()],
                     crs_input=layer.crs().authid())
        if alg_id == "native:extractbyexpression":
            expression = str(params.get("EXPRESSION") or "")
            facts["expression"] = expression
            values = {}
            for field in re.findall(r'"([^"]+)"', expression):
                if field in facts["fields"] and field not in values and len(values) < 3:
                    seen = []
                    for feature in layer.getFeatures():
                        value = feature[field]
                        if value not in seen and value is not None:
                            seen.append(value)
                        if len(seen) >= 40:
                            break
                    values[field] = sorted(seen, key=str)
            facts["values"] = values
            literals = expression_literals(expression)
            if literals:
                counts = {}
                text_fields = [f.name() for f in layer.fields() if f.typeName().lower() in ("string", "text", "varchar", "character varying")][:20]
                for n_seen, feature in enumerate(layer.getFeatures()):
                    if n_seen >= _SCAN_FEATURE_CAP:
                        break
                    for field in text_fields:
                        value = feature[field]
                        if isinstance(value, str) and value.strip():
                            bucket = counts.setdefault(field, {})
                            if len(bucket) < 5000 or value in bucket:
                                bucket[value] = bucket.get(value, 0) + 1
                facts["literals"] = {lit: literal_matches(lit, counts) for lit in literals[:4]}
        else:
            other = params.get("INTERSECT")
            facts.update(other_name=other.name(), other_count=other.featureCount(), crs_other=other.crs().authid())
            if facts.get("crs_input") == facts.get("crs_other"):
                facts["extents_intersect"] = layer.extent().intersects(other.extent())
    return facts


def _output_report(layer, alg_id, params=None):
    """feature_count and, for an empty vector or a one-value raster, a warning. The raster check samples the band (not every cell)."""
    if hasattr(layer, "featureCount"):
        count = layer.featureCount()
        out = {"feature_count": count}
        if count == 0:
            out["warning"] = "The output layer has 0 features -- check the inputs before treating this as a real empty result."
            if alg_id in _EMPTY_HINT_ALGORITHM_IDS and isinstance(params, dict):
                hint = empty_extract_hint(alg_id, _gather_empty_extract_facts(alg_id, params))
                if hint:
                    out["why_empty"] = hint
        return out
    with contextlib.suppress(Exception):
        from qgis.core import Qgis
        kind = Qgis.RasterBandStatistic
        stats = layer.dataProvider().bandStatistics(1, kind.Min | kind.Max, layer.extent(), 100000)
        if stats.minimumValue == stats.maximumValue:
            return {"warning": single_value_message(alg_id, stats.minimumValue)}
    return {}


def _with_sun_point(alg_id, params):
    """centre_point_of_interest for the elevation layer named in params; (params, None) when the layer cannot be found."""
    with contextlib.suppress(Exception):
        elevation = _find_layer_by_name(params.get("elevation")) if alg_id == "grass:r.sunmask.datetime" else None
        if elevation is not None:
            box = elevation.extent()
            return centre_point_of_interest(alg_id, params, (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()))
    return params, None


def _definition_keys(definition):
    """(destination_keys, raster_keys, layer_list_keys, file_keys, folder_keys) from an algorithm definition tuple, each None when there is no
    definition or the tuple is the shorter, older shape. Pure."""
    if definition is None:
        return None, None, None, None, None

    def at(index):
        return definition[index] if len(definition) > index else None
    return definition[1], definition[2], at(4), at(6), at(7)


def _changed_existing_layer_result(alg_id, target):
    """The reply for an algorithm whose result IS the user's own layer (for example a changed selection): never renamed, never called new."""
    result = {"success": True, "alg_id": alg_id, "changed_existing_layer": True,
              "message": f"'{alg_id}' changed the existing layer rather than creating a new one."}
    if hasattr(target, "name"):
        result["layer_name"] = target.name()
    if hasattr(target, "selectedFeatureCount"):
        result["selected_feature_count"] = target.selectedFeatureCount()
    return result


def _report_table_result(alg_id, table_layer, statistics, report_files, parameter_note):
    """The reply for a report algorithm's unnamed table (LR-7): its first rows are returned and the layer is NOT added to the project. None when
    the rows cannot be read, so the caller adds the layer as before and the answer is never lost."""
    with contextlib.suppress(Exception):
        names = [f.name() for f in table_layer.fields()]
        preview = table_preview(names, ([f[n] for n in names] for f in table_layer.getFeatures()))
        result = {"success": True, "alg_id": alg_id, "layer_created": False, "table": preview,
                  "message": (f"'{alg_id}' only reports, so its table is returned here ({preview['row_count']} rows) and was NOT added to the project. "
                              "Do not tell the user a layer exists. To keep it as a table, run it again with new_layer_name.")}
        if parameter_note:
            result["parameter_note"] = parameter_note
        message = result["message"]
        _with_report_fields(result, statistics, report_files)
        result["message"] = message          # _with_report_fields words a numbers-only result; this one must keep its "not added" warning
        return result
    return None


def _output_layers(harvested, file_vectors, raster_keys):
    """[(output key, layer)] for the harvested outputs that are, or load as, a layer. A raster algorithm (or a GRASS vector one) returns the path
    of the file it wrote; that is opened here. Outputs that are not layers are left out."""
    layers = []
    for key, harvested_value in harvested:
        value = harvested_value
        if isinstance(value, str):
            value = _load_output_path(value, as_vector=file_vectors and key not in (raster_keys or ()))
        if value is not None and hasattr(value, "setName"):
            layers.append((key, value))
    return layers


@register_tool(
    "run_allowlisted_processing_algorithm",
    "Runs one QGIS Processing algorithm from a fixed, pre-approved list -- prefer this over "
    "execute_pyqgis_script when the task is achievable via a single Processing algorithm that "
    "isn't already covered by a dedicated tool. It calls only the named, pre-approved algorithm with "
    "the given parameters and never accepts a FORMULA or EXTRA (raw backend arguments) parameter; "
    "algorithms that evaluate free-form expressions as code (such as the GDAL raster calculator) are "
    "not on the list. Only algorithms already used elsewhere in this codebase "
    "are allowed -- an unlisted algorithm id is rejected outright, not run. Output is always kept "
    "in-memory as a new project layer (auto-named), never written to a file path -- use a "
    "dedicated export tool (export_layer, export_to_csv) afterward if a file is actually needed. "
    "Don't specify the output (destination) parameters yourself -- they are set automatically and any "
    "value you give is ignored. An unknown parameter name is rejected before the algorithm runs, with the list of valid names; an algorithm with several outputs returns each as its own layer (additional_outputs); native:selectbylocation changes the selection of the existing layer instead of creating one. Any string parameter value matching a currently-loaded layer's "
    "name is automatically resolved to that layer; every other value is passed through as-is.",
    {
        "type": "object",
        "properties": {
            "alg_id": {
                "type": "string",
                "description": "Processing algorithm id, e.g. 'native:buffer'. Must be an approved id; call find_processing_algorithm to search the approved list by words and see each algorithm's exact parameter names.",
            },
            "params": {
                "type": "object",
                "description": "Flat dict of algorithm parameters, e.g. {\"INPUT\": \"my_layer\", \"DISTANCE\": 500}. String values matching a loaded layer's name are resolved to that layer automatically.",
            },
            "new_layer_name": {
                "type": "string",
                "description": "Name to give the algorithm's output layer once added to the project. Defaults to '<alg_id>_output' if omitted -- and an omitted name is treated as a signal that this output is an internal/scratch step (e.g. a reprojection before a buffer), so it's added to the project hidden (unchecked in the layer tree) rather than cluttering the visible map. Give this an explicit name whenever the output IS the deliverable you want the user to see.",
            },
        },
        "required": ["alg_id", "params"],
    },
    # QGIS vocabulary audit 2026-10-14 (91 plain menu-style phrases): these were not offered. The Processing tool covers the algorithms in
    # _processing_allowlist.py; phrases are the names users know from the Processing toolbox and the Vector/Raster menus.
    keywords=[
        "mesh edges", "mesh faces", "mesh vertices", "mesh on grid", "mesh contours", "rasterize mesh", "mesh dataset",
        "surface to polygon", "grass", "grass gis", "grass algorithm", "r.watershed", "r.slope.aspect", "r.cost", "r.viewshed",
        "v.buffer", "v.clean", "v.net", "add geometry attributes", "affine transform", "approximate medial axis",
        "bounding box of each", "bounding boxes", "check validity", "collect geometries", "concave hull",
        "convert geometry type", "convert to curved geometries", "convert to multipart", "create wedge buffers", "delete holes",
        "delete the holes", "densify", "densify by count", "densify by interval", "dissolve coverage", "drop m z values",
        "explode lines", "explode the lines", "extend lines", "extract clip by extent", "extract vertices", "extrude",
        "fill gaps between polygons", "fill the holes", "filter vertices by m value", "filter vertices by z value",
        "force polygons", "force polygons clockwise", "force polygons counter clockwise", "force right hand rule",
        "geodesic line split at antimeridian", "interpolate point on line", "keep n biggest parts", "line substring",
        "lines to polygons", "merge lines", "minimum bounding", "minimum bounding geometry", "minimum enclosing circles",
        "multi ring buffer", "offset lines", "offset the lines", "oriented bounding box", "oriented minimum bounding box",
        "orthogonalize", "point on surface", "points along", "points along geometry", "points displacement",
        "pole of inaccessibility", "polygonize", "polygons to lines", "project points", "promote to multi",
        "promote to multipart", "rectangles ovals diamonds", "remove duplicate vertices", "remove null geometries",
        "remove parts by area", "remove parts by length", "reverse line", "reverse line direction", "reverse the line",
        "right hand rule", "rotate the features", "roundness", "segmentize", "segmentize by maximum angle",
        "segmentize by maximum distance", "set m value", "set z value", "simplify coverage", "single sided buffer",
        "smooth the geometr", "smooth the line", "smooth the polygon", "snap geometries to layer", "snap points to grid",
        "snap the points to", "split lines by maximum length", "split with lines", "subdivide the", "swap x and y",
        "swap x and y coordinates", "tapered buffer", "tapered buffers", "boundary of the polygon", "boundary of each polygon",
        "outline of the polygons as lines", "translate the", "validate coverage", "variable width buffer", "wedge buffer",
        "delete duplicate geometries", "drop geometries", "drop the geometries", "extract within distance",
        "filter by geometry type", "drop field", "drop the field", "retain fields", "delete duplicates by attribute",
        "random extract", "random extract within subsets", "join attributes by location summary", "detect dataset changes",
        "detect vector changes", "array of translated features", "array of offset", "check geometry", "check the geometry",
        "geometry check", "small angles", "small polygons", "dangle end", "degenerate polygons", "duplicated geometries",
        "duplicated vertices", "polygons exceeding boundaries", "lines intersecting", "missing vertices along borders",
        "strictly multipart", "sliver polygons", "small segments", "self contacts", "self intersections", "climb along line",
        "distance matrix", "distance to nearest hub", "create layer from extent", "create layer from point", "join by lines",
        "hub lines", "mean coordinate", "shortest line between features", "text to float", "topological coloring",
        "random points in polygons", "random points on lines", "random points along line", "random points in layer bounds",
        "extract by expression", "geometry by expression", "order by expression", "add autoincremental field",
        "random points inside polygons", "autoincrement", "symmetrical difference", "symmetric difference", "k-means", "kmeans",
        "k means cluster", "dbscan", "reclassify", "reclassification", "sample raster", "raster sampling", "raster values at",
        "join by nearest", "join attributes by location", "count points in polygon", "count points in each",
        "points per polygon", "points in each polygon", "cell statistics", "tin interpolation", "idw",
        "statistics by categories", "pansharp", "shortest path", "extract by location", "create grid", "create a grid",
        "make a grid", "fishnet", "regular grid", "native:", "gdal:", "qgis:", "processing algorithm", "processing toolbox",
        "build virtual raster", "clip raster by extent", "fill nodata", "grid with moving average", "grid with data metrics",
        "grid with inverse distance", "grid with nearest neighbor", "grid with linear interpolation", "gdal hillshade",
        "gdal slope", "gdal aspect", "near black", "pct to rgb", "rgb to pct", "raster proximity", "proximity map",
        "distance to the nearest", "rearrange bands", "roughness of the dem", "sieve the raster", "sieve",
        "topographic position index", "terrain ruggedness index", "convert raster format", "warp the raster",
        "reproject the raster", "resample the raster", "cell stack percentile", "cell stack percent rank",
        "create constant raster", "create random raster", "dtm filter", "equal to frequency", "greater than frequency",
        "less than frequency", "highest position in raster stack", "lowest position in raster stack",
        "feature preserving dem smoothing", "gaussian blur", "raster layer properties", "raster layer zonal statistics",
        "raster rank", "ruggedness index", "total curvature", "zonal histogram", "zonal minimum maximum point", "fill sinks",
        "fuzzify raster", "raster boolean and", "raster boolean or", "rescale raster", "round raster", "reclassify by layer",
        "raster minimum maximum", "viewshed", "cell stack", "add unique value index field", "add x y fields to layer",
        "convert spatial bookmarks to layer", "find projection", "assign projection to the layer", "extract by attribute value",
        "rename a table field", "extract selected features to a new layer", "split features by character",
        "create points layer from table", "align points to features", "overlap analysis", "extract network end points",
        "line density", "kernel density heatmap", "raster pixels to points", "raster pixels to polygons",
        "generate points at pixel centroids inside polygons", "regular points", "service area from a layer of facilities",
        "shortest path from a layer to a point", "st-dbscan", "sum line lengths", "validate network", "extract m values",
        "extract z values", "extract specific vertices", "line intersections", "difference of multiple layers",
        "intersection of multiple layers", "union of multiple layers", "set m value from raster", "drape the lines on the dem",
        "extract layer extent as a polygon", "rasterize the vector to a raster", "random points in extent",
        "add field to attributes table",
    ],
)
def run_allowlisted_processing_algorithm(alg_id, params, new_layer_name=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    refusal = _not_approved_error(alg_id)
    if refusal:
        return refusal
    if not isinstance(params, dict):
        return {"error": "params must be an object/dict of algorithm parameters."}
    violation = parameter_violation(alg_id, params)
    if violation:
        return {"error": violation}

    # GRASS exports its results to files, so a vector destination cannot be 'memory:'; it gets a temporary file like a raster does and
    # the path it returns is loaded as a vector layer below.
    is_grass = alg_id in GRASS_ALGORITHM_IDS
    file_vectors = is_grass or alg_id in FILE_VECTOR_ALGORITHM_IDS     # these return the path of a vector file they wrote
    definition = _algorithm_definition(alg_id)
    if definition is not None:
        wrong = unknown_parameters(params.keys(), definition[0])
        if wrong:
            return {"error": f"'{alg_id}' has no parameter(s) {wrong}. Its parameters are: {sorted(definition[0])}.",
                    "rejected_before_running": True}
    destination_keys, raster_keys, layer_list_keys, file_keys, folder_keys = _definition_keys(definition)

    params, parameter_note = _with_sun_point(alg_id, params)
    try:
        resolved_params = _resolve_params(params, raster_output=alg_id in RASTER_OUTPUT_ALGORITHM_IDS,
                                          destination_keys=destination_keys, raster_keys=raster_keys,
                                          layer_list_keys=layer_list_keys, temp_file_vectors=file_vectors, file_keys=file_keys, folder_keys=folder_keys)
        _check_raster_lists(alg_id, resolved_params, layer_list_keys, definition[5] if definition is not None and len(definition) > 5 else None)
        output = _run_allowlisted(alg_id, resolved_params)
    except _bg.AnalysisCancelledError as e:
        timed_out = isinstance(e, _bg.AnalysisTimedOutError)
        return {"error": str(e) if timed_out else f"Stopped before '{alg_id}' finished. Nothing was added to the project.",
                "cancelled": True, **({"timed_out": True} if timed_out else {})}
    except Exception as e:
        return {"error": f"'{alg_id}' failed: {e}"}

    if alg_id in MUTATES_INPUT_ALGORITHM_IDS:
        return _changed_existing_layer_result(alg_id, resolved_params.get("INPUT"))

    harvested = harvest_outputs(output, definition, path_outputs=file_vectors)
    # PLAN-005 wave E1: the plain numbers of a statistics result, and the temporary report file(s) the algorithm wrote
    statistics = scalar_results(output, skip_keys=set(file_keys or ()) | {k for k, _ in harvested})
    report_files = {k: v for k, v in (output.items() if isinstance(output, dict) else []) if file_keys and k in file_keys and isinstance(v, str) and v}
    layers = _output_layers(harvested, file_vectors, raster_keys)
    if not layers:
        made_for_layers = (destination_keys or set()) - (file_keys or set())
        return _with_report_fields(no_layer_result(alg_id, made_for_layers, raster_keys, params.keys()), statistics, report_files)
    if alg_id in FILE_VECTOR_ALGORITHM_IDS:
        layers = [(key, _small_result_in_memory(layer)) for key, layer in layers]
    primary_key, new_layer = layers[0]
    if len(layers) == 1 and keeps_table_out_of_project(alg_id, new_layer_name is not None, bool(getattr(new_layer, "isSpatial", lambda: True)())):
        table_result = _report_table_result(alg_id, new_layer, statistics, report_files, parameter_note)
        if table_result is not None:
            return table_result

    # IMPLEMENTATION_TRACKER.md §1.9, option 1 (narrow fix, 2026-09-24): a real turn calling this
    # tool 4x to reproject/buffer/intersect its way to one answer left 3 purely-internal scratch
    # layers fully visible and unaccounted-for in the model's own set_layer_order call, cluttering
    # the map. Can't default to always-hidden -- plenty of allowed algorithms (native:buffer for a
    # requested buffer map) ARE the deliverable, and output_router.satisfied()'s `layer` branch
    # relies on seeing them rendered. Betting on an implicit convention instead: if the caller
    # bothered to name the output, treat that as "this is a result I mean to keep visible"; if it
    # fell back to the auto-generated "<alg_id>_output" name, treat it as scratch and hide its
    # checkbox (still added to the project/legend -- inspectable, exportable, just not cluttering
    # the visible map by default). Not a schema change, so no prompt-rule update needed; if this
    # naming-convention bet doesn't hold up in practice, the tracker entry lists the costlier
    # explicit `visible` parameter as the real fix.
    caller_named_it = new_layer_name is not None
    layer_name = new_layer_name or f"{alg_id.split(':')[-1]}_output"
    new_layer.setName(layer_name)
    project = QgsProject.instance()
    project.addMapLayer(new_layer)
    if not caller_named_it:
        layer_node = project.layerTreeRoot().findLayer(new_layer.id())
        if layer_node is not None:
            layer_node.setItemVisibilityChecked(False)

    result = {"success": True, "alg_id": alg_id, "layer_name": layer_name, "visible": caller_named_it}
    if not caller_named_it:
        # 1.18.4 smoke A12 (DEF-19): hidden 'buffer_output' and 'deletecolumn_output' layers were left in the project after the answer was built. They are
        # hidden on purpose (an unnamed output is scratch), but nothing told the model they were its to tidy up, so they stayed.
        result["scratch_note"] = (f"'{layer_name}' is a hidden intermediate (no new_layer_name was given). If a later step does not use it and it is not part of the answer, "
                                  "remove it with remove_layer before you finish; if it IS the answer, give it a name and make it visible.")
    if parameter_note:
        result["parameter_note"] = parameter_note
    # a result with the default look beats a failed tool call
    with contextlib.suppress(Exception):
        from .output_style import style_algorithm_output
        styled = style_algorithm_output(new_layer, alg_id)
        if styled:
            result["styled_as"] = styled
    _with_report_fields(result, statistics, report_files)
    if alg_id in FILE_VECTOR_ALGORITHM_IDS:
        result["temporary"] = True
        result["temporary_note"] = ("This result is temporary: it is not saved with the project. Ask to save it (export_layer) to keep it.")
    result.update(_output_report(new_layer, alg_id, resolved_params))

    # GitHub #163: algorithms with several outputs (for example a lines output AND a points output) return all of them, each as its
    # own layer named <layer_name>_<output key>; the first output keeps the plain name above.
    kept, left_out = split_reject_outputs(layers[1:], params.keys())
    extra = _add_extra_outputs(kept, layer_name, alg_id, caller_named_it, project)
    if left_out:
        result["left_out_outputs"] = left_out
        result["left_out_note"] = ("The features the algorithm did NOT keep were not added as a layer (" + ", ".join(f"{e['output']}: {e.get('feature_count', '?')} features" for e in left_out)
                                   + "). Mention the count if it matters; to keep them as a layer, run it again naming that output in params.")
    if extra:
        result["primary_output"] = primary_key
        result["additional_outputs"] = extra
    return result


# The "features that failed the test" outputs of the extract and join algorithms. They are optional and only a by-product; a memory sink is still given (Processing needs one or drops
# the count), but the layer is added only when the caller named the output in params.
REJECT_OUTPUT_KEYS = frozenset({"FAIL_OUTPUT", "NON_MATCHING", "UNJOINABLE", "UNMATCHED"})


def split_reject_outputs(extra_layers, requested_keys):
    """(kept, left_out) of the second and later outputs: a reject output (REJECT_OUTPUT_KEYS) the caller did not ask for is left out and summarised as
    {'output', 'feature_count'}; everything else is kept. Pure given layer objects.

    rc24 four-row rerun (2026-12-23, row C30, request t4): native:extractbyattribute added 'Yemen ADM2 boundaries — HDX GeoJSON_fail_output' (the 23
    features that were not ADM2) next to the 335 it was asked for; nothing used it and it stayed in the project. Before this every output was added."""
    asked = {str(k).upper() for k in (requested_keys or ())}
    kept, left_out = [], []
    for key, layer in extra_layers:
        if str(key).upper() in REJECT_OUTPUT_KEYS and str(key).upper() not in asked:
            entry = {"output": key}
            with contextlib.suppress(Exception):
                entry["feature_count"] = layer.featureCount()
            left_out.append(entry)
        else:
            kept.append((key, layer))
    return kept, left_out


def _add_extra_outputs(extra_layers, layer_name, alg_id, caller_named_it, project):
    """Adds the second and later outputs of a multi-output algorithm to the project, each named <layer_name>_<output key>, styled by the
    algorithm's kind, and hidden when the caller did not name the result. Returns the per-output summaries."""
    extra = []
    for key, layer in extra_layers:
        extra_name = f"{layer_name}_{key.lower()}"
        layer.setName(extra_name)
        project.addMapLayer(layer)
        node = project.layerTreeRoot().findLayer(layer.id())
        if node is not None and not caller_named_it:
            node.setItemVisibilityChecked(False)
        entry = {"output": key, "layer_name": extra_name}
        if hasattr(layer, "featureCount"):
            entry["feature_count"] = layer.featureCount()
        # rc45 smoke run: grass:r.slope.aspect and the other multi-output algorithms opened plain grey, because only the FIRST output was ever
        # styled. Every output gets the look the algorithm's kind calls for.
        with contextlib.suppress(Exception):
            from .output_style import style_algorithm_output
            styled_extra = style_algorithm_output(layer, alg_id)
            if styled_extra:
                entry["styled_as"] = styled_extra
        extra.append(entry)
    return extra


_CELL_SIZE_KEYS = ("PIXEL_SIZE", "CELL_SIZE", "CELLSIZE", "RESOLUTION")


def no_layer_result(alg_id, layer_destinations, raster_keys, parameter_names):
    """The reply for an algorithm that finished but harvested no layer. When it declares an output layer that did not appear, the message says
    plainly that no layer was made, and for a raster with a cell-size parameter it names the usual cause; otherwise the old wording stays (an
    algorithm that only reports numbers or changes something). Pure given names.

    Round-3 live smoke (row B6, DEF-30): native:meshrasterize with PIXEL_SIZE 5 on a mesh a fraction of a degree wide answered "ran successfully
    with no new layer output"; the two calls after it failed with "writeBlock() called on read-only provider". The success wording let the
    assistant go on as if a raster existed, and nothing pointed at the cell size, which was far larger than the data."""
    result = {"success": True, "alg_id": alg_id, "message": f"'{alg_id}' ran successfully with no new layer output."}
    if not layer_destinations:
        return result
    result["layer_created"] = False
    note = f"'{alg_id}' finished but made NO layer, so there is nothing new in the project. Do not tell the user a result layer exists."
    cell_keys = [k for k in _CELL_SIZE_KEYS if k in (parameter_names or ())]
    if raster_keys and cell_keys:
        note += (f" For a raster the usual cause is a {cell_keys[0]} larger than the data's extent (it is in the layer's own units, degrees for"
                 " latitude/longitude); try a much smaller cell size.")
    result["message"] = note
    return result


def _with_report_fields(result, statistics, report_files):
    """Adds a statistics algorithm's numbers and temporary report file(s) to `result` (PLAN-005 wave E1) and returns it."""
    if statistics:
        result["statistics"] = statistics
        if "layer_name" not in result:
            result["message"] = f"'{result['alg_id']}' ran successfully; its numbers are in 'statistics'."
    if report_files:
        result["report_files"] = report_files
        result["report_note"] = "The report is a temporary file; it is not part of the project and is not kept."
        if result.get("alg_id") in INFO_REPORT_ALGORITHM_IDS:
            excerpt = report_excerpt(next(iter(report_files.values())))
            if excerpt:
                result["report_text"], result["report_text_truncated"] = excerpt
    return result


def report_excerpt(path, limit=REPORT_EXCERPT_CHARS):
    """(text, truncated) read from the plugin's OWN temporary report file, at most `limit` characters, with the <pre> wrapper QGIS adds removed; None when it cannot be read.
    Only ever called with a path the algorithm wrote to a temporary file the plugin chose (never one the caller supplied). Pure apart from the read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            raw = fh.read(limit * 2 + 16)
    except OSError:
        return None
    text = raw.strip()
    if text.startswith("<pre>"):
        text = text[5:]
    text = text.replace("</pre>", "").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").strip()
    return text[:limit], len(text) > limit


def _small_result_in_memory(layer):
    """PLAN-005 rule R1: a vector result that came back as a temporary file is copied into a memory layer when it is small, so the project does not
    keep pointing at a temporary file that is gone after a restart. A larger result, or one that cannot be copied, stays as the file layer."""
    with contextlib.suppress(Exception):      # a result that cannot be copied is still a usable file layer
        if hasattr(layer, "featureCount") and layer.featureCount() <= MEMORY_COPY_LIMIT and hasattr(layer, "materialize"):
            from qgis.core import QgsFeatureRequest
            copy = layer.materialize(QgsFeatureRequest())
            if copy is not None and copy.isValid():
                return copy
    return layer


def _load_output_path(path, as_vector=False):
    """The layer an algorithm's file output holds, or None when QGIS cannot open it. Rasters are the default; GRASS vector results come
    back as a file path too and are opened as a vector layer."""
    loaded = QgsVectorLayer(path, "grass_output", "ogr") if as_vector else QgsRasterLayer(path, "raster_output")
    return loaded if loaded.isValid() else None


def search_allowed_algorithms(query, names=None, limit=15):
    """[(id, name)] of approved algorithms whose id or display name contains every word of `query`, best first. Pure: `names` maps
    id to display name (ids without one are searched by id only)."""
    from ._processing_allowlist import FAMILY_NAMES
    names = dict(FAMILY_NAMES if names is None else names)
    words = [w for w in str(query or "").lower().replace("_", " ").split() if len(w) > 1]
    scored = []
    for alg_id in sorted(ALLOWED_ALGORITHM_IDS):
        haystack = (alg_id.lower() + " " + str(names.get(alg_id, "")).lower()).replace("_", " ")
        hits = sum(1 for w in words if w in haystack)
        if words and hits == len(words):
            scored.append((-hits, alg_id))
        elif not words:
            scored.append((0, alg_id))
    found = [(alg_id, names.get(alg_id, "")) for _score, alg_id in sorted(scored)[:limit]]
    if words and len(found) < limit:
        # rc46: describe what you want and the topic index finds it ("fill the gaps in my elevation raster" -> r.fillnulls); before this
        # only a query whose every word was inside an algorithm's id or name found anything.
        from ..algorithm_topics import rank
        have = {alg_id for alg_id, _name in found}
        for alg_id, _score, _hits in rank(query, limit=limit):
            if alg_id in ALLOWED_ALGORITHM_IDS and alg_id not in have and len(found) < limit:
                found.append((alg_id, names.get(alg_id, "")))
                have.add(alg_id)
    return found


def _browse_family(family):
    """The approved algorithms of one family as a short list (id, name, what it is for), so a model can pick by meaning when its search words
    did not match any algorithm's name. Pure data: needs no QGIS."""
    from ..algorithm_topics import about, family_ids
    from ._processing_allowlist import FAMILY_NAMES
    ids = family_ids(family)
    if ids is None:
        return {"error": f"Unknown family '{family}'. Use geometry, table, analysis, expression, raster, mixed, grass or mesh."}
    items = []
    for alg_id in ids:
        entry = {"id": alg_id, "name": FAMILY_NAMES.get(alg_id) or alg_id.split(":", 1)[1]}
        phrase = about(alg_id)
        if phrase:
            entry["for"] = phrase
        items.append(entry)
    return {"success": True, "family": family, "count": len(items), "algorithms": items,
            "message": "Pick the one that does what the user wants, then call find_processing_algorithm with its algorithm_id for its parameters."}


@register_tool(
    "find_processing_algorithm",
    "Search the approved QGIS Processing algorithms by a few words (for example 'densify', 'polygons to lines', 'smooth') and get each "
    "match's id, name and exact parameter names with types and defaults, ready for run_allowlisted_processing_algorithm. Read-only. "
    "With algorithm_id set, returns just that algorithm's parameters.",
    {"type": "object", "properties": {"query": {"type": "string"}, "algorithm_id": {"type": "string"},
                                      "family": {"type": "string", "description": "Browse one family instead of searching: geometry, table, analysis, "
                                                 "expression, raster, mixed, grass or mesh. Lists id, name and what each is for."}},
     "required": []},
    # M1 (2026-10-14). inspect_canvas_visually is here because the new basemap/web-layer tools mention "map" and pushed it out of the
    # top 40 for "look at the map" (caught by tests/test_qgis_coverage_ratchet.py): a tool that only matched on a description word
    # loses to any newcomer that uses the same word, so the phrases users actually say are pinned.
    keywords=[
        "which grass", "grass algorithms", "grass commands", "which processing algorithm", "processing algorithm",
        "processing tool for", "is there a tool for", "is there an algorithm", "list the processing", "what algorithms",
        "which algorithm", "available algorithms", "qgis algorithm",
    ],
)
def find_processing_algorithm(query="", algorithm_id=None, family=None):
    if family:
        return _browse_family(family)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    from ._processing_allowlist import FAMILY_NAMES
    if algorithm_id:
        matches = [(algorithm_id, FAMILY_NAMES.get(algorithm_id, ""))] if algorithm_id in ALLOWED_ALGORITHM_IDS else []
        if not matches:
            return {"error": f"'{algorithm_id}' is not on the approved list. Search with a few words instead."}
    else:
        matches = search_allowed_algorithms(query)
    results = []
    for alg_id, name in matches:
        entry = {"id": alg_id, "name": name}
        try:
            algorithm = QgsApplication.processingRegistry().algorithmById(alg_id)
            entry["name"] = name or algorithm.displayName()
            entry["parameters"] = [
                {"name": p.name(), "type": str(p.type()), "default": _plain(p.defaultValue())}
                for p in algorithm.parameterDefinitions() if not p.isDestination()]
            entry["outputs_are_kept_in_memory"] = True
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="find_processing_algorithm", error_class=type(_exc).__name__, error=True)
            entry["parameters"] = "not available in this QGIS session"
        results.append(entry)
    if not results:
        return {"success": True, "matches": [],
                "message": f"No approved algorithm matches '{query}'. Describe the result you want in other words, or browse a family with "
                           "family=geometry, table, analysis, expression, raster, mixed, grass or mesh; or use a dedicated tool."}
    return {"success": True, "matches": results}


def _plain(value):
    return value if isinstance(value, (int, float, str, bool)) or value is None else str(value)
