# PLAN-090: A long layout title fits its title bar

Status: in progress

## Goal
Found while rendering documentation screenshots headless (2026-12-17): the title "Yemen: mapped health facilities by governorate" on an A3 portrait layout wrapped to two 20 pt lines and the second line was cut by the 14 mm title bar. After this, a long title shrinks (never below 10 pt) until it sits inside the bar; a short title keeps 20 pt.

## Scope
In: `fit_title_text` and `title_point_size` in `layout_style.py`, run after the title is styled and again after a logo narrows it. Out: changing the bar height, truncating or rewording a title, titles longer than the 10 pt floor allows (they still wrap and may be cut; the layout check does not cover the title yet).

## Acceptance
Offline: `title_point_size` picks the largest fitting size and never goes below the floor. CI-live: the long title on A3 portrait needs no more height than the bar has; a short title stays at 20 pt. Not hand-tested.

## Guard tests
`tests/test_layout_title_fit.py::TestTitlePointSize::test_it_takes_the_largest_size_that_fits`, `tests/test_layout_title_fit_live.py::TestTitleFits::test_a_long_title_on_a3_portrait_fits_its_bar`, `tests/test_layout_title_fit_live.py::TestTitleFits::test_a_short_title_keeps_the_full_size` (ledger entry `layout-title-fits-bar`).

## Rollback
Revert the PR; the title returns to a fixed 20 pt.

## Status log
- 2026-12-17: reproduced headless (23.3 mm needed, 17.0 mm available), fixed, tests added. PR pending Alaa's yes to merge.
