"""delineate_watershed: the measuring step of a hydrology request (showcase S1), on a DEM already in the project.

The owner's request -- "determine watershed area, stream length, H, slope, return period 20 year, intensity, Tc and peak flow at this location
32°01'47.39"N, 35°48'21.00"E" -- needs a basin before any of those numbers exist. This tool reads the DEM around the outlet, runs the D8
delineation in watershed_delineation.py (tested offline on synthetic terrain), adds the basin, longest flow path and outlet to the project, and
returns every measured number plus the next step. It then hands over to the existing calculate_rational_watershed_peak_flow, which still refuses
guessed rainfall intensity or runoff coefficient: those are design inputs the user (or the local drainage standard) must supply, and this tool
tells the user exactly which and shows textbook reference ranges for C without applying them.

Limits, stated in every reply: D8 on a surface model of about 30 m (it includes buildings and trees), constant cell size over the window, the
outlet is moved onto the derived channel within the snap distance, and a basin touching the DEM edge may be truncated. The QGIS-facing part was
written without a QGIS install and is exercised by tests/test_watershed_tools_live.py (first CI run = first execution).
"""
import re

from ._memory_layer import with_crs
from ...models.confidence import set_layer_confidence
from . import watershed_delineation as wd
from .engineering_tools import KIRPICH_CALIBRATION_AREA_KM2, RATIONAL_AREA_LIMIT_KM2, kirpich_tc_minutes, parse_location_text
from .registry import register_tool

try:
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer,
                           QgsVectorLayer)
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

MAX_CELLS = 400_000          # the pure-Python depression fill takes a few seconds at this size; larger windows are refused, not attempted
MAX_RADIUS_KM = 15.0           # the largest FIRST window the caller may ask for; the window then grows by itself up to GROWTH_MAX_KM
GROWTH_MAX_KM = 40.0

# Textbook ranges for the Rational Method runoff coefficient (ASCE / FHWA HDS-2 style tables). Shown to help the user CHOOSE; never applied.
REFERENCE_C_RANGES = {
    "pavement and roofs (asphalt, concrete, roofs)": "0.70-0.95",
    "business / commercial areas": "0.50-0.95",
    "dense residential": "0.40-0.75",
    "single-family residential": "0.30-0.50",
    "industrial": "0.50-0.90",
    "parks, cemeteries, playgrounds": "0.10-0.35",
    "bare or cultivated rural ground": "0.20-0.50",
    "pasture, scrub, forest": "0.10-0.40",
}


