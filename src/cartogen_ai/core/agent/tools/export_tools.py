"""
Export & Reporting Tools for Cartogen AI.
"""

import math
import types
import os
import json
import tempfile
import datetime
from ._layer_lookup import find_layer
from ._scope import add_scope
from ._memory_layer import keep_crs
from ... import _chunked as _ck
from .registry import register_tool
from ._paths import fit_file_stem, resolve_output_path, temp_location_note
from ._qgis_enum_compat import resolve_qgis_enum
from ...models import sensitivity as _sens
from .analysis_tools import _parse_date
from .styling_tools import apply_categorized_style
from ....infrastructure.settings_keys import PROJECT_PROPERTY_FETCHED_AT
import contextlib
from ._layer_checks import require_valid_layer
from ...expression_quote import quote_column, quote_text
from ...field_types import has_type
from ...logger import log_event

try:
    from qgis.core import (
        QgsProject, QgsVectorFileWriter, QgsCoordinateTransformContext,
        QgsCoordinateReferenceSystem, QgsCoordinateTransform,
        QgsVectorLayer, QgsFeature, QgsWkbTypes, QgsApplication, QgsRasterLayer,
    )
    from qgis.utils import iface
    QGIS_AVAILABLE = True
    # QGIS 4.x/Qt6 scopes this under QgsVectorFileWriter.WriterError.NoError;
    # QGIS 3.x/Qt5 exposes it flat as QgsVectorFileWriter.NoError. Resolved
    # once at import time rather than assuming one form -- see
    # _qgis_enum_compat.py.
    _VFW_NO_ERROR = resolve_qgis_enum(QgsVectorFileWriter, "WriterError", "NoError")
except ImportError:
    QGIS_AVAILABLE = False
    iface = None
    _VFW_NO_ERROR = None


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


def _check_shapefile_field_names(layer):
    """Preflight check for ESRI Shapefile export replicating OGR/DBF laundering.
    ESRI Shapefile (DBF) limits field names to 10 characters and is case-insensitive.
    OGR truncates names to 10 characters and resolves case-insensitive collisions
    by laundering conflicting names with numeric suffixes (e.g. 'populati_1', 'populati_2').
    Returns (warning_message_or_None, field_mapping_dict).
    """
    if layer is None or not hasattr(layer, "fields"):
        return None, {}

    long_fields = []
    truncated_map = {}  # original_name -> laundered_name
    used_lower = set()  # set of all allocated laundered names (lowercase)

    field_names = []
    for field in layer.fields():
        name = field.name() if hasattr(field, "name") else str(field)
        field_names.append(name)

    for name in field_names:
        if len(name) > 10:
            long_fields.append(name)
            base = name[:10]
        else:
            base = name

        base_lower = base.lower()
        if base_lower not in used_lower:
            laundered = base
            used_lower.add(base_lower)
        else:
            idx = 1
            while True:
                suffix = f"_{idx}"
                prefix_len = 10 - len(suffix)
                cand = f"{base[:prefix_len]}{suffix}"
                cand_lower = cand.lower()
                if cand_lower not in used_lower:
                    laundered = cand
                    used_lower.add(cand_lower)
                    break
                idx += 1

        truncated_map[name] = laundered

    # Collisions occurred if any field received a disambiguation suffix or changed from its base prefix
    has_collisions = any(
        truncated_map[name].lower() != (name[:10].lower() if len(name) > 10 else name.lower())
        for name in field_names
    )

    if not long_fields and not has_collisions:
        return None, truncated_map

    warning_parts = []
    if long_fields:
        warning_parts.append(
            f"ESRI Shapefile (DBF) limits field names to 10 characters. {len(long_fields)} field(s) will be truncated: "
            + ", ".join(f"'{f}' -> '{truncated_map[f]}'" for f in long_fields[:5])
            + (f" (and {len(long_fields) - 5} more)" if len(long_fields) > 5 else "")
        )
    if has_collisions:
        collision_examples = [
            f"'{f}' -> '{truncated_map[f]}'"
            for f in field_names
            if truncated_map[f] != (f[:10] if len(f) > 10 else f)
        ]
        warning_parts.append(
            "Case-insensitive collision(s) detected after truncation. OGR disambiguation will rename: "
            + ", ".join(collision_examples[:5])
            + ". Consider exporting to GeoPackage (GPKG) or GeoJSON to preserve full, distinct field names."
        )

    return " ".join(warning_parts), truncated_map



