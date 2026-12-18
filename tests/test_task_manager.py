"""Tests for agent/task_manager.py -- the Activity tab's plan/task state.

No QGIS needed: AgentTaskManager degrades to plain Python when qgis.PyQt isn't
importable (QT_AVAILABLE guard just skips signal emits)."""
import unittest

from cartogen_ai.core.agent.task_manager import AgentTaskManager


class TestAddTask(unittest.TestCase):
    """2026-09-16 live bug: agent_orchestrator.py's PREVIEW_REQUIRED handling used to only start a
    fresh plan when the task list was completely empty, otherwise reusing tasks[0] of
    whatever plan was already active -- silently overwriting an unrelated task. add_task()
    is the fix's building block: append one task without touching what's already there."""

    def test_appends_without_archiving_the_existing_plan(self):
        tm = AgentTaskManager()
        tm.create_plan("Health facilities", ["Compile facilities", "Style layer"])
        tm.update_task("1", "DONE", "Facilities compiled.")

        res = tm.add_task("Preview field_calculator operation")

        self.assertTrue(res["success"])
        self.assertEqual(tm.title, "Health facilities", "the original plan must be untouched")
        self.assertEqual(len(tm.tasks), 3)
        self.assertEqual(tm.tasks[0]["status"], "DONE")
        self.assertEqual(tm.tasks[0]["result"], "Facilities compiled.",
                          "the original, already-DONE task must not be overwritten")
        self.assertEqual(tm.plan_history, [], "add_task must not archive anything")

    def test_new_task_gets_the_next_sequential_id(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["First", "Second"])
        res = tm.add_task("Third")
        self.assertEqual(res["task"]["id"], "3")

    def test_works_on_a_completely_empty_task_manager(self):
        tm = AgentTaskManager()
        res = tm.add_task("Solo task")
        self.assertTrue(res["success"])
        self.assertEqual(len(tm.tasks), 1)
        self.assertEqual(res["task"]["id"], "1")

    def test_returned_task_is_the_same_object_stored_in_tasks(self):
        # agent_orchestrator.py's PREVIEW_REQUIRED handling mutates the dict add_task() returns
        # (setting pending_tool/pending_args) and expects that to be reflected in
        # tm.tasks -- this must be a reference, not a copy.
        tm = AgentTaskManager()
        res = tm.add_task("Preview op")
        res["task"]["pending_tool"] = "field_calculator"
        self.assertEqual(tm.tasks[0]["pending_tool"], "field_calculator")


class TestFormattedTaskContextSurfacesPendingConfirmation(unittest.TestCase):
    """2026-09-16 live bug: a user confirmed a destructive-action gate by replying
    "Confirm" in chat; the model had no structured way to know which tool+arguments
    that confirmation was for (pending_tool/pending_args lived on the task dict but
    were never included in the prompt context), and fabricated a "confirmed" narrative
    without ever re-calling the tool. This is the defense-in-depth backstop."""

    def test_a_task_with_no_pending_tool_gets_no_extra_line(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["Ordinary task"])
        ctx = tm.get_formatted_task_context()
        self.assertNotIn("Awaiting confirmation", ctx)

    def test_a_task_with_a_pending_tool_names_it_and_its_arguments(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["Preview field_calculator operation"])
        tm.tasks[0]["pending_tool"] = "field_calculator"
        tm.tasks[0]["pending_args"] = {"layer_name": "GDACS Disaster Alerts - Yemen",
                                        "new_field": "severity"}
        ctx = tm.get_formatted_task_context()
        self.assertIn("Awaiting confirmation", ctx)
        self.assertIn("field_calculator", ctx)
        self.assertIn("GDACS Disaster Alerts - Yemen", ctx)
        self.assertIn("do not describe it as done without actually calling it", ctx)


