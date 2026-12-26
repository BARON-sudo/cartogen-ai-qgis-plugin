"""Engineering terrain and flood tools (PLAN-023 R4): extract_stream_network, calculate_hand, flood_footprint_bathtub and calculate_cut_fill.

They read a DEM stored as a file through GDAL, run the pure arithmetic of terrain_hydrology.py (known-answer tests offline) and add ordinary layers to the project. What they are
NOT is repeated in every reply: a stream network is where D8 flow accumulation passes a threshold; HAND is a terrain index; the flood footprint is a STATIC water level (no flow, no
time, no rainfall, no defences: a scenario, not a forecast and not a hydraulic simulation); depth classes are screening bands, not a regulatory hazard classification; cut and fill
needs the same datum in both surfaces and metres as the vertical unit. The DEM is read whole, so a window over MAX_CELLS cells is refused with the number to clip to.

Written without a QGIS install; tests/test_terrain_flood_tools_live.py is its first execution in CI."""
import contextlib
import os
from itertools import pairwise

from ._memory_layer import with_crs
from ...models.confidence import set_layer_confidence
from ...representation import style_profiles
from . import terrain_hydrology as th
from . import watershed_delineation as wd
from .raster_tools import _ALIGN_PARAMS, _find_layer_by_name, _grid_or_error, _with_alignment_note
from .registry import register_tool
from .spectral_index_tool import write_float_raster

try:
    from qgis.core import (QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFillSymbol, QgsGeometry, QgsLineSymbol, QgsPointXY,
                           QgsProject, QgsRasterLayer, QgsRectangle, QgsRendererCategory, QgsVectorLayer)
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

NODATA = -9999.0
_FEET = ("ft", "feet", "foot", "us survey foot", "ftus")
SCENARIO_NOTE = ("A static water level, not a forecast and not a hydraulic simulation: every cell below the level that connects to the source is flooded; there is no flow, no time, "
                 "no rainfall, no pumps or defences. Use it to ask 'what would be under water if the water stood at this level'.")
# Colours come from the one style registry (core/representation/style_profiles.py, PLAN-023 R1-7), never from this file: depth uses its Blues ramp without the palest step (so the shallowest
# class stays visible on a light base), cut and fill the PuOr ramp the registry names for the engineering profile (orange and purple, so neither is red or green), HAND Blues darkest on the stream.
# tests/test_engineering_sheet_and_looks.py keeps these tied to the registry, whose palettes tests/test_style_profiles.py checks for colour-vision safety.
DEPTH_COLOURS = tuple(c.lower() for c in style_profiles.colours("Blues")[1:])


def _read_dem(layer_name, role="dem_layer"):
    """(info dict, None) or (None, error dict) for the DEM layer named `layer_name`. See _read_dem_layer."""
    if not QGIS_AVAILABLE:
        return None, {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return None, {"error": f"Layer '{layer_name}' ({role}) not found."}
    return _read_dem_layer(layer, role)


def _read_dem_layer(layer, role="dem_layer"):
    """(info dict, None) or (None, error dict). info: array (float64, NaN = no data), gt, projection, crs, dx_m, dy_m, cell_area_m2, latitude, layer. Needs QGIS and GDAL."""
    if not isinstance(layer, QgsRasterLayer):
        return None, {"error": f"'{layer.name()}' is not a raster layer; {role} must be an elevation raster."}
    try:
        from osgeo import gdal
        import numpy as np
    except ImportError:
        return None, {"error": "GDAL or numpy is not available in this QGIS, so the DEM cannot be read."}
    gdal.UseExceptions()
    try:
        ds = gdal.Open(layer.source().split("|")[0])
    except Exception as e:
        return None, {"error": f"The DEM '{layer.name()}' could not be opened for reading ({e}). Only DEMs stored as files can be used."}
    cells = ds.RasterXSize * ds.RasterYSize
    if cells > th.MAX_CELLS:
        side = int(th.MAX_CELLS ** 0.5)
        return None, {"error": f"The DEM '{layer.name()}' has {cells:,} cells; these tools read it whole and the limit is {th.MAX_CELLS:,} (about {side} x {side}). "
                               "Clip it to the area of interest first (raster_clip) or use a coarser DEM."}
    band = ds.GetRasterBand(1)
    unit = str(band.GetUnitType() or "").strip().lower()
    if unit in _FEET:
        return None, {"error": f"The DEM '{layer.name()}' says its vertical unit is '{unit}'. These tools work in metres: convert it first (raster_calculator, multiply by 0.3048)."}
    array = band.ReadAsArray().astype(np.float64)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        array[array == nodata] = np.nan
    gt = ds.GetGeoTransform()
    geographic = layer.crs().isGeographic()
    latitude = gt[3] + gt[5] * ds.RasterYSize / 2.0
    dx_m, dy_m = wd.cell_size_metres(gt, latitude, geographic)
    return {"array": array, "gt": gt, "projection": ds.GetProjection(), "crs": layer.crs(), "dx_m": dx_m, "dy_m": dy_m, "cell_area_m2": dx_m * dy_m, "latitude": latitude,
            "layer": layer, "unit_assumed": not unit, "geographic": geographic}, None


def _cell_xy(info, row, col):
    gt = info["gt"]
    return gt[0] + (col + 0.5) * gt[1], gt[3] + (row + 0.5) * gt[5]


def _threshold_cells(threshold_cells, threshold_km2, info):
    """(cells, error text). Exactly one of the two may be given; neither means 1 km2 or 100 cells, whichever is larger."""
    if threshold_cells is not None and threshold_km2 is not None:
        return None, "Give threshold_cells or threshold_km2, not both."
    try:
        if threshold_cells is not None:
            return max(1, int(float(threshold_cells))), None
        km2 = 1.0 if threshold_km2 is None else float(threshold_km2)
    except (TypeError, ValueError):
        return None, "threshold_cells and threshold_km2 must be numbers."
    if km2 <= 0:
        return None, "threshold_km2 must be above 0."
    return max(1, round(km2 * 1e6 / info["cell_area_m2"])), None


def _add_raster(values, ok, info, name, look=None, hidden=False):
    """Adds the raster, styled on arrival and placed under the vector layers. Why (integration run of the Wadi Musa case study through the plugin's own tools, 2026-12-01): HAND arrived as QGIS's
    raw grey stretch ABOVE every vector layer, so a layout of the project showed a grey picture and hid the basin, streams, roads and buildings: the very gap output_style.py was written to close
    (a result must not arrive unstyled on top of the analysis). `look` is 'hand' or 'cut_fill'; `hidden` leaves a raster whose classes are drawn by another layer switched off."""
    path = write_float_raster(values, ok, info | {"geotransform": info["gt"]}, NODATA)
    layer = QgsRasterLayer(path, name)
    if not layer.isValid():
        with contextlib.suppress(OSError):
            os.remove(path)
        return None
    QgsProject.instance().addMapLayer(layer)
    if look:
        with contextlib.suppress(TypeError, ValueError):     # e.g. no change at all to draw: the layer stays and the result still reports the numbers
            _apply_look(layer, look)
    from .output_style import send_under_vectors
    send_under_vectors(layer)
    if hidden:
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(False)
    return layer


def _style_streams(layer):
    from qgis.core import QgsProperty, QgsSymbolLayer
    symbol = QgsLineSymbol.createSimple({"color": "0,90,170", "width": "0.5", "capstyle": "round"})
    with contextlib.suppress(Exception):          # data-defined width by order is a nicety: a plain blue line is still a stream map
        symbol.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.StrokeWidth, QgsProperty.fromExpression('0.25 + "strahler" * 0.2'))
    layer.renderer().setSymbol(symbol)
    layer.triggerRepaint()