def _write_vector(layer, output_path, driver_name, layer_options=None, only_selected=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    try:
        shp_warning = None
        shp_mapping = None
        if driver_name == "ESRI Shapefile":
            shp_warning, shp_mapping = _check_shapefile_field_names(layer)

        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = driver_name
        options.fileEncoding = "UTF-8"
        # layer_options was accepted by this function but never applied: the CSV's GEOMETRY=AS_XY (F13) and SEPARATOR never
        # reached OGR, so point exports had no X/Y columns at all. Found on the rc10 smoke test from the exported file's
        # header (fid, osm_id, fclass, name, ... with no X/Y); the offline test only covered the option-choosing helper.
        layer_options = list(layer_options or [])
        # Rc20 audit A12: a bare GeoJSON export wrote the layer's own CRS (e.g. projected metres) under a legacy "crs" member, which
        # most readers (RFC 7946) ignore, so the file landed in the wrong place. RFC7946=YES makes the OGR driver reproject to WGS84
        # and write standards-compliant output; a caller-supplied RFC7946 option still wins.
        # Rc20 audit A12 precision: COORDINATE_PRECISION=6 is about 0.1 m on the ground and keeps the payload small.
        if driver_name == "GeoJSON" and not any(str(o).upper().startswith("RFC7946=") for o in layer_options):
            layer_options.append("RFC7946=YES")
        if driver_name == "GeoJSON" and not any(str(o).upper().startswith("COORDINATE_PRECISION=") for o in layer_options):
            layer_options.append("COORDINATE_PRECISION=6")
        if layer_options:
            options.layerOptions = layer_options
        has_selection = False
        selection_unreadable = False
        if hasattr(layer, "selectedFeatureCount"):
            try:
                cnt = layer.selectedFeatureCount()
                if isinstance(cnt, (int, float)) and cnt > 0:
                    has_selection = True
            except Exception as _exc:
                log_event("swallowed_exception", tag="Tools", tool="_write_vector", error_class=type(_exc).__name__, error=True)
                selection_unreadable = True
        # DEF-8 (owner decision 2026-11-22): a selection that cannot be read is not "no selection". Unless the caller said only_selected=False, the export
        # could write the whole layer where a selection was meant, so it refuses instead. Offline test only.
        if selection_unreadable and only_selected is not False:
            return {
                "error": "Nothing was exported: QGIS could not say whether features are selected on this layer. "
                "Pass only_selected=false to export the full layer on purpose, or try again."
            }

        # Real bug found in a code-review pass (2026-09-20): only_selected=True with
        # has_selection=False used to silently fall through to a full-layer export --
        # `use_selection and has_selection` is False either way, so the caller's explicit
        # "just the selected records" request was downgraded with no warning at all. Fail
        # loudly instead: an export tool silently returning MORE data than asked for is a
        # real risk for humanitarian/sensitive layers, not just a minor UX surprise.
        if only_selected and not has_selection:
            return {
                "error": "only_selected=True was requested, but the layer has no features "
                "currently selected. Select features first, or omit only_selected to export "
                "the full layer intentionally."
            }
        # R12 (merged register N10): with no instruction an export now writes every feature the layer shows. It used to write only the
        # selection whenever one existed, while the reply read as a full export; the result now says what was written either way.
        use_selection = bool(only_selected)
        if use_selection and has_selection:
            options.onlySelectedFeatures = True

        if hasattr(QgsVectorFileWriter, "writeAsVectorFormatV3"):
            res = QgsVectorFileWriter.writeAsVectorFormatV3(
                layer,
                output_path,
                QgsCoordinateTransformContext(),
                options,
            )
            error, message = res[0], res[1]
        else:
            error, message = QgsVectorFileWriter.writeAsVectorFormatV2(
                layer,
                output_path,
                QgsCoordinateTransformContext(),
                options,
            )
        if _VFW_NO_ERROR is None:
            return {"error": "Could not resolve QgsVectorFileWriter.WriterError.NoError in this QGIS version -- export result cannot be verified."}
        if error != _VFW_NO_ERROR:
            return {"error": f"Export failed: {message} (code {error})"}

        exported_count = 0
        try:
            cnt = layer.selectedFeatureCount() if (use_selection and has_selection) else layer.featureCount()
            if isinstance(cnt, (int, float)):
                exported_count = cnt
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_write_vector", error_class=type(_exc).__name__, error=True)
            exported_count = 0

        result = {
            "success": True,
            "output_path": output_path,
            "feature_count": exported_count,
            "only_selected_features": bool(use_selection and has_selection),
        }
        add_scope(result, layer, exported_count, used_selection=bool(use_selection and has_selection))
        if shp_warning:
            result["shapefile_truncation_warning"] = shp_warning
            result["field_name_mapping"] = shp_mapping
        warning = _sens.export_warning_for(layer)
        if warning:
            result["warning"] = warning
        return result
    except Exception as e:
        return {"error": f"_write_vector failed: {e}"}




# Files this plugin wrote in this QGIS session, with the size and modification time it left them at. Replacing one of THEM, unchanged,
# is a re-run and needs no question; replacing a file that was already on disk, or one edited or swapped since, does. rc17 hand test A6
# (2026-10-06): "preview before replacing" was ignored and an existing CSV was overwritten silently. The `confirmed` argument is
# stripped from the model's own arguments by the dispatcher, so only the user's Apply button can set it.
_WRITTEN_THIS_SESSION: dict = {}
_DRIVER_EXTENSIONS = (".csv", ".shp", ".gpkg", ".geojson", ".kml", ".dxf", ".xlsx", ".ods")


def _norm_path(path):
    return os.path.normcase(os.path.abspath(path))


def _stamp(path):
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _candidate_targets(path):
    """The path itself plus, when it has no extension, the files a driver would create from it ("out/roads" -> "out/roads.shp")."""
    if not path:
        return []
    return [path] if os.path.splitext(path)[1] else [path] + [path + ext for ext in _DRIVER_EXTENSIONS]


def remember_written(path):
    for candidate in _candidate_targets(path):
        stamp = _stamp(candidate)
        if stamp is not None:
            _WRITTEN_THIS_SESSION[_norm_path(candidate)] = stamp


def overwrite_preview(tool_name, arguments, path):
    """A PREVIEW_REQUIRED result when writing `path` would replace a non-empty file this session did not write (or that changed since), else None."""
    for target in _candidate_targets(path):
        if not os.path.isfile(target):
            continue
        try:
            if os.path.getsize(target) == 0:
                continue                 # an empty placeholder file holds nothing to lose
        except OSError:
            continue
        if _WRITTEN_THIS_SESSION.get(_norm_path(target)) == _stamp(target):
            continue
        return {
            "status": "PREVIEW_REQUIRED",
            "requires_confirmation": True,
            "is_destructive": True,
            "tool_name": tool_name,
            "arguments": {**arguments, "confirmed": True},
            "code_snippet": f"# {tool_name} would REPLACE the existing file {target}",
            "rationale": f"Overwrite Preview: '{target}' already exists and was not written by this plugin since it last changed. Applying replaces it with the new export.",
            "message": f"Confirmation required before replacing the existing file '{target}'.",
        }
    return None


def _export_raster_layer(layer, layer_name, format, output_path, confirmed):  # noqa: A002 -- `format` is the tool's model-facing argument name
    """GeoTIFF copy of a raster layer (rc22 smoke H4/D5: slope and other results are temporary files and the model, asked to export
    one, called the vector exporter on it and failed). Only GeoTIFF is offered; other formats get a plain error."""
    if str(format or "").lower() not in ("tif", "tiff", "geotiff", "gtiff", "gpkg", "geopackage", ""):
        return {"error": f"Raster layers can be exported as GeoTIFF only, not '{format}'."}
    if not output_path:
        output_path = os.path.join(_default_export_dir("exports/geospatial"), f"{_sanitize_filename(layer.name())}.tif")
    if not output_path.lower().endswith((".tif", ".tiff")):
        output_path = os.path.splitext(output_path)[0] + ".tif"
    if not confirmed:
        preview = overwrite_preview("export_layer", {"layer_name": layer_name, "format": format, "output_path": output_path}, output_path)
        if preview:
            return preview
    try:
        from osgeo import gdal
    except ImportError:
        return {"error": "GDAL's Python bindings are not available in this QGIS, so the raster could not be exported."}
    source = (layer.source() or "").split("|", 1)[0]
    if not source or not os.path.isfile(source):
        return {"error": "This raster has no file on disk to copy (it is a web or in-memory layer)."}
    try:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        dataset = gdal.Translate(output_path, source, format="GTiff", creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
        if dataset is None or not os.path.isfile(output_path):
            return {"error": f"GDAL did not write '{output_path}'."}
        dataset = None
    except Exception as e:
        return {"error": f"Raster export failed: {e}"}
    remember_written(output_path)
    return {"success": True, "output_path": output_path, "format": "GeoTIFF", "layer_name": layer_name}


@register_tool("export_layer", "Export a layer to a file: a vector layer to ESRI Shapefile, GeoJSON, GPKG or KML; a raster layer to GeoTIFF (format 'tif'). A relative output_path is anchored to the project folder; the reply's output_path is the real location.", {"type": "object", "properties": {"layer_name": {"type": "string"}, "format": {"type": "string"}, "output_path": {"type": "string"}, "only_selected": {"type": "boolean"}}, "required": ["layer_name", "format"]},
    keywords=[
        "to a geopackage", "to a shapefile", "as a geopackage", "as a shapefile", "to a kml", "as a kml", "to a geojson",
        "as a geojson", "export the layer", "export layer", "save the layer as", "save layer as", "save as shapefile",
        "save as geojson", "save as geopackage", "export to shapefile", "export to geojson", "export to geopackage",
        "export to gpkg", "export to kml", "export the selected", "export only the selected", "write the layer to a file",
    ],
)
def export_layer(layer_name, format, output_path=None, only_selected=None, confirmed=False):  # noqa: A002 -- `format` is the tool's model-facing argument name
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    if QGIS_AVAILABLE and isinstance(layer, QgsRasterLayer):
        return _export_raster_layer(layer, layer_name, format, output_path, confirmed)

    allowed, block_msg = _sens.check_export_allowed(layer)
    if not allowed:
        return {"error": block_msg, "blocked_by_protection_policy": True}

    format = format or "gpkg"  # noqa: A001  (`format` is the tool's own argument name in its schema)

    fmt_map = {
        "shp": ("ESRI Shapefile", ".shp", "ESRI Shapefile (*.shp)"),
        "shapefile": ("ESRI Shapefile", ".shp", "ESRI Shapefile (*.shp)"),
        "geojson": ("GeoJSON", ".geojson", "GeoJSON (*.geojson)"),
        "gpkg": ("GPKG", ".gpkg", "GeoPackage (*.gpkg)"),
        "geopackage": ("GPKG", ".gpkg", "GeoPackage (*.gpkg)"),
        "kml": ("KML", ".kml", "KML (*.kml)"),
    }
    fmt_key = format.lower()
    driver, ext, _filter_str = fmt_map.get(fmt_key, (format, f".{format.lower()}", f"{format} (*.*)"))

    # No blocking QFileDialog here -- this tool is called by the LLM agent's unattended
    # tool-calling loop (agent/agent_orchestrator.py), not only from direct human UI interaction. A
    # code-review pass (2026-09-20) found a prior version of this function DID pop a modal
    # Save As dialog when output_path was omitted, reintroducing exactly the stall risk a
    # headless-safe default was previously added to fix: an agent turn with no output_path
    # would block on the QGIS main thread waiting for a human click that might never come.
    # Explicit output_path always wins; otherwise this always derives a project/profile-folder
    # path with no prompt (2026-09-28: moved off Desktop, see _default_export_dir's own
    # docstring -- same "keep generated files under the project/profile folder, not scattered
    # across the OS" fix _derive_csv_path got the same day), matching export_to_csv's/
    # _derive_csv_path's own headless-safe convention.
    if not output_path:
        base = _default_export_dir("exports/geospatial")
        output_path = os.path.join(base, f"{_sanitize_filename(layer.name())}{ext}")

    if not confirmed:
        preview = overwrite_preview("export_layer", {"layer_name": layer_name, "format": format, "output_path": output_path,
                                                     "only_selected": only_selected}, output_path)
        if preview:
            return preview
    result = _write_vector(layer, output_path, driver, only_selected=only_selected)
    if isinstance(result, dict) and result.get("success"):
        remember_written(output_path)
    return result


_DXF_MAX_LAYERS = 20


def _fill_unset_boolean_options(algorithm_id, params):
    """Set every boolean parameter of the algorithm that `params` leaves out to its declared default, else False, so a boolean added in a
    later QGIS cannot make the call fail the way EXPORT_LINES_WITH_ZERO_WIDTH did. Best effort: any lookup problem leaves `params` as is."""
    try:
        from qgis.core import QgsProcessingParameterBoolean
        algorithm = QgsApplication.processingRegistry().algorithmById(algorithm_id)
        for definition in algorithm.parameterDefinitions():
            if isinstance(definition, QgsProcessingParameterBoolean) and definition.name() not in params:
                default = definition.defaultValue()
                params[definition.name()] = bool(default) if default is not None else False
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_fill_unset_boolean_options", error_class=type(_exc).__name__, error=True)
        return



def _vector_layers_for_export(layer_names, label):
    """(names, layers, None) for the vector layers a multi-layer export named, else (None, None, {"error": ...}). Shared by the DXF and
    spreadsheet exports so both refuse the same things: no layer, more than _DXF_MAX_LAYERS, an unknown layer, a raster."""
    if isinstance(layer_names, str):
        layer_names = [layer_names]
    names = [str(n) for n in (layer_names or []) if str(n).strip()]
    if not names:
        return None, None, {"error": "Name at least one vector layer to export."}
    if len(names) > _DXF_MAX_LAYERS:
        return None, None, {"error": f"A {label} takes at most {_DXF_MAX_LAYERS} layers; {len(names)} were named."}
    if not QGIS_AVAILABLE:
        return None, None, {"error": "QGIS not available"}
    layers = []
    for name in names:
        layer = _find_layer_by_name(name)
        if layer is None:
            return None, None, {"error": f"Layer '{name}' not found"}
        if not isinstance(layer, QgsVectorLayer):
            return None, None, {"error": f"'{name}' is not a vector layer; a {label} takes vector layers and tables only."}
        layers.append(layer)
    return names, layers, None


@register_tool("export_layers_to_dxf", "Export one or more vector layers to a single DXF file for CAD software (AutoCAD and similar). "
               "A DXF holds geometry and layer names, not attribute tables or QGIS styling: say so if the user expects either. "
               "output_path is optional -- omit it to save under the project's data/20_processed folder (or the QGIS profile folder if the "
               "project is not saved yet); a relative path is anchored to the project folder and the reply's output_path is the real location. "
               "At most 20 layers per file. Replacing an existing file asks the user first.",
               {"type": "object", "properties": {"layer_names": {"type": "array", "items": {"type": "string"}}, "output_path": {"type": "string"}}, "required": ["layer_names"]},
    keywords=[
        "dxf", "autocad", "cad file", "cad software", "cad format", "for cad", "to cad", "into cad", "civil 3d", "microstation",
        "draftsman", "engineers can open", "engineer can open",
    ],
)
def export_layers_to_dxf(layer_names, output_path=None, confirmed=False):
    """native:dxfexport behind the same path anchoring, overwrite preview and sensitivity warning as export_layer.

    Why a dedicated tool and not the generic Processing tool: that one forces every output to a temporary file (PLAN-005 rule R1), but a DXF
    exists to be handed to someone, so the user's file is the product. No CAD export existed (PLAN-006, coverage row "Import / export DXF").
    Unverified against a live QGIS session by hand; the live test is CI only."""
    names, layers, error = _vector_layers_for_export(layer_names, "DXF export")
    if error:
        return error
    output_path = resolve_output_path(output_path)
    if not output_path:
        stem = _sanitize_filename(layers[0].name() if len(layers) == 1 else "cartogen_export")
        output_path = os.path.join(_default_export_dir("exports/geospatial"), f"{stem}.dxf")
    elif not output_path.lower().endswith(".dxf"):
        output_path = os.path.splitext(output_path)[0] + ".dxf"
    if not confirmed:
        preview = overwrite_preview("export_layers_to_dxf", {"layer_names": names, "output_path": output_path}, output_path)
        if preview:
            return preview
    try:
        import processing
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        params = {
            "LAYERS": [{"layer": layer.id(), "attributeIndex": -1} for layer in layers],
            "OUTPUT": output_path,
            # CI's first live run (2026-10-23) failed with "Incorrect parameter value for EXPORT_LINES_WITH_ZERO_WIDTH": the boolean
            # options have no usable default when the algorithm is run from Python, so each is stated. No symbology: a DXF for CAD hand-over.
            "USE_LAYER_TITLE": False, "MTEXT": False, "EXPORT_LINES_WITH_ZERO_WIDTH": False, "FORCE_2D": False, "SYMBOLOGY_MODE": 0,
        }
        _fill_unset_boolean_options("native:dxfexport", params)
        processing.run("native:dxfexport", params)
    except Exception as e:
        return {"error": f"DXF export failed: {e}"}
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        return {"error": f"The DXF export finished but '{output_path}' was not written."}
    remember_written(output_path)
    result = {"success": True, "output_path": output_path, "format": "DXF", "layer_names": names,
              "note": "A DXF carries geometry and layer names only, not attribute tables or QGIS styling."}
    warnings = [w for w in (_sens.export_warning_for(layer) for layer in layers) if w]
    if warnings:
        result["warning"] = " ".join(dict.fromkeys(warnings))
    return result


@register_tool("export_layers_to_spreadsheet", "Export one or more vector layers or tables to a single spreadsheet (Excel .xlsx, or .ods) with one sheet "
               "per layer, attributes only (no styling). Use it when the user asks for an Excel or spreadsheet file; export_to_csv is for CSV. "
               "output_path is optional -- omit it to save under the project's data/20_processed folder (or the QGIS profile folder if the "
               "project is not saved yet); a relative path is anchored to the project folder and the reply's output_path is the real location. "
               "At most 20 layers per file. Replacing an existing file asks the user first.",
               {"type": "object", "properties": {"layer_names": {"type": "array", "items": {"type": "string"}}, "output_path": {"type": "string"}}, "required": ["layer_names"]},
    keywords=[
        "excel", "xlsx", ".ods", "libreoffice", "open document spreadsheet", "to a spreadsheet", "as a spreadsheet",
        "into a spreadsheet", "spreadsheet file", "spreadsheet of the", "export to a spreadsheet", "export the table to excel",
        "one sheet per layer",
    ],
)
def export_layers_to_spreadsheet(layer_names, output_path=None, confirmed=False):
    """native:exporttospreadsheet behind the same path anchoring, overwrite preview and sensitivity warning as export_layer.

    A dedicated tool, like the DXF export, because the user's file is the product (the generic Processing tool forces temporary outputs).
    export_to_csv covers CSV only; there was no .xlsx/.ods writer (PLAN-006 package E2c). Unverified by hand; the live test is CI only."""
    names, layers, error = _vector_layers_for_export(layer_names, "spreadsheet export")
    if error:
        return error
    output_path = resolve_output_path(output_path)
    if not output_path:
        stem = _sanitize_filename(layers[0].name() if len(layers) == 1 else "cartogen_export")
        output_path = os.path.join(_default_export_dir("exports/geospatial"), f"{stem}.xlsx")
    elif not output_path.lower().endswith((".xlsx", ".ods")):
        output_path = os.path.splitext(output_path)[0] + ".xlsx"
    if not confirmed:
        preview = overwrite_preview("export_layers_to_spreadsheet", {"layer_names": names, "output_path": output_path}, output_path)
        if preview:
            return preview
    try:
        import processing
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        params = {
            "LAYERS": [layer.id() for layer in layers],
            "OUTPUT": output_path,
            # Stated, not left to defaults: the DXF export's first live run showed booleans without a usable default fail from Python.
            # OVERWRITE is True because an existing target was either absent or already confirmed above.
            "USE_ALIAS": False, "FORMATTED_VALUES": False, "OVERWRITE": True,
        }
        _fill_unset_boolean_options("native:exporttospreadsheet", params)
        processing.run("native:exporttospreadsheet", params)
    except Exception as e:
        return {"error": f"Spreadsheet export failed: {e}"}
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        return {"error": f"The spreadsheet export finished but '{output_path}' was not written."}
    remember_written(output_path)
    result = {"success": True, "output_path": output_path, "format": output_path.rsplit(".", 1)[-1].upper(), "layer_names": names,
              "note": "One sheet per layer; attributes only, no geometry or styling."}
    warnings = [w for w in (_sens.export_warning_for(layer) for layer in layers) if w]
    if warnings:
        result["warning"] = " ".join(dict.fromkeys(warnings))
    return result


# SEC-002, 2026-09-13 audit: a value beginning with one of these characters is interpreted
# as a formula by Excel/LibreOffice/Google Sheets when the CSV is opened there -- a classic
# CSV/"formula" injection vector (OWASP). A layer's string attribute fields can come from
# unvetted external data (OSM tags, humanitarian datasets, a user's own free-text entry) and
# are exactly the kind of content that could carry e.g. "=HYPERLINK(...)" or "=cmd|'/calc'!A1".
# Numeric/date/bool fields are left untouched -- QGIS writes those as plain numbers/dates,
# never a string that could start with one of these characters, and quoting a negative number
# (a very common case: longitude, elevation change, etc.) would wrongly turn it into text.
_CSV_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")
_CSV_CELL_LIMIT = 2**31 - 1


def _sanitize_csv_formula_injection(csv_path, string_field_names):
    """Post-processes a CSV file _write_vector already wrote successfully: any cell in a
    STRING-typed column whose value starts with a formula-trigger character gets a leading
    single quote, the standard mitigation (OWASP) -- spreadsheet apps display the quote as
    part of a plain-text cell rather than evaluating what follows as a formula. Only string
    columns are touched (see _CSV_FORMULA_TRIGGER_CHARS above); the WKT geometry column
    QgsVectorFileWriter adds (GEOMETRY=AS_WKT) is never in string_field_names, so it's left
    alone unconditionally. Runs after the real export already succeeded -- a failure here is
    reported as its own error rather than silently leaving unsanitized output in place."""
    import csv
    # 2026-12-20 Haiku L5 run: exporting the Lebanon admin 1 boundaries to CSV wrote the file but then failed with "field larger than field limit (131072)". The geometry column holds
    # the whole polygon as WKT (a coastline-sized polygon is far over csv's default 128 KiB cell limit), so csv.reader refused to read the file back for the sanitising pass. The
    # limit is raised for this read only (a C long on Windows caps at 2**31 - 1) and put back afterwards.
    previous_limit = csv.field_size_limit()
    csv.field_size_limit(_CSV_CELL_LIMIT)
    try:
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        if not rows:
            return None
        header = rows[0]
        string_col_indices = {i for i, name in enumerate(header) if name in string_field_names}
        if not string_col_indices:
            return None
        changed = False
        for row in rows[1:]:
            for i in string_col_indices:
                if i < len(row) and row[i] and row[i][0] in _CSV_FORMULA_TRIGGER_CHARS:
                    row[i] = "'" + row[i]
                    changed = True
        if changed:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)
        return None
    except Exception as e:
        return f"Export succeeded but CSV formula-injection sanitization failed: {e}"
    finally:
        csv.field_size_limit(previous_limit)


def _ensure_utf8_bom(csv_path):
    """Prefix the file with a UTF-8 BOM if it has none. rc7 smoke test F13: Excel opens a BOM-less
    UTF-8 CSV as the local ANSI codepage, so Arabic (and any non-ASCII) place names arrive as
    mojibake. Other tools (QGIS, pandas, GDAL) read a BOM transparently."""
    try:
        with open(csv_path, "rb") as f:
            data = f.read()
        if not data.startswith(b"\xef\xbb\xbf"):
            with open(csv_path, "wb") as f:
                f.write(b"\xef\xbb\xbf" + data)
        return None
    except Exception as e:
        return f"Export succeeded but adding the UTF-8 BOM failed: {e}"


def _csv_geometry_option(is_point_layer, wkt_geometry=False):
    """OGR CSV GEOMETRY option. Point layers get plain X/Y columns (F13: a WKT 'POINT (..)' string
    is unusable for a spreadsheet user or a pivot table); other geometry types keep WKT, the only
    lossless text form. wkt_geometry=True is the opt-out for points."""
    return "AS_WKT" if (wkt_geometry or not is_point_layer) else "AS_XY"


def _sanitize_filename(name):
    safe = "".join(c if c.isalnum() or c in "._- " else "_" for c in str(name)).strip()
    return safe or "layer"


def _default_export_dir(subdir="exports"):
    """A stable, reusable location for tool-generated files -- the project's own
    data/20_processed (matching create_project_folder_structure's own "Analysis outputs"
    folder, project_tools.py) when the project is saved, else a per-profile folder under the
    QGIS profile (the same pattern local_data_loader.py's data_dir() already established for
    downloaded OSM data, so this plugin never scatters files across arbitrary OS locations).
    Directory is created if missing -- callers never have to check first."""
    home = ""
    try:
        if QGIS_AVAILABLE:
            home = QgsProject.instance().homePath()
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_default_export_dir", error_class=type(_exc).__name__, error=True)
        home = ""
    if home:
        base = os.path.join(home, "data", "20_processed")
    else:
        try:
            profile_dir = QgsApplication.qgisSettingsDirPath() if QGIS_AVAILABLE else os.path.expanduser("~")
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_default_export_dir", error_class=type(_exc).__name__, error=True)
            profile_dir = os.path.expanduser("~")
        # subdir may be a "/"-joined caller convenience (e.g. "exports/geospatial") --
        # split it into separate os.path.join() components rather than passing it through
        # as one argument, which would embed a literal "/" in the path on Windows and mix
        # separators (CI failure on windows-latest, 2026-09-28: the resulting path had
        # "...\\cartogen_ai\\exports/geospatial\\..." and no longer matched an
        # os.path.join()-built expected path in the test).
        base = os.path.join(profile_dir, "cartogen_ai", *subdir.split("/"))
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        base = os.path.join(os.path.expanduser("~"), "Desktop")
        os.makedirs(base, exist_ok=True)
    return base


def _derive_csv_path(layer, output_path):
    """Returns (path, used_fallback) for export_to_csv. explicit output_path always wins;
    otherwise the .csv is written under _default_export_dir() (project folder or QGIS
    profile), never prompts -- this tool is called by the LLM agent's unattended
    tool-calling loop (agent/agent_orchestrator.py), not only from direct human UI
    interaction.

    Live-reported, 2026-09-28: an earlier version of this function sat the CSV beside the
    layer's own on-disk source file when one existed. For a layer that is itself a Processing
    algorithm's intermediate output (a common case for an analysis result like "Health
    Facilities Beyond 1 Hour"), that source is an auto-generated, QGIS-managed temp file --
    reusing its exact ugly basename produced an unreadable, unfindable filename (e.g.
    "out_Health_Facilities_Beyond_1_Hour_278d9021_6333_4b63_808c_957ff81df274.csv") sitting in
    a temp directory QGIS can clean up at any time, which the user could not open. Always
    using a clean, sanitized name under a stable project/profile folder instead closes both
    problems: the requested "local directories should be limited to project folder / profile
    folder for more reusable data sets" is exactly this change.

    A prior version of this function briefly reintroduced a blocking QFileDialog.
    getSaveFileName() call here when output_path was omitted -- found and reverted in a
    code-review pass (2026-09-20): that's exactly the interactive-stall risk this headless-
    safe design was originally built to avoid (a live-reported bug where an agent turn ran
    out of tool-call budget ending in "please specify a destination file path" -- a modal
    dialog on an unattended turn is the same failure mode, just silent instead of loud)."""
    if output_path:
        return output_path, False
    base = _default_export_dir("exports/geospatial")
    return os.path.join(base, f"{_sanitize_filename(layer.name())}.csv"), True


@register_tool("export_to_csv", "Export layer attribute table to CSV file. output_path is optional -- "
               "omit it to save under the project's data/20_processed folder (or the QGIS profile "
               "folder if the project isn't saved yet), under a clean, sanitized file name derived "
               "from the layer's own name. Never prompts interactively. "
               "If features are selected on the layer, only selected features are exported by default. "
               "Point layers get X and Y columns (in the layer's CRS) instead of a WKT column unless "
               "wkt_geometry is true; the file is UTF-8 with a BOM so Excel shows non-ASCII names correctly.",
               {"type": "object", "properties": {"layer_name": {"type": "string"}, "output_path": {"type": "string"}, "only_selected": {"type": "boolean"}, "wkt_geometry": {"type": "boolean", "description": "Point layers only: write a WKT geometry column instead of X/Y columns."}}, "required": ["layer_name"]},
    keywords=[
        "export to csv", "export the table", "save as csv", "save to csv", "export the attribute table", "write a csv",
        "as a csv file",
    ],
)
def export_to_csv(layer_name, output_path=None, only_selected=None, wkt_geometry=False, confirmed=False):
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    path, used_fallback = _derive_csv_path(layer, output_path)
    if not confirmed:
        preview = overwrite_preview("export_to_csv", {"layer_name": layer_name, "output_path": output_path,
                                                      "only_selected": only_selected, "wkt_geometry": wkt_geometry}, path)
        if preview:
            return preview
    try:
        is_point = QGIS_AVAILABLE and layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="export_to_csv", error_class=type(_exc).__name__, error=True)
        is_point = False
    result = _write_vector(
        layer,
        path,
        "CSV",
        layer_options=[f"GEOMETRY={_csv_geometry_option(is_point, wkt_geometry)}", "SEPARATOR=COMMA"],
        only_selected=only_selected,
    )
    if result.get("success"):
        string_field_names = {f.name() for f in layer.fields() if has_type(f, "String")}
        sanitize_error = _sanitize_csv_formula_injection(path, string_field_names)
        if sanitize_error:
            return {"error": sanitize_error}
        bom_error = _ensure_utf8_bom(path)
        if bom_error:
            return {"error": bom_error}
        remember_written(path)       # after the sanitize and BOM passes above, which also modify the file
        if is_point and not wkt_geometry:
            result["geometry_columns"] = f"X and Y in the layer CRS ({layer.crs().authid()})"
        if used_fallback:
            result["note"] = f"No output_path given -- saved under {os.path.dirname(path)}."
    return result


