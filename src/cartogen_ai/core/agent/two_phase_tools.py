"""The TWO_PHASE_TOOLS handlers: one function per tool, looked up by name from HANDLERS.

Why this module exists: they were 26 tool names behind `if name == ...` branches inside one 354-line method of the orchestrator (`_run_two_phase_tool`, which needed
a `# noqa: C901`), so no branch could be read, patched or tested without the other nineteen (code audit 2026-12-18, PLAN-101). Each handler keeps the
shape every branch had: the slow network step runs on the calling (worker) thread, and only the fast QGIS-touching steps go to the main thread
through `agent._run_current_turn_on_main_thread`, which refuses to run in a project that changed since the turn began. The handlers take the
orchestrator (`agent`) because they log success through it and need its main-thread bridge; they hold no state of their own.

A handler receives `filtered_args`: the model's arguments cut down to the tool's schema properties, with path arguments repaired. Every
schema property must be read or forwarded (tests/test_orchestrator_branches_forward_schema_arguments.py)."""
import contextlib

from ..logger import log_event


def second_surface_first_basin(basin_layer):
    """Main thread: the outlet record of a basin layer, for the second-surface check's download. ({'lat','lon'}, or {'error'})."""
    from qgis.core import QgsProject
    from .tools.watershed_second_surface import _first_basin
    first, err = _first_basin(QgsProject.instance(), basin_layer)
    return {"error": err} if err else first


def _remove_quietly(path):
    """Delete a temporary download; a file that is already gone or locked is not an error worth failing the tool for."""
    import os
    with contextlib.suppress(OSError):
        os.remove(path)


def _boundary_or_footprint_fetch(agent, name, filtered_args):
    """The humanitarian boundary/footprint fetches: background download, main-thread layer
    creation, then the temp file is removed whether or not layer creation worked."""
    from .tools import humanitarian_tools as ht
    # RM-C: always False here. A model call that meets a large file gets an Apply card back (humanitarian_tools.large_download_gate); only the
    # person's Apply reaches the registered function with confirmed=True. The schema no longer offers the flag, so the model cannot send it.
    large = False
    if name == "fetch_geoboundaries":
        fetch_result = ht.fetch_geoboundaries_network_phase(
            filtered_args.get("iso3", ""), filtered_args.get("admin_level", "ADM1"), large)
        add_phase = ht.add_geoboundaries_layer_main_thread_phase
    elif name == "fetch_hdx_admin_boundaries":
        fetch_result = ht.fetch_hdx_admin_boundaries_network_phase(
            filtered_args.get("iso3", ""), filtered_args.get("admin_level", "ADM1"), large)
        add_phase = ht.add_hdx_admin_boundaries_layer_main_thread_phase
    else:
        fetch_result = ht.fetch_building_footprints_network_phase(
            filtered_args.get("country_name", ""), filtered_args.get("bbox", []),
            filtered_args.get("max_features", 5000), large)
        add_phase = ht.add_building_footprints_layer_main_thread_phase
    try:
        res = agent._run_current_turn_on_main_thread(add_phase, fetch_result)
    finally:
        local_path = fetch_result.get("local_path")
        if local_path:
            _remove_quietly(local_path)
    agent._log_tool_success(name, filtered_args, res)
    return res


def _load_hdx_resource(agent, name, filtered_args):
    """load_hdx_resource: the HDX lookup and download on this (background) thread, the layer on the main thread, the temp file removed either way. `confirmed` is
    always False here: a large file gets an Apply card and only the person's Apply reaches the registered function with confirmed=True (same rule as the boundary fetches)."""
    from .tools import hdx_resource_tool as hr
    dataset, resource, layer_name = filtered_args.get("dataset", ""), filtered_args.get("resource"), filtered_args.get("layer_name")
    elsewhere_only = bool(filtered_args.get("elsewhere_only"))
    file_in_archive = filtered_args.get("file_in_archive")
    args = {"dataset": dataset, "resource": resource, "layer_name": layer_name, "elsewhere_only": elsewhere_only, "file_in_archive": file_in_archive}
    fetch_result = hr.load_hdx_resource_network_phase(dataset, resource, False, elsewhere_only)
    try:
        res = agent._run_current_turn_on_main_thread(lambda r: hr.add_hdx_resource_layer_main_thread_phase(r, layer_name, file_in_archive), fetch_result)
    finally:
        local_path = fetch_result.get("local_path") if isinstance(fetch_result, dict) else None
        if local_path:
            _remove_quietly(local_path)
    agent._log_tool_success("load_hdx_resource", args, res)
    return res