def _geographic_point(info, lon, lat):
    """(row, col) of a WGS84 point in the DEM grid, or None when it lies outside. Needs QGIS."""
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), info["crs"], QgsProject.instance())
    p = transform.transform(QgsPointXY(float(lon), float(lat)))
    gt = info["gt"]
    col, row = int((p.x() - gt[0]) / gt[1]), int((p.y() - gt[3]) / gt[5])
    h, w = info["array"].shape
    return (row, col) if 0 <= row < h and 0 <= col < w else None


@register_tool(
    "extract_stream_network",
    "Extract the stream (drainage) network from a DEM: D8 flow directions after depression filling, then every cell that collects at least a threshold of cells upstream is "
    "channel. Adds a line layer with each reach's Strahler stream order and length, drawn thicker for higher orders. Give threshold_km2 (the upstream area that starts a stream, "
    "default 1 km2) or threshold_cells; a smaller threshold gives more, smaller channels. This is a terrain-derived network on the DEM's resolution, not a surveyed river map. "
    "The DEM must be a file in metres and at most about 630 x 630 cells (clip a bigger one first). Follow up with delineate_watershed for a basin, or calculate_hand.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "threshold_km2": {"type": "number", "description": "Upstream area in km2 that starts a stream (default 1)."},
        "threshold_cells": {"type": "integer", "description": "The same threshold in cells (give one of the two)."},
        "output_name": {"type": "string", "description": "Name of the new line layer (default 'Stream network')."}},
     "required": ["dem_layer"]},
    keywords=["stream network", "extract streams", "drainage network", "river network", "stream order", "strahler", "channel network", "flow accumulation", "streams from dem",
              "extract rivers from dem", "wadi courses", "drainage lines"],
)
def extract_stream_network(dem_layer, threshold_km2=None, threshold_cells=None, output_name=None):
    info, err = _read_dem(dem_layer)
    if err:
        return err
    cells, problem = _threshold_cells(threshold_cells, threshold_km2, info)
    if problem:
        return {"error": problem}
    try:
        prep = th.prepare(info["array"], info["dx_m"], info["dy_m"])
        channel = th.channel_mask(prep["acc"], cells)
        lines = th.stream_lines(prep, channel, info["dx_m"], info["dy_m"])
    except ValueError as e:
        return {"error": f"Stream network: {e}"}
    if not lines:
        return {"error": f"No cell collects {cells:,} cells, so there is no stream at this threshold. Use a smaller threshold_km2 (the DEM covers "
                         f"{info['array'].size * info['cell_area_m2'] / 1e6:.2f} km2)."}
    name = (output_name or "").strip() or "Stream network"
    layer = with_crs(QgsVectorLayer(f"LineString?crs={info['crs'].authid()}&field=strahler:integer&field=length_m:double&field=reach:integer", name, "memory"), info['crs'])
    feats = []
    for k, line in enumerate(lines, start=1):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(*_cell_xy(info, r, c)) for r, c in line["cells"]]))
        f.setAttributes([line["strahler"], round(line["length_m"], 1), k])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    _style_streams(layer)
    set_layer_confidence(layer, "MODELED", reason="D8 stream network from a DEM at a flow-accumulation threshold; not a surveyed river map")
    return {"success": True, "layer_name": name, "reaches": len(lines), "total_length_km": round(sum(x["length_m"] for x in lines) / 1000.0, 3),
            "max_strahler_order": max(x["strahler"] for x in lines), "threshold_cells": cells, "threshold_km2": round(cells * info["cell_area_m2"] / 1e6, 4),
            "dem": {"layer": info["layer"].name(), "cell_size_m": [round(info["dx_m"], 1), round(info["dy_m"], 1)], "vertical_unit_assumed_metres": info["unit_assumed"]},
            "limits": "Terrain-derived on the DEM's resolution: wrong where the DEM is wrong (flat ground, buildings, culverts, canals). A smaller threshold gives more channels."}


