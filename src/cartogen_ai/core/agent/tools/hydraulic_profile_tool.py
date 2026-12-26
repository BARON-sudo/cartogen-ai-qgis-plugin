"""calculate_water_surface_profile: the plugin's own one-dimensional steady hydraulic model, run on a DEM along the main channel to an outlet (PLAN-075 item C; owner decision 2026-12-01).

What it does: finds the main channel that drains to the outlet (the longest flow path of the basin, watershed_delineation.delineate, kept from where the flow accumulation first reaches the channel
threshold, so the hillside the path starts on is not treated as channel), cuts cross-sections from the DEM along it
(reach_hydraulics.build_sections), solves the water surface for the discharge the caller gives (open_channel_hydraulics, via reach_hydraulics.solve_reach) and carries the solved level over the
ground that drains to the channel (reach_hydraulics.corridor_depth). It adds a modelled depth raster, depth-class polygons (the same classes, colours and edges as the static flood footprint) and a
layer of the cross-sections with their results.

Rules it keeps, because a hydraulic result looks authoritative and is not, until an engineer has checked it:
  * It never invents the discharge. No discharge, or no statement of where it came from, and it refuses and says what to supply (the same stance as calculate_rational_watershed_peak_flow).
  * Roughness is the caller's assumption. When none is given, mid-range textbook values are used and the reply says they are assumed.
  * It states its limits in every reply: one dimension, steady, one channel (tributaries not modelled), hydraulic jumps not modelled, no structures, no debris, terrain only as good as the DEM.
No place is assumed: it needs a DEM file in metres, an outlet and a discharge, and works wherever those exist."""
from ._memory_layer import with_crs
from ...models.confidence import set_layer_confidence
from . import flood_hazard_people as fh
from . import reach_hydraulics as rh
from . import terrain_hydrology as th
from . import watershed_delineation as wd
from .registry import register_tool
from .terrain_flood_tools import (
    DEPTH_COLOURS, NODATA, QGIS_AVAILABLE, _add_depth_class_layer, _add_raster, _geographic_point, _read_dem,
)

DEFAULT_N_CHANNEL = 0.035     # mid-range of textbook values for a natural earth or gravel channel with some pools and shoals (Chow 1959, Open-Channel Hydraulics; USGS Water-Supply Paper 2339)
DEFAULT_N_OVERBANK = 0.06     # mid-range for a floodplain with scattered brush or trees (the same sources); both are ASSUMPTIONS to be confirmed for the site
MODEL_LIMITS = ("One-dimensional and steady: a constant peak discharge in the one main channel (tributaries are not modelled, so ground that drains to them stays dry); no hydrograph, no storage, "
                "no hydraulic jumps, no bridges, culverts or levees, no debris or sediment. The cross-sections are cut from the DEM, so they are no better than it: a ~30 m surface model "
                "(buildings and trees included) cannot show a channel a few metres wide. A screening model until an engineer has validated it against measurements or an accepted model such as HEC-RAS.")


def refusal_for_inputs(discharge_m3s, discharge_source):
    """A plain refusal sentence when the discharge or its source is missing, else None. Pure."""
    try:
        q = float(discharge_m3s)
    except (TypeError, ValueError):
        q = 0.0
    if not q > 0:
        return ("Give the discharge this model is to carry, in m3/s (discharge_m3s), and say where it came from (discharge_source): a gauge record, a design-storm calculation, a published "
                "study, or an explicit assumption. The model does not invent a flow, and a water level without a discharge is only a stage, not a hydraulic result; for a stage use "
                "flood_footprint_bathtub.")
    if not isinstance(discharge_source, str) or not discharge_source.strip():
        return "Say where the discharge came from (discharge_source): a gauge record, a design-storm calculation, a published study, or an explicit assumption. It is printed on the result."
    return None


def channel_part(path_rc, acc, threshold_cells):
    """The part of an upstream-to-outlet path that is channel: from the first cell whose accumulated area reaches `threshold_cells` to the outlet (accumulation only grows downstream along a path). Pure."""
    for i, (r, c) in enumerate(path_rc):
        if acc[r][c] >= threshold_cells:
            return list(path_rc[i:])
    return []


