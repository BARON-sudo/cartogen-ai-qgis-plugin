# PLAN-102: hold the canvas still while a tool changes the project

Status: done

## Goal
BUG-2026-12-18-1: CI live runs on QGIS 4.2.2 and 4.4.0 aborted or crashed inside a canvas render worker thread (a heap error, or `QgsProject::createExpressionContextScope`) while tools added layers on the GUI thread. That function builds the `@layers` / `@layer_ids` variables from the project's layer list, which the GUI thread is changing at the time, and QGIS does not lock it. Adding a layer is the plugin's normal work, so the owner (2026-12-19) does not accept "needs a real-session reproduction" as a handover.

## Scope
In: `core/canvas_pause.py` (`paused()`: freeze the canvas, stop and await a draw in flight inside the dispatcher's busy flag, redraw afterwards when a draw was cancelled or the layer list changed); `ToolDispatcher` runs every tool that is not read-only, and every main-thread callable, inside it. It is a no-op without a canvas.
Out: draws the plugin does not start and cannot see (layout exports, 3D views, overview canvases). Those stay a QGIS-side risk.

## Acceptance
Offline: `tests/test_canvas_pause.py`. Live (CI, QGIS 4.2.2 and 4.4.0): `tests/test_canvas_race_live.py` runs a real canvas bound to the layer tree, a draw started before each batch of tools, tools that add and remove layers, in separate processes: the guarded variant must finish 3 of 3 runs of 40 rounds; the unguarded variant is printed, to show whether the race is real on that build. Unverified: a long session in a real QGIS desktop.

## Guard tests
tests/test_canvas_pause.py, tests/test_canvas_race_live.py

## Rollback
Revert the pull request (the dispatcher returns to running tools with the canvas live).

## Status log
- 2026-12-19: module, dispatcher wiring and tests written.
- 2026-12-19: CI, QGIS 4.2.2 and 4.4.0: the guarded scene finished 3 of 3 runs; the unguarded scene also finished 3 of 3 (40 rounds each), so the race is not shown on a real canvas. The pause stays as a defence for the one stack seen; BUG-2026-12-18-1 stays on the tracker as a watch item.