@register_tool(
    "calculate_hand",
    "Calculate HAND (Height Above Nearest Drainage): for each cell, how many metres it stands above the stream cell it drains to, using the same D8 chain and a stream threshold "
    "(threshold_km2, default 1, or threshold_cells). Adds a Float32 raster (0 on the streams, larger uphill). HAND is a TERRAIN INDEX that helps see which low ground sits next to "
    "the drainage; it is not a flood depth and not a flood forecast. Cells whose flow leaves the DEM without meeting a stream are NoData. The DEM must be a file in metres, at most "
    "about 630 x 630 cells.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "threshold_km2": {"type": "number", "description": "Upstream area in km2 that starts a stream (default 1)."},
        "threshold_cells": {"type": "integer", "description": "The same threshold in cells."},
        "output_name": {"type": "string", "description": "Name of the new raster (default 'HAND')."}},
     "required": ["dem_layer"]},
    keywords=["hand", "height above nearest drainage", "height above drainage", "relative elevation to streams", "flood prone terrain index", "low ground near streams"],
)
def calculate_hand(dem_layer, threshold_km2=None, threshold_cells=None, output_name=None):
    info, err = _read_dem(dem_layer)
    if err:
        return err
    cells, problem = _threshold_cells(threshold_cells, threshold_km2, info)
    if problem:
        return {"error": problem}
    try:
        prep = th.prepare(info["array"], info["dx_m"], info["dy_m"])
        channel = th.channel_mask(prep["acc"], cells)
        if not channel.any():
            return {"error": f"No cell collects {cells:,} cells, so there is no stream to measure from. Use a smaller threshold_km2."}
        values = th.hand(info["array"], prep, channel)
    except ValueError as e:
        return {"error": f"HAND: {e}"}
    import numpy as np
    ok = np.isfinite(values)
    name = (output_name or "").strip() or "HAND"
    layer = _add_raster(values, ok, info, name, look="hand")
    if layer is None:
        return {"error": "The HAND raster was written but could not be loaded."}
    set_layer_confidence(layer, "MODELED", reason="HAND from a D8 stream network on a DEM; a terrain index, not a flood depth")
    valid = values[ok]
    return {"success": True, "layer_name": name, "stream_cells": int(channel.sum()), "threshold_cells": cells, "valid_cells": int(ok.sum()), "no_data_cells": int(ok.size - ok.sum()),
            "value_range_m": [round(float(valid.min()), 2), round(float(valid.max()), 2)] if valid.size else None,
            "share_within_1m": round(float((valid <= 1.0).mean()), 4) if valid.size else None,
            "share_within_5m": round(float((valid <= 5.0).mean()), 4) if valid.size else None,
            "limits": "A terrain index, not a flood depth. NoData where the flow leaves the DEM before meeting a stream. Needs a vertical unit of metres (assumed when the file does not say)."}


def _sources(info, source_lat, source_lon, source_layer):
    """([(row, col)], error text). A WGS84 point, or the features of a point layer; never guessed."""
    out = []
    if source_lat is not None or source_lon is not None:
        if source_lat is None or source_lon is None:
            return None, "Give both source_lat and source_lon."
        try:
            cell = _geographic_point(info, source_lon, source_lat)
        except (TypeError, ValueError):
            return None, "source_lat and source_lon must be numbers."
        if cell is None:
            return None, "The source point lies outside the DEM."
        out.append(cell)
    if source_layer:
        layer = _find_layer_by_name(source_layer)
        if layer is None or not isinstance(layer, QgsVectorLayer):
            return None, f"Source layer '{source_layer}' was not found or is not a vector layer."
        transform = QgsCoordinateTransform(layer.crs(), info["crs"], QgsProject.instance())
        gt = info["gt"]
        h, w = info["array"].shape
        for f in layer.getFeatures():
            g = f.geometry()
            if g.isNull():
                continue
            p = transform.transform(g.centroid().asPoint())
            col, row = int((p.x() - gt[0]) / gt[1]), int((p.y() - gt[3]) / gt[5])
            if 0 <= row < h and 0 <= col < w:
                out.append((row, col))
            if len(out) >= 50:
                break
    if not out:
        return None, ("Give the flood source: source_lat and source_lon (a point in the water, such as a river or the sea), or source_layer (a point layer). A flood footprint needs "
                      "a source that the water connects to; one is never guessed.")
    return out, None


def _class_polygons(classes, info):
    """{class number: QgsGeometry} of the cells of each depth class, as unioned row runs. Needs QGIS."""
    gt = info["gt"]
    out = {}
    for k in range(1, int(classes.max()) + 1):
        rects = []
        for r, c0, c1 in wd.mask_to_row_runs(classes == k):
            left, top = gt[0] + c0 * gt[1], gt[3] + r * gt[5]
            rects.append(QgsGeometry.fromRect(QgsRectangle(left, top + gt[5], left + (c1 - c0 + 1) * gt[1], top)))
        if rects:
            out[k] = QgsGeometry.unaryUnion(rects)
    return out


