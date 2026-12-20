# PLAN-104: a lean computer-use package for the six crisis scenarios (L1 to L6) with Haiku

Status: in progress

## Goal
The owner (2026-12-19) asked for a testing package for the six live scenarios that uses Haiku and QGIS through computer use. The rc21 package holds all 97 rows and an older, shorter set of L1 to L6 prompts. The earlier screen run got stuck in a loop, so the package must stop itself.

## Scope
In:
- `tools/build_computer_use.py --scenarios-only` writes `cartogen_ai_scenarios_haiku_<version>.zip`: only the six L cards, the same row setup, watcher and evidence as the full package, `RUN_CRISIS.bat` (the no-model run of the same scenarios), a Haiku prompt with hard limits (35 minutes a row, 4 hours in all, each prompt sent once, no action repeated more than twice, no repair of the model connection), and no autopilot or program-checked rows.
- `docs/CRISIS_SCENARIOS.json`: the chat prompts and the expected results of the cards now match `L1-L6_chat_prompts.md` (HOT export and density prompts added; HOT loading exists since PRs 853, 854 and 858).
- `tools/supervisor.ps1`: new `-MaxMinutes`, `-StallMinutes`, `-MaxStarts` (defaults keep the old behaviour). A row with no result for `StallMinutes` gets a SKIP line written by the supervisor (`evidence_error` = stalled). The scenario package starts it with 240, 40 and 8.
Out: any change to the plugin itself.

## Acceptance
`tests/test_scenarios_package.py` (offline): six rows, limits in the prompt, supervisor flags wired, no autopilot or program-checked rows shipped.
Not verified: the PowerShell changes and Haiku on a real screen (no Windows here).

## Guard tests
tests/test_scenarios_package.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-19: package built from main 64cc84e; offline tests pass; first PC run still ahead.
- 2026-12-20: first Haiku run on Windows (L4 and L5 PARTIAL, L1-L3 SKIP by the stall timer, L6 not run); what it showed and the fixes are in PLAN-105.
