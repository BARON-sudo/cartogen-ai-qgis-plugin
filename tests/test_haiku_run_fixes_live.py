"""Fixes from the 1.20.1 Haiku computer-use run of 2026-12-28 (PLAN-131) in real QGIS: layer order inside groups, the context picker with two
layers of one name, every CLI provider in the quick switcher, tooltips that show while another program has the focus, resizable windows, the
misspelt protection value explained, and a project's notes that do not move when a project is only opened."""
import os
import tempfile
import unittest

try:
    from qgis.core import QgsProject, QgsSettings, QgsVectorLayer
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


def _boot():
    from tests.test_chat_widget_live import _boot_qgis
    return _boot_qgis()


def _points(name):
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", name, "memory")
    QgsProject.instance().addMapLayer(layer, False)
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestLayerOrderInsideGroups(unittest.TestCase):
    def setUp(self):
        _boot()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_layers_in_one_group_take_the_given_order(self):
        from cartogen_ai.core.agent.tools.styling_tools import set_layer_order
        root = QgsProject.instance().layerTreeRoot()
        group = root.addGroup("Boundaries")
        a, b = _points("a"), _points("b")
        group.addLayer(a)
        group.addLayer(b)
        result = set_layer_order(["b", "a"])
        self.assertTrue(result.get("success"), result)
        self.assertEqual([n.name() for n in group.children()], ["b", "a"])
        self.assertNotIn("note", result)

    def test_layers_in_two_groups_say_so(self):
        from cartogen_ai.core.agent.tools.styling_tools import set_layer_order
        root = QgsProject.instance().layerTreeRoot()
        one, two = root.addGroup("One"), root.addGroup("Two")
        one.addLayer(_points("a"))
        two.addLayer(_points("b"))
        result = set_layer_order(["b", "a"])
        self.assertTrue(result.get("success"), result)
        self.assertIn("different groups", result["note"])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestContextPickerWithTwoLayersOfOneName(unittest.TestCase):
    def setUp(self):
        _boot()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_the_tagged_copy_starts_unticked(self):
        from cartogen_ai.core.models.sensitivity import set_layer_sensitivity
        from cartogen_ai.core.ui.layer_context_picker_dialog import LayerContextPickerDialog
        tagged, plain = _points("Jordan ADM1"), _points("Jordan ADM1")
        QgsProject.instance().layerTreeRoot().addLayer(tagged)
        QgsProject.instance().layerTreeRoot().addLayer(plain)
        set_layer_sensitivity(tagged, "SENSITIVE", "test")
        layers = [{"id": layer.id(), "name": layer.name(), "type": "Point", "feature_count": 0} for layer in (tagged, plain)]
        dialog = LayerContextPickerDialog(layers, {})
        self.assertFalse(dialog._checkboxes[tagged.id()].isChecked())
        self.assertTrue(dialog._checkboxes[plain.id()].isChecked())


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestTheQuickSwitcherKeepsEveryProvider(unittest.TestCase):
    def test_every_cli_stays_listed_after_another_provider_is_picked(self):
        _boot()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_EXPERIMENTAL_CLI
        settings = QgsSettings()
        before = settings.value(SETTINGS_EXPERIMENTAL_CLI, None)
        self.addCleanup(lambda: settings.remove(SETTINGS_EXPERIMENTAL_CLI) if before is None else settings.setValue(SETTINGS_EXPERIMENTAL_CLI, before))
        settings.setValue(SETTINGS_EXPERIMENTAL_CLI, True)
        values = [value for _label, value in CartogenAiDockWidget._provider_choices("ollama")]
        for cli in ("claude_cli", "codex_cli", "agy_cli"):
            self.assertIn(cli, values)
        settings.setValue(SETTINGS_EXPERIMENTAL_CLI, False)
        values = [value for _label, value in CartogenAiDockWidget._provider_choices("ollama")]
        self.assertNotIn("codex_cli", values)


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestWindowsAndTooltips(unittest.TestCase):
    def test_the_chip_shows_its_tooltip_while_another_window_is_active(self):
        _boot()
        from qgis.PyQt.QtCore import Qt
        from cartogen_ai.core.ui import design_tokens
        from cartogen_ai.core.ui.dock_header import DockHeader
        from cartogen_ai.core.ui.theme import extract_theme_palette
        header = DockHeader(design_tokens.tokens(extract_theme_palette()))
        self.assertTrue(header.provider_chip.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips))
        self.assertTrue(header.status_btn.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips))

    def test_settings_opens_taller_and_every_window_has_a_resize_corner(self):
        _boot()
        from cartogen_ai.core.ui.memory_dialog import CartogenAiMemoryDialog
        from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
        settings = CartogenAiSettingsDialog()
        self.addCleanup(settings.deleteLater)
        self.assertTrue(settings.isSizeGripEnabled())
        self.assertGreaterEqual(settings.height(), min(settings.maximumHeight(), 640))
        from types import SimpleNamespace
        memory = CartogenAiMemoryDialog(SimpleNamespace(_agent_provider=lambda: None))
        self.addCleanup(memory.deleteLater)
        self.assertTrue(memory.isSizeGripEnabled())


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestMisspeltProtectionValue(unittest.TestCase):
    def test_the_block_says_the_setting_is_not_recognised(self):
        _boot()
        from cartogen_ai.core.models import egress_gate
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_EGRESS_GATE_MODE
        settings = QgsSettings()
        before = settings.value(SETTINGS_EGRESS_GATE_MODE, None)
        self.addCleanup(lambda: settings.remove(SETTINGS_EGRESS_GATE_MODE) if before is None else settings.setValue(SETTINGS_EGRESS_GATE_MODE, before))
        settings.setValue(SETTINGS_EGRESS_GATE_MODE, "blok")
        self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_ENFORCE)
        self.assertIn("does not recognise", egress_gate._block_result("summarise_layer", {"smoke_points": "SENSITIVE"})["message"])
        card = egress_gate.preview_required("summarise_layer", {}, {"action": "block", "layers": {"smoke_points": "SENSITIVE"}})
        self.assertIn("does not recognise", card["rationale"])          # the card the person sees (Haiku kit dry run, 2026-12-28)
        settings.setValue(SETTINGS_EGRESS_GATE_MODE, "enforce")
        self.assertNotIn("does not recognise", egress_gate._block_result("summarise_layer", {"smoke_points": "SENSITIVE"})["message"])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestOpeningAProjectMovesNoNotes(unittest.TestCase):
    def setUp(self):
        _boot()
        from cartogen_ai.core.agent import memory
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_PERSIST_PROJECT_MEMORY
        settings = QgsSettings()
        previous = settings.value(SETTINGS_PERSIST_PROJECT_MEMORY, False)
        settings.setValue(SETTINGS_PERSIST_PROJECT_MEMORY, True)
        self.addCleanup(settings.setValue, SETTINGS_PERSIST_PROJECT_MEMORY, previous)
        self.tmp = tempfile.mkdtemp(prefix="cartogen_c46a_")
        original = memory.SpatialMemoryManager.__dict__["_unsaved_db_path"]
        memory.SpatialMemoryManager._unsaved_db_path = staticmethod(lambda: os.path.join(self.tmp, "unsaved.sqlite"))
        self.addCleanup(setattr, memory.SpatialMemoryManager, "_unsaved_db_path", original)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.manager = memory.SpatialMemoryManager()
        project = QgsProject.instance()
        project.projectSaved.connect(self.manager.adopt_file_name)          # what plugin_main connects
        self.addCleanup(project.projectSaved.disconnect, self.manager.adopt_file_name)

    def test_a_note_of_a_new_unsaved_project_stays_out_of_the_project_that_is_opened(self):
        project = QgsProject.instance()
        path = os.path.join(self.tmp, "C46A.qgz")
        self.manager.store_project_note("team_base", "Mafraq")
        self.assertTrue(project.write(path))
        project.clear()
        self.manager.switch_project()
        self.manager.store_project_note("scratch", "not for C46A")       # a note in a new, unsaved project
        project.read(path)
        self.manager.switch_project()
        self.assertEqual(self.manager.get_project_notes(), {"team_base": "Mafraq"})


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestReopenedProjectKeepsItsLayerTree(unittest.TestCase):
    """Second Haiku run, 2026-12-28 (C45A): after Project > Close and Open Recent the Layers panel and the map were empty while the project still held its
    12-feature layer. The layer-tree repair had been moved to a timer, which the QGIS window can run while it is still loading the project (it processes
    events while layers load), when every node still points at no layer. The repair runs again only at the end of the read, as in 1.20.0."""

    def test_the_project_signals_repair_the_tree_at_once_and_queue_nothing(self):
        import plugin_main
        _boot()
        plugin = plugin_main.CartogenAi.__new__(plugin_main.CartogenAi)
        plugin._agent, plugin.dock_widget = None, None
        self.assertFalse(hasattr(plugin_main.CartogenAi, "_refresh_after_project_change"))
        path = os.path.join(tempfile.mkdtemp(prefix="cartogen_c45a_"), "C45A.qgz")
        project = QgsProject.instance()
        project.clear()
        layer = _points("Jordan ADM1")
        project.layerTreeRoot().addLayer(layer)
        self.assertTrue(project.write(path))
        project.clear()
        project.readProject.connect(plugin._on_project_changed)
        self.addCleanup(project.readProject.disconnect, plugin._on_project_changed)
        self.assertTrue(project.read(path))
        self.assertEqual([n.name() for n in project.layerTreeRoot().findLayers()], ["Jordan ADM1"])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestSecondHaikuRunInQgis(unittest.TestCase):
    """Second Haiku run, 2026-12-28: field values of the first features (C51A), tags set only by the row's own entry, and the panel docked and sized by the
    script (C50A, C52A, C55A)."""

    def test_get_attributes_gives_the_values_of_the_first_features(self):
        _boot()
        from qgis.core import QgsFeature
        from cartogen_ai.core.agent.tools.vector_tools import get_attributes
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer&field=name:string&field=when:date", "c51a_sites", "memory")
        QgsProject.instance().addMapLayer(layer)
        self.addCleanup(QgsProject.instance().removeMapLayer, layer.id())
        rows = []
        for i in range(5):
            feature = QgsFeature(layer.fields())
            feature.setAttributes([i, f"site {i}", None])
            rows.append(feature)
        layer.dataProvider().addFeatures(rows)
        self.assertEqual(get_attributes("c51a_sites"), ["n", "name", "when"])
        out = get_attributes("c51a_sites", first=3)
        self.assertEqual(out["shown"], 3)
        self.assertEqual(out["features"][2], {"n": 2, "name": "site 2", "when": None})
        import json
        json.dumps(out)

    def test_night_mapping_windows_take_the_dark_theme_colours(self):
        """C56B: with Night Mapping chosen, the palette the windows are built from is dark even where the live application palette is still light."""
        _boot()
        from cartogen_ai.core.ui import theme_palette
        from qgis.core import QgsApplication
        if "Night Mapping" not in QgsApplication.uiThemes():
            self.skipTest("this QGIS has no Night Mapping theme")
        settings = QgsSettings()
        before = settings.value("UI/UITheme", "default")
        self.addCleanup(settings.setValue, "UI/UITheme", before)
        settings.setValue("UI/UITheme", "Night Mapping")
        palette = theme_palette.extract_theme_palette()
        self.assertLess(theme_palette._luminance(palette["window"]), 0.5)
        self.assertLess(theme_palette._luminance(palette["base"]), 0.5)
        settings.setValue("UI/UITheme", "default")
        light = theme_palette.extract_theme_palette()
        self.assertNotEqual(light["window"], palette["window"])

    def test_a_row_gives_only_its_own_tags(self):
        _boot()
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import row_setup
        project = QgsProject.instance()
        project.clear()
        left, camps = _points("smoke_points"), _points("camps")
        project.addMapLayer(left)
        project.addMapLayer(camps)
        left.setCustomProperty(row_setup.SENSITIVITY_PROPERTY, '{"level": "SENSITIVE", "reason": "an earlier row"}')
        self.assertEqual(row_setup.set_tags(project, {"camps": "RESTRICTED", "gone": "SENSITIVE"}), ["gone is not loaded, so it could not be tagged SENSITIVE"])
        self.assertEqual(left.customProperty(row_setup.SENSITIVITY_PROPERTY, ""), "")
        self.assertIn("RESTRICTED", camps.customProperty(row_setup.SENSITIVITY_PROPERTY, ""))
        project.clear()

    def test_a_proxy_switched_on_in_a_row_is_switched_off_after_it(self):
        """PC dry run of package v4, 2026-12-28: QGIS 4 keeps the proxy as proxy/proxy-enabled and proxy/proxy-host; the kit saved and restored only the QGIS 3
        names, so a proxy that C49A's tester left on would have stayed on for every later row."""
        _boot()
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import row_setup
        from qgis.core import QgsNetworkAccessManager
        settings = QgsSettings()
        keys = ("proxy/proxy-enabled", "proxy/proxy-host", "proxy/proxy-port", "proxy/proxy-type", row_setup.SAVED_TEST_SETTINGS_KEY)

        def clear():
            for key in keys:
                settings.remove(key)
            QgsNetworkAccessManager.instance().setupDefaultProxyAndCache()
        clear()
        self.addCleanup(clear)                                          # never leave a proxy on for the tests that follow, even when an assertion fails
        row_setup.reset_settings(["save_test_settings"])
        settings.setValue("proxy/proxy-enabled", True)                 # what Settings > Options > Network writes in QGIS 4
        settings.setValue("proxy/proxy-host", "10.1.2.3")
        settings.setValue("proxy/proxy-port", 8080)
        row_setup.reset_settings(["restore_test_settings"])
        self.assertIsNone(settings.value("proxy/proxy-enabled", None))
        self.assertIsNone(settings.value("proxy/proxy-host", None))
        self.assertNotEqual(QgsNetworkAccessManager.instance().fallbackProxy().hostName(), "10.1.2.3")

    def test_the_panel_is_docked_narrow_normal_and_floated_wide(self):
        _boot()
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import row_setup
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QDockWidget, QMainWindow, QWidget
        main = QMainWindow()
        main.setCentralWidget(QWidget())
        main.resize(1400, 800)
        dock = QDockWidget("Cartogen AI", main)
        body = QWidget()
        body.setMinimumWidth(320)
        dock.setWidget(body)
        main.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        main.show()
        self.addCleanup(main.close)
        dock.setFloating(True)
        self.assertTrue(row_setup.set_panel("narrow", dock=dock, main=main).startswith("docked"))
        self.assertFalse(dock.isFloating())
        narrow = dock.width()
        self.assertLess(narrow, 380)
        self.assertTrue(row_setup.set_panel("normal", dock=dock, main=main).startswith("docked"))
        self.assertGreater(dock.width(), narrow)
        self.assertTrue(row_setup.set_panel("wide", dock=dock, main=main).startswith("floating"))
        self.assertTrue(dock.isFloating())
        self.assertGreaterEqual(dock.width(), 900)
        row_setup.set_panel("normal", dock=dock, main=main)
        self.assertFalse(dock.isFloating())
        self.assertEqual(row_setup.set_panel("normal", dock=None) if row_setup._plugin_dock() is None else "no Cartogen panel is open", "no Cartogen panel is open")


if __name__ == "__main__":
    unittest.main()
