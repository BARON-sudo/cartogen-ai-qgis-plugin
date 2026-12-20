# PLAN-107: plugin fixes from the Haiku rc22 re-check run of 2026-12-20

Status: in progress

## Goal
Fix what the Haiku rc22 re-check run of 2026-12-20 showed in the plugin itself (companion of PLAN-106).

## Scope
Fixes, each with an offline regression test:
- L6: "Make an interactive hazard dashboard for that area" matched task 26.07 and the agent asked "Which hazard specifically?", so no dashboard was made. `task_matcher._SLOT_EVIDENCE["hazard_type"]` now accepts a whole-picture request (multi-hazard, all hazards, hazard dashboard/watch/overview). A bare "Produce hazard maps" still asks. Test: `tests/test_slot_defaults_need.py::TestGenericHazardRequestIsNotAskedWhichHazard`.
- C30: "GeoJSON boundaries for Yemen" loaded `yem_adminpoints.geojson` (358 points) as the boundary layer, because GeoJSON ranks first and HDX listed the points file first. `hdx_resource_tool.loadable_resources` now puts a file whose name says points after every other file; it is still offered and still chosen when named or alone. Test: `tests/test_hdx_resource_tool.py`.
- D5: the task-grid reply said only "a temporary file". The result now carries `geojson_folder` and the note tells the model to give the full path and say it is in the system temp folder. Test: `tests/test_task_grid_tools.py`.

## Not fixed here (needs a live model run or is outside the plugin)
- B2 prompts 1 and 2 ("get building footprints for a small area in Aden") were answered with a question about the neighbourhood and no fetch (Codex CLI model); B2 prompt 8 (cholera) failed on its outside sources. A routing change needs live runs to judge.
- A swallowed `HEAD` HTTPError from `_content_length` is logged CRITICAL on every HDX download that redirects to S3 (L5, B2); the download works, so it is log noise to be downgraded later.

## Acceptance
Offline: the three tests above. Needs a Windows run: that L6's third prompt now writes a dashboard and C30 loads polygons.

## Guard tests
`tests/test_slot_defaults_need.py`, `tests/test_hdx_resource_tool.py`, `tests/test_task_grid_tools.py`.

## Rollback
Revert the pull request; the three fixes are independent.

## Status log
- 2026-12-20: diagnosed from the run's files in C:\test\rc22test; fixes and offline tests written. Nothing run on Windows yet.
