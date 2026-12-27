"""Fixes from the 1.20.1 full test run (2026-12-26, PLAN-129), the parts that need no QGIS: the printed scale's arithmetic, result cards for a
call that only names its new layer, a step that waited for its card is not "done", and a never-saved project's notes stay with it."""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cartogen_ai.core.agent import loop_guard, memory, receipt
from cartogen_ai.core.agent.tools.printed_scale import bar_scale


class TestPrintedScaleArithmetic(unittest.TestCase):
    def test_metres_across_over_millimetres_wide(self):
        self.assertAlmostEqual(bar_scale(491_000, 247.7), 1_982_236, delta=1)

    def test_nothing_to_measure_gives_none(self):
        self.assertIsNone(bar_scale(0, 200))
        self.assertIsNone(bar_scale(1000, 0))


class TestCardsForLayersNamedOnly(unittest.TestCase):
    """add_layer_from_path and buffer_analysis return {"success": True, "layer_name": ...}: they get an "added" card when the layer is new."""

    def _lookup(self, layer_id, name):
        return {"id": "L1", "name": name, "valid": True, "feature_count": 12, "source_path": "", "provider": "memory",
                "project_home": "", "profile_folder": "", "project_saved": False}

    def test_a_new_layer_named_only_gets_a_card(self):
        calls = [("add_layer_from_path", {"file_path": "x.gpkg"}, {"success": True, "layer_name": "Jordan ADM1"}),
                 ("buffer_analysis", {"layer_name": "sites"}, {"success": True, "layer_name": "sites_buffer"})]
        got = receipt.turn_receipts(calls, self._lookup, existing_ids=set())
        self.assertEqual([r["action"] for r in got], [receipt.ADDED_LAYER, receipt.ADDED_LAYER])
        self.assertEqual(got[0]["feature_count"], 12)

    def test_a_layer_that_was_there_before_gets_none(self):
        calls = [("set_layer_filter", {"layer_name": "sites"}, {"success": True, "layer_name": "sites"})]
        self.assertEqual(receipt.turn_receipts(calls, self._lookup, existing_ids={"L1"}), [])

    def test_without_the_before_snapshot_nothing_is_guessed(self):
        calls = [("add_layer_from_path", {}, {"success": True, "layer_name": "Jordan ADM1"})]
        self.assertEqual(receipt.turn_receipts(calls, self._lookup, existing_ids=None), [])

    def test_reads_and_edits_are_never_new_layers(self):
        self.assertFalse(receipt.names_a_new_layer("get_feature_count", {"success": True, "layer_name": "a"}))
        self.assertFalse(receipt.names_a_new_layer("add_field", {"success": True, "layer_name": "a"}))
        self.assertFalse(receipt.names_a_new_layer("buffer_analysis", {"error": "no", "layer_name": "a"}))


class TestWaitingStepIsNotDone(unittest.TestCase):
    def test_a_step_that_only_reached_its_card_is_not_listed_as_done(self):
        guard = loop_guard.LoopGuard()
        guard.record_call("get_feature_count", {"layer_name": "sites"}, False, pending=True)
        guard.record_call("buffer_analysis", {"layer_name": "sites"}, False)
        self.assertEqual(guard.done, ["buffer_analysis"])


class TestUnsavedProjectNotes(unittest.TestCase):
    """C46 step 6: a note made in one never-saved project showed up in the next, and a project's first Save As left its notes behind."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.unsaved = os.path.join(self.folder, "cartogen_ai_spatial_memory.sqlite")
        self.current = self.unsaved
        for p in (patch.object(memory.SpatialMemoryManager, "_unsaved_db_path", staticmethod(lambda: self.unsaved)),
                  patch.object(memory.SpatialMemoryManager, "_get_db_path", lambda _s: self.current),
                  patch.object(memory, "is_project_memory_persist_enabled", lambda: True),
                  patch.object(memory, "QGIS_AVAILABLE", False)):
            p.start()
            self.addCleanup(p.stop)
        self.manager = memory.SpatialMemoryManager()

    def _keys(self, path):
        with sqlite3.connect(path) as conn:
            rows = conn.execute("SELECT key FROM spatial_notes WHERE scope = 'project'").fetchall()
        conn.close()
        return [r[0] for r in rows]

    def test_a_new_unsaved_project_starts_with_no_notes(self):
        self.manager.store_project_note("team_base", "Mafraq")
        self.manager.switch_project()                    # File > New: still unsaved, so the same shared file
        self.assertEqual(self.manager.get_project_notes(), {})
        self.assertEqual(self._keys(self.unsaved), [])

    def test_the_first_save_as_takes_the_notes_along(self):
        self.manager.store_project_note("team_base", "Mafraq")
        self.current = os.path.join(self.folder, "C46A_spatial_memory.sqlite")
        self.manager.adopt_file_name()
        self.manager.store_project_note("road", "closed")
        self.assertEqual(sorted(self._keys(self.current)), ["road", "team_base"])
        self.assertEqual(self._keys(self.unsaved), [])

    def test_a_plain_save_changes_nothing(self):
        self.manager.store_project_note("team_base", "Mafraq")
        self.manager.adopt_file_name()
        self.assertEqual(self._keys(self.unsaved), ["team_base"])


class TestRefusedCallSendsNothing(unittest.TestCase):
    """Row C48 step 6: a refused or failed call returned only its error, so the reply must not say its layer may have been sent."""

    def setUp(self):
        from cartogen_ai.core.models import egress_gate
        self.gate = egress_gate
        self.warn = {"action": "warn", "warning": "careful"}

    def test_a_successful_call_keeps_the_warning(self):
        self.assertTrue(self.gate.result_warning(self.warn, {"success": True, "count": 8}))
        self.assertTrue(self.gate.result_warning(self.warn, {"count": 8}))

    def test_a_refused_or_failed_call_gets_no_warning(self):
        self.assertFalse(self.gate.result_warning(self.warn, {"error": "Model-written scripts are off in this project"}))
        self.assertFalse(self.gate.result_warning(self.warn, {"success": False, "message": "nothing done"}))

    def test_the_reply_note_is_added_only_for_a_call_that_ran(self):
        notes, ran, refused = [], {"count": 8}, {"error": "refused"}
        self.gate.note_warning(self.warn, ran, notes)
        self.gate.note_warning(self.warn, refused, notes)
        self.assertEqual(notes, ["careful"])
        self.assertEqual(ran["egress_warning"], "careful")
        self.assertNotIn("egress_warning", refused)

    def test_no_warn_decision_no_warning(self):
        self.assertFalse(self.gate.result_warning(None, {"success": True}))
        self.assertFalse(self.gate.result_warning({"action": "block"}, {"success": True}))
        self.assertTrue(self.gate.result_warning(self.warn, "plain text that went to the model"))


if __name__ == "__main__":
    unittest.main()