def largest_radius_km(dx_m, dy_m, max_cells=MAX_CELLS):
    """The biggest radius_km whose square window (2 * half + 1 cells a side, as delineate_watershed builds it) stays within `max_cells`,
    rounded down to 0.1 km and never below 0.1. Pure.

    Why: row C19 of the 2026-11-20 live run asked for a window of 1,100,143 cells and was told only "use a smaller radius_km", so the model
    guessed, failed again or gave up and the reply and the layers disagreed. The refusal now names the radius that fits this DEM."""
    half = max(int((max_cells ** 0.5 - 1) // 2), 5)
    return max(int(half * min(dx_m, dy_m) / 100.0) / 10.0, 0.1)


def parse_outlet(location=None, lat=None, lon=None):
    """((lon, lat), error) from a DMS string, a 'lat, lon' decimal string, or lat / lon numbers. Pure."""
    if location:
        text = str(location)
        try:
            return parse_location_text(text), None
        except ValueError:
            pass
        m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*$", text)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
        else:
            return None, "The location could not be read. Give degrees-minutes-seconds with N/S/E/W, or 'latitude, longitude' in decimal degrees."
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, "Give a location (DMS or 'lat, lon') or lat and lon as numbers."
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, "Latitude must be within +-90 and longitude within +-180."
    return (lon, lat), None


def design_inputs_needed(tc_minutes, return_period_years):
    """What the user must supply before a peak flow can be computed. Pure."""
    period = f"{return_period_years:g}-year" if return_period_years else "design-return-period"
    return {
        "rainfall_intensity": f"The {period} rainfall intensity in mm/h from the LOCAL IDF curve, read at a duration equal to Tc ({tc_minutes:.1f} min), with the "
                              "source (station, curve, publication and date).",
        "runoff_coefficient": "A Rational Method runoff coefficient C justified for this catchment's land cover, or tell me the land cover and I will list "
                              "the usual range for you to confirm.",
        "reference_c_ranges_not_applied": REFERENCE_C_RANGES,
        "reference_note": "General textbook ranges, shown only to help you choose; confirm against the governing local drainage standard.",
    }


def next_step_text(closed):
    """What the model is told to do next. A basin that did not close is never fed into a peak-flow calculation: its numbers are minimums, or (a flat or internally drained
    valley) can be far off in either direction (2026-12-04 portability study, Arizona: 562 km2 against a published 106 km2, the basin never closed). Pure."""
    if not closed:
        return ("The basin was NOT confirmed whole, so do NOT compute a peak flow from these numbers. Tell the user the area is not reliable, why (see the warnings and the window attempts), "
                "and offer: a larger DEM (fetch_dem with a bigger radius_km), a different outlet on the main stem, or a basin boundary or area they already have. "
                "Flat or internally drained ground (valleys, playas, spring-fed basins) is where D8 on a surface model fails most.")
    return ("Ask the user for the two design inputs above (once), then call calculate_rational_watershed_peak_flow with these exact "
            "measurements: area_km2, flow_length_km, upstream_elevation_m, outlet_elevation_m, return_period_years, plus their intensity "
            "(read at Tc), its duration, its source and C. Then present: the measurements, the equations, the inputs with their sources, "
            "the warnings, and the map layers.")


FEW_ANALYSIS_CELLS = 1000          # PLAN-077 step 7 (rule R2, fixed 2026-12-09 before the change): fewer cells than this, in a coarsened window, is not a trustworthy basin
COARSENED_AT_LEAST = 2             # a window analysed at the DEM's own resolution (factor 1) is never judged by this rule: a small catchment is legitimate there


def few_analysis_cells(result):
    """True when the window had to be coarsened (analysis cells at least COARSENED_AT_LEAST times the DEM's) and the basin spans fewer than FEW_ANALYSIS_CELLS analysis cells. Pure.

    Why: of 107 saved portability stations, the five basins below 1,000 analysis cells in a coarsened window were all wrong (South Carolina 021473428 closed at 1.89 km2 against
    76.9 published, 7 km from USGS's own outline) and the smallest passing basin had 3,742 cells. A boundary drawn on a few hundred 100 m cells is not a survey, and the usual
    "closed" test cannot tell it from a real small catchment. Not a measurement of the basin's true size: a statement that this one cannot be trusted."""
    if (result.get("resample_factor") or 1) < COARSENED_AT_LEAST:
        return False
    cell = result.get("analysis_cell_m")
    area = result.get("area_km2")
    if not cell or not area or cell[0] <= 0 or cell[1] <= 0:
        return False
    return area * 1e6 / (cell[0] * cell[1]) < FEW_ANALYSIS_CELLS


def window_warnings(result):
    """Plain statements about how the window was chosen: whether the basin closed, and whether the cells were coarsened to fit. Pure."""
    growth, out = result.get("growth") or {}, []
    if not growth.get("closed"):
        out.append("The basin was NOT confirmed whole: " + str(growth.get("limit") or "the window could not be grown further") + ". Treat the area, flow length and H as minimums.")
    if result.get("resample_factor", 1) > 1:
        cell = result["analysis_cell_m"]
        out.append(f"To keep the window inside the {MAX_CELLS:,}-cell limit the DEM was averaged to {min(cell):.0f} m cells (coarsened {result['resample_factor']} times); "
                   "the boundary and the flow path are less precise than at the DEM's own resolution.")
    if few_analysis_cells(result):
        cells = result["area_km2"] * 1e6 / (result["analysis_cell_m"][0] * result["analysis_cell_m"][1])
        out.append(f"The basin spans only about {cells:,.0f} of those coarsened cells (fewer than {FEW_ANALYSIS_CELLS:,}): its boundary is not reliable and it may be the wrong stream. "
                   "In saved checks, basins this small on a coarsened window were wrong every time. Do not use the area; give a smaller DEM radius_km so the window is not coarsened, "
                   "or give reference_area_km2 if you know the catchment's area.")
    return out


def hydrology_warnings(result, dem_resolution_m):
    out = []
    area = result["area_km2"]
    if result["touches_dem_edge"]:
        out.append("The basin reaches the edge of the DEM window, so it may be cut off: the area, flow length and H are minimums. Fetch a larger DEM "
                   "(radius_km) and run again.")
    if not result["snapped_to_channel"]:
        out.append("No drainage channel was found within the snap distance: the outlet sits on the best candidate cell, not a clear stream. Check the "
                   "outlet position on the map.")
    if result["snap_moved_m"] > 150:
        out.append(f"The outlet was moved {result['snap_moved_m']:.0f} m onto the derived channel; confirm it is the intended location.")
    check = result.get("outlet_check") or {}
    at = check.get("confluence_at_outlet")
    if at:
        out.append(f"The outlet sits on a confluence: {at['branches']} branches meet there, and the largest carries {at['largest_branch_km2']} km2 of the {at['outlet_area_km2']} km2 "
                   f"reported. One cell upstream on the main stem the basin is {at['largest_branch_km2']} km2 (the other branches add {at['other_branches_km2']} km2). Say which "
                   "basin you mean and move the outlet, or give a point on the main stem above or below the junction.")
    up = check.get("confluence_upstream")
    if up:
        out.append(f"A confluence lies {up['distance_m']:.0f} m above the outlet: the main stem just above it drains {up['largest_branch_km2']} km2, and the other {up['branches'] - 1} branch(es) add "
                   f"{up['other_branches_km2']} km2, so the {up['outlet_area_km2']} km2 reported includes a tributary. If you meant the main stem alone, move the outlet up above the junction "
                   f"({up['largest_branch_km2']} km2); if you meant the whole catchment, the outlet is right.")
    down_jump = check.get("confluence_downstream")
    if down_jump:
        out.append(f"A tributary joins {down_jump['distance_m']:.0f} m below the outlet: the basin grows from {down_jump['outlet_area_km2']} km2 to {down_jump['area_there_km2']} km2 "
                   "there, so a small shift of the outlet changes the basin a lot. Confirm the outlet position.")
    if area > RATIONAL_AREA_LIMIT_KM2:
        out.append(f"The basin is {area:.2f} km2, above the {RATIONAL_AREA_LIMIT_KM2} km2 limit usually quoted for the Rational Method (FHWA HDS-4); treat "
                   "the discharge as a rough screening value or use a method suited to larger catchments.")
    if area > KIRPICH_CALIBRATION_AREA_KM2:
        out.append(f"Kirpich's time of concentration was fitted to basins up to about {KIRPICH_CALIBRATION_AREA_KM2} km2; this basin is larger.")
    if result["H_m"] <= 0:
        out.append("The longest flow path has no elevation drop in the DEM (flat or noisy terrain): the slope and Tc cannot be computed.")
    out.append(f"The DEM is a surface model of about {dem_resolution_m:.0f} m (it includes buildings and trees); D8 flow directions on it are an estimate, "
               "not a survey.")
    return out


BURN_DEPTH_DEFAULT_M = 5.0      # about the stated vertical error of the Copernicus GLO-30 DEM (under 4 m, 90 percent): a cut smaller than the DEM noise does not hold a channel, a far larger one carves valleys that are not there
BURN_DEPTH_MAX_M = 50.0


def _stream_reader(stream_layer, dem_layer, gt, size, gdal, ogr):
    """(read_streams, feature_count, error): a function that rasterises the project's stream lines onto any DEM window, or an error text.

    Lines are reprojected to the DEM's CRS and rasterised with ALL_TOUCHED so a diagonal line leaves no gaps a D8 path could slip through."""
    from qgis.core import QgsFeatureRequest, QgsWkbTypes
    if QgsWkbTypes.geometryType(stream_layer.wkbType()) != QgsWkbTypes.GeometryType.LineGeometry:
        return None, 0, f"The stream layer '{stream_layer.name()}' is not a line layer (it has {QgsWkbTypes.displayString(stream_layer.wkbType())} geometry)."
    to_dem = QgsCoordinateTransform(stream_layer.crs(), dem_layer.crs(), QgsProject.instance())
    to_lines = QgsCoordinateTransform(dem_layer.crs(), stream_layer.crs(), QgsProject.instance())
    request = QgsFeatureRequest().setFilterRect(to_lines.transformBoundingBox(dem_layer.extent()))
    mem = ogr.GetDriverByName("Memory").CreateDataSource("streams")
    from osgeo import osr
    srs = osr.SpatialReference()
    srs.ImportFromWkt(dem_layer.crs().toWkt())
    lyr = mem.CreateLayer("lines", srs=srs, geom_type=ogr.wkbUnknown)
    count = 0
    for feature in stream_layer.getFeatures(request):
        geom = feature.geometry()
        if geom is None or geom.isEmpty() or geom.transform(to_dem) != 0:
            continue
        ogr_geom = ogr.CreateGeometryFromWkt(geom.asWkt())
        if ogr_geom is None:
            continue
        ft = ogr.Feature(lyr.GetLayerDefn())
        ft.SetGeometry(ogr_geom)
        lyr.CreateFeature(ft)
        count += 1
    if count == 0:
        return None, 0, f"No line of the stream layer '{stream_layer.name()}' falls inside the DEM '{dem_layer.name()}'."

    def read_streams(x0_, y0_, x1_, y1_):
        import numpy as np
        keep_alive = mem                      # an OGR layer is destroyed with its datasource: the closure must hold it, or RasterizeLayer gets a dead layer (found by the live test)
        del keep_alive
        w_, h_ = x1_ - x0_, y1_ - y0_
        target = gdal.GetDriverByName("MEM").Create("", w_, h_, 1, gdal.GDT_Byte)
        target.SetGeoTransform((gt[0] + x0_ * gt[1], gt[1], 0, gt[3] + y0_ * gt[5], 0, gt[5]))
        gdal.RasterizeLayer(target, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
        return target.ReadAsArray().astype(bool).reshape(h_, w_) if w_ and h_ else np.zeros((h_, w_), dtype=bool)

    return read_streams, count, None


def _find_dem(name, lon, lat):
    """(layer, error): the named raster, else a raster in the project that covers the point (names with 'dem' first)."""
    project = QgsProject.instance()
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    if name:
        layers = project.mapLayersByName(name)
        if not layers or not isinstance(layers[0], QgsRasterLayer):
            return None, f"Raster layer '{name}' not found."
        return layers[0], None
    candidates = []
    for layer in project.mapLayers().values():
        if not isinstance(layer, QgsRasterLayer) or layer.bandCount() != 1:
            continue
        point = QgsCoordinateTransform(wgs, layer.crs(), project).transform(QgsPointXY(lon, lat))
        if layer.extent().contains(point):
            candidates.append((0 if "dem" in layer.name().lower() or layer.customProperty("cartogen/source") else 1, layer))
    if not candidates:
        return None, (f"No elevation raster in the project covers {lat:.5f}, {lon:.5f}. Call fetch_dem(lat={lat:.5f}, lon={lon:.5f}, radius_km=10) first "
                      "(Copernicus GLO-30, about 30 m, no key needed), then run this again.")
    return sorted(candidates, key=lambda t: t[0])[0][1], None


@register_tool(
    "delineate_watershed",
    "Delineate the watershed upstream of an outlet point on a DEM in the project and MEASURE it: basin area, longest hydraulic flow path, H "
    "(elevation drop along it), main-channel slope and the Kirpich time of concentration. Adds the basin, flow path and outlet to the project. "
    "location is DMS ('32°01'47.39\"N, 35°48'21.00\"E') or 'lat, lon'. Needs an elevation raster that covers the point (fetch_dem first if none). "
    "It does NOT invent rainfall intensity or a runoff coefficient: the reply says which design inputs the user must give, then use "
    "calculate_rational_watershed_peak_flow for the peak flow.",
    {"type": "object", "properties": {
        "location": {"type": "string", "description": "Outlet as DMS or 'lat, lon'."},
        "lat": {"type": "number"}, "lon": {"type": "number"},
        "dem_layer": {"type": "string", "description": "Name of the DEM raster; default: a raster in the project that covers the point."},
        "return_period_years": {"type": "number", "description": "Design return period, used to word the design-input request."},
        "radius_km": {"type": "number", "description": "Half-width of the FIRST window read around the outlet (default 8, at most 15). The window then grows by itself (up to 40 km, coarsening the cells but never beyond 120 m) until the basin is whole; the reply says whether it closed."},
        "snap_distance_m": {"type": "number", "description": "How far the outlet may move onto the derived channel (default 300)."},
        "layer_prefix": {"type": "string", "description": "Prefix for the new layers (default 'Watershed')."},
        "stream_layer": {"type": "string", "description": "Optional: name of a LINE layer in the project holding the real stream network (national hydrography: fetch_nhd_flowlines in the US, fetch_national_stream_network in Great Britain and Canada; or OpenStreetMap waterways from fetch_osm_features with key waterway). It is burned into the DEM before the flow directions are computed, so water follows the supplied lines. Use it where the DEM alone is unreliable (flat, urban or pond-rich ground, culverts) or a published area disagrees with the result. The reply states that it was used."},
        "burn_depth_m": {"type": "number", "description": "How many metres are cut from the DEM along stream_layer (default 5, 1 to 50). A fixed cut, not a hydraulic correction."},
        "reference_area_km2": {"type": "number", "description": "Optional: a drainage area you already know for this point (a gauge's published area), in km2. The outlet is then chosen, within 1.5 km of the point, as the stream cell whose basin is within 10 percent of it; if no cell is, the result is marked as NOT matching the reference and no design inputs are asked for. Use it for gauged points; it is a check, not independent proof of the basin's shape."}},
     "required": []},
    keywords=[
        "watershed", "catchment", "drainage basin", "basin area", "delineate the basin", "flow path", "stream length",
        "time of concentration", "peak flow", "peak discharge", "tc ", "rational method", "return period", "pour point",
        "upstream area", "contributing area",
    ],
)
def delineate_watershed(location=None, lat=None, lon=None, dem_layer=None, return_period_years=None, radius_km=8, snap_distance_m=300,
                        layer_prefix="Watershed", stream_layer=None, burn_depth_m=BURN_DEPTH_DEFAULT_M, reference_area_km2=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    outlet, err = parse_outlet(location, lat, lon)
    if err:
        return {"error": err}
    lon_, lat_ = outlet
    try:
        radius_km = min(max(float(radius_km), 1.0), MAX_RADIUS_KM)
        snap_distance_m = min(max(float(snap_distance_m), 0.0), 2000.0)
        burn_depth_m = min(max(float(burn_depth_m), 1.0), BURN_DEPTH_MAX_M)
        reference_area_km2 = float(reference_area_km2) if reference_area_km2 not in (None, "") else None
        if reference_area_km2 is not None and not (0.01 <= reference_area_km2 <= 1_000_000):
            return {"error": "reference_area_km2 must be a drainage area in km2 between 0.01 and 1,000,000."}
    except (TypeError, ValueError):
        return {"error": "radius_km, snap_distance_m and burn_depth_m must be numbers."}
    streams = None
    if stream_layer:
        found = QgsProject.instance().mapLayersByName(str(stream_layer))
        if not found or not isinstance(found[0], QgsVectorLayer):
            return {"error": f"Stream layer '{stream_layer}' was not found in the project (it must be a line vector layer)."}
        streams = found[0]
    layer, err = _find_dem(dem_layer, lon_, lat_)
    if err:
        return {"error": err}
    try:
        from osgeo import gdal
    except ImportError:
        return {"error": "GDAL python bindings are not available, so the DEM cannot be read."}
    gdal.UseExceptions()
    try:
        dataset = gdal.Open(layer.source().split("|")[0])
    except Exception as e:   # any GDAL failure is reported with its own text
        return {"error": f"The DEM '{layer.name()}' could not be opened for reading ({e}). Only DEMs stored as files can be used."}
    gt = dataset.GetGeoTransform()
    band = dataset.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    project = QgsProject.instance()
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    point = QgsCoordinateTransform(wgs, layer.crs(), project).transform(QgsPointXY(lon_, lat_))
    col, row = int((point.x() - gt[0]) / gt[1]), int((point.y() - gt[3]) / gt[5])
    if not (0 <= col < dataset.RasterXSize and 0 <= row < dataset.RasterYSize):
        return {"error": f"The outlet lies outside the DEM '{layer.name()}'."}
    dx_m, dy_m = wd.cell_size_metres(gt, lat_, layer.crs().isGeographic())
    import numpy as np

    def read(x0_, y0_, x1_, y1_):
        arr = band.ReadAsArray(x0_, y0_, x1_ - x0_, y1_ - y0_).astype(np.float64)
        if nodata is not None:
            arr[arr == nodata] = np.nan
        return arr

    read_streams, stream_count = None, 0
    if streams is not None:
        from osgeo import ogr
        read_streams, stream_count, err = _stream_reader(streams, layer, gt, (dataset.RasterXSize, dataset.RasterYSize), gdal, ogr)
        if err:
            return {"error": err}
    result = wd.delineate_growing(read, (dataset.RasterXSize, dataset.RasterYSize), row, col, dx_m, dy_m, wd.growth_radii(radius_km, GROWTH_MAX_KM), MAX_CELLS,
                                  snap_radius_m=snap_distance_m, read_streams=read_streams, burn_depth_m=burn_depth_m if streams is not None else 0.0, reference_area_km2=reference_area_km2)
    if "error" in result:
        return result

    x0, y0 = result["window_origin"]
    f = result["resample_factor"]                  # the analysis grid may be coarser than the DEM by this factor

    def xy(r, c):                                  # cell centre in the DEM's CRS
        return gt[0] + ((c + 0.5) * f + x0) * gt[1], gt[3] + ((r + 0.5) * f + y0) * gt[5]

    runs = wd.mask_to_row_runs(result["mask"])
    rects = []
    for r, c0, c1 in runs:
        left, top = gt[0] + (c0 * f + x0) * gt[1], gt[3] + (r * f + y0) * gt[5]
        rects.append(QgsGeometry.fromRect(_rect(left, top + f * gt[5], left + (c1 - c0 + 1) * f * gt[1], top)))
    basin_geom = QgsGeometry.unaryUnion(rects)
    crs_id = layer.crs().authid()
    prefix = str(layer_prefix or "Watershed")
    made = []

    def add_layer(kind, name, fields, geometry, attrs, style):
        vl = with_crs(QgsVectorLayer(f"{kind}?crs={crs_id}{fields}", name, "memory"), layer.crs())
        feat = QgsFeature(vl.fields())
        feat.setGeometry(geometry)
        feat.setAttributes(attrs)
        vl.dataProvider().addFeatures([feat])
        vl.updateExtents()
        project.addMapLayer(vl)
        style(vl)
        set_layer_confidence(vl, "MODELED", reason="D8 delineation on a ~30 m DEM surface model; preliminary, not surveyed")
        made.append(vl.name())
        return vl

    area = result["area_km2"]
    basin_vl = add_layer("Polygon", f"{prefix} basin", "&field=area_km2:double&field=cells:integer&field=dem:string", basin_geom,
                         [round(area, 4), result["cells"], layer.name()], _style_basin)
    _record_request(basin_vl, result, lat_, lon_, snap_distance_m, radius_km)
    path_pts = [QgsPointXY(*xy(r, c)) for r, c in result["path_rc"]]
    add_layer("LineString", f"{prefix} longest flow path", "&field=length_m:double&field=H_m:double", QgsGeometry.fromPolylineXY(path_pts),
              [round(result["longest_flow_path_m"], 1), round(result["H_m"], 2)], _style_path)
    orow, ocol = result["outlet_rc"]
    add_layer("Point", f"{prefix} outlet", "&field=kind:string&field=snapped_m:double", QgsGeometry.fromPointXY(QgsPointXY(*xy(orow, ocol))),
              ["snapped outlet", round(result["snap_moved_m"], 1)], _style_outlet)

    length_m, drop, slope = result["longest_flow_path_m"], result["H_m"], result["main_channel_slope_m_per_m"]
    measurements = {
        "watershed_area_km2": round(area, 4),
        "longest_hydraulic_flow_path_km": round(length_m / 1000.0, 4),
        "upstream_elevation_m": round(result["upstream_elevation_m"], 2),
        "outlet_elevation_m": round(result["outlet_elevation_m"], 2),
        "H_elevation_drop_m": round(drop, 2),
        "main_channel_slope_m_per_m": round(slope, 6) if slope else None,
        "main_channel_slope_percent": round(slope * 100, 4) if slope else None,
        "max_basin_elevation_m": round(result["max_basin_elevation_m"], 2),
        "mean_basin_elevation_m": round(result["mean_basin_elevation_m"], 2),
    }
    out = {"success": True, "layers_added": made, "measurements": measurements,
           "outlet": {"requested_lon": round(lon_, 6), "requested_lat": round(lat_, 6), "snapped_distance_m": round(result["snap_moved_m"], 1),
                      "snapped_to_channel": result["snapped_to_channel"]},
           "dem": {"layer": layer.name(), "crs": crs_id, "cell_size_m": [round(dx_m, 1), round(dy_m, 1)], "window_cells": int(result["mask"].size)},
           "window": {"half_width_km": result["window_km"], "analysis_cell_m": [round(result["analysis_cell_m"][0], 1), round(result["analysis_cell_m"][1], 1)],
                      "coarsened_by": result["resample_factor"], "basin_closed": result["growth"]["closed"], "limit": result["growth"]["limit"], "attempts": result["growth"]["attempts"]},
           "method": "D8 flow directions after priority-flood depression filling; outlet snapped to the highest-accumulation cell within the snap distance; "
                     "longest path = greatest D8 flow distance to the outlet; H from the unfilled DEM.",
           "warnings": hydrology_warnings(result, (dx_m + dy_m) / 2) + window_warnings(result)}
    if streams is not None:
        out["stream_burn"] = {"layer": streams.name(), "lines_used": stream_count, "depth_m": burn_depth_m, "cells_burned_in_last_window": result.get("burned_cells", 0)}
        out["warnings"].append(f"The stream layer '{streams.name()}' ({stream_count} lines) was burned {burn_depth_m:g} m into the DEM before the flow directions were computed, so the basin follows "
                               "those lines, not only the terrain. Its result is only as good as that network: check the lines against the area and the outlet you mean.")
    _add_main_stem(out, result)
    thin = few_analysis_cells(result)
    confirmed = bool(result["growth"]["closed"]) and not thin
    if reference_area_km2:
        confirmed = _reference_check(out, result, area, reference_area_km2) and confirmed
    if slope:
        tc = kirpich_tc_minutes(length_m, slope)
        out["time_of_concentration_kirpich_min"] = round(tc, 2)
        if confirmed:
            out["design_inputs_needed"] = design_inputs_needed(tc, return_period_years)       # asked for only when the basin is whole
    out["next_step"] = next_step_text(confirmed)
    status = _measurements_status(result, thin, confirmed)
    if status:
        out["measurements_status"] = status
    return out


def _add_main_stem(out, result):
    """PLAN-077 rule R1: when a confluence lies above the outlet, the figure for the main stem alone, beside (never instead of) the headline area. Kansas 06914950 (+18.6
    percent): the headline included a 14.39 km2 tributary, the main stem alone was 73.64 km2 against 74.33 published, and that figure was only inside the warning text."""
    up = (result.get("outlet_check") or {}).get("confluence_upstream")
    if up:
        out["main_stem_above_confluence"] = {"distance_m_above_outlet": round(up["distance_m"], 1), "area_km2": up["largest_branch_km2"], "other_branches_add_km2": up["other_branches_km2"],
                                             "note": "the headline area includes the tributary; this is the main stem alone, just above the junction"}


def _measurements_status(result, thin, confirmed):
    if not result["growth"]["closed"]:
        return "NOT CONFIRMED WHOLE: these are minimums or unreliable, not the basin's true size"
    if thin:
        return "UNRELIABLE: the basin spans too few analysis cells on a coarsened window; the area may be the wrong stream and is not for design use"
    if not confirmed:
        return "DOES NOT MATCH THE REFERENCE AREA: the basin may be the wrong stream or the surface model may misroute the water; not for design use"
    return None


def _record_request(basin_layer, result, lat, lon, snap_m, radius_km):
    """Store on the basin layer what check_watershed_second_surface needs to repeat this delineation on another surface."""
    for key, value in (("closed", bool(result["growth"]["closed"])), ("lat", lat), ("lon", lon), ("snap_m", snap_m), ("radius_km", radius_km)):
        basin_layer.setCustomProperty(f"cartogen/basin_{key}", str(value))


def _reference_check(out, result, area, reference_area_km2):
    """Adds the reference check and its warning to `out`; True when the basin matches the reference."""
    err_pct = (area - reference_area_km2) / reference_area_km2 * 100.0
    matched = abs(err_pct) <= wd.REFERENCE_TOLERANCE * 100.0
    out["reference_check"] = {"reference_km2": reference_area_km2, "computed_km2": round(area, 3), "error_percent": round(err_pct, 1), "matched": matched, "outlet_chosen_by_reference": bool(result.get("reference_picked"))}
    if matched:
        out["warnings"].append("The basin agrees with the reference area" + (", and the outlet was chosen among the stream cells near the point because its basin does" if result.get("reference_picked") else "")
                               + ". The area is therefore not independent evidence; only the shape and the other measurements are the DEM's own.")
        return True
    out["warnings"].append(f"The basin ({area:.1f} km2) does NOT match the reference area ({reference_area_km2:g} km2, {err_pct:+.0f} percent), and no stream cell within {wd.REFERENCE_SEARCH_M:g} m of the point "
                           "drains an area within 10 percent of it. Either the point is not on the gauged stream, the reference includes area the surface model does not see, or the surface model "
                           "misroutes the water here. Do not use this basin for a design flow; say so.")
    return False


def _rect(x0, y0, x1, y1):
    from qgis.core import QgsRectangle
    return QgsRectangle(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _style_basin(layer):
    from qgis.core import QgsFillSymbol
    layer.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "30,100,200,70", "outline_color": "20,70,160", "outline_width": "0.7"}))
    layer.triggerRepaint()


def _style_path(layer):
    from qgis.core import QgsLineSymbol
    layer.renderer().setSymbol(QgsLineSymbol.createSimple({"color": "210,30,30", "width": "0.9"}))
    layer.triggerRepaint()


def _style_outlet(layer):
    from qgis.core import QgsMarkerSymbol
    layer.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "triangle", "color": "255,200,0", "outline_color": "0,0,0", "size": "4"}))
    layer.triggerRepaint()