def _add_depth_class_layer(classes, info, names, layer_name, suffix, reason, colours=None):
    """The class polygon layer (one category per class, `colours` or DEPTH_COLOURS, 80 % opaque, confidence MODELED). Returns (layer, {class: geometry}); shared by the bathtub footprint and the hydraulic profile (depth, hazard and agreement classes)."""
    palette = tuple(colours) if colours else DEPTH_COLOURS
    poly = with_crs(QgsVectorLayer(f"Polygon?crs={info['crs'].authid()}&field=depth_class:integer&field=label:string&field=area_km2:double", layer_name, "memory"), info['crs'])
    feats = []
    geoms = _class_polygons(classes, info)
    for k, geom in geoms.items():
        f = QgsFeature(poly.fields())
        f.setGeometry(geom)
        f.setAttributes([k, names[k - 1] if k - 1 < len(names) else str(k), round(float((classes == k).sum()) * info["cell_area_m2"] / 1e6, 5)])
        feats.append(f)
    poly.dataProvider().addFeatures(feats)
    poly.updateExtents()
    QgsProject.instance().addMapLayer(poly)
    cats = []
    for k in sorted(geoms):
        symbol = QgsFillSymbol.createSimple({"color": palette[min(k - 1, len(palette) - 1)], "outline_style": "no"})
        cats.append(QgsRendererCategory(k, symbol, f"{names[k - 1] if k - 1 < len(names) else k}  ({suffix})"))
    poly.setRenderer(QgsCategorizedSymbolRenderer("depth_class", cats))
    poly.setOpacity(0.8)
    poly.triggerRepaint()
    set_layer_confidence(poly, "MODELED", reason=reason)
    return poly, geoms


@register_tool(
    "flood_footprint_bathtub",
    "Make a STATIC flood footprint ('bathtub'): every DEM cell below water_level_m (metres, in the DEM's own height datum) that is connected to a flood source is flooded, with its "
    "depth = level minus ground height. The source is a point in the water (source_lat and source_lon) or a point layer (source_layer); it is never guessed. Adds a depth raster and "
    "a polygon layer of depth classes (Low under 0.5 m, Moderate 0.5 to 1.5, High 1.5 to 2.5, Very high 2.5 and more, or your depth_class_edges_m), named as a scenario. This is a "
    "scenario, not a forecast and not a hydraulic simulation: no flow, no time, no rainfall, no defences; separate pools below the level that do not connect to the source are left "
    "out and counted. The DEM must be a file in metres, at most about 630 x 630 cells. Tell the user the level is a scenario and which datum the DEM uses.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "water_level_m": {"type": "number", "description": "The static water level in metres, in the same height datum as the DEM."},
        "source_lat": {"type": "number", "description": "Latitude (WGS84) of a point in the water the flood comes from."},
        "source_lon": {"type": "number", "description": "Longitude (WGS84) of that point."},
        "source_layer": {"type": "string", "description": "Or the name of a point layer whose features are the sources (at most 50)."},
        "connectivity": {"type": "integer", "enum": [4, 8], "description": "Cell connectivity for spreading (default 8)."},
        "depth_class_edges_m": {"type": "array", "items": {"type": "number"}, "description": "Increasing depth class limits in metres (default 0.5, 1.5, 2.5)."},
        "scenario_name": {"type": "string", "description": "A name for the scenario, used in the layer names (default 'level <x> m')."}},
     "required": ["dem_layer", "water_level_m"]},
    keywords=["flood footprint", "bathtub flood", "flood extent", "flood scenario", "inundation", "flood depth", "if the water rises", "water level scenario", "flood hazard classes",
              "flood hazard map", "sea level rise", "static flood"],
)
def flood_footprint_bathtub(dem_layer, water_level_m, source_lat=None, source_lon=None, source_layer=None, connectivity=8, depth_class_edges_m=None, scenario_name=None):
    try:
        level = float(water_level_m)
    except (TypeError, ValueError):
        return {"error": "water_level_m must be a number (metres, in the DEM's own height datum)."}
    info, err = _read_dem(dem_layer)
    if err:
        return err
    sources, problem = _sources(info, source_lat, source_lon, source_layer)
    if problem:
        return {"error": problem}
    edges = depth_class_edges_m if depth_class_edges_m else th.DEPTH_EDGES_M
    import numpy as np
    try:
        result = th.bathtub(info["array"], level, sources, int(connectivity))
        classes = th.depth_classes(result["depth"], result["flooded"], edges)
    except ValueError as e:
        return {"error": f"Flood footprint: {e}"}
    flooded = result["flooded"]
    scenario = (scenario_name or "").strip() or f"level {level:g} m"
    if not flooded.any():
        return {"success": True, "flooded_cells": 0, "message": f"Nothing is flooded at {level:g} m from the given source(s): the source cell is not below that level"
                f"{' (' + str(len(result['dry_sources'])) + ' source(s) dry)' if result['dry_sources'] else ''}. Check the level and the source point, and that the DEM uses the same datum.",
                "scenario": SCENARIO_NOTE}
    ok = np.ones(flooded.shape, dtype=bool)
    depth_values = np.where(flooded, result["depth"], NODATA).astype(np.float32)
    depth_layer = _add_raster(depth_values, flooded | ~ok, info, f"Flood depth (scenario {scenario})", hidden=True)   # the classes polygons below carry the look
    if depth_layer is None:
        return {"error": "The depth raster was written but could not be loaded."}
    set_layer_confidence(depth_layer, "MODELED", reason="Static bathtub scenario on a DEM; not a forecast and not a hydraulic simulation")
    names = list(th.DEPTH_CLASS_NAMES) if tuple(float(e) for e in edges) == th.DEPTH_EDGES_M else \
        [f"Under {float(edges[0]):g} m"] + [f"{float(a):g} to {float(b):g} m" for a, b in pairwise(edges)] + [f"{float(edges[-1]):g} m and more"]
    poly_name = f"Flood depth classes (scenario {scenario})"
    _poly, geoms = _add_depth_class_layer(classes, info, names, poly_name, "scenario", "Static bathtub scenario on a DEM; not a forecast and not a hydraulic simulation")
    area_km2 = float(flooded.sum()) * info["cell_area_m2"] / 1e6
    out = {"success": True, "layers_added": [depth_layer.name(), poly_name], "scenario": SCENARIO_NOTE, "water_level_m": level, "flooded_cells": int(flooded.sum()),
           "flooded_area_km2": round(area_km2, 4), "max_depth_m": round(float(result["depth"][flooded].max()), 2), "mean_depth_m": round(float(result["depth"][flooded].mean()), 2),
           "area_by_class_km2": {names[k - 1] if k - 1 < len(names) else str(k): round(float((classes == k).sum()) * info["cell_area_m2"] / 1e6, 4) for k in sorted(geoms)},
           "excluded_pools": {"cells": result["excluded_cells"], "components": result["excluded_components"],
                              "note": "Cells below the level that do NOT connect to the source (a basin behind a ridge) are not flooded."},
           "sources_used": len(sources) - len(result["dry_sources"]), "dry_sources": len(result["dry_sources"]),
           "dem": {"layer": info["layer"].name(), "cell_size_m": [round(info["dx_m"], 1), round(info["dy_m"], 1)], "vertical_unit_assumed_metres": info["unit_assumed"]},
           "limits": "Screening depth classes, not a regulatory hazard classification. The level is in the DEM's own datum (check it against the gauge datum). A DEM of ~30 m "
                     "includes buildings and trees and misses culverts and defences."}
    if result["dry_sources"]:
        out["warnings"] = [f"{len(result['dry_sources'])} source point(s) were not below the level and flooded nothing."]
    return out


