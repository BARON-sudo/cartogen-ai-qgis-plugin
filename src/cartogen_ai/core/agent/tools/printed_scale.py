"""The 1:N a print layout writes under its map, worked out the way the layout's own scale bar measures the map (1.20.1 test run, 2026-12-26).

On a projected map QGIS's map scale and the scale bar agree. On a latitude/longitude map (EPSG:4326) they do not: the full test of the 1.20.1
build printed "Scale 1:1,506,056" for Jordan on A3 while the 0-80 km bar beside it drew about 1:2,000,000 (1:2,300,000 in a project with no
ellipsoid). The scale bar measures the map's width along its horizontal middle line with the project's ellipsoid, or, with none, converts
degrees at the equator's length; the printed number now comes from that same measurement, so the line and the bar always say the same thing.
"""
import contextlib

_METRES_PER_DEGREE = 111319.49079327357   # QGIS's own degrees-to-metres factor, the one the scale bar uses with no ellipsoid


def bar_scale(width_m, frame_width_mm):
    """The denominator N of 1:N for a map frame `frame_width_mm` wide that shows `width_m` metres across. None when either is not positive. Pure."""
    if not width_m or not frame_width_mm or width_m <= 0 or frame_width_mm <= 0:
        return None
    return width_m * 1000.0 / frame_width_mm


def printed_scale(map_item):
    """The scale to print for `map_item`: QGIS's map scale on a projected map, the scale-bar measurement on a geographic one. Never raises."""
    scale = map_item.scale()
    with contextlib.suppress(RuntimeError, AttributeError, TypeError, ValueError, ZeroDivisionError):
        crs = map_item.crs()
        if not (crs.isValid() and crs.isGeographic()):
            return scale
        from qgis.core import QgsDistanceArea, QgsPointXY
        layout = map_item.layout()
        project = layout.project() if layout is not None else None
        extent = map_item.extent()
        y = (extent.yMinimum() + extent.yMaximum()) / 2.0
        ellipsoid = project.ellipsoid() if project is not None else "NONE"
        if ellipsoid and ellipsoid.upper() != "NONE":
            area = QgsDistanceArea()
            area.setSourceCrs(crs, project.transformContext())
            area.setEllipsoid(ellipsoid)
            width_m = area.measureLine(QgsPointXY(extent.xMinimum(), y), QgsPointXY(extent.xMaximum(), y))
        else:
            width_m = extent.width() * _METRES_PER_DEGREE
        measured = bar_scale(width_m, map_item.rect().width())
        if measured:
            return measured
    return scale


def live_scale_factor(map_item):
    """printed_scale / QGIS's map scale for this map: 1.0 on a projected map. An atlas page's live scale text multiplies QGIS's per-page
    map_scale by it, so each page prints the scale its bar draws. Within one country the factor changes by well under the rounding. Never raises."""
    with contextlib.suppress(RuntimeError, AttributeError, TypeError, ValueError, ZeroDivisionError):
        scale = map_item.scale()
        if scale and scale > 0:
            return printed_scale(map_item) / scale
    return 1.0