@register_tool(
    "print_map",
    "Export current QGIS map canvas view to a PDF document or PNG/JPG image. output_path is optional -- if omitted, saves a PNG to Desktop without prompting.",
    {
        "type": "object",
        "properties": {
            "output_path": {
                "type": "string",
                "description": "Optional file path with .pdf, .png, or .jpg extension. If omitted, saves a PNG to Desktop.",
            }
        },
    },

    keywords=[
        "image for whatsapp", "map view as an image", "screenshot of the map", "export the map view",
    ],
)
def print_map(output_path=None):
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if iface is None or iface.mapCanvas() is None:
        return {"error": "QGIS interface or map canvas not available"}

    canvas = iface.mapCanvas()

    # No blocking QFileDialog here -- see export_layer's own comment on this same fix
    # (code-review pass, 2026-09-20): this tool runs from the LLM agent's unattended
    # tool-calling loop, so a modal Save As dialog on a missing output_path risks stalling
    # a turn indefinitely instead of just picking a sane headless default.
    if not output_path:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        output_path = os.path.join(desktop, "qgis_map_export.png")

    out_ext = os.path.splitext(output_path)[1].lower()
    if out_ext not in (".pdf", ".png", ".jpg", ".jpeg"):
        return {"error": f"print_map writes .pdf, .png or .jpg files; '{output_path}' has the extension '{out_ext}'."}

    try:
        if out_ext == ".pdf":
            from qgis.PyQt.QtGui import QPainter, QPdfWriter, QPageSize
            from qgis.PyQt.QtCore import QSizeF
            from qgis.core import QgsMapSettings, QgsMapRendererCustomPainterJob

            # Size writer to canvas aspect ratio or standard A4 landscape
            c_size = canvas.size()
            c_w = max(100, c_size.width())
            c_h = max(100, c_size.height())

            # Convert canvas dimensions to mm at 96 DPI
            w_mm = max(100.0, (c_w / 96.0) * 25.4)
            h_mm = max(100.0, (c_h / 96.0) * 25.4)

            writer = QPdfWriter(output_path)
            writer.setPageSize(QPageSize(QSizeF(w_mm, h_mm), QPageSize.Unit.Millimeter))
            writer.setResolution(300)

            painter = QPainter(writer)
            try:
                settings = QgsMapSettings(canvas.mapSettings())
                # rc48 hand test A22 (2026-10-24): "QPdfWriter object has no attribute layout" -- QPagedPaintDevice has pageLayout(), not
                # layout(), so every PDF map export raised here after the file was created, leaving a blank PDF and an error reply.
                paint_rect = writer.pageLayout().paintRectPixels(300)
                settings.setOutputSize(paint_rect.size())
                settings.setOutputDpi(300)

                job = QgsMapRendererCustomPainterJob(settings, painter)
                job.start()
                job.waitForFinished()
            finally:
                painter.end()

            return {"success": True, "output_path": output_path, "format": "pdf"}

        # Raster format (PNG, JPG)
        canvas.saveAsImage(output_path)
        return {"success": True, "output_path": output_path, "format": out_ext.lstrip(".")}

    except Exception as e:
        return {"error": f"print_map failed: {e}"}


def _layer_provenance_entries(source_layers):
    """For each named layer, returns lineage.py's tracked history (if any) --
    what tool created/modified it, with what parameters and source layers,
    and when (see agent/lineage.py and agent_orchestrator.py's automatic tag_layer_lineage
    calls on every successful layer-producing tool). Powers the optional
    provenance section on generate_report/generate_spatial_report.

    A layer that isn't found, or has no tracked history (loaded directly
    rather than created/modified by an agent tool), is reported as such
    rather than silently omitted -- a report implying full provenance when a
    layer's actual origin is unknown would be worse than no provenance
    section at all."""
    if not source_layers:
        return []
    from .. import source_record
    from ..lineage import get_layer_lineage
    entries = []
    for name in source_layers:
        layer = _find_layer_by_name(name)
        if layer is None:
            entries.append({"layer": name, "found": False, "history": [], "data_sources": []})
            continue
        entries.append({"layer": name, "found": True, "history": get_layer_lineage(layer),
                        "data_sources": source_record.collect(layer, _find_layer_by_name)})      # PLAN-044: where fetched data came from, own + inherited
    return entries


_MAX_DEFAULT_SOURCE_LAYERS = 10


def _layers_with_source_records():
    """Names of the project layers that carry a data-source record (where fetched data came from), for a report asked without `source_layers`.
    Why (hand run rc9, row W3, 2026-11-29): a 'source check' report written WITHOUT source_layers held only the model's sentence, no 'Data source:' line, although
    the project's boundary layer had a source record: the section appeared only when the model remembered to name the layer. Only layers with such a record are
    listed (not every layer), so a report on an ordinary project is unchanged; capped so a project with many fetched layers does not flood the report. Never raises."""
    try:
        from qgis.core import QgsProject
        from .. import source_record
        names = [layer.name() for layer in QgsProject.instance().mapLayers().values() if source_record.collect(layer, _find_layer_by_name)]
        return names[:_MAX_DEFAULT_SOURCE_LAYERS]
    except Exception as e:
        from ...logger import log_event
        log_event("report_default_sources_failed", tag="Agent", error_class=type(e).__name__)
        return []


def _format_lineage_entry(h):
    sources = f" (from: {', '.join(h['sources'])})" if h.get("sources") else ""
    params = h.get("params") or {}
    params_str = f" [{', '.join(f'{k}={v}' for k, v in params.items())}]" if params else ""
    workflow = h.get("workflow") if isinstance(h.get("workflow"), dict) else None
    from_file = f" [from workflow file '{workflow.get('name', '?')}' sha256 {str(workflow.get('fingerprint', ''))[:12]}]" if workflow else ""
    return f"{h.get('timestamp', 'unknown time')} -- {h.get('tool', 'unknown tool')}{sources}{params_str}{from_file}"


@register_tool(
    "generate_report",
    "Generate a Word (.docx) report document saved on Desktop. Optionally pass source_layers to "
    "append a 'Data Sources & Provenance' section -- what tool created/modified each layer, with "
    "what parameters and source layers, and when -- pulled from tracked lineage. Gives a report's "
    "audience (often not QGIS users, e.g. a fund-allocation committee) something to check a "
    "spatial claim against instead of just asserting it.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "content": {"type": "string"},
            "source_layers": {"type": "array", "items": {"type": "string"}, "description": "Optional layer names to append a provenance/lineage section for."},
        },
        "required": ["title", "content"],
    },
)
def generate_report(title, content, source_layers=None):
    try:
        from docx import Document
        doc = Document()
        doc.add_heading(str(title), 0)
        for paragraph in str(content).split("\n\n"):
            doc.add_paragraph(paragraph)

        from .. import source_record
        entries = _layer_provenance_entries(source_layers)
        if entries:
            doc.add_heading("Data Sources & Provenance", level=1)
            for entry in entries:
                doc.add_heading(entry["layer"], level=2)
                if not entry["found"]:
                    doc.add_paragraph("Layer not found in the current project.")
                elif not entry["history"]:
                    doc.add_paragraph("No tracked lineage -- loaded directly, not created/modified by an agent tool.")
                else:
                    for h in entry["history"]:
                        doc.add_paragraph(_format_lineage_entry(h), style="List Bullet")
                for record in entry.get("data_sources", []):
                    doc.add_paragraph("Data source: " + source_record.describe(record), style="List Bullet")

        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop):
            desktop = os.path.expanduser("~")
        safe_title = "".join(c if c.isalnum() or c in "._- " else "_" for c in str(title)).strip() or "report"
        out_path = os.path.join(desktop, f"{safe_title}.docx")
        # Two reports with one title used to replace each other; a taken name gets a counter instead (same rule as the dashboards).
        counter = 2
        while os.path.exists(out_path):
            out_path = os.path.join(desktop, f"{safe_title}_{counter}.docx")
            counter += 1
        doc.save(out_path)
        return {"success": True, "path": out_path}
    except ImportError:
        return {
            "error": (
                "python-docx not installed. Run in OSGeo4W Shell: "
                "python -m pip install python-docx"
            )
        }
    except Exception as e:
        return {"error": f"Error: {e}"}


@register_tool(
    "generate_spatial_report",
    "Generate a markdown report to present insights in chat. Optionally pass source_layers to "
    "append a 'Data Sources & Provenance' section -- what tool created/modified each layer, with "
    "what parameters and source layers, and when -- pulled from tracked lineage. Gives a report's "
    "audience (often not QGIS users, e.g. a fund-allocation committee) something to check a "
    "spatial claim against instead of just asserting it.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "insights": {"type": "string"},
            "source_layers": {"type": "array", "items": {"type": "string"}, "description": "Optional layer names to append a provenance/lineage section for."},
        },
        "required": ["title", "insights"],
    },
)
def generate_spatial_report(title, insights, source_layers=None):
    report = f"## 📊 Spatial Report: {title}\n\n{insights}"

    from .. import source_record
    entries = _layer_provenance_entries(source_layers or _layers_with_source_records())
    if entries:
        lines = ["", "### Data Sources & Provenance"]
        for entry in entries:
            if not entry["found"]:
                lines.append(f"- **{entry['layer']}**: layer not found in the current project.")
            elif not entry["history"]:
                lines.append(f"- **{entry['layer']}**: no tracked lineage -- loaded directly, not created/modified by an agent tool.")
            else:
                lines.append(f"- **{entry['layer']}**:")
                lines.extend(f"  - {_format_lineage_entry(h)}" for h in entry["history"])
            lines.extend(f"  - Data source: {source_record.describe(r)}" for r in entry.get("data_sources", []))
        report += "\n\n" + "\n".join(lines)
        # Smoke run 2026-12-15, row W3: the report held the 'Data source:' lines but the model's reply summarised them away, so the person who asked
        # for a source check saw none. The tool result tells the model to keep the section, in the one place it reads.
        return {"message": "Report generated successfully. Show the 'Data Sources & Provenance' section of the report as it is, including every 'Data source:' line.",
                "report": report}
    if _asks_about_sources(title, insights):
        # Same row: a source check on a project where no layer carries a record printed no source line at all, which reads as "checked, fine".
        report += ("\n\n### Data Sources & Provenance\n- Data source: no source record is stored for any layer in this project "
                   "(the layers were loaded directly, or fetched before records were kept), so the origin of the data cannot be stated from the project.")

    return {"message": "Report generated successfully.", "report": report}


def _asks_about_sources(title, insights):
    """True when the report is about where the data came from (words a source check uses); an ordinary report is left unchanged."""
    text = f"{title} {insights}".lower()
    return any(w in text for w in ("source", "provenance", "licence", "license", "where the data", "data came from"))


_MAX_DASHBOARD_POPUP_FIELDS = 15


def _iter_geojson_coords(geometry):
    """Yields (lon, lat) pairs from any GeoJSON geometry, including Multi*
    and GeometryCollection, for map-bounds computation. Coordinates nest at
    different depths per geometry type (Point=[x,y], Polygon=[[[x,y],...]],
    etc.), so this recurses on nesting depth instead of hardcoding a level
    per type."""
    if not geometry:
        return
    if geometry.get("type") == "GeometryCollection":
        for g in geometry.get("geometries", []):
            yield from _iter_geojson_coords(g)
        return
    yield from _iter_geojson_coord_pairs(geometry.get("coordinates"))


def _iter_geojson_coord_pairs(coords):
    if not coords:
        return
    if isinstance(coords[0], (int, float)):
        # A position with fewer than two numbers is malformed GeoJSON; skipping it beats an IndexError that aborted the whole dashboard.
        if len(coords) >= 2 and isinstance(coords[1], (int, float)):
            yield coords[0], coords[1]
        return
    for c in coords:
        yield from _iter_geojson_coord_pairs(c)


def _humanize_field_name(name):
    """Mechanical, no-semantic-guessing fallback label for a popup field that
    wasn't given an explicit alias: snake_case/kebab-case -> Title Case With
    Spaces (e.g. 'food_insec_pct' -> 'Food Insec Pct'). Doesn't expand
    abbreviations or infer meaning -- a caller that knows the domain (the
    agent, not this tool) should pass popup_labels explicitly for a genuinely
    readable label (e.g. 'Food Insecurity (IPC 3+) %'); this is only the
    floor, not a substitute for that."""
    words = [w for w in str(name).replace("-", "_").split("_") if w]
    return " ".join(w.capitalize() for w in words) if words else str(name)


_CATEGORICAL_PALETTE = [
    "#66c2a5", "#fc8d62", "#8da0cb", "#e78ac3",
    "#a6d854", "#ffd92f", "#e5c494", "#b3b3b3",
]  # ColorBrewer "Set2" qualitative ramp -- the same one apply_categorized_style
   # (styling_tools.py) uses via QgsStyle.defaultStyle().colorRamp("Set2"),
   # hardcoded here as plain hex so this module's pure HTML-generation core
   # stays usable/testable without a live QGIS session (same reasoning as
   # _build_dashboard_html's own docstring on why it's split out that way).


def _categorical_color_map(values):
    """Assigns each distinct value (in first-seen order, so the same input
    always gets the same colors -- reproducible, not re-shuffled per call) a
    color from _CATEGORICAL_PALETTE, cycling it if there are more distinct
    values than colors (e.g. more than 8 controlling factions). Returns
    {value: hex_color}."""
    color_map = {}
    for v in values:
        if v not in color_map:
            color_map[v] = _CATEGORICAL_PALETTE[len(color_map) % len(_CATEGORICAL_PALETTE)]
    return color_map


_FETCHED_AT_PROPERTY_KEY = PROJECT_PROPERTY_FETCHED_AT

_FRESHNESS_FRESH_MAX_SECONDS = 3600    # < 1h old -> fresh
_FRESHNESS_STALE_MAX_SECONDS = 86400   # < 24h old -> stale; >= 24h -> very stale

# (text color, background color) per status -- same green/amber/red convention this codebase's
# own choropleth colormap already uses (_build_dashboard_html's color_field styling above), not
# an arbitrary new palette.
_FRESHNESS_COLORS = {
    "fresh": ("#1a9850", "#eafaf0"),
    "stale": ("#b8860b", "#fff8e1"),
    "very_stale": ("#d73027", "#fdecea"),
}
_FRESHNESS_LABELS = {"fresh": "Fresh", "stale": "Stale", "very_stale": "Very stale"}


def _humanize_age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    days = hours // 24
    return f"{days}d"


def _classify_freshness(fetched_at_iso):
    """Classifies a layer's cartogen_ai/fetched_at ISO-8601 timestamp (set by
    hazard_monitoring_tools.py's fetch tools) into (status, age_label) for a dashboard freshness
    pill. Returns None for a missing/unparseable timestamp -- most layers were never fetched
    from a live source and should render with no badge at all, not a fake 'unknown' one."""
    if not fetched_at_iso:
        return None
    try:
        fetched_dt = datetime.datetime.fromisoformat(fetched_at_iso)
    except (TypeError, ValueError):
        return None
    if fetched_dt.tzinfo is None:
        fetched_dt = fetched_dt.replace(tzinfo=datetime.timezone.utc)
    age_seconds = max(0, (datetime.datetime.now(datetime.timezone.utc) - fetched_dt).total_seconds())
    if age_seconds < _FRESHNESS_FRESH_MAX_SECONDS:
        status = "fresh"
    elif age_seconds < _FRESHNESS_STALE_MAX_SECONDS:
        status = "stale"
    else:
        status = "very_stale"
    return status, _humanize_age(age_seconds)


