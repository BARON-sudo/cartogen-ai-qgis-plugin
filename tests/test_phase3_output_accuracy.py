"""Phase 3 of the 1.20.0 task list (PLAN-119), offline: the pure rules behind R09, R10, R11, R12, R13, R14, R15 and R16. The QGIS halves are
tests/test_output_accuracy_live.py and tests/test_print_accuracy_live.py."""
import ast
import glob
import os
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import _layer_lookup as ll
from cartogen_ai.core.agent.tools import _memory_layer as ml
from cartogen_ai.core.agent.tools import _scope as sc
from cartogen_ai.core.agent.tools import layout_style as ls
from cartogen_ai.core.agent.tools import layout_tools as lt
from cartogen_ai.core.agent.tools import vector_tools as vt

TOOLS = os.path.join(os.path.dirname(__file__), "..", "src", "cartogen_ai", "core", "agent", "tools")


def _crs(geographic=True, authid="EPSG:4326", valid=True):
    crs = MagicMock()
    crs.isValid.return_value, crs.isGeographic.return_value, crs.authid.return_value = valid, geographic, authid
    return crs


class TestR14GeographicBuffer(unittest.TestCase):
    def _layer(self, **kw):
        layer = MagicMock()
        layer.crs.return_value = _crs(**kw)
        return layer

    def test_a_metre_number_on_a_lat_lon_layer_is_refused(self):
        text = vt.geographic_buffer_refusal(self._layer(), "clinics", 5000)
        self.assertIn("DEGREES", text)
        self.assertIn("Nothing was made", text)

    def test_a_small_degree_distance_runs(self):
        self.assertIsNone(vt.geographic_buffer_refusal(self._layer(), "clinics", 0.05))

    def test_a_projected_layer_is_never_refused(self):
        self.assertIsNone(vt.geographic_buffer_refusal(self._layer(geographic=False), "clinics", 5000))


class TestR11CountMode(unittest.TestCase):
    def test_count_field_name_avoids_existing_fields(self):
        layer = MagicMock()
        fields = [MagicMock(), MagicMock()]
        fields[0].name.return_value, fields[1].name.return_value = "count", "Count_2"
        layer.fields.return_value = fields
        self.assertEqual(vt.count_field_name(layer), "count_3")

    @patch.object(vt, "QGIS_AVAILABLE", True)
    @patch.object(vt, "verify_crs_compatibility", return_value={})
    @patch.object(vt, "_find_layer_by_name", return_value=MagicMock())
    def test_an_unknown_mode_is_an_error(self, _find, _crs_check):
        self.assertIn("error", vt.spatial_join("a", "b", mode="sum"))


class TestR15JoinMessage(unittest.TestCase):
    def test_first_says_the_other_rows_are_not_in_the_result(self):
        text = vt.cardinality_message(2, "name", "needs", "districts", one_to_many=False)
        self.assertIn("Only the FIRST matching row", text)
        self.assertNotIn("duplicate", text)

    def test_one_to_many_says_the_result_has_more_features(self):
        self.assertIn("more features", vt.cardinality_message(2, "name", "needs", "districts", one_to_many=True))

    def test_extra_rows_count(self):
        layer = MagicMock()
        layer.featureCount.return_value = 5
        layer.uniqueValues.return_value = {"a", "b", "c"}
        self.assertEqual(vt.extra_rows_count(layer, "k"), 2)


