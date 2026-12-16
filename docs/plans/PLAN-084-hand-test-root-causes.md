# PLAN-084: Stop the hand tests failing for the same reasons (root causes) and audit main

Status: in progress

## Goal
Owner request 2026-12-16: fixing hand-test failures one row at a time takes long and gets nowhere. Find the causes behind the 2026-12-15 computer-use run (59 result lines: 10 verified PASS, 28 claimed, 39 rows never reached) and remove them in groups; audit main and fix what can be fixed. No live or hand testing is asked of the owner: every fix is run headless (QGIS 4.2.2 in Docker) or in CI.

## Scope
This plan is carried by several small pull requests, each with its own guard tests:
- PR 825 (this one): the dock header can shrink (rows G7, G8, V2, A2: Settings and Stop were off the screen) and every "You" bubble logs where its text came from (row B4). Taken from the stalled PR 815. Left out on purpose: the task-grid wording, the 'radius' name and the GDACS period note of PR 815, because PRs 816 to 823 fixed the same rows differently (the GDACS note would contradict the days window of PR 820).
- Smoke package: evidence for an unsaved project, a private copy of the test files per row (PR 826).
- Smoke cards: a drift check against the plugin source, tools and fixtures (PR 827).
- Smoke report: rows grouped by the outside cause their note names (PR 828).
- The root-cause action list: `docs/HAND_TEST_ROOT_CAUSES_2026-12-16.md` (added by the last pull request of the thread).

## Acceptance
1. Offline suite, `ruff check`, `tools/ledger_guard.py` and `tools/master_list.py check` pass on each pull request.
2. Each QGIS-touching change has a test that ran in real QGIS 4.2.2 (the CI Docker image, offscreen).
3. By hand (owner): none asked. The next computer-use run is the check that fewer rows end Partial for the reasons listed in the action list.

## Guard tests
Ledger entries `dock-header-shrinks-to-fit`, `chat-user-message-source-logged`, `smoke-evidence-unsaved-project-and-private-files`, `smoke-card-drift-guard`, `smoke-report-likely-cause`.

## Rollback
Each pull request is independent and reverts alone. The smoke-package changes touch only `tools/` and tests; the dock change is one method pair in `dock_widget.py`.

## Status log
- 2026-12-16: PR 825 built. Both live test modules pass in real QGIS 4.2.2 (Docker, offscreen). NOT seen on a Windows desktop at a real screen size.
- 2026-12-16: PRs 826 (evidence for unsaved projects, private file copies), 827 (card drift guard) and 828 (report cause section) opened; action list written in docs/HAND_TEST_ROOT_CAUSES_2026-12-16.md. All CI-only for the Windows side.
