"""Single source for the release-facing text that must change on EVERY version bump: the in-plugin Help ("What's new" and the
humanitarian tool list) and the README's "What's new" section and humanitarian table. Qt-free so tests can read it.

When you bump `version=` in metadata.txt, update this file in the same change (tests/test_release_docs_in_sync.py fails until the
metadata changelog, CHANGELOG.md, README and this module agree). Checklist: CONTRIBUTING.md, "Releasing".

`new_in` marks the version that introduced a tool; the README shows "(**new**)" for tools introduced in the two most recent
releases listed in NEW_MARK_VERSIONS.
"""

WHATS_NEW_VERSION = "1.20.0"
NEW_MARK_VERSIONS = ("1.20.0-rc11", "1.20.0")

# Headline items of the current version (the full list is the metadata.txt changelog block and CHANGELOG.md).
WHATS_NEW_ITEMS = [
    ('Flood and engineering tools', 'New engineering tools (cut and fill, HAND, bathtub flood footprint with depth classes, stream network, viewshed, sub-basin delineation, an engineering sheet layout) and a flood hydraulics chain: a water surface profile with hazard-to-people classes (rating from depth and velocity, Defra/EA FD2321/TR2) and an ensemble over two DEMs. Screening models, not engineering sign-off: nothing here has been validated against HEC-RAS, HEC-HMS or a gauge.'),
    ('Watershed size checked on real sites', "delineate_watershed no longer uses one small fixed window. It starts at 8 km and grows until the basin is whole (the area stops changing), averaging the DEM to coarser cells only when the cell limit forces it (never coarser than 120 m), and it says which window and resolution it used and whether the basin closed. On eighteen US stream gauges in eighteen states that it was never tuned on, with USGS's own published areas as the answer, the old tool came within 10 percent on none of the first six (four refused, two cut off by 43 and 57 percent); the new one comes within 10 percent on fifteen of the eighteen. Three of those fifteen were not confirmed whole by the tool itself, which says so and refuses a peak flow there. One site (a flat spring-fed valley in Arizona) never closes and its area is unusable. Two (Montana +12 percent, Pennsylvania -17 percent) close but are wrong, misses that are recorded, not tuned away. You can also give it a line layer of the real stream network (stream_layer, for example national hydrography or OpenStreetMap waterways) to burn into the DEM: it fixes the flat-valley case (Arizona goes from unusable to -4 percent) but is not a general improvement (on 24 gauges it confirms more basins whole, 18 against 16, and also produces more confidently wrong ones, 4 against 2), so it is opt-in and the reply says the basin follows the lines. Only basin size was checked, only in the United States; discharge and flood depth are still screening models, not validated against HEC-RAS or a gauge. The full record is docs/validation/HYDROLOGY_PORTABILITY_2026-12-04.md."),
    ('OCHA humanitarian figures on the map', "Humanitarian figures from OCHA's own API on the map: fetch_hapi_data puts population, food insecurity (people in IPC phase 3 or worse), conflict counts, displaced people, people in need, organisations working in each area, rainfall anomaly, market food prices and appeal funding on a map by state or district, joined to the boundaries in the project, with the source datasets and dates named in the reply. No key is needed. Where the source holds data only by district, state values are a roll-up and the reply says so; conflict figures are counts of reported events, not individual incidents. Tried on Sudan with the real OCHA boundaries."),
    ('Official US hydrology data', "Official US hydrology data without hunting for it: fetch_atlas14_rainfall gives NOAA's design rainfall for a US point (and the source sentence the design-flood tool asks for), fetch_usgs_gauges and get_usgs_peak_flows bring in the USGS stream gauges and what each river actually peaked at, fetch_usgs_basin_outline adds USGS's own basin for a gauge and compares it with your delineated basin, and fetch_nhd_flowlines adds the national stream lines that delineate_watershed can follow. US only; each says so elsewhere. No key."),
    ('Land cover and soil texture', 'Land cover and soil texture without hunting for them: fetch_worldcover adds a window of ESA WorldCover (10 m land cover, worldwide) in the official colours and counts the share of each class inside a basin you delineated; fetch_soilgrids_texture gives sand, silt and clay by depth and the USDA texture class at a point. Neither invents a curve number or a hydrologic soil group, and each reply says where those come from. No key.'),
    ('Security and access data finder', 'Published security, access and attack data found with handling rules: find_hdx_security_datasets searches HDX for aid-worker incidents, attacks on health care, UNOSAT damage assessments, road-access constraints, border crossings and security incidents, shows how recent each dataset is and its licence, and puts rules in every reply (counts per area unless points are asked for, name the source and date, never say who was responsible, never call a count complete). Where nothing exists, such as landmine contamination, it says so.'),
    ('Copernicus emergency mapping', 'Real flood and damage maps from satellites: find_copernicus_ems_activations lists the events Copernicus emergency mapping has covered, and load_copernicus_ems_activation puts one on the map (the area, the flood extent and depth layers with their official styles) with the product statistics, the satellite images and dates, and the attribution. It says which layers are analyst observations and which are modelled, and never calls an extent complete.'),
    ('Internet outage events', "Internet disruptions as a security signal: fetch_internet_outage_events lists the country-level connectivity drops that IODA (Georgia Tech) detected, with start, duration and detection source. It says an event gives no cause, that no event does not prove normal service, and quotes IODA's own copyright notice."),
    ('HEC-RAS exchange', "export_hecras_geometry writes the documented HEC-RAS GIS import file and a results file of the plugin's own water levels; compare_with_hecras_results reads a HEC-RAS profile table and judges per-station water level against a pass band fixed beforehand; compare_flood_depth_rasters compares the plugin's flood-depth raster with a RAS Mapper depth export (wet-area fit and depth differences). The import file has NOT been opened in HEC-RAS and no parser has read a real HEC-RAS output; the pass bands are this plugin's own convention."),
    ('Backup OpenStreetMap servers', "When the main Overpass server fails, the OSM download tries two backup servers (overpass.kumi.systems, overpass.private.coffee) after two attempts on the main one instead of four, so the first backup is tried after about 73 seconds, not about 158. A checkbox in Settings turns the backups off (then the main server gets four attempts). Whether the two backup servers actually answer has not been seen: the developer's sandbox cannot reach any Overpass host."),
    ('Fixes from the test runs', 'A lost API key after a restart (the read-back failed and the session copy was not kept) is fixed; HDX dataset ranking now penalises results unrelated to the request; the workflow-file dialog explains which numbers a file uses; the JIAF write card shows the statement and open validation items; a worldwide event-feed request without an area now warns, and an unnamed Processing result says it is scratch and how to remove it; a zero-feature extract now names the field that really holds a quoted value and offers near spellings; the access-gap result says what its speed rests on; tests that never ran now run.'),
    ('Population raster units', "estimate_population_exposure also reads the raster's largest cell value: a density raster read as head-counts (or the reverse) now adds raster_unit_warning to the result. The bound is this plugin's own and it warns, it does not refuse."),
    ('HDX: official data, one file at a time', "find_hdx_official_datasets(iso3) lists the official OCHA datasets HDX has for a country (administrative boundaries and population statistics) with their licence, the age of the data and the call that loads each, and names what is missing and what to use instead (HDX has no official boundaries for Jordan and no national population statistics for Yemen on 2026-12-04). load_hdx_resource puts one file of an HDX dataset on the map: the file address is read from HDX's own record, only files HDX hosts are fetched, a large file waits for your Apply, and the layer keeps the publisher, licence and dates for reports. search_hdx_datasets now returns resource ids, sizes and dates. Checked against the live HDX API; the load into QGIS has not been seen in desktop QGIS."),
    ('Nothing half done is shown', 'The hosted Cartogen AI connection and the Manage account button are gone from Settings and the quick switcher: no hosted service exists, so they could never work (the three connections that work are OpenRouter, Gemini and Ollama; a saved hosted choice falls back to the default). The persona readiness panel no longer lists features that are not built or release numbers; it shows what is built or available, what is out of scope and what is declined. Viewshed and line of sight, wrongly listed as not built, are listed as available. The user guide no longer describes a docked plan strip or a hosted account.'),
    ('Measuring the model', 'tools/eval_tool_choice.py measures which tool a model reaches for first on ten fixed prompts, through a signed-in Claude Code CLI with no API key; docs/BENCHMARK.md fixes the scoring before any number and docs/BENCHMARK_RESULTS.md is derived from the result files. First run (CLI bridge only): 17 of 30 first moves called a needed tool; every miss was a look at the project first, never a wrong analysis tool. No native API provider has been measured.'),
    ('Known limits', 'Neither this release nor any release candidate since rc8 has passed a full hand test on the Windows machine. The Stage 1 and Stage 2 hand-check sheets (docs/STAGE1_HAND_CHECKS_2026-12-03.md, docs/STAGE2_HAND_CHECKS_2026-12-03.md) list 16 rows to run. Still open: whether a model re-calls less after the access-gap speed note, whether the layout fixes pass row E3 on Windows, the real availability of the backup servers, and all keys-and-data items (ACLED, ReliefWeb, Kobo/ODK, GloFAS/CHIRPS, JIAF validation, a case-count file). Known gap, on the task list for a later release: load_hdx_resource cannot load a HOT OpenStreetMap export, because HOT keeps those files on its own server, not on HDX.'),
    ('Not hand-tested', "Everything above is checked by the offline suite and by CI on QGIS 4.2.2; some of it was run in a real QGIS 4.2.2 on Linux with no screen; none of it has been seen in desktop QGIS 4.2.3 on Windows. This is the stable 1.20.0, the sum of release candidates 1 to 11: it was released on the owner's decision before the 16 hand rows in the two Stage sheets were run, so treat the caveats above as open until they are. Everything listed under 1.20.0-rc11 to rc1 still applies."),
]

