"""
Print Layout Composition Tools for Cartogen AI.
Generates automated QgsPrintLayout compositions with title, map item, legend, scalebar, and north arrow.
"""

import contextlib
import math
import os
from types import SimpleNamespace
from .printed_scale import live_scale_factor, printed_scale
from ._layer_lookup import find_layer
from .registry import register_tool
from ._paths import resolve_output_path
from ._layout_names import layout_name_for
from ...expression_quote import quote_column
from ...logger import log_event

try:
    from qgis.core import (
        QgsProject, QgsPrintLayout, QgsLayoutItemMap, QgsLayoutItemLegend,
        QgsLayoutItemScaleBar, QgsLayoutItemLabel, QgsLayoutItemPicture,
        QgsLayoutPoint, QgsLayoutSize, QgsUnitTypes, QgsLayoutExporter,
        QgsApplication, QgsCoordinateTransform, QgsLayoutItemMapGrid,
        QgsLayoutItemMapOverview, QgsRectangle, QgsVectorLayer
    )
    from qgis.utils import iface
    try:
        from qgis.core import Qgis
    except ImportError:
        Qgis = None
    from ..qgis_compat import enum_member

    # Qt6 (QGIS 4.0) requires QGIS sip enums to be reached through their enum
    # type. QgsUnitTypes is the awkward case: these members were available
    # unscoped on QGIS 3, while current API docs give the canonical types as
    # Qgis.LayoutUnit / Qgis.DistanceUnit -- so no single spelling is safe to
    # hard-code across both majors. Resolved once here, at import.
    LAYOUT_MM = enum_member("LayoutMillimeters", QgsUnitTypes, Qgis)
    DISTANCE_KM = enum_member("DistanceKilometers", QgsUnitTypes, Qgis)
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    LAYOUT_MM = None
    DISTANCE_KM = None
    iface = None


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


# Calibrated from a real live render (QGIS 4.2.2, python-qgis.bat,
# QgsLayoutExporter.exportToImage, PNG visually inspected 2026-09-11,
# BUG-2026-09-11-1): QgsLayoutItemLabel's default font rendered one line at
# roughly 6mm tall and fit roughly 110 characters within a 180mm-wide box.
# Deliberately conservative (errs toward truncating a little early) -- not a
# generic font-metrics API call, since QgsLayoutItemLabel exposes no cheap
# way to query its actual print-DPI rendered size before drawing.
_LABEL_LINE_HEIGHT_MM = 6.0
_LABEL_CHARS_PER_MM_WIDTH = 110 / 180.0


def _text_budget(box_w_mm, box_h_mm):
    """How many characters a label box of this size can hold (the same budget _fit_text_to_box truncates to). Pure."""
    max_lines = max(1, int(box_h_mm // _LABEL_LINE_HEIGHT_MM))
    return max(20, int(max_lines * box_w_mm * _LABEL_CHARS_PER_MM_WIDTH))


def canvas_rotation(canvas):
    """The map canvas's rotation in degrees (0.0 when there is no canvas or it cannot be read). Pure apart from the call."""
    try:
        return float(canvas.rotation()) if canvas else 0.0
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="canvas_rotation", error_class=type(_exc).__name__, error=True)
        return 0.0


def _fit_text_to_box(text, box_w_mm, box_h_mm):
    """Truncates text to what a QgsLayoutItemLabel-sized box can actually
    hold, by whole words, appending an ellipsis if truncated. Exists because
    QgsLayoutItemLabel does not clip content to its own box -- confirmed
    live (BUG-2026-09-11-1): body_text longer than the box's line budget
    silently overflowed downward into the standing disclaimer footer below
    it, in portrait orientation specifically. A larger box budget alone
    doesn't fix this for an unbounded caller-supplied string; bounding the
    actual text content does, regardless of exactly how generous the box
    turns out to be in either orientation."""
    max_chars = _text_budget(box_w_mm, box_h_mm)
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars].rsplit(" ", 1)[0]
    return truncated + "…"


def _extent_to_canvas_crs(canvas, extent, source_crs):
    """Transforms extent from source_crs into the canvas's own destination
    CRS -- see the identical helper in vector_tools.py (zoom_to_layer/
    zoom_to_feature) for the full rationale. Duplicated locally rather than
    cross-imported, matching this codebase's existing convention of each
    tools module keeping its own small _find_layer_by_name-style helpers.
    Returns None when the transform fails (audit A13) -- never the untransformed extent."""
    canvas_crs = canvas.mapSettings().destinationCrs()
    if not source_crs.isValid() or source_crs == canvas_crs:
        return extent
    try:
        transform = QgsCoordinateTransform(source_crs, canvas_crs, QgsProject.instance())
        return transform.transformBoundingBox(extent)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_extent_to_canvas_crs", error_class=type(_exc).__name__, error=True)
        return None


def pick_layout_extent(canvas, full, vectors, share=0.5, margin=0.05):
    """(xmin, ymin, xmax, ymax) for the layout's main map, or None to keep the canvas view. Each argument is a bounds tuple or None. Pure.

    GitHub #129, rc48 OI-129 (2026-10-24): after "Zoom Full" the canvas shows the whole project, so a layout that follows it was framed on the
    DEM (1:20,904) and the road network, which is what the map is about, appeared only in the inset. The layout still follows what the user is
    looking at; it only steps in when the canvas is showing EVERYTHING (it contains the project's full extent) and the visible vector layers
    fill less than `share` of it, then it frames those layers with a small margin. A zoomed-in or panned canvas is left alone."""
    if not canvas or not full or not vectors:
        return None

    def area(b):
        return max(b[2] - b[0], 0.0) * max(b[3] - b[1], 0.0)

    tolerance = 1e-9 + 0.001 * max(canvas[2] - canvas[0], canvas[3] - canvas[1])
    shows_everything = (canvas[0] <= full[0] + tolerance and canvas[1] <= full[1] + tolerance
                        and canvas[2] >= full[2] - tolerance and canvas[3] >= full[3] - tolerance)
    if not shows_everything or area(canvas) <= 0 or area(vectors) <= 0 or area(vectors) >= share * area(canvas):
        return None
    pad_x, pad_y = (vectors[2] - vectors[0]) * margin, (vectors[3] - vectors[1]) * margin
    return vectors[0] - pad_x, vectors[1] - pad_y, vectors[2] + pad_x, vectors[3] + pad_y


_SCALEBAR_LABEL_MM = 14.0     # room one label needs: up to six characters of the small scale-bar font, with a gap
_NICE_STEPS = (1, 2, 5)


