# PLAN-105: fix what the Haiku L1-L6 run of 2026-12-20 showed

Status: in progress

## Goal
The first run of the L1-L6 Haiku package (PLAN-104, Windows, QGIS 4.2.3, Codex CLI connection) finished two rows as PARTIAL and skipped three. The causes were found in the run's own files (RESULTS_GUI.csv, supervisor.log, watcher.log, the plugin's per-request evidence). Afterwards: a displaced-people or food-insecurity request joins its figures to the boundaries in all five countries; a join that matches nothing is an error, not a success; the HOT load reply carries the OpenStreetMap credit; the density request's reply gives figures per area; a boundary layer exports to CSV; and the package cannot cut off a row that is still working or give a result line to the wrong row, and judges these replies by program instead of leaving them to the tester.

## Scope
In (plugin):
- `fetch_hapi_data`: the OCHA COD-AB boundary files carry a new-style code in `adm1_pcode` (IRQ.001) and HAPI's code in `adm1_srcid` (IQG01). The tool searches the layer's other text fields when the named one does not match, then falls back to a name join, and reports which it used. Real files of Iraq, Yemen, Lebanon, Syria and Ukraine were read to confirm this.
- `join_by_attribute`: a join that matches nothing is refused with the values compared; a partial join says how many matched.
- `export_to_csv`: the formula-injection pass no longer fails on a polygon's WKT cell.
- Reply guard: the ODbL credit of an OpenStreetMap load is appended when the reply omits it.
- Follow-up turn after a confirmed step: asks for the style and the figures.
In (package and tools): `tools/stall_check.py` (activity-based stall, separate row limit, PARTIAL when requests ran), result lines name their row and a leftover line is never given to the open row, `tools/reply_checks.py` and a REPORT.md section, limits 40 min per row (tester), 50 min (supervisor), 300 min in all.
Out: the L5 crash in `apply_categorized_style` (PR 878, thread "Fix QGIS crash in categorized styling"); any change to which model the plugin uses.

## Findings behind the scope (from the run's files)
- L1-L3 "SKIP stalled": the supervisor wrote SKIP exactly 40 minutes after a row opened. L1's plugin was still answering its fifth prompt (last request ended one minute earlier). The timer measured "no result line", not activity. In the first attempt L1 really did go idle after prompt 3. The owner then asked the tester to start over from L1 (visible in the run's screenshots), which moved RESULTS_GUI.csv aside (RESULTS_GUI.before_restart.csv, holding an L2 PARTIAL) and re-ran L1-L3 from nothing; that part is not a defect.
- L4 IDP join: `fetch_hapi_data` was given `adm1_pcode`, found none of HAPI's codes in it, added a table (`joined_to: null`); the model then joined on `adm1_pcode` twice (zero matches, both reported success), then on names. Yemen's L1 row had the same table-with-no-map result.
- Density (L4): the turn ended on a confirmation card; the follow-up turn said "already updated, do not repeat" and neither styled the map nor gave the counts.
- HOT credit: the tool returns `osm_attribution`; the reply said "HOT / OpenStreetMap via HDX" and never "OpenStreetMap contributors". The tester wrote "not checked" in every row.
- L5 line: recorded under L5. QGIS crashed with the verdict already in RESULT.txt; the restarted QGIS set L5 up again and took the line 2 seconds later (hence "3.0 seconds"). It matched only because L5 was the first unfinished row.
- L5 CSV: `export_to_csv` of the boundary layer failed with "field larger than field limit (131072)".

## Acceptance
Offline (every push): `tests/test_hapi_tools.py::TestBoundaryMatching`, `tests/test_new_tools.py` join tests, `tests/test_export_csv_helpers.py`, `tests/test_response_guard.py::TestOsmCredit`, `tests/test_continue_after_confirm.py`, `tests/test_stall_check.py`, `tests/test_reply_checks.py`, `tests/test_row_setup.py` (result-line tests), `tests/test_scenarios_package.py`.
CI-live (QGIS 4.2.2 image): `tests/test_hapi_tools_live.py` (srcid join, name join, ambiguous names).
`tools/reply_checks.py` run on the real run's evidence reproduced the HOT-credit, density and HAPI-join failures (done 2026-12-20).
Needs a Windows run of the rebuilt package: the PowerShell call to `stall_check.py`; whether the model now styles and summarises after a confirmed step.

## Guard tests
tests/test_hapi_tools.py::TestBoundaryMatching::test_the_field_holding_the_most_codes_wins_and_a_listed_first_field_wins_a_tie
tests/test_new_tools.py::TestNewTools::test_a_join_that_matches_nothing_is_refused_with_the_values_compared
tests/test_export_csv_helpers.py::TestCsvHelpers::test_sanitizer_reads_a_cell_over_the_default_csv_limit
tests/test_response_guard.py::TestOsmCredit::test_a_reply_without_the_wording_gets_the_credit_appended
tests/test_stall_check.py::TestStallCheck::test_an_active_row_is_left_alone_however_long_it_runs_under_the_row_limit
tests/test_reply_checks.py::TestReplyChecks::test_the_hot_reply_without_the_contributors_wording_fails_and_with_it_passes

## Rollback
Revert the pull request. The plugin changes are independent of each other; the package limits are flags in `RUN_EVERYTHING.bat`.

## Status log
- 2026-12-20: run diagnosed from C:\rc21test and the package's results folder; fixes and tests written; package rebuilt from this branch. Nothing run on Windows yet.
