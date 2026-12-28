"""Fixes from the 1.20.1 full test run (2026-12-26, PLAN-129) in real QGIS: the 1:N printed under a latitude/longitude map is the scale its
bar draws, a loaded or buffered layer gets its result card, and a project's notes move to its own file at its first Save As."""
import os
import shutil
import tempfile
import unittest

try:
    from qgis.core import (QgsCoordinateReferenceSystem, QgsDistanceArea, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                           QgsRectangle, QgsVectorLayer)
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


def _boot():
    from tests.test_chat_widget_live import _boot_qgis
    return _boot_qgis()


def _boxes(name="Jordan ADM1"):
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", name, "memory")
    feats = []
    for i, (x0, y0) in enumerate(((34.96, 29.19), (37.1, 29.19), (34.96, 31.3), (37.1, 31.3))):
        f = QgsFeature(layer.fields())
        f.setAttributes([f"a{i}"])
        f.setGeometry(QgsGeometry.fromRect(QgsRectangle(x0, y0, x0 + 2.14, y0 + 2.07)))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestPrintedScaleIsTheBarScale(unittest.TestCase):
    def setUp(self):
        _boot()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def _layout(self, ellipsoid):
        from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        QgsProject.instance().setEllipsoid(ellipsoid)
        _boxes()
        res = create_print_layout("Jordan", page_size="A3", page_orientation="Landscape", zoom_to_layer="Jordan ADM1", confirmed=True)
        self.assertTrue(res.get("success"), res)
        layout = QgsProject.instance().layoutManager().layoutByName(res["layout_name"])
        return layout, layout.itemById("MAP_MAIN")

    def _printed(self, layout):
        import re
        text = layout.itemById("MAP_INFO").text()
        return int(re.search(r"Scale 1:([\d,]+)", text).group(1).replace(",", ""))

    def test_with_an_ellipsoid_the_line_is_the_width_measured_across_the_middle(self):
        layout, map_item = self._layout("EPSG:7030")
        e = map_item.extent()
        y = (e.yMinimum() + e.yMaximum()) / 2
        area = QgsDistanceArea()
        area.setSourceCrs(map_item.crs(), QgsProject.instance().transformContext())
        area.setEllipsoid("EPSG:7030")
        expected = area.measureLine(QgsPointXY(e.xMinimum(), y), QgsPointXY(e.xMaximum(), y)) * 1000 / map_item.rect().width()
        self.assertAlmostEqual(self._printed(layout), expected, delta=expected * 0.005)
        self.assertGreater(abs(self._printed(layout) - map_item.scale()) / map_item.scale(), 0.1, "the old number was QGIS's map scale")

    def test_with_no_ellipsoid_the_line_uses_the_bars_equator_degrees(self):
        layout, map_item = self._layout("NONE")
        expected = map_item.extent().width() * 111319.49079327357 * 1000 / map_item.rect().width()
        self.assertAlmostEqual(self._printed(layout), expected, delta=expected * 0.005)

    def test_a_projected_map_keeps_qgis_scale(self):
        from cartogen_ai.core.agent.tools.printed_scale import printed_scale
        from qgis.core import QgsLayoutItemMap, QgsPrintLayout
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
        layout = QgsPrintLayout(QgsProject.instance())
        layout.initializeDefaults()
        item = QgsLayoutItemMap(layout)
        item.attemptResize(__import__("qgis.core", fromlist=["QgsLayoutSize"]).QgsLayoutSize(200, 150))
        item.setCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
        item.setExtent(QgsRectangle(200000, 3300000, 600000, 3700000))
        self.assertAlmostEqual(printed_scale(item), item.scale(), delta=1)


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestCardsForLoadAndBuffer(unittest.TestCase):
    def setUp(self):
        _boot()
        try:
            from processing.core.Processing import Processing
            Processing.initialize()
        except ImportError:
            self.skipTest("QGIS Processing is not available")
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.tmp = tempfile.mkdtemp(prefix="cg_fix_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_loaded_file_and_a_buffer_get_added_cards(self):
        from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter
        from cartogen_ai.core.agent import receipt
        from cartogen_ai.core.agent.tools.vector_tools import add_layer_from_path, buffer_analysis
        src = _boxes("boxes")
        path = os.path.join(self.tmp, "boxes.gpkg")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        QgsVectorFileWriter.writeAsVectorFormatV3(src, path, QgsCoordinateTransformContext(), options)
        before = set(QgsProject.instance().mapLayers())
        loaded = add_layer_from_path(path, layer_name="Jordan ADM1")
        buffered = buffer_analysis("boxes", 0.01, output_name="boxes_buffer")
        calls = [("add_layer_from_path", {"file_path": path}, loaded), ("buffer_analysis", {"layer_name": "boxes"}, buffered)]
        got = receipt.turn_receipts(calls, receipt.qgis_lookup, existing_ids=before)
        self.assertEqual([(r["action"], r["layer_name"], r["feature_count"]) for r in got],
                         [(receipt.ADDED_LAYER, "Jordan ADM1", 4), (receipt.ADDED_LAYER, buffered["layer_name"], 4)])
        self.assertEqual(got[1]["storage"], "memory", "the buffer card says Temporary layer, not saved")


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestNotesFollowTheFirstSave(unittest.TestCase):
    def setUp(self):
        _boot()
        from qgis.core import QgsSettings
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_PERSIST_PROJECT_MEMORY
        settings = QgsSettings()
        previous = settings.value(SETTINGS_PERSIST_PROJECT_MEMORY, False)
        settings.setValue(SETTINGS_PERSIST_PROJECT_MEMORY, True)
        self.addCleanup(settings.setValue, SETTINGS_PERSIST_PROJECT_MEMORY, previous)
        self.tmp = tempfile.mkdtemp(prefix="cg_notes_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        from cartogen_ai.core.agent import memory
        self.unsaved = os.path.join(self.tmp, "unsaved.sqlite")
        original = memory.SpatialMemoryManager.__dict__["_unsaved_db_path"]   # the staticmethod itself, not the bare function
        memory.SpatialMemoryManager._unsaved_db_path = staticmethod(lambda: self.unsaved)
        self.addCleanup(setattr, memory.SpatialMemoryManager, "_unsaved_db_path", original)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.manager = memory.SpatialMemoryManager()

    def test_a_note_after_the_first_save_stays_with_that_project(self):
        project = QgsProject.instance()
        project.projectSaved.connect(self.manager.adopt_file_name)          # what plugin_main connects
        self.addCleanup(project.projectSaved.disconnect, self.manager.adopt_file_name)
        self.manager.store_project_note("team_base", "Mafraq")
        self.assertTrue(project.write(os.path.join(self.tmp, "C46A.qgz")))
        self.manager.store_project_note("road", "closed")
        project.clear()
        self.manager.switch_project()
        self.assertEqual(self.manager.get_project_notes(), {}, "a new empty project knows none of C46A's notes")
        project.read(os.path.join(self.tmp, "C46A.qgz"))
        self.manager.switch_project()
        self.assertEqual(self.manager.get_project_notes(), {"team_base": "Mafraq", "road": "closed"})


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestNightMappingNote(unittest.TestCase):
    def test_the_welcome_privacy_note_is_readable_in_night_mapping(self):
        from qgis.core import QgsApplication
        from qgis.PyQt.QtGui import QPalette
        from qgis.PyQt.QtWidgets import QApplication, QLabel
        from cartogen_ai.core.ui import design_tokens
        from cartogen_ai.core.ui.theme_palette import extract_theme_palette
        from cartogen_ai.core.ui.welcome import WelcomeBlock
        _boot()
        if "Night Mapping" not in QgsApplication.uiThemes():
            self.skipTest("this QGIS has no Night Mapping theme")
        before = QApplication.instance().styleSheet(), QApplication.palette()
        self.addCleanup(lambda: (QApplication.instance().setStyleSheet(before[0]), QApplication.setPalette(before[1])))
        QgsApplication.setUITheme("Night Mapping")
        tokens = design_tokens.tokens(extract_theme_palette())
        block = WelcomeBlock(tokens, "local")
        block.show()
        QApplication.processEvents()
        note = [lab for lab in block.findChildren(QLabel) if lab.parent() is not None and lab.parent().objectName() == "privacyNote" and lab.text()]
        self.assertTrue(note)
        note[0].ensurePolished()
        colour = note[0].palette().color(QPalette.ColorRole.WindowText).name()
        self.assertGreaterEqual(design_tokens.contrast_ratio(colour, tokens["panel"]), 4.5, colour)
        block.deleteLater()


if __name__ == "__main__":
    unittest.main()
