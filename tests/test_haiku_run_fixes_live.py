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
class TestProjectRefreshRunsAfterQgisIsDone(unittest.TestCase):
    def test_a_clear_and_a_read_queue_one_refresh(self):
        import plugin_main
        from qgis.PyQt.QtWidgets import QApplication
        _boot()
        plugin = plugin_main.CartogenAi.__new__(plugin_main.CartogenAi)
        plugin._agent, plugin.dock_widget, plugin._project_refresh_pending = None, None, False
        calls = []
        plugin._refresh_after_project_change = lambda: (calls.append(1), setattr(plugin, "_project_refresh_pending", False))
        plugin._on_project_changed()
        plugin._on_project_changed()
        self.assertEqual(calls, [], "nothing runs inside QGIS's own clear() or read()")
        for _ in range(5):
            QApplication.processEvents()
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
