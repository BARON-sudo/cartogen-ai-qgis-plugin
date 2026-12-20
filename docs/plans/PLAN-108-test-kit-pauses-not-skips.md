# PLAN-108: the computer-use test kit pauses instead of skipping, checks the model first, and writes its own report

Status: in progress

## Goal
The rc22 re-check run of 2026-12-20 (`cartogen_ai_rc22_recheck_1.20.0`, Haiku in the Claude app, Codex CLI then Claude CLI) ended with 7 SKIPs, and none of them said anything about the plugin. After this plan the same kind of run gives a result for every row it reaches: a model that runs out of quota, or a tester waiting for the owner, pauses the open row instead of skipping it; the model connection is checked before row 1; the tester answers the plugin's confirm panels and clarifying questions; a path that a card's prompt gives may be typed; every result line the tester writes is kept; and REPORT.md appears without the tester running a .bat. PLAN-106 (PR 880) already fixed the confirm-panel help on the cards, the C28 setting, the duplicate E3 line and the stop after two idle rows; this plan covers what the run's own chat showed was still left (owner request on 2026-12-20: "fix the test package as you suggested").

## Scope
In (test kit only, `tools/` and its tests):
- `tools/run_pause.py` (new): `ROW | PAUSE | why` and `ROW | RESUME | what changed` lines in RESULT.txt, `results\PAUSED.json`, `results\PAUSES.csv`, a PAUSED banner on top of CARD.md.
- `tools/stall_check.py`: a stalled row with no request PAUSES the run instead of writing SKIP; the pause ends when the row's folder changes; a supervisor pause lasting `--give-up-minutes` writes TESTER_GONE.txt (replaces `--give-up-after`, which still wrote SKIPs); a tester's pause is never cut short; paused time does not count toward the row limit.
- `tools/row_driver.py`: RESULT.txt is read line by line (eight lines written at once were swallowed into the first row's observations), RESULT.txt.done is appended to (it was overwritten), PAUSE/RESUME lines, a verdict ends a pause, the last card no longer sends the tester to ANALYZE.bat.
- `tools/model_preflight.py` (new) and `tools/supervisor.ps1`: one tiny question through the plugin's own `check_connection` before QGIS starts (CLI connections; key connections are reported as not checked), exit with MODEL CHECK FAILED and the words on CARD.md; REPORT.md written as soon as every row has a result while QGIS stays open; a new RUN_EVERYTHING moves an old TESTER_GONE.txt and a supervisor pause aside.
- `tools/build_computer_use.py` prompt and README, `tools/smoke_cards.py` panel help, `tools/row_setup.py` card footer: panels and questions are answered with the answer that fits the row and listed in the result line; a path the card gives may be typed (E3); a model error is a PAUSE, never "SKIP for every remaining row"; stall 30 minutes, give up after 40 paused minutes.
Out: any plugin code and the rc22 build (the plugin findings of that run are PLAN-107); checking a key-based connection automatically (it would need the key from QGIS's credential store); how the Claude app itself handles permission prompts.

## Acceptance
Offline (every push): `tests/test_model_preflight.py`, `tests/test_stall_check.py`, `tests/test_row_setup.py` (multi-line file, .done kept, pause and resume, last card), `tests/test_scenarios_package.py::ScenarioPackageTests::test_the_kit_pauses_instead_of_skipping_checks_the_model_first_and_writes_the_report_itself`, `tests/test_smoke_cards.py`.
Needs a Windows run of a package rebuilt from this branch: (1) RUN_EVERYTHING prints MODEL CHECK OK (or FAILED with the CLI's words) before QGIS opens; (2) a PAUSE line puts PAUSED on top of CARD.md and no SKIP is written while it stands; (3) E3 prompt 2 is typed with its C:\rc21test path; (4) L5 and L6 get past their panel and question, and the result lines list the answers; (5) results\REPORT.md exists within about 2 minutes of the last result line with QGIS still open. The PowerShell changes were not run (no PowerShell in the cloud session); reading QGIS4.ini through QSettings and the real CLI call in model_preflight.py were not run either.

## Guard tests
tests/test_model_preflight.py::TestDecide::test_a_usage_limit_fails_and_says_to_wait_or_switch
tests/test_model_preflight.py::TestFiles::test_a_failure_exits_3_and_puts_its_words_on_top_of_the_card
tests/test_stall_check.py::TestStallCheck::test_an_idle_row_that_never_reached_the_plugin_pauses_the_run_instead_of_being_skipped
tests/test_stall_check.py::TestStallCheck::test_a_pause_the_tester_wrote_is_never_cut_short_and_its_time_does_not_count_against_the_row
tests/test_row_setup.py::TestTheDriver::test_several_lines_in_one_file_are_each_taken_and_none_is_swallowed
tests/test_row_setup.py::TestTheDriver::test_a_pause_line_keeps_the_row_open_shows_on_the_card_and_a_resume_takes_it_off
tests/test_scenarios_package.py::ScenarioPackageTests::test_the_kit_pauses_instead_of_skipping_checks_the_model_first_and_writes_the_report_itself

## Rollback
Revert the pull request. Without a revert: `-SkipModelCheck` on the supervisor line of RUN_EVERYTHING.bat turns the model check off, and `-GiveUpMinutes 0` stops the supervisor from ending a run it paused.

## Status log
- 2026-12-20: causes read from the run's claude.ai chat ("Cartogen AI rc22 smoke test") and PLAN-106; kit changes and offline tests written on branch claude/test-kit-no-setup-skips; offline kit tests and ruff pass. Nothing run on Windows yet.
- 2026-12-20: merged as PR #882. A self-audit of the rebuilt rerun package found gaps (A2 changing the connection, the report written before the last row's evidence, run and row limits too short); fixed in PLAN-109.