@register_tool(
    "calculate_cut_fill",
    "Calculate cut and fill volumes between two DEMs (a before and an after surface, for example existing ground and a design grade): per-cell difference = after minus before, "
    "FILL where after is higher, CUT where lower, volumes in m3 (cell area x height difference) and the net. Adds a Float32 difference raster (positive = fill). Optional "
    "boundary_layer (a polygon layer) limits the volumes to cells inside it. Both surfaces must share one grid (or pass align_to_first) and use metres and the SAME height datum; "
    "the tool cannot check the datum, so say it in the answer. Cells with no data in either surface are left out and counted.",
    {"type": "object", "properties": {
        "dem_before": {"type": "string", "description": "Name of the existing-ground DEM layer (metres)."},
        "dem_after": {"type": "string", "description": "Name of the design or later DEM layer (metres)."},
        "boundary_layer": {"type": "string", "description": "Optional polygon layer limiting the volumes."},
        "output_name": {"type": "string", "description": "Name of the difference raster (default 'Cut and fill')."},
        **_ALIGN_PARAMS},
     "required": ["dem_before", "dem_after"]},
    keywords=["cut and fill", "cut fill", "earthworks volume", "excavation volume", "difference between two dems", "volume change", "dem of difference", "fill volume", "cut volume"],
)
def calculate_cut_fill(dem_before, dem_after, boundary_layer=None, output_name=None, align_to_first=False, resampling="bilinear"):
    layer_a, layer_b = _find_layer_by_name(dem_before), _find_layer_by_name(dem_after)
    if layer_a is None:
        return {"error": f"Layer '{dem_before}' (dem_before) not found."}
    if layer_b is None:
        return {"error": f"Layer '{dem_after}' (dem_after) not found."}
    used, grid_error, align_note = _grid_or_error([layer_a, layer_b], align_to_first, resampling)
    if grid_error:
        return {"error": grid_error}
    info_a, err = _read_dem_layer(used[0], "dem_before")
    if err:
        return err
    info_b, err = _read_dem_layer(used[1], "dem_after")
    if err:
        return err
    if info_a["array"].shape != info_b["array"].shape:
        return {"error": "The two DEMs are not on the same grid. Pass align_to_first=true to resample the second onto the first."}
    import numpy as np
    mask = None
    if boundary_layer:
        bl = _find_layer_by_name(boundary_layer)
        if bl is None or not isinstance(bl, QgsVectorLayer):
            return {"error": f"Boundary layer '{boundary_layer}' was not found or is not a vector layer."}
        mask = _mask_from_polygons(bl, info_a)
        if not mask.any():
            return {"error": "No cell of the DEM lies inside the boundary layer."}
    try:
        result = th.cut_fill(info_a["array"], info_b["array"], info_a["cell_area_m2"], mask)
    except ValueError as e:
        return {"error": f"Cut and fill: {e}"}
    diff = result["diff"]
    ok = np.isfinite(diff)
    name = (output_name or "").strip() or "Cut and fill"
    layer = _add_raster(np.where(ok, diff, 0.0), ok, info_a, name, look="cut_fill")
    if layer is None:
        return {"error": "The difference raster was written but could not be loaded."}
    out = {"success": True, "layer_name": name, "fill_m3": round(result["fill_m3"], 1), "cut_m3": round(result["cut_m3"], 1), "net_m3": round(result["net_m3"], 1),
           "fill_area_m2": round(result["fill_area_m2"], 1), "cut_area_m2": round(result["cut_area_m2"], 1), "cells_used": result["cells_used"], "cells_left_out": result["cells_left_out"],
           "cell_size_m": [round(info_a["dx_m"], 1), round(info_a["dy_m"], 1)],
           "sign": "Positive = after is higher (fill), negative = after is lower (cut). Net = fill minus cut.",
           "limits": "Both surfaces are taken to be in metres and the same height datum (not checkable here). A volume is only as good as the DEMs: a ~30 m surface model is for screening, "
                     "not for pay quantities."}
    return _with_alignment_note(out, align_note)


