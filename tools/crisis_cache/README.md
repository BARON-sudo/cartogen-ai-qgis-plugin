# Snapshots for the live crisis scenarios

These files are the fallback used only when a live service fails (or with `--mode cache`, which CI uses). They are made by `python tools/crisis_data.py refresh` and are trimmed on purpose. Each `.json` file records when the data was fetched (`_cache.fetched_at`) and what was asked for.

| Files | What | Licence and attribution |
|---|---|---|
| `cod_ab__*` | OCHA COD-AB admin 1 boundaries, simplified, only the admin code and name kept | CC BY-IGO. OCHA and national authorities, through the Humanitarian Data Exchange (HDX). |
| `hot_export__*` | Health facilities as points, only an id, type and name kept (no address, phone, operator or opening hours) | ODbL 1.0. (c) OpenStreetMap contributors; export by the Humanitarian OpenStreetMap Team (HOT) via HDX. This trimmed copy is a derived database offered under the same licence. |
| `hapi__*` | OCHA HAPI figures for themes whose source licence allows it (IPC food insecurity CC0, WFP rainfall CC BY, HPC humanitarian needs CC BY-IGO); the provider, dataset and date of every figure are inside | Per source dataset, named in the file. |
| `usgs__*` | USGS earthquake catalogue extracts | US Government work, public domain. |
| `gdacs__*`, `eonet__*` | GDACS alerts and NASA EONET events in the window | GDACS: free use with attribution. NASA EONET: NASA open data. |

Deliberately **not** here, because their licence does not allow a copy in a public repository: IOM Displacement Tracking Matrix figures (HAPI theme `idps`), ACLED-derived conflict-event counts (HAPI theme `conflict_events`) and IODA internet-outage events. Those are fetched live or skipped, and a skip is reported. `tests/test_crisis_scenarios.py` fails if one of them is ever added.

Facility counts come from crowd-sourced OpenStreetMap: a low count can mean thin mapping, not thin services.
