# PLAN-106: no GDAL "no update access" line on every PNG or JPEG layout export

Status: in progress

## Goal
The rc22 Haiku run (2026-12-20, Windows, QGIS 4.2.3) reported "ERROR 6: The PNG driver does not support update access to existing datasets" in the log of the no-model crisis scenarios CS1 and CS2 and took it for a defect. The export itself succeeds: QgsLayoutExporter.exportToImage writes the image with Qt and then opens it with GDAL in update mode to add georeferencing, which GDAL's PNG and JPEG drivers refuse. Reproduced in the QGIS 4.2.2 image: the line is printed on every PNG export, with and without metadata and world file, and the result is Success. After this change no image export of the plugin prints the line, and nothing else changes.

## Scope
In: `core/gdal_quiet.py` (`quiet_gdal_errors`, a GDAL quiet error handler pushed for one block and popped after it, nothing where osgeo is missing); used around the three `exportToImage` calls (`layout_tools._export_layout`, the atlas export, `layout_item_tools` export_layout).
Out: PDF and SVG exports (they do not go through the georeference-by-update step); any change to what is written.

## Acceptance
Offline: `tests/test_gdal_quiet.py`. CI-live (QGIS 4.2.2 and 4.4.0 images): `tests/test_gdal_quiet_live.py` installs a GDAL handler outside the export and checks that the 'update access' message never reaches it while the PNG is written; with the quiet block replaced by a no-op the test fails (checked in the 4.2.2 image, 2026-12-20).
Not verified: the Windows QGIS 4.2.3 log on the PC (the next pack run shows it).

## Guard tests
tests/test_gdal_quiet.py::TestQuietGdalErrors::test_the_quiet_handler_is_pushed_for_the_block_and_popped_after_it_even_on_an_error
tests/test_gdal_quiet_live.py::TestPngExportIsQuiet::test_a_png_export_succeeds_and_no_gdal_error_escapes_it

## Rollback
Revert the pull request.

## Status log
- 2026-12-20: cause found and fixed on a branch while the rc22 pack runs on the PC (merges are on hold until that run is back); not in rc22.
