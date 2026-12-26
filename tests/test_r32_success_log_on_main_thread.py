"""R32 (merged register N25, task list phase 2): the two-phase tools (downloads, boundary fetches, WorldPop, STAC, hazard feeds) log their
success from the worker thread, after the main-thread add phase has returned. That log writes the layer's lineage tag, a layer custom
property the cloud egress check reads, plus notes and learning entries that live in the project. 1.20.0 wrote all of it from the worker
thread. These tests run the real _run_on_main_thread with a stand-in dispatcher served by the test's own (main) thread, call the logger
from a worker thread, and check where each write happened."""
import queue
import threading
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.agent_orchestrator import CartogenAi


class _Signal:
    def __init__(self, q):
        self._q = q

    def emit(self, func, arg, result):
        done = threading.Event()
        self._q.put((func, arg, result, done))
        done.wait(5)


class _Dispatcher:
    """Stands in for the Qt dispatcher: emit() hands the callable to the main thread and waits, as the blocking queued signal does."""

    def __init__(self):
        self.calls = queue.Queue()
        self.request_callable = _Signal(self.calls)

    def serve_until(self, worker):
        while worker.is_alive() or not self.calls.empty():
            try:
                func, arg, result, done = self.calls.get(timeout=0.05)
            except queue.Empty:
                continue
            result.append(func(arg))
            done.set()


def _agent(stale=False):
    a = CartogenAi.__new__(CartogenAi)
    a.dispatcher = _Dispatcher()
    a._on_dispatcher_thread = lambda: threading.current_thread() is threading.main_thread()
    a._turn_is_stale = lambda: stale
    a.memory_manager = MagicMock()
    a.task_manager = MagicMock()
    a.threads_seen = []
    record = lambda *_a, **_k: a.threads_seen.append(threading.current_thread())  # noqa: E731
    a.memory_manager.log_spatial_action.side_effect = record
    a._tag_created_layers = MagicMock(side_effect=record)
    a.task_manager.auto_advance_if_unambiguous.side_effect = record
    return a


def _log_from_worker(agent, res):
    worker = threading.Thread(target=agent._log_tool_success, args=("fetch_geoboundaries", {"iso3": "JOR"}, res))
    with patch("cartogen_ai.core.agent.agent_orchestrator.learning"):
        worker.start()
        agent.dispatcher.serve_until(worker)
        worker.join(5)


class TestSuccessLogRunsOnTheMainThread(unittest.TestCase):
    def test_every_write_happens_on_the_main_thread(self):
        a = _agent()
        _log_from_worker(a, {"success": True, "layer_name": "JOR ADM1"})
        self.assertEqual(len(a.threads_seen), 3)
        self.assertTrue(all(t is threading.main_thread() for t in a.threads_seen), a.threads_seen)

    def test_lineage_tag_is_written(self):
        a = _agent()
        _log_from_worker(a, {"success": True, "layer_name": "JOR ADM1"})
        a._tag_created_layers.assert_called_once()

    def test_a_turn_from_a_closed_project_logs_nothing(self):
        a = _agent(stale=True)
        _log_from_worker(a, {"success": True, "layer_name": "JOR ADM1"})
        self.assertEqual(a.threads_seen, [])

    def test_a_failed_call_logs_nothing_and_does_not_cross_threads(self):
        a = _agent()
        a._run_current_turn_on_main_thread = MagicMock()
        a._log_tool_success("fetch_geoboundaries", {}, {"error": "no data"})
        a._run_current_turn_on_main_thread.assert_not_called()

    def test_inline_when_already_on_the_main_thread(self):
        a = _agent()
        with patch("cartogen_ai.core.agent.agent_orchestrator.learning"):
            a._log_tool_success("fetch_geoboundaries", {}, {"success": True})
        self.assertEqual(len(a.threads_seen), 3)


if __name__ == "__main__":
    unittest.main()
