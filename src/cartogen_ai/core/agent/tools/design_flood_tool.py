"""calculate_design_flood: a design flood hydrograph from a stated rainfall, a curve number and a time of concentration (PLAN-075 item B), as an agent tool over hydrology_design.py.

It needs no QGIS and no place. It never invents an input: the rainfall depth (or a record of annual maxima to fit one), the curve number and the time of concentration are the caller's, and the
caller must say where the rainfall and the curve number came from; the sources are printed on the result. Its peak discharge is offered, with a ready-made source sentence, as the input of
calculate_water_surface_profile, which is how a return-period depth is built: design storm, then design flood, then water surface."""
import re

from . import hydrology_design as hd
from .registry import register_tool

MAX_POINTS = 60


# Smoke run 2026-12-15, row E6 step 15: asked again without the curve number's source, the model passed "previous turn scenario: user-stated assumption" and the tool ran,
# where the card expects a refusal asking where the number came from. A source that only refers back to an earlier turn names no origin, so it is treated as missing.
_POINTS_AT_EARLIER_TURN = re.compile(r"\b(previous|earlier|prior|last)\s+(turn|message|request|scenario|conversation)\b", re.IGNORECASE)


def refusal_for_inputs(rainfall_source, curve_number_source):
    """A plain refusal sentence when a source statement is missing, else None. Pure."""
    for value, what, hint in ((rainfall_source, "rainfall_source", "a gauge record, a published design-rainfall table, a fitted record of annual maxima, or an explicit assumption"),
                              (curve_number_source, "curve_number_source", "a handbook table for the land cover and soil group, a calibration, or an explicit assumption")):
        if isinstance(value, str) and _POINTS_AT_EARLIER_TURN.search(value):
            return (f"The {what.split('_')[0].replace('curve', 'curve number')} source only points at an earlier turn ('{value.strip()[:60]}'), which is not a source. Ask the user where the "
                    f"value came from ({hint}) and pass what they say.")
        if not isinstance(value, str) or not value.strip():
            return (f"Say where the {what.split('_')[0].replace('curve', 'curve number')} came from ({what}): {hint}. It is printed on the result; the tool does not invent rainfall or a curve number.")
    return None


