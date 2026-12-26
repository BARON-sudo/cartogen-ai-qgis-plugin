"""Phase 7b (UI-10, UI-11): what the confirmation and privacy cards say. Offline; the widgets are in tests/test_dock_cards_live.py.
Replaces the tests of render_safety_gate_html, which the card widgets replace."""
import datetime
import unittest

from cartogen_ai.core.ui import card_model as cm


def task(**kw):
    base = {"id": "4", "pending_tool": "field_calculator", "pending_args": {}, "rationale": "Adds a numeric severity field.", "is_destructive": True}
    base.update(kw)
    return base


class TestActNamedLabels(unittest.TestCase):
    def test_every_primary_label_is_a_verb_and_its_object(self):
        cases = [
            (task(egress_override=True), "Send to cloud once"),
            (task(pending_tool="export_layer", pending_args={"output_path": "C:/out/Jordan_ADM1.gpkg"}), "Overwrite file"),
            (task(pending_tool="save_project"), "Replace project file"),
            (task(pending_tool="delete_features", pending_args={"feature_ids": list(range(14))}), "Delete 14 features"),
            (task(pending_tool="remove_layer", pending_args={"layer_name": "roads"}), "Delete layer"),
            (task(pending_tool="field_calculator", pending_args={"layer_name": "x", "expression": "2", "feature_count": 212}), "Update 212 features"),
            (task(pending_tool="field_calculator", pending_args={"layer_name": "x", "new_field": "severity"}), "Add field"),
            (task(pending_tool="load_stac_assets", is_destructive=False), "Download layer"),
            (task(pending_tool="execute_pyqgis_script"), "Run script"),
            (task(pending_tool="export_layout_pdf", pending_args={"override_checks": True}), "Publish anyway"),
            (task(pending_tool="something_else"), "Apply change"),
        ]
        for t, label in cases:
            self.assertEqual(cm.confirm_label(t), label, t["pending_tool"])
            self.assertNotIn(cm.confirm_label(t), cm.RETIRED_LABELS)

    def test_styles(self):
        self.assertEqual(cm.confirm_style(task(egress_override=True)), "warning")
        self.assertEqual(cm.confirm_style(task(pending_tool="load_stac_assets", is_destructive=False)), "accent")
        self.assertEqual(cm.confirm_style(task(pending_tool="field_calculator", pending_args={"new_field": "s"})), "accent")
        self.assertEqual(cm.confirm_style(task(pending_tool="delete_features")), "danger")


class TestRowsComeOnlyFromThePendingCall(unittest.TestCase):
    def test_rows(self):
        rows = dict(cm.card_rows(task(pending_args={"layer_name": "GDACS Disaster Alerts - Yemen", "new_field": "severity"})))
        self.assertEqual(rows["Layer"], "GDACS Disaster Alerts - Yemen")
        self.assertEqual(rows["Field"], "severity")
        self.assertNotIn("File", rows)
        self.assertNotIn("Scope", rows)

    def test_a_file_row_shows_the_file_name_only(self):
        rows = dict(cm.card_rows(task(pending_tool="export_layer", pending_args={"output_path": "C:\\Users\\me\\out\\Jordan_ADM1.gpkg"})))
        self.assertEqual(rows["File"], "Jordan_ADM1.gpkg")

    def test_scope_and_where(self):
        rows = dict(cm.card_rows(task(pending_args={"layer_name": "x", "selected_only": True}), where="openrouter.ai"))
        self.assertEqual(rows["Scope"], "Selected features only")
        self.assertEqual(rows["Where"], "openrouter.ai")

    def test_the_sentence_is_the_gate_rationale_not_model_text(self):
        self.assertEqual(cm.card_sentence(task()), "Adds a numeric severity field.")
        self.assertTrue(cm.card_sentence(task(rationale="")))


class TestFooterAndTime(unittest.TestCase):
    def test_footer_says_typing_works_except_for_the_privacy_card(self):
        self.assertIn("type confirm", cm.footer_text(task()))
        self.assertIn("type confirm", cm.footer_text(task(is_destructive=False)))
        self.assertIn("does not approve", cm.footer_text(task(egress_override=True)))

    def test_expiry(self):
        t = task(updated_at="2026-12-26T14:22:00+00:00")
        self.assertEqual(cm.expiry_text(t, 600, tz=datetime.timezone.utc), "Expires at 14:32")
        self.assertFalse(cm.is_expired(t, 600, now=datetime.datetime(2026, 12, 26, 14, 31, tzinfo=datetime.timezone.utc)))
        self.assertTrue(cm.is_expired(t, 600, now=datetime.datetime(2026, 12, 26, 14, 33, tzinfo=datetime.timezone.utc)))
        self.assertFalse(cm.is_expired(task(), 600))
        self.assertEqual(cm.expiry_text(task(), 600), "")

    def test_lines(self):
        self.assertEqual(cm.chosen_line("Overwrite file", datetime.datetime(2026, 12, 26, 14, 22)), "You chose Overwrite file at 14:22")
        self.assertEqual(cm.CANCELLED, "Cancelled. Nothing was changed.")


if __name__ == "__main__":
    unittest.main()
