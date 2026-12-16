"""Rows run in a project that was never saved left no evidence (2026-12-15 run: V6, V7, V8, G6, G7 were 'no plugin tool call recorded').

The plugin writes cartogen_evidence/<stamp>_<n> next to the saved project, and under the QGIS profile (<profile>/cartogen_ai/exports) while the project is unsaved. The
smoke collector read only the first place. Offline half: the list of places. Live half (QGIS CI job): the place the plugin really writes to is one the collector reads."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import collect_evidence as ce  # noqa: E402

try:
    import qgis.core  # noqa: F401
    LIVE = True
except ImportError:
    LIVE = False


class TestEvidenceRoots(unittest.TestCase):
    def test_a_saved_project_reads_the_folder_next_to_it(self):
        roots = ce.evidence_roots(os.path.join("p", "proj.qgz"), "", [])
        self.assertIn(os.path.join("p", "cartogen_evidence"), roots)

    def test_an_unsaved_project_also_reads_the_profile_folder_the_plugin_falls_back_to(self):
        roots = ce.evidence_roots("", os.path.join("profile", "QGIS"), [])
        self.assertIn(os.path.join("profile", "QGIS", "cartogen_ai", "exports", "cartogen_evidence"), roots)

    def test_folders_found_under_the_output_folder_are_kept(self):
        walked = [os.path.join("results", "outputs", "A1", "cartogen_evidence")]
        self.assertIn(walked[0], ce.evidence_roots("", "", walked))


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestUnsavedProjectEvidenceIsCollected(unittest.TestCase):
    def setUp(self):
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)

    def test_the_folder_the_plugin_writes_for_an_unsaved_project_is_copied_by_the_collector(self):
        from qgis.core import QgsProject

        from cartogen_ai.core.agent import evidence
        from cartogen_ai.core.agent.tools._paths import resolve_output_path
        QgsProject.instance().clear()
        self.assertEqual(QgsProject.instance().fileName(), "")
        folder = resolve_output_path(evidence.relative_folder("t1"))
        self.addCleanup(lambda: __import__("shutil").rmtree(os.path.dirname(folder), ignore_errors=True))
        os.makedirs(folder, exist_ok=True)
        Path(folder, "steps.jsonl").write_text('{"tool": "add_layout_chart"}\n', encoding="utf-8")
        out = tempfile.mkdtemp()
        ce._STATE.update({"lines": [], "connected": False, "out": out, "last": time.time() - 60})
        ce._copy_plugin_evidence(out)
        self.assertIn("add_layout_chart", Path(out, "tools_called.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