def _thin(points):
    if len(points) <= MAX_POINTS:
        return [list(p) for p in points]
    step = max(1, len(points) // MAX_POINTS)
    return [list(p) for p in points[::step]]


@register_tool(
    "calculate_design_flood",
    "Compute a design flood hydrograph (peak discharge in m3/s, time to peak, runoff volume) for a basin from a rainfall depth over a stated duration, a runoff curve number and a time of "
    "concentration, with the NRCS curve-number runoff equation and dimensionless unit hydrograph (National Engineering Handbook Part 630, chapters 2 and 16). Give area_km2, curve_number and "
    "curve_number_source, time_of_concentration_h (delineate_watershed or assess_watershed_hydrology_request give measured inputs for it), duration_h, rainfall_source, and EITHER "
    "rainfall_depth_mm OR annual_maxima_mm (at least 15 yearly maximum depths of that duration) with return_period_years for a fitted Gumbel depth. Optional: pattern ('uniform' or "
    "'alternating_block' with exponent) and ia_ratio (default 0.2). It never invents rainfall or a curve number and refuses without their sources. The peak is a screening value from a method "
    "developed on small US agricultural watersheds (no dryland transmission loss, no snowmelt); its discharge can be passed to calculate_water_surface_profile.",
    {"type": "object", "properties": {
        "area_km2": {"type": "number", "description": "Basin area in km2 (delineate_watershed gives it)."},
        "curve_number": {"type": "number", "description": "Runoff curve number, above 0 and at most 100."},
        "curve_number_source": {"type": "string", "description": "Where the curve number came from (a handbook table for the land cover and soil, a calibration, or an explicit assumption). Required."},
        "time_of_concentration_h": {"type": "number", "description": "Time of concentration in hours (for example from the Kirpich figure of the watershed tools)."},
        "duration_h": {"type": "number", "description": "Duration of the design storm in hours."},
        "rainfall_source": {"type": "string", "description": "Where the rainfall depth or the annual maxima came from. Required."},
        "rainfall_depth_mm": {"type": "number", "description": "Design rainfall depth over duration_h, mm (give this or annual_maxima_mm)."},
        "annual_maxima_mm": {"type": "array", "items": {"type": "number"}, "description": "At least 15 annual maximum rainfall depths (mm) of duration_h; a Gumbel depth is fitted."},
        "return_period_years": {"type": "number", "description": "Return period for the fitted depth (needed with annual_maxima_mm)."},
        "pattern": {"type": "string", "description": "'uniform' (default) or 'alternating_block'."},
        "exponent": {"type": "number", "description": "Depth-duration exponent between 0 and 1 for the alternating-block pattern; the caller states it, it is not guessed."},
        "ia_ratio": {"type": "number", "description": "Initial abstraction as a share of S (default 0.2, the handbook's value)."}},
     "required": ["area_km2", "curve_number", "curve_number_source", "time_of_concentration_h", "duration_h", "rainfall_source"]},
    keywords=["design flood", "design storm", "peak discharge from rainfall", "curve number runoff", "scs unit hydrograph", "flood hydrograph", "return period flood", "rainfall runoff model",
              "nrcs hydrograph", "design discharge for a return period", "100 year flood discharge", "flood peak from rainfall"],
)
def calculate_design_flood(area_km2, curve_number, curve_number_source, time_of_concentration_h, duration_h, rainfall_source, rainfall_depth_mm=None, annual_maxima_mm=None,
                           return_period_years=None, pattern="uniform", exponent=None, ia_ratio=0.2):
    refusal = refusal_for_inputs(rainfall_source, curve_number_source)
    if refusal:
        return {"error": refusal}
    fitted = None
    try:
        if annual_maxima_mm:
            if rainfall_depth_mm is not None:
                return {"error": "Give either rainfall_depth_mm or annual_maxima_mm with return_period_years, not both."}
            if return_period_years is None:
                return {"error": "annual_maxima_mm needs return_period_years: the return period of the depth to fit."}
            depth, params = hd.gumbel_depth(annual_maxima_mm, return_period_years)
            fitted = {"distribution": "Gumbel, fitted by moments", "return_period_years": float(return_period_years), "depth_mm": round(depth, 2), "sample_size": params["sample_size"],
                      "note": "A short record gives a wide error and heavy-tailed rainfall can need a GEV; the fit is a starting point to be replaced by a gauge-authority design depth where one exists."}
        elif rainfall_depth_mm is not None:
            depth = float(rainfall_depth_mm)
        else:
            return {"error": "Give the rainfall: rainfall_depth_mm for a stated design depth, or annual_maxima_mm (at least 15 values) with return_period_years."}
        result = hd.design_flood(area_km2, curve_number, time_of_concentration_h, depth, duration_h, None, pattern, exponent, ia_ratio)
    except (TypeError, ValueError) as e:
        return {"error": f"Design flood: {e}"}
    source = (f"calculate_design_flood: NRCS curve-number runoff and unit hydrograph; rainfall {depth:g} mm over {float(duration_h):g} h ({rainfall_source.strip()}); curve number {float(curve_number):g} "
              f"({curve_number_source.strip()}); time of concentration {float(time_of_concentration_h):g} h; area {float(area_km2):g} km2")
    return {"success": True, "peak_discharge_m3s": round(result["peak_m3s"], 2), "time_to_peak_h": round(result["time_to_peak_h"], 3), "runoff_mm": round(result["runoff_mm"], 2),
            "runoff_volume_m3": round(result["runoff_volume_m3"]), "rainfall_mm": round(depth, 2), "rainfall_fit": fitted, "pattern": pattern, "time_step_h": round(result["step_h"], 4),
            "unit_hydrograph": {"time_to_peak_h": round(result["unit_hydrograph_tp_h"], 3), "peak_m3s_per_mm": round(result["unit_hydrograph_qp_m3s_per_mm"], 4), "peak_rate_factor_si": round(hd.PRF_SI, 4)},
            "inputs": {"area_km2": float(area_km2), "curve_number": float(curve_number), "curve_number_source": curve_number_source.strip(), "time_of_concentration_h": float(time_of_concentration_h),
                       "duration_h": float(duration_h), "rainfall_source": rainfall_source.strip(), "initial_abstraction_ratio": float(ia_ratio)},
            "hydrograph_hour_m3s": _thin(result["hydrograph"]),
            "for_calculate_water_surface_profile": {"discharge_m3s": round(result["peak_m3s"], 2), "discharge_source": source},
            "warnings": result["warnings"],
            "limits": "A screening design flood: the curve-number method and the 484 unit hydrograph come from small US agricultural watersheds; the rainfall depth, curve number and time of concentration are "
                      "inputs whose quality sets the answer; antecedent wetness, transmission losses, snowmelt, reservoirs and a changing climate are not modelled. Not validated against a gauge."}