def _mask_from_polygons(vector_layer, info):
    """Boolean array: cell centres inside any feature of `vector_layer` (reprojected to the DEM's CRS). Needs QGIS."""
    import numpy as np
    transform = QgsCoordinateTransform(vector_layer.crs(), info["crs"], QgsProject.instance())
    union = QgsGeometry.unaryUnion([f.geometry() for f in vector_layer.getFeatures() if not f.geometry().isNull()])
    union.transform(transform)
    h, w = info["array"].shape
    mask = np.zeros((h, w), dtype=bool)
    box = union.boundingBox()
    gt = info["gt"]
    c0, c1 = max(0, int((box.xMinimum() - gt[0]) / gt[1])), min(w - 1, int((box.xMaximum() - gt[0]) / gt[1]))
    r0, r1 = max(0, int((box.yMaximum() - gt[3]) / gt[5])), min(h - 1, int((box.yMinimum() - gt[3]) / gt[5]))
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            x, y = _cell_xy(info, r, c)
            if union.contains(QgsGeometry.fromPointXY(QgsPointXY(x, y))):          # (a geometry engine over a temporary crashed QGIS 4.2.2 here)
                mask[r, c] = True
    return mask


MAX_VIEW_DISTANCE_M = 50_000.0


@register_tool(
    "viewshed_analysis",
    "Work out what can be seen from a point: a viewshed on a DEM using GDAL's own viewshed (line of sight over the terrain). Give the observer as observer_lat and observer_lon "
    "(WGS84, inside the DEM), observer_height_m (eye height above the ground, default 1.7), target_height_m (height of the thing to be seen, default 0) and max_distance_m (how far "
    "to look, default 5000, at most 50000). Adds a raster of visible cells and reports the visible area. The DEM is bare terrain or a surface model as supplied: it does not know "
    "about buildings or trees unless it is a surface model, and curvature of the earth and refraction are GDAL's defaults. The DEM must be a file in metres, at most about 630 x 630 cells.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "observer_lat": {"type": "number", "description": "Latitude (WGS84) of the observer."},
        "observer_lon": {"type": "number", "description": "Longitude (WGS84) of the observer."},
        "observer_height_m": {"type": "number", "description": "Eye height above the ground in metres (default 1.7)."},
        "target_height_m": {"type": "number", "description": "Height of the target above the ground in metres (default 0)."},
        "max_distance_m": {"type": "number", "description": "How far to look in metres (default 5000, at most 50000)."},
        "output_name": {"type": "string", "description": "Name of the new raster (default 'Viewshed')."}},
     "required": ["dem_layer", "observer_lat", "observer_lon"]},
    keywords=["viewshed", "line of sight", "what can be seen from", "visibility analysis", "intervisibility", "visible area from a point", "observation post visibility",
              "can see from here", "view analysis"],
)
def viewshed_analysis(dem_layer, observer_lat, observer_lon, observer_height_m=1.7, target_height_m=0.0, max_distance_m=5000.0, output_name=None):
    try:
        eye, target, reach = float(observer_height_m), float(target_height_m), float(max_distance_m)
    except (TypeError, ValueError):
        return {"error": "observer_height_m, target_height_m and max_distance_m must be numbers."}
    if eye < 0 or target < 0:
        return {"error": "observer_height_m and target_height_m cannot be negative."}
    if not 0 < reach <= MAX_VIEW_DISTANCE_M:
        return {"error": f"max_distance_m must be above 0 and at most {MAX_VIEW_DISTANCE_M:,.0f}."}
    info, err = _read_dem(dem_layer)
    if err:
        return err
    try:
        cell = _geographic_point(info, observer_lon, observer_lat)
    except (TypeError, ValueError):
        return {"error": "observer_lat and observer_lon must be numbers."}
    if cell is None:
        return {"error": "The observer lies outside the DEM."}
    import tempfile
    try:
        import processing
        import numpy as np
        from osgeo import gdal
    except ImportError:
        return {"error": "QGIS's Processing plugin or GDAL is not loaded in this session, so the viewshed cannot run."}
    fd, path = tempfile.mkstemp(suffix=".tif")
    os.close(fd)
    x, y = _cell_xy(info, cell[0], cell[1])
    try:
        processing.run("gdal:viewshed", {"INPUT": info["layer"], "BAND": 1, "OBSERVER": f"{x},{y} [{info['crs'].authid()}]", "OBSERVER_HEIGHT": eye, "TARGET_HEIGHT": target,
                                         "MAX_DISTANCE": reach, "OPTIONS": "", "EXTRA": "", "OUTPUT": path})
    except Exception as e:
        with contextlib.suppress(OSError):
            os.remove(path)
        return {"error": f"The viewshed could not be calculated: {e}"}
    ds = gdal.Open(path)
    seen = ds.GetRasterBand(1).ReadAsArray() == 255
    ds = None
    name = (output_name or "").strip() or "Viewshed"
    layer = QgsRasterLayer(path, name)
    if not layer.isValid():
        return {"error": f"The viewshed was written but could not be loaded: {path}"}
    QgsProject.instance().addMapLayer(layer)
    with contextlib.suppress(Exception):          # a paletted look (visible = blue, hidden = clear) is a nicety: the raster is already a valid result
        from qgis.core import QgsPalettedRasterRenderer
        from qgis.PyQt.QtGui import QColor
        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, [QgsPalettedRasterRenderer.Class(255, QColor(43, 140, 190, 170), "Visible"),
                                                                              QgsPalettedRasterRenderer.Class(0, QColor(0, 0, 0, 0), "Not visible")]))
        layer.triggerRepaint()
    set_layer_confidence(layer, "MODELED", reason="GDAL viewshed on a DEM; line of sight over the terrain model only")
    cells = int(np.count_nonzero(seen))
    return {"success": True, "layer_name": name, "visible_cells": cells, "visible_area_km2": round(cells * info["cell_area_m2"] / 1e6, 4),
            "observer": {"lat": float(observer_lat), "lon": float(observer_lon), "height_m": eye}, "target_height_m": target, "max_distance_m": reach,
            "dem": {"layer": info["layer"].name(), "cell_size_m": [round(info["dx_m"], 1), round(info["dy_m"], 1)], "vertical_unit_assumed_metres": info["unit_assumed"]},
            "limits": "Line of sight over the DEM as supplied: a bare-earth model ignores buildings and trees, a surface model includes them. Curvature and refraction are GDAL's defaults."}


