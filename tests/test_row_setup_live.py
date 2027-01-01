"""Real-QGIS check of the row setup (tools/row_setup.py, PLAN-093), in the CI live job: for a few rows the script starts the project, loads the layers the hand sheet used to tell a tester to add,
fixes the missing CRS of the mesh, makes the scratch layer, saves the project into results/outputs/<row>, and puts the row's files in a short private folder. The panel is not running here, so the chat step
reports that and nothing else may be reported. Written without a QGIS install: CI's first run is its first execution; the page viewer window needs a GUI session and is not covered here."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from qgis.core import QgsProject
    LIVE = True
except ImportError:
    LIVE = False

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestRowSetupInRealQgis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        import make_full_smoke_fixtures as fx
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.pkg = str(Path(cls.tmp.name) / "pkg")
        files = Path(cls.pkg) / "3_test_files"
        shutil.copytree(ROOT / "docs" / "release_smoke_assets" / "inputs", files)
        for item in (ROOT / "docs" / "hand_test_v2_inputs").iterdir():
            shutil.copy(item, files / item.name)
        fx.write_all(files)
        cls.root = str(Path(cls.tmp.name) / "short")
        cls.results = str(Path(cls.pkg) / "results")

    def setUp(self):
        import row_setup
        import smoke_cards
        self.rs, self.sc = row_setup, smoke_cards
        self.addCleanup(QgsProject.instance().clear)
        import kit_requests
        self.addCleanup(kit_requests.set_tool_pause, 0)          # a Stop row slows the agent's tool steps; later tests run at full speed

    def setup_row(self, row_id):
        card = {"id": row_id, "title": row_id, "can_run": True, "why_not": "", "starts_from": "x", "do": "Open Settings", "expect": "", "pass_if": "", "also_capture": "", "slow": False,
                "machine_checked_by": [], "model_needed": False, "internet_needed": False, "files": []}
        return self.rs.apply(card, self.pkg, self.root, self.results)

    def only_the_chat_problem(self, out):
        self.assertEqual([p for p in out["problems"] if "chat" not in p], [], out["problems"])

    def test_an_empty_project_with_layers_is_saved_and_the_files_are_in_the_short_folder(self):
        out = self.setup_row("C6-identify-at-point")
        self.only_the_chat_problem(out)
        names = sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())
        self.assertEqual(names, ["smoke_admin", "smoke_points_4326", "smoke_zones"])
        self.assertTrue(Path(out["project"]).is_file())
        self.assertEqual(QgsProject.instance().fileName(), out["project"])
        self.assertEqual(Path(out["files"]), Path(self.root) / "C6")
        self.assertTrue((Path(self.root) / "C6" / "smoke_data.gpkg").is_file())
        self.assertIn("DONE FOR YOU BY THE SCRIPT", out["card"])
        self.assertIn(str(Path(self.root) / "C6"), out["card"])

    def test_the_mesh_gets_its_crs_the_dem_is_named_and_a_csv_becomes_a_point_layer(self):
        self.only_the_chat_problem(self.setup_row("B6-mesh-to-raster"))
        mesh = QgsProject.instance().mapLayersByName("smoke_mesh")
        self.assertEqual(len(mesh), 1)
        self.assertEqual(mesh[0].crs().authid(), "EPSG:32636")
        self.only_the_chat_problem(self.setup_row("V3-contour"))
        self.assertEqual([lyr.name() for lyr in QgsProject.instance().mapLayers().values()], ["dem"])
        self.only_the_chat_problem(self.setup_row("V4-animate"))
        events = QgsProject.instance().mapLayersByName("smoke_events")[0]
        self.assertTrue(events.isValid())
        self.assertEqual(events.featureCount(), 6)

    def test_a_copy_of_the_start_project_is_opened_and_saved_under_the_row(self):
        out = self.setup_row("B1-routing-plain")
        self.only_the_chat_problem(out)
        self.assertTrue(QgsProject.instance().mapLayers())
        self.assertTrue(out["project"].endswith("B1.qgz"))
        self.assertEqual(QgsProject.instance().fileName(), out["project"])

    def test_the_scratch_layer_of_the_copy_row_is_empty_and_has_the_named_fields(self):
        self.only_the_chat_problem(self.setup_row("C5-copy-features"))
        scratch = QgsProject.instance().mapLayersByName("admin_copy")[0]
        self.assertEqual(scratch.featureCount(), 0)
        self.assertEqual([f.name() for f in scratch.fields() if f.name() != "fid"], ["admin_name", "population"])        # a GeoPackage always adds its own fid key
        self.assertEqual(scratch.crs(), QgsProject.instance().mapLayersByName("smoke_admin")[0].crs())

    def test_the_profiles_folder_is_copied_next_to_the_saved_project_for_the_layout_row(self):
        out = self.setup_row("E3-layout-model")
        self.only_the_chat_problem(out)
        self.assertTrue((Path(out["project"]).parent / "cartogen_profiles" / "smoke_cod.json").is_file())

    def test_a_second_setup_of_the_same_row_starts_from_clean_files(self):
        first = self.setup_row("C7-field-rules")
        (Path(first["files"]) / "left_over.txt").write_text("from the first attempt", encoding="utf-8")
        second = self.setup_row("C7-field-rules")
        self.assertFalse((Path(second["files"]) / "left_over.txt").exists())

    def test_the_persona_settings_are_reset_before_and_the_files_report_is_written_after(self):
        from qgis.core import QgsSettings
        QgsSettings().setValue("cartogen_ai/persona_primary", "urban_planner")
        out = self.setup_row("R1-H1-persona-panel")
        self.only_the_chat_problem(out)
        self.assertFalse(QgsSettings().contains("cartogen_ai/persona_primary"))
        QgsSettings().setValue("cartogen_ai/persona_primary", "urban_planner")
        card = {"id": "R1-H1-persona-panel"}
        (Path(out["project"]).parent / "made.csv").write_text("a", encoding="utf-8")
        report = self.rs.finish(card, self.pkg, self.root, self.results, 0)
        self.assertIn("made.csv", report)
        self.assertFalse(QgsSettings().contains("cartogen_ai/persona_primary"))
        self.assertTrue((Path(self.results) / "evidence" / "R1-H1-persona-panel" / "files_made.txt").is_file())


    # ---- PLAN-130: the agent parts of the 1.20.1 rows C45 to C56 ----
    def test_every_agent_part_row_sets_up_with_no_problem(self):
        import build_computer_use as bcu
        for row in bcu.agent_part_rows():
            with self.subTest(row=row["id"]):
                out = self.setup_row(row["id"])
                self.only_the_chat_problem(out)
                self.assertTrue(Path(out["project"]).is_file())
                self.rs.finish({"id": row["id"]}, self.pkg, self.root, self.results, 0)

    def test_the_two_layers_with_one_name_sit_in_their_two_groups(self):
        self.only_the_chat_problem(self.setup_row("C53A-dock-cards-context-agent"))
        root = QgsProject.instance().layerTreeRoot()
        self.assertEqual([lyr.name() for lyr in root.findGroup("Boundaries").findLayers()], ["Jordan ADM1"])
        self.assertEqual([lyr.name() for lyr in root.findGroup("Old").findLayers()], ["Jordan ADM1"])
        self.assertEqual(len(QgsProject.instance().mapLayersByName("Jordan ADM1")), 2)

    def test_the_copies_are_in_4326_and_two_layers_share_the_name_facilities(self):
        self.only_the_chat_problem(self.setup_row("C47A-output-accuracy-agent"))
        districts = QgsProject.instance().mapLayersByName("districts")[0]
        facilities = QgsProject.instance().mapLayersByName("facilities")
        self.assertEqual(districts.crs().authid(), "EPSG:4326")
        self.assertEqual(districts.featureCount(), 3)
        self.assertEqual(len(facilities), 2)
        self.assertEqual({f.crs().authid() for f in facilities}, {"EPSG:4326"})
        self.assertNotEqual(facilities[0].source(), facilities[1].source())

    def test_a_tag_is_set_and_the_settings_come_back_after_the_row_and_after_a_crash(self):
        import json
        from qgis.core import QgsApplication, QgsSettings
        s = QgsSettings()
        s.setValue("cartogen_ai/egress_gate_mode", "enforce")
        s.remove("UI/UITheme")
        self.addCleanup(s.remove, "cartogen_ai/egress_gate_mode")
        out = self.setup_row("C51A-owner-choices-agent")
        self.only_the_chat_problem(out)
        camps = QgsProject.instance().mapLayersByName("camps")[0]
        self.assertEqual(json.loads(camps.customProperty("cartogen_ai/sensitivity"))["level"], "SENSITIVE")
        self.assertEqual(s.value("cartogen_ai/egress_gate_mode"), "warn")
        self.rs.finish({"id": "C51A-owner-choices-agent"}, self.pkg, self.root, self.results, 0)
        self.assertEqual(s.value("cartogen_ai/egress_gate_mode"), "enforce")
        # a crash in C49A: its 'after' never runs; the next row puts the setting back before it starts
        self.only_the_chat_problem(self.setup_row("C49A-safe-defaults-agent"))
        self.assertEqual(s.value("cartogen_ai/egress_gate_mode"), "blok")
        self.only_the_chat_problem(self.setup_row("C50A-visual-findings-agent"))
        self.assertEqual(s.value("cartogen_ai/egress_gate_mode"), "enforce")
        self.assertFalse(s.contains(self.rs.SAVED_TEST_SETTINGS_KEY))
        # the theme row switches QGIS to Night Mapping and back
        if "Night Mapping" in QgsApplication.uiThemes():
            self.only_the_chat_problem(self.setup_row("C56B-windows-night-mapping-agent"))
            self.assertEqual(s.value("UI/UITheme"), "Night Mapping")
            self.rs.finish({"id": "C56B-windows-night-mapping-agent"}, self.pkg, self.root, self.results, 0)
            self.assertFalse(s.contains("UI/UITheme"))


if __name__ == "__main__":
    unittest.main()
