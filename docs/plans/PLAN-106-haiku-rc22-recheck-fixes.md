# PLAN-106: fix what the Haiku rc22 re-check run of 2026-12-20 showed

Status: in progress

## Goal
The run of `cartogen_ai_rc22_recheck_1.20.0` (build 5c39273, QGIS 4.2.3, Codex CLI then Claude CLI) ended with 1 PASS, 5 PARTIAL, 3 FAIL and 7 SKIP (E3 listed twice). The causes were read from the run's own files (RESULTS_GUI.csv, supervisor.log, watcher.log, the per-row plugin logs, observations.txt, REPORT.md).

## Scope
Harness / cards (this PR):
- E3 twice: the tester wrote E3's verdict twice nine seconds apart. `row_driver._ingest_short_result` only refused a second line for a row that was not the open one, so the open row's second line was appended.
- B4 FAIL, B2 prompt 7, L5 PARTIAL, L6 PARTIAL, C30 "unexplained You message": the plugin answers many requests first with a confirm panel ("Why this prompt ... Reply to send this" or a task card "Reply to confirm"), or a clarifying question. Only the C28 card said so. After "yes" the plugin posts its rewritten request as a second "You" bubble, which the tester read as contamination.
- C28 FAIL ("download ran before any Apply"): not a plugin defect. The hand row sets "Ask before downloads larger than" to 1 MB first; the computer-use card never did, and the Yemen ADM2 file is far below the 50 MB default, so no card was due. The script now sets 1 MB and puts the setting back.
- E6, L1-L4 SKIP "nothing changed for 20 minutes": the plugin was never asked (0 requests, no log line). The supervisor's timed screenshots for those rows show another program in front of QGIS, so the tester had stopped working; five rows then waited 20 minutes each (105 minutes). Nothing in the plugin can cause that. The supervisor now stops the run after two such rows in a row (`-GiveUpAfter`, default 2) and writes results\TESTER_GONE.txt.
- E3 SKIP and A2 step 7: outside services (Codex CLI usage limit, Antigravity quota); not plugin results.

Plugin (second PR): L6 "Which hazard specifically?" asked of "an interactive hazard dashboard"; C30 chose `yem_adminpoints.geojson` (358 points) when asked for boundaries; D5's reply did not name the temp folder. Not fixed here, needs a live model run: B2 prompts 1-2 (reply asked for a neighbourhood instead of fetching), B2 prompt 8 (cholera data, outside sources).

## Acceptance
Offline: `tests/test_row_setup.py` (duplicate line), `tests/test_stall_check.py` (give up after two), `tests/test_smoke_cards.py` (confirm-panel help on every runnable card including L1-L6, C28 setting), `tests/test_scenarios_package.py`.
Needs a Windows run of the rebuilt package: the `-GiveUpAfter` branch of supervisor.ps1 (parse-checked only), and C28 showing its Apply card.

## Guard tests
`tests/test_row_setup.py`, `tests/test_stall_check.py`, `tests/test_smoke_cards.py`, `tests/test_scenarios_package.py`.

## Rollback
Revert the pull request; `-GiveUpAfter 0` turns the stop-when-the-tester-is-gone rule off without a revert.

## Status log
- 2026-12-20: run diagnosed from the run's files in C:\test\rc22test; fixes and offline tests written. Nothing run on Windows yet.