def _style_subbasins(layer):
    layer.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "120,180,220,70", "outline_color": "0,0,0", "outline_width": "0.5"}))
    layer.triggerRepaint()


@register_tool(
    "delineate_subbasins",
    "Divide the ground of a DEM into sub-basins, one for every stream reach (the reaches of extract_stream_network at the same threshold): each cell goes to the reach its water "
    "drains into. Adds a polygon layer with the reach number, its Strahler order, the sub-basin area in km2 and the reach length. Use it for 'all the watersheds of this area' "
    "(several basins at once); delineate_watershed makes the one basin above a chosen outlet and its peak-flow numbers. Give threshold_km2 (default 1) or threshold_cells; a smaller "
    "threshold gives more, smaller sub-basins. Ground whose water leaves the DEM without meeting a stream belongs to no sub-basin. D8 on the DEM's resolution, not a surveyed "
    "catchment map; the DEM must be a file in metres, at most about 630 x 630 cells.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "threshold_km2": {"type": "number", "description": "Upstream area in km2 that starts a stream (default 1)."},
        "threshold_cells": {"type": "integer", "description": "The same threshold in cells."},
        "output_name": {"type": "string", "description": "Name of the polygon layer (default 'Sub-basins')."}},
     "required": ["dem_layer"]},
    keywords=["sub-basins", "subbasins", "sub catchments", "all the watersheds", "several watersheds", "basins of the area", "catchments of the streams", "watersheds of the area",
              "drainage basins map", "delineate watersheds"],
)
def delineate_subbasins(dem_layer, threshold_km2=None, threshold_cells=None, output_name=None):
    info, err = _read_dem(dem_layer)
    if err:
        return err
    cells, problem = _threshold_cells(threshold_cells, threshold_km2, info)
    if problem:
        return {"error": problem}
    try:
        prep = th.prepare(info["array"], info["dx_m"], info["dy_m"])
        channel = th.channel_mask(prep["acc"], cells)
        lines = th.stream_lines(prep, channel, info["dx_m"], info["dy_m"])
        if not lines:
            return {"error": f"No cell collects {cells:,} cells, so there are no streams and so no sub-basins at this threshold. Use a smaller threshold_km2."}
        labels = th.subbasin_labels(prep, channel, lines)
    except ValueError as e:
        return {"error": f"Sub-basins: {e}"}
    import numpy as np
    gt = info["gt"]
    name = (output_name or "").strip() or "Sub-basins"
    layer = with_crs(QgsVectorLayer(f"Polygon?crs={info['crs'].authid()}&field=reach:integer&field=strahler:integer&field=area_km2:double&field=reach_length_m:double", name, "memory"), info['crs'])
    feats, areas = [], []
    for k, line in enumerate(lines, start=1):
        mask = labels == k
        if not mask.any():
            continue
        rects = []
        for r, c0, c1 in wd.mask_to_row_runs(mask):
            left, top = gt[0] + c0 * gt[1], gt[3] + r * gt[5]
            rects.append(QgsGeometry.fromRect(QgsRectangle(left, top + gt[5], left + (c1 - c0 + 1) * gt[1], top)))
        area = float(mask.sum()) * info["cell_area_m2"] / 1e6
        areas.append(area)
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.unaryUnion(rects))
        f.setAttributes([k, line["strahler"], round(area, 5), round(line["length_m"], 1)])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    _style_subbasins(layer)
    set_layer_confidence(layer, "MODELED", reason="D8 sub-basins, one per stream reach, from a DEM; not a surveyed catchment map")
    unassigned = int(((labels == 0) & ~prep["nodata"]).sum())
    return {"success": True, "layer_name": name, "sub_basins": len(feats), "total_area_km2": round(float(np.sum(areas)), 4),
            "largest_km2": round(max(areas), 4), "smallest_km2": round(min(areas), 5), "threshold_cells": cells, "threshold_km2": round(cells * info["cell_area_m2"] / 1e6, 4),
            "ground_in_no_sub_basin_km2": round(unassigned * info["cell_area_m2"] / 1e6, 4),
            "dem": {"layer": info["layer"].name(), "cell_size_m": [round(info["dx_m"], 1), round(info["dy_m"], 1)], "vertical_unit_assumed_metres": info["unit_assumed"]},
            "limits": "D8 on the DEM's resolution: one sub-basin per stream reach, so the number and size depend on the threshold. Ground whose water leaves the DEM without meeting a "
                      "stream is in no sub-basin. Not a surveyed catchment map. For the basin above one chosen outlet with peak-flow numbers use delineate_watershed."}


