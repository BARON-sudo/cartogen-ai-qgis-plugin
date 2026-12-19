# PLAN-103: fix the defects found by reading the four long tool files line by line

Status: done

## Goal
The 2026-12-18 audit scanned `logistics_tools.py`, `vector_tools.py`, `humanitarian_tools.py` and `export_tools.py` (about 11,150 lines) with tools only. The owner (2026-12-19) did not accept that as a handover, so all four were read by eye and every defect found was fixed with a test.

## Scope
In (behaviour changes a user can see):
- logistics: demand weights that are NULL, NaN, infinite or negative count as 0 in `location_allocation`; hub siting and location allocation refuse non-point layers; the degenerate-hull buffer is in metres, not one degree; non-finite travel costs and speeds are refused; `estimate_road_speeds` validates its default speed, adds the field through the edit buffer when the layer is already editable, and no longer rolls back a user's pending edits; a road route that could not be built for some legs says so and is not marked snapped.
- vector: `diagnose_topology` counts polygons correctly on QGIS 4 (the geometry type comparison never matched); `obfuscate_sensitive_points` no longer repeats the seed in its reply; non-finite distances, tolerances, radii and cell sizes are refused; `field_statistics` ignores NaN, infinity and booleans; Excel rows with NaN coordinates are skipped; an archive that would unpack above 2 GiB is not unpacked; `rename_layer` refuses a blank name.
- humanitarian: the OSM bbox is validated as four finite in-range numbers before it reaches the Overpass query; iso3 and admin level are validated before they go into a web address; a null HDX resource format no longer crashes; an unreadable footprint file or raster is an error, not a success; adding incident points to an existing layer in another CRS is refused; country downloads are capped at 4 GiB.
- export: colour scales ignore booleans, NaN and infinity; a malformed GeoJSON position no longer aborts a dashboard; script-embedded JSON escapes `<!--`; a feature that simplifies to nothing keeps its outline; a raster named as a dashboard or backdrop layer gets a clear message; `step_days` must be a number of 1 or more and an animation is capped at 500 frames; `print_map` refuses an extension it cannot write; `generate_report` never replaces an earlier report of the same title.
Out: fixed output names such as `merged_layer` (repeats create same-named layers; a design choice kept for now), and an explicit `output_path` for a dashboard overwriting an existing file.

## Acceptance
Offline: `tests/test_logistics_tools.py`, `tests/test_vector_read_by_eye_fixes.py`, `tests/test_humanitarian_read_by_eye_fixes.py`, `tests/test_export_read_by_eye_fixes.py`. Live (CI only): `tests/test_api_reference_fixes_live.py::test_diagnose_topology_counts_zero_area_small_and_overlapping_polygons`.

## Guard tests
tests/test_vector_read_by_eye_fixes.py, tests/test_humanitarian_read_by_eye_fixes.py, tests/test_export_read_by_eye_fixes.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-19: all four files read in full; fixes and tests written; offline suite run.
