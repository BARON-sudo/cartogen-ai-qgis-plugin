# PLAN-110: the three plugin findings of the rc22 main rerun that block 1.20.0

Status: in progress

## Goal
Fix the plugin bugs that the Windows rerun of 2026-12-21/22 (current main plugin f93efea with the PLAN-109 test kit, 13 rows) found and that fail the
1.20.0 release bar: a wrong-data answer presented as the asked-for data, a false claim in a reply, and a licence missing from a layer.

## Scope
Fixes, each with an offline regression test in `tests/test_rerun_1_20_blockers.py`:
- L1 and L5 request 4: "Show food insecurity (IPC phase 3 or worse) for Yemen by governorate from HAPI." matched task 9.20 "Estimate populations
  facing food insecurity" (score 0.38, confident), whose tools build an estimate from WorldPop. In L1 the model put WorldPop population counts on a
  layer named "Yemen - Food Insecurity". `task_matcher._is_weak_match` now drops the directive when the request names a published source (HAPI, the
  humanitarian API, IPC phases) whose tool (`fetch_hapi_data`) the best task does not use; the message then goes as typed and the router offers
  `fetch_hapi_data`. A request that names no source ("Estimate populations facing food insecurity in Sudan") still gets task 9.20.
- L6 request 3: the dashboard reply said the page loads OpenStreetMap tiles; the saved page has no tile layer (Chrome DevTools: 0 OpenStreetMap
  requests). Both dashboard tools returned a fixed `connectivity_note` naming "OpenStreetMap basemap tiles" whatever the basemap.
  `export_tools.dashboard_connectivity_note(basemap)` now names the tiles of the basemap the page was built with, and for basemap 'none' says it
  loads no tiles.
- C30 step 4: an OCHA COD-AB layer loaded by `fetch_hdx_admin_boundaries` had empty licence, rights and source fields in Layer Properties; only
  `load_hdx_resource` wrote them (rc21 fix, PR 848). The boundary fetch now keeps the dataset's HDX facts, and the main-thread phase writes the
  same metadata record and returns `licence` and `licence_recorded_on_layer`. `dataset_facts` and the metadata writer moved to a leaf module,
  `tools/hdx_layer_record.py`, because `hdx_resource_tool` already imports `humanitarian_tools` (no new import cycle); the old names stay as aliases.

## Not fixed here (card, test kit, outside services, or 1.21)
- The "2B" figure flagged as not from a tool in L1, L3 and L5: the plugin's own guard (`response_guard`) footnoted it. The same token in three
  unrelated replies suggests a false match on text, not an invented number; needs the reply text from the run's evidence before any change.
- E6 step 16: the model wrote a GeoPackage and a CSV instead of calling `export_hecras_geometry`; needs the tool record of that request.
- Card and kit: A2 provider pages, E3 not saved, L3 to L5 "file address" wording (local output paths versus the download address),
  `tools/reply_checks.py` missing Windows paths, C30 Jordan expectation (HDX's live list), A1 fonts line read from the screen.
- Outside services: B2 (Overpass timeouts and HTTP 502, HDX).
- 1.21: one-off Claude Code CLI stops in L3 and L4 (fine on retry), L3 layout footer overflow and full legend, blank tool names in the B4 log.

## Acceptance
Offline: `tests/test_rerun_1_20_blockers.py` and the existing suite. Needs a Windows run on a frozen build: L1 and L5 request 4 give a HAPI
IPC layer, L6's dashboard reply names no tiles the page does not load, and C30 step 4 shows the licence in Layer Properties.

## Guard tests
`tests/test_rerun_1_20_blockers.py`, `tests/test_hdx_resource_tool.py`, `tests/test_import_architecture.py`.

## Rollback
Revert the pull request; the three fixes are independent.

## Status log
- 2026-12-22: diagnosed from the run's REPORT.md and the code on main be5c64e; the task-matcher misroute reproduced offline. Fixes and offline
  tests written. Nothing run on Windows yet.
