# PLAN-084: Stop the hand tests failing for the same reasons (root causes) and audit main

Status: in progress

## Goal
Owner request 2026-12-16: fixing hand-test failures one row at a time takes long and gets nowhere. Find the causes behind the 2026-12-15 computer-use run (59 lines: 10 verified PASS, 28 claimed, 39 rows never reached) and remove them in groups; audit main and fix what can be fixed. No live or hand testing is asked of the owner: every fix is run headless (QGIS 4.2.2 in Docker) or in CI.

## Scope of this pull request (PR 1 of the thread)
Salvage of the parts of PR 815 that are not already on main and do not contradict it:
- the dock header can shrink (rows G7, G8, V2 and A2: Settings and Stop were off the right edge of the screen, so those rows could not run at all);
- every "You" bubble logs where its text came from (row B4: a "You" message nobody typed).
Left out on purpose: the task-grid wording, the 'radius' name and the GDACS period note of PR 815, because PRs 816 to 823 fixed the same rows differently (the GDACS note would contradict the days window of PR 820).

## Guard tests
Ledger entries `dock-header-shrinks-to-fit` and `chat-user-message-source-logged`.

## Status log
- 2026-12-16: PR 1 built. Both live test modules pass in real QGIS 4.2.2 (Docker, offscreen). NOT seen on a Windows desktop at a real screen size.
