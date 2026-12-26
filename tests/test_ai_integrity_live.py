"""Phase 4 of the 1.20.1 task list (PLAN-120), live QGIS: the script guard in the real worker job runner (R20), the store_global_memory and
QA-gate cards through the real dispatcher (R22, R24), and the compaction of a real turn's messages (R18). CI-only: written without a QGIS
here; the Docker QGIS run is the execution evidence."""
import json
import os
import shutil
import tempfile
import unittest

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


def _boot_qgis():
    from tests.test_chat_widget_live import _boot_qgis as _shared_boot
    return _shared_boot()


def _points(name, count=3):
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", name, "memory")
    feats = []
    for i in range(count):
        f = QgsFeature(layer.fields())
        f.setAttributes([f"p{i}"])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(35.9 + i * 0.01, 31.9)))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestScriptGuardInTheWorker(unittest.TestCase):
    """R20: a script run by the worker's own job runner cannot open, write or replace the person's files, and says "blocked"."""

    def setUp(self):
        _boot_qgis()
        from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

        from cartogen_ai.core.agent.services import _script_isolation_worker as w
        self.w = w
        self.home = tempfile.mkdtemp()                      # stands for the person's own folder
        self.job = os.path.join(self.home, "job")           # the worker's job folder
        os.makedirs(self.job)
        self.addCleanup(shutil.rmtree, self.home, True)
        self.user_file = os.path.join(self.home, "roads.gpkg")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        QgsVectorFileWriter.writeAsVectorFormatV3(_points("roads"), self.user_file, QgsCoordinateTransformContext(), options)
        with open(self.user_file, "rb") as handle:
            self.user_bytes = handle.read()
        QgsProject.instance().clear()
        QgsProject.instance().addMapLayer(_points("work"))
        self.project_path = os.path.join(self.job, "scratch.qgz")
        QgsProject.instance().write(self.project_path)

    def _run(self, script):
        from qgis.core import QgsRasterLayer
        job = {"script": script, "project_path": self.project_path, "result_project_path": os.path.join(self.job, "result.qgz")}
        factory = lambda: {"QgsProject": QgsProject, "QgsVectorLayer": QgsVectorLayer, "QgsRasterLayer": QgsRasterLayer,  # noqa: E731
                           "QgsFeature": QgsFeature, "QgsGeometry": QgsGeometry, "QgsPointXY": QgsPointXY}
        return self.w._run_job(job, factory)

    def _unchanged(self):
        with open(self.user_file, "rb") as handle:
            self.assertEqual(handle.read(), self.user_bytes, "the person's file changed")

    def test_opening_and_editing_a_file_by_path_is_blocked(self):
        script = (f"def run():\n    lyr = QgsVectorLayer({self.user_file!r}, 'r', 'ogr')\n    lyr.startEditing()\n"
                  "    for f in lyr.getFeatures():\n        lyr.deleteFeature(f.id())\n    lyr.commitChanges()\n    return 'done'\n")
        response = self._run(script)
        self.assertTrue(response.get("blocked"), response)
        self.assertIn("Blocked", response["error"])
        self._unchanged()

    def test_a_caught_refusal_is_still_reported_as_blocked(self):
        script = (f"def run():\n    try:\n        QgsVectorLayer({self.user_file!r}, 'r', 'ogr')\n    except Exception:\n        pass\n"
                  "    return 'all good'\n")
        response = self._run(script)
        self.assertTrue(response.get("blocked"), response)
        self.assertNotIn("success", response)

    def test_an_imported_writer_cannot_write_outside_the_job_folder(self):
        target = os.path.join(self.home, "copy.gpkg")
        # `from qgis.core import QgsVectorFileWriter` is refused by the source check already; the module attribute is the way round it.
        script = ("import qgis.core as qc\n"
                  "def run():\n    lyr = QgsProject.instance().mapLayersByName('work')[0]\n"
                  "    o = qc.QgsVectorFileWriter.SaveVectorOptions()\n    o.driverName = 'GPKG'\n"
                  f"    qc.QgsVectorFileWriter.writeAsVectorFormatV3(lyr, {target!r}, qc.QgsCoordinateTransformContext(), o)\n    return 1\n")
        response = self._run(script)
        # The source check refuses the writer by name too, before the guard is reached; either way nothing is written.
        self.assertIn("Blocked", response.get("error", ""), response)
        self.assertNotIn("success", response)
        self.assertFalse(os.path.exists(target))

    def test_reading_another_project_is_refused_before_the_run(self):
        response = self._run(f"def run():\n    QgsProject.instance().read({self.user_file!r})\n    return 1\n")
        self.assertTrue(response.get("blocked"), response)

    def test_ordinary_scripts_still_work(self):
        """A memory layer, isinstance on a project layer and a write inside the job folder are what scripts normally do."""
        script = ("from qgis.core import QgsVectorLayer as V\n"
                  "def run():\n    work = QgsProject.instance().mapLayersByName('work')[0]\n"
                  "    out = QgsVectorLayer('Point?crs=EPSG:4326', 'out', 'memory')\n    QgsProject.instance().addMapLayer(out)\n"
                  "    return [isinstance(work, QgsVectorLayer), isinstance(work, V), out.isValid()]\n")
        response = self._run(script)
        self.assertTrue(response.get("success"), response)
        self.assertEqual(response["result"], [True, True, True])

    def test_the_real_classes_are_untouched_after_a_run(self):
        self._run(f"def run():\n    QgsVectorLayer({self.user_file!r}, 'r', 'ogr')\n")
        layer = QgsVectorLayer(self.user_file, "after", "ogr")     # the test process's own class, not a stand-in
        self.assertTrue(layer.isValid())
        self.assertEqual(type(layer).__name__, "QgsVectorLayer")


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestCardsThroughTheDispatcher(unittest.TestCase):
    """R22 and R24 through the real dispatcher: the model's call waits on a card; only the person's Confirm runs it."""

    def setUp(self):
        _boot_qgis()
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        QgsProject.instance().clear()
        self.agent = CartogenAi()
        self.agent._unconfirmed_untagged = lambda name, args: []  # PLAN-123: the untagged-layer question is not what this test checks
        self.agent._is_plan_gate_enabled = lambda: False

    def _pending(self, tool):
        return [t for t in self.agent.task_manager.tasks if t.get("status") == "PREVIEW_READY" and t.get("pending_tool") == tool]

    def test_a_global_note_waits_for_the_persons_confirm(self):
        from unittest.mock import MagicMock, patch

        from cartogen_ai.core.agent.tools import task_tools
        manager = MagicMock()
        manager.store_global_note.return_value = {"success": True}
        with patch.dict(task_tools._BOUND, {"memory_manager": manager}):
            res = self.agent._real_execute_tool("store_global_memory", json.dumps({"key": "office", "value": "Amman", "confirmed": True}))
            self.assertEqual(res["status"], "PREVIEW_REQUIRED")
            manager.store_global_note.assert_not_called()
            self.assertEqual(len(self._pending("store_global_memory")), 1)
            self.agent._real_execute_tool("store_global_memory", json.dumps(res["arguments"]), user_confirmed=True)
        manager.store_global_note.assert_called_once_with("office", "Amman")

    def test_a_failed_check_override_waits_for_the_persons_confirm(self):
        from cartogen_ai.core.models import dataset_status as ds
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "zones", "memory")
        bowtie = QgsFeature(layer.fields())
        bowtie.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0, 1 1, 1 0, 0 1, 0 0))"))       # self-intersecting: the geometry check fails
        layer.dataProvider().addFeatures([bowtie])
        QgsProject.instance().addMapLayer(layer)
        ds.set_initial_status(layer, "STAGED", note="test")
        args = {"layer_name": "zones", "target_status": "VALIDATED", "note": "the person checked it", "override": True}
        res = self.agent._real_execute_tool("advance_dataset_status", json.dumps(args))
        self.assertEqual(res.get("status"), "PREVIEW_REQUIRED", res)
        self.assertEqual(ds.get_dataset_status(layer)["status"], "STAGED")
        done = self.agent._real_execute_tool("advance_dataset_status", json.dumps(res["arguments"]), user_confirmed=True)
        self.assertTrue(done.get("success"), done)
        self.assertEqual(ds.get_dataset_status(layer)["status"], "VALIDATED")


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestTurnWithRealTools(unittest.TestCase):
    """R19 and R27 on a real tool: an unknown argument is named, and the reply says what failed."""

    def setUp(self):
        _boot_qgis()
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        QgsProject.instance().clear()
        QgsProject.instance().addMapLayer(_points("sites"))
        self.agent = CartogenAi()
        self.agent._unconfirmed_untagged = lambda name, args: []  # PLAN-123: the untagged-layer question is not what this test checks
        self.agent._is_plan_gate_enabled = lambda: False

    def test_an_unknown_argument_is_reported(self):
        res = self.agent._real_execute_tool("get_feature_count", json.dumps({"layer_name": "sites", "only_visible": True}))
        self.assertEqual(res.get("ignored_arguments"), ["only_visible"], res)
        self.assertIn("'only_visible' is not an argument", res["ignored_arguments_note"])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestScriptsOffInProtectedProjects(unittest.TestCase):
    """R20, owner decision 2026-12-26: in a project with a RESTRICTED or SENSITIVE layer, a model script is refused unless the person
    ticked 'Also in projects with protected layers'."""

    def setUp(self):
        _boot_qgis()
        from qgis.core import QgsSettings

        from cartogen_ai.infrastructure.settings_keys import SETTINGS_MODEL_SCRIPTS_IN_PROTECTED
        self.key = SETTINGS_MODEL_SCRIPTS_IN_PROTECTED
        settings = QgsSettings()
        before = settings.value(self.key, None)
        self.addCleanup(lambda: settings.remove(self.key) if before is None else settings.setValue(self.key, before))
        settings.remove(self.key)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def _project(self, level):
        from cartogen_ai.core.models import sensitivity
        layer = _points("clinics")
        QgsProject.instance().addMapLayer(layer)
        if level:
            sensitivity.set_layer_sensitivity(layer, level, "test")
        return layer

    def test_a_sensitive_layer_turns_scripts_off_by_default(self):
        from cartogen_ai.core.agent.tools import system_tools
        self._project("SENSITIVE")
        result = system_tools.execute_pyqgis_script("def run():\n    return 1\n")
        self.assertTrue(result.get("blocked"), result)
        self.assertIn("RESTRICTED or SENSITIVE", result["error"])

    def test_a_derived_copy_counts_too(self):
        from cartogen_ai.core.agent.tools import system_tools
        from cartogen_ai.core.agent.lineage import tag_layer_lineage
        source = self._project("RESTRICTED")
        copy = _points("clinics_copy")
        QgsProject.instance().addMapLayer(copy)
        tag_layer_lineage(copy, "buffer_analysis", {"layer_name": source.name()}, source_layers=[source.name()], source_ids=[source.id()])
        self.assertEqual(system_tools.protected_layer_count(QgsProject.instance().mapLayers().values()), 2)

    def test_an_open_project_or_the_persons_opt_in_allows_scripts(self):
        from qgis.core import QgsSettings

        from cartogen_ai.core.agent.tools import system_tools
        self._project(None)
        self.assertIsNone(system_tools.protected_project_refusal())
        self._project("SENSITIVE")
        self.assertIsNotNone(system_tools.protected_project_refusal())
        QgsSettings().setValue(self.key, True)
        self.assertIsNone(system_tools.protected_project_refusal())


if __name__ == "__main__":
    unittest.main()
