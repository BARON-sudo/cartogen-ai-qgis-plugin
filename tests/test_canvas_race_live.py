"""Live check (real QGIS): tools that add layers while the canvas draws, with and without core/canvas_pause (BUG-2026-12-18-1, PLAN-102).

Each variant runs in its OWN process, because the fault being chased is a native crash that would otherwise end the whole live job. The scene is the one
a real session has: a real QgsMapCanvas bound to the project's layer tree (so every layer a tool adds is drawn, as in QGIS itself), a labelled,
graduated layer, a draw started before each batch of tools, and tools that add and remove layers on the GUI thread while that draw runs.

GUARDED must finish cleanly: that is the claim the plugin makes (the dispatcher runs every non-read tool inside canvas_pause.paused). UNGUARDED is run to
show whether the race is real on this QGIS; its outcome is printed, never asserted, because a crash there is the bug itself and a pass proves nothing."""
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

try:
    import qgis.core  # noqa: F401
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

ROOT = Path(__file__).resolve().parents[1]
ROUNDS = 40
REPEATS = 3
TIMEOUT_SECONDS = 600

SCENE = textwrap.dedent('''
    import os, sys, time
    from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsProject, QgsVectorLayer,
                           QgsVectorLayerSimpleLabeling)
    from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas
    from qgis.PyQt.QtCore import QCoreApplication
    mode, rounds = sys.argv[1], int(sys.argv[2])
    app = QgsApplication([], True)
    app.initQgis()
    from cartogen_ai.core import canvas_pause
    from cartogen_ai.core.agent.tools import registry, styling_tools
    import cartogen_ai.core.agent.tools  # registers every tool
    from cartogen_ai.core.agent.tools.data_layer_tools import create_virtual_layer
    project = QgsProject.instance()
    canvas = QgsMapCanvas()
    canvas.resize(1000, 700)
    bridge = QgsLayerTreeMapCanvasBridge(project.layerTreeRoot(), canvas)
    poly = QgsVectorLayer("Polygon?crs=EPSG:4326&field=pcode:string&field=name:string", "bnd", "memory")
    feats = []
    for i in range(20):
        f = QgsFeature(poly.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i + 1} 0,{i + 1} 1,{i} 1,{i} 0))"))
        f.setAttributes([f"P{i:02d}", f"name{i}"])
        feats.append(f)
    poly.dataProvider().addFeatures(feats)
    table = QgsVectorLayer("None?field=code:string&field=value:double", "tbl", "memory")
    rows = []
    for i in range(20):
        f = QgsFeature(table.fields())
        f.setAttributes([f"P{i:02d}", float(i * 3)])
        rows.append(f)
    table.dataProvider().addFeatures(rows)
    project.addMapLayer(poly)
    project.addMapLayer(table)
    made = create_virtual_layer("joined", 'SELECT b.geometry AS geometry, b.pcode, b.name, t.value FROM "bnd" b LEFT JOIN "tbl" t ON b.pcode = t.code', "geometry")
    assert made.get("success"), made
    layer = project.mapLayersByName("joined")[0]
    settings = QgsPalLayerSettings()
    settings.fieldName = "name"
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    styling_tools.apply_graduated_style("joined", "value")
    reg = registry.TOOL_REGISTRY
    calls = [
        lambda: reg["centroid"]("joined"),
        lambda: reg["dissolve_layer"]("joined"),
        lambda: reg["buffer_analysis"]("joined", 0.1),
        lambda: reg["apply_labels"]("joined", "name"),
        lambda: reg["apply_graduated_style"]("joined", "value"),
        lambda: reg["select_by_expression"]("joined", '"value" > 30'),
    ]
    def pump(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.002)
    canvas.zoomToFullExtent()
    for n in range(rounds):
        canvas.refresh()
        pump(30)                                  # the draw starts and its worker threads run
        for call in calls:
            if mode == "guarded":
                with canvas_pause.paused(canvas):
                    call()
            else:
                call()
            pump(5)
        for out in [l for l in project.mapLayers().values() if l.name() not in ("bnd", "tbl", "joined")]:
            if mode == "guarded":
                with canvas_pause.paused(canvas):
                    project.removeMapLayer(out.id())
            else:
                project.removeMapLayer(out.id())
        pump(20)
    canvas.waitWhileRendering()
    print("SCENE_OK", mode, rounds)
    sys.stdout.flush()
    os._exit(0)
''')


def _run(mode):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=os.pathsep.join([str(ROOT / "src"), str(ROOT), os.environ.get("PYTHONPATH", "")]))
    try:
        proc = subprocess.run([sys.executable, "-X", "faulthandler", "-c", SCENE, mode, str(ROUNDS)], env=env, capture_output=True, text=True,
                              timeout=TIMEOUT_SECONDS, cwd=str(ROOT), check=False)
    except subprocess.TimeoutExpired:
        return None, "timed out"
    return proc.returncode, (proc.stdout + proc.stderr)[-1800:]


@unittest.skipUnless(QGIS_AVAILABLE, "needs a real QGIS")
class TestCanvasRace(unittest.TestCase):
    def test_tools_with_the_canvas_paused_never_crash(self):
        for attempt in range(REPEATS):
            code, tail = _run("guarded")
            self.assertEqual(code, 0, f"guarded run {attempt + 1} ended with {code}:\n{tail}")
            self.assertIn("SCENE_OK", tail)

    def test_the_same_scene_without_the_pause_is_recorded(self):
        outcomes = []
        for _ in range(REPEATS):
            code, tail = _run("unguarded")
            outcomes.append(code)
            if code != 0:
                print(f"UNGUARDED run ended with {code}:\n{tail}")
        print(f"CANVAS_RACE unguarded exit codes: {outcomes} (0 = no crash seen in {ROUNDS} rounds x {REPEATS})")


if __name__ == "__main__":
    unittest.main()
