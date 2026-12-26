"""Phase 7b (UI-09, UI-12, UI-15): the welcome note, the notice banner text, the progress and Stopped cards, the context row by layer ID.
Offline; the widgets are in tests/test_dock_cards_live.py."""
import unittest

from cartogen_ai.core.agent.map_context import filter_layers_by_selection
from cartogen_ai.core.ui import card_model as cm
from cartogen_ai.core.ui import context_model as ctx
from cartogen_ai.core.ui import design_tokens as dt
from cartogen_ai.core.ui import progress_card as pc

TOK = dt.tokens(None)


def plan(*statuses):
    return {"title": "Importing boundaries", "tasks": [{"id": str(i), "description": f"step {i}", "status": s} for i, s in enumerate(statuses, 1)]}


class TestProgressCard(unittest.TestCase):
    def test_step_counter_counts_real_steps(self):
        self.assertEqual(pc.step_counter(plan("DONE", "DONE", "IN_PROGRESS", "TODO")["tasks"]), "Step 3 of 4")
        self.assertEqual(pc.step_counter(plan("DONE", "DONE")["tasks"]), "2 of 2 done")
        self.assertEqual(pc.step_counter([]), "")

    def test_the_bar_is_finished_over_total_and_indeterminate_without_a_plan(self):
        self.assertEqual(pc.bar_fraction(plan("DONE", "DONE", "IN_PROGRESS", "TODO")["tasks"]), 0.5)
        self.assertIsNone(pc.bar_fraction([]))

    def test_states(self):
        self.assertEqual(pc.step_state({"status": "IN_PROGRESS"}), "IN_PROGRESS")
        self.assertEqual(pc.step_state({"status": "PREVIEW_READY", "pending_tool": "x"}), "WAITING")
        self.assertEqual(pc.step_state({"status": "TODO"}, stopped=True), "SKIPPED")
        self.assertEqual(pc.step_state({"status": "FAILED"}), "FAILED")

    def test_the_card_has_no_stop_button_and_no_braille_or_emoji(self):
        html = pc.render_progress_html(plan("DONE", "IN_PROGRESS", "TODO"), TOK, lambda name, colour: f"cartogen-icon://{name}")
        self.assertNotIn("Stop", html.replace("Stopping", ""))
        self.assertIn("Step 2 of 3", html)
        self.assertFalse(any(0x2800 <= ord(c) <= 0x28FF or ord(c) > 0x1F000 for c in html))
        self.assertIn("cartogen-icon://spinner", html)
        self.assertIn("Stopping after this step", pc.render_progress_html(plan("IN_PROGRESS"), TOK, lambda n, c: n, stopping=True))

    def test_the_stopped_card_lists_only_done_steps_as_done(self):
        p = plan("DONE", "FAILED", "TODO")
        done, rest = pc.done_and_not_done(p["tasks"])
        self.assertEqual(done, ["step 1"])
        self.assertEqual(rest, ["step 2", "step 3"])
        html = pc.render_stopped_html(p, TOK, lambda n, c: n)
        self.assertIn("Done before you stopped", html)
        self.assertIn("Not done", html)
        self.assertIn("cartogen://resume", html)
        self.assertEqual(pc.resume_request(p["tasks"]), "Continue with the steps that were not done: step 2; step 3.")
        self.assertNotIn("cartogen://resume", pc.render_stopped_html(plan("DONE"), TOK, lambda n, c: n))

    def test_announcement(self):
        self.assertEqual(pc.announcement(plan("DONE", "DONE", "IN_PROGRESS", "TODO")), "Step 3 of 4: step 3")


class TestWelcomeAndNotice(unittest.TestCase):
    def test_privacy_note_follows_the_status(self):
        self.assertIn("stays on this device", cm.privacy_note("local"))
        self.assertEqual(cm.privacy_note("cloud_enforce"), "Cloud model selected. Protected layers are blocked.")
        self.assertEqual(cm.privacy_note("cloud_warn"), "Cloud model selected. Protected layers are checked with you first.")
        self.assertEqual(cm.privacy_note("cloud_off"), "Cloud model selected. Protected layers are not protected.")
        self.assertIn("Settings", cm.privacy_note("not_connected"))

    def test_the_banner_is_one_line_and_the_steps_are_behind_how_to_fix(self):
        message = "**Optional packages missing:** docx (documents).\n\nThe **qpip** plugin installs them.\n\nThen restart QGIS."
        self.assertEqual(cm.notice_summary(message), "Optional packages missing: docx (documents).")
        self.assertIn("restart QGIS", cm.notice_details(message))
        self.assertNotIn("**", cm.notice_details(message))


LAYERS = [
    {"id": "a1", "name": "Jordan ADM1", "group": "Boundaries", "file": "jor_adm1.gpkg", "provider": "ogr"},
    {"id": "a2", "name": "Jordan ADM1", "group": "Old", "file": "jor_adm1_2019.shp", "provider": "ogr"},
    {"id": "r1", "name": "Roads", "group": "", "file": "roads.gpkg", "provider": "ogr"},
    {"id": "c1", "name": "Camps", "group": "", "file": "camps.gpkg", "provider": "ogr", "protected": True},
]


class TestContextRowByLayerId(unittest.TestCase):
    def test_duplicates_get_a_qualifier_group_first(self):
        q = ctx.layer_qualifiers(LAYERS)
        self.assertEqual((q["a1"], q["a2"], q["r1"]), ("Boundaries", "Old", ""))
        same_group = [dict(LAYERS[0], group="G"), dict(LAYERS[1], group="G")]
        self.assertEqual(ctx.layer_qualifiers(same_group), {"a1": "jor_adm1.gpkg", "a2": "jor_adm1_2019.shp"})

    def test_summary_rows_of_the_spec(self):
        self.assertEqual(ctx.context_summary([], {}), "No layers in this project")
        self.assertEqual(ctx.context_summary(LAYERS, {}), "All layers · 4 layers")
        self.assertEqual(ctx.context_summary(LAYERS, {"a2": False, "r1": False, "c1": False}),
                         "Jordan ADM1 (Boundaries) · 1 layer · 1 protected left out")
        self.assertEqual(ctx.context_summary(LAYERS, {"c1": False}), "Jordan ADM1 (Boundaries), Jordan ADM1 (Old) +1 · 3 layers · 1 protected left out")

    def test_description_names_every_chosen_layer(self):
        self.assertEqual(ctx.context_description(LAYERS[:2], {"a2": False}), "Currently: Jordan ADM1 (Boundaries)")

    def test_the_model_gets_the_layer_chosen_by_id_and_never_the_id(self):
        map_ctx = {"layer_count": 2, "layers": [{"id": "a1", "name": "Jordan ADM1"}, {"id": "a2", "name": "Jordan ADM1"}]}
        out = filter_layers_by_selection(map_ctx, {"a2": False})
        self.assertEqual(out["layers"], [{"name": "Jordan ADM1"}])
        self.assertEqual(out["layer_count"], 1)
        self.assertNotIn("id", filter_layers_by_selection(map_ctx, {})["layers"][0], "the ids never reach the model")
        self.assertEqual(len(map_ctx["layers"]), 2, "the original is not changed")


if __name__ == "__main__":
    unittest.main()