def scalebar_plan(scale, bar_width_mm, max_segments=4):
    """(unit, units_per_segment, segments) for a scale bar that fits `bar_width_mm` at 1:`scale` with every label clear of its neighbours, or None when the scale is not usable. Pure.

    Smoke run 2026-12-15, row A1: scale-bar labels ran together on four exported pages ("500,000,0001,000,000,000 km") although applyDefaultSize() was called, so the
    default is not trusted here: the segment length is derived from the real scale and the bar's width, in metres under 1 km and in km above, rounded to 1, 2 or 5."""
    try:
        scale, bar_width_mm = float(scale), float(bar_width_mm)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(scale) and math.isfinite(bar_width_mm)) or scale <= 0 or bar_width_mm <= 0 or scale > 1e9:
        return None
    segments = max(1, min(max_segments, int(bar_width_mm // _SCALEBAR_LABEL_MM)))
    ground_m = bar_width_mm / 1000.0 * scale             # metres the whole bar covers
    per_segment_m = ground_m / segments
    unit, divisor = ("km", 1000.0) if per_segment_m >= 1000.0 else ("m", 1.0)
    per_segment = per_segment_m / divisor
    magnitude = 10 ** math.floor(math.log10(per_segment))
    nice = max((step * magnitude for step in _NICE_STEPS if step * magnitude <= per_segment), default=magnitude)
    return unit, nice, segments


def _fit_scalebar_labels(scalebar, map_item, bar_width_mm):
    """Apply scalebar_plan to a layout scale bar; leaves the QGIS default when the map's scale cannot be read. Never raises (a layout must still be made).
    Not run in a real QGIS session from the sandbox: CI's live job is its first execution."""
    with contextlib.suppress(Exception):
        plan = scalebar_plan(printed_scale(map_item), bar_width_mm)
        if plan is None:
            return
        unit, per_segment, segments = plan
        from qgis.core import Qgis
        scalebar.setUnits(Qgis.DistanceUnit.Kilometers if unit == "km" else Qgis.DistanceUnit.Meters)
        # setUnits does not touch the printed unit text: applyDefaultSize(km) had set "km", so a bar of 200 m steps read "0 200 400 600 800 km"
        # (found 2026-12-16 in a headless render at 1:21,000; the same happens in the QGIS window whenever the plan picks metres).
        scalebar.setUnitLabel(unit)
        scalebar.setUnitsPerSegment(per_segment)
        scalebar.setNumberOfSegments(segments)
        scalebar.setNumberOfSegmentsLeft(0)


def _visible_vector_bounds(canvas):
    """Union of the extents of the checked vector layers with features, in the canvas CRS, as a bounds tuple (None when there is none)."""
    boxes = []
    root = QgsProject.instance().layerTreeRoot()
    for layer in root.checkedLayers():
        if not isinstance(layer, QgsVectorLayer) or not layer.isSpatial() or layer.featureCount() == 0:
            continue
        box = _extent_to_canvas_crs(canvas, layer.extent(), layer.crs())
        if box is not None and not box.isNull():
            boxes.append((box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()))
    if not boxes:
        return None
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _full_project_bounds(canvas):
    box = canvas.fullExtent()
    return None if box.isNull() else (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())


def padded_extent_bounds(xmin, ymin, xmax, ymax, geographic):
    """Grow a zero-width or zero-height extent so a layout map item has a usable scale.

    rc15 hand test (2026-10-06, step 12): an access-map layout zoomed to a Points layer holding a single point came out with
    "Scale unavailable", a red "Invalid scale!" box and a map stuck on "Rendering map". A one-point layer's extent is a
    zero-size rectangle, and setExtent() on it gives QGIS no scale to compute. Returns (xmin, ymin, xmax, ymax); a normal
    extent comes back unchanged. The pad is a guess at a readable neighbourhood (about 2 km), not a measured value.
    Not re-run in a real QGIS session from the sandbox."""
    if not all(math.isfinite(v) for v in (xmin, ymin, xmax, ymax)):
        return xmin, ymin, xmax, ymax
    width = xmax - xmin
    height = ymax - ymin
    if width > 0 and height > 0:
        return xmin, ymin, xmax, ymax
    pad = 0.02 if geographic else 2000.0
    # One zero dimension: pad both sides to the size of the other so the extent is not a thin sliver.
    half_w = max(width, height, pad * 2) / 2.0
    half_h = max(width, height, pad * 2) / 2.0
    cx = (xmin + xmax) / 2.0
    cy = (ymin + ymax) / 2.0
    return cx - half_w, cy - half_h, cx + half_w, cy + half_h


def _soften_graticule(grid):
    """Thin pale grid lines and small whole-number annotations.

    rc11 smoke test S7: the default graticule drew solid black lines across the map and ten-point annotations such as
    '4880000.000' that ran over the CRS/scale row under the map and off the left and right page edges. Each step is
    best-effort and independent (the API differs a little between QGIS versions): a failed one keeps that default and the
    graticule itself is still added. Not re-run in a real QGIS session from the sandbox."""
    with contextlib.suppress(Exception):
        from qgis.core import QgsLineSymbol
        grid.setLineSymbol(QgsLineSymbol.createSimple({"color": "110,110,110,110", "width": "0.12"}))
    with contextlib.suppress(Exception):
        grid.setAnnotationPrecision(0)
    # rc18 hand test N8: the right-hand annotations are drawn outside the map frame, in the gap before the legend panel, and were
    # clipped by it ("3540" cut to "354"). Left and bottom carry the coordinates; the right (and top) copies are only duplicates.
    with contextlib.suppress(Exception):
        from qgis.core import QgsLayoutItemMapGrid as _Grid
        display = getattr(_Grid, "DisplayMode", _Grid)
        side = getattr(_Grid, "BorderSide", _Grid)
        for border in ("Right", "Top"):
            grid.setAnnotationDisplay(display.HideAll, getattr(side, border))
    with contextlib.suppress(Exception):
        from qgis.core import QgsTextFormat
        fmt = QgsTextFormat()
        fmt.setSize(6)
        from qgis.PyQt.QtGui import QColor
        fmt.setColor(QColor(90, 90, 90))
        grid.setAnnotationTextFormat(fmt)


def annotation_decimals(interval):
    """Decimals the graticule annotations need so neighbouring lines do not print the same number: 0 for an interval of 1 or more, 1 for 0.5, 2 for 0.05.
    Found 2026-12-16 in a render of one point (0.02-degree frame): the fixed 0 decimals printed "44 44 44" on all three lines. Pure."""
    if not (isinstance(interval, (int, float)) and math.isfinite(interval)) or interval <= 0 or interval >= 1:
        return 0
    return min(8, math.ceil(-math.log10(interval) - 1e-9))


def _nice_interval(raw):
    """Rounds raw (a rough 'one grid line every this many map units' target) up to the
    nearest 1/2/5 x 10^n -- the same 'nice round number' convention QGIS's own scale bar
    uses, so graticule lines land on readable values (2 degrees, 0.5 degrees, 50000 meters)
    instead of an arbitrary fraction. Pure Python, no QGIS needed."""
    if raw <= 0:
        return 1.0
    magnitude = 10 ** math.floor(math.log10(raw))
    for step in (1, 2, 5, 10):
        candidate = step * magnitude
        if candidate >= raw:
            return candidate
    return 10 * magnitude


def _format_scale_denominator(n):
    """1:1234567 -> '1:1,234,567' -- the textual representative-fraction scale
    cartographic convention expects alongside (not instead of) a graphical scale bar.

    A map item with no real extent (headless layout, empty canvas) reports a NaN/inf/zero
    scale; int(round(nan)) raises, which silently dropped the whole CRS/scale info label
    (seen in the live styling tests, 2026-10-01), so degrade to text instead."""
    try:
        if n is None or n != n or n in (float("inf"), float("-inf")) or n <= 0:
            return "unavailable"
        return f"1:{round(n):,}"
    except (TypeError, ValueError, OverflowError):
        return "unavailable"


JIAF_FIELD_PREFIXES = ("jf_", "jp_", "js_")


def jiaf_layout_note(field_names):
    """The standing JIAF statement when any field name looks like a JIAF-support result field, else None. Pure."""
    if any(str(n).lower().startswith(JIAF_FIELD_PREFIXES) for n in field_names or ()):
        from .jiaf_inputs import STATEMENT
        return STATEMENT
    return None


def _visible_layer_field_names():
    """Field names of every visible vector layer in the project (main thread)."""
    names = []
    with contextlib.suppress(Exception):
        root = QgsProject.instance().layerTreeRoot()
        for node in root.findLayers():
            layer = node.layer()
            if layer is not None and node.isVisible() and hasattr(layer, "fields"):
                names.extend(f.name() for f in layer.fields())
    return names


REPORT_PORTRAIT_MAP_SHRINK_MM = 62       # a report page in portrait gives this much of the map's height to its text panel (see _page_geometry)


def _label_fits(label, text, margin=1.03):
    """True when `text` fits the height of `label` with a margin for the renderer's own line spacing. Why (rc9 hand rows C20, C25): the character budget alone let a report text need
    1.5 to 1.7 times its box. Never raises: a failed measurement counts as fitting, so the layout is still made. Needs QGIS."""
    try:
        from . import layout_style
        return layout_style.body_label_needed_mm(label, text) * margin <= label.rect().height()
    except Exception as e:
        from ...logger import log_event
        log_event("report_text_fit_failed", tag="Agent", error_class=type(e).__name__)
        return True


def _page_geometry(page_orientation, report=False):
    """Item positions in mm for the two-column layout (map left, legend/scalebar/summary column right, or stacked
    below the map in portrait). Split out of create_print_layout unchanged; the comments record the live checks."""
    info_row_h = 6
    info_row_gap = 2

    portrait = str(page_orientation).lower() == "portrait"
    _page_width, page_height = (210, 297) if portrait else (297, 210)
    if portrait:
        # A report template (sitrep, field_report, change_report, epi_bulletin) needs a real text panel: with the full-height map the panel is the 6 mm floor below, too small even for the
        # standing note, so the note ran over the footer (measured in a real QGIS 2026-11-30). The map gives up the height instead; other templates keep the proven geometry.
        map_x, map_y, map_w, map_h = 15, 26, 180, 190 - (info_row_h + info_row_gap) - (REPORT_PORTRAIT_MAP_SHRINK_MM if report else 0)
        col_x, col_w = 15, 180
        info_y, info_h = map_y + map_h + 2, info_row_h
        # legend_h shrunk 45->35 (2026-09-11, BUG-2026-09-11-1) to help
        # fund a realistic body_h below -- still ample for the handful of
        # categories a humanitarian export's legend typically carries.
        legend_y, legend_h = info_y + info_h + 4, 35
        scalebar_y, scalebar_h = legend_y + legend_h + 4, 10
        # Footer pinned to a FIXED distance from the page bottom, not
        # derived from body_y+body_h -- BUG-2026-09-11-1, live-confirmed
        # (real QgsLayoutExporter.exportToImage PNG, visually inspected):
        # QgsLayoutItemLabel does not clip content to its own box, so the
        # old body_h=6 (roughly one line) meant ANY body_text longer than
        # that silently overflowed down and visually overlapped the
        # safety-critical disclaimer footer -- exactly the multi-line
        # "bullets/findings" usage this tool's own schema description
        # encourages. Pinning the footer here first, then giving body_h
        # whatever real room remains above it (instead of a tiny
        # hardcoded constant), fixes both: the footer always sits at the
        # same predictable page position regardless of body_text length,
        # and body gets a realistic multi-line budget. Does not fully
        # eliminate overflow for an extreme body_text (the label still
        # doesn't clip) -- see BUG-2026-09-11-1 for that residual caveat.
        footer_h = 8
        footer_margin = 6
        footer_y = page_height - footer_h - footer_margin
        body_y = scalebar_y + scalebar_h + 4
        body_h = max(6, footer_y - body_y - 4)
        north_x, north_y = 175, scalebar_y
        title_w = 180
    else:
        map_x, map_y, map_w, map_h = 15, 26, 175, 155 - (info_row_h + info_row_gap)
        col_x, col_w = 195, 95
        # A report template gives its text panel 26 mm of the legend's height (measured in a real QGIS 2026-11-30: with the reading guide, figures, sources and the standing note the text needs
        # about 70 to 85 mm, the 78 mm panel was too short, and the guide was dropped or the note ran over the footer). Other templates keep the proven 88 / 78.
        legend_y, legend_h = map_y, (62 if report else 88)
        # body_h shrunk from 87 to 78 (2026-09-02) to leave room for the
        # standing disclaimer footer below, without touching any of the
        # map/legend/scalebar/title numbers confirmed against a live
        # full-Yemen export.
        # report body 104 -> 98 mm (2026-12-18, real QGIS 4.2.3 headless, rc21 row C20 "change report footer clipped"): at 104 mm the panel ended 2 mm above the footer, so the footer could not grow
        # upward, got 13 mm for five lines that need about 17, and the last disclaimer line ran off the page. The text panel is fitted to its real box, so it simply gives up the reading guide first.
        # report body 98 -> 94 mm (2026-12-23, rc24 four-row rerun, row L1): an A4 landscape sitrep footer (AI note, credits, the owner's four-line disclaimer) needed 22.85 mm and could
        # only grow to 17.5 mm, because the panel above it reached 2 mm over it; the panel gives up its last lines instead (it is fitted to its real box) and the footer no longer
        # repeats the sources the panel lists (layout_style.footer_source_entries).
        body_y, body_h = legend_y + legend_h + 4, (94 if report else 78)
        info_y, info_h = map_y + map_h + 2, info_row_h
        scalebar_y, scalebar_h = info_y + info_h + 3, 12
        north_x, north_y = map_x + map_w - 12, scalebar_y
        title_w = col_x + col_w - map_x
        # Landscape's footer position is still derived from body_y+body_h
        # (unlike portrait's fixed pinning above) -- body_h=78 here is
        # generous enough that this has been live-confirmed not to
        # collide (2026-09-05 real chat-driven session), so left as-is
        # rather than changing a path that's already been verified live.
        footer_y = body_y + body_h + 2
        footer_h = max(4, min(8, page_height - footer_y - 2))
    return SimpleNamespace(
        map_x=map_x, map_y=map_y, map_w=map_w, map_h=map_h, col_x=col_x, col_w=col_w, title_w=title_w,
        info_y=info_y, info_h=info_h, legend_y=legend_y, legend_h=legend_h, scalebar_y=scalebar_y,
        scalebar_h=scalebar_h, body_y=body_y, body_h=body_h, north_x=north_x, north_y=north_y,
        footer_y=footer_y, footer_h=footer_h)


def _info_label_text(map_item):
    """'EPSG:4326 (WGS 84)   |   Scale 1:N' from the map item as it is now. Re-run by _fit_main_map once the map has its final size (R02)."""
    map_crs = map_item.crs()
    crs_text = f"{map_crs.authid()} ({map_crs.description()})" if map_crs and map_crs.isValid() else "CRS unknown"
    return f"{crs_text}   |   Scale {_format_scale_denominator(printed_scale(map_item))}"


def extent_fully_shown(shown, target, tolerance=1e-6):
    """True when the bounds `target` lie inside the bounds `shown`, both (xmin, ymin, xmax, ymax). Pure.

    `tolerance` is a share of the target's larger side, so a fit that is exact up to floating-point rounding still counts as shown. R02 (1.20.1):
    nothing compared the printed map's extent with the data before, so a clipped map was reported as a success."""
    if not shown or not target:
        return False
    sx0, sy0, sx1, sy1 = shown
    tx0, ty0, tx1, ty1 = target
    if not all(math.isfinite(v) for v in (sx0, sy0, sx1, sy1, tx0, ty0, tx1, ty1)):
        return False
    slack = max(tx1 - tx0, ty1 - ty0, 0.0) * tolerance
    return sx0 <= tx0 + slack and sy0 <= ty0 + slack and sx1 >= tx1 - slack and sy1 >= ty1 - slack


def _bounds(rect):
    return rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()


def _map_shows_extent(map_item, target):
    """True when the map item, as it will print, shows all of `target` (a QgsRectangle in the map's CRS). A rotated map is checked against its
    visible polygon, an unrotated one against its extent."""
    rotation = 0.0
    with contextlib.suppress(Exception):
        rotation = float(map_item.mapRotation() or 0.0)
    if abs(rotation) < 1e-9:
        return extent_fully_shown(_bounds(map_item.extent()), _bounds(target))
    from qgis.core import QgsGeometry
    shown = QgsGeometry.fromQPolygonF(map_item.visibleExtentPolygon())
    slack = max(target.width(), target.height()) * 1e-6
    return shown.buffer(slack, 4).contains(QgsGeometry.fromRect(target))


def _fit_main_map(layout, map_item, target, bar_width_mm):
    """R02 (1.20.1): zoom the main map to `target` once the frame has its FINAL size, then check that the whole target is shown. Returns an
    error string, or None when the map shows all of it (or no target extent is known, in which case nothing can be checked).

    What broke (Baron's native audit A02 on Windows and Linux; code audit B1): _add_main_map sets the extent while the item is a 20 x 20 mm
    placeholder, the frame is then resized to the page geometry without re-zooming, the footer step (layout_style._reclaim_from_map) shortens it
    by up to 25%, and scale_layout re-applies the extent it recorded. Each step keeps the scale, not the area, so Jordan ADM1 printed latitudes
    29.56-33.00 of the real 29.19-33.37 and the tool said success. The scale bar is re-planned and the CRS/scale line rewritten for the final
    scale, since both were worked out from the placeholder-era scale. Not run in a real QGIS session from this sandbox: the CI live job
    (tests/test_layout_extent_fit_live.py) is its first run there, and atlas pages (driven by QGIS's own atlas fit) are not changed here."""
    if target is None or target.isNull():
        return None
    map_item.zoomToExtent(target)
    if not _map_shows_extent(map_item, target):
        b = _bounds(map_item.extent())
        t = _bounds(target)
        return ("The print layout's map would leave out part of the area (it shows "
                f"{b[0]:.4f}, {b[1]:.4f} to {b[2]:.4f}, {b[3]:.4f}; the data runs {t[0]:.4f}, {t[1]:.4f} to {t[2]:.4f}, {t[3]:.4f}), so the layout was "
                "not made. Report this; do not describe the map as complete.")
    scalebar = layout.itemById("SCALEBAR")
    if scalebar is not None:
        _fit_scalebar_labels(scalebar, map_item, bar_width_mm)
    info = layout.itemById("MAP_INFO")
    if info is not None:
        with contextlib.suppress(Exception):
            info.setText(with_scale(info.text(), printed_scale(map_item)))
    map_item.refresh()
    return None


def with_scale(info_text, scale):
    """`info_text` with its 'Scale 1:N' part replaced by the scale given; the rest (the CRS, the 'Prepared <date>' that layout_style adds) is kept. Pure.

    The first version of the R02 fit rewrote the whole line and so dropped 'Prepared <date>' (found by tests/test_output_style_live.py in the QGIS
    4.2.2 live run, 2026-12-25)."""
    import re
    new = f"Scale {_format_scale_denominator(scale)}"
    text = str(info_text or "")
    replaced, count = re.subn(r"Scale (?:1:[\d,]+|unavailable)", new, text, count=1)
    return replaced if count else text


# R09 (merged register N8): an expression QGIS evaluates when the page is drawn, so an atlas page prints the scale of ITS map, not the scale the
# layout was built at. Used only while an atlas is exported (export_layout_atlas): the rest of the time the line holds the plain number, which
# the footer and text-fit checks measure.
LIVE_SCALE_TEXT = "Scale 1:[% format_number(map_get(item_variables('MAP_MAIN'), 'map_scale'), 0) %]"


def with_live_scale(info_text, factor=1.0):
    """`info_text` with 'Scale 1:N' replaced by LIVE_SCALE_TEXT (times `factor`, printed_scale.live_scale_factor); the rest is kept. Pure."""
    import re
    live = LIVE_SCALE_TEXT if abs(factor - 1.0) < 1e-9 else LIVE_SCALE_TEXT.replace("'map_scale')", f"'map_scale') * {factor:.6f}")
    replaced, count = re.subn(r"Scale (?:1:[\d,]+|unavailable)", lambda _m: live, str(info_text or ""), count=1)
    return replaced if count else str(info_text or "")


def refresh_info_scale(layout, map_item):
    """Rewrite the 'Scale 1:N' part of MAP_INFO for the map's scale now (after a map frame is resized or re-zoomed). Never raises."""
    if map_item is None or map_item.id() != "MAP_MAIN":
        return
    info = layout.itemById("MAP_INFO")
    if info is not None:
        with contextlib.suppress(Exception):
            info.setText(with_scale(info.text(), printed_scale(map_item)))


def _add_info_label(layout, map_item, g):
    """CRS/datum + representative-fraction scale label; returns a warning string or None."""
    info_warning = None
    try:
        info_label = QgsLayoutItemLabel(layout)
        info_label.setText(_info_label_text(map_item))
        layout.addLayoutItem(info_label)
        info_label.setId("MAP_INFO")
        info_label.attemptMove(QgsLayoutPoint(g.map_x, g.info_y, LAYOUT_MM))
        info_label.attemptResize(QgsLayoutSize(g.map_w, g.info_h, LAYOUT_MM))
    except Exception as e:
        info_warning = f"Could not add the CRS/scale info label to this layout: {e}"
    return info_warning


def _add_graticule(map_item):
    """Coordinate graticule; best-effort, returns a warning string or None."""
    grid_warning = None
    try:
        grid_extent = map_item.extent()
        raw_interval = max(grid_extent.width(), grid_extent.height()) / 4.0
        interval = _nice_interval(raw_interval)
        grid = QgsLayoutItemMapGrid("Graticule", map_item)
        grid.setIntervalX(interval)
        grid.setIntervalY(interval)
        grid.setEnabled(True)
        grid.setAnnotationEnabled(True)
        map_item.grids().addGrid(grid)
        _soften_graticule(grid)
        with contextlib.suppress(Exception):
            grid.setAnnotationPrecision(annotation_decimals(interval))
    except Exception as e:
        grid_warning = f"Could not add a coordinate graticule to this layout: {e}"
    return grid_warning


def _add_inset_map(layout, map_item, g):
    """Locator/inset map; best-effort, returns a warning string or None."""
    inset_warning = None
    try:
        main_extent = map_item.extent()
        cx, cy = main_extent.center().x(), main_extent.center().y()
        zoom_factor = 6.0
        half_w = main_extent.width() * zoom_factor / 2.0
        half_h = main_extent.height() * zoom_factor / 2.0
        inset_extent = QgsRectangle(cx - half_w, cy - half_h, cx + half_w, cy + half_h)

        inset_size = 32
        inset_map = QgsLayoutItemMap(layout)
        inset_map.setRect(20, 20, 20, 20)
        inset_map.setExtent(inset_extent)
        if map_item.crs() and map_item.crs().isValid():
            inset_map.setCrs(map_item.crs())
        layout.addLayoutItem(inset_map)
        inset_map.setId("INSET_MAP")
        inset_map.attemptMove(QgsLayoutPoint(g.map_x + 2, g.map_y + 2, LAYOUT_MM))
        inset_map.attemptResize(QgsLayoutSize(inset_size, inset_size, LAYOUT_MM))
        inset_map.setFrameEnabled(True)

        overview = QgsLayoutItemMapOverview("Locator", inset_map)
        overview.setLinkedMap(map_item)
        inset_map.overviews().addOverview(overview)
    except Exception as e:
        inset_warning = f"Could not add a locator/inset map to this layout: {e}"
    return inset_warning


def _add_north_arrow(layout, map_item, g):
    north_arrow = QgsLayoutItemPicture(layout)
    svg_paths = QgsApplication.svgPaths()
    default_arrow_path = ""
    if svg_paths:
        candidate = os.path.join(svg_paths[0], "arrows", "NorthArrow_02.svg")
        if os.path.exists(candidate):
            default_arrow_path = candidate

    if default_arrow_path:
        # No setMode()/ModeRaster on QgsLayoutItemPicture -- that call
        # doesn't exist on this class. setPicturePath()'s format arg
        # defaults to FormatUnknown, which auto-detects SVG vs. raster
        # from the file extension, so a single-arg call is correct here.
        north_arrow.setPicturePath(default_arrow_path)
        layout.addLayoutItem(north_arrow)
        north_arrow.setId("NORTH_ARROW")
        north_arrow.attemptMove(QgsLayoutPoint(g.north_x, g.north_y, LAYOUT_MM))
        north_arrow.attemptResize(QgsLayoutSize(12, 12, LAYOUT_MM))
        # GitHub #165: an unlinked arrow stays at 0 degrees on a rotated map and points the wrong way. Linking it makes the
        # picture follow the map's rotation (grid north). Best-effort: a QGIS build without the call keeps the old behaviour.
        try:
            north_arrow.setLinkedMap(map_item)
        except Exception as e:
            log_event("could_not_link_the_north_arrow_to_the_map", tag="layout_tools", error_class=type(e).__name__, error=True)


def _add_report_fields(res_msg, style_report, warnings):
    if style_report.get("legend_layers") is not None:
        res_msg["legend_layers"] = style_report.get("legend_layers", [])
    if style_report.get("classification"):
        res_msg["classification"] = style_report["classification"]
    for key in ("footer_check", "legend_check", "final_page_check"):
        if style_report.get(key):
            res_msg[key] = style_report[key]
    if style_report.get("warnings"):
        res_msg["style_warnings"] = style_report["warnings"]
    for key, text in warnings.items():
        if text:
            res_msg[key] = text


def _export_layout(layout, output_path, dpi):
    """Exports by file extension; returns an error dict, or None on success."""
    ext = os.path.splitext(output_path)[1].lower()
    from .layout_wait import wait_for_items
    wait_for_items(layout)          # items drawn by a background job (an elevation profile) must be finished, or the file holds an empty frame (DEF-38)
    exporter = QgsLayoutExporter(layout)
    if ext == ".pdf":
        pdf_settings = QgsLayoutExporter.PdfExportSettings()
        pdf_settings.dpi = dpi
        result = exporter.exportToPdf(output_path, pdf_settings)
    elif ext in (".png", ".jpg", ".jpeg"):
        image_settings = QgsLayoutExporter.ImageExportSettings()
        image_settings.dpi = dpi
        from ._image_export import export_image
        result, problem = export_image(exporter, output_path, image_settings)        # R33
        if result == QgsLayoutExporter.ExportResult.Success and problem:
            return {"error": f"Export to '{output_path}' failed: {problem}."}
    else:
        return {"error": f"Unsupported output_path extension '{ext}' -- use .pdf, .png, .jpg, or .jpeg."}
    if result != QgsLayoutExporter.ExportResult.Success:
        return {"error": f"Export to '{output_path}' failed (QgsLayoutExporter result code {result})."}
    return None


def _numeric_columns(max_features=50000):
    """[[numbers]] - one list per numeric attribute field of every vector layer in the project (up to max_features features each), identifier fields left out."""
    from qgis.core import QgsProject, QgsVectorLayer
    columns = []
    for layer in QgsProject.instance().mapLayers().values():
        if not isinstance(layer, QgsVectorLayer):
            continue
        from .layout_style import is_identifier_field
        names = [f.name() for f in layer.fields() if f.isNumeric() and not is_identifier_field(f.name())]      # an id column holds 1..N and would "ground" any small figure
        cols = {n: [] for n in names}
        for i, feature in enumerate(layer.getFeatures()):
            if i >= max_features:
                break
            for n in names:
                value = feature[n]
                if isinstance(value, (int, float)):
                    cols[n].append(value)
        columns.extend(cols.values())
    return columns


def _text_words(max_features=20000):
    """The lower-case words of every text attribute value and every layer name in the project (up to max_features features per layer): what a place name in
    a bulletin may legitimately be copied from."""
    from qgis.core import QgsProject, QgsVectorLayer
    from .layout_style import words_of
    words = set()
    for layer in QgsProject.instance().mapLayers().values():
        words |= words_of(layer.name())
        if not isinstance(layer, QgsVectorLayer):
            continue
        names = [f.name() for f in layer.fields() if not f.isNumeric()]       # text (and dates, harmlessly); no field-type constants, which differ between Qt 5 and 6
        for i, feature in enumerate(layer.getFeatures()):
            if i >= max_features:
                break
            for n in names:
                words |= words_of(feature[n])
    return words


def _unfounded_names_problem(title, body_text):
    """The refusal sentence when the bulletin's title or summary names a place that no project layer holds, else None. Best-effort: a check that
    cannot run (no data to read) does not block the layout. LR-3, 2026-11-20 live run, row C25: a 'Surveillance District' the model supplied itself."""
    from . import layout_style
    names = []
    with contextlib.suppress(Exception):         # a check that cannot read the data must not block the layout
        names = layout_style.ungrounded_place_names([title, body_text], _text_words())
    if not names:
        return None
    return (f"The bulletin names places that are not in the project data: {', '.join(names)}. Nothing was built. Use place names from the layer "
            "(key_figures_from with a label_field) or leave the place name out; never name a place from memory.")


def _report_inputs(template, title, body_text, key_figures, key_figures_from):
    """(key_figures with the layer-derived ones first, None), or (None, the refusal): the key_figures_from problem, or for an epidemic bulletin a place
    name the data does not hold. Split out of create_print_layout to keep it under the complexity limit."""
    key_figures, problem = _merge_figures_from_layer(key_figures, key_figures_from)
    if problem:
        return None, problem
    if template == "epi_bulletin":
        problem = _unfounded_names_problem(title, body_text)
        if problem:
            return None, problem
    return key_figures, None


def _figures_from_layer(spec):
    """(key_figures, error) for key_figures_from = {layer_name, label_field, value_field, top_n?, order?}. The numbers come from the layer, so
    they cannot drift from it (1.18.4 smoke B8: a model typed 120,000 / 85,000 / 45,000 after reading only field names; the layer held
    94,000 / 76,000 / 52,000)."""
    from . import layout_style
    if not isinstance(spec, dict):
        return None, "key_figures_from must be an object with layer_name, label_field and value_field."
    layer = _find_layer_by_name(str(spec.get("layer_name") or ""))
    if layer is None:
        return None, f"key_figures_from: layer '{spec.get('layer_name')}' not found."
    names = [f.name() for f in layer.fields()]
    for key in ("label_field", "value_field"):
        if spec.get(key) not in names:
            return None, f"key_figures_from: {key} '{spec.get(key)}' is not a field of '{layer.name()}'. Fields: {', '.join(names)}."
    if not layer.fields().field(spec["value_field"]).isNumeric():
        return None, f"key_figures_from: value_field '{spec['value_field']}' is not numeric."
    rows = [(f[spec["label_field"]], f[spec["value_field"]]) for f in layer.getFeatures()]
    figures = layout_style.figures_from_rows(rows, spec.get("top_n", 3), spec.get("order", "highest"))
    if not figures:
        return None, f"key_figures_from: '{layer.name()}' has no numeric values in '{spec['value_field']}'."
    source = f"layer {layer.name()}, field {spec['value_field']}"
    for figure in figures:
        figure["source"] = source
    return figures, None


def _merge_figures_from_layer(key_figures, key_figures_from):
    """(key_figures, error): the layer-derived figures first, then any typed ones."""
    if not key_figures_from:
        return key_figures, None
    from_layer, problem = _figures_from_layer(key_figures_from)
    if problem:
        return key_figures, problem
    return from_layer + [f for f in (key_figures or []) if isinstance(f, dict)], None


def _prepare_template(template, body_text, zoom_to_layer, key_figures, sources):
    """Template-specific inputs (sitrep / field_report / change_report / access_map) plus the JIAF disclosure line. field_report and change_report (PLAN-023 R3-6) are built on the sitrep text panel,
    with their own headings, reading guide and standing note (layout_style.REPORT_KINDS); they do not move the map unless zoom_to_layer is given.
    Returns (template, body_text, zoom_to_layer, sitrep_args, sitrep_warning)."""
    from . import layout_style
    sitrep_warning = None
    sitrep_args = None
    if template in layout_style.REPORT_TEMPLATES:
        # HX1c: a one-page situation report. The text panel is built from what the caller supplies (summary in body_text, key figures,
        # sources) plus a standing handling note and the preparation date; nothing is written on the caller's behalf.
        visible = [e["name"] for e in layout_style.visible_layer_entries() if e["visible"]]
        if template == "sitrep" and not zoom_to_layer:
            zoom_to_layer = layout_style.access_zoom_layer_name(visible) or ""
        if not layout_style.sitrep_has_content(body_text, key_figures, sources):
            sitrep_warning = ("No summary, key figures or sources were supplied, so the report holds only the standing note. "
                              "Do not fill it with unverified content: pass the figures from the analysis results.")
        # Built at the point the label box size is known (below), so that a long summary is shortened and the sources and the
        # handling note are not: plain truncation would cut exactly the end of the text, where they sit.
        unverified = []
        try:
            pool = layout_style.build_number_pool(_numeric_columns())
            unverified = layout_style.unverified_figure_labels(key_figures, pool)
        except Exception as exc:   # checking is best-effort; a layout is still made, but the reply says the figures were not checked
            sitrep_warning = (sitrep_warning + " " if sitrep_warning else "") + f"The key figures could not be checked against the project data ({exc})."
        if unverified and template == "epi_bulletin":
            # A public-health bulletin must not carry a number that is not in the data, not even with a mark beside it (row C25, 2026-11-20: a
            # top-3 of 20 and 18 cases against a maximum of 15). The figure is left out and the reply says so.
            key_figures = layout_style.drop_figures(key_figures, unverified)
            sitrep_warning = (sitrep_warning + " " if sitrep_warning else "") + (
                f"These key figures were not found in the project data and were LEFT OUT of the bulletin: {', '.join(unverified)}. "
                "Use key_figures_from (a layer, a label field and a value field) so the numbers come from the data, and never type a figure from memory.")
            unverified = []
        if unverified:
            sitrep_warning = (sitrep_warning + " " if sitrep_warning else "") + (
                f"These key figures were not found in any project layer and are marked {layout_style.UNVERIFIED_FIGURE_MARK} on the layout: "
                f"{', '.join(unverified)}. Take figures from the data with key_figures_from, or from a tool result that is also written to a layer field; "
                "never type a figure from memory.")
        guide = layout_style.access_reading_guide(visible) if template == "sitrep" else layout_style.REPORT_KINDS[template][2]
        if template == "change_report":
            guide = layout_style.change_report_guide([e["layer"].customProperty("cartogen_look") for e in layout_style.visible_layer_entries() if e["visible"]])
        sitrep_args = (body_text, key_figures, sources, guide, unverified, template)
        body_text = "sitrep"
    if template == "access_map":
        visible = [e["name"] for e in layout_style.visible_layer_entries() if e["visible"]]
        if not zoom_to_layer:
            zoom_to_layer = layout_style.access_zoom_layer_name(visible) or ""
        if not body_text:
            body_text = layout_style.access_reading_guide(visible)
    jiaf_note = None
    if template not in layout_style.REPORT_TEMPLATES:
        jiaf_note = jiaf_layout_note(_visible_layer_field_names())
        if jiaf_note and jiaf_note not in (body_text or ""):
            # rc22 hand test J16 (issue 229): a layout of JIAF-support results left without the statement that this is not the JIAF
            # method and not endorsed by OCHA or the IASC. Added by the code whenever such a layer is visible, not left to the model.
            body_text = (body_text + "\n" if body_text else "") + jiaf_note
    return template, body_text, zoom_to_layer, sitrep_args, sitrep_warning


def _canvas_free_map_crs(target_layer):
    """The CRS the layout's main map uses when there is no canvas: the project's, else (a project built headless has none until someone sets one, where the
    QGIS window gives it the first layer's) the CRS of the target or first ticked layer. Without any the map's units are unknown and the scale bar came out
    millions of mm wide (live CI, 2026-12-16). Never changes the project: an earlier version did and leaked a CRS into the next test."""
    project = QgsProject.instance()
    if project.crs().isValid():
        return project.crs()
    if target_layer is not None:
        layers = [target_layer]
    else:
        layers = [n.layer() for n in project.layerTreeRoot().findLayers() if n.isVisible() and n.layer() is not None]
    return next((lyr.crs() for lyr in layers if lyr.crs().isValid()), project.crs())


def _canvas_free_map_extent(target_layer):
    """The extent for the layout's main map when there is no map canvas (QGIS run headless, iface is None): the target layer, or else every project layer
    that is ticked, in the project CRS, padded like the canvas path. None when there is nothing to frame (no layers), which keeps the old behaviour.

    Why (audit of 2026-12-16, headless render of layout_check_script.py in real QGIS 4.2.2): with no canvas nothing ever called setExtent, so the main
    map kept its default extent and every page came out with an empty map frame and "Scale unavailable". A person in the QGIS window always has a canvas,
    so this is not what a hand tester sees; it is what a headless check, a script or a test sees, and it made the headless pages useless as a check."""
    try:
        project = QgsProject.instance()
        if target_layer is not None:
            layers = [target_layer]
        else:
            root = project.layerTreeRoot()
            layers = [n.layer() for n in root.findLayers() if n.isVisible() and n.layer() is not None]
        crs = _canvas_free_map_crs(target_layer)
        box = QgsRectangle()
        for layer in layers:
            extent = layer.extent()
            if extent.isNull():
                continue
            if crs.isValid() and layer.crs().isValid() and layer.crs() != crs:
                extent = QgsCoordinateTransform(layer.crs(), crs, project).transformBoundingBox(extent)
            box.combineExtentWith(extent)
        if box.isNull():
            return None
        b = (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())
        padded = padded_extent_bounds(*b, crs.isGeographic() if crs.isValid() else True)
        return QgsRectangle(*padded)
    except Exception as exc:    # a layout must still be made if the extent cannot be judged
        log_event("swallowed_exception", tag="Tools", tool="_canvas_free_map_extent", error_class=type(exc).__name__, error=True)
        return None


def _layout_map_extent(target_layer, canvas):
    """(the extent the layout's main map shows, None), or (None, the error reply) when the target layer cannot be transformed. With a target layer the
    canvas is zoomed to its padded extent; otherwise the extent is picked from the canvas, the project and the visible layers. Split out of
    create_print_layout (LR-21, no behaviour change)."""
    map_extent = None
    if target_layer is not None and canvas:
        map_extent = _extent_to_canvas_crs(canvas, target_layer.extent(), target_layer.crs())
        if map_extent is None:
            return None, {"error": f"Could not transform '{target_layer.name()}' from {target_layer.crs().authid()} into the map CRS, so the layout was not created."}
        # best-effort: keep the layer's own extent rather than fail the layout
        with contextlib.suppress(Exception):
            _b = (map_extent.xMinimum(), map_extent.yMinimum(), map_extent.xMaximum(), map_extent.yMaximum())
            _padded = padded_extent_bounds(*_b, canvas.mapSettings().destinationCrs().isGeographic())
            # A null extent (an empty layer) is all zeros: padding it would centre the map on (0, 0), so it keeps the old
            # fallback instead. A single point is not null, only zero-size, and is the case padded here.
            if _padded != _b and not map_extent.isNull():
                map_extent = QgsRectangle(*_padded)
        canvas.setExtent(map_extent)
        canvas.refresh()
    if map_extent is None and not canvas:
        map_extent = _canvas_free_map_extent(target_layer)
    if map_extent is None and canvas:
        with contextlib.suppress(Exception):    # a layout must still be made if the extent cannot be judged
            c = canvas.extent()
            picked = pick_layout_extent((c.xMinimum(), c.yMinimum(), c.xMaximum(), c.yMaximum()), _full_project_bounds(canvas),
                                        _visible_vector_bounds(canvas))
            if picked:
                map_extent = QgsRectangle(*picked)
            _log_extent_pick(c, _full_project_bounds(canvas), _visible_vector_bounds(canvas), picked)
    return map_extent, None


def _log_extent_pick(canvas_rect, full, vectors, picked):
    """Metadata-only trace of why the layout's main frame was (not) re-framed: area ratios and a yes/no, never coordinates.
    Why (smoke run 2026-12-15, row E3 step 2): with only smoke_dem and smoke_points ticked the main frame still showed the whole DEM although
    test_layout_extent_pick pins that case; the cause cannot be read from the code, so the next live rerun records which input defeated the rule.
    Not verified in a real QGIS session from the sandbox."""
    def area(b):
        return max(b[2] - b[0], 0.0) * max(b[3] - b[1], 0.0) if b else 0.0
    canvas_area = max(canvas_rect.width(), 0.0) * max(canvas_rect.height(), 0.0)
    full_area = area(full)
    log_event("layout_extent_pick", tag="Tools", reframed=bool(picked), has_full=bool(full), has_vectors=bool(vectors),
              vectors_to_canvas=round(area(vectors) / canvas_area, 3) if canvas_area else None,
              canvas_to_full=round(canvas_area / full_area, 3) if full_area else None)


def export_status(output_path):
    """What create_print_layout says about the file, so a request for "a PDF" cannot end with a layout in the project and a reply that sounds
    like a file exists. 2026-11-20 live run (rows C25, C26, Haiku): the PDF was never written; the model left output_path out, the tool built the
    layout only (as documented) and its reply carried no word about that. Pure."""
    if output_path:
        return {"exported": True}
    return {"exported": False,
            "export_note": "No file was written: no output_path was given, so the layout exists in the project only. To get a PDF or image, call "
                           "create_print_layout again with output_path (a .pdf/.png path, or a folder), and tell the user the file only exists after that. "
                           "Say plainly that no file was written; never say the user asked for no export or that it is their preference, unless they said so."}


def _early_export_checks(title, output_path, requested_output, confirmed, arguments):
    """(request, early_result). `request` holds the output path (a folder gets its default file name), the dpi (a preset becomes a number), the
    page size and orientation and the profile (PLAN-014 phase 2b: explicit arguments beat the profile, the profile beats the defaults). early_result
    is an error or, for a map that would draw protected layers into a file, the confirm card (PLAN-011 phase B); None when the build may go ahead."""
    from .layout_options import export_dpi, resolve_export_target
    from .layout_page_scale import validate_page_size
    from .map_profiles import load_profile
    profile, problem = ({}, None) if not arguments.get("profile") else load_profile(arguments["profile"])
    profile = profile or {}
    page_size = arguments.get("page_size") or profile.get("page_size") or "A4"
    orientation = arguments.get("page_orientation") or profile.get("orientation") or "Landscape"
    preset = arguments.get("preset") or profile.get("export_preset")
    output_path = resolve_export_target(output_path, title, arguments.get("output_format"), pattern=profile.get("file_name_pattern"))
    dpi, dpi_problem = export_dpi(preset, arguments.get("dpi"), 300)
    problem = problem or dpi_problem or validate_page_size(page_size)[1]
    request = {"output_path": output_path, "dpi": dpi, "page_size": page_size, "page_orientation": orientation, "profile": profile,
               "profile_name": arguments.get("profile") if profile else None, "preset": preset}
    if problem:
        return request, {"error": problem}
    if not confirmed:
        from .layout_export_checks import build_time_preview
        card = {**arguments, "output_path": requested_output, "dpi": dpi, "page_size": page_size, "page_orientation": orientation}
        return request, build_time_preview("create_print_layout", card, output_path)
    return request, None


def _remember_profile(layout, profile, name=None):
    """Stores the profile (and its name, PLAN-016) on the layout so later exports and checks use its file name pattern, export preset and
    required elements. The stored copy keeps the sign-off that was printed in the footer; the name lets an export re-read the file."""
    if profile:
        import json
        layout.setCustomProperty("cartogen_ai/profile_json", json.dumps(profile))
        if name:
            layout.setCustomProperty("cartogen_ai/profile_name", str(name))


def map_layer_names(layers, template, key_figures_from, zoom_to_layer):
    """(names the main map is limited to, or [] for every ticked layer; error text or None). Pure.

    rc23 four-row rerun, L1 request 6 (2026-12-22): "an A4 situation report of food insecurity" drew every ticked layer of the project, so the
    health facilities, their density and the rainfall anomaly sat on a food-insecurity map, and the legend frame had to drop one entry to fit. The plugin's
    own check reported it ("unrelated layers still appear") and the model had no way to choose. `layers` chooses; a sitrep with key_figures_from defaults
    to its key-figure layer and the layer it zooms to."""
    if layers:
        if isinstance(layers, str):
            layers = [layers]
        names = [str(n).strip() for n in layers if str(n or "").strip()]
        return list(dict.fromkeys(names)), None
    if template == "sitrep" and isinstance(key_figures_from, dict) and str(key_figures_from.get("layer_name") or "").strip():
        names = [str(key_figures_from["layer_name"]).strip()]
        if str(zoom_to_layer or "").strip():
            names.append(str(zoom_to_layer).strip())
        return list(dict.fromkeys(names)), None
    return [], None


def choose_map_layers(layers, template, key_figures_from, zoom_to_layer):
    """(the QGIS layers the main map draws, top first in the project's order, or []; an error result or None). A layer named in `layers` that is not in
    the project is an error; a default (sitrep) layer that is missing just leaves the map drawing every ticked layer, as before."""
    names, _ = map_layer_names(layers, template, key_figures_from, zoom_to_layer)
    if not names:
        return [], None
    found, missing = [], []
    for name in names:
        layer = _find_layer_by_name(name)
        (found if layer is not None else missing).append(layer if layer is not None else name)
    if missing:
        if layers:
            return [], {"error": f"Layer(s) not found for the map: {', '.join(missing)}. Use the exact layer names, or omit layers to draw every ticked layer."}
        return [], None
    try:
        order = [lyr.id() for lyr in QgsProject.instance().layerTreeRoot().layerOrder()]
        found.sort(key=lambda lyr: order.index(lyr.id()) if lyr.id() in order else len(order))
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="choose_map_layers", error_class=type(_exc).__name__, error=True)
    return found, None


def _add_main_map(layout, project, target_layer, canvas):
    """The page's main map item, sized later by the caller's page geometry. (item, None, target extent), or (None, error result, None) when the
    extent cannot be worked out. The target extent is what _fit_main_map zooms to and checks once the frame has its final size (R02)."""
    map_extent, extent_error = _layout_map_extent(target_layer, canvas)
    if extent_error:
        return None, extent_error, None
    map_item = QgsLayoutItemMap(layout)
    # A freshly constructed QgsLayoutItemMap has a zero-size rect, and
    # setExtent() on a zero-size item produces a degenerate scale --
    # QGIS then falls back to a hugely zoomed-out view, which renders as
    # a solid ocean-blue rectangle on an OSM basemap (the blank-map bug
    # seen in exported layouts). Giving the item a nonzero placeholder
    # rect before setExtent() is the documented PyQGIS cookbook order.
    map_item.setRect(20, 20, 20, 20)
    if not canvas and not project.crs().isValid():
        map_item.setCrs(_canvas_free_map_crs(target_layer))      # before setExtent: the extent is in this CRS
    if map_extent is not None:
        map_item.setExtent(map_extent)
    elif canvas:
        map_item.setExtent(canvas.extent())
    # rc22 smoke F3: the canvas was rotated 30 degrees, but the layout's map (and so the linked north arrow) came out at 0 --
    # the saved layout held mapRotation 0. The layout map follows the view the user is looking at.
    rotation = canvas_rotation(canvas)
    if rotation:
        map_item.setMapRotation(rotation)
    layout.addLayoutItem(map_item)
    map_item.setId("MAP_MAIN")
    target = map_extent
    if target is None and canvas:
        with contextlib.suppress(Exception):
            target = QgsRectangle(canvas.extent())
    return map_item, None, target


def _add_title_legend_and_scalebar(layout, map_item, title, g):
    """Size the main map, then add the masthead title, the legend and the scale bar at the page geometry `g`."""
    map_x, map_y, map_w, map_h = g.map_x, g.map_y, g.map_w, g.map_h
    col_x, col_w, title_w = g.col_x, g.col_w, g.title_w
    legend_y, legend_h = g.legend_y, g.legend_h
    scalebar_y, scalebar_h = g.scalebar_y, g.scalebar_h
    map_item.attemptMove(QgsLayoutPoint(map_x, map_y, LAYOUT_MM))
    map_item.attemptResize(QgsLayoutSize(map_w, map_h, LAYOUT_MM))

    # Title Label -- spans the full page width (map + side column) as a
    # masthead, rather than only over the map.
    title_label = QgsLayoutItemLabel(layout)
    title_label.setText(title)
    layout.addLayoutItem(title_label)
    title_label.setId("TITLE")
    title_label.attemptMove(QgsLayoutPoint(map_x, 8, LAYOUT_MM))
    title_label.attemptResize(QgsLayoutSize(title_w, 14, LAYOUT_MM))

    # Legend Item -- resizeToContents defaults to True, which always
    # expands the item to its full natural content width regardless of
    # any attemptResize() call, so a legend with long category labels
    # simply overflows past the page's right edge with no visible error
    # (a real bug seen in a live export). Disabling it first makes the
    # explicit resize below actually constrain the box, which also makes
    # QGIS wrap long labels within that width instead of overflowing.
    legend = QgsLayoutItemLegend(layout)
    legend.setLinkedMap(map_item)
    legend.setResizeToContents(False)
    layout.addLayoutItem(legend)
    legend.setId("LEGEND")
    legend.attemptMove(QgsLayoutPoint(col_x, legend_y, LAYOUT_MM))
    legend.attemptResize(QgsLayoutSize(col_w, legend_h, LAYOUT_MM))

    # Scalebar Item -- a fixed 1000m/segment setting only fits the zoom it was tuned for; at a full-country extent (after zoom_to_layer
    # above) the numbers and bar overlapped in the export (seen live). applyDefaultSize() picks a segment count/size FOR THE MAP'S SCALE.
    scalebar = QgsLayoutItemScaleBar(layout)
    scalebar.setLinkedMap(map_item)
    scalebar.setUnits(DISTANCE_KM)
    scalebar.applyDefaultSize(DISTANCE_KM)
    layout.addLayoutItem(scalebar)
    scalebar.setId("SCALEBAR")
    scalebar.attemptMove(QgsLayoutPoint(map_x, scalebar_y, LAYOUT_MM))
    scalebar.attemptResize(QgsLayoutSize(min(90, map_w - 15), scalebar_h, LAYOUT_MM))
    _fit_scalebar_labels(scalebar, map_item, min(90, map_w - 15))


def _add_body_panel(layout, body_text, sitrep_args, g):
    """The summary/sitrep text panel below the legend; nothing when there is no text."""
    if not body_text:
        return
    col_x, col_w, body_y, body_h = g.col_x, g.col_w, g.body_y, g.body_h
    body_label = QgsLayoutItemLabel(layout)
    if sitrep_args is not None:
        from . import layout_style
        summary, figures, srcs, guide, unverified_labels, report_kind = sitrep_args
        body_label.attemptMove(QgsLayoutPoint(col_x, body_y, LAYOUT_MM))
        body_label.attemptResize(QgsLayoutSize(col_w, body_h, LAYOUT_MM))       # sized first, so the text can be measured against the real box
        layout_style.apply_body_format(body_label)                             # and in the font the page is printed with
        body_label.setText(layout_style.sitrep_body(summary, figures, srcs, guide, max_chars=_text_budget(col_w, body_h),
                                                    unverified_labels=unverified_labels, kind=report_kind,
                                                    fits=lambda candidate: _label_fits(body_label, candidate)))
    else:
        body_label.setText(_fit_text_to_box(body_text, col_w, body_h))
    layout.addLayoutItem(body_label)
    body_label.setId("BODY_TEXT")
    body_label.attemptMove(QgsLayoutPoint(col_x, body_y, LAYOUT_MM))
    body_label.attemptResize(QgsLayoutSize(col_w, body_h, LAYOUT_MM))


def _add_footer(layout, g):
    """The fixed AI-generated warning footer, spanning the map and the side column."""
    map_x, col_x, col_w, footer_y, footer_h = g.map_x, g.col_x, g.col_w, g.footer_y, g.footer_h
    footer_label = QgsLayoutItemLabel(layout)
    footer_label.setText("AI-generated -- verify before operational, humanitarian, or safety use.")
    layout.addLayoutItem(footer_label)
    footer_label.setId("FOOTER")
    footer_x = map_x
    footer_w = (col_x + col_w) - map_x
    # footer_y/footer_h are already set above (portrait: pinned to a
    # fixed page-bottom distance; landscape: derived from body_y+body_h,
    # unchanged) -- not recomputed here so portrait's fix above actually
    # takes effect instead of being immediately overwritten by the old
    # body-derived formula.
    footer_label.attemptMove(QgsLayoutPoint(footer_x, footer_y, LAYOUT_MM))
    footer_label.attemptResize(QgsLayoutSize(footer_w, footer_h, LAYOUT_MM))


@register_tool(
    "create_print_layout",
    "Create a map print layout composition with title, legend, scalebar, north arrow, and an "
    "optional summary text panel -- then optionally export it. Exports at output_path if given: "
    "'.pdf' for a vector PDF, '.png'/'.jpg'/'.jpeg' for a raster image at the given dpi (default "
    "300, print quality). ALWAYS use this instead of hand-writing QgsPrintLayout/QgsLayoutItemMap/"
    "QgsLayoutExporter code via execute_pyqgis_script, even for a richer composition than this tool's "
    "parameters look like they cover -- body_text accepts multi-line text (use \\n between bullets/"
    "findings for a summary panel), and the legend/scale bar/north arrow are already included, so "
    "accepting this tool's defaults for those is strongly preferred over reimplementing the "
    "object-graph by hand. Hand-written layout code has repeatedly produced silently broken exports "
    "in live testing (a blank map area with no visible error, and real PyQGIS/Qt API mistakes, e.g. "
    "QFont.Italic and QgsLegendStyle.Item are not real attributes) that this tool doesn't have. The "
    "map area captures whatever extent is currently on screen -- pass zoom_to_layer to fit a specific "
    "layer's full extent first (e.g. the national boundary layer for a country-wide sitrep map); "
    "otherwise a stale or zoomed-in canvas view produces a cropped map missing large parts of the "
    "area of interest. `title` and `body_text` must only describe real, verified findings -- never "
    "invent incidents, casualties, threat assessments, severity ratings, or other real-world claims "
    "to make a report look complete. If you don't have verified data for what's being asked, say so "
    "in your chat response instead of writing placeholder or invented content into this layout -- a "
    "printed/exported layout reads as an authoritative finished document, not a draft, so anything "
    "fabricated here is far more likely to be trusted and acted on than the same claim in chat. Every "
    "export from this tool carries a standing disclaimer footer for exactly this reason, but that "
    "does not excuse writing fabricated content in the first place. Also includes a coordinate "
    "graticule, a CRS/datum + representative-fraction scale label ('1:N', alongside the graphical "
    "scale bar), and -- when include_inset_map is true -- a small locator/inset map showing where "
    "the main map sits within a wider surrounding area.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "page_orientation": {"type": "string", "description": "'Landscape' (default) or 'Portrait'."},
            "output_path": {"type": "string", "description": "Where to export -- '.pdf' for a vector PDF, '.png'/'.jpg'/'.jpeg' for a raster image. Omit to create the layout in the project without exporting."},
            "dpi": {"type": "integer", "description": "Export resolution in DPI, for both PDF and image export. Defaults to 300 (print quality)."},
            "profile": {"type": "string", "description": "Name of a saved map profile (a JSON file the organisation keeps in the project's cartogen_profiles folder or the QGIS profile folder) that sets page size, orientation, export preset, file name pattern and required elements. Explicit arguments beat the profile."},
            "page_size": {"type": "string", "description": "Page size: 'A4' (default), 'A3', 'A2' or 'A1'. The same layout is scaled up, and the map shows the same area larger."},
            "preset": {"type": "string", "description": "Export purpose instead of a dpi number: 'draft' (96), 'web' (150) or 'print' (300). An explicit dpi wins."},
            "output_format": {"type": "string", "description": "Only when output_path is a FOLDER: 'pdf' (default), 'png' or 'jpg'. The file is then named <title>_<date>.<format>."},
            "body_text": {"type": "string", "description": "Optional summary/sitrep text shown in a panel on the layout (e.g. priority findings, data sources)."},
            "zoom_to_layer": {"type": "string", "description": "Name of a layer to fit the map to its full extent before capturing it, e.g. the national boundary layer for a full-country sitrep map. Omit to use whatever extent the canvas currently shows."},
            "template": {"type": "string", "description": "'standard' (default), 'access_map', 'sitrep', 'field_report', 'change_report' or 'epi_bulletin'. 'access_map': for the result of a service-area / facility-access analysis. Fits the map to the reach layer when zoom_to_layer is omitted, lists the reach polygon, access points and cost-graded roads first in the legend, and (when body_text is empty) adds a short 'how to read this map' guide for the layers present. 'sitrep': a one-page situation report; body_text is the situation summary, key_figures and sources fill the KEY FIGURES and SOURCES sections, and a standing handling note (estimates, no exact locations of people or sensitive sites) and the preparation date are always added. 'field_report' (one field: body_text is the field summary, key_figures the index readings with their dates and units) and 'change_report' (two dates: key_figures the change figures such as hectares lost, gained and stable) use the same panel with a reading guide and a standing note of their own: index values are not a yield or rate recommendation; change classes are a screening, not a survey. They keep the map where it is unless zoom_to_layer is given. 'epi_bulletin' (an epidemic bulletin: body_text is the summary, key_figures the case and rate figures with the date they were reported to, sources the data sources) uses the same panel with a METHOD AND LIMITS note of its own: rates are crude and for areas not individuals, areas under 5 cases are not shown, a cluster is not a cause. It keeps the map where it is unless zoom_to_layer is given."},
            "key_figures": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "value": {"type": "string"}, "source": {"type": "string"}}, "required": ["label", "value"]}, "description": "For template='sitrep': up to 8 headline figures, each copied from a tool result (never estimated or remembered), e.g. {label: 'People within 1 hour of a clinic', value: '412,000 (estimate)', source: 'population_access_gap'}."},
            "key_figures_from": {"type": "object", "properties": {"layer_name": {"type": "string"}, "label_field": {"type": "string"}, "value_field": {"type": "string"}, "top_n": {"type": "integer"}, "order": {"type": "string", "description": "'highest' (default) or 'lowest'"}}, "required": ["layer_name", "label_field", "value_field"], "description": "For template='sitrep': take the headline figures straight from a layer, e.g. {layer_name: 'admin_units', label_field: 'ADM2_EN', value_field: 'people_in_need', top_n: 3}. The numbers are read from the layer, so they cannot be mistyped; prefer this over typing figures. Any typed key_figures whose number is not found in a project layer (a value, or a total, minimum, maximum, mean or count of a numeric field) is marked 'not found in the project data' on the layout and listed in the reply."},
            "title_block": {"type": "object", "description": "For template 'engineering_sheet': {project, datum, units, revision, drawn_by, sheet}; each a short text. Missing fields print as 'not stated'.", "additionalProperties": {"type": "string"}},
            "sources": {"type": "array", "items": {"type": "string"}, "description": "For template 'sitrep', 'field_report', 'change_report' or 'epi_bulletin': the data sources behind the figures, e.g. ['OCHA COD-AB 2024', 'WorldPop 2020']."},
            "include_inset_map": {"type": "boolean", "description": "Add a small locator/inset map (zoomed out ~6x from the main map, same center) showing the main map's location within its wider region. Defaults to true."},
            "layers": {"type": "array", "items": {"type": "string"}, "description": "Optional: the layers the main map draws and the legend lists, by name (for a report about one theme, that layer and the boundaries). "
                                                                               "Omit to draw every layer ticked in the project; with template 'sitrep' and key_figures_from, the map then draws only that layer and zoom_to_layer."},
        },
        "required": ["title"],
    },

    keywords=[
        "one page pdf", "one-page pdf", "a4 poster", "a3 layout", "printable poster", "poster of the", "legend on the right", "north arrow and a scale bar",
        "printable map", "print the map", "printed map", "map for printing", "map with a legend",
    ],
)
def create_print_layout(title: str, page_orientation: str | None = None, output_path: str = "", dpi: int | None = None, body_text: str = "", zoom_to_layer: str = "", include_inset_map: bool = True, template: str = "standard", key_figures=None, sources=None, key_figures_from=None, confirmed: bool = False, preset: str | None = None, output_format: str = "pdf", page_size: str | None = None, profile: str | None = None, title_block=None, layers=None):
    requested_output = output_path
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    request, early = _early_export_checks(title, output_path, requested_output, confirmed, {
        "title": title, "page_orientation": page_orientation, "dpi": dpi, "body_text": body_text, "zoom_to_layer": zoom_to_layer,
        "include_inset_map": include_inset_map, "template": template, "key_figures": key_figures, "sources": sources,
        "key_figures_from": key_figures_from, "preset": preset, "output_format": output_format, "page_size": page_size, "profile": profile,
        **({"layers": layers} if layers else {})})
    if early:
        return early
    output_path, dpi, page_size, page_orientation = request["output_path"], request["dpi"], request["page_size"], request["page_orientation"]

    layout_manager = pending_layout = None
    committed = False

    try:
        requested = str(template or "").lower()
        template = requested if requested in ("access_map", "sitrep", "field_report", "change_report", "epi_bulletin", "engineering_sheet") else "standard"
        key_figures, problem = _report_inputs(template, title, body_text, key_figures, key_figures_from)
        if problem:
            return {"error": problem}
        template, body_text, zoom_to_layer, sitrep_args, sitrep_warning = _prepare_template(
            template, body_text, zoom_to_layer, key_figures, sources)
        if template == "engineering_sheet":
            from . import layout_style as _engineering_style
            body_text, missing_fields = _engineering_style.engineering_block(title_block)
            if missing_fields:
                sitrep_warning = (f"The title block has no {', '.join(missing_fields)}: they are printed as 'not stated'. A drawing must state its datum and units; give them in title_block "
                                  "(they are never guessed).")
        target_layer = None
        if zoom_to_layer:
            target_layer = _find_layer_by_name(zoom_to_layer)
            if target_layer is None:
                return {"error": f"Layer '{zoom_to_layer}' not found"}

        project = QgsProject.instance()
        layout_name = layout_name_for(title)

        # Audit F28 (#164): the same-name layout used to be removed FIRST, so any later error (a bad output_path, a failed
        # export, an exception while building) lost the user's previous layout. The replacement is now built under a
        # temporary name and only swapped in once it has been built and exported; on any failure it is removed and the old
        # layout is left exactly as it was.
        layout_manager = project.layoutManager()
        layout = QgsPrintLayout(project)
        layout.initializeDefaults()
        layout.setName(temporary_layout_name(layout_name))
        pending_layout = layout

        # Handle page orientation
        page = layout.pageCollection().pages()[0]
        if page_orientation.lower() == "portrait":
            page.setPageSize(QgsLayoutSize(210, 297, LAYOUT_MM))
        else:
            page.setPageSize(QgsLayoutSize(297, 210, LAYOUT_MM))

        layout_manager.addLayout(layout)

        canvas = iface.mapCanvas() if iface else None
        map_item, extent_error, map_target = _add_main_map(layout, project, target_layer, canvas)
        if extent_error:
            return extent_error
        map_layers, layers_error = choose_map_layers(layers, template, key_figures_from, zoom_to_layer)
        if layers_error:
            return layers_error
        if map_layers:
            map_item.setLayers(map_layers)
            map_item.setKeepLayerSet(True)

        # Geometry for a two-column layout: map on the left, a fixed-width
        # legend/scalebar/summary column on the right (landscape) or stacked
        # below the map (portrait). Chosen so the right column's items never
        # cross the map's own right edge and never run past the page's own
        # margins -- a previous version placed the legend column 15mm inside
        # the map's right edge, invisible on a small/zoomed-in map but a
        # real overlap once zoom_to_layer above made full-country maps the
        # norm. Only the landscape numbers have been confirmed against a
        # live full-Yemen export; portrait is analogous but unverified.
        # Fixed budget for the new CRS/datum + representative-fraction-scale info row
        # (Phase 3, 2026-09-19) -- carved out of map_h in both orientations rather than
        # touching any already-live-verified footer/body position (BUG-2026-09-11-1's
        # footer-overlap history is exactly the failure mode this avoids repeating).
        g = _page_geometry(page_orientation, report=sitrep_args is not None or template == "engineering_sheet")
        _add_title_legend_and_scalebar(layout, map_item, title, g)

        # CRS/datum + textual representative-fraction scale ("1:N") -- ISO 19115/OCHA
        # cartographic metadata the exported layout previously had no way to show, sitting
        # alongside (not replacing) the graphical scale bar above, which alone doesn't
        # state the CRS/datum or an exact numeric ratio. Uses the map item's own crs()/
        # scale() (set after setExtent() above, so this reflects the actual rendered
        # extent) rather than the source layer's CRS, since the map item may be
        # reprojecting on render.
        info_warning = _add_info_label(layout, map_item, g)

        # Coordinate graticule -- OCHA/humanitarian map standards call for a coordinate
        # grid for tactical navigation, which the layout previously had no way to show.
        # Interval derived from the map's own extent (roughly one line per quarter of the
        # visible width, rounded to a nice 1/2/5 value) so it's proportionate whether the
        # map is a single city or a full country. Best-effort: wrapped so a grid-API
        # mismatch on some QGIS version degrades to "no grid" rather than failing the
        # whole layout, consistent with this file's existing method is None guards
        # elsewhere for the same class of cross-version risk.
        grid_warning = _add_graticule(map_item)

        # Locator/inset map -- shows where the main map sits within a wider surrounding
        # area, an OCHA-standard element the layout previously had no way to show. Zoomed
        # out from the main map's own extent (same center, ~6x wider) rather than
        # depending on a separate administrative-boundary layer being present, so this
        # works on any project. Placed in the map's own top-left corner (the north arrow
        # already occupies the top-right in both orientations) via a QgsLayoutItemMapOverview
        # linked back to the main map, which draws the "you are here" outline automatically.
        inset_warning = _add_inset_map(layout, map_item, g) if include_inset_map else None

        # North Arrow Picture Item
        _add_north_arrow(layout, map_item, g)

        # Optional summary/sitrep panel -- placed below the legend, same
        # column width, so long lines wrap within the page instead of
        # overflowing into the map. Plain QgsLayoutItemLabel default mode
        # (font text, not HTML) is used deliberately: it's what title_label
        # above already relies on working without an explicit setMode()
        # call, so this stays on the same, already-proven code path rather
        # than introducing an unverified enum reference.
        _add_body_panel(layout, body_text, sitrep_args, g)

        _add_footer(layout, g)

        # Look only (positions/sizes above are untouched): typography, panels, a legend of the VISIBLE layers, the
        # preparation date and a classification prefix. See layout_style.py for what was wrong before.
        style_report = {}
        try:
            from . import layout_style
            style_report = layout_style.apply_layout_style(layout, LAYOUT_MM, template="access_map" if template == "access_map" else "standard", sources=sources,
                                                         branding=request["profile"], view_known=canvas is not None,
                                                         drop_look_sources=(template == "epi_bulletin"))
        except Exception as style_error:
            style_report = {"warnings": [f"layout styling failed: {style_error}"]}

        # PLAN-014 phase 2: a page larger than A4 is the finished A4 layout scaled (layout_page_scale.py); A4 is untouched.
        from .layout_page_scale import scale_factor, scale_layout, validate_page_size
        page_warnings = scale_layout(layout, page_size, page_orientation, LAYOUT_MM)
        # R02: the frame now has its final size (after the footer step and the page scaling), so zoom to the target and check it is all shown.
        page_key = validate_page_size(page_size)[0] or "a4"
        fit_error = _fit_main_map(layout, map_item, map_target, min(90, g.map_w - 15) * scale_factor(page_key, page_orientation))
        if fit_error:
            return {"error": fit_error}
        _remember_profile(layout, request["profile"], request.get("profile_name"))
        final_checks, final_warnings = ({}, [])
        with contextlib.suppress(Exception):
            from .layout_style import final_page_checks
            final_checks, final_warnings = final_page_checks(layout)    # R13: measured on the page as it prints, not the A4 draft
        style_report = {**style_report, "warnings": [*style_report.get("warnings", []), *page_warnings, *final_warnings]}
        if final_checks:
            style_report["final_page_check"] = final_checks

        res_msg = {"success": True, "layout_name": layout_name, "orientation": page_orientation, "template": template,
                   **({"map_layers": [lyr.name() for lyr in map_layers]} if map_layers else {}),
                   "page_size": validate_page_size(page_size)[0].upper()}
        _add_report_fields(res_msg, style_report, {
            "sitrep_warning": sitrep_warning, "info_label_warning": info_warning,
            "grid_warning": grid_warning, "inset_warning": inset_warning})

        def commit():
            """Swap the finished layout in for any same-name one."""
            for existing in list(layout_manager.printLayouts()):
                if existing is not layout and existing.name() == layout_name:
                    layout_manager.removeLayout(existing)
            layout.setName(layout_name)

        res_msg.update(export_status(output_path))
        if output_path:
            export_error = _export_layout(layout, output_path, dpi)
            if export_error:
                return export_error
            res_msg["output_path"] = output_path
            res_msg["dpi"] = dpi
            from .layout_export_checks import layout_export_report
            res_msg.update(layout_export_report(layout))     # PLAN-011 phase A: protected layers drawn, missing mandatory elements

        commit()
        committed = True
        return res_msg
    except Exception as e:
        return {"error": f"create_print_layout failed: {e}"}
    finally:
        if pending_layout is not None and not committed and layout_manager is not None:
            with contextlib.suppress(Exception):
                layout_manager.removeLayout(pending_layout)