def _add_layer_from_path(agent, name, filtered_args):
    from .tools.vector_tools import _prefetch_url_to_temp, add_layer_from_path
    file_path = filtered_args.get("file_path", "")
    try:
        local_path, is_temp = _prefetch_url_to_temp(file_path)
    except Exception as e:
        return {"error": f"Download failed: {e}"}
    try:
        res = agent._run_current_turn_on_main_thread(
            # sublayer was left out of this call until 2026-10-28 (DEF-20): the schema offered it and the tool honoured it, but
            # this branch never forwarded it, so a named layer of a GeoPackage always opened as the first one.
            lambda a: add_layer_from_path(a["file_path"], a.get("layer_name"), a.get("source_label"), a.get("sublayer")),
            {"file_path": local_path, "layer_name": filtered_args.get("layer_name"),
             "source_label": file_path if is_temp else None, "sublayer": filtered_args.get("sublayer")},
        )
    finally:
        if is_temp:
            _remove_quietly(local_path)
    agent._log_tool_success(name, filtered_args, res)
    return res


def _extract_features_from_imagery(agent, name, filtered_args):
    # The model checkpoint is fetched here, on the background thread; only the inference and layer creation run on the
    # main thread (rc15/rc17 hand tests: the in-tool download froze QGIS for ~43 s).
    from .tools.imagery_extraction import ensure_checkpoint, extract_features_from_imagery
    checkpoint = ensure_checkpoint()
    if "error" in checkpoint:
        return checkpoint
    res = agent._run_current_turn_on_main_thread(
        lambda a: extract_features_from_imagery(**a), {**filtered_args, "model_path": checkpoint.get("path")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_worldpop_population(agent, name, filtered_args):
    from .tools.humanitarian_tools import (
        fetch_worldpop_population_network_phase, add_worldpop_population_layer_main_thread_phase,
        resolve_extent_bbox,
    )
    wp_bbox = filtered_args.get("bbox")
    if filtered_args.get("extent_layer") and wp_bbox is None:
        # Needs QgsProject, so it runs on the main thread before the (background) download.
        try:
            wp_bbox = agent._run_current_turn_on_main_thread(resolve_extent_bbox, filtered_args["extent_layer"])
        except ValueError as e:
            return {"error": str(e)}
    # Where a whole-country file is cached (F19 fallback); asks QgsProject, so it runs on the main thread.
    try:
        from .tools.humanitarian_tools import worldpop_cache_dir
        wp_cache_dir = agent._run_current_turn_on_main_thread(worldpop_cache_dir, None)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="worldpop_cache_dir", error_class=type(_exc).__name__, error=True)
        wp_cache_dir = None
    fetch_result = fetch_worldpop_population_network_phase(
        filtered_args.get("iso3", ""), filtered_args.get("year"), wp_bbox,
        bool(filtered_args.get("allow_whole_country")), wp_cache_dir,
    )
    # No cleanup here, deliberately -- unlike fetch_geoboundaries above,
    # the downloaded file must stay on disk for as long as the raster
    # layer exists (see add_worldpop_population_layer_main_thread_phase).
    res = agent._run_current_turn_on_main_thread(add_worldpop_population_layer_main_thread_phase, fetch_result)
    agent._log_tool_success(name, filtered_args, res)
    return res


def _load_stac_assets(agent, name, filtered_args):
    # PLAN-023 R3-2: the catalogue search and the window downloads run here on the worker thread; only the area lookup and the layer creation are
    # marshalled to the main thread (the same split as fetch_worldpop_population). `confirmed` is never in filtered_args (it is not in the tool's schema, so
    # a model cannot send it): a call from the model always ends in the preview card, and the person's Apply runs the registered function via execute_confirmed.
    from .tools import stac_load_tool as stac
    prepared = agent._run_current_turn_on_main_thread(lambda a: stac.prepare_request(a["layer_name"], a["bbox"]),
                                                     {"layer_name": filtered_args.get("layer_name"), "bbox": filtered_args.get("bbox")})
    if "error" in prepared:
        return prepared
    fetch_result = stac.load_stac_assets_network_phase(
        filtered_args.get("start_date"), filtered_args.get("end_date"), filtered_args.get("assets"), prepared["bbox"], prepared["folder"],
        filtered_args.get("max_cloud", 20), filtered_args.get("limit", 1), filtered_args.get("item_ids"), False)
    res = agent._run_current_turn_on_main_thread(stac.add_stac_layers_main_thread_phase, fetch_result)
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_nasa_active_fires(agent, name, filtered_args):
    from .tools.hazard_monitoring_tools import (
        fetch_nasa_active_fires_network_phase, add_nasa_active_fires_layer_main_thread_phase,
    )
    fetch_result = fetch_nasa_active_fires_network_phase(
        filtered_args.get("bbox"), filtered_args.get("days", 1), filtered_args.get("min_confidence", "nominal"),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_nasa_active_fires_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "NASA Active Fires")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_nasa_eonet_events(agent, name, filtered_args):
    from .tools.hazard_monitoring_tools import (
        fetch_nasa_eonet_events_network_phase, add_nasa_eonet_events_layer_main_thread_phase,
    )
    fetch_result = fetch_nasa_eonet_events_network_phase(
        filtered_args.get("bbox"), filtered_args.get("category"),
        filtered_args.get("days", 20), filtered_args.get("status", "open"),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_nasa_eonet_events_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "NASA EONET Events")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _generate_situation_dashboard(agent, name, filtered_args):
    # The three source fetches run here on the worker thread; only the layer steps and the HTML write go to the main thread
    # (the dashboard used to run whole on the GUI thread: three sequential HTTP fetches).
    from .tools.hazard_monitoring_tools import (
        generate_situation_dashboard_network_phase, build_situation_dashboard_main_thread_phase,
    )
    fetched = generate_situation_dashboard_network_phase(
        filtered_args.get("bbox"), filtered_args.get("include_fires", True),
        filtered_args.get("include_eonet", True), filtered_args.get("include_disasters", True),
        filtered_args.get("include_earthquakes", True),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: build_situation_dashboard_main_thread_phase(a["fetched"], a["output_path"], a["title"]),
        {"fetched": fetched, "output_path": filtered_args.get("output_path"), "title": filtered_args.get("title")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _find_incident_reports(agent, name, filtered_args):
    from .tools.incident_search_tools import (
        find_incident_reports_network_phase, add_incident_reports_layer_main_thread_phase,
    )
    fetch_result = find_incident_reports_network_phase(
        filtered_args.get("country"), filtered_args.get("bbox"), filtered_args.get("days", 30),
        filtered_args.get("sources"), filtered_args.get("max_reports", 200),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_incident_reports_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "Incident reports")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_usgs_earthquakes(agent, name, filtered_args):
    from .tools.event_data_tools import (
        fetch_usgs_earthquakes_network_phase, add_usgs_earthquakes_layer_main_thread_phase,
    )
    fetch_result = fetch_usgs_earthquakes_network_phase(
        filtered_args.get("bbox"), filtered_args.get("days", 7),
        filtered_args.get("min_magnitude", 4.5), filtered_args.get("max_events", 1000),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_usgs_earthquakes_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "USGS Earthquakes")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _load_copernicus_ems_activation(agent, name, filtered_args):
    from .tools.copernicus_ems_tools import add_ems_layers_main_thread_phase, load_copernicus_ems_activation_network_phase
    fetch_result = load_copernicus_ems_activation_network_phase(filtered_args.get("code"), filtered_args.get("product_type"), filtered_args.get("include_vectors", True))
    res = agent._run_current_turn_on_main_thread(lambda a: add_ems_layers_main_thread_phase(a["fetch_result"], a["layer_prefix"]),
                                                {"fetch_result": fetch_result, "layer_prefix": filtered_args.get("layer_prefix")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_usgs_gauges(agent, name, filtered_args):
    from .tools.us_hydrology_data_tools import add_gauges_layer_main_thread_phase, fetch_usgs_gauges_network_phase
    fetch_result = fetch_usgs_gauges_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 20))
    res = agent._run_current_turn_on_main_thread(lambda a: add_gauges_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_usgs_basin_outline(agent, name, filtered_args):
    from .tools.us_hydrology_data_tools import add_basin_outline_layer_main_thread_phase, fetch_usgs_basin_outline_network_phase
    fetch_result = fetch_usgs_basin_outline_network_phase(filtered_args.get("site_no"))
    res = agent._run_current_turn_on_main_thread(lambda a: add_basin_outline_layer_main_thread_phase(a["fetch_result"], a["layer_name"], a["compare_with"]),
                                                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name"), "compare_with": filtered_args.get("compare_with")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_national_stream_network(agent, name, filtered_args):
    from .tools.national_stream_tools import add_stream_layer_main_thread_phase, fetch_national_stream_network_network_phase, national_cache_dir
    cache_dir = agent._run_current_turn_on_main_thread(lambda a: national_cache_dir(), {})
    fetch_result = fetch_national_stream_network_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 20), cache_dir)
    res = agent._run_current_turn_on_main_thread(lambda a: add_stream_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _check_watershed_second_surface(agent, name, filtered_args):
    from .tools.watershed_second_surface import check_main_thread_phase, check_network_phase
    first = agent._run_current_turn_on_main_thread(lambda a: second_surface_first_basin(a["basin_layer"]), {"basin_layer": filtered_args.get("basin_layer")})
    if isinstance(first, dict) and first.get("error"):
        agent._log_tool_success(name, filtered_args, first)
        return first
    fetch_result = check_network_phase(first["lat"], first["lon"], filtered_args.get("radius_km", 30))      # the tile download runs on this (worker) thread
    res = agent._run_current_turn_on_main_thread(lambda a: check_main_thread_phase(a["fetch_result"], a["basin_layer"]),
                                                {"fetch_result": fetch_result, "basin_layer": filtered_args.get("basin_layer")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_dem(agent, name, filtered_args):
    from .tools.dem_tools import dem_download, dem_finish, dem_prepare
    prep = agent._run_current_turn_on_main_thread(
        lambda a: dem_prepare(a["layer_name"], a["west"], a["south"], a["east"], a["north"], a["lat"], a["lon"], a["radius_km"], a["output_path"]),
        {"layer_name": filtered_args.get("layer_name"), "west": filtered_args.get("west"), "south": filtered_args.get("south"), "east": filtered_args.get("east"),
         "north": filtered_args.get("north"), "lat": filtered_args.get("lat"), "lon": filtered_args.get("lon"), "radius_km": filtered_args.get("radius_km"),
         "output_path": filtered_args.get("output_path")})
    dl = dem_download(prep)          # the tile download runs on this (worker) thread, not the GUI thread
    res = agent._run_current_turn_on_main_thread(lambda a: dem_finish(a["prep"], a["dl"], a["output_name"]),
                                                {"prep": prep, "dl": dl, "output_name": filtered_args.get("output_name")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_worldcover(agent, name, filtered_args):
    from .tools.land_soil_data_tools import worldcover_download, worldcover_finish, worldcover_prepare
    prep = agent._run_current_turn_on_main_thread(lambda a: worldcover_prepare(a["lat"], a["lon"], a["radius_km"], a["mask_layer"], a["output_path"]),
                                                 {"lat": filtered_args.get("lat"), "lon": filtered_args.get("lon"), "radius_km": filtered_args.get("radius_km"),
                                                  "mask_layer": filtered_args.get("mask_layer"), "output_path": filtered_args.get("output_path")})
    dl = worldcover_download(prep)          # the tile download runs on this (worker) thread, not the GUI thread
    res = agent._run_current_turn_on_main_thread(lambda a: worldcover_finish(a["prep"], a["dl"], a["mask_layer"], a["output_name"]),
                                                {"prep": prep, "dl": dl, "mask_layer": filtered_args.get("mask_layer"), "output_name": filtered_args.get("output_name")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_nhd_flowlines(agent, name, filtered_args):
    from .tools.us_hydrology_data_tools import add_flowlines_layer_main_thread_phase, fetch_nhd_flowlines_network_phase
    fetch_result = fetch_nhd_flowlines_network_phase(filtered_args.get("lat"), filtered_args.get("lon"), filtered_args.get("radius_km", 10),
                                                     filtered_args.get("include_canals", False), filtered_args.get("include_artificial_paths", True))
    res = agent._run_current_turn_on_main_thread(lambda a: add_flowlines_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
                                                {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name")})
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_hapi_data(agent, name, filtered_args):
    from .tools.hapi_tools import add_hapi_layer_main_thread_phase, fetch_hapi_data_network_phase
    fetch_result = fetch_hapi_data_network_phase(
        filtered_args.get("theme"), filtered_args.get("country"), filtered_args.get("admin_level", 1), filtered_args.get("start_date"),
        filtered_args.get("end_date"), filtered_args.get("commodity"),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_hapi_layer_main_thread_phase(a["fetch_result"], a["layer_name"], a["boundary_layer"], a["boundary_code_field"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name"), "boundary_layer": filtered_args.get("boundary_layer"),
         "boundary_code_field": filtered_args.get("boundary_code_field")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_ucdp_conflict_events(agent, name, filtered_args):
    from .tools.event_data_tools import (
        fetch_ucdp_conflict_events_network_phase, add_ucdp_conflict_events_layer_main_thread_phase,
    )
    fetch_result = fetch_ucdp_conflict_events_network_phase(
        filtered_args.get("country"), filtered_args.get("bbox"), filtered_args.get("start_date"),
        filtered_args.get("end_date"), filtered_args.get("min_deaths", 0), filtered_args.get("max_events", 1000),
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_ucdp_conflict_events_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "UCDP Conflict Events")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _fetch_gdacs_disaster_alerts(agent, name, filtered_args):
    from .tools.hazard_monitoring_tools import (
        fetch_gdacs_disaster_alerts_network_phase, add_gdacs_disaster_alerts_layer_main_thread_phase,
    )
    fetch_result = fetch_gdacs_disaster_alerts_network_phase(
        filtered_args.get("bbox"), filtered_args.get("min_alert_level", "Orange"),
        # country was dropped here, so a "Yemen" request fetched the whole world (1.18.4 smoke N7c and A7: 86 alerts, none in Yemen);
        # the function itself has filtered by country since 2026-09-15, but this two-phase path never passed it on.
        filtered_args.get("country"),
        filtered_args.get("days"),      # smoke run D1: "last week" was ignored because this two-phase path never passed a date range on either
    )
    res = agent._run_current_turn_on_main_thread(
        lambda a: add_gdacs_disaster_alerts_layer_main_thread_phase(a["fetch_result"], a["layer_name"]),
        {"fetch_result": fetch_result, "layer_name": filtered_args.get("layer_name", "GDACS Disaster Alerts")},
    )
    agent._log_tool_success(name, filtered_args, res)
    return res


def _gemini_grounded_search(agent, name, filtered_args):
    # Reversed order vs the other two-phase tools: the QGIS-touching part
    # (reading provider/model/credential from QgsSettings/QgsAuthManager)
    # is fast and goes first on the main thread; the slow network call
    # to Gemini goes second, on the calling (background) thread.
    from .tools.system_tools import resolve_gemini_search_config
    from ...infrastructure.providers.gemini import grounded_search
    config = agent._run_current_turn_on_main_thread(lambda _: resolve_gemini_search_config(), None)
    if "error" in config:
        return config
    return grounded_search(config["api_key"], filtered_args.get("query", ""), model=config["model"])


def _openai_grounded_search(agent, name, filtered_args):
    # Same two-phase split as gemini_grounded_search above.
    from .tools.system_tools import resolve_openai_search_config
    from ...infrastructure.providers.openai import grounded_search
    config = agent._run_current_turn_on_main_thread(lambda _: resolve_openai_search_config(), None)
    if "error" in config:
        return config
    return grounded_search(config["api_key"], filtered_args.get("query", ""))


def _ingest_osm_features(agent, name, filtered_args):
    from .tools.humanitarian_tools import (
        add_osm_layer_main_thread_phase, ingest_osm_features_network_phase, osm_fallback_context,
    )
    osm_context = agent._run_current_turn_on_main_thread(lambda a: osm_fallback_context(), {})          # QGIS values read here, on the main thread; the worker below must not touch them
    fetch_result = ingest_osm_features_network_phase(
        key=filtered_args.get("key", ""),
        value=filtered_args.get("value", ""),
        bbox=filtered_args.get("bbox"),
        center_lat=filtered_args.get("center_lat"),
        center_lon=filtered_args.get("center_lon"),
        radius_km=filtered_args.get("radius_km"),
        layer_name=filtered_args.get("layer_name"),
        context=osm_context,
    )
    try:
        res = agent._run_current_turn_on_main_thread(add_osm_layer_main_thread_phase, fetch_result)
    finally:
        local_path = fetch_result.get("local_path")
        if local_path and not fetch_result.get("keep_local_file"):
            _remove_quietly(local_path)
    agent._log_tool_success(name, filtered_args, res)
    return res


HANDLERS = {
    "fetch_geoboundaries": _boundary_or_footprint_fetch,
    "fetch_hdx_admin_boundaries": _boundary_or_footprint_fetch,
    "fetch_building_footprints": _boundary_or_footprint_fetch,
    "load_hdx_resource": _load_hdx_resource,
    "add_layer_from_path": _add_layer_from_path,
    "extract_features_from_imagery": _extract_features_from_imagery,
    "fetch_worldpop_population": _fetch_worldpop_population,
    "load_stac_assets": _load_stac_assets,
    "fetch_nasa_active_fires": _fetch_nasa_active_fires,
    "fetch_nasa_eonet_events": _fetch_nasa_eonet_events,
    "generate_situation_dashboard": _generate_situation_dashboard,
    "find_incident_reports": _find_incident_reports,
    "fetch_usgs_earthquakes": _fetch_usgs_earthquakes,
    "load_copernicus_ems_activation": _load_copernicus_ems_activation,
    "fetch_usgs_gauges": _fetch_usgs_gauges,
    "fetch_usgs_basin_outline": _fetch_usgs_basin_outline,
    "fetch_national_stream_network": _fetch_national_stream_network,
    "check_watershed_second_surface": _check_watershed_second_surface,
    "fetch_dem": _fetch_dem,
    "fetch_worldcover": _fetch_worldcover,
    "fetch_nhd_flowlines": _fetch_nhd_flowlines,
    "fetch_hapi_data": _fetch_hapi_data,
    "fetch_ucdp_conflict_events": _fetch_ucdp_conflict_events,
    "fetch_gdacs_disaster_alerts": _fetch_gdacs_disaster_alerts,
    "gemini_grounded_search": _gemini_grounded_search,
    "openai_grounded_search": _openai_grounded_search,
    "ingest_osm_features": _ingest_osm_features,
}


def run(agent, name, filtered_args):
    """Run the two-phase tool `name`; an unknown name is an error result, not an exception."""
    handler = HANDLERS.get(name)
    if handler is None:
        return {"error": f"Unknown two-phase tool: {name}"}
    return handler(agent, name, filtered_args)