def _freshness_legend_html(layers):
    """Small floating panel listing each layer's data-freshness pill (green 'Fresh 2m', amber
    'Stale 3h', red 'Very stale 2d') -- WorldMonitor's exact visual pattern (a color-coded pill
    plus a tooltip with the precise fetch time), reproduced in plain inline HTML/CSS, no JS
    framework or new dependency. Only rendered for layers that were actually stamped with a
    fetched_at time; a layer never fetched from a live source (the overwhelming majority of
    layers this tool has ever been called with) gets no badge, correctly. This is a
    computed-once-at-export-time snapshot from a static HTML file, not a live ticking clock --
    the tool's own description says so, so it isn't misread as a live dashboard."""
    import html as html_module
    rows = []
    for layer in layers:
        classified = _classify_freshness(layer.get("fetched_at"))
        if classified is None:
            continue
        status, age = classified
        text_color, bg_color = _FRESHNESS_COLORS[status]
        label = _FRESHNESS_LABELS[status]
        name = html_module.escape(str(layer["name"]))
        tooltip = html_module.escape(f"As of {layer.get('fetched_at')} (UTC)")
        rows.append(
            f'<div style="margin:2px 0;white-space:nowrap;" title="{tooltip}">'
            f'<span style="display:inline-block;padding:1px 8px;border-radius:10px;'
            f'background:{bg_color};color:{text_color};font-size:11px;font-weight:600;">'
            f'{label} {age}</span> '
            f'<span style="font-size:12px;">{name}</span>'
            f'</div>'
        )
    if not rows:
        return ""
    return (
        '<div style="position:fixed;top:60px;left:10px;z-index:9999;background:white;'
        'padding:8px 10px;border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,0.3);'
        'max-width:300px;">'
        '<div style="font-size:11px;font-weight:700;margin-bottom:4px;color:#333;">Data freshness</div>'
        + "".join(rows) + '</div>'
    )


def _title_overlay_html(title):
    """Shared fixed-position title-heading overlay markup for both
    _build_dashboard_html and _build_temporal_dashboard_html. Escaped so a
    title containing '<'/'&' can't break the page."""
    import html as html_module
    return (
        '<h3 style="position:fixed;top:10px;left:60px;z-index:9999;background:white;'
        f'padding:4px 10px;border-radius:4px;">{html_module.escape(str(title))}</h3>'
    )


def _resolve_popup_kwargs(folium_module, name, features, popup_fields, popup_labels, warnings):
    """Shared popup-field resolution, used by both _build_dashboard_html and
    _build_temporal_dashboard_html so the "which fields, how many, what
    label" logic exists in exactly one place rather than duplicated between
    them. Internal bookkeeping fields this module bakes into a feature's own
    properties itself (prefixed __cartogen_ -- see the temporal builder's
    start/end/color) are never offered as a default popup field, whether or
    not popup_fields was passed explicitly: they're plumbing for the map,
    not something a user asked to see in a popup.

    Returns a folium.GeoJsonPopup ready to pass as GeoJson(popup=...), or
    None if there's nothing to show. Mutates `warnings` in place -- same
    convention every other warning collected while building the map
    already uses."""
    # Round-2 live run 2026-11-05 (row C1, evidence t12): generate_situation_dashboard handed popup_labels over as a LIST aligned with popup_fields, and the
    # popup_labels.get(f) below raised "'list' object has no attribute 'get'" for the whole dashboard. A list is read by position against the fields as given
    # (before any are dropped); anything that is neither a list nor a dict is ignored, so a bad label argument can no longer break the page.
    if isinstance(popup_labels, (list, tuple)):
        popup_labels = dict(zip(popup_fields or [], popup_labels, strict=False))        # strict=False on purpose: a short list labels only what it covers
    elif not isinstance(popup_labels, dict):
        popup_labels = None
    if popup_fields:
        popup_fields = [f for f in popup_fields if not str(f).startswith("__cartogen_")]
    if not popup_fields and features:
        popup_fields = [
            k for k in features[0].get("properties", {})
            if not str(k).startswith("__cartogen_")
        ]
    if popup_fields and len(popup_fields) > _MAX_DASHBOARD_POPUP_FIELDS:
        warnings.append(
            f"'{name}': popup_fields truncated to the first {_MAX_DASHBOARD_POPUP_FIELDS} of "
            f"{len(popup_fields)} -- pass popup_fields explicitly to control which show."
        )
        popup_fields = popup_fields[:_MAX_DASHBOARD_POPUP_FIELDS]
    if popup_fields and features:
        # A field missing from a feature's properties would raise inside
        # GeoJsonPopup and break the whole layer's rendering, not just that
        # one popup -- so only fields present on the first feature (assumed
        # representative of the layer's schema) are kept.
        present = set(features[0].get("properties", {}).keys())
        popup_fields = [f for f in popup_fields if f in present]
    if not popup_fields:
        return None
    popup_labels = popup_labels or {}
    aliases = [popup_labels.get(f, _humanize_field_name(f)) for f in popup_fields]
    return folium_module.GeoJsonPopup(fields=popup_fields, aliases=aliases)


# Every entry here is a free, no-API-key tile service with a documented usage policy that
# permits exactly this "embed in a generated standalone HTML page" pattern (the same reason
# cartodbpositron -- "positron" below -- was chosen as the original default over OSM's own
# tiles, which explicitly prohibit unattributed bulk/embedded-app use -- see
# _build_dashboard_html's comment). "satellite" and "hot" answer the "no satellite imagery
# or Humanitarian OSM toggle" gap directly; folium requires an explicit attr= string for any
# tiles= value that isn't one of its own small set of built-in named presets.
_DASHBOARD_BASEMAPS = {
    "positron": {"tiles": "cartodbpositron", "attr": None},
    "dark_matter": {"tiles": "cartodbdark_matter", "attr": None},
    "satellite": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    },
    # No tiles at all: for offline viewing or when no tile server is wanted. Pair with backdrop_layer to draw the
    # project's own boundary layer under the data.
    "none": {"tiles": None, "attr": None},
    "hot": {
        "tiles": "https://tile-{s}.openstreetmap.fr/hot/{z}/{x}/{y}.png",
        "attr": "&copy; OpenStreetMap contributors, Tiles style by Humanitarian OpenStreetMap Team",
    },
}
# Default is "hot", not "positron": Carto now requires an API key for Positron/Dark Matter (r-spatial/mapview#520) and
# blocks requests without a Referer (python-visualization/folium#2285), which is what a dashboard opened from disk
# (file://) sends. "hot" is the style the operator actually saw load in the rc7 smoke test (R7). Not re-tested in a
# browser from this sandbox (no tile access).
_DEFAULT_DASHBOARD_BASEMAP = "hot"


# rc22 main rerun, row L6 (2026-12-22): the connectivity note always said the page loads "OpenStreetMap basemap tiles", so the reply told the
# person their dashboard used OpenStreetMap tiles when the page had no tile layer at all (Chrome DevTools: 0 OpenStreetMap requests). The note
# now names the tiles of the basemap the page was actually built with.
_BASEMAP_TILE_WORDS = {
    "positron": "CARTO Positron basemap tiles",
    "dark_matter": "CARTO Dark Matter basemap tiles",
    "satellite": "Esri World Imagery basemap tiles",
    "hot": "Humanitarian OpenStreetMap basemap tiles (openstreetmap.fr)",
}


def dashboard_connectivity_note(basemap):
    """The note the model relays about what the saved page loads at view time, true to the basemap used. Pure."""
    key = (basemap or _DEFAULT_DASHBOARD_BASEMAP).lower()
    if key not in _DASHBOARD_BASEMAPS:
        key = _DEFAULT_DASHBOARD_BASEMAP
    tiles = _BASEMAP_TILE_WORDS.get(key)
    if not tiles:
        return ("This HTML file has no basemap tiles (basemap 'none'): opening it loads only the Leaflet/Bootstrap libraries from public CDNs, "
                "so the viewer needs internet access for those (generating the file itself needed no network). Do not say it loads map tiles.")
    return (f"This HTML file is not fully offline: opening it loads the Leaflet/Bootstrap libraries and {tiles} from public servers, "
            "so the viewer needs internet access at view time (generating the file itself needed no network).")


def _resolve_basemap_kwargs(basemap):
    """Returns (folium.Map kwargs dict, warning_or_None). Falls back to the default basemap
    (with a warning, not a hard error) for an unrecognized key, rather than failing the whole
    dashboard over a caller typo in an otherwise-optional cosmetic parameter."""
    key = (basemap or _DEFAULT_DASHBOARD_BASEMAP).lower()
    entry = _DASHBOARD_BASEMAPS.get(key)
    if entry is None:
        return _DASHBOARD_BASEMAPS[_DEFAULT_DASHBOARD_BASEMAP], f"Unknown basemap '{basemap}' -- used the default ('{_DEFAULT_DASHBOARD_BASEMAP}') instead. Valid options: {', '.join(_DASHBOARD_BASEMAPS)}."
    return entry, None


# rc7 smoke test F12: a dashboard of 2,500 facility points drew 2,500 overlapping markers -- slow to
# open, unreadable at country zoom. Point layers with at least this many features are drawn as
# clustered markers (Leaflet.markercluster, loaded from a CDN like the rest of the page); smaller
# layers keep plain markers, which read fine. Polygon and line layers are never clustered.
CLUSTER_MIN_POINTS = 100

# folium 0.20 loads Leaflet.markercluster 1.1.0 from cdnjs; the F12 browser check used 1.5.3 (the current cdnjs
# release, which needs Leaflet >= 1.0). Point the plugin at the tested version instead of an untested one.
MARKERCLUSTER_VERSION = "1.5.3"
_MARKERCLUSTER_CDN = f"https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/{MARKERCLUSTER_VERSION}/"


def _with_bundled_libraries(html, warnings):
    """R36 (owner decision 2026-12-26): the page with its web libraries inside it, so it opens offline apart from the map tiles. A library this
    plugin has no copy of stays on its CDN, and `warnings` says so."""
    from ...services.offline_web import inline_libraries
    html, left = inline_libraries(html)
    if left:
        warnings.append(f"{len(left)} web librar{'y' if len(left) == 1 else 'ies'} still load from the internet when the page opens.")
    return html


def _is_plain_number(value):
    """True for a real, finite int/float. bool is an int subclass and NaN/inf are floats, so the bare isinstance(value, (int, float)) test the colour scales
    used let a True/False flag or a NaN reach branca's min/max and colour scale (a NaN bound made every colour NaN). Found by the 2026-12-19 line-by-line read."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _choropleth_style(colormap, field):
    """folium style_function colouring a polygon by a numeric property; non-numeric values are grey."""
    def style_function(feat):
        val = feat["properties"].get(field)
        return {
            "fillColor": colormap(val) if _is_plain_number(val) else "#999999",
            "color": "black",
            "weight": 1,
            "fillOpacity": 0.6,
        }
    return style_function


def _pinned_marker_cluster():
    """folium's MarkerCluster class, with its CDN URLs set to MARKERCLUSTER_VERSION."""
    from folium.plugins import MarkerCluster
    MarkerCluster.default_js = [("markerclusterjs", _MARKERCLUSTER_CDN + "leaflet.markercluster.js")]
    MarkerCluster.default_css = [
        ("markerclustercss", _MARKERCLUSTER_CDN + "MarkerCluster.css"),
        ("markerclusterdefaultcss", _MARKERCLUSTER_CDN + "MarkerCluster.Default.css"),
    ]
    return MarkerCluster


def _should_cluster(features, min_points=CLUSTER_MIN_POINTS):
    """True when a layer is mostly points and has enough of them to need clustering. Pure."""
    point_count = 0
    for feat in features or []:
        geom_type = ((feat or {}).get("geometry") or {}).get("type")
        if geom_type in ("Point", "MultiPoint"):
            point_count += 1
    return point_count >= min_points and point_count >= 0.9 * len(features)


_BACKDROP_STYLE = {"fillColor": "#eeeae0", "color": "#8c8c8c", "weight": 1, "fillOpacity": 1.0}


def _backdrop_coords(backdrop):
    """All (lon, lat) pairs of a backdrop GeoJSON, for fitting the view."""
    out = []
    for feat in (backdrop or {}).get("features", []):
        out.extend(_iter_geojson_coords(feat.get("geometry")))
    return out


def _add_backdrop(folium_module, m, backdrop):
    """Draws the project's own boundary polygons (already GeoJSON in WGS84) under the data: a map that needs no
    tile server. Not interactive, not in the layer control."""
    if not backdrop or not backdrop.get("features"):
        return
    folium_module.GeoJson(
        backdrop, name="Project boundary", control=False, interactive=False,
        style_function=lambda _feature: dict(_BACKDROP_STYLE),
    ).add_to(m)


def _build_dashboard_html(layers, title=None, basemap=None, backdrop=None):
    """Pure HTML-generation core, no QGIS needed -- takes already-extracted
    GeoJSON per layer and builds a Folium/Leaflet dashboard: one togglable
    overlay per layer, popups on the requested fields, and an optional
    branca choropleth color scale driven by color_field (e.g. a severity
    score). Split out from generate_html_dashboard so this can be tested with
    synthetic GeoJSON, without needing a live QGIS session to produce it --
    same split as _compute_severity_index vs. calculate_severity_index.

    layers: list of {"name": str, "geojson": dict, "popup_fields": list[str]|None,
    "popup_labels": dict[str,str]|None, "color_field": str|None}. popup_labels
    maps a raw field name to the label shown in the popup; any popup field
    without an explicit entry falls back to _humanize_field_name.
    Returns {"html": <str>, "warnings": [...]} or {"error": <str>}."""
    try:
        import folium
        import branca.colormap as branca_cm
    except ImportError:
        return {
            "error": (
                "folium is required for generate_html_dashboard. Install via qpip, or in the "
                "OSGeo4W Shell: python -m pip install folium"
            )
        }

    if not layers:
        return {"error": "layers must not be empty."}

    all_lats, all_lons = [], []
    for layer in layers:
        for feat in layer.get("geojson", {}).get("features", []):
            for lon, lat in _iter_geojson_coords(feat.get("geometry")):
                all_lats.append(lat)
                all_lons.append(lon)

    # folium's own default tiles="OpenStreetMap" points straight at
    # tile.openstreetmap.org with no custom User-Agent and no caching --
    # every open/reload of the exported HTML hits OSM's production tile
    # servers directly from the viewer's browser. OSM's own tile usage
    # policy explicitly prohibits exactly this pattern (bulk/embedded-app
    # use with no distinguishing User-Agent or local caching) and their
    # servers block misbehaving clients -- reported live as the dashboard's
    # basemap showing a blocked/unavailable tile message instead of real
    # map tiles. CartoDB Positron remains the default (permissively-licensed,
    # built for exactly this "embed a basemap in your own generated page"
    # case, light/unobtrusive under thematic overlays) -- basemap= (see
    # _DASHBOARD_BASEMAPS) lets a caller opt into satellite imagery or a
    # Humanitarian OSM Team style instead when that's more useful.
    basemap_kwargs, basemap_warning = _resolve_basemap_kwargs(basemap)
    # rc11 smoke test F12: with basemap='none' the page showed the backdrop but no markers and no layer control. folium
    # puts max_zoom on the tile layer only, so a tile-free map has no maxZoom, and Leaflet.markercluster then throws
    # 'Map has no maxZoom specified' (cause read from the saved page; not re-run in a browser here), aborting the rest
    # of the page script. Setting it on the map itself fixes that and is harmless when tiles are present.
    m = folium.Map(**basemap_kwargs, maxZoom=18, minZoom=0)
    for lon, lat in _backdrop_coords(backdrop):
        all_lats.append(lat)
        all_lons.append(lon)
    _add_backdrop(folium, m, backdrop)
    if all_lats and all_lons:
        m.fit_bounds([[min(all_lats), min(all_lons)], [max(all_lats), max(all_lons)]])
    else:
        m.location, m.zoom_start = [0, 0], 2

    warnings = []
    if basemap_warning:
        warnings.append(basemap_warning)
    for layer in layers:
        name = layer["name"]
        geojson = layer.get("geojson", {})
        features = geojson.get("features", [])

        popup = _resolve_popup_kwargs(
            folium, name, features, layer.get("popup_fields"), layer.get("popup_labels"), warnings,
        )

        color_field = layer.get("color_field")
        style_function = None
        colormap = None
        if color_field and features:
            values = [
                f["properties"][color_field] for f in features
                if _is_plain_number(f.get("properties", {}).get(color_field))
            ]
            if values:
                colormap = branca_cm.LinearColormap(
                    ["#1a9850", "#fee08b", "#d73027"], vmin=min(values), vmax=max(values),
                )

                style_function = _choropleth_style(colormap, color_field)
            else:
                warnings.append(f"'{name}': color_field '{color_field}' has no numeric values -- rendered without choropleth coloring.")

        gj_kwargs = {"name": name}
        if popup is not None:
            gj_kwargs["popup"] = popup
        if style_function:
            gj_kwargs["style_function"] = style_function
        if _should_cluster(features):
            marker_cluster = _pinned_marker_cluster()
            target = marker_cluster(name=name).add_to(m)
            warnings.append(
                f"'{name}': {len(features):,} points are drawn as clusters that split as you zoom in "
                "(the page loads the Leaflet.markercluster library from a CDN)."
            )
            if colormap is not None:
                warnings.append(f"'{name}': color_field is not applied to clustered point markers.")
                colormap = None
        else:
            target = m
        folium.GeoJson(geojson, **gj_kwargs).add_to(target)

        if colormap is not None:
            colormap.caption = color_field
            colormap.add_to(m)

    folium.LayerControl().add_to(m)

    if title:
        m.get_root().html.add_child(folium.Element(_title_overlay_html(title)))

    freshness_html = _freshness_legend_html(layers)
    if freshness_html:
        m.get_root().html.add_child(folium.Element(freshness_html))

    return {"html": _with_bundled_libraries(m.get_root().render(), warnings), "warnings": warnings}