@register_tool(
    "list_layouts",
    "List the print layouts already in the current QGIS project by name -- lets the agent check "
    "what layouts exist (e.g. before deciding whether to build a new one with create_print_layout "
    "or address an existing one) instead of guessing layout names. Point 21 of "
    "docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md (a project inspector) -- covers "
    "layouts only; QGIS Map Themes are a separate concept, listed by list_map_themes instead "
    "(point 16 of the same review, project_tools.py).",
    {"type": "object", "properties": {}, "required": []},
)
def list_layouts():
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layout_manager = QgsProject.instance().layoutManager()
    return {"layouts": [layout.name() for layout in layout_manager.printLayouts()]}


LAYOUT_BUILD_SUFFIX = "__building"


def temporary_layout_name(layout_name):
    """Name a replacement layout is built under until it is swapped in (see create_print_layout). Pure."""
    return f"{layout_name}{LAYOUT_BUILD_SUFFIX}"


def unique_atlas_file_name(raw_name, used, fallback):
    """A file stem for an atlas page that no earlier page in this run has used. Pure.

    The stem is `raw_name` with anything but letters, digits, '-', '_' and space replaced by '_'. Audit F28 (#164): two
    features with the same (or, after cleaning, the same) value used to write the same file, so a later page silently
    replaced an earlier one. `used` is the set of lower-cased stems already taken (names collide on case-insensitive
    file systems); the chosen stem is added to it. A repeat gets '_2', '_3', ... appended."""
    stem = "".join(c if c.isalnum() or c in "-_ " else "_" for c in str(raw_name or "")).strip() or fallback
    candidate, n = stem, 1
    while candidate.lower() in used:
        n += 1
        candidate = f"{stem}_{n}"
    used.add(candidate.lower())
    return candidate


