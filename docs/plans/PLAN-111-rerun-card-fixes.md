# PLAN-111: card and check fixes from the rc22 main rerun, before the four-row recheck

Status: in progress

## Goal
Stop the next Windows run of L1, L5, L6 and C30 (after PLAN-110) from being marked down by the test cards or the program reply check
rather than by the plugin. Test kit and cards only; no plugin code.

## Scope
- `tools/reply_checks.py` HOT credit check: it reads the reply together with its follow-up turns (as the density check already does), so an
  address shown after a confirmed step is seen (rc22 main rerun, L3: the tester saw addresses the check called absent). It now flags only a
  DOWNLOAD address (HOT S3 store, HOT export site, an HDX resource page, any web link to a data file). A path to the saved file on the PC,
  plain or as file:///, is allowed: the plugin may name where it saved the file, and L3 to L5 were marked down for that.
- `docs/CRISIS_SCENARIOS.json` L1 to L5 expectation: "does not show the file address" becomes "does not show the download address of the HOT
  or HDX file (a path to the saved file on this computer is fine)".
- `docs/FULL_SMOKE_ROWS.json` C30 step 0: the Jordan expectation follows what HDX marks as official on the day (none on 2026-12-04; the rerun
  reply listed a Jordan COD-AB dataset). Judged by the plugin evidence of the request, not by the card alone.

## Acceptance
Offline: `tests/test_reply_checks.py` (a local path passes, a download address in a follow-up turn fails) and the card drift guard.
On Windows: the four-row recheck reports the HOT credit check from all turns.

## Guard tests
`tests/test_reply_checks.py`, `tests/test_smoke_card_drift.py`.

## Rollback
Revert the pull request.

## Status log
- 2026-12-22: written from the rerun REPORT.md (Dec 21-22). Whether HDX now marks a Jordan COD-AB dataset official was not checked: HDX
  cannot be reached from the cloud session; the C30 evidence of the rerun shows it.
