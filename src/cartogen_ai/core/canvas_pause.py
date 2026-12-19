"""Hold the map canvas still while a tool changes the project (BUG-2026-12-18-1, PLAN-102).

Why: QGIS draws the canvas on worker threads. Those threads read project-wide state (the layer list that `@layers` and `@layer_ids` expand to, via
QgsProject::createExpressionContextScope) while a tool on the GUI thread adds or removes layers. QGIS does not lock that state, so the two can touch
the same container at once. CI saw it as a heap abort or a crash inside createExpressionContextScope on QGIS 4.2.2 and 4.4.0. A tool adding a layer
is the normal case for this plugin, so the canvas is stopped and frozen first, the tool runs with no draw in flight, and the canvas is redrawn after.

Leaf module: imports only `reentry` (the busy flag the dispatcher already honours) and logs through core.logger. Every function is a no-op without a
canvas (QGIS run headless, unit tests), so callers need no guard.
"""
import contextlib

from . import reentry
from .logger import log_event


def _layer_ids():
    try:
        from qgis.core import QgsProject
        return frozenset(QgsProject.instance().mapLayers())
    except ImportError:         # no QGIS (unit tests): there are no layers to compare
        return frozenset()
    except Exception as exc:
        log_event("swallowed_exception", tag="Canvas", tool="canvas_pause_layer_ids", error_class=type(exc).__name__, error=True)
        return frozenset()


def _canvas():
    try:
        from qgis.utils import iface
        return iface.mapCanvas() if iface is not None else None
    except ImportError:         # no QGIS (unit tests)
        return None
    except Exception as exc:    # headless QGIS has no iface; any other failure here must never stop a tool
        log_event("swallowed_exception", tag="Canvas", tool="canvas_pause_canvas", error_class=type(exc).__name__, error=True)
        return None


@contextlib.contextmanager
def paused(canvas=None):
    """Stop any draw in flight, freeze the canvas, run the block, then unfreeze and redraw when a draw was cancelled or the layer list changed. Call on the GUI thread only."""
    canvas = canvas if canvas is not None else _canvas()
    if canvas is None:
        yield
        return
    was_frozen = canvas.isFrozen()
    drawing = False
    layers_before = _layer_ids()
    try:
        drawing = canvas.isDrawing()
        canvas.freeze(True)
        if drawing:
            # waitWhileRendering runs a nested event loop; `nested` makes the dispatcher refuse a second tool that arrives meanwhile.
            with reentry.nested():
                canvas.stopRendering()
                canvas.waitWhileRendering()
    except Exception as exc:
        log_event("swallowed_exception", tag="Canvas", tool="canvas_pause", error_class=type(exc).__name__, error=True)
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            canvas.freeze(was_frozen)
            if not was_frozen and (drawing or _layer_ids() != layers_before):
                canvas.refresh()       # a cancelled draw, or new/removed layers the frozen canvas did not pick up