class TestUpdateTaskWithoutAnId(unittest.TestCase):
    """1.18.4 smoke N7c: the model called update_task with a null id after a good fetch and the reply said "Task ID 'None' not found"."""

    def test_no_plan_gives_a_plain_message_not_none(self):
        res = AgentTaskManager().update_task(None, "DONE")
        self.assertIn("no active plan", res["error"])
        self.assertNotIn("None", res["error"])

    def test_one_open_task_is_updated(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["Only step"])
        self.assertTrue(tm.update_task("None", "DONE", "ok")["success"])
        self.assertEqual(tm.tasks[0]["status"], "DONE")

    def test_several_open_tasks_ask_for_the_id(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["A", "B"])
        res = tm.update_task(None, "DONE")
        self.assertIn("task_id is required", res["error"])
        self.assertEqual([t["status"] for t in tm.tasks], ["TODO", "TODO"])

    def test_a_finished_plan_says_so_instead_of_listing_no_open_ids(self):
        # DEF-13 audit: with every task DONE the "several open tasks" answer ended in "Open task ids: " and an empty list.
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["A", "B"])
        for task in list(tm.tasks):
            tm.update_task(task["id"], "DONE")
        res = tm.update_task(None, "DONE")
        self.assertIn("already finished", res["error"])
        self.assertNotIn("Open task ids", res["error"])

    def test_a_missing_status_is_explained_not_raised(self):
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["A"])
        for bad in (None, "", "  "):
            self.assertIn("status is required", tm.update_task(tm.tasks[0]["id"], bad)["error"])
        self.assertEqual(tm.tasks[0]["status"], "TODO")

    def test_the_tool_treats_an_omitted_id_like_a_null_one(self):
        from cartogen_ai.core.agent.tools import task_tools
        tm = AgentTaskManager()
        tm.create_plan("Plan", ["Only step"])
        task_tools.bind_agent_context(tm, None)
        self.addCleanup(task_tools.bind_agent_context, None, None)
        self.assertTrue(task_tools.update_task(status="DONE")["success"])
        self.assertEqual(tm.tasks[0]["status"], "DONE")
        self.assertIn("status is required", task_tools.update_task(task_id=tm.tasks[0]["id"])["error"])


if __name__ == "__main__":
    unittest.main()


class TestPreviewSupersede(unittest.TestCase):
    """rc11 smoke test (#125): every blocked attempt left its own pending preview, so one typed 'confirm' ran a leftover."""

    def _register(self, tm, name, **extra):
        import types
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        res = {"status": "PREVIEW_REQUIRED", "rationale": "r", "code_snippet": "c", "is_destructive": True,
               "arguments": {"layer_name": "A", "confirmed": True}, **extra}
        CartogenAi._register_preview_task(types.SimpleNamespace(task_manager=tm), name, {"layer_name": "A"}, res)

    def test_only_the_newest_preview_stays_pending(self):
        tm = AgentTaskManager()
        self._register(tm, "remove_layer")
        self._register(tm, "execute_pyqgis_script", egress_override=True)
        pending = [t for t in tm.tasks if t["status"] == "PREVIEW_READY" and t.get("pending_tool")]
        self.assertEqual([t["pending_tool"] for t in pending], ["execute_pyqgis_script"])
        self.assertTrue(pending[0]["egress_override"])
        older = next(t for t in tm.tasks if t.get("pending_tool") == "remove_layer")
        self.assertEqual(older["status"], "FAILED")
        self.assertIn("Superseded", older["result"])


class TestTaskIdPrefixTolerated(unittest.TestCase):
    """Yemen density run 2026-12-18: the model sent 'task_1' after a second create_plan; ids are plain numbers."""

    def test_prefixed_ids_resolve(self):
        for raw in ("task_1", "Task 1", "#1", "step-1", 1, "1.0"):
            tm = AgentTaskManager()
            tm.create_plan("p", ["a", "b"])
            self.assertTrue(tm.update_task(raw, "DONE").get("success"), raw)
            self.assertEqual(tm.tasks[0]["status"], "DONE")

    def test_unknown_id_lists_valid_ids(self):
        tm = AgentTaskManager()
        tm.create_plan("p", ["a", "b"])
        err = tm.update_task("task_9", "DONE")["error"]
        self.assertIn("Valid task ids: 1, 2", err)
