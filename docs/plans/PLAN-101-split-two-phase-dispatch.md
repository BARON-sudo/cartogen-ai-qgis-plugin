# PLAN-101: split the two-phase tool dispatch into one handler per tool

Status: in progress

## Goal
`CartogenAi._run_two_phase_tool` was 354 lines with a `# noqa: C901`: 26 tool names behind `if name == ...` branches, so no branch could be read, patched or tested without the others. The guard test for dropped arguments parsed its source text, which could not tell a forwarded argument from one that was read and thrown away. Found by the 2026-12-18 code audit.

## Scope
In: the handlers move unchanged in behaviour to `core/agent/two_phase_tools.py` (one function per tool, a `HANDLERS` table, `run()`); the orchestrator method keeps argument parsing, schema filtering and path repair, then calls `two_phase_tools.run`. The two helper methods that only served it (`_execute_two_phase_with_cleanup`, `_execute_load_hdx_resource`) and the second-surface helper move with it, and temp-file removal uses one `_remove_quietly`. `tests/test_orchestrator_branches_forward_schema_arguments.py` now runs every handler with a marker in every schema property and requires the marker to reach a tool function.
Out: the other oversized functions listed in the audit report (dashboard HTML builder, settings dialog, print layout, stylesheet) and the long tool files, which are left with their reasons in the report.

## Acceptance
Offline: the rewritten guard test (including a mutation check that a handler dropping `country` fails it); the existing `test_confirm_and_fetch_gates`, `test_large_download_apply_card`, `test_orchestrator_passes_all_arguments`, `test_add_layer_sublayer_through_orchestrator` and the live egress and tool tests in CI.

## Guard tests
tests/test_orchestrator_branches_forward_schema_arguments.py, tests/test_orchestrator_passes_all_arguments.py, tests/test_add_layer_sublayer_through_orchestrator.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-19: handlers moved, guard test rewritten; CI result recorded on the pull request.
