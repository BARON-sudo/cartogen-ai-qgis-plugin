# PLAN-088: CI-live evidence counts as verified for rows that check a tool

Status: in progress

## Goal
Alaa (2026-12-16): "yes for rows that check a tool, and no for rows about the model's choices or how a page looks." A row whose tool is proved by real-QGIS tests that CI runs on every change is reported as verified, so a hand run is no longer spent on it. Rows about which tool the model picks, what it says, or how a page or panel looks stay hand rows. This is the owner decision that CLAUDE.md asks for before a ledger entry counts as verified without a hand pass.

## Scope
In: `ci_tool_rows` in `docs/FULL_SMOKE_ROWS.json` (28 rows, each with the reason it is a tool row); `tools/build_full_smoke.py` (`ci_live_tests_for`, `ci_problems`, `ledger_ci_verified`, the rows carry `ci_live_tests`); the cards carry it; `tools/analyze_smoke_run.py` reports `CI-VERIFIED`; `build_full_smoke.ledger_ci_verified` lists the ledger entries this covers (the dashboard page reads a fixed set of columns, so it is not changed here).
Out: editing any ledger entry's `hand_verified` text (they still say what was seen by hand); the model-choice and page-look rows; rows that need the internet or compare with another program (C21 to C24); widget and dialog rows (C43, V2, F1, F4, W7).

## Acceptance
A listed row counts only if every ledger entry it covers has at least one `*_live.py` guard and it needs no internet (checked by `tests/test_ci_live_evidence.py`, and `tests/test_full_smoke_package.py` fails on a listed row that cannot be backed). A row the agent ran and marked PARTIAL, FAIL or SKIP stays CLAIMED: a failure someone saw outranks CI. An agent PASS without evidence on a tool row becomes CI-VERIFIED and says so.

## Guard tests
`tests/test_ci_live_evidence.py` (ledger entry `ci-live-counts-as-verified-for-tool-rows`).

## Rollback
Remove `ci_tool_rows` from the rows file; every row goes back to its old outcome (the code falls back when a card has no `ci_live_tests`).

## Status log
- 2026-12-16: decided by Alaa; implemented. The list of 28 rows is my reading of which rows check a tool; it is a list in a file, so the owner can add or remove a row without a code change. Not verified: that a CI-live test proves every sentence of its row (it proves the tool behaviour, which is what the decision asks for).
