# PLAN-091: fixes from the rc19 stable-release review
Status: in progress

## Goal
Ship 1.20.0 stable from a clean zip, with every blocker named in the 2026-12-17 review (`plans/stable-release-plan-1.20.0.md` in the project files) closed or sorted. Three changes: (1) the release zip carried a stray folder named `--help` (26 smoke fixtures written by `make_full_smoke_fixtures.py --help`), so the build now fails on any top-level folder other than `src` and `docs` and the fixture tools refuse a flag as an output folder; (2) a source check always shows a `Data source:` line (smoke row W3) and the reply is told to keep the section; (3) the 55 rows that block the release gate are sorted by the kind of evidence they need.

## Scope
In: `plugin_upload.py` (`ALLOWED_ROOT_DIRS`), `tools/make_full_smoke_fixtures.py`, `tools/make_test_fixtures.py`, `generate_spatial_report` in `export_tools.py`, the sort below. Out: changing any tracker state (the owner accepts the sort first); the router Settings page and PR 811 (kept for after 1.20 by the owner's decision, 2026-12-17).

Found while reviewing, not changed: R1 (persona kept after Save, PR 819), E3 and the scale bar (PRs 816, 821, 822) and the single-point layout extent (rc15, `test_layout_headless_frame_live`) are already fixed on `main`; the legend note "N more layers not shown" is the deliberate note `legend_title_with_note` writes when no scale and column count fits the frame, so it is design, not a defect. A new live rerun (autopilot) is what confirms them on Windows.

## Acceptance
Offline: the build fails with a stray top-level folder and passes without one (`tests/test_packaging.py`); a source check with no record prints `Data source: no source record is stored ...` and an ordinary report is unchanged (`tests/test_export_tools.py`). Hand or autopilot: row W3 on Windows with a real model (not verified here: no QGIS and no model in the cloud session).

## Guard tests
`tests/test_packaging.py::TestNoStrayTopLevelFolderShips`, `tests/test_export_tools.py` (the W3 tests), `tests/test_ci_live_evidence.py` (PLAN-089, for the sort).

## Rollback
Revert the commits; the sort changes nothing until the owner accepts it.

## Status log
- 2026-12-17: stray folders removed from git, build guard and tests added; W3 change made; sort written. Written from the tracker CSV and the file names in `tests/`. Whether each live test proves the row's sentence was not re-read test by test; that is the judgment the owner is asked to accept.

- 2026-12-17: PR 839 merged (CI green; the QGIS 4.4.0 live job crashed once with exit 139 in tests this change does not touch and passed on one rerun). The owner's rule of 2026-12-16 (PLAN-089) covers tool rows, so 27 CI rows were set Done with their test names; M-HT-5 was reverted to open because part of it is routing by the model.

## The sort (applied 2026-12-17 to 27 of the 28 CI rows; M-HT-5 stays open: its routing additions are model rows)
| Kind | Rows | What happens |
| --- | --- | --- |
| CI proves the tool (PLAN-089) | 28: M-DEF-11, M-DEF-12, M-DEF-13, M-DEF-14, M-DEF-18, M-DEF-19, M-DEF-22, M-DEF-37, M-DEF-38, M-LR-8, M-RM-A, M-RM-B, M-RM-C, M-RM-D, M-RM-E, M-RM-F, M-PR-R1, M-PR-R2, M-PR-R3, M-PR-R4, M-PR-R9, M-PR-R10, M-PR-R11, M-HU-3, M-HU-4, M-HU-5, M-AR-4, M-HT-5 | No PC time: set Done with the test names |
| Real service: PC run (autopilot) | 11: M-DEF-7, M-DEF-10, M-LEAD-8, R-25, R-18, R-19, R-20, R-21, R-22, R-23, R-24 | Autopilot or PC run (needs a real service, internet or a real login) |
| Model choice or wording: PC run (autopilot) | 4: M-DEF-21, M-TR-1, M-HT-7, M-LR-19 | Autopilot (needs a real model); the result is a pass rate, not one run |
| How a page looks: human | 3: M-LEAD-9, M-OWN-16, R-26 | A person looks |
| Owner action | 7: R-05, R-06, R-07, R-08, M-OWN-11, M-OWN-12, M-OWN-13 | Alaa's own action |
| Claude work | 2: M-DEF-16, R-14 | Claude does it |

## Row by row
| Row | Kind | Why | Real-QGIS tests |
| --- | --- | --- | --- |
| R-05 | Owner action | Stage 1 hand sheet on Windows | - |
| R-06 | Owner action | Stage 2 hand sheet and C30 (HDX download) | - |
| R-07 | Owner action | round-3 smoke package: its rows are sorted below; the autopilot runs the PC part | - |
| R-08 | Owner action | close issues 380/510/576/635 after evidence | - |
| M-DEF-7 | Real service: PC run (autopilot) | Overpass 502 needs the real service | test_network_background |
| M-DEF-10 | Real service: PC run (autopilot) | Sentinel-2 search needs the real service; the load tool itself is CI-proved | test_stac_load_tool |
| M-DEF-11 | CI proves the tool (PLAN-089) | change detection on files | test_change_detection_by_path, test_raster_change_tool |
| M-DEF-12 | CI proves the tool (PLAN-089) | script isolation worker | test_script_isolation_worker |
| M-DEF-13 | CI proves the tool (PLAN-089) | update_task with no id (offline unit test; name to confirm) | - |
| M-DEF-14 | CI proves the tool (PLAN-089) | key figures read from the layer | test_layout_report_kinds |
| M-DEF-16 | Claude work | correct runbook expectations in the cards (card drift guard covers it) | - |
| M-DEF-18 | CI proves the tool (PLAN-089) | population_access_gap loop and figure | test_population_access_gap_speed |
| M-DEF-19 | CI proves the tool (PLAN-089) | empty fetch layer and leftovers | test_empty_fetch, test_superseded_layers |
| M-DEF-21 | Model choice or wording: PC run (autopilot) | turn budget on a long request depends on the model | - |
| M-DEF-22 | CI proves the tool (PLAN-089) | zero-feature filter | test_empty_extract |
| M-DEF-37 | CI proves the tool (PLAN-089) | layout item positions are measured | test_layout_item_tools, test_layout_items_render |
| M-DEF-38 | CI proves the tool (PLAN-089) | intermittent profile render | test_layout_items_render |
| M-LR-8 | CI proves the tool (PLAN-089) | ellipsoid read back from the project | test_project_settings_tools |
| M-RM-A | CI proves the tool (PLAN-089) | verified result gate | test_result_gate |
| M-RM-B | CI proves the tool (PLAN-089) | canvas capture attached | test_canvas_capture |
| M-RM-C | CI proves the tool (PLAN-089) | source record on fetch results | test_source_record |
| M-RM-D | CI proves the tool (PLAN-089) | verified workflow report | test_workflow_report |
| M-RM-E | CI proves the tool (PLAN-089) | data discovery and STAC load | test_discovery, test_stac_load_tool |
| M-RM-F | CI proves the tool (PLAN-089) | MCP server gates | test_mcp_server |
| M-PR-R1 | CI proves the tool (PLAN-089) | persona picker (its look is a page row) | test_persona_picker |
| M-PR-R2 | CI proves the tool (PLAN-089) | spatial statistics | test_spatial_stats_tool |
| M-PR-R3 | CI proves the tool (PLAN-089) | indices and series | test_spectral_index_tool, test_raster_series_tool |
| M-PR-R4 | CI proves the tool (PLAN-089) | terrain and flood tools | test_terrain_flood_tools |
| M-PR-R9 | CI proves the tool (PLAN-089) | geometry editing | test_vertex_edit_tool, test_parts_edit_tool, test_line_edit_tools |
| M-PR-R10 | CI proves the tool (PLAN-089) | attributes and raster rows | test_field_rules_tools, test_renderer_tool, test_raster_inspect_tools |
| M-PR-R11 | CI proves the tool (PLAN-089) | models, batch, in place | test_model_tool, test_batch_tool, test_in_place_tool |
| M-HU-3 | CI proves the tool (PLAN-089) | travel time and road speeds | test_delivery_matrix, test_assumed_road_speeds |
| M-HU-4 | CI proves the tool (PLAN-089) | raster unit check and CRS of points | test_point_assignment_crs |
| M-HU-5 | CI proves the tool (PLAN-089) | task runner callbacks at unload | test_task_runner_fallback, test_plugin_main |
| M-TR-1 | Model choice or wording: PC run (autopilot) | which tool a model picks first | - |
| M-HT-7 | Model choice or wording: PC run (autopilot) | router vocabulary (Claude can also replay it offline with tools/routing_golden.py) | - |
| M-AR-4 | CI proves the tool (PLAN-089) | chunked k-means | test_chunked |
| M-LEAD-8 | Real service: PC run (autopilot) | needs a real CLI login on the PC | test_cli_provider_settings |
| M-LEAD-9 | How a page looks: human | Settings connection panel | test_connections_window |
| M-OWN-16 | How a page looks: human | Connections window on Windows (owner) | test_connections_window |
| M-LR-19 | Model choice or wording: PC run (autopilot) | model rows the run did not reach | - |
| M-HT-5 | CI proves the tool (PLAN-089) | DXF and Excel export are CI-proved; the 20 routing additions are model rows | test_export_dxf, test_export_spreadsheet |
| M-OWN-11 | Owner action | clean install and upgrade on Windows | - |
| M-OWN-12 | Owner action | upload to plugins.qgis.org | - |
| M-OWN-13 | Owner action | secret-scanning alert | - |
| R-25 | Real service: PC run (autopilot) | national stream network needs the real service | test_national_stream_tools |
| R-26 | How a page looks: human | the DEM download stays responsive and Stop works: a live screen check | test_vector_responsive_run |
| R-14 | Claude work | Claude lists every UI name in the guide and checks it against the code; owner glances at screens | - |
| R-18 | Real service: PC run (autopilot) | HAPI needs the real service | test_hapi_tools |
| R-19 | Real service: PC run (autopilot) | US hydrology services | test_us_hydrology_data_tools |
| R-20 | Real service: PC run (autopilot) | WorldCover and SoilGrids services | test_land_soil_data_tools |
| R-21 | Real service: PC run (autopilot) | HDX security finder needs HDX | - |
| R-22 | Real service: PC run (autopilot) | Copernicus EMS service | test_copernicus_ems_tools |
| R-23 | Real service: PC run (autopilot) | IODA service | - |
| R-24 | Real service: PC run (autopilot) | C37 stream burn needs the lines service; C38 second surface is CI-proved | test_watershed_second_surface |