def trim_path(path_rc, dx_m, dy_m, reach_length_km):
    """The part of the upstream-to-outlet path within `reach_length_km` of the outlet (the whole path when None). Pure."""
    if not reach_length_km:
        return list(path_rc)
    import math
    limit = float(reach_length_km) * 1000.0
    kept, total = [path_rc[-1]], 0.0
    for a, b in zip(reversed(path_rc[:-1]), reversed(path_rc[1:]), strict=True):
        total += math.hypot((a[1] - b[1]) * dx_m, (a[0] - b[0]) * dy_m)
        if total > limit:
            break
        kept.append(a)
    return list(reversed(kept))


def _run_model(info, cell, q, reach_length_km, nc, no, half_width_m, spacing, boundary, threshold_km2):
    """The model on one DEM: dict(basin, path, built, solved, depth, speed, wet, prep) or {'error': text}. QGIS only for the DEM read done by the caller."""
    import numpy as np
    dem = info["array"]
    dx, dy = info["dx_m"], info["dy_m"]
    basin = wd.delineate(dem, dx, dy, cell[0], cell[1], snap_radius_m=300.0)
    if not basin.get("success"):
        return {"error": basin.get("error", "No basin could be delineated at the outlet.")}
    prep = th.prepare(dem, dx, dy)
    threshold_cells = max(1, round(float(threshold_km2) * 1e6 / info["cell_area_m2"]))
    channel_path = channel_part(basin["path_rc"], prep["acc"], threshold_cells)
    if len(channel_path) < 3:
        return {"error": f"No channel collecting {float(threshold_km2):g} km2 lies above this outlet in the DEM (the basin is {basin['area_km2']:.2f} km2). Lower channel_threshold_km2, or "
                         "give an outlet further downstream."}
    path = trim_path(channel_path, dx, dy, reach_length_km)
    try:
        built = rh.build_sections(dem, dx, dy, path, spacing, float(half_width_m), nc, no)
        solved = rh.solve_reach(built, q, boundary_wse=boundary)
    except ValueError as e:
        return {"error": f"Water surface profile: {e}"}
    channel = np.zeros(dem.shape, dtype=bool)
    cells = []
    w = dem.shape[1]
    for r, c in path:
        channel[r, c] = True
        cells.append(r * w + c)
    drain = th.nearest_drainage(prep, channel)
    depth, speed = rh.corridor_depth(dem, drain, cells, built, solved, dx, dy, built["half_width_m"])
    return {"basin": basin, "path": path, "built": built, "solved": solved, "depth": depth, "speed": speed, "wet": np.isfinite(depth)}


def _hazard_colours():
    from ...representation import style_profiles
    return [c.lower() for c in style_profiles.colours("YlOrRd")[1:]]


