# Live crisis-data scenarios

Six scenarios that run on **real, current, open data** from the Middle East and other crisis areas, for the final test run and the demo video. They were added on 2026-12-17 (PLAN-092). Everything here is public infrastructure, aggregated counts per administrative area and hazard events. Nothing is a person, a protection case, a beneficiary list or an individual incident.

| Scenario | Data it pulls at run time | Products |
|---|---|---|
| CS1 Yemen | OCHA COD-AB governorates, OSM health facilities (HOT, via HDX), IPC food insecurity, WFP rainfall anomaly (HAPI); IOM displacement and ACLED-derived event counts (HAPI, live only) | density map, A4 situation report, dashboard |
| CS2 Ukraine | COD-AB oblasts, OSM health facilities, people in need (HAPI); IOM displacement, ACLED-derived event counts, IODA internet disruptions (live only) | same |
| CS3 Syria | COD-AB, OSM health facilities, WFP rainfall (HAPI), USGS earthquakes of the last year; IOM displacement, event counts (live only) | same |
| CS4 Iraq | COD-AB, OSM health facilities, WFP rainfall; IOM displacement (live only) | same |
| CS5 Lebanon | COD-AB, OSM health facilities, IPC food insecurity; IOM displacement, event counts (live only) | same |
| CS6 Middle East hazard watch | USGS earthquakes (M4.5+, 30 days), GDACS alerts, NASA EONET events for longitude 34 to 60, latitude 12 to 42 | hazard layout, dashboard |

## Real time, with a safety net
Every item is fetched from the real service first, with the plugin's own network code. Only if that fails does the run read a dated snapshot from `tools/crisis_cache/`, and the result, the provenance file and the attribution file all say `live` or `cache` for each item, with the date. IOM displacement, ACLED-derived counts and IODA are never stored (their terms do not allow a copy in a public repository); if their service does not answer they are skipped and the skip is listed. `--mode cache` (used by CI) never touches the network; `--mode live-only` fails if any service is down.

## Running it
- `RUN_CRISIS.bat` in the computer-use package (or `RUN_CRISIS.bat cache`), or `python-qgis.bat tools\crisis_scenarios.py --out <folder> --plugin-src <folder>`. `RUN_EVERYTHING.bat` runs it too. Output: `results\crisis\SUMMARY.md`, `RESULTS.csv`, `provenance.json` and one folder per scenario with the layout picture, the dashboard, the GeoJSON layers and `ATTRIBUTION.md`.
- Rows L1 to L6 of the package are the same stories typed into the chat, for the autopilot and the screen recording. Their data comes from the chat tools (`fetch_hdx_admin_boundaries`, `fetch_hapi_data`, `fetch_usgs_earthquakes`, `fetch_gdacs_disaster_alerts`, `fetch_internet_outage_events`).
- Refresh the snapshots (needs the internet and the plugin source): `python tools/crisis_data.py refresh`.

## Do No Harm, as built
- Facility points keep an id, a type and a name; address, phone, operator and opening-hours fields are removed before the data is loaded or stored, and the run fails if such a field appears.
- Event figures are counts per administrative area and month, never points; the cards check that the reply says what the counts are not.
- No basemap tiles are requested by the dashboards (no keyed or watermarked basemap); the boundaries are the backdrop.
- Facility counts come from crowd-sourced OpenStreetMap: the situation report says a low count can mean thin mapping, not thin services.

## Licences and attribution
OCHA COD-AB: CC BY-IGO. OSM health facilities (HOT export): ODbL 1.0, (c) OpenStreetMap contributors. HAPI: per source dataset (IPC CC0, WFP rainfall CC BY, HPC CC BY-IGO; IOM and ACLED under their own terms, shown in each reply). USGS: public domain. GDACS: free use with attribution. NASA EONET: open. IODA: all rights reserved, shown to the person running the test only. Each run writes the exact list, per scenario, in `ATTRIBUTION.md`.

## Not verified (said plainly)
The data side ran against the real services from the cloud sandbox on 2026-12-17. The QGIS side (layers, counts, looks, layouts, dashboards) is run by the qgis-live-tests CI job and has not been run on a person's Windows QGIS: the first run on the PC is its first run there. Rows L1 to L6 have not been run by a model.

## Known gap (reported, not changed here)
`load_hdx_resource` refuses the HOT OpenStreetMap exports (the file is on HOT's S3 bucket, not on HDX), so in the chat "download the health facilities of Yemen from HDX" cannot complete for those datasets. These scenarios download them directly from a short allowed host list. A fix belongs in the plugin (a change under `src/`, so a new release candidate).
