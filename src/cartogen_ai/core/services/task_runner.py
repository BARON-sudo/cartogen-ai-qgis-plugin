"""
Native QgsTask / Async Runner for Cartogen AI.
Executes non-blocking background LLM requests while keeping the QGIS GUI fully responsive.
"""

import contextlib
import time
from ..agent import project_session
from ..agent.tools._qgis_enum_compat import resolve_qgis_enum
from ..logger import log_event, log_exception_frames

try:
    from qgis.core import QgsTask, QgsApplication
    QGIS_TASK_AVAILABLE = True
    # QGIS 4.x/Qt6 scopes this under QgsTask.Flag.CanCancel; QGIS 3.x/Qt5
    # exposes it flat. Resolved once here rather than assuming one form --
    # see tools/_qgis_enum_compat.py.
    _TASK_CAN_CANCEL = resolve_qgis_enum(QgsTask, "Flag", "CanCancel")
except ImportError:
    QGIS_TASK_AVAILABLE = False
    _TASK_CAN_CANCEL = None
    class QgsTask:  # type: ignore[no-redef]
        pass


class AgentQgsTask(QgsTask):
    """QgsTask wrapper running agent inference in QGIS background thread pool."""

    def __init__(self, description: str, agent, user_text: str, on_complete=None, on_status=None, map_context=None, on_tool_step=None):
        if QGIS_TASK_AVAILABLE:
            super().__init__(description, _TASK_CAN_CANCEL)
        self.agent = agent
        self.user_text = user_text
        self.on_complete = on_complete
        self.on_status = on_status
        self.on_tool_step = on_tool_step
        # Gathered on the main thread before this task was scheduled -- PyQGIS
        # objects (QgsProject, layers) aren't thread-safe, so nothing in this
        # background run() may touch them directly; the summary is just a
        # plain dict by the time it gets here.
        self.map_context = map_context
        self.response = None
        self.error = None
        self._plugin_epoch = project_session.plugin_epoch()
        _LIVE_TASKS.add(self)          # R34: unload can cancel and wait for it (shutdown below)

    def run(self):
        """Executes in background worker thread."""
        # Structured-logging policy, 2026-09-20 audit (strict option chosen): this used
        # to log the first 60/200 characters of the raw user query/agent response
        # (secret-redacted, but still free-form content -- coordinates, names, file
        # paths, whatever the user typed or the model echoed back). log_event below
        # logs only status/duration -- never query/response content. See
        # core/logger.py's log_event docstring; use log_diagnostic() (off by default)
        # if raw content is ever needed while actively debugging locally.
        log_event("agent_task", tag="TaskRunner", status="started")
        _start = time.monotonic()
        client = getattr(self.agent, "client", None)
        try:
            if client is not None and hasattr(client, "set_status_callback") and self.on_status:
                client.set_status_callback(self.on_status)

            # self.isCanceled is QgsTask's own cancellation flag, set by
            # task.cancel() (see dock_widget.py's Stop button) -- passing it
            # through lets the agent loop notice a stop request between tool
            # iterations instead of always running to completion or the
            # iteration limit with no way to interrupt it.
            self.response = self.agent.run(
                self.user_text, map_context=self.map_context, should_stop=self.should_stop,
                tool_step_callback=self.on_tool_step,
            )
            log_event("agent_task", tag="TaskRunner", status="done",
                      duration_ms=int((time.monotonic() - _start) * 1000))
            return True
        except Exception as e:
            self.error = e
            log_event("agent_task", tag="TaskRunner", status="failed",
                      duration_ms=int((time.monotonic() - _start) * 1000),
                      error_class=type(e).__name__, error=True)
            log_exception_frames("task_runner_callback_failed", tag="TaskRunner")
            return False
        finally:
            # Was inside the try, after agent.run() -- skipped entirely if
            # agent.run() raised, leaving a callback bound to this (possibly
            # about-to-be-destroyed) task object. Must run on every exit path.
            if client is not None and hasattr(client, "set_status_callback"):
                client.set_status_callback(None)

    def should_stop(self):
        """Stop pressed (task.cancel()) OR the plugin unticked since this task was created.

        rc13 re-run check (2026-12-11, V1 card in real QGIS 4.2.2 and 4.4.0): unload() retires the plugin epoch so finished() drops the reply,
        but nothing told the request itself, so a model call still in flight ran to its end in the background (45 s against a slow test server,
        then 'agent_task_finished status=skipped_plugin_unloaded') and its tokens were spent for a reply nobody sees. net.py and the CLI bridge
        already poll should_stop while they wait, so answering True here is what cuts the call within about a quarter of a second."""
        return self.isCanceled() or project_session.plugin_retired(self._plugin_epoch)

    def finished(self, result):
        """Executes on the main Qt GUI thread when background processing finishes."""
        _LIVE_TASKS.discard(self)
        log_event("agent_task_finished", tag="TaskRunner", status="ok" if result else "failed")
        if project_session.plugin_retired(self._plugin_epoch):
            # The plugin was unloaded while this ran (#167): the widgets on_complete touches are already destroyed.
            log_event("agent_task_finished", tag="TaskRunner", status="skipped_plugin_unloaded")
            return
        if self.on_complete:
            # QGIS-001, 2026-09-13 audit: run() (background thread) wraps agent.run() in
            # try/except, but this call was not guarded at all -- on_complete is a closure
            # touching a live Qt widget (self._dock in chat_tab_widget.py). If the dock has
            # already been destroyed by the time this runs (see QGIS-002's unload() fix,
            # which narrows but doesn't eliminate the window), this would raise
            # `RuntimeError: wrapped C/C++ object has been deleted` from inside a
            # QGIS-task-manager-invoked callback with nothing to catch it. Matches this
            # codebase's own established convention (tool_step_callback's identical
            # try/except in agent_orchestrator.py's run()): a UI-side failure here must never look like
            # the agent run itself failed, and must never propagate into QGIS's own task-
            # manager machinery uncaught.
            try:
                if result and self.response is not None:
                    self.on_complete(self.response, None)
                else:
                    err_msg = str(self.error) if self.error else "Task failed or was cancelled."
                    self.on_complete(None, err_msg)
            except Exception as e:
                log_event("agentqgstask_finished_s_on_complete_callback_raised", tag="TaskRunner", error_class=type(e).__name__, error=True)
                log_exception_frames("task_runner_callback_failed", tag="TaskRunner")


