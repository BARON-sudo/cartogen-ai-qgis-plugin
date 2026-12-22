# PLAN-113: findings of the rc24 four-row rerun (L1, L5, L6, C30)

Status: in progress

## Goal
Fix, at their cause, the seven findings of the Windows rerun of rc24 (11bfd7c) on 2026-12-23, read from the run's own evidence on the owner's PC
by a read-only session. All four rows came out PARTIAL and none was program-checked. Four rc23 fixes held: the HDX licence on
fetch_hdx_admin_boundaries (licence_recorded_on_layer true for YEM and LBN ADM1), the L1 legend (legend_check fits), the L1 join on
adm1_srcid (22 of 22) and the L6 USGS alert and place.

## Scope
Every fix has an offline test in `tests/test_rc24_rerun_fixes.py`.

Plugin:
- 1. L1 density (requests t10 to t12): the person confirmed `calculate_area` ("features updated: 22"); in each of the next two turns the model
  called it again, each call returned PREVIEW_REQUIRED, and no density figure reached the reply (reply check FAIL). Cause: a call that would
  change nothing still asked for confirmation. `calculate_area` and `calculate_length` now check the field first: when it already holds
  every feature's measure they answer `already_done` with no confirmation and tell the model to read the values.
- 2. C30 (t3, t4): the "boundaries" layer was 358 POINTS (admin levels 0 to 2): the COD-AB zip holds one polygon file per level, a lines
  file and a points file, and the zip-member choice put points first (right for HOT exports, wrong here). In an admin-boundary archive the
  polygon files now come first (admin 1, then 2, 0, deeper) and points and lines last; the reply says which file was opened and lists the
  others; `load_hdx_resource` takes `file_in_archive` and `add_layer_from_path`'s `sublayer` names a file inside a zip. Separately,
  `run_allowlisted_processing_algorithm` added every output, so native:extractbyattribute left an unused "..._fail_output" layer (23
  features). A reject output (FAIL_OUTPUT, NON_MATCHING, UNJOINABLE, UNMATCHED) the caller did not name is no longer added; its count is
  reported in `left_out_outputs`.
- 3. L1 sitrep layout (resumed t1): footer_check needed 22.85 mm in a 17.5 mm box. In an A4 landscape report the text panel ended 2 mm over
  the footer, so the footer could not grow upward, and the footer repeated the two long sources the panel already lists. The landscape
  report panel is 94 mm (was 98; it is fitted to its real box) and a report with its own SOURCES section no longer repeats them in the
  footer. The reply's "per your no-export preference" came from prompt rule 29 (the plugin's own rule); rule 29 and the export note now say
  never to present it as the user's preference.
- 4. L6 (t9): the Turkey GDACS alert had "name": "". GDACS sends `eventname` as an empty string for earthquakes and the parser only fell
  back when the key was missing. The name now falls back to `name`, then `description`.

Kit:
- 5. "Program-checked rows: none run": no headless row covers these cards, and the report did not read the crisis program's verdicts
  (results/crisis/RESULTS.csv) that RUN_EVERYTHING had just written for CS1 to CS6, the program check of L1 to L6. They are now listed as
  program-checked rows covering L<n>. C30 and L6 get reply checks of their own (licence kept and no address; nothing loaded from another
  site; every GDACS alert named). The L5 density check had passed on a "Property | Detail" table with no per-area figure; a table now counts
  only when its header is about counts or density.
- 6. C30 step 5 asked for a file of cod-ab-yem not hosted by HDX; every file of it is on HDX, so the refusal could not be tested. The step now
  asks the model to search for a Yemen dataset with such a file (the search marks each file hdx_hosted) and judges by the plugin's records.
- 7. L6: step 2 asked about four countries, step 3 said "that area" and the model used the whole box (with Turkey), so the tester saw a count
  mismatch. Step 3 names the box and the card says the two areas differ. L1 to L5: the credit is judged on the reply to the load (step 2),
  and "no data" is checked only when a governorate has no figure (L5's PARTIAL note asked for both).

## Not a plugin finding
The Codex CLI usage limit paused L1 for 96 s (PAUSES); the supervisor log shows RUN_EVERYTHING started twice at 00:41 and 00:42.
L5's density reply ran out of tool calls after 17 find_tools calls: a cost item for 1.21, not one of these seven.

## Acceptance
Offline: `tests/test_rc24_rerun_fixes.py`. On Windows: L1 density gives figures per area after one confirmation; the L1 sitrep footer fits;
C30's boundary layer is polygons and no _fail_output layer appears; the L6 GDACS alert has a place; REPORT.md lists CS1, CS5 and CS6 as
program-checked rows.

## Guard tests
`tests/test_rc24_rerun_fixes.py`, `tests/test_reply_checks.py`, `tests/test_zip_geodata_member.py`, `tests/test_hdx_resource_tool.py`,
`tests/test_new_tools.py`, `tests/test_slot_defaults_need.py`.

## Rollback
Revert the pull request; the fixes are independent.

## Status log
- 2026-12-23: causes read from the run's evidence (summary.md and steps.jsonl of every request, REPORT.md, watcher and supervisor logs);
  all seven fixed with offline tests; not yet run on Windows.
