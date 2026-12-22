# PLAN-112: findings of the rc23 four-row rerun (L1, L5, L6, C30)

Status: in progress

## Goal
Fix, at their cause, the six findings of the Windows rerun of rc23 (cc0ebf4) on 2026-12-22, as reviewed by a read-only session on the
owner's PC. All four rows came out PARTIAL. The PR 884 fixes held for routing (L1 and L5 used fetch_hapi_data) and for the dashboard note
(L6: no tiles, no tile claim); the HDX licence fix held only for load_hdx_resource.

## Scope
Fixed here, each with an offline test in `tests/test_rc23_rerun_fixes.py`:
- Finding 1, L1 and L5 boundary licence: PR 884 wrote the licence into the layer's QGIS metadata, but the layer's source record
  (`cartogen/sources`, which layer_properties.json, the provenance sidecar and the report read) kept the generic text for this tool,
  "differs per dataset: see the HDX page of the dataset used", with no publisher or date. Cause: only `load_hdx_resource` passed a
  `source_record_override`. `add_hdx_admin_boundaries_layer_main_thread_phase` now passes the dataset's licence, publisher, data date and
  page, with the same keys and wording as `load_hdx_resource`. `licence_checked` stays false by design (the licence is HDX's listing).
- Finding 3, L1 join on adm1_srcid: not a plugin bug. The new OCHA COD-AB files put a new-style code in `adm1_pcode` and keep the code HAPI
  uses in `adm1_srcid` (PLAN-105 fallback, checked against five countries), so the model's statement was right. The L1 card asked for a
  P-code join; it now asks for an area-code join and explains `adm1_srcid`.
- Finding 6, L6 alert level: USGS gives no PAGER alert for most M4.5 to M6 events, and the tool passed an empty string to the model, which
  filled it with an alert level of its own (the claim check flagged it). The event now carries `alert: "none"` (fits the layer's
  string(10) field). The place name near Ercis: the tool already passes USGS's own place text; whether the reply's wording went beyond it
  needs the reply text (see below).

## Needs the run's evidence before a change (cause not provable from the code alone)
- Finding 2, L1 A4 layout not exported, stray layers and a dropped legend entry: `create_print_layout` builds and exports in one call
  unless a confirm card stops it. Needs the request's `summary.md` and `steps.jsonl` under
  `results\outputs\L1-yemen-health-access\cartogen_evidence\<stamp of the A4 request>\`.
- Finding 4, C30 step 5 loaded yem_admin_boundaries.geojson: `load_hdx_resource` with no `resource` loads the best hosted file, so the
  model's arguments decide. Needs `steps.jsonl` of that request under `results\outputs\C30-hdx-resource\cartogen_evidence\`.
- Finding 5, L5 step 2 without the OSM credit: `apply_osm_credit_note` appends the credit to any reply of a turn whose tool result carried
  `osm_attribution`, so either the load ran in another turn (an Apply card) or the result had none. Needs `summary.md` and `steps.jsonl`
  of the step 2 request under `results\outputs\L5-lebanon-health-access\cartogen_evidence\`.
- Finding 6, place name: the L6 earthquake request's `summary.md` (its final reply and the claim-check footnote).

## Not a plugin finding
The Claude desktop app restarted once during C30 (791 s pause in PAUSES.csv): the PC's environment.

## Acceptance
Offline: `tests/test_rc23_rerun_fixes.py`. On Windows: L1 and L5 layer_properties.json show the dataset licence and publisher; L6 replies
give the alert as USGS gave it.

## Guard tests
`tests/test_rc23_rerun_fixes.py`, `tests/test_rerun_1_20_blockers.py`.

## Rollback
Revert the pull request; the fixes are independent.

## Status log
- 2026-12-22: diagnosed from the PC review's findings and the code on main 0092747; three fixes written with offline tests. Findings 2, 4, 5
  and the place-name part of 6 wait for the evidence files named above.