_INVOKER = {"obj": None}   # holder rather than a global (ruff PLW0603)
# R34: agent tasks that have started and not yet finished. A plain set: finished() removes each, and shutdown() empties it on unload.
_LIVE_TASKS: set = set()


def _agent_task_done(task):
    try:
        from qgis.core import QgsTask
        return task.status() in (QgsTask.TaskStatus.Complete, QgsTask.TaskStatus.Terminated)
    except Exception as exc:
        log_event("swallowed_exception", tag="TaskRunner", tool="_agent_task_done", error_class=type(exc).__name__, error=True)
        return True                    # cannot tell: do not hold unload for it


def shutdown(wait_s=3.0, is_done=None):
    """R34 (task list phase 5, register N26/N27), called on unload: cancels every running agent task (its loop stops before the next model call
    or tool step), waits up to `wait_s` for them to finish, and deletes the main-thread invoker so no Qt object of the plugin outlives it.
    Returns how many tasks were still running after the wait."""
    from .._background_processing import _wait_until
    check = is_done or _agent_task_done
    tasks = list(_LIVE_TASKS)
    for task in tasks:
        with contextlib.suppress(Exception):
            task.cancel()
    _wait_until(lambda: all(check(t) for t in tasks), wait_s)
    left = sum(1 for t in tasks if not check(t))
    _LIVE_TASKS.clear()
    invoker = _INVOKER["obj"]
    _INVOKER["obj"] = None
    if invoker is not None:
        with contextlib.suppress(Exception):
            invoker.deleteLater()
    log_event("agent_tasks_shutdown", tag="TaskRunner", status="clean" if not left else "still_running", count=left)
    return left


def _get_main_thread_invoker():
    """A QObject that lives on the Qt main thread and runs the callables emitted to it there (queued signal).

    Audit A03: the thread fallback used to hand the completion callback to QTimer.singleShot(0, receiver, callable), which the Qt6
    binding does not offer; the broad except then called the widget callback directly on the WORKER thread. A queued signal is the
    supported way to cross threads. Create it first from the main thread (run_agent_task does); it is also moved there explicitly.
    Returns None when Qt is not available."""
    if _INVOKER["obj"] is not None:
        return _INVOKER["obj"]
    if not QGIS_TASK_AVAILABLE:
        return None
    try:
        from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
        queued = getattr(Qt, "ConnectionType", Qt).QueuedConnection

        class _Invoker(QObject):
            call = pyqtSignal(object)

            def __init__(self):
                super().__init__()
                self.call.connect(self._run, queued)

            def _run(self, fn):
                try:
                    fn()
                except Exception as _exc:
                    log_event("swallowed_exception", tag="Tools", tool="_run", error_class=type(_exc).__name__, error=True)
                    log_exception_frames("task_runner_callback_failed", tag="TaskRunner")

        invoker = _Invoker()
        app = QgsApplication.instance()
        if app is not None:
            invoker.moveToThread(app.thread())
        _INVOKER["obj"] = invoker
        return invoker
    except Exception as e:
        log_event("could_not_create_the_main_thread_invoker", tag="TaskRunner", error_class=type(e).__name__, error=True)
        return None