def _date_to_epoch_ms(date_obj):
    """Converts a datetime.date to epoch milliseconds at UTC midnight -- the
    unit the temporal dashboard's JS slider works in (JS epoch-ms, not a
    QGIS/Python date type), and the unit _compute_animation_frame_epochs
    uses for the QGIS-native frame-export path below. Returns None if
    date_obj is None (the caller's cue that a feature's date couldn't be
    parsed / wasn't given -- see _resolve_temporal_bounds for what that
    means for a feature's visibility)."""
    if date_obj is None:
        return None
    return int(
        datetime.datetime(date_obj.year, date_obj.month, date_obj.day, tzinfo=datetime.timezone.utc)
        .timestamp() * 1000
    )


def _month_bucket_label(date_obj):
    """'YYYY-MM' calendar-month bucket label for a datetime.date, used to
    group features by month for generate_temporal_dashboard's trend chart
    (_build_trend_chart_data below). Returns None for None -- the caller's
    cue to skip that feature (its start_field couldn't be parsed at all)."""
    if date_obj is None:
        return None
    return f"{date_obj.year:04d}-{date_obj.month:02d}"


def _resolve_feature_locations(features, location_field):
    """Per-feature raw location value (whatever field the caller points
    location_field at -- e.g. a governorate/admin1 name) for the dashboard's
    location-filter checkbox panel. None (not the two-character string
    "None") for a feature missing the field, or for every feature when
    location_field itself wasn't given at all -- those features are never
    affected by the location filter, whether or not a panel ends up being
    shown for other layers (see _build_temporal_dashboard_html)."""
    if not location_field:
        return [None] * len(features)
    return [f.get("properties", {}).get(location_field) for f in features]


def _resolve_temporal_colors(name, features, category_field, color_field, warnings):
    """Per-feature hex colors for one temporal layer, baked into each
    feature's own properties (as __cartogen_color) so the client-side
    slider JS can restyle a feature on every frame without recomputing a
    ColorBrewer/branca scale in JavaScript. category_field (e.g. a
    controlling faction/group name) takes priority when given, since
    categorizing "who/what has this status" is the expected default use for
    an animated control/status layer; color_field (a numeric field, e.g. an
    intensity score) is a choropleth fallback for a caller that wants that
    instead; with neither, every feature gets the same default color.

    Category-to-color assignment is done in SORTED (not first-seen) order
    so that, for the common case of one temporal layer, the colors used
    here line up with generate_temporal_dashboard's trend-chart legend
    below, which also assigns colors to sorted category names -- with
    multiple temporal layers whose category sets differ, this alignment is
    only best-effort (each layer's own sort is independent), not a
    guarantee across layers."""
    if category_field:
        values = [f.get("properties", {}).get(category_field) for f in features]
        distinct_sorted = sorted({str(v) for v in values if v is not None})
        color_map = _categorical_color_map(distinct_sorted)
        return [color_map.get(str(v), "#999999") if v is not None else "#999999" for v in values]

    if color_field:
        numeric_vals = [
            f["properties"][color_field] for f in features
            if _is_plain_number(f.get("properties", {}).get(color_field))
        ]
        if numeric_vals:
            import branca.colormap as branca_cm
            cmap = branca_cm.LinearColormap(
                ["#1a9850", "#fee08b", "#d73027"], vmin=min(numeric_vals), vmax=max(numeric_vals),
            )
            colors = []
            for f in features:
                val = f.get("properties", {}).get(color_field)
                colors.append(cmap(val) if _is_plain_number(val) else "#999999")
            return colors
        warnings.append(
            f"'{name}': color_field '{color_field}' has no numeric values -- rendered with a "
            "single default color."
        )

    return ["#3388ff"] * len(features)  # Leaflet's own default path/marker blue


def _resolve_temporal_bounds(features, start_field, end_field, name, warnings):
    """Parses start_field/end_field on every feature into epoch-ms bounds
    for the slider's per-feature toggling logic.

    A feature missing/unparseable on start_field is treated as
    always-visible (both bounds None) rather than dropped -- an
    unparseable date is a data-quality issue worth surfacing (see the
    warning below), not a reason to silently hide a feature from the whole
    animation. A feature with no end_field value is open-ended: visible
    from its start through the last frame, which is the ordinary "still in
    effect" case (e.g. a faction that still holds an area as of the latest
    available data), not an error.

    Returns a list of (start_ms_or_None, end_ms_or_None) pairs, aligned 1:1
    with features."""
    bounds = []
    unparseable_start = 0
    unparseable_end = 0
    for feat in features:
        props = feat.get("properties", {})
        start_raw = props.get(start_field) if start_field else None
        end_raw = props.get(end_field) if end_field else None

        start_date = _parse_date(start_raw) if start_raw is not None else None
        if start_field and start_raw is not None and start_date is None:
            unparseable_start += 1
        end_date = _parse_date(end_raw) if end_raw is not None else None
        if end_field and end_raw is not None and end_date is None:
            unparseable_end += 1

        bounds.append((_date_to_epoch_ms(start_date), _date_to_epoch_ms(end_date)))

    if unparseable_start:
        warnings.append(
            f"'{name}': {unparseable_start} feature(s) had a start_field value that couldn't be "
            "parsed as a date -- shown for the entire animation instead of being hidden."
        )
    if unparseable_end:
        warnings.append(
            f"'{name}': {unparseable_end} feature(s) had an end_field value that couldn't be "
            "parsed as a date -- treated as open-ended (visible through the last frame)."
        )
    return bounds


def _build_trend_chart_data(layer_chart_inputs):
    """Aggregates every temporal layer's features into a
    month -> category -> count cube, split per location value (plus a
    "__none__" bucket for features with no location), so
    generate_temporal_dashboard's client-side trend chart can recompute its
    visible bars instantly as the location-filter checkboxes change,
    without re-walking every feature in JavaScript.

    layer_chart_inputs: list of (features, category_field, location_values,
    start_ms_list) tuples, one per temporal layer -- location_values and
    start_ms_list are each aligned 1:1 with that layer's own features
    (see _resolve_feature_locations/_resolve_temporal_bounds). A layer
    with no category_field is skipped entirely (nothing to chart it by).

    A feature contributes to the bucket for the CALENDAR MONTH its own
    start_field falls in, not every month it's active through -- this
    counts "how many status/control changes began in month X", the natural
    reading for event-style records (one row per change), and matches what
    the reference dashboard the project owner shared (a per-month count of records by
    'Controlled By') is doing. It is NOT a running tally of how many
    features were active at any given moment -- a caller wanting that
    instead would need a different aggregation, not built here.

    Returns {"months": [sorted 'YYYY-MM' labels], "categories": [sorted
    distinct category values seen, as strings], "by_location": {loc_key:
    {month: {category: count}}}}, or None if no layer had a category_field
    (nothing to chart -- the caller skips rendering the chart panel
    entirely rather than showing an empty one)."""
    months_seen = set()
    categories_seen = set()
    by_location = {}
    any_category_field = False

    for features, category_field, location_values, start_ms_list in layer_chart_inputs:
        if not category_field:
            continue
        any_category_field = True
        for feat, location_value, start_ms in zip(features, location_values, start_ms_list, strict=False):
            if start_ms is None:
                continue
            category = feat.get("properties", {}).get(category_field)
            if category is None:
                continue
            month = _month_bucket_label(
                datetime.datetime.fromtimestamp(start_ms / 1000, tz=datetime.timezone.utc).date()
            )
            months_seen.add(month)
            categories_seen.add(str(category))
            loc_key = "__none__" if location_value is None else str(location_value)
            month_bucket = by_location.setdefault(loc_key, {}).setdefault(month, {})
            month_bucket[str(category)] = month_bucket.get(str(category), 0) + 1

    if not any_category_field:
        return None

    return {
        "months": sorted(months_seen),
        "categories": sorted(categories_seen),
        "by_location": by_location,
    }


def _json_for_inline_script(value):
    """Serializes a value as JSON for embedding directly inside a <script>
    block as a JS literal (e.g. `var x = {...};`), not via JSON.parse.
    A literal '</' sequence in the JSON text could otherwise prematurely
    close the surrounding <script> tag if it happens to spell '</script'
    -- e.g. a caller-supplied location or category name of
    '</script><script>alert(1)</script>' -- so it is escaped to '<\\/'
    (a JS string still reads '\\/' as a plain '/'), the standard defense
    for exactly this "JSON dropped into a <script> tag" pattern. (json
    .dumps' own default ensure_ascii=True already \\uXXXX-escapes the
    U+2028/U+2029 JS line-terminator characters that are the other classic
    gotcha here, so nothing extra is needed for those.)"""
    # "<!--" is escaped too: inside a script an HTML comment opener followed by "<script" puts the parser in a state where the real </script> no longer ends the block.
    return json.dumps(value).replace("</", "<\\/").replace("<!--", "<\\!--")


def _add_static_overlay(folium, m, layer, popup):
    """A layer without start_field: an ordinary always-visible overlay (a choropleth when color_field is numeric)."""
    name = layer["name"]
    geojson = layer.get("geojson", {})
    features = geojson.get("features", [])
    # Static reference layer -- same choropleth-or-plain rendering
    # _build_dashboard_html uses, inlined here since this is its
    # only other caller.
    color_field = layer.get("color_field")
    style_function = None
    if color_field and features:
        values = [
            f["properties"][color_field] for f in features
            if _is_plain_number(f.get("properties", {}).get(color_field))
        ]
        if values:
            import branca.colormap as branca_cm
            cmap = branca_cm.LinearColormap(
                ["#1a9850", "#fee08b", "#d73027"], vmin=min(values), vmax=max(values),
            )

            style_function = _choropleth_style(cmap, color_field)
    gj_kwargs = {"name": name}
    if popup is not None:
        gj_kwargs["popup"] = popup
    if style_function:
        gj_kwargs["style_function"] = style_function
    folium.GeoJson(geojson, **gj_kwargs).add_to(m)


def _add_temporal_overlay(folium, m, layer, popup, warnings, acc):
    """A layer with start_field: bakes each feature's window, colour and location into its properties and adds it (clustered when large)."""
    name = layer["name"]
    geojson = layer.get("geojson", {})
    features = geojson.get("features", [])
    start_field = layer.get("start_field")
    # Temporal layer: bake each feature's window + color + location into
    # its own properties so the client-side slider JS can restyle/
    # toggle/filter it without recomputing anything (see module
    # docstring above on why colors are baked in Python rather than
    # recolored live in JS).
    location_field = layer.get("location_field")
    colors = _resolve_temporal_colors(
        name, features, layer.get("category_field"), layer.get("color_field"), warnings,
    )
    bounds = _resolve_temporal_bounds(features, start_field, layer.get("end_field"), name, warnings)
    location_values = _resolve_feature_locations(features, location_field)

    new_features = []
    for feat, color, (start_ms, end_ms), location_value in zip(features, colors, bounds, location_values, strict=False):
        props = dict(feat.get("properties", {}))
        props["__cartogen_start_ms"] = start_ms
        props["__cartogen_end_ms"] = end_ms
        props["__cartogen_color"] = color
        props["__cartogen_location"] = None if location_value is None else str(location_value)
        new_features.append({**feat, "properties": props})
        if start_ms is not None:
            acc.all_start_ms.append(start_ms)
        if end_ms is not None:
            acc.all_end_ms.append(end_ms)
        if location_value is not None:
            acc.all_locations.add(str(location_value))
    temporal_geojson = {**geojson, "features": new_features}

    acc.chart_inputs.append((features, layer.get("category_field"), location_values, [s for s, _e in bounds]))

    def _cartogen_temporal_style(feat):
        return {
            "fillColor": feat["properties"].get("__cartogen_color", "#3388ff"),
            "color": "#333333", "weight": 1, "fillOpacity": 0.6, "opacity": 1,
        }

    gj_kwargs = {
        "name": name, "style_function": _cartogen_temporal_style,
        "marker": folium.CircleMarker(radius=layer.get("marker_radius") or 6, fill=True),
    }
    if popup is not None:
        gj_kwargs["popup"] = popup
    gj = folium.GeoJson(temporal_geojson, **gj_kwargs)
    if _should_cluster(features):
        # F12: a large animated point layer is clustered too. The slider hides a feature by zeroing
        # its opacity, which a cluster would still count, so the page script rebuilds this cluster
        # from only the ACTIVE markers on every frame (see __cartogenUpdateFrame).
        marker_cluster = _pinned_marker_cluster()
        cluster = marker_cluster(name=name).add_to(m)
        gj.add_to(cluster)
        acc.cluster_js_vars.append(cluster.get_name())
        warnings.append(
            f"'{name}': {len(features):,} points are drawn as clusters of the features active at the "
            "selected date (cluster bubbles use the default colours; individual markers keep their "
            "category colours once you zoom in)."
        )
    else:
        gj.add_to(m)
        acc.cluster_js_vars.append("null")
    acc.temporal_js_vars.append(gj.get_name())