HUMANITARIAN_WORKFLOWS = [('1. Rapid crisis and base mapping',
  ['search_hdx_datasets',
   'fetch_hdx_admin_boundaries',
   'fetch_geoboundaries',
   'fetch_osm_features',
   'ingest_osm_features',
   'fetch_building_footprints',
   'search_stac_satellite_imagery',
   'calculate_raster_change_detection',
   'calculate_damage_exposure_severity',
   'extract_features_from_imagery',
   'add_incident_point',
   'add_point_layer',
   'generate_mapping_task_grid',
   'import_humanitarian_table']),
 ('2. MSNA and field data',
  ['design_sampling_frame',
   'fetch_worldpop_population',
   'estimate_population_exposure',
   'load_tabular_data_as_layer',
   'extract_pdf_tables',
   'extract_word_tables',
   'aggregate_data',
   'aggregate_survey_indicator']),
 ('3. Logistics, routes and catchments',
  ['estimate_road_speeds',
   'build_composite_impedance_field',
   'apply_network_barriers',
   'calculate_service_area',
   'classify_facilities_by_access',
   'travel_time_matrix',
   'population_access_gap',
   'optimal_hub_siting',
   'location_allocation',
   'optimize_delivery_route',
   'score_route_incident_risk',
   'analyze_critical_links']),
 ('4. Severity mapping (JIAF-style)',
  ['calculate_severity_index',
   'calculate_presence_gap',
   'load_3w_data',
   'calculate_population_in_need',
   'hotspot_analysis',
   'analyze_incident_trend',
   'forecast_trend',
   'import_jiaf_inputs',
   'record_jiaf_setup',
   'get_jiaf_setup',
   'compute_jiaf_preliminary',
   'record_jiaf_decisions',
   'get_jiaf_decisions',
   'finalize_jiaf_results',
   'compute_jiaf_patterns']),
 ('5. Allocation and prioritisation',
  ['calculate_mcda_ranking',
   'fetch_fts_funding_data',
   'generate_sector_coverage_report',
   'weighted_overlay_analysis',
   'calculate_allocation_envelope']),
 ('6. Anticipatory action',
  ['evaluate_forecast_trigger',
   'fetch_gdacs_disaster_alerts',
   'fetch_nasa_eonet_events',
   'fetch_usgs_earthquakes',
   'fetch_ucdp_conflict_events',
   'find_incident_reports',
   'search_fact_checks',
   'fetch_nasa_active_fires',
   'generate_situation_dashboard',
   'run_monitoring_workflow',
   'schedule_recurring_workflow',
   'stop_recurring_workflow',
   'list_scheduled_workflows']),
 ('Data quality and governance',
  ['check_pcode_uniqueness',
   'check_pcode_hierarchy',
   'validate_schema',
   'list_schema_contracts',
   'get_dataset_status',
   'set_dataset_status',
   'advance_dataset_status',
   'get_provenance_record',
   'write_provenance_sidecar',
   'set_layer_sensitivity',
   'get_layer_sensitivity',
   'generate_map_product_qa_checklist']),
 ('Reporting and products',
  ['generate_chart',
   'generate_html_dashboard',
   'generate_temporal_dashboard',
   'generate_spatial_report',
   'generate_report',
   'apply_humanitarian_look']),
 ('Engineering hydrology',
  ['parse_dms_location', 'assess_watershed_hydrology_request', 'calculate_rational_watershed_peak_flow'])]

