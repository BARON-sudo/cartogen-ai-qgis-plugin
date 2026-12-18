# PLAN-095: report page footer no longer runs off the page (rc21 row C20)

Status: in progress

## Goal
The rc21 PC run marked C20 FAIL: "change report footer clipped". Reproduced in a headless QGIS 4.2.3 (cloud): an A4 landscape field or change report gave the footer 13 mm for five lines that QGIS draws about 17 mm tall, so the last disclaimer line was cut at the bottom of the page.

## Scope
In: `layout_tools._page_geometry` (landscape report text panel 104 to 98 mm, so the footer can grow upward) and `layout_style.footer_needed_mm` (measure times FOOTER_RENDER_FACTOR 1.12, the renderer sets small italic text looser than Qt's metrics).
Out: the other C20 steps (colours, hatch) and the model-choice rows.

## Acceptance
Every report template, both orientations: the footer box ends on the page and is at least as tall as its measured text (CI-live and headless: `tests/test_layout_report_kinds_live.py::test_every_report_footer_holds_all_its_lines_and_ends_on_the_page`). Rendered PNG checked: no ink on the last pixel row.

## Guard tests
tests/test_layout_report_kinds_live.py, tests/test_plan016_item5_live.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-18: reproduced and fixed in a headless QGIS 4.2.3; PNG read back before and after. Windows fonts not checked here.
