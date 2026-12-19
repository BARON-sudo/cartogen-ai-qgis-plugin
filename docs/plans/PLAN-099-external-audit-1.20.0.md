# PLAN-099: act on the external source and security audit of 1.20.0

Status: in progress

## Goal
An outside audit of `main` at 0b51e207 (1.20.0, 2026-12-18) listed seven findings. Each was checked against the code first; the real ones are fixed with a regression test, the rest are recorded with a reason in `docs/AUDIT_RESPONSE_2026-12-18.md`.

## Scope
In: release workflow gate and permissions; the URL importer's connection; raw diagnostics location and exception output; the wheel's package data; the imagery requirement and the gateway pin; an honest statement of what script isolation is.
Also in, after Alaa's "continue" (2026-12-19): cloud protection defaults to Warn only for a profile that never saved it; a setting to switch off model-written scripts (default on).
Out: splitting the oversized orchestrator, chat widget and export tools (another thread owns it); an OS-level sandbox for the script worker (cannot be built or verified without a real QGIS on Windows and macOS); pinning actions to commit SHAs (this session cannot read other repositories to resolve them).

## Acceptance
tests/test_release_gate.py, tests/test_net_pinning.py, tests/test_diagnostics_privacy.py, tests/test_wheel_resources.py, tests/test_requirements_split.py pass; each fails on the code before this change.

## Guard tests
The five files above.

## Rollback
Revert the pull request. The release workflow change needs a `release` environment in the repository settings to ask for approval; without reviewers set it runs without a pause.

## Status log
- 2026-12-18: findings verified against main, fixes written and unit-tested here. Not run here: the release workflow itself (needs a real dispatch), the pinned connection against a real QGIS session (CI live job runs the unchanged net tests).
