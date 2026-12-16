# Why the hand tests keep failing, and what stops it (2026-12-16)

Source: the computer-use smoke run of 2026-12-15 (59 result lines: 10 verified PASS, 28 only claimed, 19 human rows, 39 rows never reached, 2 unsupported) plus the code and the earlier plans. Plan: `docs/plans/PLAN-084-hand-test-root-causes.md`.

## The finding in one paragraph
Reading the notes, most Partial and Fail rows were not plugin bugs. Running a row by hand (or by an agent) fails for five repeating reasons, and fixing rows one at a time never touches them. The plugin faults the run did find (A1, E3, D5, E6, E2, R1, D1, B2) were already fixed by PRs 816 to 823. Of the 39 rows never reached, 31 cover features that already have a test in real QGIS in CI; the run adds only a real model's tool choice and a human look.

## Causes and what removes each

| # | Cause (rows hit) | Fix | State |
|---|---|---|---|
| 1 | Cards drift from the screen, the data or the tools (A2, R1, W3, W9, W13, D3, E1, E4, B5, B6) | `tools/smoke_card_drift.py`: every quoted phrase, tool name, file and layer in a card is checked against the plugin source, tool list and fixtures; new drift fails CI. Cards for 12-15 were corrected in PR 824 | PR 827 |
| 2 | No evidence, so the row cannot be verified (V6, V7, V8, G6, G7: project never saved; the collector looked only beside a saved project) | Collector also reads the profile folder; every model card says save first | PR 826 |
| 3 | Shared starting state: rows contaminated each other, copies collided or could not be deleted (E4, D1, E3 duplicates, B5, B4) | `prepare_run` makes a private copy of the test files per row; cards point at it | PR 826 |
| 4 | The panel was wider than the screen: Settings and Stop unreachable (G7, G8, V2, A2) | Dock header shrinks (min width about 605 to 330 px); Settings menu entry (PR 824) | PR 825 |
| 5 | Outside services and quotas (Overpass 502, model usage limit, HDX link, NHD non-JSON: B2, B4, B5, G7) | Report groups non-passes by the cause their own note names; a FAIL is always also "to read". H25 already checks the hosts at start | PR 828 |
| 6 | The reply wording is the model's, so one run proves nothing (W1, W3, W5, E6 numbers, V4 ffmpeg text, V8 script) | Judge the tool record, not the reply: the plugin already appends a note when a tool failed and the reply does not say so (`_reconcile_final_text_with_tool_log`); a wording check needs several runs, not one | Rule, below |

## Rules from now on
1. **A row that can be run without a model is a program row** (`docs/AGENT_RUN_ROWS.json`, run in real QGIS in CI), never a hand row. 25 exist; every plugin fix from a smoke run gets one or a live test.
2. **A hand or agent row is only for what needs a real model or a human eye**: tool choice from plain words, wording, how a page looks.
3. **A reply-wording failure is not a plugin failure** unless the tool record is wrong. Do not fix wording one reply at a time; change the tool result or the prompt rule, then judge by pass rate over several runs.
4. **Before editing a card, run `python tools/smoke_card_drift.py`.** Before a run, read the "Why rows did not pass" section first.
5. **Each row runs on its own copy, in a saved project.** Both are now automatic.

## Not done, and why
- The 39 unreached rows: 31 are guarded by real-QGIS tests in CI. Whether CI-live evidence should count as "verified" in the ledger is a policy change (the working agreement says nothing closes without a hand-verified pass or an owner decision), so it was the owner's call. **Decided by Alaa, 2026-12-16: yes for rows that check a tool, no for rows about the model's choices or how a page looks.** Applying it to the ledger and the report is a follow-up change; until then those rows keep their current status.
- Rows that need a model (about 25 of them) cannot run headless here: no model key in the cloud session.
- Windows and the Claude app: everything above is checked on Linux QGIS 4.2.2 (Docker) and offline; the next computer-use run is the check.

## Code audit (main at 6621486)
- Offline suite: 8044 tests pass (1331 skipped without QGIS); `ruff` clean; ledger guard and master-list checks in step. Stricter ruff families (B, PLE, PLW, RUF, S, FURB) show only 84 style items, no defects.
- The swallowed-error log lines seen during tests (for example `_algorithm_definition NameError`) come from running without QGIS or from test stand-ins; none comes from a real path.
- The three suspected items of the 2026-12-10 audit are fixed (PRs 804 to 807).
- Found and fixed: the dock width problem and the missing source log (stalled in PR 815), and the evidence/copy/drift gaps above.
- Looked at, not concluded: rendering the layout check pages headless shows an empty map frame and "Scale unavailable" (no layers draw offscreen). I could not tell a renderer artifact from a defect, so I changed nothing; the scale-bar fix of PR 821 has its own live test.
- Open PR 815 can be closed once PR 825 merges. Merge order: 825 first; 826, 827, 828 are independent.
