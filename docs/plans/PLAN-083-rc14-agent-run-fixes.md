# PLAN-083: Fixes from the rc14 Haiku computer-use run (2026-12-15)

Status: in progress

## Goal
The first agent run of the rc14 package on a Windows PC (build 3cf11f40; 25 of 25 program-checked rows passed, 10 of 88 agent rows verified, 39 never reached) reported plugin faults and test-package faults. Afterwards each reported item is either fixed with a test, or recorded here with the reason it was not (not reproduced, or evidence needed), so nothing is silently dropped. The evidence folder of that run was not available to this session; the items are taken from the report of the session that read it.

## Scope
In: the fourteen reported items below. Out: any change to a model's behaviour beyond what the tool's own wording can control; the 39 rows that were never reached (they need a new run); publishing or re-building a candidate.

| Item | Row | Disposition |
|---|---|---|
| 1 | D5 task grid: a 1 km request became a 4 km grid at once | **Fixed.** The refusal told the model "Use a larger cell_size_m: 4 km" and the model obeyed; both refusal builders now tell it to say so, offer the size and wait. Offline test; whether a model obeys is the hand check |
| 2 | G8, V2, G7 panel wider than the screen | **Fixed.** The header row set a 605 px minimum width (at 9 pt); below the width its labels need, the three buttons show icons only and the minimum falls to about 330 px. Live tests |
| 3 | D1 "GDACS alerts last week" returned a year range | **Fixed.** The tool has no period filter; the reply now says so and gives the dates the alerts cover (`period_note`). Offline tests |
| 4 | E2 method labelled jitter instead of radius | **Fixed.** 'radius' (and 'random', 'grid', 'admin') are accepted names; the reply carries `method_description` in words. Offline tests |
| 5 | B4 an unexplained "You" message asking for print_map, acted on by the model | **Partly done.** The plugin has several ways to put text in front of the model that the person did not type at that moment: a restored earlier conversation, a queued job, the automatic continuation after a confirmed step (it is sent without a bubble), and text staged from a starter, refinement card, chat link or chip. Which one it was cannot be told from the code. Every "You" bubble now logs its source (a label and a length, never the text), so the next run's log says. **Needs the B4 evidence folder** (observations.txt, the saved project, the log and the plugin's tool record) |
| 6 | A1 scale-bar labels run together; legends drop layers | **Not changed.** The labels depend on the Windows fonts and the layout check script's own pages; the Linux test image does not reproduce Windows text metrics. Needs the exported pages of that run |
| 7 | E3 Frame Test showed the whole DEM | **Not reproduced.** On the card's own files (smoke_dem and smoke_points) the framing rule picks the points' bounds with a 5 percent margin (points fill 27 percent of the project). Something differed in the live canvas; needs the project and the layout from that run |
| 8 | E6 step 15: design flood answered without asking where the curve number came from | **Not changed.** The reply labelled the value a user-stated assumption from an earlier turn; whether that is a Pass or a Fail is a product decision about carrying assumptions between turns, not a defect that can be fixed from the card |
| 9 | E6 and B2: figures with no tool behind them; B2 claimed 64 features after Overpass failed | **Not changed.** The response guard already labels figures "not from a tool result"; a stronger rule (refuse any count after a failed fetch) needs a design and the run's transcript |
| 10 | R1-H1 persona reverted to Urban Planning after Save and continue | **Not reproduced.** Replaying the card in QGIS (role Urban Planner, a persona chosen by hand, the role changed again, Save, reopen) kept the persona chosen by hand |
| 11 | W3 report lacks a "Data source:" line | **Not changed.** The report code lists the project's layers that carry a source record when none are named; the run's layer names are needed to see why none was found |
| 12 | B6 meshrasterize never run (turn guard at round 6) | **Not changed.** A budget decision (rounds per turn) rather than a defect |
| 13 | E1 two renames in one card, only one ran | **Not changed.** Needs the transcript: the rename gate asks for a card per layer |
| 14 | V4 reply added manual ffmpeg commands | **Not changed.** Model wording; needs the transcript |

## Acceptance
1. Offline: the related modules pass (`tests/test_task_grid_cell_size.py`, `tests/test_hazard_monitoring_tools.py`, `tests/test_obfuscate_sensitive_points.py`, `tests/test_reply_vocab.py`), plus the ledger guard, the smoke and round-3 guards, ruff and the master list.
2. CI-live: `tests/test_dock_header_responsive_live.py` and `tests/test_user_message_source_live.py` pass on QGIS 4.2.2 and 4.4.0.
3. Hand (a new agent or person run): D5 step 1 ends with the refusal shown and no grid made; the dock's Settings button stays on the screen at the narrowest width (row A2); D1 step 2 says the period was not applied; E2 asks for "the radius method" and gets it; B4's log shows the source of every "You" message.

## Guard tests
`tests/test_task_grid_cell_size.py::TestRefusalWaitsForThePerson`, `tests/test_dock_header_responsive_live.py`, `tests/test_hazard_monitoring_tools.py::TestGdacsPeriodNote`, `tests/test_obfuscate_sensitive_points.py::TestMethodNames`, `tests/test_reply_vocab.py::TestUserMessageSource`, `tests/test_user_message_source_live.py`. Ledger entries: `task-grid-refusal-asks-first`, `dock-header-shrinks-to-fit`, `gdacs-reply-says-it-cannot-filter-by-period`, `obfuscation-radius-is-jitter`, `chat-user-message-source-logged`.

## Rollback
Each fix is its own small change and can be reverted on its own: the grid wording (one constant), the dock header (one method pair), the GDACS note (one helper), the method aliases (one table), the source log (one line in `_add_message`).

## Status log
- 2026-12-15: written from the report of the session that read the run's results. Items 1 to 5 done on branch `claude/rc14-run-fixes`; item 5 is instrumentation only. Items 6 to 14 recorded above with the reason each was not changed. CI only; not hand-tested on Windows; the 39 rows never reached still need a run.
