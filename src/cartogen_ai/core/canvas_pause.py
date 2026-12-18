"""Hold the map canvas still while a tool changes the project (leaf module: imports nothing from the agent, tools or UI).

Why: the canvas draws on worker threads. A tool that adds, removes or restyles layers on the GUI thread meanwhile races those workers, and
real QGIS crashed in CI (2026-12-18, `tests/test_tools_during_render_live.py`): QGIS 4.4.0 and 4.2.2 segfaulted in a render thread inside
`QgsProject::createExpressionContextScope` while centroid/dissolve/buffer added layers, on plain memory layers. A real canvas restarts
its drawing on a layer change but does not stop a drawing already running, so the plugin stops it first. `stopRendering()` cancels
and waits for the running jobs; `freeze(True)` keeps layer-change signals from starting new ones until the tool is done.

Without a canvas (headless, tests with no iface) this does nothing."""
from __future__ import annotations

import contextlib


def _active_canvas():
    try:
        from qgis.utils import iface
    except ImportError:
        return None
    return iface.mapCanvas() if iface is not None else None


@contextlib.contextmanager
def renders_paused(canvas=None):
    """Stop the canvas drawing and freeze it for the body; then thaw it and draw once with the result. GUI thread only."""
    canvas = canvas if canvas is not None else _active_canvas()
    if canvas is None:
        yield
        return
    was_frozen = canvas.isFrozen()
    canvas.stopRendering()
    canvas.freeze(True)
    try:
        yield
    finally:
        canvas.freeze(was_frozen)
        if not was_frozen:
            canvas.refresh()
