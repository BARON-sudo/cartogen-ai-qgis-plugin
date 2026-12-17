# PLAN-092: live crisis-data scenarios for the final test run
Status: in progress

## Goal
The final live test run (the autopilot on the Windows PC, screen-recorded for the demo video) also covers real, current, open data from the Middle East and other crisis areas: Yemen, Ukraine, Syria, Iraq and Lebanon, plus a regional hazard watch. A person watching sees the plugin turn live HDX, OCHA HAPI, OpenStreetMap, USGS, GDACS, NASA EONET and IODA data into the products humanitarian analysts make: a health-facility density map, needs, displacement, food-insecurity and rainfall overlays, a situation-report layout, an interactive dashboard, and the attribution and provenance files that go with them. Requested by the owner on 2026-12-17.

## Scope
In: `tools/crisis_data.py` (live fetch through the plugin's own network phases, dated snapshot only when the live service fails, provenance), `tools/crisis_scenarios.py` (headless QGIS runner), `docs/CRISIS_SCENARIOS.json` (the six scenarios, sources, licences, chat prompts, card text), `tools/crisis_cache/` (trimmed snapshots), six autopilot rows L1 to L6 and `RUN_CRISIS.bat` in the computer-use package, a call in `tools/supervisor.ps1`, `docs/CRISIS_LIVE_SCENARIOS.md`, tests.
Out: any change under `src/` (so no new release candidate is needed: the plugin zip is unchanged); UCDP or any individual-incident layer; protection, beneficiary or contact data; ACLED, IOM or IODA figures stored in the repository (their licences do not allow it, so they are live or skipped); basemaps with a watermark or a key; road networks and routing for these countries (the OpenStreetMap road exports are large and Overpass is not reachable from the cloud sandbox, so a routing scenario is a follow-up).

## Acceptance
Offline (`tests/test_crisis_scenarios.py`): the spec is valid; every snapshotted request has its snapshot; no snapshot exists for a live-only item; facility snapshots hold points with a type and a name only; boundary snapshots have the right number of units and P-codes; live-then-snapshot logic in all three modes; attribution and body text.
CI-live (`tests/test_crisis_scenarios_live.py`, qgis-live-tests job): all six scenarios run from the snapshots and come out PASS with a map picture, a dashboard and an attribution file; the Lebanon scenario also runs in live mode and passes whether the service or the snapshot answered.
PC run (the final test run): `RUN_CRISIS.bat` and rows L1 to L6 against the real services. Rows L1 to L6 are about the model's choices and how the product looks, so by the owner's rule of 2026-12-16 they stay hand or autopilot rows; the program-run scenarios count as CI-verified only for what they check about the tools.

## Guard tests
`tests/test_crisis_scenarios.py` (offline), `tests/test_crisis_scenarios_live.py::TestCrisisScenarios::test_every_scenario_passes_from_the_snapshots_and_writes_its_products`, `tests/test_crisis_scenarios_live.py::TestCrisisScenarios::test_a_scenario_in_live_mode_passes_whether_the_service_or_the_snapshot_answered`.

## Rollback
Delete the files above and the three lines each in `tools/build_computer_use.py` and `tools/supervisor.ps1`; nothing in `src/` depends on them.

## Status log
- 2026-12-17: sources probed from the cloud sandbox (HDX, geoBoundaries, OCHA HAPI, USGS, GDACS, EONET and IODA answer; Overpass and the HAPI population theme do not). Data side written and run against the real services; snapshots made (1.4 MB). QGIS side written without a local QGIS: CI's first run is its first execution. Found, not changed (no `src/` change here): `load_hdx_resource` refuses the HOT OpenStreetMap exports because they live on HOT's own S3 bucket, so "download the health facilities for X from HDX" cannot finish in the chat for those datasets; the scenarios download them with the plugin's own capped downloader from a short host list instead.