def _temporal_slider_range(all_ms, step_days):
    """(min_ms, max_ms, step_ms) for the page's sliders, from every parsed start and end date."""
    min_ms, max_ms = min(all_ms), max(all_ms)
    if min_ms == max_ms:
        max_ms = min_ms + 1  # avoid a zero-width/unusable <input type=range>

    step_ms = max(int(step_days), 1) * 86400000
    # An <input type=range> only lands on min + k*step, so a span that is not a multiple of the step left
    # the final date unreachable (a 31-day span with a 30-day step topped out on day 30, and features that
    # start on the last date never showed -- found in the F12 browser check). Extend the slider to the first
    # step at or past the last date; the frame logic already clamps to the data.
    span_ms = max_ms - min_ms
    if span_ms > 1 and span_ms % step_ms:
        max_ms = min_ms + (span_ms // step_ms + 1) * step_ms
    return min_ms, max_ms, step_ms


def _location_panel_html(location_list):
    """The 'Filter by location' checkbox panel, or '' when no layer sets location_field."""
    location_panel_html = ""
    if location_list:
        import html as html_module
        rows = "\n".join(
            f'<label style="display:block;white-space:nowrap;">'
            f'<input type="checkbox" class="cartogen-location-checkbox" value="{html_module.escape(loc)}" checked> '
            f'{html_module.escape(loc)}</label>'
            for loc in location_list
        )
        location_panel_html = f"""
<div id="cartogen-location-panel" style="position:fixed;top:10px;right:10px;z-index:9999;background:white;
padding:8px 12px;border-radius:6px;box-shadow:0 1px 6px rgba(0,0,0,0.4);font-family:sans-serif;font-size:12px;
max-height:220px;overflow-y:auto;min-width:160px;">
  <div style="font-weight:bold;margin-bottom:4px;">Filter by location</div>
  {rows}
</div>
"""

    return location_panel_html


def _trend_chart_panel_and_js(chart_data, chart_category_colors):
    """(panel markup, script) for the stacked monthly trend chart; a no-op redraw function when there is no category field."""
    chart_panel_html = ""
    chart_js = ""
    if chart_data:
        chart_panel_html = """
<div id="cartogen-chart-panel" style="position:fixed;bottom:20px;right:10px;z-index:9999;background:white;
padding:8px 12px;border-radius:6px;box-shadow:0 1px 6px rgba(0,0,0,0.4);width:340px;">
  <canvas id="cartogen-trend-chart" height="160"></canvas>
</div>
"""
        chart_js = f"""
  var __cartogenChartData = {_json_for_inline_script(chart_data)};
  var __cartogenCategoryColors = {_json_for_inline_script(chart_category_colors)};
  var __cartogenChart = null;

  function __cartogenAggregateChartData() {{
    var months = __cartogenChartData.months;
    var categories = __cartogenChartData.categories;
    var byLocation = __cartogenChartData.by_location;
    var activeLocKeys = Object.keys(byLocation).filter(function(k) {{
      if (__cartogenCheckedLocations === null) return true;
      if (k === "__none__") return true;
      return __cartogenCheckedLocations.has(k);
    }});
    var visibleMonths = months.filter(function(mo) {{
      var d = Date.parse(mo + "-01T00:00:00Z");
      return d >= __cartogenRangeFrom && d <= __cartogenRangeTo;
    }});
    var datasets = categories.map(function(cat) {{
      return {{
        label: cat,
        backgroundColor: __cartogenCategoryColors[cat] || "#999999",
        data: visibleMonths.map(function(mo) {{
          var total = 0;
          activeLocKeys.forEach(function(k) {{
            var monthData = byLocation[k][mo];
            if (monthData && monthData[cat]) total += monthData[cat];
          }});
          return total;
        }}),
      }};
    }});
    return {{labels: visibleMonths, datasets: datasets}};
  }}

  function __cartogenRedrawChart() {{
    if (typeof Chart === "undefined") return;
    var data = __cartogenAggregateChartData();
    if (__cartogenChart) {{
      __cartogenChart.data = data;
      __cartogenChart.update();
      return;
    }}
    var canvas = document.getElementById("cartogen-trend-chart");
    if (!canvas) return;
    __cartogenChart = new Chart(canvas.getContext("2d"), {{
      type: "bar",
      data: data,
      options: {{
        responsive: true,
        plugins: {{title: {{display: true, text: "Status changes per month by category (sample counts)"}}}},
        scales: {{x: {{stacked: true}}, y: {{stacked: true, beginAtZero: true}}}},
      }},
    }});
  }}
"""
    else:
        chart_js = """
  function __cartogenRedrawChart() {}
"""
    return chart_panel_html, chart_js


def _temporal_control_html(min_ms, max_ms, step_ms, layers_js_array, clusters_js_array, location_panel_html, chart_panel_html, chart_js):
    """The play/pause slider, the date-range pair, the optional panels and the page script that drives them."""
    return f"""
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.5.1/chart.umd.min.js"></script>
<div id="cartogen-temporal-control" style="position:fixed;bottom:20px;left:50%;transform:translateX(-50%);
z-index:9999;background:white;padding:10px 16px;border-radius:6px;box-shadow:0 1px 6px rgba(0,0,0,0.4);
font-family:sans-serif;min-width:360px;">
  <div style="display:flex;align-items:center;gap:10px;">
    <button id="cartogen-play-btn" type="button" style="cursor:pointer;">Play</button>
    <input id="cartogen-slider" type="range" min="{min_ms}" max="{max_ms}" step="{step_ms}" value="{min_ms}"
      style="flex:1;">
    <span id="cartogen-date-label" style="min-width:90px;text-align:right;font-weight:bold;"></span>
  </div>
  <div style="display:flex;align-items:center;gap:6px;margin-top:8px;font-size:12px;">
    <span>Range:</span>
    <span id="cartogen-range-from-label" style="min-width:80px;"></span>
    <input id="cartogen-range-from" type="range" min="{min_ms}" max="{max_ms}" step="{step_ms}" value="{min_ms}"
      style="flex:1;">
    <input id="cartogen-range-to" type="range" min="{min_ms}" max="{max_ms}" step="{step_ms}" value="{max_ms}"
      style="flex:1;">
    <span id="cartogen-range-to-label" style="min-width:80px;"></span>
  </div>
</div>
{location_panel_html}
{chart_panel_html}
<script>
(function() {{
  // Resolved lazily, never at load: folium 0.20 emits the map script AFTER this block, so the
  // geo_json_*/marker_cluster_* variables do not exist yet when this runs. Referencing them here
  // threw a ReferenceError that stopped the whole script, leaving a dead slider and play button
  // (found by opening the generated page in a real browser, 2026-09-30).
  function __cartogenLayers() {{ return {layers_js_array}; }}
  function __cartogenClusters() {{ return {clusters_js_array}; }}
  var __cartogenMin = {min_ms}, __cartogenMax = {max_ms}, __cartogenStep = {step_ms};
  var __cartogenRangeFrom = {min_ms}, __cartogenRangeTo = {max_ms};
  var __cartogenCheckedLocations = null;
  var __cartogenTimer = null;
{chart_js}
  function __cartogenIsActive(p, ms) {{
    var start = p.__cartogen_start_ms, end = p.__cartogen_end_ms;
    var inWindow = (start === null || start === undefined || ms >= start) &&
                   (end === null || end === undefined || ms <= end);
    if (!inWindow) return false;
    if (ms < __cartogenRangeFrom || ms > __cartogenRangeTo) return false;
    if (__cartogenCheckedLocations !== null) {{
      var loc = p.__cartogen_location;
      if (loc !== null && loc !== undefined && !__cartogenCheckedLocations.has(String(loc))) return false;
    }}
    return true;
  }}

  function __cartogenUpdateFrame(ms) {{
    var clusterList = __cartogenClusters();
    __cartogenLayers().forEach(function(layerGroup, layerIndex) {{
      if (!layerGroup || typeof layerGroup.eachLayer !== "function") return;
      var cluster = clusterList[layerIndex];
      if (cluster) {{
        var activeSubs = [];
        layerGroup.eachLayer(function(sub) {{
          var props = (sub.feature && sub.feature.properties) || {{}};
          if (__cartogenIsActive(props, ms)) activeSubs.push(sub);
        }});
        cluster.clearLayers();
        cluster.addLayers(activeSubs);
        return;
      }}
      layerGroup.eachLayer(function(sub) {{
        var p = (sub.feature && sub.feature.properties) || {{}};
        var active = __cartogenIsActive(p, ms);
        if (typeof sub.setStyle === "function") {{
          sub.setStyle({{opacity: active ? 1 : 0, fillOpacity: active ? 0.6 : 0}});
        }} else if (typeof sub.setOpacity === "function") {{
          sub.setOpacity(active ? 1 : 0);
        }}
      }});
    }});
    var label = document.getElementById("cartogen-date-label");
    if (label) label.textContent = new Date(ms).toISOString().slice(0, 10);
  }}

  function __cartogenUpdateRangeLabels() {{
    var fromLabel = document.getElementById("cartogen-range-from-label");
    var toLabel = document.getElementById("cartogen-range-to-label");
    if (fromLabel) fromLabel.textContent = new Date(__cartogenRangeFrom).toISOString().slice(0, 10);
    if (toLabel) toLabel.textContent = new Date(__cartogenRangeTo).toISOString().slice(0, 10);
  }}

  function __cartogenOnRangeChange() {{
    var fromEl = document.getElementById("cartogen-range-from");
    var toEl = document.getElementById("cartogen-range-to");
    var from = parseInt(fromEl.value, 10);
    var to = parseInt(toEl.value, 10);
    if (from > to) {{ to = from; toEl.value = to; }}
    __cartogenRangeFrom = from;
    __cartogenRangeTo = to;
    __cartogenUpdateRangeLabels();
    var slider = document.getElementById("cartogen-slider");
    var current = parseInt(slider.value, 10);
    var clamped = Math.min(Math.max(current, from), to);
    slider.value = clamped;
    __cartogenUpdateFrame(clamped);
    __cartogenRedrawChart();
  }}

  function __cartogenInitLocationFilter() {{
    var boxes = document.querySelectorAll(".cartogen-location-checkbox");
    if (!boxes.length) return;
    __cartogenCheckedLocations = new Set();
    boxes.forEach(function(b) {{ if (b.checked) __cartogenCheckedLocations.add(b.value); }});
    boxes.forEach(function(b) {{
      b.addEventListener("change", function() {{
        __cartogenCheckedLocations = new Set();
        boxes.forEach(function(bb) {{ if (bb.checked) __cartogenCheckedLocations.add(bb.value); }});
        var slider = document.getElementById("cartogen-slider");
        __cartogenUpdateFrame(parseInt(slider.value, 10));
        __cartogenRedrawChart();
      }});
    }});
  }}

  function __cartogenInit() {{
    var slider = document.getElementById("cartogen-slider");
    var playBtn = document.getElementById("cartogen-play-btn");
    if (!slider || !playBtn) return;
    slider.addEventListener("input", function() {{ __cartogenUpdateFrame(parseInt(slider.value, 10)); }});
    playBtn.addEventListener("click", function() {{
      if (__cartogenTimer) {{
        clearInterval(__cartogenTimer);
        __cartogenTimer = null;
        playBtn.textContent = "Play";
        return;
      }}
      playBtn.textContent = "Pause";
      __cartogenTimer = setInterval(function() {{
        var next = parseInt(slider.value, 10) + __cartogenStep;
        if (next > __cartogenRangeTo) next = __cartogenRangeFrom;
        slider.value = next;
        __cartogenUpdateFrame(next);
      }}, 700);
    }});

    var rangeFrom = document.getElementById("cartogen-range-from");
    var rangeTo = document.getElementById("cartogen-range-to");
    if (rangeFrom) rangeFrom.addEventListener("input", __cartogenOnRangeChange);
    if (rangeTo) rangeTo.addEventListener("input", __cartogenOnRangeChange);
    __cartogenUpdateRangeLabels();

    __cartogenInitLocationFilter();
    __cartogenRedrawChart();
    __cartogenUpdateFrame(__cartogenMin);
  }}

  if (document.readyState === "loading") {{
    document.addEventListener("DOMContentLoaded", __cartogenInit);
  }} else {{
    __cartogenInit();
  }}
}})();
</script>
"""


def _build_temporal_dashboard_html(layers, title=None, step_days=30, basemap=None, backdrop=None):
    """Pure HTML-generation core for generate_temporal_dashboard -- same
    QGIS-independent split as _build_dashboard_html (takes already-extracted
    GeoJSON, so this is directly unit-testable with synthetic data, no live
    QGIS session needed). Builds a Folium/Leaflet map where every layer that
    sets start_field gets a period baked onto each of its features
    (start_field/end_field -> a [start, end] window; category_field, e.g. a
    controlling faction, colors it), plus:

    - A play/pause + single-point-in-time slider that shows/hides each
      temporal feature according to whether the slider's current date falls
      inside that feature's own window -- deliberately per-FEATURE, not
      per-layer, because two polygons in the same layer (e.g. two factions'
      areas) can each have their own distinct period. That per-feature
      independence is exactly the shape folium.plugins.TimestampedGeoJson
      does NOT support (its `duration` is one global value for the whole
      GeoJSON, not per-feature), which is why this hand-rolled control
      exists instead of that plugin.
    - A separate from/to date-RANGE control (two plain <input type=range>
      sliders, not a fancier dual-handle widget -- simpler and more robust
      to get right without an extra JS dependency) that narrows what the
      play slider ever shows: a feature only ever displays when the current
      playhead is both inside its own window AND inside the selected range,
      and the play button loops within the selected range rather than the
      whole dataset once one is chosen.
    - An optional location-filter checkbox panel (only rendered when at
      least one layer sets location_field), unchecking a value hides every
      feature carrying it, in every layer, independent of date.
    - An optional stacked bar trend chart (Chart.js, via CDN -- only
      rendered when at least one layer sets category_field) showing counts
      per category per calendar month, live-recomputed as the location
      filter or date range change. This is the one part of this function
      that needs internet access to actually render (see the registered
      tool's connectivity_note) -- everything else here is Leaflet/folium,
      already covered by that same note.

    Point-geometry features render as colored circle markers (Leaflet
    CircleMarker via folium's `marker=` option), not folium/Leaflet's
    default plain-icon Marker -- confirmed empirically (folium's own
    generated pointToLayer function Object.assign()s this function's
    style_function output onto the marker's options) that this correctly
    colors point layers by category exactly like polygon layers do, and
    that a CircleMarker supports the same .setStyle() this function's
    slider JS already uses to toggle a polygon's visibility, so one
    toggling code path covers both geometry shapes.

    A layer without start_field is rendered as an ordinary always-visible
    overlay alongside the animated ones (e.g. a fixed country outline
    behind moving control-areas) -- reuses the same popup/color-field logic
    _build_dashboard_html uses for its layers, via _resolve_popup_kwargs.

    layers: list of {"name", "geojson", "popup_fields", "popup_labels",
    "start_field": str|None, "end_field": str|None, "category_field": str|None,
    "color_field": str|None, "location_field": str|None,
    "marker_radius": number|None}. At least one layer must set start_field
    -- this tool exists specifically to add a time dimension; a dashboard
    with none belongs in generate_html_dashboard instead.

    step_days: the slider's step size in days, and the play button's
    per-tick advance. Does not change which features are considered "in
    range" at a given frame -- only how coarse the sliding/auto-play motion
    is.

    Returns {"html": str, "warnings": [...]} or {"error": str}."""
    try:
        import folium
    except ImportError:
        return {
            "error": (
                "folium is required for generate_temporal_dashboard. Install via qpip, or in the "
                "OSGeo4W Shell: python -m pip install folium"
            )
        }

    if not layers:
        return {"error": "layers must not be empty."}
    if not any(layer.get("start_field") for layer in layers):
        return {
            "error": (
                "generate_temporal_dashboard needs at least one layer with start_field set -- for "
                "a multi-layer dashboard with no time dimension, use generate_html_dashboard instead."
            )
        }

    warnings = []
    all_lats, all_lons = [], []
    for layer in layers:
        for feat in layer.get("geojson", {}).get("features", []):
            for lon, lat in _iter_geojson_coords(feat.get("geometry")):
                all_lats.append(lat)
                all_lons.append(lon)

    # See _build_dashboard_html's identical fix, same file: folium's default
    # tiles="OpenStreetMap" hits tile.openstreetmap.org directly with no
    # User-Agent/caching, which OSM's own tile usage policy blocks for
    # exactly this bulk/embedded-app pattern -- reported live as the
    # dashboard's basemap showing a blocked tile message. basemap= (see
    # _DASHBOARD_BASEMAPS) opts into satellite/HOT imagery instead of the
    # CartoDB Positron default, same mechanism as _build_dashboard_html.
    basemap_kwargs, basemap_warning = _resolve_basemap_kwargs(basemap)
    # rc11 smoke test F12: with basemap='none' the page showed the backdrop but no markers and no layer control. folium
    # puts max_zoom on the tile layer only, so a tile-free map has no maxZoom, and Leaflet.markercluster then throws
    # 'Map has no maxZoom specified' (cause read from the saved page; not re-run in a browser here), aborting the rest
    # of the page script. Setting it on the map itself fixes that and is harmless when tiles are present.
    m = folium.Map(**basemap_kwargs, maxZoom=18, minZoom=0)
    for lon, lat in _backdrop_coords(backdrop):
        all_lats.append(lat)
        all_lons.append(lon)
    _add_backdrop(folium, m, backdrop)
    if all_lats and all_lons:
        m.fit_bounds([[min(all_lats), min(all_lons)], [max(all_lats), max(all_lons)]])
    else:
        m.location, m.zoom_start = [0, 0], 2
    if basemap_warning:
        warnings.append(basemap_warning)

    acc = types.SimpleNamespace(
        temporal_js_vars=[],
        cluster_js_vars=[],     # parallel to temporal_js_vars: a MarkerCluster's JS name, or "null"
        all_start_ms=[], all_end_ms=[], all_locations=set(), chart_inputs=[])

    for layer in layers:
        popup = _resolve_popup_kwargs(
            folium, layer["name"], layer.get("geojson", {}).get("features", []), layer.get("popup_fields"),
            layer.get("popup_labels"), warnings,
        )
        if not layer.get("start_field"):
            _add_static_overlay(folium, m, layer, popup)
        else:
            _add_temporal_overlay(folium, m, layer, popup, warnings, acc)
    temporal_js_vars, cluster_js_vars = acc.temporal_js_vars, acc.cluster_js_vars
    all_start_ms, all_end_ms, all_locations, chart_inputs = acc.all_start_ms, acc.all_end_ms, acc.all_locations, acc.chart_inputs

    folium.LayerControl().add_to(m)

    if title:
        m.get_root().html.add_child(folium.Element(_title_overlay_html(title)))

    if not temporal_js_vars:
        # Every start_field-bearing layer's features were entirely
        # unparseable -- caught here (rather than earlier) so the specific
        # per-layer warnings above are still returned, explaining why.
        return {
            "error": "No usable temporal layers -- see warnings for why every feature's dates failed to parse.",
            "warnings": warnings,
        }

    all_ms = all_start_ms + all_end_ms
    if not all_ms:
        return {
            "error": "No parseable start_field/end_field dates found across the temporal layer(s).",
            "warnings": warnings,
        }
    min_ms, max_ms, step_ms = _temporal_slider_range(all_ms, step_days)
    layers_js_array = "[" + ",".join(temporal_js_vars) + "]"
    clusters_js_array = "[" + ",".join(cluster_js_vars) + "]"

    location_list = sorted(all_locations)
    chart_data = _build_trend_chart_data(chart_inputs)
    # Same sorted-order _categorical_color_map call _resolve_temporal_colors
    # makes above -- for the common single-temporal-layer case this lines
    # the chart's legend colors up exactly with the map's feature colors.
    chart_category_colors = _categorical_color_map(chart_data["categories"]) if chart_data else {}

    location_panel_html = _location_panel_html(location_list)
    chart_panel_html, chart_js = _trend_chart_panel_and_js(chart_data, chart_category_colors)

    slider_html = _temporal_control_html(
        min_ms, max_ms, step_ms, layers_js_array, clusters_js_array, location_panel_html, chart_panel_html, chart_js)
    m.get_root().html.add_child(folium.Element(slider_html))

    freshness_html = _freshness_legend_html(layers)
    if freshness_html:
        m.get_root().html.add_child(folium.Element(freshness_html))

    return {"html": _with_bundled_libraries(m.get_root().render(), warnings), "warnings": warnings}


_DASHBOARD_MAX_FEATURES = 2500


def _prepare_dashboard_layer(layer, max_features=_DASHBOARD_MAX_FEATURES):
    """Caps feature count and simplifies geometry for a layer about to be exported into an
    HTML dashboard -- embedding a layer's full, unbounded GeoJSON directly into the page's
    JavaScript (generate_html_dashboard's approach) previously had no limit, and a >10,000-
    feature layer with detailed polygon boundaries could produce a 25MB+ HTML file that
    freezes the viewer's browser on open. Returns (layer_to_export, warning_or_None) --
    the ORIGINAL layer unchanged when it's already under the cap and simple enough that
    nothing needs doing (the common case), or a new in-memory layer with a feature subset
    and Douglas-Peucker-simplified geometries (QgsGeometry.simplify()) otherwise. Tolerance
    is derived from the layer's own extent (roughly 1/2000th of its diagonal) rather than a
    fixed constant, since a sensible simplification tolerance in degrees (a country-sized
    geographic-CRS layer) is a completely different number than in meters (a city-sized
    projected one). Best-effort: any failure determining whether capping/simplification is
    even needed (e.g. a degenerate extent) falls back to exporting the original layer
    unchanged rather than failing the whole dashboard over what is, at worst, a missed file-
    size optimization."""
    try:
        total = layer.featureCount()
        extent = layer.extent()
        diagonal = ((extent.width() ** 2) + (extent.height() ** 2)) ** 0.5
        tolerance = diagonal / 2000.0 if diagonal > 0 else 0
        needs_work = total > max_features or tolerance > 0
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_prepare_dashboard_layer", error_class=type(_exc).__name__, error=True)
        return layer, None
    if not needs_work:
        return layer, None

    try:
        return _build_capped_simplified_layer(layer, max_features, total, tolerance)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_prepare_dashboard_layer", error_class=type(_exc).__name__, error=True)
        return layer, None


def _build_capped_simplified_layer(layer, max_features, total, tolerance):
    mem_layer = QgsVectorLayer(
        f"{QgsWkbTypes.displayString(layer.wkbType())}?crs={layer.crs().authid()}",
        layer.name(), "memory",
    )
    keep_crs(mem_layer, layer.crs())      # R16: a CRS with no EPSG code has an empty authid, so the URI alone loses it
    require_valid_layer(mem_layer)
    mem_provider = mem_layer.dataProvider()
    mem_provider.addAttributes(layer.fields())
    mem_layer.updateFields()

    # An earlier version used QgsFeatureRequest().setLimit(max_features) here -- "the first
    # N features in the source's storage order". For a country-wide layer whose features
    # happen to be grouped by region (a common real shape: an OSM/Geofabrik extract or a
    # paginated API ingest often loads one admin area at a time), that silently produced a
    # dashboard showing only one corner of the data, not a representative view -- the "poor
    # quality, incomplete" symptom this fix addresses. An even STRIDE sample (every Nth
    # feature across the whole layer, in whatever order getFeatures() returns) is a simple,
    # well-known systematic-sampling technique that spreads the kept features across the
    # entire dataset regardless of storage order, at no extra dependency cost.
    truncated = total > max_features
    stride = max(1, total // max_features) if truncated else 1

    out_feats = []
    kept = 0
    for i, feat in enumerate(layer.getFeatures()):
        if truncated:
            if i % stride != 0:
                continue
            if kept >= max_features:
                break
        new_feat = QgsFeature(mem_layer.fields())
        new_feat.setAttributes(feat.attributes())
        geom = feat.geometry()
        if tolerance > 0 and geom is not None and not geom.isEmpty():
            simplified = geom.simplify(tolerance)
            # A very small feature can simplify to nothing; it keeps its full outline rather than silently losing its geometry on the dashboard.
            if simplified is not None and not simplified.isNull() and not simplified.isEmpty():
                geom = simplified
        new_feat.setGeometry(geom)
        out_feats.append(new_feat)
        kept += 1
    mem_provider.addFeatures(out_feats)
    mem_layer.updateExtents()

    warning = None
    if truncated or tolerance > 0:
        parts = []
        if truncated:
            parts.append(f"showing an evenly-sampled {kept:,} of {total:,} features")
        if tolerance > 0:
            parts.append("geometry simplified for file size")
        warning = f"'{layer.name()}': {', '.join(parts)} -- large layers are capped/simplified to keep the dashboard file a reasonable size."
    return mem_layer, warning


def _spatial_vector_problem(layer, layer_name, tool):
    """A sentence when `layer` is not a spatial vector layer (a raster has no isSpatial() and used to surface as 'failed: ... has no attribute'), else None."""
    if not hasattr(layer, "fields") or not hasattr(layer, "isSpatial"):
        return f"Layer '{layer_name}' is not a vector layer -- {tool} needs spatial vector layers, not rasters."
    if not layer.isSpatial():
        return f"Layer '{layer_name}' has no geometry -- {tool} needs spatial vector layers."
    return None


def _write_layer_geojson_wgs84(layer, output_path):
    """Writes a vector layer to a GeoJSON file reprojected to EPSG:4326
    (WGS84) -- Leaflet/Folium expects lon/lat coordinates, and GeoJSON's own
    spec (RFC 7946) requires WGS84, so a layer in any other CRS (e.g. a UTM
    projection) must be reprojected, not just relabeled -- writing it out
    verbatim would place every feature at nonsensical coordinates on the
    dashboard's basemap. Kept separate from _write_vector above (which
    intentionally preserves a layer's native CRS for export_layer/
    export_to_csv) rather than changing that already-tested function's
    behavior."""
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    try:
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GeoJSON"
        options.fileEncoding = "UTF-8"
        if layer.crs() != wgs84:
            options.ct = QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance())

        if hasattr(QgsVectorFileWriter, "writeAsVectorFormatV3"):
            res = QgsVectorFileWriter.writeAsVectorFormatV3(
                layer, output_path, QgsCoordinateTransformContext(), options,
            )
            error, message = res[0], res[1]
        else:
            error, message = QgsVectorFileWriter.writeAsVectorFormatV2(
                layer, output_path, QgsCoordinateTransformContext(), options,
            )
        if error != _VFW_NO_ERROR:
            return {"error": f"GeoJSON export failed: {message} (code {error})"}
        return {"success": True}
    except Exception as e:
        return {"error": f"_write_layer_geojson_wgs84 failed: {e}"}


def _load_backdrop(layer_name, tmp_files, size_warnings):
    """(geojson, error_dict): the named polygon layer as WGS84 GeoJSON for use as a tile-free backdrop. (None, None)
    when no backdrop was asked for. Needs QGIS."""
    if not layer_name:
        return None, None
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return None, {"error": f"Backdrop layer '{layer_name}' not found"}
    if not hasattr(layer, "wkbType"):
        return None, {"error": f"Backdrop layer '{layer_name}' is a raster; pick a polygon layer such as an administrative boundary."}
    if QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        return None, {"error": f"Backdrop layer '{layer_name}' is not a polygon layer; pick an administrative boundary or area layer."}
    export_layer, size_warning = _prepare_dashboard_layer(layer)
    if size_warning:
        size_warnings.append(size_warning)
    fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
    os.close(fd)
    tmp_files.append(tmp_path)
    write_res = _write_layer_geojson_wgs84(export_layer, tmp_path)
    if "error" in write_res:
        return None, write_res
    with open(tmp_path, encoding="utf-8") as f:
        return json.load(f), None



@register_tool(
    "generate_html_dashboard",
    "Generate an interactive HTML situation dashboard (Leaflet/Folium map with layer toggles and "
    "popups) from one or more vector layers already in the project -- e.g. a severity-index layer "
    "plus facility points plus admin boundaries, click-to-inspect the indicator values behind a "
    "severity score. This is the highest-visibility deliverable for a non-QGIS audience "
    "(fund-allocation committees, donors) -- prefer it over a static print layout/report when the "
    "audience will interact with the map themselves. The viewer needs internet access at view time "
    "(see the result's connectivity_note for the exact wording to relay). Each layer is reprojected "
    "to WGS84 automatically. Vector layers only -- not for raster layers. Optionally pass "
    "color_field per layer (e.g. a severity score field) to choropleth-color it. IMPORTANT: always "
    "pass popup_labels for any field whose raw name isn't already plain language (e.g. abbreviated or "
    "coded field names like 'food_insec_pct', 'wash_depriv_pct') -- give each one a real "
    "human-readable label (e.g. 'Food Insecurity (IPC 3+) %', 'WASH Service Deprivation %') using "
    "your own knowledge of what the field means. Fields left unlabeled fall back to a purely "
    "mechanical Title Case of the raw name (e.g. 'food_insec_pct' -> 'Food Insec Pct'), which is "
    "not real language and should not be relied on for a field whose meaning you actually know.",
    {
        "type": "object",
        "properties": {
            "layers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "layer_name": {"type": "string"},
                        "popup_fields": {"type": "array", "items": {"type": "string"}, "description": "Fields to show in this layer's popup. Defaults to all fields (capped)."},
                        "popup_labels": {"type": "object", "description": "Optional {field: human-readable label} shown in the popup instead of the raw field name (e.g. {'food_insec_pct': 'Food Insecurity (IPC 3+) %'}). Strongly recommended for any non-plain-language field name."},
                        "color_field": {"type": "string", "description": "Optional numeric field to choropleth-color this layer by (e.g. a severity score)."},
                    },
                    "required": ["layer_name"],
                },
                "description": "One or more layers to include, each rendered as its own toggleable overlay.",
            },
            "title": {"type": "string", "description": "Optional dashboard title, shown as a heading overlay on the map."},
            "output_path": {"type": "string", "description": "Where to save the HTML file. Defaults to a readable, timestamped file under the project's data/20_processed/dashboards folder. Tell the user the full path."},
            "basemap": {"type": "string", "description": "'hot' (default, Humanitarian OSM Team style), 'satellite' (Esri World Imagery), or 'none' (no tiles: works offline, pair with backdrop_layer), or 'positron' / 'dark_matter' (Carto; these now need a Carto API key and may show no tiles)."},
            "backdrop_layer": {"type": "string", "description": "Optional name of a polygon layer in the project (e.g. an administrative boundary) drawn under the data as a tile-free backdrop. Best with basemap='none'."},
        },
        "required": ["layers"],
    },
    keywords=[
        "interactive map", "send to donors", "share with", "web map", "donor briefing", "for stakeholders",
    ],
)
def generate_html_dashboard(layers, title=None, output_path=None, basemap=None, backdrop_layer=None):
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if not layers:
        return {"error": "layers must not be empty."}

    prepared = []
    tmp_files = []
    size_warnings = []
    out_path = output_path
    try:
        for spec in layers:
            layer_name = spec.get("layer_name")
            layer = _find_layer_by_name(layer_name)
            if layer is None:
                return {"error": f"Layer '{layer_name}' not found"}
            problem = _spatial_vector_problem(layer, layer_name, "generate_html_dashboard")
            if problem:
                return {"error": problem}

            export_layer, size_warning = _prepare_dashboard_layer(layer)
            if size_warning:
                size_warnings.append(size_warning)

            fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
            os.close(fd)
            tmp_files.append(tmp_path)
            write_res = _write_layer_geojson_wgs84(export_layer, tmp_path)
            if "error" in write_res:
                return write_res

            with open(tmp_path, encoding="utf-8") as f:
                geojson = json.load(f)

            prepared.append({
                "name": layer_name,
                "geojson": geojson,
                "popup_fields": spec.get("popup_fields"),
                "popup_labels": spec.get("popup_labels"),
                "color_field": spec.get("color_field"),
                # Set by hazard_monitoring_tools.py's fetch tools (and any future live-data
                # fetch tool that adopts the same convention) -- empty/absent for every other
                # layer, which is the correct, common case (most layers were never fetched
                # from a live source and should render with no freshness badge at all).
                "fetched_at": layer.customProperty(_FETCHED_AT_PROPERTY_KEY, "") or None,
            })

        backdrop, backdrop_error = _load_backdrop(backdrop_layer, tmp_files, size_warnings)
        if backdrop_error:
            return backdrop_error
        result = _build_dashboard_html(prepared, title=title, basemap=basemap, backdrop=backdrop)
        if "error" in result:
            return result

        out_path = output_path or _dashboard_output_path(title)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(_inject_notices(result["html"], [*size_warnings, DASHBOARD_INTERNET_NOTE]))

        response = {
            "success": True,
            "output_path": out_path,
            "layer_count": len(prepared),
            # Moved here from the tool description (paid on every call where
            # ToolRouter merely selects this as a candidate, invoked or not)
            # -- this is presentation guidance only needed when the tool
            # actually runs. See also BASE_SYSTEM_PROMPT rule 27, which
            # already instructs relaying this when presenting the result;
            # this field keeps the same wording machine-locatable in the
            # tool's own output rather than relying on that rule alone.
            "connectivity_note": dashboard_connectivity_note(basemap),
        }
        all_warnings = size_warnings + result.get("warnings", [])
        if all_warnings:
            response["warnings"] = all_warnings
        return response
    except Exception as e:
        return {"error": f"generate_html_dashboard failed: {e}{_path_failure_hint(e, out_path)}"}
    finally:
        for p in tmp_files:
            with contextlib.suppress(OSError):
                os.remove(p)