class TestR16KeepCrs(unittest.TestCase):
    def test_with_crs_sets_a_crs_the_layer_lost(self):
        layer, crs = MagicMock(), MagicMock()
        crs.isValid.return_value = True
        layer.crs.return_value = object()
        self.assertIs(ml.with_crs(layer, crs), layer)
        layer.setCrs.assert_called_once_with(crs)

    def test_no_layer_in_the_tools_is_built_from_authid_alone(self):
        """Every memory layer built as '...?crs={x.authid()}' in the tools is wrapped in with_crs, so a CRS with no EPSG code survives."""
        bare = []
        for path in glob.glob(os.path.join(TOOLS, "*.py")):
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            wrapped = {id(n.args[0]) for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "with_crs" and n.args}
            bare.extend(f"{os.path.basename(path)}:{node.lineno}" for node in ast.walk(tree)
                        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "QgsVectorLayer" and node.args
                        and "authid()" in ast.unparse(node.args[0]) and "crs=" in ast.unparse(node.args[0]) and id(node) not in wrapped)
        allowed = {"data_layer_tools.py", "export_tools.py", "health_rates_tool.py"}     # set with keep_crs right after (R16)
        self.assertEqual([b for b in bare if b.split(":")[0] not in allowed], [])


class TestR12Scope(unittest.TestCase):
    def test_a_filter_note_gives_the_unfiltered_total(self):
        note = sc.scope_note({"filter": "\"kind\" = 'clinic'", "selected": 0, "unfiltered_total": 4}, 3)
        self.assertIn("3 of 4", note)

    def test_a_selection_that_was_not_used_is_named(self):
        self.assertIn("not just the selection", sc.scope_note({"filter": None, "selected": 1, "unfiltered_total": None}, 4))

    def test_the_whole_layer_needs_no_note(self):
        self.assertIsNone(sc.scope_note({"filter": None, "selected": 0, "unfiltered_total": None}, 4))


class TestR09LiveScale(unittest.TestCase):
    def test_the_scale_part_becomes_the_expression_and_the_rest_stays(self):
        out = lt.with_live_scale("EPSG:4326 (WGS 84)   |   Scale 1:1,236,290   |   Prepared 2026-12-26")
        self.assertEqual(out, "EPSG:4326 (WGS 84)   |   " + lt.LIVE_SCALE_TEXT + "   |   Prepared 2026-12-26")
        self.assertIn("item_variables('MAP_MAIN')", lt.LIVE_SCALE_TEXT)

    def test_a_line_without_a_scale_is_left(self):
        self.assertEqual(lt.with_live_scale("no scale here"), "no scale here")


class TestR13LegendPanel(unittest.TestCase):
    def test_a_short_legend_gets_its_own_height(self):
        self.assertEqual(ls.legend_panel_height(88.0, 20.0, True), 20.0 + ls.LEGEND_PANEL_PAD_MM)

    def test_a_tall_or_unmeasured_legend_keeps_the_frame(self):
        self.assertEqual(ls.legend_panel_height(35.0, 60.0, True), 35.0)
        self.assertEqual(ls.legend_panel_height(35.0, 10.0, False), 35.0)


class _Layer:
    def __init__(self, layer_id):
        self._id = layer_id

    def id(self):
        return self._id

    def providerType(self):
        return "memory"


class TestR10FindLayer(unittest.TestCase):
    def _project(self, by_name, by_id=None):
        project = MagicMock()
        project.mapLayersByName.side_effect = lambda n: by_name.get(n, [])
        project.mapLayer.side_effect = (by_id or {}).get
        return project

    def test_one_layer_of_that_name(self):
        a = _Layer("a1")
        self.assertIs(ll.find_layer("roads", self._project({"roads": [a]})), a)

    def test_an_id_finds_its_layer(self):
        b = _Layer("roads_b2")
        self.assertIs(ll.find_layer("roads_b2", self._project({"roads": [_Layer("a1"), b]}, {"roads_b2": b})), b)

    def test_a_shared_name_is_refused_with_both_ids(self):
        with self.assertRaises(ll.AmbiguousLayerNameError) as ctx:
            ll.find_layer("roads", self._project({"roads": [_Layer("a1"), _Layer("b2")]}))
        self.assertIn("a1", str(ctx.exception))
        self.assertIn("b2", str(ctx.exception))

    def test_missing_is_none(self):
        self.assertIsNone(ll.find_layer("ghost", self._project({})))


if __name__ == "__main__":
    unittest.main()