@register_tool(
    "calculate_water_surface_profile",
    "Model the water surface along the main channel that drains to an outlet, for a discharge you give, with the plugin's own one-dimensional steady open-channel model (standard-step method on "
    "cross-sections cut from the DEM). Needs the DEM layer, the outlet (outlet_lat, outlet_lon), the discharge in m3/s (discharge_m3s) and where it came from (discharge_source: a gauge record, a "
    "design-storm calculation, a study, or an explicit assumption): it never invents a flow and refuses without them. Optional: reach_length_km (how far upstream of the outlet), n_channel and "
    "n_overbank (Manning's n; mid-range textbook values are used and labelled assumed if you give none), half_width_m (how far each side the sections reach, default 150), section_spacing_m, and "
    "downstream_water_level_m (a known level at the outlet, needed where the bed is flat), channel_threshold_km2 (the upstream area that makes a cell channel, default 1), debris_land_use "
    "('pasture_arable', 'woodland' or 'urban': the debris factor of the hazard-to-people rating, default pasture_arable and labelled assumed) and compare_dem_layer (a second DEM on the SAME grid: the "
    "model is run on both and the ground wet in only one is shown as unreliable). Also adds hazard-to-people classes from depth and velocity (a published UK hazard rating, cited in the reply). Adds a modelled depth raster, depth-class polygons and a cross-section layer with water level, depth, "
    "velocity and Froude number, and reports the flow regime. It is a one-dimensional, steady SCREENING model (one channel, no jumps, no structures) until an engineer has validated it. The DEM must be "
    "a file in metres, at most about 630 x 630 cells.",
    {"type": "object", "properties": {
        "dem_layer": {"type": "string", "description": "Name of the DEM raster layer (metres)."},
        "discharge_m3s": {"type": "number", "description": "Discharge the model carries, in cubic metres per second. Required; never guessed."},
        "discharge_source": {"type": "string", "description": "Where the discharge came from (a gauge record, a design-storm calculation, a published study, or an explicit assumption). Required; printed on the result."},
        "outlet_lat": {"type": "number", "description": "Latitude of the outlet (WGS84 decimal degrees)."},
        "outlet_lon": {"type": "number", "description": "Longitude of the outlet (WGS84 decimal degrees)."},
        "reach_length_km": {"type": "number", "description": "How far upstream of the outlet to model, km (default: the whole main channel in the DEM)."},
        "n_channel": {"type": "number", "description": "Manning's n of the channel (default 0.035, assumed)."},
        "n_overbank": {"type": "number", "description": "Manning's n of the banks and floodplain (default 0.06, assumed)."},
        "half_width_m": {"type": "number", "description": "How far each side of the channel the cross-sections reach, metres (default 150)."},
        "section_spacing_m": {"type": "number", "description": "Distance between cross-sections along the channel, metres (default 50, at least two cells)."},
        "downstream_water_level_m": {"type": "number", "description": "A known water level at the outlet (in the DEM's own datum); needed where the bed is flat, otherwise normal depth is used."},
        "channel_threshold_km2": {"type": "number", "description": "Upstream area in km2 that makes a cell channel; the modelled channel starts where the flow first collects this much (default 1)."},
        "debris_land_use": {"type": "string", "description": "Dominant land use for the debris factor of the hazard rating: pasture_arable (default, assumed), woodland or urban."},
        "compare_dem_layer": {"type": "string", "description": "Name of a second DEM on the same grid as dem_layer; the model is run on both and the disagreement is mapped."},
        "scenario_name": {"type": "string", "description": "A label for the result (default: the discharge)."}},
     "required": ["dem_layer", "discharge_m3s", "discharge_source", "outlet_lat", "outlet_lon"]},
    keywords=["water surface profile", "hydraulic model", "water depth for a discharge", "flood depth from discharge", "backwater", "standard step", "manning roughness", "channel hydraulics",
              "flood depth and velocity", "one dimensional hydraulic model", "steady flow profile", "flood hazard depth velocity", "river water level for a flow", "hec-ras style profile"],
)
def calculate_water_surface_profile(dem_layer, discharge_m3s, discharge_source, outlet_lat, outlet_lon, reach_length_km=None, n_channel=None, n_overbank=None, half_width_m=150.0,
                                    section_spacing_m=None, downstream_water_level_m=None, channel_threshold_km2=1.0, scenario_name=None, debris_land_use=None, compare_dem_layer=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    from qgis.core import QgsFeature, QgsGeometry, QgsLineSymbol, QgsPointXY, QgsProject, QgsVectorLayer
    refusal = refusal_for_inputs(discharge_m3s, discharge_source)
    if refusal:
        return {"error": refusal}
    q = float(discharge_m3s)
    land_use_assumed = debris_land_use is None
    land_use = debris_land_use or "pasture_arable"
    if land_use not in fh.LAND_USES:
        return {"error": f"debris_land_use must be one of {', '.join(fh.LAND_USES)}."}
    info, err = _read_dem(dem_layer)
    if err:
        return err
    cell = _geographic_point(info, outlet_lon, outlet_lat)
    if cell is None:
        return {"error": "The outlet lies outside the DEM window. Give an outlet inside it, or fetch a DEM that covers it."}
    info2 = None
    if compare_dem_layer:
        info2, err2 = _read_dem(compare_dem_layer, role="compare_dem_layer")
        if err2:
            return err2
        if info2["array"].shape != info["array"].shape or tuple(round(v, 6) for v in info2["gt"]) != tuple(round(v, 6) for v in info["gt"]) or info2["crs"].authid() != info["crs"].authid():
            return {"error": "compare_dem_layer must be on exactly the same grid as dem_layer (same size, cell size, origin and coordinate system). Resample it onto the first DEM's grid first (for example "
                             "with a raster warp), then run again."}
    import numpy as np
    assumed = n_channel is None or n_overbank is None
    nc = float(n_channel) if n_channel is not None else DEFAULT_N_CHANNEL
    no = float(n_overbank) if n_overbank is not None else DEFAULT_N_OVERBANK
    dx, dy = info["dx_m"], info["dy_m"]
    spacing = float(section_spacing_m) if section_spacing_m else max(50.0, 2 * max(dx, dy))
    boundary = float(downstream_water_level_m) if downstream_water_level_m is not None else None
    main = _run_model(info, cell, q, reach_length_km, nc, no, half_width_m, spacing, boundary, channel_threshold_km2)
    if "error" in main:
        return main
    other = _run_model(info2, cell, q, reach_length_km, nc, no, half_width_m, spacing, boundary, channel_threshold_km2) if info2 else None
    if other is not None and "error" in other:
        return {"error": f"On compare_dem_layer: {other['error']}"}
    built, solved, depth, speed, wet, basin = main["built"], main["solved"], main["depth"], main["speed"], main["wet"], main["basin"]
    label = (scenario_name or "").strip() or f"{q:g} m3/s"
    if not wet.any():
        return {"success": True, "wet_cells": 0, "message": "The model ran but no ground is under water: the water stays inside the channel cells of the DEM. A DEM of this resolution cannot show a "
                "channel narrower than its cells; check the discharge, or use a finer DEM.", "regime": solved["regime"], "warnings": solved["warnings"], "limits": MODEL_LIMITS}
    depth_values = np.where(wet, depth, NODATA).astype(np.float32)
    depth_layer = _add_raster(depth_values, wet, info, f"Modelled water depth ({label})", hidden=True)
    if depth_layer is None:
        return {"error": "The depth raster was written but could not be loaded."}
    reason = "One-dimensional steady screening model on a DEM; not validated; see the reply's limits"
    set_layer_confidence(depth_layer, "MODELED", reason=reason)
    classes = th.depth_classes(np.where(wet, depth, 0.0), wet, th.DEPTH_EDGES_M)
    names = list(th.DEPTH_CLASS_NAMES)
    poly_name = f"Modelled depth classes ({label})"
    _poly, geoms = _add_depth_class_layer(classes, info, names, poly_name, "modelled, not validated", reason)
    hr, hcls = fh.hazard_arrays(depth, speed, land_use)
    hazard_classes = np.where(wet, hcls, 0)
    hazard_name = f"Modelled hazard to people ({label})"
    _hp, hgeoms = _add_depth_class_layer(hazard_classes, info, list(fh.CLASS_NAMES), hazard_name, "modelled, not validated", reason, colours=_hazard_colours())
    layers = [depth_layer.name(), poly_name, hazard_name]
    ensemble = None
    if other is not None:
        wet2 = other["wet"]
        both, one = wet & wet2, wet ^ wet2
        union = int((wet | wet2).sum())
        agree_name = f"Modelled water, agreement of two DEMs ({label})"
        agree_classes = np.where(both, 1, np.where(one, 2, 0))
        _ag, _ageoms = _add_depth_class_layer(agree_classes, info, ["Water in both DEMs (more reliable)", "Water in one DEM only (unreliable)"], agree_name, "two DEMs", reason,
                                              colours=[DEPTH_COLOURS[3], DEPTH_COLOURS[0]])
        layers.append(agree_name)
        cell_km2 = info["cell_area_m2"] / 1e6
        ensemble = {"compare_dem": info2["layer"].name(), "wet_area_both_km2": round(float(both.sum()) * cell_km2, 4), "wet_area_one_only_km2": round(float(one.sum()) * cell_km2, 4),
                    "overlap_share": round(float(both.sum()) / union, 3) if union else None,
                    "max_depth_m": {"dem_layer": round(float(depth[wet].max()), 2), "compare_dem_layer": round(float(other["depth"][wet2].max()), 2) if wet2.any() else None},
                    "note": "Where the two elevation models disagree the ground is shown as unreliable; the depth and hazard layers are those of dem_layer alone."}
    sect_name = f"Cross-sections ({label})"
    sect = with_crs(QgsVectorLayer(f"LineString?crs={info['crs'].authid()}&field=distance_m:double&field=water_level_m:double&field=depth_m:double&field=velocity_ms:double&field=froude:double&field=controlled:integer",
                          sect_name, "memory"), info['crs'])
    gt = info["gt"]
    feats = []
    for line, dist, row in zip(built["lines"], built["distance"], solved["rows"], strict=True):
        f = QgsFeature(sect.fields())
        pts = [QgsPointXY(gt[0] + (c + 0.5) * gt[1], gt[3] + (r + 0.5) * gt[5]) for r, c in line]
        f.setGeometry(QgsGeometry.fromPolylineXY(pts))
        f.setAttributes([round(dist, 1), round(row["wse"], 3), round(row["depth"], 3), round(row["velocity"], 3), round(row["froude"], 3), int(row["controlled"])])
        feats.append(f)
    sect.dataProvider().addFeatures(feats)
    sect.updateExtents()
    QgsProject.instance().addMapLayer(sect)
    sect.renderer().setSymbol(QgsLineSymbol.createSimple({"color": "60,60,60", "width": "0.3"}))
    sect.triggerRepaint()
    set_layer_confidence(sect, "MODELED", reason=reason)
    layers.append(sect_name)
    cell_km2 = info["cell_area_m2"] / 1e6
    rows = [{"distance_m": round(d, 1), "water_level_m": round(r["wse"], 2), "depth_m": round(r["depth"], 2), "velocity_ms": round(r["velocity"], 2), "froude": round(r["froude"], 2),
             "critical_depth_imposed": r["controlled"]} for d, r in zip(built["distance"], solved["rows"], strict=True)]
    return {"success": True, "layers_added": layers, "scenario": "A modelled scenario for the stated discharge, not a forecast.",
            "discharge": {"m3_per_s": q, "source": discharge_source.strip()},
            "roughness": {"n_channel": nc, "n_overbank": no, "assumed": assumed,
                          "note": ("Assumed mid-range textbook values (Chow 1959; USGS WSP 2339): confirm them for the site." if assumed else "As given by the caller.")},
            "regime": solved["regime"], "reach_length_km": round(built["distance"][-1] / 1000.0, 3), "sections": len(rows), "section_spacing_m": round(spacing, 1),
            "max_depth_m": round(float(depth[wet].max()), 2), "max_velocity_ms": round(float(np.nanmax(speed)), 2), "max_depth_times_velocity_m2s": round(float(np.nanmax(depth * speed)), 2),
            "wet_area_km2": round(float(wet.sum()) * cell_km2, 4),
            "area_by_class_km2": {names[k - 1] if k - 1 < len(names) else str(k): round(float((classes == k).sum()) * cell_km2, 4) for k in sorted(geoms)},
            "hazard_to_people": {"source": fh.HAZARD_SOURCE, "debris_land_use": land_use, "assumed": land_use_assumed, "max_rating": round(float(np.nanmax(hr)), 2),
                                 "area_by_class_km2": {fh.CLASS_NAMES[k - 1]: round(float((hazard_classes == k).sum()) * cell_km2, 4) for k in sorted(hgeoms)},
                                 "note": "A screening convention from United Kingdom research on danger to people; thresholds differ by country, so check them against local guidance. It says nothing about "
                                         "vulnerability, warning time or evacuation, and the velocities come from a one-dimensional screening model."
                                         + (" The debris land use was not given: pasture_arable (the lowest debris factor) was assumed." if land_use_assumed else "")},
            "ensemble": ensemble,
            "profile": rows if len(rows) <= 40 else rows[:: max(1, len(rows) // 40)],
            "warnings": solved["warnings"] + ([] if basin["snapped_to_channel"] else ["No drainage channel was found within 300 m of the outlet: the model follows the best candidate path."]),
            "dem": {"layer": info["layer"].name(), "cell_size_m": [round(dx, 1), round(dy, 1)], "vertical_unit_assumed_metres": info["unit_assumed"],
                    "note": "A DEM of this kind is usually a surface model (buildings and trees included); heights are in the file's own vertical datum."},
            "limits": MODEL_LIMITS}
