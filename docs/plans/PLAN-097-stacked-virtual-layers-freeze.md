# PLAN-097: QGIS froze for good on a Yemen report (virtual layers built on virtual layers)

Status: in progress

## Goal
Alaa's QGIS 4.2.3 stopped answering ("Not Responding", CPU flat) during a 1.20.0 run that built a food-insecurity map. py-spy on the live process showed the GUI thread inside `field_statistics` waiting on a QSemaphore under four nested virtual-layer iterators (Verified, Assessed, Sitrep_Map), while the top layer was styled and labelled on the canvas. The plugin cannot recover from that wait; only killing QGIS ends it.

## Scope
In: `create_virtual_layer` stores a query that reads another virtual layer as a snapshot (a memory layer), says so in its reply, and leaves a query on plain layers live as before.
Out: virtual layers made by other routes (`execute_read_only_sql`, a person's own); the exact QGIS lock is not identified, only that the stack plus a background render hangs it and a snapshot in the middle does not.

## Acceptance
`tests/test_stacked_virtual_layer_live.py`: the Verified, Assessed, Sitrep_Map chain is built with the tool; the middle layer is a snapshot, the others keep their kinds, and four background renders of the labelled top layer plus GUI-thread reads finish well under 40 s (before the fix the same loop took 70 s or more and a longer one never returned).

## Guard tests
tests/test_stacked_virtual_layer_live.py, tests/test_data_layer_tools_live.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-18: found on the PC with py-spy, reproduced headless in QGIS 4.2.3, fixed. Not yet re-run on Alaa's PC; their open QGIS still holds the frozen state and must be closed by them.