def _path_failure_hint(exc, path):
    """A sentence that says why a write most likely failed, for an OSError on a path: the folder is missing, or the path is too long for
    Windows. '' otherwise. rc25 L6: the bare "[Errno 2] No such file or directory" sent the model to retry in a folder it had made up. Pure."""
    if not isinstance(exc, OSError) or not path:
        return ""
    folder = os.path.dirname(str(path))
    if len(str(path)) >= 260:
        return (f" The path is {len(str(path))} characters long, and Windows refuses paths of 260 or more. "
                "Ask the user for a shorter folder or file name; do not invent a folder.")
    if folder and not os.path.isdir(folder):
        return f" The folder {folder} does not exist. Ask the user which existing folder to save in; do not invent a folder."
    return ""


def _temp_html_path():
    fd, path = tempfile.mkstemp(suffix=".html")
    os.close(fd)
    return path


def _dashboard_output_path(title, now=None):
    """Default dashboard location: a readable, timestamped file under the project's
    data/20_processed/dashboards (or the profile folder for an unsaved project).

    rc7 smoke test F12: the default was an anonymous file in the OS temp folder
    (tmpXXXXXXXX.html) that the user could not find again and the OS may delete. Falls back to the
    temp path only if the folder cannot be created."""
    import datetime
    try:
        folder = _default_export_dir("dashboards")
        stamp = (now or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
        # rc25 L6: the title can be 150 characters; the name it gives must keep the whole path under Windows' limit (_paths.fit_file_stem).
        name = fit_file_stem(folder, _sanitize_filename(title or 'dashboard'), suffix=f"_{stamp}_99", extension=".html")
        stem = f"{name}_{stamp}"
        path = os.path.join(folder, f"{stem}.html")
        # The stamp has one-second precision (the same collision as the result tables, #158): two dashboards with one title in
        # one second would overwrite each other, so a taken name gets a counter instead of replacing the earlier file.
        counter = 2
        while os.path.exists(path):
            path = os.path.join(folder, f"{stem}_{counter}.html")
            counter += 1
        return path
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_dashboard_output_path", error_class=type(_exc).__name__, error=True)
        return _temp_html_path()


# GitHub #84 (rc48 OI-84): the file said nothing about needing internet; only the chat reply did, so someone opening the shared file offline saw a
# blank page and no reason. Shown in the file itself, with any cap/simplification notice.
DASHBOARD_INTERNET_NOTE = "This map needs an internet connection to load its basemap and libraries; offline it may open blank."


def _inject_notices(html, notices):
    """Show the cap/simplification notices inside the HTML file itself (F12): the warning used to
    live only in the chat reply, so anyone opening the shared file saw a subset of the data with no
    indication it was a subset."""
    if not notices:
        return html
    import html as _html
    box = (
        '<div style="position:fixed;bottom:8px;left:8px;z-index:99999;max-width:420px;'
        'background:#fff8e1;border:1px solid #f0c36d;border-radius:4px;padding:6px 10px;'
        'font:12px/1.4 sans-serif;color:#5b4300">'
        + "<br>".join(_html.escape(n) for n in notices) + "</div>"
    )
    idx = html.lower().rfind("</body>")
    return html[:idx] + box + html[idx:] if idx != -1 else html + box


@register_tool(
    "generate_temporal_dashboard",
    "Generate an animated, time-sliding HTML dashboard (Leaflet/Folium) from one or more vector "
    "layers already in the project -- e.g. control-area polygons or incident points for several "
    "armed groups/factions over a multi-year period, each with its own period/date, plus a "
    "play/pause + date slider the viewer drags or plays through to watch status/control change over "
    "time. This is the temporal, reusable-for-any-multi-period-status-dataset sibling of "
    "generate_html_dashboard -- use THIS tool (not that one) whenever the data has a time dimension a "
    "viewer should be able to scrub through (e.g. 'from 2016 to 2026'), and generate_html_dashboard "
    "for a plain, non-animated situation map. At least one layer must set start_field. Give every "
    "temporal layer a category_field (e.g. the controlling faction/group name) so features are "
    "colored by category -- without it every feature in that layer gets the same color, which "
    "defeats the point of an animated status map. A layer with no start_field is rendered as an "
    "always-visible reference layer alongside the animated ones (e.g. a fixed country outline). "
    "Point-geometry layers (e.g. incidents) render as colored circle markers, not plain icons. "
    "Beyond the single-point-in-time slider, the dashboard also gets: a separate from/to date-range "
    "control that narrows what the slider ever shows and what the play button loops through; an "
    "automatic checkbox filter panel listing every distinct value of any layer's location_field (e.g. "
    "governorate/admin1 name), letting the viewer hide specific locations regardless of date; and, "
    "when any layer sets category_field, an automatic stacked bar chart (via Chart.js, from a CDN) "
    "showing how many status/control changes started in each calendar month, broken down by category "
    "and kept in sync with the location filter and date range -- modeled on a real reference dashboard "
    "the project owner shared (a Power BI conflict-monitoring report with a map, location filters, a date range, "
    "and a synced trend chart). Each layer is reprojected to WGS84 automatically. Vector layers only. "
    "The viewer needs internet access at view time (see the result's connectivity_note -- this is now "
    "true even for a dashboard with no chart, since Chart.js is always loaded). IMPORTANT: use your "
    "own knowledge of the data's field names to pass human-readable popup_labels for any coded/"
    "abbreviated field, exactly as for generate_html_dashboard. This tool never invents data of its "
    "own -- it only animates/charts whatever start_field/end_field/category_field/location_field "
    "values are actually present on the layer(s) you point it at.",
    {
        "type": "object",
        "properties": {
            "layers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "layer_name": {"type": "string"},
                        "start_field": {"type": "string", "description": "Date/text field holding when this feature's status/control period began. Omit for an always-visible reference layer."},
                        "end_field": {"type": "string", "description": "Optional date/text field holding when the period ended. Omitted/blank on a feature means it's still in effect through the latest frame."},
                        "category_field": {"type": "string", "description": "Field to color-code by category, e.g. the controlling faction/group name. Strongly recommended for any temporal layer -- also drives the automatic trend chart's legend when set."},
                        "color_field": {"type": "string", "description": "Alternative to category_field: a numeric field to choropleth-color by instead (e.g. an intensity score). Not charted (the trend chart needs a category, not a number)."},
                        "location_field": {"type": "string", "description": "Optional field to build the automatic location-filter checkbox panel from, e.g. a governorate/admin1 name. Unchecking a value hides every feature carrying it, in every layer, regardless of date."},
                        "marker_radius": {"type": "number", "description": "Circle-marker radius in pixels for a point-geometry layer. Defaults to 6. Ignored for polygon/line layers."},
                        "popup_fields": {"type": "array", "items": {"type": "string"}, "description": "Fields to show in this layer's popup. Defaults to all fields (capped)."},
                        "popup_labels": {"type": "object", "description": "Optional {field: human-readable label} shown in the popup instead of the raw field name."},
                    },
                    "required": ["layer_name"],
                },
                "description": "One or more layers. At least one must set start_field.",
            },
            "title": {"type": "string", "description": "Optional dashboard title, shown as a heading overlay on the map."},
            "output_path": {"type": "string", "description": "Where to save the HTML file. Defaults to a readable, timestamped file under the project's data/20_processed/dashboards folder. Tell the user the full path."},
            "step_days": {"type": "integer", "description": "Slider step size / play-button advance, in days. Defaults to 30."},
            "basemap": {"type": "string", "description": "'hot' (default, Humanitarian OSM Team style), 'satellite' (Esri World Imagery), or 'none' (no tiles: works offline, pair with backdrop_layer), or 'positron' / 'dark_matter' (Carto; these now need a Carto API key and may show no tiles)."},
            "backdrop_layer": {"type": "string", "description": "Optional name of a polygon layer in the project (e.g. an administrative boundary) drawn under the data as a tile-free backdrop. Best with basemap='none'."},
        },
        "required": ["layers"],
    },
)
def generate_temporal_dashboard(layers, title=None, output_path=None, step_days=30, basemap=None, backdrop_layer=None):
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if not layers:
        return {"error": "layers must not be empty."}
    step_problem = _step_days_problem(step_days)
    if step_problem:
        return {"error": step_problem}

    prepared = []
    tmp_files = []
    size_warnings = []
    try:
        for spec in layers:
            layer_name = spec.get("layer_name")
            layer = _find_layer_by_name(layer_name)
            if layer is None:
                return {"error": f"Layer '{layer_name}' not found"}
            problem = _spatial_vector_problem(layer, layer_name, "generate_temporal_dashboard")
            if problem:
                return {"error": problem}

            export_layer, size_warning = _prepare_dashboard_layer(layer)
            if size_warning:
                size_warnings.append(size_warning)

            fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
            os.close(fd)
            tmp_files.append(tmp_path)
            write_res = _write_layer_geojson_wgs84(export_layer, tmp_path)
            if "error" in write_res:
                return write_res

            with open(tmp_path, encoding="utf-8") as f:
                geojson = json.load(f)

            prepared.append({
                "name": layer_name,
                "geojson": geojson,
                "popup_fields": spec.get("popup_fields"),
                "popup_labels": spec.get("popup_labels"),
                "start_field": spec.get("start_field"),
                "end_field": spec.get("end_field"),
                "category_field": spec.get("category_field"),
                "color_field": spec.get("color_field"),
                "location_field": spec.get("location_field"),
                "marker_radius": spec.get("marker_radius"),
                "fetched_at": layer.customProperty(_FETCHED_AT_PROPERTY_KEY, "") or None,
            })

        backdrop, backdrop_error = _load_backdrop(backdrop_layer, tmp_files, size_warnings)
        if backdrop_error:
            return backdrop_error
        result = _build_temporal_dashboard_html(prepared, title=title, step_days=step_days, basemap=basemap, backdrop=backdrop)
        if "error" in result:
            return result

        out_path = output_path or _dashboard_output_path(title)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(_inject_notices(result["html"], [*size_warnings, DASHBOARD_INTERNET_NOTE]))

        response = {
            "success": True,
            "output_path": out_path,
            "layer_count": len(prepared),
            "connectivity_note": dashboard_connectivity_note(basemap),
        }
        all_warnings = size_warnings + result.get("warnings", [])
        if all_warnings:
            response["warnings"] = all_warnings
        return response
    except Exception as e:
        return {"error": f"generate_temporal_dashboard failed: {e}"}
    finally:
        for p in tmp_files:
            with contextlib.suppress(OSError):
                os.remove(p)


