# PLAN-109: the thirteen fixes from the self-audit of the rc22 rerun package

Status: done

## Goal
A self-audit of the rc22 rerun package (kit 4a9523b with the plugin of the rc22 re-check build 5c39273, 2026-12-20) found 23 ways a row could still end badly for a reason that is not the plugin. After this plan the kit has a recovery for all but one of them (the Claude app refusing an action, which only the app can change). Owner decision on 2026-12-20: "make all 13 fixes in one PR". The audit is the Claude Doc "Cartogen AI rc22 rerun package: self-audit".

## Scope
In (test kit only):
- F1 `row_setup.py`: the connection in use (provider, CLI tick, CLI models and paths) is saved before A2 and written back after it.
- F2 `supervisor.ps1`: the first REPORT.md waits until the last row is closed (its evidence taken), at most 2 minutes.
- F3 `supervisor.ps1`, `build_computer_use.py`: the run limit is 600 minutes and time paused does not count (capped at 8 hours).
- F4 `stall_check.py`: a row's limit is 50 minutes or 8 minutes per numbered prompt of its card, whichever is longer.
- F5 `model_preflight.py`, `supervisor.ps1`: 240 seconds per answer, one retry for a slow or odd answer, and the printed MODEL CHECK FAILED marker stops the run even if the exit code is lost.
- F6 `prepare_run.py`: before a package's first row, RESULT.txt, its set-aside copies and CARD.md left in the short folder by an older package are moved into old_<time>.
- F7 `row_driver.py`: PAUSED, WAIT, WAITING and HOLD (and RESUMED, CONTINUE) are understood, and a pause goes on the open row.
- F8 `run_pause.py`, `row_driver.py`: a row set up again during its pause says on CARD.md to start from step 1.
- F9 `smoke_cards.py`: B4's card no longer calls the plugin's rewritten request contamination.
- F10 `stall_check.py`: the run pauses by itself when the Final reply of a plugin request of the open row shows a usage-limit or quota error; it resumes when the row moves.
- F11 `stall_check.py`: a stalled row with requests pauses too, and gets PARTIAL only when the run gives up on it.
- F12 `row_driver.py`: RESULT.txt is read only once it is 2 seconds old.
- F13 `build_computer_use.py`: a package with no program-checked rows ships no RUN_HEADLESS.bat, AUTOPILOT.bat or autopilot tools.
Out: plugin code and the rc22 build; the Claude app's own refusals and permission prompts.

## Acceptance
Offline: `tests/test_row_setup.py`, `tests/test_stall_check.py`, `tests/test_model_preflight.py`, `tests/test_smoke_cards.py::TestB4ContaminationRule`, `tests/test_scenarios_package.py::ScenarioPackageTests::test_the_audit_fixes_are_wired_into_the_supervisor_and_the_package`.
Needs a Windows run of a package rebuilt from this change: A2 ends with the same connection in use as before it; REPORT.md shows the last row VERIFIED (not UNSUPPORTED) while QGIS is still open; E6 is not cut before 128 minutes; a pause does not end the run at 600 minutes; the PowerShell changes (none were run here).

## Guard tests
tests/test_row_setup.py::TestTheDriver::test_the_connection_saved_before_a2_is_written_back_after_it
tests/test_row_setup.py::TestTheDriver::test_a_pause_goes_on_the_open_row_and_other_words_for_it_are_understood
tests/test_row_setup.py::TestTheDriver::test_a_row_set_up_again_during_its_pause_says_to_start_from_the_first_step
tests/test_row_setup.py::TestTheDriver::test_a_result_file_younger_than_two_seconds_waits_for_the_next_look
tests/test_row_setup.py::TestTheDriver::test_a_first_run_moves_an_older_packages_result_and_card_files_aside_and_a_rerun_does_not
tests/test_stall_check.py::TestStallCheck::test_a_row_with_many_prompts_gets_eight_minutes_each_before_its_limit
tests/test_stall_check.py::TestStallCheck::test_a_usage_limit_in_the_plugins_record_pauses_the_run_once_and_waits_for_the_row_to_move
tests/test_stall_check.py::TestStallCheck::test_an_idle_row_that_sent_requests_pauses_too_and_gets_partial_only_when_the_run_gives_up
tests/test_model_preflight.py::TestRetry::test_a_slow_or_odd_answer_is_tried_once_more_but_a_usage_limit_is_not
tests/test_smoke_cards.py::TestB4ContaminationRule::test_b4_no_longer_calls_the_plugins_rewritten_request_contamination
tests/test_scenarios_package.py::ScenarioPackageTests::test_the_audit_fixes_are_wired_into_the_supervisor_and_the_package

## Rollback
Revert the pull request. Without a revert: `-MinutesPerPrompt 0` and `-MaxMinutes 300` on the supervisor line of RUN_EVERYTHING.bat restore the old limits.

## Status log
- 2026-12-20: the 13 fixes and their offline tests written on branch claude/test-kit-audit-fixes; offline kit tests and ruff pass. Nothing run on Windows yet. F10 reads the plugin's summary.md; whether the plugin writes one for a request that ends in a model error has not been seen.
- 2026-12-22: merged as PR 883 (be5c64e) at 02:47 UTC. The rerun package built from it ran on Windows on 2026-12-21/22 (13 rows, no row skipped for a kit reason); its plugin findings are PLAN-110.
