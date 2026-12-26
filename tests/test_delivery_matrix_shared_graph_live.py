"""Real QGIS (CI live job): the delivery-route matrix from ONE shared road graph with every stop tied in must equal the matrix from one graph per origin
(the routine it replaces) and the native point-to-point calls, for both strategies, with one-way streets, and with stops placed between road vertices,
where the per-origin routine charges a partial edge and the shared graph ties the stop in. Profiling report 2026-12-20."""
import unittest
from unittest.mock import patch

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer

ON_VERTICES = ["POINT(0 0)", "POINT(0.02 0.03)", "POINT(0.04 0.04)", "POINT(0.04 0)", "POINT(0.01 0.01)"]
MID_EDGE = ["POINT(0.005 0)", "POINT(0.02 0.033)", "POINT(0.037 0.04)", "POINT(0.04 0.012)", "POINT(0.01 0.026)"]      # on roads, between vertices


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestSharedGraphMatchesPerOriginTrees(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def _layers(self, stops):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        roads = QgsVectorLayer("LineString?crs=EPSG:4326&field=ow:string&field=maxspeed:double", "grid", "memory")
        feats = []
        for i in range(5):
            for j in range(4):
                for wkt in (f"LINESTRING({i * 0.01} {j * 0.01}, {i * 0.01} {(j + 1) * 0.01})", f"LINESTRING({j * 0.01} {i * 0.01}, {(j + 1) * 0.01} {i * 0.01})"):
                    f = QgsFeature(roads.fields())
                    f.setGeometry(QgsGeometry.fromWkt(wkt))
                    f.setAttributes(["no", 30.0 if (i + j) % 2 else 80.0])
                    feats.append(f)
        roads.dataProvider().addFeatures(feats)
        roads.updateExtents()
        points = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", "stops", "memory")
        pts = []
        for n, wkt in enumerate(stops):
            f = QgsFeature(points.fields())
            f.setGeometry(QgsGeometry.fromWkt(wkt))
            f.setAttributes([f"s{n}"])
            pts.append(f)
        points.dataProvider().addFeatures(pts)
        QgsProject.instance().addMapLayer(roads)
        QgsProject.instance().addMapLayer(points)
        return roads, points

    def _matrices(self, stops, fastest=False, extra=None, one_way=False):
        from cartogen_ai.core.agent.tools import logistics_tools as lt
        roads, points = self._layers(stops)
        if one_way:
            roads.startEditing()
            for k, feature in enumerate(roads.getFeatures()):
                if k % 3 == 0:
                    roads.changeAttributeValue(feature.id(), 0, "yes")
            self.assertTrue(roads.commitChanges())
        geoms = [f.geometry() for f in points.getFeatures()]

        def build(shared_ok, trees=True):
            patches = [patch.object(lt, "single_tree_costs_available", return_value=trees)]
            if not shared_ok:
                patches.append(patch.object(lt, "_shared_stop_graph", side_effect=RuntimeError("off for the comparison")))
            for p in patches:
                p.start()
            try:
                return lt._build_network_distance_matrix(roads, geoms, extra or {}, source_crs=points.crs(), fastest=fastest, default_speed=50)
            finally:
                for p in patches:
                    p.stop()
        return build(True), build(False), build(False, trees=False)

    def _same(self, a, b, fastest):
        for row_a, row_b in zip(a, b, strict=True):
            for x, y in zip(row_a, row_b, strict=True):
                delta = max(1e-5, x * 0.001) if fastest else max(1.0, x * 0.001)
                self.assertAlmostEqual(x, y, delta=delta, msg=f"{row_a} vs {row_b}")

    def test_shortest_on_vertices_matches_per_origin_and_native(self):
        shared, per_origin, native = self._matrices(ON_VERTICES)
        self._same(shared, per_origin, False)
        self._same(shared, native, False)

    def test_shortest_between_vertices_matches_per_origin_and_native(self):
        shared, per_origin, native = self._matrices(MID_EDGE)
        self._same(shared, per_origin, False)
        self._same(shared, native, False)

    def test_fastest_with_a_speed_field_matches(self):
        shared, per_origin, native = self._matrices(MID_EDGE, fastest=True, extra={"SPEED_FIELD": "maxspeed"})
        self._same(shared, per_origin, True)
        self._same(shared, native, True)

    def test_one_way_streets_give_the_same_asymmetric_matrix(self):
        extra = {"DIRECTION_FIELD": "ow", "VALUE_FORWARD": "yes", "VALUE_BACKWARD": "-1", "VALUE_BOTH": "no", "DEFAULT_DIRECTION": 2}
        shared, per_origin, native = self._matrices(MID_EDGE, extra=extra, one_way=True)
        self._same(shared, per_origin, False)
        self._same(shared, native, False)
        self.assertTrue(any(abs(shared[i][j] - shared[j][i]) > 1.0 for i in range(len(shared)) for j in range(i)), "the network was meant to be one-way somewhere")


if __name__ == "__main__":
    unittest.main()