def _find_layout_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    from ._layout_names import resolve_layout
    return resolve_layout(QgsProject.instance().layoutManager().printLayouts(), name)


@register_tool(
    "export_layout_atlas",
    "Exports one file PER FEATURE of a coverage layer from an existing print layout -- e.g. one "
    "PDF per district, one PNG per health facility catchment -- using QgsLayoutAtlas. This is the "
    "full-atlas half of point 15 of docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md; "
    "list_layout_items/update_layout_item_text (the other half) address items within ONE layout, "
    "this generates MANY layouts (one per feature). Only works on a layout built by "
    "create_print_layout, since it re-points that layout's MAP_MAIN item to follow the atlas -- "
    "there is no addressable map item on a hand-built layout to atlas-drive. Each output file is "
    "named from filename_field's value on that feature (e.g. a district-name field), sanitized for "
    "use as a filename; a non-unique or empty field value across features will silently overwrite "
    "an earlier output with the same name, so pick a field that's actually unique per feature "
    "(a P-code, not a display name that repeats). A map or coverage layer tagged RESTRICTED or SENSITIVE makes the export wait for the user's confirmation.",
    {
        "type": "object",
        "properties": {
            "layout_name": {"type": "string", "description": "An existing layout built by create_print_layout."},
            "coverage_layer_name": {"type": "string", "description": "The layer whose features drive one output page each, e.g. an admin-boundary layer."},
            "output_directory": {"type": "string", "description": "Directory to write the per-feature files into. Created if it doesn't exist."},
            "filename_field": {"type": "string", "description": "Field on coverage_layer_name whose value names each output file. Should be unique per feature."},
            "output_format": {"type": "string", "description": "'pdf' (default), 'png', 'jpg', or 'jpeg'."},
            "dpi": {"type": "integer", "description": "Export resolution in DPI. Defaults to 300 (print quality)."},
        },
        "required": ["layout_name", "coverage_layer_name", "output_directory", "filename_field"],
    },
)
def export_layout_atlas(layout_name: str, coverage_layer_name: str, output_directory: str,
                         filename_field: str, output_format: str = "pdf", dpi: int = 300, confirmed: bool = False):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    layout = _find_layout_by_name(layout_name)
    if layout is None:
        return {"error": f"Layout '{layout_name}' not found"}

    coverage_layer = _find_layer_by_name(coverage_layer_name)
    if coverage_layer is None:
        return {"error": f"Layer '{coverage_layer_name}' not found"}

    if coverage_layer.fields().indexOf(filename_field) == -1:
        available = [f.name() for f in coverage_layer.fields()]
        return {"error": f"Field '{filename_field}' not found on '{coverage_layer_name}'. Available fields: {available}"}

    # Requires the MAP_MAIN id create_print_layout always assigns -- a
    # hand-built layout (via execute_pyqgis_script, which this tool's own
    # description on create_print_layout already discourages) has no
    # equivalent addressable map item to atlas-drive.
    map_item = layout.itemById("MAP_MAIN")
    if map_item is None or not hasattr(map_item, "setAtlasDriven"):
        return {"error": f"Layout '{layout_name}' has no MAP_MAIN map item -- only layouts built by create_print_layout can be atlas-exported."}

    output_format = output_format.lower().lstrip(".")
    if output_format not in ("pdf", "png", "jpg", "jpeg"):
        return {"error": f"Unsupported output_format '{output_format}' -- use pdf, png, jpg, or jpeg."}

    from .layout_export_checks import atlas_gate
    gated = atlas_gate(layout, coverage_layer, {
        "layout_name": layout_name, "coverage_layer_name": coverage_layer_name, "output_directory": output_directory,
        "filename_field": filename_field, "output_format": output_format, "dpi": dpi}, confirmed)
    if gated:
        return gated

    try:
        os.makedirs(output_directory, exist_ok=True)
    except OSError as e:
        return {"error": f"Could not create output_directory '{output_directory}': {e}"}

    try:
        atlas = layout.atlas()
        # The export reconfigures the layout's atlas; remember what it was and put it back afterwards (audit F28, #164).
        previous_atlas = (atlas.enabled(), atlas.coverageLayer(), atlas.filenameExpression(),
                          map_item.atlasDriven() if hasattr(map_item, "atlasDriven") else False)
        used_names: set = set()
        overwritten: list = []
        renamed_pages = 0
        atlas.setCoverageLayer(coverage_layer)
        atlas.setEnabled(True)
        # QgsExpression field-reference syntax: the field name in double quotes, a double quote inside it doubled (core/expression_quote.py).
        expr_ok, expr_err = atlas.setFilenameExpression(quote_column(filename_field))
        if not expr_ok:
            return {"error": f"Invalid filename expression for field '{filename_field}': {expr_err}"}
        map_item.setAtlasDriven(True)
        # R09: each atlas page is zoomed to its own feature, so its scale differs from the one written in MAP_INFO; the line reads the
        # page's own scale while the atlas renders and gets its plain text back afterwards.
        info_item, info_before = layout.itemById("MAP_INFO"), None
        try:
            info_before = info_item.text() if info_item is not None else None
            if info_before is not None:
                info_item.setText(with_live_scale(info_before, live_scale_factor(map_item)))
        except Exception as exc:     # a layout with no readable info line exports as before
            log_event("swallowed_exception", tag="Tools", tool="atlas_live_scale", error_class=type(exc).__name__, error=True)
            info_item = None

        if output_format == "pdf":
            settings = QgsLayoutExporter.PdfExportSettings()
        else:
            settings = QgsLayoutExporter.ImageExportSettings()
        settings.dpi = dpi

        # No QgsLayoutExporter overload accepts (atlas, imageSettings) --
        # confirmed live, raises TypeError. exportToPdfs(atlas, ...) exists
        # but only for PDF. Manual atlas.first()/.next() iteration plus the
        # ordinary per-page exportToPdf/exportToImage overload works for
        # BOTH formats identically, confirmed live -- used uniformly here
        # rather than branching between a static atlas-aware call for PDF
        # and a manual loop only for images.
        output_files: list = []
        atlas.beginRender()
        try:
            has_feature = atlas.first()
            if not has_feature and atlas.count() == 0:
                return {"error": f"Coverage layer '{coverage_layer_name}' has no features -- nothing to export."}
            while has_feature:
                raw_name = atlas.currentFilename() or f"page_{len(output_files) + 1}"
                safe_name = unique_atlas_file_name(raw_name, used_names, f"page_{len(output_files) + 1}")
                if safe_name.lower() != "".join(c if c.isalnum() or c in "-_ " else "_" for c in raw_name).strip().lower():
                    renamed_pages += 1
                out_path = os.path.join(output_directory, f"{safe_name}.{output_format}")
                if os.path.exists(out_path):
                    overwritten.append(out_path)
                from .layout_wait import wait_for_items
                wait_for_items(layout)
                exporter = QgsLayoutExporter(layout)
                if output_format == "pdf":
                    result = exporter.exportToPdf(out_path, settings)
                else:
                    from ._image_export import export_image
                    result, problem = export_image(exporter, out_path, settings)        # R33
                    if result == QgsLayoutExporter.ExportResult.Success and problem:
                        return {"error": f"Atlas export failed on feature '{raw_name}': {problem}."}
                if result != QgsLayoutExporter.ExportResult.Success:
                    return {"error": f"Atlas export failed on feature '{raw_name}' (QgsLayoutExporter result code {result})."}
                output_files.append(out_path)
                has_feature = atlas.next()
        finally:
            atlas.endRender()
            _restore_atlas(atlas, map_item, previous_atlas)
            if info_item is not None and info_before is not None:
                with contextlib.suppress(Exception):
                    info_item.setText(info_before)

        result = {
            "success": True,
            "layout_name": layout_name,
            "coverage_layer_name": coverage_layer_name,
            "feature_count": len(output_files),
            "output_directory": output_directory,
            "output_files": output_files,
            "atlas_settings_restored": True,
        }
        if renamed_pages:
            result["renamed_pages_note"] = (f"{renamed_pages} page(s) had a file name already used by an earlier page in this "
                                            "export and got a numeric suffix, so no page overwrote another.")
        if overwritten:
            result["overwritten_files"] = overwritten
            result["overwritten_note"] = (f"{len(overwritten)} file(s) from an earlier export with the same name were replaced.")
        from .layout_export_checks import layout_export_report
        result.update(layout_export_report(layout, [coverage_layer]))     # PLAN-011 phase D: protected layers drawn, missing elements
        return result
    except Exception as e:
        return {"error": f"export_layout_atlas failed: {e}"}


