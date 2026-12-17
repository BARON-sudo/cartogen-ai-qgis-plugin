# PLAN-093: A script sets every smoke row up; the tester only clicks and judges
Status: in progress

## Goal
The computer-use test (the Claude app with Haiku, or the autopilot with the Codex or Gemini CLI) runs unattended on Windows. For every row a script does all the file and project work (a short private folder for the row's test files, a saved project with the layers the hand sheet used to tell a tester to add, an empty chat, the settings the row needs reset, a list of the files the row made), and the tester only clicks inside the Cartogen AI plugin and judges what it sees. Requested by the owner on 2026-12-17 after the first Haiku run on the PC (9 of about 82 rows: 2 PASS, 6 PARTIAL, 1 FAIL, 1 SKIP) found that almost every PARTIAL was a step the screen tool blocks on purpose: typing a long path, a double-click in File Explorer, restarting QGIS, opening another program.

## Scope
In: `tools/row_setup.py` (the table of what is done per row, the rewrites of card steps, the QGIS half that builds the project, the page viewer window of row A1, the file report), `tools/row_driver.py` (picks the next row, writes its card to `C:\rc21test\CARD.md`, takes the result as one line in `C:\rc21test\RESULT.txt`, answers the autopilot's `SETUP_REQUEST.json`), the card text in `tools/smoke_cards.py` (a "DONE FOR YOU BY THE SCRIPT" list instead of the START FROM paragraph, `<SHORT>` paths), `tools/smoke_watch.py` (owns the driver), `tools/autopilot/runner.py` (asks the watcher to set each row up before the tester starts), `tools/build_computer_use.py` (new HAIKU_PROMPT.md, README, files shipped), `tools/supervisor.ps1` (40 QGIS restarts instead of 8), `tools/layout_check_script.py` (check L8 now says what the export answered).
Out: any change under `src/` (the plugin build is unchanged); a restart of the QGIS process in the middle of a row (rows B5, C11, E4 now close and reopen the project through Project > Close and Project > Open Recent, which tests the same chat restore but not a cold start); rows that need a browser, another program or a person (still PARTIAL or human rows).

## Acceptance
Offline (`tests/test_row_setup.py`, `tests/test_smoke_cards.py`, `tests/test_autopilot.py`): every table row is a real runnable card, every layer it loads is in the shipped files, the short row codes are unique, every rewrite matches the card it is written for, no runnable card tells the tester to use Save As, Add Layer, Explorer, the console to load a layer, or a path longer than 60 characters, the driver sets rows up in order and never clears the screen before the previous row's evidence is complete, the one-line result is recorded once, the autopilot's request is answered once.
CI-live (`tests/test_row_setup_live.py`, qgis-live-tests job): the project, the layers, the mesh CRS, the scratch layer, the profiles folder, the clean second setup and the settings reset work in real QGIS 4.2.2 without a GUI.
Windows (not claimed here): the PC thread rebuilds the package and runs the first rows to prove the cards before the owner is asked for anything.

## Guard tests
`tests/test_row_setup.py::TestTheCards::test_no_runnable_card_tells_the_tester_to_do_a_blocked_step`, `tests/test_row_setup.py::TestTheDriver::test_it_sets_the_first_row_up_and_waits_for_the_result_and_the_evidence_before_the_next`, `tests/test_row_setup_live.py::TestRowSetupInRealQgis::test_an_empty_project_with_layers_is_saved_and_the_files_are_in_the_short_folder`.

## Rollback
Revert this change: the package then builds with the old cards and the old prompt. The plugin zip is unchanged, so no release candidate depends on it.

## Status log
- 2026-12-17: written and tested offline (new tests plus the changed cards and prompt tests); the QGIS half is written without a local QGIS, CI's first run is its first execution. Not verified: anything on Windows, the page viewer window (needs a GUI session), `QgsProject.write` of a copy of smoke_start.qgz keeping its layers valid, the Claude app writing `C:\rc21test\RESULT.txt` with its file tool, and the cause of the A1 check L8 failure on the PC. L8 (publication export with a review sign-off) passes headless in CI (QGIS 4.2.2) and failed in the PC's GUI console with `accepted_with_review` false; no code path in `layout_export_checks.py` explains a difference, so the check now records the export's keys, error and problems, and the harness runs the layout script itself where it can. If the PC shows it again the reason is in `layout_check.json`.
