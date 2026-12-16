# PLAN-087: The layout pages render headless and say what they measure

Status: in progress

## Goal
The 2026-12-16 audit rendered `tools/layout_check_script.py` headless in real QGIS 4.2.2 and the pages came out with an empty map frame and "Scale unavailable". Alaa asked to fix it. Find out whether that is a defect or a setup effect, and make the headless render a usable check.

## Scope
In: `create_print_layout` framing the ticked layers when there is no map canvas; the scale bar's unit text; the graticule's annotation decimals; the layout check script's headless handling (ellipsoid, and the map-shows-the-layers check no longer skipped without a canvas).
Out: the page design, the grid label position under the map, anything on the canvas path.

## Acceptance
Headless (iface None) the main map frames the target layer or the ticked layers, has a scale, leaves unticked layers out, pads a single point; a bar of metres says "m"; a tight frame prints decimals on its graticule. `tests/test_layout_headless_frame_live.py` fails without the change and passes with it in real QGIS 4.2.2; `layout_check_script.py` run headless passes 11 of 11 and its footer page shows the point, "Scale 1:21,076", a bar in "m" and annotations 43.98 / 44.00 / 44.02.

## Guard tests
`tests/test_layout_headless_frame_live.py`, `tests/test_layout_extent_pick.py::TestAnnotationDecimals`, `tests/test_layout_check_script_live.py` (ledger entry `layout-renders-headless-and-labels-right`).

## Rollback
Revert the PR: the helper `_canvas_free_map_extent` is only called when there is no canvas; the other two changes are one line each.

## Status log
- 2026-12-16: cause found. With no canvas nothing ever called setExtent, so the map kept its default extent (empty frame, no scale). A person in the QGIS window always has a canvas, so this was a headless path, not what a hand tester sees; fixed there anyway because every headless render, script and check depends on it. The render then showed two defects that are real in the QGIS window too: the scale bar of 200 m steps read "km" (setUnits does not change the unit text) and the graticule printed "44 44 44" on a 0.02-degree frame. Both fixed. Not verified: a Windows desktop; a note that the bottom graticule labels touch the CRS/scale row on a very small frame is left open.