TOOL_NEW_IN = {'aggregate_survey_indicator': '1.16.0-rc12',
 'analyze_critical_links': '1.16.0-rc13',
 'apply_humanitarian_look': '1.16.0-rc13',
 'apply_network_barriers': '1.16.0-rc12',
 'assess_watershed_hydrology_request': '1.16.0-rc12',
 'calculate_allocation_envelope': '1.16.0-rc13',
 'calculate_mcda_ranking': '1.16.0-rc12',
 'calculate_rational_watershed_peak_flow': '1.16.0-rc12',
 'design_sampling_frame': '1.16.0-rc12',
 'evaluate_forecast_trigger': '1.16.0-rc12',
 'generate_mapping_task_grid': '1.16.0-rc12',
 'import_humanitarian_table': '1.16.0-rc13',
 'parse_dms_location': '1.16.0-rc12',
 'import_jiaf_inputs': '1.16.0-rc14',
 'record_jiaf_setup': '1.16.0-rc14',
 'get_jiaf_setup': '1.16.0-rc14',
 'compute_jiaf_preliminary': '1.16.0-rc14',
 'record_jiaf_decisions': '1.16.0-rc14',
 'get_jiaf_decisions': '1.16.0-rc14',
 'finalize_jiaf_results': '1.16.0-rc14',
 'compute_jiaf_patterns': '1.16.0-rc14',
 'fetch_usgs_earthquakes': '1.16.0-rc35',
 'fetch_ucdp_conflict_events': '1.16.0-rc35',
 'find_incident_reports': '1.16.0-rc37',
 'search_fact_checks': '1.16.0-rc40'}


def tool_is_new(name):
    return TOOL_NEW_IN.get(name) in NEW_MARK_VERSIONS


def render_readme_table():
    """The README's humanitarian table rows, exactly as they must appear (tests compare)."""
    rows = []
    for title, tools in HUMANITARIAN_WORKFLOWS:
        cells = ", ".join(f"`{t}`" + (" (**new**)" if tool_is_new(t) else "") for t in tools)
        rows.append(f"| **{title}** | {cells} |")
    return rows
