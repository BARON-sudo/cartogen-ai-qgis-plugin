# PLAN-080: A model-written script cannot change a database layer (AUD-26)

Status: in progress

## Goal
After this, a script run by `execute_pyqgis_script` cannot change the user's database or web-feature-service layers. Before, they were only flagged read-only in the scratch project, and a write through the data provider went straight to the real table. Audit 2026-12-10, AUD-26, BUG-2026-12-10-4. The owner chose "all five confirmed" on 2026-12-10.

## Scope
In: in `services/script_isolation.py`, every vector layer that is neither a memory layer nor a copied local file is handed to the worker as a GeoPackage copy when it has at most `MAX_SNAPSHOT_FEATURES` (50,000) features. Otherwise it is left out of the scratch project and the reply names it (`withheld_layers`, `withheld_note`). A layer whose feature count is unknown, or whose copy fails, is left out too (fail closed). The snapshot file that still names every original source is deleted once the scratch project is written. The unused `_lock_uncopyable_layers` is removed.
Out: raster web layers (WMS, XYZ, WCS), which have no write path; reconciling a script's edits back into a database (edits to a copy are discarded, the same as for copied files); a size setting (the constant is a judgement and can become a setting if hand use shows it is wrong).

## Acceptance
1. Offline: a small database layer becomes a `.gpkg` copy; one over 50,000 features, one with an unknown count and one whose copy fails are left out and named; handled and non-vector layers are untouched; the reply names a withheld layer.
2. CI-live (QGIS 4.2.2 docker): a layer with no file to copy (a `/vsimem/` stand-in) comes back as a copy. A provider-level delete through it leaves the original with its feature, and no `live_snapshot.qgz` is left in the work folder.
3. Hand (owner, Windows, PostGIS): with a PostGIS layer loaded, ask for a script that deletes its features and confirm the card. The table must keep its rows, and the reply must say that the script worked on a copy.

## Guard tests
- tests/test_script_isolation_readonly_live.py::TestDetachUncopyableLayers::test_a_small_database_layer_is_handed_over_as_a_copy
- tests/test_script_isolation_readonly_live.py::TestDetachUncopyableLayers::test_a_large_database_layer_is_left_out_and_named
- tests/test_script_isolation_readonly_live.py::TestDetachUncopyableLayers::test_a_layer_whose_copy_fails_or_count_is_unknown_is_left_out
- tests/test_script_isolation_readonly_live.py::TestDetachUncopyableLayers::test_the_reply_names_a_withheld_layer
- tests/test_script_isolation_readonly_live.py::TestScratchProjectIsReadOnlyCopy::test_a_layer_with_no_file_to_copy_is_handed_over_as_a_copy_the_script_cannot_write_through

## Rollback
Revert the pull request (back to the read-only flag). No setting and no stored data change.

## Status log
- 2026-12-10: built. The offline tests pass, and the script-isolation suites (60 tests) pass. The live test runs in CI for the first time with this pull request. CI only; not hand-tested against a real database.
- 2026-12-10: merged to main as #805 (17d1b91) on the owner's "merge once green"; CI green on the merged head. Awaiting hand row C42-script-db-copy on the next candidate; status stays in progress until then.
