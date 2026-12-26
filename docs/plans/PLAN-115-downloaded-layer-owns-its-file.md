# PLAN-115: a downloaded layer reads a file of its own (BUG-2026-12-24-1)

Status: in progress

## Goal
A boundary, building-footprint, OpenStreetMap or HDX-file layer keeps drawing after the temporary download it came from is deleted.

## Scope
Cause: the add phases in `core/agent/tools/humanitarian_tools.py` built the layer with `QgsVectorLayer(local_path, ...)` on the temporary download, and the caller
(`core/agent/two_phase_tools.py`, and the one-call wrappers) deleted that file straight after. On Linux the open handle kept the first draw working; when OGR reopened
the source the file was gone, so the map and a print layout made from the layer were empty while the layer still reported its feature count. On Windows the delete
of an open file fails quietly, which is why the Windows runs never showed it. `load_hdx_resource` (a non-zip file) had the same pattern; a downloaded zip was already
unpacked into a folder that stays (`vector_tools._keep_downloaded_archive`, PR 858).

Change: `humanitarian_tools._layer_owned_copy` copies the download into its own `cartogen_dl_*` folder, named after the layer, and the layer reads the copy; the caller
still deletes its temporary file (the lookup cache tracks that one). A failed copy falls back to the old path; a layer that cannot be made removes its copy. Used by the
geoBoundaries, HDX boundary, building-footprint and OSM add phases and by `load_hdx_resource` for non-zip files. Side effect: a layout footer names
`JOR_ADM1_boundary_hdx.geojson` instead of `tmpXXXX.geojson`.

## Acceptance
In a real QGIS, a boundary layer deleted from under its download and reopened still returns all its features; on a Linux desktop, a print layout made minutes after
the download shows the boundaries.

## Guard tests
Offline: `tests/test_downloaded_layer_owns_its_file.py` (fails on the old code: 5 failures, 4 errors). Live QGIS (CI): `tests/test_downloaded_layer_owns_its_file_live.py`
deletes the download, forces a reopen with `reloadData()` and counts 12 features.

## Rollback
Revert the pull request: the layers then read the temporary download again (the bug returns on Linux, nothing else changes). The session copies stay in the system
temporary folder, as the unpacked zips already do.

## Status log
- 2026-12-24: fix and tests built (PR 893), not merged; not seen on desktop QGIS on Linux or macOS.
- 2026-12-25: superseded in part by PLAN-117 (R01): a failed copy no longer falls back to the download (the add phase fails instead), and the copy now goes to the kept-downloads folder (<project>/data/00_raw/downloads, else the QGIS profile) rather than a cartogen_dl_* folder in the system temporary folder. Branch claude/1.20.1-p0-data-and-print-extent, not merged.
