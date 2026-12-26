# PLAN-117: build the road graph once per delivery-route request

Status: in progress (branch `perf/one-road-graph-per-request`; not for 1.20, owner's condition 2026-12-26: off main and out of the 1.20 release)

## Goal
`optimize_delivery_route` built its stop-to-stop cost matrix from one shortest-path tree per origin (master list HU-3). Each tree rebuilt the whole road graph
(about 1 ms per road: 25 s for 39,000 roads, 125 s for 108,000, BUG-2026-09-25-2) and then walked every graph edge in Python to index it. A 20-stop route
therefore paid 19 full builds. Afterwards the matrix comes from ONE graph per request with every stop tied in, and one Dijkstra per origin on it.

## Change
- `_cost_director`: the director and cost strategy, split out of `_build_cost_tree` so both paths read directions and speeds the same way (no behaviour change).
- `_shared_stop_graph`: one `makeGraph` with all stops as tie points; each stop's graph vertex. Raises when a stop cannot be tied in.
- `_stop_tree_costs`: the `tree_costs` callable for `_matrix_from_trees`, reading each destination's cost at its own tied vertex (the native point-to-point
  placement). The leg from a stop to the road is not added, as before.
- `_build_network_distance_matrix` uses the shared graph and keeps the per-origin trees as the fallback when the shared build raises; the native per-pair
  fallback for an origin whose tree fails is unchanged.

Out: `travel_time_matrix` (its many destinations are why the single-tree path does not tie destinations in), `critical_link_tools`, service areas, and caching a
graph between requests (profiling report item 3, a separate change).

## Evidence
- Offline: `tests/test_delivery_matrix_shared_graph.py` (4 tests: one build per request, n - 1 or n searches, settings reach the build, fallback).
- Live (QGIS 3.34.4 on Linux in the cloud session, 2026-12-26; CI's QGIS 4.2.2 job not yet run): `tests/test_delivery_matrix_shared_graph_live.py` (4 tests:
  shared = per-origin = native for stops on and between road vertices, both strategies, one-way streets) and the existing `tests/test_delivery_matrix_live.py`
  (4 tests) pass. A 5 % error put into the cost read made all 4 new live tests fail.
- Timing, synthetic grid, 20 random stops, same machine: 45,300 roads 39.3 s to 1.4 s; 125,500 roads 117.2 s to 4.2 s (28x); largest matrix difference 0.000 m.
- Not checked: a real road network (the Jordan extract), Windows, the 1.20 hand-test rows.

## Status log
- 2026-12-26: written and tested as above; pushed to the branch on the owner's go-ahead. No PR. Waiting on the owner's review and a run on a real road network.