_MAX_ANIMATION_FRAMES = 500


def _step_days_problem(step_days):
    """A sentence when `step_days` is not a whole number of days of at least 1 (None, text, NaN and 0 used to raise or silently become 1), else None. Pure."""
    if isinstance(step_days, bool) or not isinstance(step_days, (int, float)) or not math.isfinite(step_days) or step_days < 1:
        return "step_days must be a number of days, 1 or more."
    return None


def _compute_animation_frame_epochs(min_ms, max_ms, step_days):
    """Evenly spaced frame timestamps (epoch ms) from min_ms to max_ms,
    stepping by step_days -- always includes both endpoints (the final
    frame is appended even if the last regular step overshoots or falls
    short of max_ms, so the animation's last frame always shows the true
    final state, not a truncated one). Returns [min_ms] alone if
    min_ms >= max_ms (nothing to step through -- a single-instant dataset)."""
    if min_ms >= max_ms:
        return [min_ms]
    step_ms = max(int(step_days), 1) * 86400000
    frames = list(range(min_ms, max_ms, step_ms))
    if not frames or frames[-1] != max_ms:
        frames.append(max_ms)
    return frames


def _temporal_subset_expression(start_field, end_field, frame_date_iso):
    """QGIS subset-string expression selecting features whose
    [start_field, end_field] period covers frame_date_iso (a 'YYYY-MM-DD'
    string) -- plain ISO-8601 string comparison (QGIS/most providers
    compare ISO date strings correctly, lexicographically), not a
    date-type cast, so this works the same whether the field is stored as
    a QGIS date type or plain text. A feature with no end_field value
    (NULL) is treated as open-ended/still in effect, matching
    _resolve_temporal_bounds' same choice for the HTML dashboard."""
    start, end, frame = quote_column(start_field), quote_column(end_field) if end_field else None, quote_text(frame_date_iso)
    expr = f"{start} <= {frame}"
    if end:
        expr += f" AND ({end} IS NULL OR {end} >= {frame})"
    return expr


def _resolve_animation_fields(layer, start_field, end_field):
    """(start_field, end_field, problem). An explicit start_field is used as given. Without one, the layer's own temporal settings are used (what
    set_layer_temporal recorded), because a model that was just told 'make the layer temporal using the date field' should not have to be asked for the field
    again (live runs 2026-11-03 and 2026-11-04, row V4: it answered with a how-to instead of calling this tool). With neither, the problem names the layer's
    date fields. Never raises."""
    if start_field:
        return start_field, end_field, None
    with contextlib.suppress(Exception):          # a layer type without temporal properties just has no settings to read
        props = layer.temporalProperties()
        if props.isActive() and props.startField():
            return props.startField(), end_field or props.endField() or None, None
    names = [f.name() for f in layer.fields()]
    dated = [f.name() for f in layer.fields() if "date" in str(f.typeName()).lower() or "time" in str(f.typeName()).lower()]
    if dated:
        return None, None, ("Give start_field, or make the layer temporal first with set_layer_temporal. Its date fields: " + ", ".join(f"'{n}'" for n in dated) + ".")
    return None, None, "The layer has no date or date-time field to animate over. It has: " + ", ".join(names) + "."


@register_tool(
    "export_temporal_animation_frames",
    "Animate a layer over time: render one PNG frame per time step from a layer with start/end period fields already in the "
    "project -- e.g. control-area polygons over 2016-2026 -- or from an events layer with a single date field (points that "
    "stay visible from their date onward, so the map fills up frame by frame), by filtering the layer to each frame's "
    "date and exporting the current map canvas view, so the frames can be assembled into a GIF/video "
    "outside QGIS (e.g. with ffmpeg) for a native, non-HTML animation. This is the QGIS-native "
    "sibling of generate_temporal_dashboard's HTML output -- use this one when a video/GIF file is "
    "wanted instead of (or in addition to) a shareable web page. The canvas view/extent is NOT "
    "changed between frames (so the animation doesn't visually jump) -- pan/zoom to the desired "
    "extent yourself before calling this. Optionally applies a categorized style once via "
    "category_field before rendering frames. The layer's filter is restored to what it was before "
    "the call once done, even on failure. If the layer was already made temporal (set_layer_temporal) leave start_field "
    "out: its start and end fields are used; for an events layer with a single date field, give that field as start_field.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string"},
            "start_field": {"type": "string", "description": "Date/text field holding when each feature's period began (the date, for an events layer). Optional when the layer is already temporal."},
            "end_field": {"type": "string", "description": "Optional date/text field holding when the period ended. A feature with no value here stays visible from its start onward."},
            "category_field": {"type": "string", "description": "Optional field to categorize/color the layer by (e.g. controlling faction) before rendering frames -- applied once via apply_categorized_style."},
            "output_dir": {"type": "string", "description": "Directory to write frame_0001.png, frame_0002.png, etc. Defaults to a new temp directory."},
            "step_days": {"type": "integer", "description": "Days between frames. Defaults to 30."},
        },
        "required": ["layer_name"],
    },
    # Integration audit 2026-10-16: this tool had no aliases, so "animate the layer over time" offered it before the temporal tools of package B
    # existed and stopped offering it once set_layer_temporal / set_project_time_range took the "time" and "layer" word matches.
    keywords=[
        "animate", "animation", "animated", "time lapse", "timelapse", "time-lapse", "frames over time", "temporal animation",
        "over time as frames",
    ],
)
def export_temporal_animation_frames(layer_name, start_field=None, end_field=None, category_field=None, output_dir=None, step_days=30):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if iface is None:
        return {"error": "QGIS interface not available"}

    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found"}
    start_field, end_field, problem = _resolve_animation_fields(layer, start_field, end_field)
    if problem:
        return {"error": problem}
    field_names = [f.name() for f in layer.fields()]
    if start_field not in field_names:
        return {"error": f"Field '{start_field}' not found in '{layer_name}'"}
    if end_field and end_field not in field_names:
        return {"error": f"Field '{end_field}' not found in '{layer_name}'"}

    dates = []
    for feat in _ck.features(layer, "Export: reading features"):
        d = _parse_date(feat[start_field])
        if d is not None:
            dates.append(d)
        if end_field:
            d2 = _parse_date(feat[end_field])
            if d2 is not None:
                dates.append(d2)
    if not dates:
        suffix = f"/'{end_field}'" if end_field else ""
        return {"error": f"No parseable dates found in '{start_field}'{suffix} on '{layer_name}'."}

    min_ms = _date_to_epoch_ms(min(dates))
    max_ms = _date_to_epoch_ms(max(dates))
    step_problem = _step_days_problem(step_days)
    if step_problem:
        return {"error": step_problem}
    frame_epochs = _compute_animation_frame_epochs(min_ms, max_ms, step_days)
    if len(frame_epochs) > _MAX_ANIMATION_FRAMES:
        return {"error": (f"step_days={int(step_days)} would render {len(frame_epochs):,} frames (the limit is {_MAX_ANIMATION_FRAMES}). "
                          "Use a larger step_days.")}

    out_dir = output_dir or tempfile.mkdtemp(prefix="cartogen_temporal_frames_")
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        return {"error": f"Could not create output_dir '{out_dir}': {e}"}

    if category_field:
        style_result = apply_categorized_style(layer_name, category_field)
        if "error" in style_result:
            return style_result

    original_subset = layer.subsetString()
    canvas = iface.mapCanvas()
    frame_paths = []
    try:
        for i, epoch_ms in enumerate(frame_epochs, start=1):
            frame_date_iso = datetime.datetime.fromtimestamp(
                epoch_ms / 1000, tz=datetime.timezone.utc
            ).date().isoformat()
            expr = _temporal_subset_expression(start_field, end_field, frame_date_iso)
            if not layer.setSubsetString(expr):
                return {"error": f"Failed to apply frame filter on '{layer_name}': {expr}"}
            canvas.refresh()
            canvas.waitWhileRendering()
            frame_path = os.path.join(out_dir, f"frame_{i:04d}.png")
            canvas.saveAsImage(frame_path)
            frame_paths.append({"path": frame_path, "date": frame_date_iso})
        return {
            "success": True,
            "output_dir": out_dir,
            "frame_count": len(frame_paths),
            "frames": frame_paths,
            "note": (
                "QGIS itself doesn't encode video/GIF -- these are individual PNG frames. Assemble "
                "them yourself, e.g.: ffmpeg -framerate 4 -i frame_%04d.png -pix_fmt yuv420p "
                "animation.mp4 (run from output_dir)."
            ),
            **({"storage_note": temp_location_note(out_dir)} if temp_location_note(out_dir) else {}),
        }
    finally:
        layer.setSubsetString(original_subset)