def _restore_atlas(atlas, map_item, previous):
    """Put the layout's atlas settings back as they were before an export. Best effort: a failure leaves the export's
    settings in place rather than failing an export that already succeeded."""
    enabled, layer, expression, driven = previous
    with contextlib.suppress(Exception):
        atlas.setCoverageLayer(layer)
        if expression:
            atlas.setFilenameExpression(expression)
        map_item.setAtlasDriven(driven)
        atlas.setEnabled(enabled)


@register_tool(
    "list_layout_items",
    "Lists the addressable items in a print layout -- id, type, and current text (for text "
    "items) -- so the agent can check what's actually in a layout before editing it with "
    "update_layout_item_text, instead of guessing. create_print_layout gives every item it "
    "builds a stable id (MAP_MAIN, TITLE, LEGEND, SCALEBAR, NORTH_ARROW, BODY_TEXT, FOOTER -- "
    "NORTH_ARROW/BODY_TEXT only appear when that item was actually built). Point 15 of "
    "docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md (stable item addressability -- full "
    "QgsLayoutAtlas per-feature pagination is a separate capability, export_layout_atlas).",
    {
        "type": "object",
        "properties": {"layout_name": {"type": "string"}},
        "required": ["layout_name"],
    },
)
def list_layout_items(layout_name: str):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layout = _find_layout_by_name(layout_name)
    if layout is None:
        return {"error": f"Layout '{layout_name}' not found"}
    items = []
    for item in layout.items():
        # layout.items() also yields internal plumbing (the page's own
        # QGraphicsRectItem border, the QgsLayoutItemPage itself) that never
        # has a real id -- confirmed live: QGraphicsRectItem has no id()
        # method at all, QgsLayoutItemPage.id() returns "". Only surface
        # items this tool (or the caller) actually gave a stable id to.
        item_id = item.id() if hasattr(item, "id") else ""
        if not item_id:
            continue
        entry = {"id": item_id, "type": type(item).__name__}
        if hasattr(item, "text"):
            with contextlib.suppress(Exception):
                entry["text"] = item.text()
        items.append(entry)
    return {"success": True, "layout_name": layout_name, "items": items}


