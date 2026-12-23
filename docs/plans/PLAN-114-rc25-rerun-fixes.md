# PLAN-114: findings of the rc25 four-row rerun (L1, L5, L6, C30)

Status: in progress

## Goal
Fix, at their cause, the six findings of the Windows rerun of rc25 (93f7e9a) on 2026-12-23, read from the run's own evidence on the owner's
PC by a read-only session. Six of the seven PLAN-113 fixes held: the C30 boundary layer was polygons and the note named the zip member, no
_fail_output layer appeared (NON_MATCHING was left out with its count), the L1 footer fitted (22.85 mm in a 22.85 mm box), no reply called
rule 29 the user's preference, the Turkey GDACS alert was named, and the crisis program's verdicts were listed (CS1, CS5, CS6 PASS). The
calculate_area fix was not exercised: no request called calculate_area.

## Scope
Every fix has an offline test in `tests/test_rc25_rerun_fixes.py`.

Plugin:
- 1. L6 dashboard (t3): `generate_html_dashboard` with no path named the file after the 150-character title. Inside the package folder the
  path was 286 characters, Windows refused it ("No such file or directory"), and the model then retried in a temporary folder it had made
  up. A default name is now cut on a word so the whole path stays under 240 characters (`_paths.fit_file_stem`), for the dashboard and the
  workflow report, and a failed write says whether the path is too long or the folder is missing and tells the model not to invent a folder.
- 2. L6: the model asked where to save; the answer `C:\rc21test\L6` was refused as a stray fragment twice. The drive colon matched the
  key: value shape, and the question was more than 400 characters back because the plugin's own tool-error note followed the reply. A path
  (drive, UNC, home or relative) is never a fragment, and the question is judged on the reply without that note (`TOOL_ERROR_NOTE_MARK`).

Kit:
- 3. C30 reply check "HDX licence kept, no address" failed the UNOSAT link in the step 5 reply, which the card asks for. A link the plugin
  listed in `hosted_elsewhere` is no longer counted; any other download address still fails. The owner had amended C30 to PASS for this.
- 4. request_costs.md listed each of 23 requests twice: the package keeps the evidence in results/outputs and results/evidence. One folder
  name with the same steps counts once.
- 5. L1 was put under "contaminated" because its note said "looped and added duplicate density layers". "duplicate" now counts only beside
  a click, an earlier row or the setup (row E3 of 2026-12-15 still does); a loop inside the row is its own cause, "model loop".
- 6. C30 step 3 expected admin 1; with no level named the plugin's slot default is admin 2 (task 1.04/1.20), which the run loaded. The card
  accepts admin 1 or admin 2 and asks that the reply says which level and file it opened; pass_if allows the step 5 link.

## For 1.21 (not in this plan)
L1 density took 44 tool calls and 659,144 input tokens and left intermediate layers; L5 density ran through execute_pyqgis_script (a
temporary layer with no lineage). The Antigravity CLI quota paused L5 for 3 minutes.

## Acceptance
Offline: `tests/test_rc25_rerun_fixes.py`. On Windows: L6 saves the dashboard on its default path in the package folder; a folder typed as
the answer to "which folder?" is accepted; REPORT.md passes C30's address check for a step 5 link; request_costs.md has one row per request.

## Guard tests
`tests/test_rc25_rerun_fixes.py`, `tests/test_stray_fragment_gate.py`, `tests/test_export_csv_helpers.py`, `tests/test_request_costs.py`,
`tests/test_reply_checks.py`, `tests/test_smoke_cards.py`, `tests/test_smoke_card_drift.py`.

## Rollback
Revert the pull request; the fixes are independent.

## Status log
- 2026-12-23: causes read from the run's evidence; all six fixed with offline tests; not yet run on Windows.
