# PLAN-098: Full code-level audit, first round of fixes (2026-12-18)

Status: in progress

## Goal
Find and fix code defects and deviations from QGIS plugin and Python practice across `src/`, `plugin_main.py` and `metadata.txt`, not only behaviour seen in scenario runs. The written findings are in `/mnt/project-files/reports/CODE_AUDIT_2026-12-18.md` (project files). This plan covers the first round of fixes.

## Scope
In: tracebacks printed to stderr now reach the QGIS Log Messages panel as class and innermost frames only; expression strings built from a field name quote it (`core/expression_quote.py`); 33 log field names that call sites passed and the logger dropped are now allowed (and a test fails for the next one); the plain-screenshot fallback of `inspect_canvas_visually` deletes its temp PNG; eight functions and one constant with no caller are removed.
Out: translating UI strings (`tr()`), replacing `QVariant.<Type>` with `QMetaType.Type`, narrowing the broad exception handlers that guard tool boundaries. Each is listed in the report with the reason it was not done in this round.

## Acceptance
Offline: `tests/test_log_exception_frames.py`, `tests/test_expression_quote.py`, `tests/test_canvas_fallback_tempfile.py`, and the full suite, ruff and the ledger guard unchanged. CI-live: the `qgis-live-tests` job still passes (the atlas filename and heatmap weight expressions are built through the new helper).

## Guard tests
tests/test_log_exception_frames.py, tests/test_expression_quote.py, tests/test_canvas_fallback_tempfile.py, tests/test_log_event_fields.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-18: first round written (PR #866); offline suite 8338 tests pass, ruff clean. CI on the pull request: Linux 3.10 and 3.11, Windows, both live QGIS jobs (4.2.2 and 4.4.0), CodeQL and secret scan all passed. Not hand-run in a desktop QGIS.