@register_tool(
    "update_layout_item_text",
    "Updates the text of one existing item in a print layout (e.g. a stale title or summary "
    "panel) by its stable id -- without rebuilding the whole layout with create_print_layout. "
    "Use list_layout_items first to see what ids exist. Only works on text items (TITLE, "
    "BODY_TEXT, FOOTER); MAP_MAIN/LEGEND/SCALEBAR/NORTH_ARROW have no settable text. Point 15 "
    "of docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md.",
    {
        "type": "object",
        "properties": {
            "layout_name": {"type": "string"},
            "item_id": {"type": "string", "description": "Stable id from list_layout_items, e.g. 'TITLE'."},
            "text": {"type": "string"},
        },
        "required": ["layout_name", "item_id", "text"],
    },
)
def update_layout_item_text(layout_name: str, item_id: str, text: str):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    layout = _find_layout_by_name(layout_name)
    if layout is None:
        return {"error": f"Layout '{layout_name}' not found"}
    item = layout.itemById(item_id)
    if item is None:
        return {"error": f"No item with id '{item_id}' in layout '{layout_name}'."}
    if not hasattr(item, "setText"):
        return {"error": f"Item '{item_id}' ({type(item).__name__}) has no settable text."}
    try:
        item.setText(text)
        item.refresh()
        return {"success": True, "layout_name": layout_name, "item_id": item_id}
    except Exception as e:
        return {"error": f"update_layout_item_text failed: {e}"}
