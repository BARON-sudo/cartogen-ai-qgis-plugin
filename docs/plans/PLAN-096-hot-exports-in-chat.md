# PLAN-096: chat can load HOT health-facility exports listed on HDX

Status: in progress

## Goal
L1-L6 crisis scenarios (2026-12-18): load_hdx_resource refused the HOT OpenStreetMap health-facility exports as "a link to another website", because HOT stores them on its own S3 bucket, not on data.humdata.org. The runner (tools/crisis_data.py HOT_HOSTS) already trusted that bucket; the chat tool did not.

## Scope
In: `hdx_resource_tool.hdx_hosted` also accepts https on exactly `production-raw-data-api.s3.amazonaws.com` (no port, no login in the address); `humanitarian_tools._hosted_url` for the search listing; OSM/ODbL attribution added to the layer's source record and the reply for such files. The address still comes only from HDX's own record and is never shown to the model (rc21 C30 rule).
Out: any other host; changing the licence text (still as HDX lists it).

## Acceptance
HOT export is downloaded and flagged `osm_export`, no `amazonaws` in the reply; look-alike hosts, http, ports and logins are refused (tests/test_hdx_resource_tool.py).

## Guard tests
tests/test_hdx_resource_tool.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-18: fixed and tested headlessly (real S3 download not run in the cloud sandbox).
- 2026-12-18 (later): Alaa's run of the new build: the HOT file was fetched but "Invalid layer ... zip archive". The real HOT zips (checked against HDX, hotosm_yem_health_facilities) hold health_facilities.geojson/.gpkg plus README.txt, config.yaml and metadata.json, so GDAL could not pick one. `vector_tools.zip_geodata_members` now chooses the data file and `archive_source` opens it by its inner name (/vsizip/zip/inner). Tests: tests/test_zip_geodata_member.py (unit, plus a live real-GDAL load).
