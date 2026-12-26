"""R16 (merged register N13, task list phase 3): a new memory layer that keeps the CRS it is given, also when that CRS has no EPSG code.

What broke: about 26 tools built their result as QgsVectorLayer("Polygon?crs=" + crs.authid(), ...). A custom CRS (a local projection, a
WKT-only or PROJ-string CRS, common in field surveys and national grids) has an EMPTY authid, so the URI read "crs=" and the result came
out with no CRS, or the project's, and drew in the wrong place. The fix is the QGIS one: build the layer, then setCrs() with the CRS object
itself, which needs no code (with_crs wraps each of those calls)."""
from ...logger import log_event


def with_crs(layer, crs):
    """`layer` (a new memory layer) with `crs` set on it when it does not carry it yet, for a CRS with no EPSG code. Returns the layer.
    Each tool still builds the layer with its own QgsVectorLayer, so the tests that stand in for that class keep working."""
    keep_crs(layer, crs)
    return layer


def keep_crs(layer, crs):
    """Set `crs` on `layer` when it is valid and the layer does not already carry it. Never raises."""
    try:
        if crs is not None and crs.isValid() and layer.crs() != crs:
            layer.setCrs(crs)
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="keep_crs", error_class=type(exc).__name__, error=True)
