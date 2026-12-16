# PLAN-085: Autopilot for the live hand test

Status: in progress

## Goal
Alaa (2026-12-16): run the live hand test end to end with no person involved after one grant of permissions. The driving agent is Claude Haiku 5.5 with computer use; the Codex and Gemini CLIs may stand in as the human tester. It must have authorised access to the test folder and the installed QGIS (Windows first), recover from failures (retries, a QGIS crash, off-screen dialogs, provider limits and outages, contamination by earlier rows), follow a troubleshooting playbook, and produce evidence that feeds the existing report and trust model. Builds on PLAN-074 (cards, watcher, analyzer) and the 2026-12-16 root-cause work (PRs 825 to 829); it does not redo them.

## Scope
In: `tools/autopilot/` (failure classes and decisions, resumable state, consent and path guard, QGIS control and window rules, contamination reset, harness tools, desktop executor, Haiku / CLI / scripted drivers, runner, report section), `tools/run_autopilot.py`, `docs/autopilot_playbook.json` and the generated `docs/AUTOPILOT_PLAYBOOK.md`, `docs/AUTOPILOT.md`, the shipping of all this in the computer-use package (`AUTOPILOT.bat`, `AUTOPILOT_SETUP.bat`).
Out: any change to the plugin itself; changes to the cards, watcher or analyzer logic (reused as they are, so PRs 825 to 829 stay independent); applying the CI-live trust policy to the ledger and report (separate follow-up); macOS and Linux desktops (QGIS control has a POSIX branch, the window rules are Win32 only).

## Acceptance
Offline (CI): `tests/test_autopilot.py`: every failure kind has a rule and a playbook entry and the generated doc is in step; the consent guard refuses outside paths, secrets and symlink escapes; QGIS commands for both platforms and the off-screen, crash and hung window rules; the Haiku loop uses `computer_toolset_20260801`, echoes `toolset_name`, skips the rest of a batch after a failed action, and turns API errors into failure kinds; the runner fails over on a usage limit, sleeps a short quota wait, parks and resumes on a long one, restarts QGIS after a crash and skips a row that keeps crashing, retries missing evidence once and never upgrades it, restores changed test files, resumes without redoing rows; the built package carries the autopilot and `selftest` runs from the unzipped layout.
By a real run (needs the PC and an API key, not claimed): `AUTOPILOT.bat selftest --ping`, a two-row trial, then the full run; the report's Autopilot section and trust column are the evidence.

## Guard tests
`tests/test_autopilot.py` (ledger entry `autopilot-live-hand-test`).

## Rollback
Delete `tools/autopilot/`, `tools/run_autopilot.py`, the two docs and the playbook JSON and revert the four lines in `tools/build_computer_use.py`; the package works as before (RUN_EVERYTHING.bat and a person or the Claude app).

## Status log
- 2026-12-16: written and tested offline with fakes (62 tests). Design choices: the harness, not the Claude app, executes screen actions, so the app's per-app prompts and terminal limits do not apply; the model never writes the results file; history is never edited (preserved-thinking safety) so a long row ends by step or time budget and is retried with a fresh session; screenshots are sent at most 1568 px on the long edge. Unverified: the real Anthropic call (the model's computer-toolset behaviour and image limits), pyautogui on the owner's display, the Win32 window enumeration, the Codex and Gemini command lines, a real QGIS crash and restart through this code. First real run: `docs/AUTOPILOT.md`, "First run on the PC".
