"""Profiling report 2026-12-20: the delivery-route matrix built the whole road graph once per ORIGIN (n - 1 builds, about 1 ms per road each) and walked every
graph edge in Python each time. It now ties every stop into ONE graph per request (_shared_stop_graph) and runs one Dijkstra per origin on it; the per-origin
trees stay as the fallback when a stop cannot be tied in. Offline: the wiring, with fakes. That the costs equal the native and per-origin ones is checked live
(tests/test_delivery_matrix_shared_graph_live.py and tests/test_delivery_matrix_live.py, CI only)."""
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import logistics_tools as lt


def _geoms(n):
    out = []
    for i in range(n):
        g = MagicMock()
        g.asPoint.return_value = f"pt{i}"
        out.append(g)
    return out


class TestOneGraphPerRequest(unittest.TestCase):
    def _build(self, n, shared_fails=False, extra=None, fastest=False):
        builds, dijkstras, per_origin = [], [], []

        def shared(network, stop_xys, *args):
            builds.append((network, tuple(stop_xys), args))
            if shared_fails:
                raise RuntimeError("the stops could not all be tied into the road network")
            return "graph", list(range(100, 100 + n)), 1.0

        def stop_tree_costs(graph, vertices, to_output):
            def tree_costs(i, dests):
                dijkstras.append((graph, vertices[i]))
                return [float(abs(i - j)) for j in dests]
            return tree_costs

        def single(network, origin_xy, dest_xys, *args):
            per_origin.append(origin_xy)
            return [7.0 for _ in dest_xys]

        with patch.object(lt, "single_tree_costs_available", return_value=True), patch.object(lt, "_shared_stop_graph", shared), \
                patch.object(lt, "_stop_tree_costs", stop_tree_costs), patch.object(lt, "_single_tree_costs", single), \
                patch.object(lt, "_network_context", return_value=MagicMock()), \
                patch.object(lt, "_point_xy_in_network_crs", side_effect=lambda p, crs, net: f"xy:{p}"):
            matrix = lt._build_network_distance_matrix("net", _geoms(n), extra, source_crs="crs", fastest=fastest, default_speed=40)
        return matrix, builds, dijkstras, per_origin

    def test_the_road_graph_is_built_once_for_the_whole_stop_list(self):
        matrix, builds, dijkstras, per_origin = self._build(5)
        self.assertEqual(len(builds), 1)
        self.assertEqual(builds[0][1], tuple(f"xy:pt{i}" for i in range(5)))
        self.assertEqual(len(dijkstras), 4)              # two-way network: n - 1 searches, as before, but no graph build among them
        self.assertEqual(per_origin, [])
        self.assertEqual(matrix[0][4], 4.0)
        self.assertEqual(matrix[4][0], 4.0)

    def test_one_way_streets_still_get_a_search_from_every_stop(self):
        extra = {"DIRECTION_FIELD": "oneway", "VALUE_FORWARD": "yes", "VALUE_BACKWARD": "-1", "VALUE_BOTH": "no"}
        _matrix, builds, dijkstras, _per_origin = self._build(4, extra=extra)
        self.assertEqual(len(builds), 1)
        self.assertEqual(len(dijkstras), 4)

    def test_the_speed_and_direction_settings_reach_the_shared_graph(self):
        extra = {"SPEED_FIELD": "maxspeed", "DIRECTION_FIELD": "oneway", "VALUE_FORWARD": "yes", "VALUE_BACKWARD": "-1", "VALUE_BOTH": "no"}
        _matrix, builds, _dijkstras, _per_origin = self._build(3, extra=extra, fastest=True)
        strategy, default_speed, speed_field, direction_field, vf, vb, vboth, _ellipsoid = builds[0][2]
        self.assertEqual((strategy, default_speed, speed_field, direction_field, vf, vb, vboth), ("fastest", 40, "maxspeed", "oneway", "yes", "-1", "no"))

    def test_a_stop_that_cannot_be_tied_in_falls_back_to_the_per_origin_trees(self):
        matrix, builds, dijkstras, per_origin = self._build(4, shared_fails=True)
        self.assertEqual(len(builds), 1)
        self.assertEqual(dijkstras, [])
        self.assertEqual(len(per_origin), 3)
        self.assertEqual(matrix[0][1], 7.0)


if __name__ == "__main__":
    unittest.main()
