"""
Thread-safe tool dispatch for Cartogen AI.

Extracted from what was then agent.py (2026-09-20, Phase 11 architecture restructuring --
docs/IMPLEMENTATION_TRACKER.md §4) as the first of that file's god-class-decomposition
targets: ToolDispatcher was already a fully self-contained class (only ever touching the
`agent` object passed to its constructor via duck typing, never CartogenAi's internals
directly), so moving it out was a pure file move with zero behavior change -- unlike
history/usage tracking (history_manager.py, usage_tracker.py), which were woven through
CartogenAi's shared, lock-guarded conversation_history state and needed real interface
design, not just a cut-paste, to split safely. agent.py itself was renamed to
agent_orchestrator.py in a later same-day pass, once all three extractions existed.
"""

try:
    from qgis.PyQt.QtCore import QObject, pyqtSignal, pyqtSlot, Qt
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    class QObject:  # type: ignore[no-redef]
        pass
    def pyqtSignal(*args, **kwargs):
        class SignalMock:
            def emit(self, *a, **kw): pass
            def connect(self, *a, **kw): pass
        return SignalMock()
    def pyqtSlot(*args, **kwargs):
        return lambda fn: fn
    class Qt:  # type: ignore[no-redef]
        # Mirrors the Qt6 shape the real code now uses. The plugin reaches enum
        # members through their enum type (Qt.ConnectionType.X) because Qt6
        # requires it, so this stub has to expose the nested type too -- not
        # just the flat name -- or every no-QGIS path that builds a
        # ToolDispatcher raises AttributeError. Caught by the test suite:
        # 21 tests in test_new_tools.py failed on
        # "type object 'Qt' has no attribute 'ConnectionType'".
        # The flat alias is kept so any older call site still resolves.
        class ConnectionType:
            BlockingQueuedConnection = 1

        BlockingQueuedConnection = 1


import contextlib

from .. import canvas_pause, reentry  # leaf modules (core/canvas_pause.py, core/reentry.py)
from .. import tool_operations


class ToolDispatcher(QObject):
    # The result-container parameter is `object`, NOT `list` -- this is the actual fix for
    # a confirmed bug (diagnosed live, not guessed): PyQt's `list`-typed signal parameters
    # get converted to QVariantList for queued delivery and reconstructed as a NEW Python
    # list on the receiving side, so `result_container.append(...)` inside the slot mutated
    # a copy, never the original list the caller kept waiting on -- the slot always computed
    # the right answer, but the caller always saw an empty list and fell through to the
    # generic "Execution failed unexpectedly." PyQt's `object` type is specifically exempt
    # from QVariant round-tripping and preserves exact Python object identity across queued
    # connections (including BlockingQueuedConnection), which is what this "mutate a
    # container to get a result back across threads" pattern actually requires.
    request_execution = pyqtSignal(str, object, object)
    request_callable = pyqtSignal(object, object, object)

    def __init__(self, agent):
        super().__init__()
        self.agent = agent
        # Connect to slots on the thread where this object was created (main Qt thread).
        self.request_execution.connect(self._do_execute, Qt.ConnectionType.BlockingQueuedConnection)
        self.request_callable.connect(self._do_execute_callable, Qt.ConnectionType.BlockingQueuedConnection)

    # Audit 2026-12-10 (AUD-30, AUD-31): these slots are BlockingQueuedConnection targets, so they run whenever the GUI thread processes
    # events -- including inside another tool's slice pump or nested event loop (_chunked.py, _background_processing.py) and inside the
    # MCP approval dialog. A call that arrives then would run in the middle of that tool, against the same layers. It is refused with a
    # retryable BUSY result instead; the caller (a chat turn or an MCP client) sees it and can try again a moment later.
    @pyqtSlot(str, object, object)
    def _do_execute(self, name, arguments, result_container):
        if reentry.busy():
            result_container.append(reentry.busy_result())
            return
        try:
            # A tool that can add, change or remove layers runs with the canvas held still (BUG-2026-12-18-1); a read-only one does not need to.
            read_only = tool_operations.get_tool_operation_type(name) == "READ"
            with canvas_pause.paused() if not read_only else contextlib.nullcontext():
                result_container.append(self.agent._real_execute_tool(name, arguments))
        except Exception as e:
            result_container.append({"error": f"_do_execute raised: {e}"})

    @pyqtSlot(object, object, object)
    def _do_execute_callable(self, func, arg, result_container):
        if reentry.busy():
            result_container.append(reentry.busy_result())
            return
        try:
            with canvas_pause.paused():
                result_container.append(func(arg))
        except Exception as e:
            result_container.append({"error": str(e)})
