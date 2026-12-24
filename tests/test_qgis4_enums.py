"""BUG-2026-12-24-2: plugins.qgis.org's QGIS 4 check flagged three unscoped enum names in the rebuilt 1.20.0 zip
(workflow_file_tools._layer_info used QgsWkbTypes.PointGeometry / LineGeometry / PolygonGeometry). QGIS 4.2.2 and 4.4.0 still
accept those names (probed 2026-12-24), so the lookup worked, but the directory lists every such name against the upload.

The real check is the `QGIS 4 enum check (plugins.qgis.org)` job in tests.yml, which runs the directory's own script and image on the
built zip and is a required release check. This offline test is a quick guard for the one family that was found, so a reintroduction
fails on any machine before CI. Pure: reads source files, needs no QGIS."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNSCOPED_GEOMETRY = re.compile(r"QgsWkbTypes\.(Point|Line|Polygon|Unknown|Null)Geometry\b")


class TestNoUnscopedGeometryEnums(unittest.TestCase):
    def test_shipped_code_uses_scoped_geometry_types(self):
        hits = []
        for folder in ("src", "."):
            top = os.path.join(ROOT, folder)
            for dirpath, dirnames, filenames in os.walk(top):
                if folder == ".":
                    dirnames[:] = []
                for name in filenames:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, name)
                    with open(path, encoding="utf-8") as fh:
                        for number, line in enumerate(fh, 1):
                            if UNSCOPED_GEOMETRY.search(line):
                                hits.append(f"{os.path.relpath(path, ROOT)}:{number}")
        self.assertEqual(hits, [], "use Qgis.GeometryType.Point / Line / Polygon (plugins.qgis.org flags the old names)")

    def test_the_pattern_catches_the_old_line(self):
        old = '{QgsWkbTypes.PointGeometry: "point", QgsWkbTypes.LineGeometry: "line", QgsWkbTypes.PolygonGeometry: "polygon"}'
        self.assertEqual(len(UNSCOPED_GEOMETRY.findall(old)), 3)
        self.assertIsNone(UNSCOPED_GEOMETRY.search('{Qgis.GeometryType.Point: "point"}'))

    def test_the_directory_check_is_a_required_release_check(self):
        from tools.release_gate import REQUIRED_CHECKS
        self.assertIn("QGIS 4 enum check (plugins.qgis.org)", REQUIRED_CHECKS)


if __name__ == "__main__":
    unittest.main()