def cut_fill_ramp_items(limit):
    """[(value, hex colour, label)] for the cut-and-fill ramp, symmetric about 0: cut in orange, fill in purple, 0 near white (the registry's PuOr, the engineering profile's choice). `limit` is the larger of |min| and |max|. Pure."""
    m = float(limit)
    if not m > 0:
        raise ValueError("there is no change to draw: the largest cut or fill is 0.")
    c = [x.lower() for x in style_profiles.colours("PuOr")]
    return [(-m, c[0], f"cut {m:g} m"), (-m / 2, c[1], f"cut {m / 2:g} m"), (0.0, c[2], "no change"), (m / 2, c[3], f"fill {m / 2:g} m"), (m, c[4], f"fill {m:g} m")]


def hand_ramp_items(limit):
    """[(value, hex colour, label)] for HAND: the registry's Blues, darkest on the stream, fading to the palest step at `limit` metres above the drainage. Pure."""
    m = float(limit)
    if not m > 0:
        raise ValueError("the HAND ramp needs a limit above 0 m.")
    c = [x.lower() for x in reversed(style_profiles.colours("Blues"))]
    return [(0.0, c[0], "on the stream"), (m * 0.1, c[1], f"{m * 0.1:g} m above"), (m * 0.3, c[2], f"{m * 0.3:g} m above"), (m * 0.6, c[3], f"{m * 0.6:g} m above"),
            (m, c[4], f"{m:g} m and more above")]


def _apply_look(layer, look, limit_m=None):
    """Draws the engineering look on a raster layer: (limit, items) or raises ValueError/TypeError. Needs QGIS."""
    from qgis.core import Qgis, QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer
    from qgis.PyQt.QtGui import QColor
    if limit_m is not None:
        limit = float(limit_m)
    elif look == "hand":
        limit = 15.0
    else:
        stats = layer.dataProvider().bandStatistics(1, Qgis.RasterBandStatistic.All)
        limit = max(abs(stats.minimumValue), abs(stats.maximumValue))
    items = cut_fill_ramp_items(limit) if look == "cut_fill" else hand_ramp_items(limit)
    ramp = QgsColorRampShader(items[0][0], items[-1][0])
    ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), label) for v, c, label in items])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader))
    layer.triggerRepaint()
    return limit, items


@register_tool(
    "apply_engineering_look",
    "Give an engineering result its drawing look: look='cut_fill' draws a cut and fill raster (calculate_cut_fill) with a diverging ramp centred on zero (cut in reds, fill in blues, no "
    "change white) and a legend that says cut and fill in metres; look='hand' draws a HAND raster (calculate_hand) in blues from the stream (dark) to pale at limit_m metres above it "
    "(default 15). Contours get their engineering look from generate_contours with index_every (index lines heavier). This only changes how the layer is drawn, not its values.",
    {"type": "object", "properties": {
        "layer_name": {"type": "string", "description": "The cut and fill or HAND raster layer."},
        "look": {"type": "string", "enum": ["cut_fill", "hand"], "description": "Which engineering look."},
        "limit_m": {"type": "number", "description": "look='hand': the height above drainage drawn palest (default 15). look='cut_fill': the symmetric limit (default: the larger of the largest cut and fill)."}},
     "required": ["layer_name", "look"]},
    keywords=["engineering look", "cut fill colours", "diverging ramp", "style cut and fill", "style hand", "colour the cut and fill", "earthworks colours"],
)
def apply_engineering_look(layer_name, look, limit_m=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        return {"error": f"Layer '{layer_name}' not found."}
    if not isinstance(layer, QgsRasterLayer):
        return {"error": f"'{layer_name}' is not a raster layer; the {look} look is for the raster that calculate_{'cut_fill' if look == 'cut_fill' else 'hand'} makes."}
    if look not in ("cut_fill", "hand"):
        return {"error": "look must be 'cut_fill' or 'hand'."}
    try:
        limit, items = _apply_look(layer, look, limit_m)
    except (TypeError, ValueError) as e:
        return {"error": f"{look} look: {e}"}
    return {"success": True, "layer_name": layer_name, "look": look, "ramp_limit_m": limit, "legend": [label for _v, _c, label in items],
            "note": ("Cut in orange, fill in purple, no change white, symmetric about zero (the style registry's PuOr)." if look == "cut_fill" else "Blue is on the stream; the palest colour is at the limit or higher.")}
