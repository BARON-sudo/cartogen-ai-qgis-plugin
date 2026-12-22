# PLAN-112: findings of the rc23 four-row rerun (L1, L5, L6, C30)

Status: in progress

## Goal
Fix, at their cause, the six findings of the Windows rerun of rc23 (cc0ebf4) on 2026-12-22, as reviewed by a read-only session on the
owner's PC. All four rows came out PARTIAL. The PR 884 fixes held for routing (L1 and L5 used fetch_hapi_data) and for the dashboard note
(L6: no tiles, no tile claim); the HDX licence fix held only for load_hdx_resource.

## Scope
Each fix has an offline test in `tests/test_rc23_rerun_fixes.py`. Causes 2, 4, 5 and 6 were read from the run's own evidence (summary.md and
steps.jsonl of the four requests, copied from the PC into `cartogen-rerun/rc23-evidence/four_requests_evidence.md`).
- Finding 1, L1 and L5 boundary licence: PR 884 wrote the licence into the layer's QGIS metadata, but the layer's source record
  (`cartogen/sources`, read by layer_properties.json, the provenance sidecar and the report) kept the generic text "differs per dataset: see the
  HDX page of the dataset used", with no publisher or date. Cause: only `load_hdx_resource` passed a `source_record_override`.
  `add_hdx_admin_boundaries_layer_main_thread_phase` now passes the dataset's licence, publisher, data date and page. `licence_checked` stays
  false by design (the licence is HDX's listing).
- Finding 2, L1 A4 layout: the create_print_layout call had no output_path (the tool then builds without exporting, and the reply said so) and
  drew every ticked layer: health facilities, their density and the rainfall anomaly sat on a food-insecurity map, and the legend frame dropped
  one entry to fit. The model had no way to choose the map's layers. `create_print_layout` takes `layers` (the map draws only those, with
  `setKeepLayerSet`); a sitrep with `key_figures_from` defaults to that layer and `zoom_to_layer`. The legend, credits, sources and sensitivity
  follow the map's layers. Building without exporting when no output_path is given stays as designed.
- Finding 3, L1 join on adm1_srcid: not a plugin bug. The new OCHA COD-AB files put a new-style code in `adm1_pcode` and keep the code HAPI
  uses in `adm1_srcid` (PLAN-105 fallback). The L1 card now asks for an area-code join and explains `adm1_srcid`.
- Finding 4, C30 step 5: asked for a file not hosted by HDX, the model called `load_hdx_resource` with the dataset name only; with no resource
  named the tool loads the best HDX-hosted file, so yem_admin_boundaries.geojson was added before the reply said no such file exists.
  `load_hdx_resource` takes `elsewhere_only`: nothing is loaded, and the answer lists the files hosted outside HDX as links, or says none.
- Finding 5, L5 step 2 credit: the reply said "HOT/OpenStreetMap contributors via HDX ... ODbL 1.0". The credit guard only looked for the words
  "openstreetmap contributors", found them inside "HOT/OpenStreetMap contributors", and did not append the credit. It now counts the credit as
  given only when the contributors are named on their own and the ODbL is named.
- Finding 6, L6: the alert ("yellow") and the place ("34 km ESE of Erciş, Turkey") both came from the USGS result. The footnote named only "2B":
  the "%2B" (an encoded "+") in the reply's own zoom link to the layer "... M4.5+ ...". The same false "2B" was on L1, L3 and L5 in the run
  before (layers named "IPC 3+"). The claim check now takes link targets and addresses out before it looks for figures. Separately, an event
  with no PAGER alert now says "none" instead of an empty string.

## Not a plugin finding
The Claude desktop app restarted once during C30 (791 s pause in PAUSES.csv): the PC's environment.

## Acceptance
Offline: `tests/test_rc23_rerun_fixes.py`. On Windows: L1 and L5 layer_properties.json show the dataset licence and publisher; the L1 sitrep
map shows only the food-insecurity layer and the boundaries; C30 step 5 adds no layer; L5 step 2 carries the ODbL credit; no "2B" footnote.

## Guard tests
`tests/test_rc23_rerun_fixes.py`, `tests/test_rerun_1_20_blockers.py`, `tests/test_response_guard.py`, `tests/test_hdx_resource_tool.py`,
`tests/test_orchestrator_branches_forward_schema_arguments.py`.

## Rollback
Revert the pull request; the fixes are independent.

## Status log
- 2026-12-22: diagnosed from the PC review's findings and the code on main 0092747; three fixes written with offline tests. Findings 2, 4, 5
  and the place-name part of 6 wait for the evidence files named above.
- 2026-12-22 (later): the four requests' evidence arrived from the PC; causes of findings 2, 4, 5 and 6 read from it and fixed with tests.