def run_agent_task(agent, user_text: str, description: str = "Cartogen AI Processing", on_complete=None, on_status=None, map_context=None, on_tool_step=None):
    """Schedules agent task execution using QgsTask Manager or fallback thread.
    map_context must already have been gathered on the main thread by the
    caller (see agent/map_context.py) -- this function and everything it
    schedules may run in a background thread. on_tool_step(name, status, error),
    if given, fires around every individual tool call the agent makes during
    this turn (status "running" then "done"/"failed") -- see agent_orchestrator.py's run()
    docstring."""
    if QGIS_TASK_AVAILABLE:
        try:
            task = AgentQgsTask(description, agent, user_text, on_complete, on_status, map_context, on_tool_step)
            QgsApplication.taskManager().addTask(task)
            return task
        except Exception as e:
            log_event("qgstask_dispatch_failed_falling_back_to_python_thread", tag="TaskRunner", error_class=type(e).__name__, error=True)

    # Fallback thread for non-QGIS environments. Previously had no
    # cancellation mechanism at all -- dock_widget.py's Stop button calls
    # .cancel() on whatever this function returns, and a bare threading.Thread
    # has no such method, so Stop silently did nothing on this path (caught by
    # dock_widget's own try/except, not a crash, but a real functionality
    # gap). _FallbackTaskHandle gives it the same .cancel()/should_stop shape
    # AgentQgsTask already provides via QgsTask's isCanceled().
    import threading

    class _FallbackTaskHandle:
        def __init__(self):
            self._canceled = threading.Event()

        def cancel(self):
            self._canceled.set()

        def isCanceled(self):
            return self._canceled.is_set()

    handle = _FallbackTaskHandle()

    epoch = project_session.plugin_epoch()

    def should_stop():
        # Same rule as AgentQgsTask.should_stop: an untick stops the request, not only Stop.
        return handle.isCanceled() or project_session.plugin_retired(epoch)
    # Made here, on the thread that called run_agent_task (the GUI thread), never lazily from the worker.
    invoker = _get_main_thread_invoker()

    def deliver(*args):
        """Run on_complete on the Qt main thread when there is one (it touches widgets), and never after an unload. With Qt
        available but no way to reach the main thread, the callback is NOT run on the worker: a widget must not be touched from
        there (audit A03), so the failure is logged instead."""
        if on_complete is None or project_session.plugin_retired(epoch):
            return
        if QGIS_TASK_AVAILABLE:
            if invoker is None:
                log_event("task_callback_dropped", tag="TaskRunner", error=True, reason="no main-thread invoker")
                return
            invoker.call.emit(lambda: None if project_session.plugin_retired(epoch) else on_complete(*args))
            return
        on_complete(*args)

    def worker():
        try:
            if on_status:
                on_status("Thinking...")
            resp = agent.run(
                user_text, map_context=map_context, should_stop=should_stop,
                tool_step_callback=on_tool_step,
            )
            deliver(resp, None)
        except Exception as e:
            deliver(None, str(e))

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    return handle


class FunctionQgsTask(QgsTask):
    """Runs fn(is_cancelled) on a QGIS worker thread, then on_done(result, error) on the main
    thread. For non-agent background work started from the UI, e.g. local_data_loader's
    download (tens of MB -- blocking the GUI thread for it would freeze QGIS). Same guarded
    finished() as AgentQgsTask above, for the same reason (QGIS-001)."""

    def __init__(self, description, fn, on_done):
        if QGIS_TASK_AVAILABLE:
            super().__init__(description, _TASK_CAN_CANCEL)
        self.fn = fn
        self.on_done = on_done
        self.result_value = None
        self.error = None
        self._plugin_epoch = project_session.plugin_epoch()

    def run(self):
        try:
            self.result_value = self.fn(self.should_stop)
            return True
        except Exception as e:
            self.error = e
            return False

    def should_stop(self):
        """Cancelled, or the plugin unticked since this task was created (see AgentQgsTask.should_stop): a download started from the panel
        stops with the plugin instead of running on for a result that finished() will drop."""
        return self.isCanceled() or project_session.plugin_retired(self._plugin_epoch)

    def finished(self, result):
        if project_session.plugin_retired(self._plugin_epoch):
            return
        try:
            if result:
                self.on_done(self.result_value, None)
            else:
                self.on_done(None, self.error or InterruptedError("Cancelled"))
        except Exception as e:
            log_event("functionqgstask_finished_s_on_done_callback_raised", tag="TaskRunner", error_class=type(e).__name__, error=True)
            log_exception_frames("task_runner_callback_failed", tag="TaskRunner")


def run_background_call(description, fn, on_done):
    """Schedules FunctionQgsTask and returns it (it has .cancel()). Needs QGIS: the only callers
    are UI code, which already only exists inside QGIS."""
    task = FunctionQgsTask(description, fn, on_done)
    QgsApplication.taskManager().addTask(task)
    return task
