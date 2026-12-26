"""
Humanitarian Data Discovery & Fetch Tools for Cartogen AI.
Interacts with Humanitarian Data Exchange (HDX), OSM Overpass API, geoBoundaries,
and Microsoft's Global ML Building Footprints.
"""

import os
import re
import json
import math
import urllib.request
from ...net import urlopen as _qgis_urlopen
from ... import net as _net
import urllib.parse
import urllib.error
from datetime import date
from ... import _chunked as _ck
from .registry import register_tool
from ...logger import log_event
from ._cache_utils import TTLCache
from ._urllib_retry import urlopen_with_retry
from ._qgis_enum_compat import resolve_qgis_enum
from .. import coordinates as _coords
# SSRF protection (vector_tools.py's add_layer_from_path/_prefetch_url_to_temp already has
# this, adversarially tested -- confirmed loopback/private/link-local/metadata addresses and
# unsafe redirect targets are rejected before any bytes are fetched). Found missing here
# entirely during a 2026-09-13 security audit (SEC-001): every function in this file that
# does a SECOND fetch using a URL taken from a FIRST API response's own body (HDX's
# resources[].url, geoBoundaries' gjDownloadURL, the Bing tile index's Url column, WorldPop's
# files[0]) was fetching that second URL with plain urllib.request.urlopen -- no hostname/IP
# validation, no redirect re-checking -- even though every one of those first responses is
# genuinely external, third-party-published content. Reused here rather than duplicated.
from .vector_tools import _is_safe_url, _build_safe_opener
import contextlib
from ...net import build_request as _net_build_request
from ...net import (
    MAX_DOWNLOAD_BYTES, gunzip_capped as _gunzip_capped, read_capped as _read_capped, zip_member_capped as _zip_member_capped,
)

def _cleanup_cached_local_path(key, value):
    """TTLCache on_evict callback (SEC-004, 2026-09-14 audit): several of this file's cached
    results carry local_path, a real temp file on disk (fetch_geoboundaries_network_phase,
    fetch_hdx_admin_boundaries_network_phase, fetch_worldpop_population_network_phase) --
    deliberately kept alive while the cache entry is live, so a repeat call within the TTL
    window reuses the already-downloaded file instead of re-fetching (see each function's own
    "never-deleted temp file" comments). Once the cache entry itself expires or is replaced,
    nothing else references that path any more, so it's safe to delete here. Not every cached
    value has a local_path (the tile-index CSV, location lookups, etc. don't) -- silently a
    no-op for those. Deliberately does NOT touch a fresh call's OWN new local_path (that's a
    different dict, only the evicted OLD one is passed in here).

    R03 (1.20.1): "nothing else references that path" was wrong for WorldPop. Its local_path IS the file the raster layer reads (the add phase
    keeps it on purpose), including the whole-country raster kept in <project>/data/00_raw/worldpop, so the first lookup after the 30-minute
    expiry deleted a layer's data and, if the re-download then failed, the file was gone for good (probe: a simulated expiry deleted the file).
    Two rules now, either one enough to keep the file: an entry whose result says layer_reads_local_path is never cleaned, and nothing outside
    the system temporary folder is ever deleted by a cache."""
    if not isinstance(value, dict) or value.get("layer_reads_local_path"):
        return
    local_path = value.get("local_path")
    if not local_path or not os.path.exists(local_path) or not _inside_temp_folder(local_path):
        return
    with contextlib.suppress(OSError):
        os.remove(local_path)


def _inside_temp_folder(path, temp_dir=None):
    """True when `path` is inside the system temporary folder (symlinks resolved). Pure apart from realpath."""
    import tempfile
    root = os.path.normcase(os.path.realpath(temp_dir or tempfile.gettempdir()))
    target = os.path.normcase(os.path.realpath(str(path)))
    return target.startswith(root + os.sep)


# Session-scoped cache for repeated identical lookups -- HDX/OSM/geoBoundaries
# data doesn't change minute-to-minute, so a re-query with the same arguments
# within a session (e.g. the model double-checking something) costs nothing.
_LOOKUP_CACHE = TTLCache(ttl_seconds=1800, on_evict=_cleanup_cached_local_path)


def _layer_owned_copy(local_path, layer_name):
    """Copy a downloaded temporary file into the kept-downloads folder and return the copy's path for the layer to read, or None when the copy
    could not be made (the caller then fails, see _kept_downloads.KEEP_FAILED).

    BUG-2026-12-24-1 (docs-example runs, QGIS 4.2.2 on Linux, GitHub runs 51478609259 and 51482665451): the boundary, footprint and OSM fetches built the layer on the
    temporary download and the caller then deleted that file. On Linux the open handle kept the first draw working; once OGR reopened the source the file was gone,
    so the map and a print layout made from the layer came out empty while the layer still reported its feature count. On Windows the delete of an open file fails
    quietly, which is why the Windows runs never showed it. The callers keep deleting their temporary file (it is also what the lookup cache tracks); the layer reads
    this copy instead, named after the layer so a report footer names a readable file.

    R01/N3 (1.20.1): a failed copy used to return `local_path`, the very file the caller deletes next, so the layer still lost its data. It now
    returns None. The copy also moved from the OS temporary folder to the kept-downloads folder (see _kept_downloads.kept_downloads_root)."""
    from . import _kept_downloads as kd
    ext = os.path.splitext(str(local_path))[1] or ".geojson"
    kept, _reason = kd.keep_file(local_path, layer_name, ext=ext)     # keep_file logs the failure (error class only, no path)
    return kept


def _drop_owned_copy(path, local_path):
    """Remove the kept copy again when the layer could not be made from it (only the copy, never the caller's file)."""
    if path and path != local_path:
        from . import _kept_downloads as kd
        kd.drop_kept(path)


def _keep_failed(suffix=""):
    """The reply when a downloaded file could not be kept for its layer (R01): nothing is added, and the reason says why."""
    from . import _kept_downloads as kd
    return {"error": kd.KEEP_FAILED + suffix}


try:
    from qgis.core import (
        QgsProject, QgsVectorLayer, QgsFeature, QgsGeometry, QgsPointXY,
        QgsPalLayerSettings, QgsTextFormat, QgsTextBackgroundSettings,
        QgsVectorLayerSimpleLabeling, QgsSymbol, QgsSingleSymbolRenderer,
        QgsRasterLayer, QgsCoordinateTransform, QgsCoordinateReferenceSystem,
    )
    from qgis.PyQt.QtGui import QColor
    QGIS_AVAILABLE = True
    # QGIS 4.x/Qt6 scopes this under QgsTextBackgroundSettings.ShapeType.
    # ShapeRectangle; QGIS 3.x/Qt5 exposes it flat. Resolved once here rather
    # than assuming one form -- see _qgis_enum_compat.py.
    _SHAPE_RECTANGLE = resolve_qgis_enum(QgsTextBackgroundSettings, "ShapeType", "ShapeRectangle")
except ImportError:
    QGIS_AVAILABLE = False
    _SHAPE_RECTANGLE = None

# rc40/rc41 hand test (Jordan ADM1): after both boundary downloads failed the model drew 12 governorate capitals from memory and titled the
# reply "Jordan ADM1 Layer Created". Points are not boundaries, and positions from memory are unverified. The tool result itself says so,
# because that is the text the model reads at the moment it decides what to do next.
BOUNDARY_NO_SUBSTITUTE = (" Do NOT substitute anything for the missing boundaries: do not draw points, capitals or polygons from coordinates you "
                          "remember, and do not title the reply as if a boundary layer was created. Tell the user the download failed and why, and "
                          "offer to try the other source or to load a boundary file they already have (add_layer_from_path).")


# Hosts whose files load_hdx_resource may fetch (kept in step with hdx_resource_tool.HDX_FILE_HOST / HOT_EXPORT_HOST; tests/test_hdx_resource_tool.py checks they agree).
_HDX_FETCH_HOSTS = ("data.humdata.org", "production-raw-data-api.s3.amazonaws.com")


def _hosted_url(url):
    """True when `url` is an https file address on a host load_hdx_resource may fetch from (HDX or HOT's export bucket). Exact host match, so look-alikes fail. Pure."""
    try:
        parsed = urllib.parse.urlparse(str(url or ""))
        return parsed.scheme == "https" and (parsed.hostname or "").lower() in _HDX_FETCH_HOSTS and not parsed.username and parsed.port in (None, 443)
    except ValueError:
        return False


@register_tool("search_hdx_datasets", "Search Humanitarian Data Exchange (HDX) for datasets by query. Results are ranked: each has a score and plain reasons about its licence "
               "(open, none stated, not open), how recently it changed and whether it lists the country asked for and has a usable file. Pass country (name or ISO3) to prefer data sets about it.",
               {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}, "country": {"type": "string", "description": "Optional country name or ISO3 code; data sets that list it rank higher."}}, "required": ["query"]})
def search_hdx_datasets(query: str, limit: int = 5, country: str | None = None):
    """Queries HDX CKAN API for spatial/humanitarian datasets, then ranks what came back (dataset_ranking.py)."""
    cache_key = ("hdx", query, limit, country)
    cached = _LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    encoded = urllib.parse.quote(query)
    try:
        want = max(1, int(limit))
    except (TypeError, ValueError):
        want = 5
    fetch_rows = min(50, max(want, want * 3))       # rank a wider list, then keep the best `want`
    url = f"https://data.humdata.org/api/3/action/package_search?q={encoded}&rows={fetch_rows}"

    try:
        req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _qgis_urlopen(req, timeout=15) as response:
            data = json.loads(_read_capped(response).decode())
            results = data.get("result", {}).get("results", [])
            from .. import dataset_ranking
            output = []
            for item in dataset_ranking.rank(results, country=country, query=query)[:want]:
                resources = [
                    {"id": r.get("id"), "name": r.get("name"), "format": r.get("format"), "size_bytes": r.get("size"), "last_modified": r.get("last_modified"),
                     "hdx_hosted": _hosted_url(r.get("url")),
                     # A file HDX hosts never gets its address shown to the model (rc21 run, row C30: the reply quoted it); load_hdx_resource reads it from HDX's own record.
                     # A link to another site is the one address that is given, so the person can open it themselves.
                     **({} if _hosted_url(r.get("url")) else {"url": r.get("url")})}
                    for r in item.get("resources", [])
                    if (r.get("format") or "").lower() in ("geojson", "csv", "shp", "zip", "kml", "gpkg", "geotiff", "xlsx", "zipped shapefile", "geopackage")
                ]
                output.append({
                    "title": item.get("title"),
                    "name": item.get("name"),
                    "organization": (item.get("organization") or {}).get("title"),
                    "spatial": item.get("subnational") or (item.get("groups") or [{}])[0].get("title"),
                    "resources": resources,
                    "licence": item["ranking"]["licence"],
                    "months_since_change": item["ranking"]["months_since_change"],
                    "score": item["ranking"]["score"],
                    "why": item["ranking"]["why"],
                })
            result = {"success": True, "query": query, "datasets": output,
                      "ranking_note": "Ranked by licence, recency and coverage from the data set's own HDX record; the file was not opened and the licence was not checked beyond what HDX lists.",
                      "next_step": "To put one of these on the map call load_hdx_resource with the dataset's name (and a resource id or name if you want a particular file); do not pass file URLs."}
            _LOOKUP_CACHE.set(cache_key, result)
            return result
    except Exception as e:
        return {"error": f"HDX query failed: {e}"}


def _fts_request(url):
    req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
    with _qgis_urlopen(req, timeout=15) as response:
        return json.loads(_read_capped(response).decode())


@register_tool(
    "fetch_fts_funding_data",
    "Fetch humanitarian funding data from OCHA's Financial Tracking Service (FTS) for a country's "
    "response plan -- requirements, funding received, coverage percentage, and the funding gap. "
    "If year/plan_id are omitted, auto-selects the most recent plan and reports that it did so; if "
    "more than one plan matches (a country can run several concurrent plans in the same year, e.g. "
    "a regional migrant response alongside the main response plan), returns the candidate list "
    "instead of guessing which one you meant -- call again with plan_id set to one of those. "
    "Funding figures are a live snapshot from FTS, not a final/certain total -- state that when "
    "presenting them, the same way you would any other point-in-time data.",
    {
        "type": "object",
        "properties": {
            "country_iso3": {"type": "string", "description": "3-letter ISO country code, e.g. 'YEM'."},
            "year": {"type": "integer", "description": "Response plan year, e.g. 2024. Omit to auto-select the most recent."},
            "plan_id": {"type": "integer", "description": "A specific FTS plan ID (from a prior call's plan list) to fetch directly."},
        },
        "required": ["country_iso3"],
    },
)
def fetch_fts_funding_data(country_iso3, year=None, plan_id=None):
    country_iso3 = (country_iso3 or "").strip().upper()
    if len(country_iso3) != 3 or not country_iso3.isalpha():
        return {"error": "country_iso3 must be a 3-letter ISO country code, e.g. 'YEM'."}

    cache_key = ("fts", country_iso3, year, plan_id)
    cached = _LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    try:
        auto_selected = False
        if plan_id is None:
            plans_data = _fts_request(f"https://api.hpc.tools/v1/public/plan/country/{country_iso3}")
            plans = plans_data.get("data", [])
            if not plans:
                return {"error": f"No FTS response plans found for '{country_iso3}' -- check the ISO3 code is correct."}

            if year:
                matches = [p for p in plans if str(year) in [str(y.get("year")) for y in p.get("years", [])]]
                if not matches:
                    return {"error": f"No FTS response plans found for {country_iso3} in {year}."}
            else:
                latest_year = max(
                    (int(y.get("year")) for p in plans for y in p.get("years", []) if y.get("year")),
                    default=None,
                )
                if latest_year is None:
                    return {"error": f"Could not determine plan years for {country_iso3} from FTS."}
                matches = [p for p in plans if str(latest_year) in [str(y.get("year")) for y in p.get("years", [])]]
                auto_selected = True

            if len(matches) > 1:
                candidates = [
                    {
                        "plan_id": p.get("id"),
                        "name": p.get("planVersion", {}).get("name"),
                        "years": [y.get("year") for y in p.get("years", [])],
                    }
                    for p in matches
                ]
                return {
                    "status": "PLAN_SUGGESTION",
                    "message": (
                        f"{len(matches)} matching FTS plans found for {country_iso3}"
                        + (f" in {year}" if year else " in the most recent year")
                        + " -- call again with plan_id set to one of these."
                    ),
                    "plans": candidates,
                }

            plan = matches[0]
            resolved_plan_id = plan.get("id")
            requirements = plan.get("revisedRequirements") or plan.get("origRequirements")
            plan_name = plan.get("planVersion", {}).get("name")
        else:
            resolved_plan_id = plan_id
            plan_data = _fts_request(f"https://api.hpc.tools/v1/public/plan/id/{plan_id}")
            plan = plan_data.get("data", {})
            if not plan:
                return {"error": f"No FTS plan found with id {plan_id}."}
            requirements = plan.get("revisedRequirements") or plan.get("origRequirements")
            plan_name = plan.get("planVersion", {}).get("name")

        if not requirements:
            return {"error": f"FTS plan {resolved_plan_id} has no requirements figure on record."}

        flow_data = _fts_request(f"https://api.hpc.tools/v1/public/fts/flow?planId={resolved_plan_id}")
        funding_received = flow_data.get("data", {}).get("incoming", {}).get("fundingTotal")
        if funding_received is None:
            return {"error": f"Could not read a funding total from FTS for plan {resolved_plan_id} -- the API response shape may have changed."}

        gap = requirements - funding_received
        coverage_percent = round((funding_received / requirements) * 100, 1)

        result = {
            "success": True,
            "country_iso3": country_iso3,
            "plan_id": resolved_plan_id,
            "plan_name": plan_name,
            "requirements_usd": requirements,
            "funding_received_usd": funding_received,
            "gap_usd": gap,
            "coverage_percent": coverage_percent,
            "auto_selected_plan": auto_selected,
            "source": "OCHA Financial Tracking Service (fts.unocha.org), live snapshot",
        }
        _LOOKUP_CACHE.set(cache_key, result)
        return result
    except Exception as e:
        return {"error": f"fetch_fts_funding_data failed: {e}"}


@register_tool("fetch_osm_features", "Fetch OpenStreetMap vector features via Overpass API for a bounding box.", {"type": "object", "properties": {"key": {"type": "string"}, "value": {"type": "string"}, "bbox": {"type": "array", "items": {"type": "number"}}}, "required": ["key", "value", "bbox"]})
def fetch_osm_features(key: str, value: str, bbox: list):
    """Fetches OSM features (e.g. key='amenity', value='hospital', bbox=[min_lat, min_lon, max_lat, max_lon])."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return {"error": "bbox must be list of 4 numbers [south, west, north, east]"}
    # The four values go straight into the Overpass query text below, so each must be a real number (a string there is query injection).
    box, box_error = _osm_bbox(bbox, None, None, None)
    if box_error:
        return {"error": box_error}
    bbox = list(box)

    cache_key = ("osm", key, value, tuple(bbox))
    cached = _LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    s, w, n, e = bbox
    # Escape key and value strings for Overpass QL string literal safety
    clean_key = re.sub(r'[^a-zA-Z0-9_:-]', '', key)
    clean_value = value.replace('\\', '\\\\').replace('"', '\\"')

    overpass_ql = f'[out:json][timeout:25];(node["{clean_key}"="{clean_value}"]({s},{w},{n},{e});way["{clean_key}"="{clean_value}"]({s},{w},{n},{e}););out body;>;out skel qt;'
    url = "https://overpass-api.de/api/interpreter"

    try:
        req = _net_build_request(url, data=overpass_ql.encode('utf-8'), headers={'User-Agent': 'QGIS-AI-Assistant'})
        # 30s, not the usual 15s -- the query itself requests a 25s server-side
        # budget ([timeout:25] above), so a client timeout below that would abort
        # legitimate slow-but-still-running queries before the server's own limit.
        with _qgis_urlopen(req, timeout=30) as response:
            res_json = json.loads(_read_capped(response).decode())
            elements = res_json.get("elements", [])
            nodes = [el for el in elements if el.get("type") == "node"]

            features_summary = []
            for node in nodes[:50]:
                tags = node.get("tags", {})
                features_summary.append({
                    "id": node.get("id"),
                    "name": tags.get("name", "Unnamed"),
                    "lat": node.get("lat"),
                    "lon": node.get("lon"),
                    "tags": tags,
                })

            result = {
                "success": True,
                "key": key,
                "value": value,
                "feature_count": len(nodes),
                "samples": features_summary,
            }
            _LOOKUP_CACHE.set(cache_key, result)
            return result
    except Exception as e:
        return {"error": f"Overpass API request failed: {e}"}


_OSM_LINEAR_KEYS = frozenset({"highway", "railway", "waterway", "aerialway"})
_OVERPASS_RETRIES = 3            # 4 attempts in total (the whole budget when the backup servers are switched off)
_OVERPASS_RETRIES_WITH_BACKUPS = 1   # 2 attempts on the main server, then the backups: 4 attempts of 35 s plus waits made ~158 s before the first backup, matching the 90-124 s waits that ended in failure on 2026-11-01; 2 attempts bring it to ~73 s
_OVERPASS_BACKOFF_SECONDS = 3.0  # waits of 3, 6 and 9 s between them
# Public community Overpass servers tried once each, in order, after the main server has failed with a transient error (DEF-7: the owner's
# Taiz runs on 2026-11-01 waited about 90 to 124 s on the main server and then failed). UNVERIFIED: the sandbox that wrote this could not
# reach either host (40 s timeouts), and an earlier check (2026-09-24, comment in ingest_osm_features_network_phase) found some public
# mirrors slow or failing TLS, so whether these two help is for the owner's machine to show. They receive the same area-of-interest query
# the main server does; the setting below turns them off.
_OVERPASS_MAIN_URL = "https://overpass-api.de/api/interpreter"      # a module constant so tests/test_overpass_fallback_http.py can point it at a local server
_OVERPASS_MIRRORS = (
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)


def osm_fallback_context():
    """MAIN THREAD. Everything the OSM network phase needs from QGIS, read up front as plain values: the local data folder (which reads the saved project's folder), the names of the layers in the project
    (used as country hints) and the backup-server setting. The network phase runs on a worker thread, where QgsProject and QgsSettings must not be touched (audit 2026-12-09, AUD-02: the fallback walked
    QgsProject.instance().mapLayers() from the worker, which can crash QGIS if a layer is removed meanwhile)."""
    ctx = {"cache_dir": None, "layer_names": [], "mirrors": True}
    if not QGIS_AVAILABLE:
        return ctx
    try:
        from .. import local_data_loader
        ctx["cache_dir"] = local_data_loader.data_dir()
        from qgis.core import QgsProject
        ctx["layer_names"] = [lyr.name() for lyr in QgsProject.instance().mapLayers().values()]
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="osm_fallback_context", error_class=type(_exc).__name__, error=True)
    ctx["mirrors"] = _overpass_mirrors_enabled()
    return ctx


def _overpass_mirrors_enabled():
    """True unless the user turned mirrors off (Settings > backup map-data servers; QgsSettings cartogen_ai/overpass_mirrors, default on). Outside QGIS: on."""
    if not QGIS_AVAILABLE:
        return True
    try:
        from qgis.core import QgsSettings

        from ....infrastructure.settings_keys import SETTINGS_OVERPASS_MIRRORS
        return bool(QgsSettings().value(SETTINGS_OVERPASS_MIRRORS, True, type=bool))
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_overpass_mirrors_enabled", error_class=type(_exc).__name__, error=True)
        return True


def _is_transient_overpass_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (429, 502, 503, 504)
    return isinstance(error, (TimeoutError, urllib.error.URLError))


def _osm_feature(elem, clean_key, clean_value, geometry):
    tags = elem.get("tags", {})
    feature_name = tags.get("name:en") or tags.get("name") or tags.get("operator") or f"{clean_key}_{elem.get('id')}"
    props = {
        "id": elem.get("id"),
        "osm_type": elem.get("type"),
        "name": str(feature_name),
        clean_key: str(tags.get(clean_key, clean_value)),
    }
    for k, v in tags.items():
        if k not in props and isinstance(v, (str, int, float, bool)):
            props[k] = v
    return {"type": "Feature", "geometry": geometry, "properties": props}


def _fallback_to_local_osm_extract(key: str, value: str, bbox: list | None = None,  # noqa: C901  (a linear chain of fallbacks; splitting it is a separate change)
                                  center_lat: float | None = None, center_lon: float | None = None,
                                  layer_name: str | None = None, context: dict | None = None) -> dict | None:
    """Finds cached Geofabrik OSM extract or shapefiles on disk for the query area. `context` is osm_fallback_context() read on the main thread; without it (a direct call from the main thread) the
    values are read here."""
    try:
        import os
        import zipfile
        from .. import local_data_loader
        from ..local_data_sources import find_region, find_region_by_name, _HEALTH_WORDS
    except Exception as e:
        log_event("local_osm_fallback_unavailable", tag="humanitarian_tools",
                  error_class=type(e).__name__, error=True)
        return None

    lon = None
    lat = None
    if bbox and len(bbox) == 4:
        south, west, north, east = [float(x) for x in bbox]
        lon = (west + east) / 2.0
        lat = (south + north) / 2.0
    elif center_lat is not None and center_lon is not None:
        lat = float(center_lat)
        lon = float(center_lon)

    cache_dir = (context or {}).get("cache_dir") or local_data_loader.data_dir()
    index = local_data_loader.load_index(cache_dir)
    region = None
    if index and lon is not None and lat is not None:
        region = find_region(index, lon, lat)

    # If region not resolved by coords, check active project layers for ISO/name hints
    if not region and (context is not None or QGIS_AVAILABLE):
        with contextlib.suppress(Exception):      # layer-name hints are best-effort
            names = context["layer_names"] if context is not None else osm_fallback_context()["layer_names"]
            for layer_title in names:
                m_iso = re.search(r"\b([A-Z]{3})\b", layer_title)
                if m_iso:
                    region = find_region_by_name(index, m_iso.group(1))
                    if region:
                        break

    if not region:
        return None

    region_id = region["id"]
    region_name = region.get("name", region_id.title())

    # Candidate search folders for local data
    search_dirs = [
        cache_dir,
        os.path.join(cache_dir, region_id),
        os.path.join(os.path.expanduser("~"), "cartogen_ai", "data", "osm"),
        os.path.join(os.path.expanduser("~"), "cartogen_ai", "data", "osm", region_id),
    ]
    if QGIS_AVAILABLE:
        with contextlib.suppress(Exception):          # an extra search dir is optional
            from qgis.core import QgsApplication
            qbase = QgsApplication.qgisSettingsDirPath()
            search_dirs.extend([
                os.path.join(qbase, "cartogen_ai", "data", "osm"),
                os.path.join(qbase, "cartogen_ai", "data", "osm", region_id),
            ])

    # Check if zip exists
    zip_name = f"{region_id}-latest-free.shp.zip"
    zip_path = None
    for d in search_dirs:
        candidate = os.path.join(d, zip_name)
        if os.path.isfile(candidate) and zipfile.is_zipfile(candidate):
            zip_path = candidate
            break

    target_extract_dir = os.path.join(cache_dir, region_id)
    clean_key = re.sub(r'[^a-zA-Z0-9_:-]', '', key)
    clean_value = (value or "").lower()
    is_health = (clean_key in ("amenity", "healthcare") or
                 bool(_HEALTH_WORDS.search(clean_value)) or
                 bool(_HEALTH_WORDS.search(clean_key)))
    is_roads = clean_key in _OSM_LINEAR_KEYS or clean_key in ("highway", "roads") or "highway" in clean_value

    if is_health:
        gpkg_name = f"health_facilities_{region_id}.gpkg"
        for d in search_dirs:
            p = os.path.join(d, gpkg_name)
            if os.path.isfile(p):
                return {
                    "success": True,
                    "key": key,
                    "value": value,
                    "geometry_type": "Point",
                    "local_path": p,
                    "keep_local_file": True,
                    "layer_name": layer_name or f"Health Facilities (OSM, {region_name})",
                    "source": f"Local Geofabrik extract ({region_name})",
                }
        pois_shp = None
        shp_dict = {}
        for d in search_dirs:
            p = os.path.join(d, "gis_osm_pois_free_1.shp")
            if os.path.isfile(p):
                pois_shp = p
                shp_dict["gis_osm_pois_free_1"] = p
                a_p = os.path.join(d, "gis_osm_pois_a_free_1.shp")
                if os.path.isfile(a_p):
                    shp_dict["gis_osm_pois_a_free_1"] = a_p
                break
        if not pois_shp and zip_path:
            shp_dict = local_data_loader.extract_members(zip_path, target_extract_dir)
            pois_shp = shp_dict.get("gis_osm_pois_free_1")

        if pois_shp:
            out_gpkg = os.path.join(os.path.dirname(pois_shp), gpkg_name)
            count, err = local_data_loader._write_health_facilities(shp_dict, out_gpkg)
            if not err and os.path.isfile(out_gpkg):
                return {
                    "success": True,
                    "feature_count": count,
                    "key": key,
                    "value": value,
                    "geometry_type": "Point",
                    "local_path": out_gpkg,
                    "keep_local_file": True,
                    "layer_name": layer_name or f"Health Facilities (OSM, {region_name})",
                    "source": f"Local Geofabrik extract ({region_name})",
                }

    if is_roads:
        roads_shp = None
        for d in search_dirs:
            p = os.path.join(d, "gis_osm_roads_free_1.shp")
            if os.path.isfile(p):
                roads_shp = p
                break
        if not roads_shp and zip_path:
            shp_dict = local_data_loader.extract_members(zip_path, target_extract_dir)
            roads_shp = shp_dict.get("gis_osm_roads_free_1")

        if roads_shp:
            from ..local_data_loader import DRIVABLE_FILTER
            return {
                "success": True,
                "key": key,
                "value": value,
                "geometry_type": "LineString",
                "local_path": roads_shp,
                "keep_local_file": True,
                "subset_filter": DRIVABLE_FILTER,
                "layer_name": layer_name or f"OSM Roads ({region_name})",
                "source": f"Local Geofabrik extract ({region_name})",
            }

    return None


def _osm_bbox(bbox, center_lat, center_lon, radius_km):
    """((south, west, north, east), error) for an OSM query: the given bbox, or a box of `radius_km` (default 10) around a centre point (a degree
    of longitude shrinks with latitude). `error` is a sentence when neither is given or the box is upside down. Pure."""
    try:
        if bbox is not None and isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            s, w, n, e = [float(x) for x in bbox]
            explicit = True
        elif center_lat is not None and center_lon is not None:
            r = float(radius_km) if (radius_km is not None and radius_km > 0) else 10.0
            lat_delta = r / 111.0
            cos_lat = math.cos(math.radians(float(center_lat)))
            lon_delta = r / (111.0 * max(0.01, abs(cos_lat)))
            s = float(center_lat) - lat_delta
            n = float(center_lat) + lat_delta
            w = float(center_lon) - lon_delta
            e = float(center_lon) + lon_delta
            explicit = False
        else:
            return None, "Either 'bbox' ([south, west, north, east]) or ('center_lat', 'center_lon') must be provided."
    except (TypeError, ValueError):
        return None, "bbox, center_lat, center_lon and radius_km must be numbers."
    if not all(math.isfinite(v) for v in (s, w, n, e)):
        return None, "The bounding box must be made of finite numbers."
    if not explicit:
        # A radius near a pole or the antimeridian can run past the valid range; the box is trimmed to the globe rather than refused.
        s, n, w, e = max(s, -90.0), min(n, 90.0), max(w, -180.0), min(e, 180.0)
    elif not (-90 <= s <= 90 and -90 <= n <= 90 and -180 <= w <= 180 and -180 <= e <= 180):
        return None, "bbox values out of range -- expected [south, west, north, east] in WGS84 degrees."
    if s >= n or w >= e:
        return None, f"Invalid bounding box: south ({s}) must be < north ({n}) and west ({w}) < east ({e})."
    return (s, w, n, e), None


def ingest_osm_features_network_phase(
    key: str,
    value: str,
    bbox: list | None = None,
    center_lat: float | None = None,
    center_lon: float | None = None,
    radius_km: float | None = None,
    layer_name: str | None = None,
    context: dict | None = None,
) -> dict:
    """Pure network phase: queries Overpass API for OSM features and dumps a GeoJSON FeatureCollection
    to a temporary local file. Safe to run on a background thread when `context` (osm_fallback_context(), read on the main thread) is given; without it the QGIS values are read here, which is only
    safe on the main thread."""
    if not key or not value:
        return {"error": "'key' and 'value' parameters are required (e.g. key='amenity', value='hospital')."}

    box, box_error = _osm_bbox(bbox, center_lat, center_lon, radius_km)
    if box_error:
        return {"error": box_error}
    s, w, n, e = box

    clean_key = re.sub(r'[^a-zA-Z0-9_:-]', '', key)
    clean_value = value.replace('\\', '\\\\').replace('"', '\\"')
    op = "~" if "|" in clean_value else "="

    # Country-scale or large regional queries frequently hit Overpass timeouts. If a local Geofabrik
    # extract or shapefile is cached on disk, prefer it directly.
    if (n - s) > 3.0 or (e - w) > 3.0:
        local_extract = _fallback_to_local_osm_extract(
            clean_key, clean_value, bbox=[s, w, n, e], layer_name=layer_name, context=context
        )
        if local_extract and "local_path" in local_extract:
            return local_extract

    # Only a linear key needs the ways' vertex nodes (`>; out skel`) to build lines. A point
    # layer uses each way's centre, so asking for every outline corner just made the response
    # ~4x larger (live: 100 elements vs 24 for the same hospitals) on an already overloaded server.
    recurse = '>;out skel qt;' if clean_key in _OSM_LINEAR_KEYS else ''
    overpass_ql = (
        f'[out:json][timeout:30];'
        f'('
        f'node["{clean_key}"{op}"{clean_value}"]({s},{w},{n},{e});'
        f'way["{clean_key}"{op}"{clean_value}"]({s},{w},{n},{e});'
        f');'
        f'out center body;'
        f'{recurse}'
    )
    url = _OVERPASS_MAIN_URL
    mirrors_on = context["mirrors"] if context is not None else _overpass_mirrors_enabled()
    main_retries = _OVERPASS_RETRIES_WITH_BACKUPS if mirrors_on else _OVERPASS_RETRIES

    # Retried here, not left to the model. Live-reported 2026-09-24: 4 back-to-back
    # ingest_osm_features calls all got 504, then the model fell back to one-by-one geocoding and
    # hit the 20-call limit. Measured the same evening: 5 of 12 requests spaced 3 s apart
    # succeeded (six 504s, one 429), and failures were scattered, not a solid outage. Four
    # attempts with growing waits cut the chance of failing to roughly 0.58^4 ~ 11%, and
    # retries here don't use up the model's tool-call budget. Other public Overpass servers were
    # checked as fallbacks: one took ~40 s, one timed out, one failed TLS verification, so none
    # was added. The query is read-only, so resending the POST is safe.
    try:
        req = _net_build_request(
            url,
            data=overpass_ql.encode('utf-8'),
            headers={'User-Agent': 'QGIS-AI-Assistant'}
        )
        try:
            with urlopen_with_retry(req, timeout=35, max_retries=main_retries,
                                    backoff_seconds=_OVERPASS_BACKOFF_SECONDS) as response:
                res_json = json.loads(_read_capped(response).decode("utf-8"))
        except Exception as main_error:
            # Only a transient failure of the main server tries the mirrors; a 400 (bad query) would fail on them too.
            if not (_is_transient_overpass_error(main_error) and mirrors_on):
                raise
            res_json = None
            for mirror in _OVERPASS_MIRRORS:
                try:
                    mirror_req = _net_build_request(mirror, data=overpass_ql.encode('utf-8'),
                                                    headers={'User-Agent': 'QGIS-AI-Assistant'})
                    with urlopen_with_retry(mirror_req, timeout=35, max_retries=0,
                                            backoff_seconds=_OVERPASS_BACKOFF_SECONDS) as response:
                        res_json = json.loads(_read_capped(response).decode("utf-8"))
                    log_event("overpass_mirror_used", tag="humanitarian_tools", host=mirror.split("/")[2])
                    break
                except Exception as mirror_error:
                    log_event("overpass_mirror_failed", tag="humanitarian_tools", host=mirror.split("/")[2],
                              error_class=type(mirror_error).__name__, error=True)
            if res_json is None:
                raise main_error
    except Exception as fetch_error:
        # HTTPError is a URLError subclass, so check the status first: a 400 (bad query) must
        # not be reported as "overloaded, try later".
        # A local Geofabrik extract or shapefile already on disk can answer the request without
        # Overpass (country-scale queries hit timeouts).
        local_extract = _fallback_to_local_osm_extract(
            clean_key, clean_value, bbox=[s, w, n, e], layer_name=layer_name, context=context
        )
        if local_extract and "local_path" in local_extract:
            return local_extract

        if _is_transient_overpass_error(fetch_error):
            return {"error": (
                f"The OpenStreetMap Overpass server is overloaded right now ({fetch_error}); tried "
                f"{_OVERPASS_RETRIES + 1} times with waits in between. Don't call ingest_osm_features "
                "again in this turn, and don't try to rebuild the data another way (e.g. geocoding "
                "places one by one). Tell the user the OSM download is temporarily unavailable and "
                "suggest trying again in a few minutes, or loading their own layer instead. "
                # Smoke run 2026-12-15, row B2 prompt 6: after an Overpass 502 the reply still said "64 features". Nothing was loaded, so no count exists to quote.
                "No features were loaded: do not state a feature count or describe the layer as mapped."
            ), "retryable_later": True}
        return {"error": f"Overpass API request failed: {fetch_error}"}

    elements = res_json.get("elements", [])

    # The query's trailing `>; out skel qt;` returns every node that makes up each matched way,
    # with coordinates but no tags. These used to go through the loop below like any other
    # element: every building-outline corner became a fake "hospital" point, and a road network
    # became one point per road vertex with no lines at all. Live-reported 2026-09-24 ("Health
    # facilities beyond one hour's travel", Amman): the Road Network layer drew as a blob of points,
    # calculate_service_area produced nothing usable on it, and the model spent the rest of its
    # tool-call budget on hand-written PyQGIS workarounds. Checked against real Overpass data at
    # that location: amenity=hospital|clinic returned 24 real facilities (15 nodes + 9 ways) plus
    # 88 untagged outline nodes, so the layer had 112 "hospitals"; highway=primary|secondary in
    # a 2 km box returned 81 ways plus 802 untagged vertices, which made 883 points and no lines.
    # The untagged nodes are now used only as coordinates for building way geometry.
    node_coords = {
        e.get("id"): (e.get("lon"), e.get("lat")) for e in elements
        if e.get("type") == "node" and e.get("lat") is not None and e.get("lon") is not None
    }

    # Keys whose ways are networks, not places: a road/rail/river must be a line to be routable
    # (native:serviceareafrompoint and friends need a line layer). Everything else, e.g. an
    # amenity mapped as a building outline, keeps the way's centre point so facility layers stay
    # one point per facility.
    line_features = []
    if clean_key in _OSM_LINEAR_KEYS:
        for elem in elements:
            if elem.get("type") != "way" or not elem.get("tags"):
                continue
            coords = [node_coords[n] for n in elem.get("nodes") or [] if n in node_coords]
            if len(coords) < 2:
                continue
            line_features.append(_osm_feature(
                elem, clean_key, clean_value,
                {"type": "LineString", "coordinates": [[float(x), float(y)] for x, y in coords]},
            ))

    features = []
    for elem in ([] if line_features else elements):
        if not elem.get("tags"):
            continue  # a way's vertex from `out skel` -- geometry only, not a matching feature
        # `or` here silently drops any feature sitting exactly on the equator/prime
        # meridian: 0.0 is falsy in Python, so `elem.get("lat") or ...` (a real bug found
        # in a code-review pass, 2026-09-20) would fall through to the center lookup for a
        # plain node with lat=0.0, find no "center" key there, and get None -- discarding a
        # genuinely valid feature at the very next `is None` check below. Explicit `is not
        # None` checks instead, so a real 0.0 stays 0.0.
        elem_lat, elem_lon = elem.get("lat"), elem.get("lon")
        center = elem.get("center") or {}
        lat = elem_lat if elem_lat is not None else center.get("lat")
        lon = elem_lon if elem_lon is not None else center.get("lon")
        if lat is None or lon is None:
            continue

        features.append(_osm_feature(
            elem, clean_key, clean_value,
            {"type": "Point", "coordinates": [float(lon), float(lat)]},
        ))

    geometry_type = "LineString" if line_features else "Point"
    features = line_features or features

    if not features:
        return {
            "error": f"No OSM features found matching {clean_key}{op}'{clean_value}' in the requested region [{s:.4f}, {w:.4f}, {n:.4f}, {e:.4f}]."
        }

    if not layer_name:
        clean_tag = re.sub(r'[^a-zA-Z0-9_]', '_', clean_value)
        layer_name = f"OSM_{clean_key}_{clean_tag}"

    import tempfile
    import os
    fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)

    return {
        "success": True,
        "key": clean_key,
        "value": clean_value,
        "feature_count": len(features),
        "geometry_type": geometry_type,
        "bbox": [s, w, n, e],
        "local_path": tmp_path,
        "layer_name": layer_name,
        "sample_names": [f["properties"]["name"] for f in features[:5]],
    }


def add_osm_layer_main_thread_phase(fetch_result: dict) -> dict:
    """Main-thread phase: creates the QgsVectorLayer from the temporary GeoJSON file
    and adds it to QgsProject. Local disk I/O only."""
    if "error" in fetch_result:
        return fetch_result

    local_path = fetch_result.get("local_path")
    layer_name = fetch_result.get("layer_name", "OSM_Features")
    result = {k: v for k, v in fetch_result.items() if k != "local_path"}

    if not local_path or not QGIS_AVAILABLE:
        return result

    owned_path = _layer_owned_copy(local_path, layer_name)   # BUG-2026-12-24-1: the caller deletes local_path
    if owned_path is None:
        return _keep_failed()
    layer = QgsVectorLayer(owned_path, layer_name, "ogr")
    if not layer.isValid():
        _drop_owned_copy(owned_path, local_path)
    if layer.isValid():
        if fetch_result.get("subset_filter"):
            layer.setSubsetString(fetch_result["subset_filter"])
        QgsProject.instance().addMapLayer(layer)
        from .humanitarian_style import style_osm_layer
        style_osm_layer(layer)          # HX1b: graded roads / quiet areas instead of a random default colour (best effort)
        result["layer_id"] = layer.id()
        result["layer_name"] = layer.name()
        result["feature_count"] = layer.featureCount()
        result["success"] = True
    else:
        result["error"] = f"Failed to instantiate QGIS vector layer from '{local_path}'"
        result["success"] = False

    return result


@register_tool(
    "ingest_osm_features",
    "Download OpenStreetMap vector features via Overpass API (e.g. key='amenity', value='hospital', "
    "or value='hospital|clinic|doctors', or key='highway', value='primary|secondary') for a bounding "
    "box or around a center coordinate and directly add them as a new vector layer to the active QGIS project. "
    "Use this whenever you need to ingest facilities, infrastructure, or road networks into an empty or new project.",
    {
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "OSM tag key, e.g. 'amenity', 'highway', 'building'"},
            "value": {"type": "string", "description": "OSM tag value or regex pipe-separated values, e.g. 'hospital', 'hospital|clinic|doctors'"},
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "Optional bounding box [south, west, north, east]"},
            "center_lat": {"type": "number", "description": "Optional center latitude for radius search"},
            "center_lon": {"type": "number", "description": "Optional center longitude for radius search"},
            "radius_km": {"type": "number", "description": "Optional search radius in km around center (default: 10 km)"},
            "layer_name": {"type": "string", "description": "Optional name for the created QGIS vector layer"}
        },
        "required": ["key", "value"]
    },
    keywords=[
        "concept:health_facility",
        "health facilities", "doctors", "pharmacy", "pharmacies", "osm data", "download facilities",
        "fetch facilities", "osm features", "infrastructure", "schools", "road network", "highways",
        "osm", "amenities", "amenity",
    ],
)
def ingest_osm_features(
    key: str,
    value: str,
    bbox: list | None = None,
    center_lat: float | None = None,
    center_lon: float | None = None,
    radius_km: float | None = None,
    layer_name: str | None = None,
) -> dict:
    """Direct standalone entrypoint: runs network fetch and main-thread layer creation."""
    fetch_result = ingest_osm_features_network_phase(
        key=key,
        value=value,
        bbox=bbox,
        center_lat=center_lat,
        center_lon=center_lon,
        radius_km=radius_km,
        layer_name=layer_name,
    )
    if "error" in fetch_result:
        return fetch_result

    local_path = fetch_result.get("local_path")
    try:
        return add_osm_layer_main_thread_phase(fetch_result)
    finally:
        if local_path and not fetch_result.get("keep_local_file"):
            import os
            with contextlib.suppress(OSError):
                os.remove(local_path)


# ---- asking before a large download (F22) -----------------------------------------------------------------
#
# rc7 smoke test F22: downloads started with no size shown. The OSM-extract offer, the WorldPop tool and now these
# fetch tools share one rule: when the server reports a size above the user's threshold (Settings, default 50 MB)
# the tool stops and returns an Apply card, and only the person's Apply (confirmed=True) goes on (RM-C option B, 2026-11-23; before that
# the model was told to ask in chat and re-call with allow_large_download=true, which it could send itself). A server that does not
# report a size (no Content-Length) is not blocked: an unknown size cannot be compared with a threshold, and these datasets are normally small.

def _size_from_headers(headers):
    """Total bytes a response says the file has: the total of a Content-Range ("bytes 0-0/5119846") first, else Content-Length. None when neither is a number. Pure."""
    for name in ("Content-Range", "Content-Length"):
        raw = headers.get(name) if headers is not None else None
        if raw in (None, ""):
            continue
        text = str(raw).strip()
        if name == "Content-Range":
            text = text.rpartition("/")[2]
        if text.isdigit():
            return int(text)
    return None


def _content_length(url, timeout=15):
    """Bytes the file at `url` has, or None when the server gives no size. Uses the SSRF-guarded opener, so a redirect to a private address is refused here too.

    A HEAD request first. 2026-12-18 (rc21 PC run, row C28): the large-download card never appeared although the file (geoBoundaries Yemen ADM2) is 5,119,846
    bytes and the setting was 1 MB, so the size check came back unknown and the download ran with no card. A HEAD that fails, or whose reply carries no
    Content-Length, used to end the check there. It now falls back to a one-byte ranged GET whose headers are read and whose body is never read, so the answer
    does not depend on how a server or a proxy treats HEAD. The cause on that PC was not seen (no log was kept); this closes the one route to 'size unknown'
    that the code owns."""
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = _net_build_request(url, method=method, headers={"User-Agent": "QGIS-AI-Assistant", **extra})
            with _build_safe_opener().open(req, timeout=timeout) as response:
                size = _size_from_headers(response.headers)
            if size:
                return size
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_content_length", error_class=type(_exc).__name__, error=True, method=method)
    return None


def large_download_gate(label, total_bytes, threshold_bytes, allow_large_download, tool=None, arguments=None):
    """None to go ahead, or an Apply card (PREVIEW_REQUIRED) for a download above the user's size setting. Pure.

    RM-C option B (owner, 2026-11-23): this used to return an error telling the MODEL to ask the user and then call again with
    allow_large_download=true, a flag the model could send by itself, so nothing proved the user had agreed. The card is the same
    confirmation the Sentinel and elevation downloads use: only the person's Apply runs the confirmed call, and the model cannot send `confirmed`."""
    if allow_large_download or not total_bytes or total_bytes <= threshold_bytes:
        return None
    from .. import source_record
    from .attribute_edit_tools import preview
    mb, limit_mb = total_bytes / 1e6, threshold_bytes / 1e6
    spec = source_record.SOURCES.get(tool) or {}
    source = f" Source: {spec['name']}; licence: {spec['licence']}." if spec else ""
    card = preview(tool, dict(arguments or {}),
                   f"{label} is about {mb:,.0f} MB, above the {limit_mb:,.0f} MB you asked to be consulted about.{source} Download it?",
                   f"# {tool}: about {mb:,.0f} MB; nothing is downloaded until you confirm")
    card["is_destructive"] = False                          # adds a layer; nothing is changed or removed
    card.update({"requires_user_decision": True, "size_mb": round(mb, 1), "estimate_bytes": int(total_bytes)})
    return card


def _ask_threshold_bytes():
    try:
        from ..local_data_loader import ask_threshold_bytes
        return ask_threshold_bytes()
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_ask_threshold_bytes", error_class=type(_exc).__name__, error=True)
        return 50 * 1000 * 1000


def check_download_size(label, urls, allow_large_download=False, tool=None, arguments=None):
    """large_download_gate() for the combined Content-Length of `urls`; None when small, unknown or confirmed by the person."""
    if allow_large_download:
        return None
    total = 0
    for u in urls:
        size = _content_length(u)
        if size:
            total += size
    return large_download_gate(label, total, _ask_threshold_bytes(), False, tool, arguments)


def _cached_download(cached):
    """The cached fetch result when the file it points at is still on disk, else None so the caller downloads again.

    Why: the main-thread dispatch deletes a boundary's temp file as soon as the layer is added (agent_orchestrator, "keep_local_file" unset), but the network phase
    cached the result WITH that path and reused it as "a real, never-deleted temp file". So the second fetch of the same country and level in a session handed out a
    path that no longer existed, and (before 2026-11-26) answered success with no layer: a likely cause of the owner's W2/W3 rows (a repeat fetch, source and
    licence shown, nothing on the map). Pure apart from one file check."""
    if cached is None:
        return None
    path = cached.get("local_path")
    if path and not os.path.exists(path):
        return None
    return cached


_JSON_CHECK_MAX_BYTES = 64 * 1024 * 1024     # parsing holds a second copy in memory, so a larger file is checked by its last byte only


def _geojson_problem(data):
    """Why downloaded bytes are not a whole GeoJSON file, in plain words, or None. Pure.

    Why: a boundary download that is cut short, or is a web page or a Git LFS pointer instead of the data, still saved as a .geojson file and then failed to open as a layer
    with no hint why (the owner's C28 row: a 5 MB geoBoundaries download that added no layer). This names what was received instead. It says what the bytes are, never what they contain."""
    head = bytes(data[:200]).lstrip()
    if not data or not head:
        return "the download was empty"
    lowered = head[:60].lower()
    if lowered.startswith((b"<!doctype", b"<html", b"<?xml")):
        return "the download was a web page, not a boundary file (a proxy, firewall or sign-in page may have answered instead)"
    if lowered.startswith(b"version https://git-lfs"):
        return "the download was a Git LFS pointer, not the boundary file"
    if not head.startswith(b"{"):
        return "the download is not GeoJSON"
    if len(data) > _JSON_CHECK_MAX_BYTES:
        return None if bytes(data[-64:]).rstrip().endswith(b"}") else f"the download looks cut short ({len(data):,} bytes received)"
    try:
        json.loads(data)
    except ValueError:
        return f"the download looks cut short or damaged ({len(data):,} bytes received)"
    return None


def fetch_geoboundaries_network_phase(iso3: str, admin_level: str = "ADM1", allow_large_download: bool = False) -> dict:
    """Pure network phase: queries the geoBoundaries API and downloads the actual
    geojson boundary file to a local temp file. No qgis.core access -- safe to
    run on a background thread. Used by agent_orchestrator.py's two-phase dispatch to keep
    both HTTP requests off the QGIS main GUI thread; fetch_geoboundaries() below
    also calls this directly so it still works standalone."""
    iso3 = (iso3 or "").upper().strip()
    admin_level = (admin_level or "").upper().strip()
    if admin_level.isdigit():
        admin_level = f"ADM{admin_level}"
    # Both go into the request address; anything but a 3-letter code and ADM<digit> would be a different path on the service.
    if len(iso3) != 3 or not iso3.isalpha():
        return {"error": "iso3 must be a 3-letter ISO country code, e.g. 'YEM'."}
    if not re.fullmatch(r"ADM[0-5]", admin_level):
        return {"error": f"admin_level must be 'ADM0' to 'ADM5' (or just the digit), got '{admin_level}'."}

    cache_key = ("geoboundaries", iso3, admin_level)
    cached = _cached_download(_LOOKUP_CACHE.get(cache_key))
    if cached is not None:
        # The cached local_path still points at a real, never-deleted temp
        # file from the first download (see the finally-less write below), so
        # it's safe to hand out again -- avoids re-downloading the same
        # boundary file if the model queries it more than once in a session.
        return {**cached, "cached": True}

    url = f"https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{admin_level}/"

    # Which of the two requests failed was invisible to the user and the tester (one message for both): the lookup goes through
    # the QGIS network stack, but the file download follows redirects (geoBoundaries points at a GitHub raw URL) and a redirected hop
    # uses urllib, which does not see QGIS's proxy settings. Say which stage and which host, so a failure on a proxied machine can be
    # told apart from a geoBoundaries outage (the unexplained 2026-10-13 tester failure).
    stage = "API request"
    try:
        req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _qgis_urlopen(req, timeout=30) as response:
            data = json.loads(_read_capped(response).decode())
        # Same live-crash class fixed elsewhere in this file/hazard_monitoring_tools.py
        # (2026-09-13): json.loads succeeding doesn't guarantee a dict.
        if not isinstance(data, dict):
            return {"error": f"geoBoundaries API returned an unexpected response shape ({type(data).__name__}, expected an object)."}
        geojson_url = data.get("gjDownloadURL")
        boundary_name = data.get("boundaryName")

        if not geojson_url:
            # Before 2026-11-25 this returned success with download_url None (and cached it), so the chat showed the boundary's source, licence and date but NO layer
            # and no hint why: hand rows W2, W3 and C28 of the owner's rc5 run. Not cached: a retry may find the file link.
            return {"error": (f"geoBoundaries lists a {admin_level} boundary for {iso3} ({boundary_name or 'no name given'}) but gives no file to download for it, so no layer was added."
                              " Try fetch_hdx_admin_boundaries for the same country, or another admin level.") + BOUNDARY_NO_SUBSTITUTE}

        # SEC-001: geojson_url is third-party content (geoBoundaries' own API response),
        # not a hardcoded endpoint -- validate before fetching it, same as any other
        # externally-sourced URL.
        unsafe_reason = _is_safe_url(geojson_url)
        if unsafe_reason:
            return {"error": f"Refusing to fetch geoBoundaries download URL: {unsafe_reason}"}
        too_big = check_download_size(f"The {iso3} {admin_level} boundary file", [geojson_url], allow_large_download,
                                      "fetch_geoboundaries", {"iso3": iso3, "admin_level": admin_level})
        if too_big:
            return too_big
        stage = "boundary file download"
        req2 = _net_build_request(geojson_url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _build_safe_opener().open(req2, timeout=60) as response2:
            geojson_bytes = _read_capped(response2, MAX_DOWNLOAD_BYTES)

        problem = _geojson_problem(geojson_bytes)
        if problem:
            return {"error": f"The {iso3} {admin_level} boundary file did not download correctly: {problem}, so no layer was added. Try again, or use fetch_hdx_admin_boundaries for the same country."
                             + BOUNDARY_NO_SUBSTITUTE}

        import os
        import tempfile
        fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
        with os.fdopen(fd, "wb") as f:
            f.write(geojson_bytes)

        result = {
            "success": True, "boundary": boundary_name, "download_url": geojson_url,
            "local_path": tmp_path, "iso3": iso3, "admin_level": admin_level,
        }
        _LOOKUP_CACHE.set(cache_key, result)
        return result
    except Exception as e:
        log_event("geoboundaries_fetch_failed", tag="humanitarian_tools", stage=stage, error_class=type(e).__name__, error=True)
        if stage == "API request":
            return {"error": ("geoBoundaries lookup failed: " + _net.describe_download_failure(e, url)) + BOUNDARY_NO_SUBSTITUTE}
        return {"error": (f"The geoBoundaries boundary file could not be downloaded. {_net.describe_download_failure(e, geojson_url)} "
                          "The lookup itself worked, so the service is up. fetch_hdx_admin_boundaries is the alternative source." + BOUNDARY_NO_SUBSTITUTE)}


def _auto_label_admin(layer):
    """Name labels on an admin-boundary layer when it is small enough to read (a few dozen areas, not thousands).

    Also makes it a backdrop: rc11 smoke test S5 -- a downloaded governorate layer arrived as an opaque default-orange fill at
    the TOP of the layer tree, hiding the roads and facilities under it. A translucent light grey fill (200,200,200 at 55 percent: about #e1e1e1 on a white canvas, and it never buries what is drawn under it, the rc11 S5 rule that tests/test_hdx_admin_live.py keeps) with thin white borders between the areas (the look the owner asked for with a picture on 2026-10-26: the borders between provinces must show), then the usual
    points > lines > polygons order, keeps the analysis visible. Best-effort cosmetics; never raises. Not re-run in a real
    QGIS session from the sandbox."""
    with contextlib.suppress(Exception):
        from .output_style import style_auto_labels, style_zoom_labels
        if not style_auto_labels(layer):
            style_zoom_labels(layer)        # #127: a layer too big to label at country scale still gets names once zoomed in
    with contextlib.suppress(Exception):
        from qgis.core import QgsFillSymbol
        layer.renderer().setSymbol(QgsFillSymbol.createSimple({
            "color": "200,200,200,140", "outline_color": "255,255,255,255", "outline_width": "0.3"}))   # light grey, white borders between areas
        layer.triggerRepaint()
        from .styling_tools import auto_arrange_layer_order
        auto_arrange_layer_order()


def add_geoboundaries_layer_main_thread_phase(fetch_result: dict) -> dict:
    """Main-thread phase: builds the QgsVectorLayer from the already-downloaded
    local file and adds it to the project. Local disk I/O only -- fast, so it's
    fine to run through the normal main-thread-blocking tool dispatch."""
    if "error" in fetch_result or fetch_result.get("status") == "PREVIEW_REQUIRED":
        return fetch_result

    local_path = fetch_result.get("local_path")
    if not QGIS_AVAILABLE:
        return {"success": True, "boundary": fetch_result.get("boundary"), "download_url": fetch_result.get("download_url")}
    if not local_path:
        return {"error": "The boundary file was not downloaded, so no layer was added." + BOUNDARY_NO_SUBSTITUTE}

    layer_name = f"{fetch_result['iso3']}_{fetch_result['admin_level']}_boundary"
    owned_path = _layer_owned_copy(local_path, layer_name)   # BUG-2026-12-24-1: the caller deletes local_path
    if owned_path is None:
        return _keep_failed(BOUNDARY_NO_SUBSTITUTE)
    layer = QgsVectorLayer(owned_path, layer_name, "ogr")
    if not layer.isValid():
        _drop_owned_copy(owned_path, local_path)
    if layer.isValid():
        # rc11 smoke S5 (#127): a re-download added a second layer with the same name next to the earlier one (QGIS does
        # not dedupe by name), so the project held two "YEM_ADM1_boundary_hdx". Replace instead of stacking.
        project = QgsProject.instance()
        for stale in project.mapLayersByName(layer_name):
            project.removeMapLayer(stale.id())
        project.addMapLayer(layer)
        _auto_label_admin(layer)
        return {"success": True, "layer_name": layer_name, "boundary": fetch_result.get("boundary"), "download_url": fetch_result.get("download_url")}

    # A file that downloaded but QGIS cannot open used to come back as success with no layer (the owner's W2/W3/C28 rows saw source, licence and date and nothing on the map).
    return {"error": (f"The {fetch_result.get('iso3')} {fetch_result.get('admin_level')} boundary file was downloaded but QGIS could not open it as a layer, so nothing was added to the project."
                      " Try fetch_hdx_admin_boundaries for the same country.") + BOUNDARY_NO_SUBSTITUTE}


def fetch_hdx_admin_boundaries_network_phase(iso3: str, admin_level: str = "ADM1", allow_large_download: bool = False) -> dict:
    """Pure network phase: looks up OCHA's Common Operational Dataset - Admin
    Boundaries (COD-AB) for a country on HDX, downloads its boundaries zip,
    and extracts just the requested admin-level GeoJSON to a local temp file.
    No qgis.core access -- safe to run on a background thread, mirroring
    fetch_geoboundaries_network_phase above.

    Unlike geoBoundaries (confirmed elsewhere in this codebase to publish no
    P-codes at all), COD-AB carries real P-codes as adm{N}_pcode attributes
    (e.g. 'YE12', 'YE1704' for Yemen) -- verified live against several
    countries' actual downloaded data, not assumed from HDX's dataset
    description. That's the reason to prefer this source over
    fetch_geoboundaries specifically when a reliable join key is needed
    (calculate_severity_index's unit_name_field, calculate_presence_gap's
    presence_admin_field) -- name-string matching across differently-sourced
    datasets is fragile in exactly the way P-codes are meant to prevent.

    HDX dataset naming for COD-AB is consistently 'cod-ab-{iso3-lowercase}',
    confirmed across multiple countries (Syria, Yemen, DR Congo, Somalia) --
    but coverage isn't universal, so a 404 here is a real "no COD-AB dataset
    for this country" outcome, not necessarily a bug."""
    iso3 = (iso3 or "").upper().strip()
    admin_level = (admin_level or "").upper().strip()
    if len(iso3) != 3 or not iso3.isalpha():
        return {"error": "iso3 must be a 3-letter ISO country code, e.g. 'YEM'."}

    level_match = re.search(r"(\d+)", admin_level)
    if not level_match:
        return {"error": f"admin_level must contain a digit (e.g. 'ADM1', '1'), got '{admin_level}'."}
    level_num = level_match.group(1)

    cache_key = ("hdx_admin_boundaries", iso3, level_num)
    cached = _cached_download(_LOOKUP_CACHE.get(cache_key))
    if cached is not None:
        # local_path still points at a real, never-deleted temp file from the
        # first download -- same reuse pattern as fetch_geoboundaries_network_phase.
        return {**cached, "cached": True}

    dataset_name = f"cod-ab-{iso3.lower()}"
    show_url = f"https://data.humdata.org/api/3/action/package_show?id={dataset_name}"

    try:
        req = _net_build_request(show_url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _qgis_urlopen(req, timeout=20) as response:
            data = json.loads(_read_capped(response).decode())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {
                "error": (
                    f"No OCHA COD-AB (subnational administrative boundaries) dataset found on HDX "
                    f"for '{iso3}' -- COD-AB coverage isn't universal. Try fetch_geoboundaries instead "
                    "(broader country coverage, but no P-codes)." + BOUNDARY_NO_SUBSTITUTE
                )
            }
        return {"error": "HDX lookup failed: " + _net.describe_download_failure(e, show_url)}
    except Exception as e:
        return {"error": "HDX lookup failed: " + _net.describe_download_failure(e, show_url)}
    # Same real live crash class as hazard_monitoring_tools.py's fetch_nasa_eonet_events/
    # fetch_gdacs_disaster_alerts (2026-09-13): the try/except above only guarantees valid
    # JSON, not a dict -- a CKAN error page or gateway response served with a JSON
    # content-type would otherwise reach data.get(...) below and crash uncaught.
    if not isinstance(data, dict):
        return {"error": f"HDX returned an unexpected response shape ({type(data).__name__}, expected an object)."}

    result_data = data.get("result", {})
    resources = result_data.get("resources", [])
    zip_resource = next(
        (
            r for r in resources
            if (r.get("format") or "").lower() == "geojson" and (r.get("url") or "").lower().endswith(".zip")
        ),
        None,
    )
    if zip_resource is None:
        return {"error": f"'{dataset_name}' on HDX has no GeoJSON boundaries resource -- it may be published in shapefile-only format."}

    zip_url = zip_resource["url"]
    # SEC-001: zip_url is a resource URL from HDX's own catalog data, published by whichever
    # organization uploaded the dataset -- third-party content, validate before fetching.
    unsafe_reason = _is_safe_url(zip_url)
    if unsafe_reason:
        return {"error": f"Refusing to fetch HDX resource URL: {unsafe_reason}"}
    too_big = check_download_size(f"The {iso3} {admin_level} HDX boundary file", [zip_url], allow_large_download,
                                  "fetch_hdx_admin_boundaries", {"iso3": iso3, "admin_level": admin_level})
    if too_big:
        return too_big
    try:
        req2 = _net_build_request(zip_url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _build_safe_opener().open(req2, timeout=60) as response2:
            zip_bytes = _read_capped(response2, MAX_DOWNLOAD_BYTES)
    except Exception as e:
        return {"error": (f"The HDX boundary file for {iso3} {admin_level} could not be downloaded. "
                          f"{_net.describe_download_failure(e, zip_url)} fetch_geoboundaries is the alternative source." + BOUNDARY_NO_SUBSTITUTE)}

    import io
    import zipfile
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        return {"error": f"'{zip_url}' did not download as a valid zip file."}

    member_name = f"{iso3.lower()}_admin{level_num}.geojson"
    if member_name not in z.namelist():
        available = [n for n in z.namelist() if n.lower().endswith(".geojson") and "admin" in n.lower()]
        return {"error": f"'{member_name}' not found in the COD-AB boundaries zip for {iso3}. Available admin-level files: {available}"}

    geojson_bytes = _zip_member_capped(z, member_name)

    pcode_field = None
    try:
        geojson_obj = json.loads(geojson_bytes)
        features = geojson_obj.get("features", [])
        if features:
            props = features[0].get("properties", {})
            pcode_field = next((k for k in props if k.lower() == f"adm{level_num}_pcode"), None)
    except Exception as e:
        log_event("swallowed_exception", tag="Tools", tool="hdx_pcode_field_detection",
                  error_class=type(e).__name__, error=True)

    import os
    import tempfile
    fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
    with os.fdopen(fd, "wb") as f:
        f.write(geojson_bytes)

    result = {
        "success": True, "iso3": iso3, "admin_level": f"ADM{level_num}",
        "dataset_title": result_data.get("title"), "source_url": zip_url,
        "local_path": tmp_path, "pcode_field": pcode_field,
        # rc22 main rerun, row C30 step 4 (2026-12-21): a COD-AB layer loaded here had empty licence and source fields in Layer Properties; only
        # load_hdx_resource wrote them. The dataset's own HDX record travels with the file so the main-thread phase can write the same metadata.
        "hdx_facts": _hdx_dataset_facts(result_data), "file_name": member_name,
    }
    _LOOKUP_CACHE.set(cache_key, result)
    return result


def _hdx_dataset_facts(package):
    """The HDX dataset facts that load_hdx_resource keeps (title, publisher, licence as HDX lists it, dates, page). Never raises: an empty dict when
    the facts cannot be read."""
    try:
        from .hdx_layer_record import dataset_facts
        return dataset_facts(package)
    except Exception as e:
        log_event("swallowed_exception", tag="Tools", tool="hdx_boundary_dataset_facts", error_class=type(e).__name__, error=True)
        return {}


def _record_hdx_licence_on_layer(layer_name, facts, file_name):
    """Writes the COD-AB dataset's licence, publisher and dates into the layer's own QGIS metadata, the same record load_hdx_resource writes.
    MAIN THREAD. True when written; False (never an exception) when there are no facts or the write fails."""
    if not facts:
        return False
    try:
        from .hdx_layer_record import write_layer_metadata
        return write_layer_metadata(layer_name, facts, {"name": file_name or "COD-AB boundaries", "format": "GeoJSON"}, date.today().isoformat())
    except Exception as e:
        log_event("swallowed_exception", tag="Tools", tool="hdx_boundary_layer_metadata", error_class=type(e).__name__, error=True)
        return False


def _hdx_source_record_override(facts):
    """The dataset's own licence, publisher and page for the layer's source record (the cartogen/sources property that the provenance sidecar,
    the report and Layer Properties' variables read). Empty when the facts are missing, so the generic record stays. Pure.

    rc23 four-row rerun, rows L1 and L5 (2026-12-22): PR 884 wrote the licence into the layer's QGIS metadata, but the source record kept the
    generic text for this tool ("differs per dataset: see the HDX page of the dataset used", no publisher), because only load_hdx_resource
    passed source_record_override. Same keys and wording as load_hdx_resource's override."""
    if not facts or not (facts.get("licence") or facts.get("organization") or facts.get("title")):
        return {}
    title = facts.get("title") or facts.get("name") or "COD-AB administrative boundaries"
    dated = f"; data last changed {str(facts['last_modified'])[:10]}" if facts.get("last_modified") else ""
    return {"name": f"HDX dataset: {title}" + (f" ({facts['organization']})" if facts.get("organization") else "") + dated,
            "url": facts.get("page_url") or "https://data.humdata.org",
            "licence": facts.get("licence") or "not stated on HDX",
            "attribution": f"{facts.get('organization') or 'The data owner'}, through the Humanitarian Data Exchange"}


def add_hdx_admin_boundaries_layer_main_thread_phase(fetch_result: dict) -> dict:
    """Main-thread phase: builds the QgsVectorLayer from the already-extracted
    local GeoJSON file and adds it to the project. Local disk I/O only -- fast,
    so it's fine to run through the normal main-thread-blocking tool dispatch."""
    if "error" in fetch_result or fetch_result.get("status") == "PREVIEW_REQUIRED":
        return fetch_result

    local_path = fetch_result.get("local_path")
    if not QGIS_AVAILABLE:
        return {k: v for k, v in fetch_result.items() if k != "local_path"}
    if not local_path:
        return {"error": "The boundary file was not extracted, so no layer was added." + BOUNDARY_NO_SUBSTITUTE}

    layer_name = f"{fetch_result['iso3']}_{fetch_result['admin_level']}_boundary_hdx"
    owned_path = _layer_owned_copy(local_path, layer_name)   # BUG-2026-12-24-1: the caller deletes local_path
    if owned_path is None:
        return _keep_failed(BOUNDARY_NO_SUBSTITUTE)
    layer = QgsVectorLayer(owned_path, layer_name, "ogr")
    if not layer.isValid():
        _drop_owned_copy(owned_path, local_path)
    if layer.isValid():
        project = QgsProject.instance()
        for stale in project.mapLayersByName(layer_name):   # same re-download duplicate as above (#127)
            project.removeMapLayer(stale.id())
        project.addMapLayer(layer)
        _auto_label_admin(layer)
        facts = fetch_result.get("hdx_facts") or {}
        result = {
            "success": True,
            "layer_name": layer_name,
            "dataset_title": fetch_result.get("dataset_title"),
            "source_url": fetch_result.get("source_url"),
            "pcode_field": fetch_result.get("pcode_field"),
            "licence": facts.get("licence") or "not stated on HDX",
            "licence_recorded_on_layer": _record_hdx_licence_on_layer(layer_name, facts, fetch_result.get("file_name")),
        }
        override = _hdx_source_record_override(facts)
        if override:
            result["source_record_override"] = override
        return result

    return {"error": (f"The {fetch_result.get('iso3')} {fetch_result.get('admin_level')} COD-AB boundary file was extracted but QGIS could not open it as a layer, so nothing was added to the project."
                      ) + BOUNDARY_NO_SUBSTITUTE}


@register_tool(
    "fetch_hdx_admin_boundaries",
    "Download OCHA's Common Operational Dataset - Administrative Boundaries (COD-AB) for a country "
    "from HDX -- the authoritative humanitarian source for admin boundaries, carrying real P-codes "
    "(the OCHA/HDX standard admin-unit code, e.g. 'YE12') as an attribute, unlike fetch_geoboundaries "
    "which doesn't publish P-codes at all. Reports which attribute field holds the P-code "
    "(pcode_field in the result) so it can be passed straight to unit_name_field/presence_admin_field "
    "for a reliable join in calculate_severity_index/calculate_presence_gap instead of fragile "
    "name-string matching. COD-AB coverage isn't universal -- if no dataset exists for a country, "
    "fall back to fetch_geoboundaries (broader coverage, but no P-codes).",
    {
        "type": "object",
        "properties": {
            "iso3": {"type": "string", "description": "3-letter ISO country code, e.g. 'YEM'."},
            "admin_level": {"type": "string", "description": "Admin level, e.g. 'ADM1', 'ADM2'. Defaults to 'ADM1'."},
        },
        "required": ["iso3"],
    },
    keywords=[
        "adm0", "adm1", "adm2", "adm3", "adm4", "adm5", "admin boundar", "administrative boundar", "admin level", "governorate",
        "province boundar", "district boundar", "p-code", "pcode", "cod-ab",
    ],
)
def fetch_hdx_admin_boundaries(iso3: str, admin_level: str = "ADM1", confirmed: bool = False):
    """Combines both phases inline for standalone/direct callers; agent_orchestrator.py's
    two-phase dispatch calls the two phase functions above separately instead,
    to keep the network fetch off the QGIS main GUI thread (same pattern as
    fetch_geoboundaries)."""
    fetch_result = fetch_hdx_admin_boundaries_network_phase(iso3, admin_level, confirmed)
    final = add_hdx_admin_boundaries_layer_main_thread_phase(fetch_result)
    local_path = fetch_result.get("local_path")
    if local_path:
        import os
        with contextlib.suppress(OSError):
            os.remove(local_path)
    return final


_BUILDING_FOOTPRINTS_LINKS_URL = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
_BUILDING_FOOTPRINTS_ZOOM = 9


def _lonlat_to_tile_xy(lon, lat, zoom):
    """Converts lon/lat to Bing Maps tile X/Y at the given zoom level --
    standard Bing Maps Tile System math (Web Mercator projection + pixel/tile
    quantization). Hand-rolled to avoid a new runtime dependency for what is,
    underneath, deterministic arithmetic -- but verified beforehand against
    the real `mercantile` library (the one Microsoft's own example notebook
    for this exact dataset uses) across five test points, including the
    equator, near-antimeridian, and near-max-latitude edge cases, all of
    which matched exactly."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    x = (lon + 180.0) / 360.0
    sin_lat = math.sin(math.radians(lat))
    y = 0.5 - math.log((1 + sin_lat) / (1 - sin_lat)) / (4 * math.pi)
    map_size = 256 << zoom
    pixel_x = int(min(max(x * map_size, 0), map_size - 1))
    pixel_y = int(min(max(y * map_size, 0), map_size - 1))
    return pixel_x // 256, pixel_y // 256


def _tile_xy_to_quadkey(tile_x, tile_y, zoom):
    """Encodes a Bing Maps tile X/Y at the given zoom into its quadkey
    string -- the partition key Microsoft's Global ML Building Footprints
    dataset is indexed by."""
    digits = []
    for i in range(zoom, 0, -1):
        digit = 0
        mask = 1 << (i - 1)
        if tile_x & mask:
            digit += 1
        if tile_y & mask:
            digit += 2
        digits.append(str(digit))
    return "".join(digits)


def _quadkeys_for_bbox(south, west, north, east, zoom=_BUILDING_FOOTPRINTS_ZOOM):
    """Returns the set of quadkeys covering a bbox at the dataset's zoom
    level -- tile Y increases southward, so the north edge gives the minimum
    tile Y and the south edge gives the maximum."""
    x_min, y_min = _lonlat_to_tile_xy(west, north, zoom)
    x_max, y_max = _lonlat_to_tile_xy(east, south, zoom)
    return {
        _tile_xy_to_quadkey(tx, ty, zoom)
        for tx in range(x_min, x_max + 1)
        for ty in range(y_min, y_max + 1)
    }


def _match_building_footprints_location(country_name, known_locations):
    """Matches free-text country_name against Microsoft's dataset Location
    values (e.g. 'RepublicofYemen', 'Afghanistan') -- these are neither ISO3
    codes nor exact country names, so this normalizes both sides (letters
    only, lowercased) and checks substring containment either direction.
    Returns (location, []) on exactly one match, or (None, candidates) if
    the match is ambiguous or absent -- never guesses among ties."""
    def norm(s):
        return "".join(ch for ch in s.lower() if ch.isalpha())

    key = norm(country_name)
    if not key:
        return None, []
    matches = sorted(loc for loc in known_locations if key in norm(loc) or norm(loc) in key)
    if len(matches) == 1:
        return matches[0], []
    return None, matches


def _feature_centroid(geometry):
    """Approximate centroid (mean of all vertex coordinates) of a GeoJSON
    geometry -- used only to test whether a building footprint falls inside
    the requested bbox, not a true area-weighted centroid, but sufficient
    for a fast inside/outside check on the small polygons a single building
    footprint is."""
    if not geometry:
        return None
    coords = list(_iter_coords(geometry.get("coordinates")))
    if not coords:
        return None
    return sum(c[0] for c in coords) / len(coords), sum(c[1] for c in coords) / len(coords)


def _iter_coords(coords):
    if not coords:
        return
    if isinstance(coords[0], (int, float)):
        yield coords[0], coords[1]
        return
    for c in coords:
        yield from _iter_coords(c)


def _bbox_problem(bbox):
    """A sentence when `bbox` is not a usable [south, west, north, east] in WGS84 degrees (wrong length, out of range, or upside down), else None. Pure."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return "bbox must be [south, west, north, east]."
    try:
        south, west, north, east = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return "bbox must be four numbers: [south, west, north, east]."
    if not (-90 <= south <= 90 and -90 <= north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
        return "bbox values out of range -- expected [south, west, north, east] in WGS84 degrees."
    if south >= north or west >= east:
        return "bbox must have south < north and west < east."
    return None


def fetch_building_footprints_network_phase(country_name, bbox, max_features=5000, allow_large_download=False):
    """Pure network phase: downloads Microsoft's Global ML Building
    Footprints tiles intersecting bbox for the matched country, crops to the
    exact bbox, and writes the combined features to a local temp GeoJSON
    file. No qgis.core access -- safe to run on a background thread,
    mirroring fetch_geoboundaries_network_phase/
    fetch_hdx_admin_boundaries_network_phase above.

    This is Microsoft's own periodic dataset refresh (baseline/global
    building footprints), not live extraction from a specific image -- good
    for in-limit digitization where no local footprint data exists, not for
    damage assessment against a specific fresh image (see
    calculate_raster_change_detection for that instead). Deliberately does
    NOT ask a vision LLM to extract building polygons directly: general-
    purpose vision models are unreliable at precise coordinate-level
    geometric extraction, a real risk for humanitarian digitization/damage
    work where geometric accuracy has real consequences -- this fetches
    already-vetted pre-computed footprints instead."""
    bbox_error = _bbox_problem(bbox)
    if bbox_error:
        return {"error": bbox_error}
    south, west, north, east = (float(v) for v in bbox)
    try:
        max_features = max(1, int(max_features))
    except (TypeError, ValueError):
        max_features = 5000

    cache_key = ("building_footprints_links",)
    cached = _LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        links_text = cached["links_text"]
    else:
        try:
            req = _net_build_request(_BUILDING_FOOTPRINTS_LINKS_URL, headers={'User-Agent': 'QGIS-AI-Assistant'})
            with _qgis_urlopen(req, timeout=30) as response:
                links_text = _read_capped(response).decode()
        except Exception as e:
            return {"error": f"Failed to fetch building footprints dataset index: {e}"}
        _LOOKUP_CACHE.set(cache_key, {"links_text": links_text})

    import csv
    import io as _io
    rows = list(csv.DictReader(_io.StringIO(links_text)))
    known_locations = sorted({r["Location"] for r in rows})

    location, candidates = _match_building_footprints_location(country_name, known_locations)
    if location is None:
        if candidates:
            return {
                "status": "LOCATION_SUGGESTION",
                "message": (
                    f"'{country_name}' matches multiple entries in Microsoft's Global ML Building "
                    "Footprints dataset -- call again with one of these exact names."
                ),
                "candidates": candidates,
            }
        return {
            "error": (
                f"'{country_name}' doesn't match any country/region in Microsoft's Global ML "
                "Building Footprints dataset (225 covered)."
            )
        }

    quadkeys = _quadkeys_for_bbox(south, west, north, east)
    matching_rows = [r for r in rows if r["Location"] == location and r["QuadKey"] in quadkeys]
    if not matching_rows:
        return {"error": f"No building footprint tiles found for '{location}' intersecting the given bbox."}

    uncached_urls = [r["Url"] for r in matching_rows if _LOOKUP_CACHE.get(("building_footprint_tile", r["Url"])) is None
                     and not _is_safe_url(r["Url"])]
    too_big = check_download_size(f"The {location} building-footprint tiles for this area", uncached_urls, allow_large_download,
                                  "fetch_building_footprints", {"country_name": country_name, "bbox": bbox, "max_features": max_features})
    if too_big:
        return too_big

    features = []
    truncated = False
    for row in matching_rows:
        # PERF-004, 2026-09-13 audit: the tile-index CSV above was already cached via
        # _LOOKUP_CACHE, but the actual per-quadkey tile download (multi-MB, gzipped)
        # was not -- a repeated call for the same/overlapping bbox within the TTL window
        # re-downloaded and re-decompressed the same tiles every time. Cached here by
        # tile URL, same TTLCache instance and TTL as the tile-index lookup above.
        tile_cache_key = ("building_footprint_tile", row["Url"])
        tile_text = _LOOKUP_CACHE.get(tile_cache_key)
        if tile_text is None:
            # SEC-001: row["Url"] comes from Microsoft's own published tile index (fetched
            # and parsed earlier in this function), not a hardcoded endpoint -- validate
            # before fetching, same as any other externally-sourced URL.
            unsafe_reason = _is_safe_url(row["Url"])
            if unsafe_reason:
                return {"error": f"Refusing to fetch tile '{row['QuadKey']}': {unsafe_reason}"}
            try:
                req = _net_build_request(row["Url"], headers={'User-Agent': 'QGIS-AI-Assistant'})
                with _build_safe_opener().open(req, timeout=60) as response:
                    gz_bytes = _read_capped(response)
            except Exception as e:
                return {"error": f"Failed to download tile '{row['QuadKey']}': {e}"}

            try:
                tile_text = _gunzip_capped(gz_bytes).decode("utf-8")
            except OSError as e:
                return {"error": f"Tile '{row['QuadKey']}' did not decompress as gzip: {e}"}
            _LOOKUP_CACHE.set(tile_cache_key, tile_text)

        for raw_line in tile_text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                feat = json.loads(line)
            except (ValueError, TypeError):
                continue
            # Same class of gap as this file's fetch_hdx_admin_boundaries fix above --
            # json.loads succeeding doesn't guarantee a dict; a malformed line parsing to
            # a bare number/string/bool would otherwise crash feat.get(...) uncaught.
            if not isinstance(feat, dict):
                continue
            centroid = _feature_centroid(feat.get("geometry"))
            if centroid is None:
                continue
            lon, lat = centroid
            if not (west <= lon <= east and south <= lat <= north):
                continue
            features.append(feat)
            if len(features) >= max_features:
                truncated = True
                break
        if truncated:
            break

    if not features:
        return {
            "error": (
                f"No building footprints found within the given bbox for '{location}' -- tiles were "
                "fetched, but no features fell inside the exact bbox (only within the wider tile)."
            )
        }

    import os
    import tempfile
    fd, tmp_path = tempfile.mkstemp(suffix=".geojson")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)

    return {
        "success": True,
        "location": location,
        "feature_count": len(features),
        "tiles_used": len(matching_rows),
        "truncated": truncated,
        "max_features": max_features,
        "local_path": tmp_path,
        "source": "Microsoft Global ML Building Footprints (CDLA Permissive 2.0 license)",
        # Moved here from the tool description (paid on every call where
        # ToolRouter merely selects this as a candidate, invoked or not) --
        # this is presentation guidance only needed when the tool actually
        # runs. See also BASE_SYSTEM_PROMPT rule 28, which already instructs
        # relaying this when presenting the result; this field keeps the
        # same wording machine-locatable in the tool's own output rather
        # than relying on that rule alone.
        "baseline_caveat": (
            "This is Microsoft's own periodic dataset refresh, not live extraction from a specific "
            "image -- it can lag real/current conditions by months. Never present it as evidence of "
            "current or post-event structure status."
        ),
    }


def add_building_footprints_layer_main_thread_phase(fetch_result):
    """Main-thread phase: builds the QgsVectorLayer from the already-fetched
    local GeoJSON file and adds it to the project. Local disk I/O only."""
    if "error" in fetch_result or fetch_result.get("status") in ("LOCATION_SUGGESTION", "PREVIEW_REQUIRED"):
        return fetch_result

    local_path = fetch_result.get("local_path")
    if not local_path or not QGIS_AVAILABLE:
        return {k: v for k, v in fetch_result.items() if k != "local_path"}

    layer_name = f"{fetch_result['location']}_building_footprints"
    owned_path = _layer_owned_copy(local_path, layer_name)   # BUG-2026-12-24-1: the caller deletes local_path
    if owned_path is None:
        return _keep_failed()
    layer = QgsVectorLayer(owned_path, layer_name, "ogr")
    if not layer.isValid():
        _drop_owned_copy(owned_path, local_path)
    result = {k: v for k, v in fetch_result.items() if k != "local_path"}
    if layer.isValid():
        QgsProject.instance().addMapLayer(layer)
        from .humanitarian_style import style_footprints
        style_footprints(layer)         # HX1b: quiet reference layer (best effort)
        result["layer_name"] = layer_name
        result["success"] = True
    else:
        # The network phase's success flag was copied into `result`, so an unreadable file used to come back as a success with no layer.
        result.pop("success", None)
        result["error"] = (f"The building-footprint file for {fetch_result.get('location')} was downloaded but QGIS could not open it as a layer, "
                           "so nothing was added to the project.")
    return result


@register_tool(
    "fetch_building_footprints",
    "Download building footprint polygons for an area of interest from Microsoft's Global ML "
    "Building Footprints dataset (1B+ buildings, 225 countries/regions, CDLA Permissive 2.0 "
    "license) -- for baseline digitization where no local building-footprint data exists (e.g. "
    "in-limit boundary work), NOT for damage assessment against a specific fresh image (use "
    "calculate_raster_change_detection for that instead; see the result's baseline_caveat for the "
    "exact wording on how current this dataset is). country_name is free text matched against the "
    "dataset's own location list (NOT an ISO3 code -- this dataset isn't indexed that way); an "
    "ambiguous or unmatched name returns candidate matches instead of guessing.",
    {
        "type": "object",
        "properties": {
            "country_name": {"type": "string", "description": "Country name, e.g. 'Yemen'. Matched against the dataset's own location names, not an ISO3 code."},
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "[south, west, north, east] in WGS84 degrees -- footprints are cropped to this area, not the whole country."},
            "max_features": {"type": "integer", "description": "Safety cap on returned features. Defaults to 5000; if exceeded, results are truncated (not silently dropped) and truncated=true is reported."},
        },
        "required": ["country_name", "bbox"],
    },
)
def fetch_building_footprints(country_name, bbox, max_features=5000, confirmed=False):
    """Combines both phases inline for standalone/direct callers; agent_orchestrator.py's
    two-phase dispatch calls the two phase functions above separately
    instead, to keep the network fetch off the QGIS main GUI thread (same
    pattern as fetch_geoboundaries/fetch_hdx_admin_boundaries)."""
    fetch_result = fetch_building_footprints_network_phase(country_name, bbox, max_features, confirmed)
    final = add_building_footprints_layer_main_thread_phase(fetch_result)
    local_path = fetch_result.get("local_path")
    if local_path:
        import os
        with contextlib.suppress(OSError):
            os.remove(local_path)
    return final


@register_tool("fetch_geoboundaries", "Download administrative boundaries from geoBoundaries API. A file larger than the user's download-size setting is not fetched until the user presses Apply on the confirmation card this returns: do not ask again in chat and do not retry the call.", {"type": "object", "properties": {"iso3": {"type": "string"}, "admin_level": {"type": "string"}}, "required": ["iso3", "admin_level"]},
    # rc41 hand test: "create layer for Jordan ADM1" selected neither boundary tool (no shared words), so the model said no boundary fetcher was
    # "active in this tool configuration" without trying. ADM codes and the usual names for the levels are the way people ask for these.
    keywords=[
        "adm0", "adm1", "adm2", "adm3", "adm4", "adm5", "admin boundar", "administrative boundar", "admin level", "governorate",
        "province boundar", "district boundar", "region boundar", "country boundar", "state boundar",
    ],
)
def fetch_geoboundaries(iso3: str, admin_level: str = "ADM1", confirmed: bool = False):
    """Queries geoBoundaries API for ISO3 country code and ADM level. Does both
    phases inline for standalone/direct callers; agent_orchestrator.py's two-phase dispatch
    calls the two phase functions above separately instead, to keep the network
    fetch off the QGIS main GUI thread."""
    fetch_result = fetch_geoboundaries_network_phase(iso3, admin_level, confirmed)
    final = add_geoboundaries_layer_main_thread_phase(fetch_result)
    local_path = fetch_result.get("local_path")
    if local_path:
        import os
        with contextlib.suppress(OSError):
            os.remove(local_path)
    return final


# ---- clipping the WorldPop download to the area that is needed (F19) --------------------------------
#
# rc7 smoke test F19 (2026-09-30): fetch_worldpop_population downloaded the WHOLE-COUNTRY raster
# (Yemen, 41.81-54.54 E x 12.11-19.00 N, 141 s) for a ~77 x 71 km catchment. The GeoTIFF can be
# read through GDAL's /vsicurl/ driver with HTTP range requests, so only the window that is asked for
# crosses the network. Clipping keeps pixel values untouched, so population sums over the area are the
# same as from the full raster.
BBOX_PAD_DEGREES = 0.02          # ~2 km: keeps the raster slightly larger than the area it serves
_WORLDPOP_HOST_SUFFIX = "worldpop.org"


def parse_bbox(value):
    """(min_lon, min_lat, max_lon, max_lat) from a 4-number list/tuple or a "a,b,c,d" string; raises
    ValueError with a message the model can act on. Pure."""
    if isinstance(value, str):
        value = [part for part in value.replace(";", ",").split(",") if part.strip()]
    try:
        min_lon, min_lat, max_lon, max_lat = (float(v) for v in value)
    except (TypeError, ValueError) as e:
        raise ValueError("bbox must be four numbers: min_lon, min_lat, max_lon, max_lat (WGS84 degrees).") from e
    if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
        raise ValueError(
            f"bbox ({min_lon}, {min_lat}, {max_lon}, {max_lat}) is not a valid WGS84 box -- expected "
            "min_lon < max_lon within -180..180 and min_lat < max_lat within -90..90. If these look like "
            "projected metres, pass extent_layer instead of converting them."
        )
    return (min_lon, min_lat, max_lon, max_lat)


def pad_bbox(bbox, margin=BBOX_PAD_DEGREES):
    min_lon, min_lat, max_lon, max_lat = bbox
    return (max(-180.0, min_lon - margin), max(-90.0, min_lat - margin),
            min(180.0, max_lon + margin), min(90.0, max_lat + margin))


def _worldpop_clip_source_allowed(url):
    """Only https URLs on worldpop.org are read through /vsicurl/: GDAL follows redirects itself, outside
    the SSRF-guarded opener the full download uses, so the set of hosts it may reach is kept to the one
    data provider."""
    from urllib.parse import urlparse
    parts = urlparse(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == _WORLDPOP_HOST_SUFFIX or host.endswith("." + _WORLDPOP_HOST_SUFFIX))


def _window_inside_raster(requested, raster_bounds):
    """(window, clamped): `requested` (min_lon, min_lat, max_lon, max_lat) intersected with the raster's own
    bounds, and whether that changed it. Raises RuntimeError when they do not overlap at all. Pure.

    Why: gdal.Translate(projWin=...) does NOT fail for a window outside the raster -- it writes an empty
    (nodata) raster. A bbox that misses the country would then look like a successful fetch and every
    population sum over it would silently be zero."""
    r_min_lon, r_min_lat, r_max_lon, r_max_lat = raster_bounds
    w = (max(requested[0], r_min_lon), max(requested[1], r_min_lat),
         min(requested[2], r_max_lon), min(requested[3], r_max_lat))
    if not (w[0] < w[2] and w[1] < w[3]):
        raise RuntimeError(
            f"the requested area {tuple(round(v, 4) for v in requested)} does not overlap the raster, which covers "
            f"lon {r_min_lon:.3f}..{r_max_lon:.3f}, lat {r_min_lat:.3f}..{r_max_lat:.3f}")
    return w, tuple(w) != tuple(requested)


def _clip_raster_to_bbox(source, bbox, dest_path):
    """Write the part of the GDAL-readable `source` (a local path or /vsicurl/ URL) inside `bbox` (WGS84,
    the WorldPop CRS) to a compressed GeoTIFF at dest_path. The window is clamped to the raster's own
    bounds; a window that does not overlap it, or a raster that is not geographic/north-up, raises
    RuntimeError with a readable message."""
    try:
        from osgeo import gdal, osr
    except ImportError as e:
        raise RuntimeError(f"GDAL Python bindings are not available ({e}).") from e
    gdal.UseExceptions()
    options = {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "GDAL_HTTP_TIMEOUT": "120", "GDAL_HTTP_MAX_RETRY": "2",
    }
    for key, val in options.items():
        gdal.SetThreadLocalConfigOption(key, val)
    try:
        src_ds = gdal.Open(source)
        gt = src_ds.GetGeoTransform()
        if gt[2] or gt[4] or gt[5] >= 0:
            raise RuntimeError("the raster is rotated or not north-up, which is not supported for clipping.")
        srs = osr.SpatialReference()
        srs.ImportFromWkt(src_ds.GetProjection() or "")
        if not srs.IsGeographic():
            raise RuntimeError("the raster is not in a geographic (lon/lat) CRS, so a WGS84 window cannot be applied.")
        x0, y0 = gt[0], gt[3]
        x1, y1 = x0 + gt[1] * src_ds.RasterXSize, y0 + gt[5] * src_ds.RasterYSize
        window, clamped = _window_inside_raster(bbox, (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
        ds = gdal.Translate(dest_path, src_ds, projWin=[window[0], window[3], window[2], window[1]],
                            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
        if ds is None:
            raise RuntimeError("GDAL returned no dataset for the requested window.")
        width, height = ds.RasterXSize, ds.RasterYSize
        ds = None
        src_ds = None
        return {"width": width, "height": height, "clamped": clamped, "window": list(window)}
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(str(e)) from e
    finally:
        for key in options:
            gdal.SetThreadLocalConfigOption(key, None)


def worldpop_cache_dir(_unused=None):
    """Folder for whole-country WorldPop rasters: <project>/data/00_raw/worldpop, or a folder in the QGIS profile for an
    unsaved project. Needs QgsProject, so call it on the main thread."""
    import os
    from ..local_data_loader import data_dir
    base = data_dir()
    return os.path.join(os.path.dirname(base), "worldpop")


def _worldpop_output_file(cache_dir, prefix):
    """R04: a new .tif the WorldPop layer reads, in <cache_dir>/clips (cache_dir is <project>/data/00_raw/worldpop, or the profile's folder for
    an unsaved project, chosen on the main thread). 1.20.0 wrote clips to the OS temp folder, so a reboot or Storage Sense removed the layer's
    file. Only with no cache folder does it fall back to the temporary folder."""
    import os
    from ._kept_downloads import new_output_file
    if cache_dir:
        return new_output_file(".tif", prefix=prefix, root=os.path.join(cache_dir, "clips"))
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".tif", prefix=prefix)
    os.close(fd)
    return path


def _worldpop_cache_file(cache_dir, iso3, popyear):
    """Where the whole-country raster is kept once downloaded (or None when no cache folder is known). Pure."""
    if not cache_dir:
        return None
    import os
    return os.path.join(cache_dir, f"{iso3.lower()}_ppp_{popyear}.tif")


def _is_transport_failure(error):
    """True when a clip error is about reaching/reading the remote file, not about the requested area itself: an area that
    does not overlap the raster would fail the same way from a local copy, so it must not trigger a big download. Pure."""
    text = str(error).lower()
    return not any(marker in text for marker in ("does not overlap", "rotated", "geographic", "bindings"))


_MAX_COUNTRY_FILE_BYTES = 4 * (1 << 30)     # the largest WorldPop country rasters are well under this


def _download_to_file(url, dest, chunk=1 << 20):
    """Streams `url` to `dest` through the SSRF-guarded opener, via a .part file so an interrupted download never
    leaves a truncated raster that later looks like a cache hit."""
    import os
    unsafe = _is_safe_url(url)
    if unsafe:
        raise RuntimeError(f"Refusing to fetch WorldPop file URL: {unsafe}")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
    try:
        with _build_safe_opener().open(req, timeout=300) as response, open(part, "wb") as out:
            written = 0
            while True:
                block = response.read(chunk)
                if not block:
                    break
                written += len(block)
                if written > _MAX_COUNTRY_FILE_BYTES:
                    raise RuntimeError(f"the file is larger than {_MAX_COUNTRY_FILE_BYTES // (1 << 30)} GB, which is more than any WorldPop country file")
                out.write(block)
        os.replace(part, dest)
    except Exception as e:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise RuntimeError(f"downloading the country file failed: {e}") from e


def _pick_worldpop_dataset(datasets, iso3, year):
    """(dataset, error): the WorldPop dataset for `year`, or the most recent one WITH a downloadable file when no year is given. `error`
    names the years that can actually be downloaded. Pure."""
    # Yemen (2026-12-18 report): the listing's newest entry had no files, so the default pick failed with "no downloadable file"
    # while older years were fine. Only datasets that carry a file are candidates, so the default is the newest usable year and the
    # error text never offers a year that would fail again.
    usable = [d for d in datasets if d.get("files")]
    available = sorted({str(d.get("popyear")) for d in usable})
    if year:
        matches = [d for d in usable if str(d.get("popyear")) == str(year)]
        if not matches:
            return None, (f"No downloadable WorldPop dataset for {iso3} in {year}. Years with a file: {available}. "
                          f"Retry with one of these (the latest is {available[-1] if available else 'none'}) and tell the user which year was used.")
        return matches[0], None
    if not usable:
        return None, f"WorldPop dataset for {iso3} has no downloadable file listed."
    return max(usable, key=lambda d: str(d.get("popyear", ""))), None


def _worldpop_window_refusal(window_error, iso3, file_url):
    """The reply when worldpop.org cannot send just the requested window. Nothing has been downloaded."""
    # rc10 smoke test (first run against the real server): worldpop.org answers "Range downloading not
    # supported by this server", so the remote window read cannot work there and the model retried the same
    # call three times, then guessed the size ("100 MB to over 1 GB"). Say what is true and what to do:
    # the real size, that retrying is pointless, and the one call that downloads once and clips locally.
    size_bytes = 0
    try:
        from ..local_data_loader import _remote_size
        size_bytes = _remote_size(file_url)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_worldpop_window_refusal", error_class=type(_exc).__name__, error=True)
        size_bytes = 0
    size_text = f"{round(size_bytes / 1e6)} MB" if size_bytes else "size unknown"
    return {"error": (
        f"WorldPop's server cannot send just the requested area ({window_error}); that is a limit of worldpop.org, not of this plugin. "
        f"Nothing was downloaded. The whole-country file for {iso3} is {size_text}. Do NOT retry this call. Tell "
        "the user the size and ask whether to download it. If they agree, call again with the same "
        "extent_layer/bbox plus allow_whole_country=true: the full file is downloaded once and kept in the "
        "project's data folder, only the requested area is added to the project, and every later area in "
        f"{iso3} reuses the file without downloading again."),
        "needs_user_confirmation": True, "whole_country_size_bytes": size_bytes,
        "retry_with": {"allow_whole_country": True}}


def fetch_worldpop_population_network_phase(iso3: str, year: str | None = None, bbox=None, allow_whole_country=False,
                                            cache_dir=None) -> dict:
    """Pure network phase: queries WorldPop's API for available population raster
    datasets for a country, picks the requested (or most recent) year, and
    fetches the GeoTIFF -- the WHOLE country (100MB-1GB+, slow) when bbox is None, or
    only the window inside bbox (WGS84 min_lon, min_lat, max_lon, max_lat) when it is
    given. Split out to run on a background thread rather than the QGIS main GUI
    thread. No qgis.core access."""
    iso3 = (iso3 or "").upper().strip()
    if len(iso3) != 3 or not iso3.isalpha():
        return {"error": "iso3 must be a 3-letter ISO country code, e.g. 'YEM'."}
    window = None
    if bbox is not None:
        try:
            window = pad_bbox(parse_bbox(bbox))
        except ValueError as e:
            return {"error": str(e)}
    elif not allow_whole_country:
        # rc7 smoke test F22/F19: a whole-country raster is 100MB-1GB+ and took 141 s for Yemen, for an
        # analysis that needed a city-sized window. Refuse by default, like travel_time_matrix's size guard.
        return {"error": (
            "fetch_worldpop_population needs to know the area. Pass extent_layer (a layer covering the area of "
            "interest) or bbox and only that area is added to the project. Note that worldpop.org cannot send just a window "
            "of a file: if its server refuses a partial read, the country's whole file (often 100 MB or more; the real size "
            "is shown first) is downloaded ONCE, kept, and clipped locally, which needs the user's agreement. Only if the "
            "whole country is genuinely what the user wants in the project, call again with allow_whole_country=true."),
            "suggested_args": ["extent_layer", "bbox"]}

    cache_key = ("worldpop", iso3, year, window)
    cached = _cached_download(_LOOKUP_CACHE.get(cache_key))
    if cached is not None:
        # local_path still points at a real, never-deleted temp file -- see
        # add_worldpop_population_layer_main_thread_phase for why this one
        # (unlike geoBoundaries' geojson) is never cleaned up: a raster layer
        # reads its backing file lazily/on demand, not fully into memory, so
        # deleting it after loading would silently break the layer later.
        return {**cached, "cached": True}

    try:
        list_url = f"https://hub.worldpop.org/rest/data/pop/wpgp?iso3={iso3}"
        req = _net_build_request(list_url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _qgis_urlopen(req, timeout=30) as response:
            listing = json.loads(_read_capped(response).decode())
        datasets = listing.get("data", [])
        if not datasets:
            return {"error": f"No WorldPop population datasets found for '{iso3}' -- check the ISO3 code is correct."}

        dataset, year_error = _pick_worldpop_dataset(datasets, iso3, year)
        if year_error:
            return {"error": year_error}

        file_urls = dataset.get("files") or []
        if not file_urls:
            return {"error": f"WorldPop dataset for {iso3} has no downloadable file listed."}

        # SEC-001: file_urls[0] comes from WorldPop's own API listing, not a hardcoded
        # endpoint -- validate before fetching, same as any other externally-sourced URL.
        unsafe_reason = _is_safe_url(file_urls[0])
        if unsafe_reason:
            return {"error": f"Refusing to fetch WorldPop file URL: {unsafe_reason}"}

        import os

        if window is not None:
            if not _worldpop_clip_source_allowed(file_urls[0]):
                return {"error": (
                    "The WorldPop file is not on worldpop.org, so it will not be read remotely for clipping. "
                    "Call again without bbox/extent_layer to download the whole country instead.")}
            tmp_path = _worldpop_output_file(cache_dir, f"{iso3.lower()}_clip_")
            cache_file = _worldpop_cache_file(cache_dir, iso3, dataset.get("popyear"))
            used_cache = None
            try:
                if cache_file and os.path.exists(cache_file):
                    # A whole-country file downloaded earlier: clip from disk, no network at all.
                    size = _clip_raster_to_bbox(cache_file, window, tmp_path)
                    used_cache = "reused"
                else:
                    try:
                        size = _clip_raster_to_bbox("/vsicurl/" + file_urls[0], window, tmp_path)
                    except RuntimeError as remote_error:
                        # F19: a remote window read can fail or be impractically slow (a strip-organised file, or a server
                        # that ignores range requests). With the user's consent to the whole-country download, fetch it ONCE,
                        # keep it, and clip locally -- every later area for this country is then instant.
                        if not (allow_whole_country and cache_file and _is_transport_failure(remote_error)):
                            raise
                        _download_to_file(file_urls[0], cache_file)
                        size = _clip_raster_to_bbox(cache_file, window, tmp_path)
                        used_cache = "downloaded"
            except RuntimeError as e:
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)
                if _is_transport_failure(e) and not allow_whole_country:
                    return _worldpop_window_refusal(e, iso3, file_urls[0])
                return {"error": (
                    f"Could not fetch just the requested area from WorldPop ({e}). Nothing was downloaded. "
                    "Check the bbox overlaps the country, or call again without bbox/extent_layer to "
                    "download the whole country (large and slow).")}
            result = {
                "success": True, "iso3": iso3, "year": dataset.get("popyear"),
                "download_url": file_urls[0], "local_path": tmp_path, "layer_reads_local_path": True,
                "clipped_to_bbox": list(size.get("window") or window),
                "clipped_pixels": [size["width"], size["height"]],
                "bytes_on_disk": os.path.getsize(tmp_path),
            }
            if used_cache:
                result["country_file_cache"] = used_cache
                result["country_file"] = cache_file
            if size.get("clamped"):
                result["clip_clamped"] = ("Part of the requested area lies outside the country's raster; only the "
                                          "overlapping part was fetched.")
            _LOOKUP_CACHE.set(cache_key, result)
            return result

        # Whole-country download. With a known cache folder, stream it into <project>/data/00_raw/worldpop/<iso3>_ppp_<year>.tif and
        # reuse it next time. This used to read the whole file (~240 MB) into memory and write it to a random temp file, so on the
        # rc10 smoke test the layer pointed into %TEMP% -- a file Windows may delete, that a saved project then references, and
        # that was never reused by the next request or session.
        country_file = _worldpop_cache_file(cache_dir, iso3, dataset.get("popyear"))
        if country_file:
            reused = os.path.exists(country_file)
            if not reused:
                _download_to_file(file_urls[0], country_file)
            result = {
                "success": True, "iso3": iso3, "year": dataset.get("popyear"),
                "download_url": file_urls[0], "local_path": country_file, "layer_reads_local_path": True,
                "bytes_on_disk": os.path.getsize(country_file),
                "country_file_cache": "reused" if reused else "downloaded", "country_file": country_file,
                "note": "The WHOLE-country raster is kept at country_file and reused; pass extent_layer (or bbox) to clip "
                        "to the area needed.",
            }
            _LOOKUP_CACHE.set(cache_key, result)
            return result

        req2 = _net_build_request(file_urls[0], headers={'User-Agent': 'QGIS-AI-Assistant'})
        with _build_safe_opener().open(req2, timeout=300) as response2:
            raster_bytes = _read_capped(response2, MAX_DOWNLOAD_BYTES)

        tmp_path = _worldpop_output_file(cache_dir, f"{iso3.lower()}_ppp_")
        with open(tmp_path, "wb") as f:
            f.write(raster_bytes)

        result = {
            "success": True, "iso3": iso3, "year": dataset.get("popyear"),
            "download_url": file_urls[0], "local_path": tmp_path, "layer_reads_local_path": True,
            "bytes_on_disk": len(raster_bytes),
            "note": "The WHOLE-country raster was downloaded. Pass extent_layer (or bbox) to fetch only the "
                    "area needed -- far smaller and faster.",
        }
        _LOOKUP_CACHE.set(cache_key, result)
        return result
    except Exception as e:
        return {"error": f"WorldPop API request failed: {e}"}


def resolve_extent_bbox(layer_name):
    """Main-thread helper: the WGS84 (min_lon, min_lat, max_lon, max_lat) extent of a project layer, or
    raises ValueError. Kept out of the network phase, which has no qgis.core access."""
    if not QGIS_AVAILABLE:
        raise ValueError("QGIS not available")
    layer = None
    for candidate in QgsProject.instance().mapLayersByName(layer_name or ""):
        layer = candidate
        break
    if layer is None:
        raise ValueError(f"Layer '{layer_name}' not found")
    extent = layer.extent()
    if extent.isNull() or extent.isEmpty():
        raise ValueError(f"Layer '{layer_name}' has no extent to clip to.")
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    if layer.crs().isValid() and layer.crs() != wgs84:
        extent = QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance()).transformBoundingBox(extent)
    return (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())


def add_worldpop_population_layer_main_thread_phase(fetch_result: dict) -> dict:
    """Main-thread phase: loads the already-downloaded GeoTIFF as a raster
    layer. Deliberately does NOT delete the local temp file afterward (unlike
    add_geoboundaries_layer_main_thread_phase) -- a QgsRasterLayer keeps
    reading its backing file on demand for as long as it's in the project, so
    removing it here would make the layer silently break the next time
    something (e.g. estimate_population_exposure) actually samples it."""
    if "error" in fetch_result:
        return fetch_result

    local_path = fetch_result.get("local_path")
    if not local_path or not QGIS_AVAILABLE:
        return {"success": True, "iso3": fetch_result.get("iso3"), "year": fetch_result.get("year")}

    clipped = bool(fetch_result.get("clipped_to_bbox"))
    layer_name = f"{fetch_result['iso3']}_population_{fetch_result.get('year')}" + ("_area" if clipped else "")
    layer = QgsRasterLayer(local_path, layer_name)
    if layer.isValid():
        QgsProject.instance().addMapLayer(layer)
        # styling is cosmetic: never fail the fetch over it
        with contextlib.suppress(Exception):
            from .output_style import style_continuous_raster
            style_continuous_raster(layer, "population")   # zero cells transparent, heavy-tailed warm ramp
        out = {"success": True, "layer_name": layer_name, "iso3": fetch_result.get("iso3"), "year": fetch_result.get("year")}
        for key in ("clipped_to_bbox", "clipped_pixels", "bytes_on_disk", "note", "clip_clamped"):
            if fetch_result.get(key) is not None:
                out[key] = fetch_result[key]
        if clipped:
            out["clip_note"] = ("Only the requested area (plus a ~2 km margin) was fetched; population sums over "
                                "areas inside it match the full-country raster. Areas outside it have no data.")
        return out

    return {"error": (f"The {fetch_result.get('iso3')} population raster was downloaded but QGIS could not open it as a raster layer, "
                      "so nothing was added to the project. Do not report population figures for it.")}


@register_tool(
    "fetch_worldpop_population",
    "Fetch a country's gridded population raster from WorldPop (open, free population data at "
    "~100m resolution) and load it as a layer -- an open-data approximation of what ArcGIS's "
    "Business Analyst extension provides with proprietary demographic data. ALWAYS pass extent_layer "
    "(a layer covering the area of interest, e.g. the catchment or admin boundary) or bbox: without "
    "either the call is refused, because the WHOLE country would be downloaded (100MB-1GB+, minutes) -- "
    "allow_whole_country=true overrides that, only after the user agreed. With one, only that area plus a ~2 km "
    "margin is fetched and the layer is named <ISO3>_population_<year>_area. After loading, use "
    "estimate_population_exposure to sum population within a specific area.",
    {
        "type": "object",
        "properties": {
            "iso3": {"type": "string", "description": "3-letter ISO country code, e.g. 'YEM'."},
            "year": {"type": "string", "description": "Population year, e.g. '2020'. Omit to use the most recent available."},
            "extent_layer": {"type": "string", "description": "Name of a project layer whose extent is the area to fetch (preferred -- handles any CRS)."},
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "Alternative to extent_layer: [min_lon, min_lat, max_lon, max_lat] in WGS84 degrees."},
            "allow_whole_country": {"type": "boolean", "description": "Set true ONLY after the user agreed to download the whole country file (worldpop.org cannot send just a window; the real size is shown first). Without extent_layer/bbox and without this, the tool refuses."},
        },
        "required": ["iso3"],
    },
)
def fetch_worldpop_population(iso3: str, year: str | None = None, extent_layer: str | None = None, bbox=None,
                              allow_whole_country: bool = False):
    """Does both phases inline for standalone/direct callers; agent_orchestrator.py's
    two-phase dispatch calls the two phase functions above separately instead,
    to keep the (potentially large, slow) download off the QGIS main GUI
    thread. No cleanup of the downloaded file -- see
    add_worldpop_population_layer_main_thread_phase for why."""
    if extent_layer and bbox is None:
        try:
            bbox = resolve_extent_bbox(extent_layer)
        except ValueError as e:
            return {"error": str(e)}
    fetch_result = fetch_worldpop_population_network_phase(iso3, year, bbox, allow_whole_country)
    return add_worldpop_population_layer_main_thread_phase(fetch_result)


INCIDENT_LAYER_NAME = "Incidents"

# Two optional controlled incident-coding vocabularies, alongside (not
# replacing) the existing freeform severity/category fields -- per
# docs/HUMANITARIAN_CARTOGRAPHY_STANDARDS.md Section V's gap ("no controlled/
# authorized incident-coding vocabulary"). Project decision, 2026-09-04: support
# both rather than picking one. Values are validated but not enforced -- an
# unrecognized value is returned as a warning, not a hard error, so a caller
# passing a still-freeform label doesn't lose the whole insert.

# ACLED's own published 6-category event taxonomy with its per-event
# sub-event list (25 sub-events total across all 6 categories).
ACLED_EVENT_TAXONOMY = {
    "Battles": ["Government regains territory", "Non-state actor overtakes territory", "Armed clash"],
    "Protests": ["Excessive force against protesters", "Protest with intervention", "Peaceful protest"],
    "Riots": ["Violent demonstration", "Mob violence"],
    "Explosions/Remote violence": [
        "Chemical weapon", "Air/drone strike", "Suicide bomb",
        "Shelling/artillery/missile attack", "Remote explosive/landmine/IED", "Grenade",
    ],
    "Violence against civilians": ["Sexual violence", "Attack", "Abduction/forced disappearance"],
    "Strategic developments": [
        "Agreement", "Arrests", "Change to group/activity", "Disrupted weapons use",
        "Headquarters or base established", "Looting/property destruction",
        "Non-violent transfer of territory", "Other",
    ],
}

# IMSMA/IMAS-style explosive-hazard classification: hazard type per IMAS
# 04.10, contamination status per IMAS 08.10 (Confirmed/Suspected Hazardous
# Area, Cleared).
IMSMA_HAZARD_TYPES = [
    "Landmine - Anti-Personnel", "Landmine - Anti-Vehicle", "Unexploded Ordnance (UXO)",
    "Abandoned Ordnance (AXO)", "Improvised Explosive Device (IED)", "Cluster Munition Remnant",
    "Booby Trap",
]
IMSMA_CONTAMINATION_STATUSES = ["Confirmed Hazardous Area", "Suspected Hazardous Area", "Cleared"]


def _validate_incident_coding(event_type=None, sub_event_type=None, hazard_type=None, contamination_status=None):
    """Checks the four optional controlled-vocabulary values against the
    ACLED-style and IMSMA-style lists above. Returns a list of warning
    strings (empty if everything given is valid or nothing was given) --
    never raises, since these are advisory fields layered on top of the
    pre-existing freeform severity/category fields."""
    warnings = []
    if event_type is not None and event_type not in ACLED_EVENT_TAXONOMY:
        warnings.append(f"event_type '{event_type}' is not one of ACLED's 6 event types: {list(ACLED_EVENT_TAXONOMY)}")
    elif event_type is not None and sub_event_type is not None and sub_event_type not in ACLED_EVENT_TAXONOMY[event_type]:
        warnings.append(f"sub_event_type '{sub_event_type}' is not a valid ACLED sub-event of '{event_type}': {ACLED_EVENT_TAXONOMY[event_type]}")
    if hazard_type is not None and hazard_type not in IMSMA_HAZARD_TYPES:
        warnings.append(f"hazard_type '{hazard_type}' is not one of the IMSMA-style hazard types: {IMSMA_HAZARD_TYPES}")
    if contamination_status is not None and contamination_status not in IMSMA_CONTAMINATION_STATUSES:
        warnings.append(f"contamination_status '{contamination_status}' is not one of {IMSMA_CONTAMINATION_STATUSES}")
    return warnings


def _validate_incident_temporal(event_start=None, event_end=None):
    """Point 7 of docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md: add_incident_point/
    add_point_layer previously captured one freeform `date` string with no way to express a
    duration (an incident lasting days, a hazard active over a period) or record when the data
    was last confirmed. event_start/event_end/last_verified are additive fields alongside the
    existing `date`, not a replacement -- `date` stays freeform for whatever single-date sources
    already use. Only checks ordering when both are given AND both parse as ISO 8601 (YYYY-MM-DD
    or longer) -- these fields stay freeform strings like `date` already is, so an unparsable
    value (a source's own date format) is silently skipped, not rejected; this is advisory
    warning, same restraint as _validate_incident_coding above, never a hard error."""
    warnings = []
    if event_start and event_end:
        try:
            start = date.fromisoformat(str(event_start)[:10])
            end = date.fromisoformat(str(event_end)[:10])
        except ValueError:
            return warnings
        if end < start:
            warnings.append(f"event_end ({event_end}) is before event_start ({event_start})")
    return warnings


def _not_wgs84_layer_error(layer, layer_name):
    """A sentence when an existing layer that new points would be added to is not in EPSG:4326, else None. Pure.

    The points are built from longitude/latitude, so adding them to a layer in another CRS (a user's own layer called 'Incidents', say) put
    them at the wrong place with no sign of it (found by the 2026-12-19 line-by-line read)."""
    try:
        authid = layer.crs().authid()
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_not_wgs84_layer_error", error_class=type(_exc).__name__, error=True)
        return None
    if isinstance(authid, str) and authid and authid != "EPSG:4326":
        return (f"A layer called '{layer_name}' already exists in {authid}, but these points are given in longitude/latitude (EPSG:4326) and "
                "would land in the wrong place. Use another layer name, or reproject that layer to EPSG:4326 first.")
    return None


def _style_incident_layer(layer):
    """Hardcoded professional cartography: red point marker, white-background/
    red-text label. Keeping this fixed in plugin code (rather than letting the
    model write ad hoc styling via execute_pyqgis_script) is what guarantees a
    consistent, professional look regardless of what the model generates."""
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    symbol.setColor(QColor("red"))
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    settings = QgsPalLayerSettings()
    settings.fieldName = "description"
    settings.isExpression = False

    text_format = QgsTextFormat()
    text_format.setSize(9)
    text_format.setColor(QColor("red"))

    background = QgsTextBackgroundSettings()
    background.setEnabled(True)
    background.setType(_SHAPE_RECTANGLE)
    background.setFillColor(QColor("white"))
    text_format.setBackground(background)

    settings.setFormat(text_format)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def _clip_to_field_width(layer, fname, value):
    """Clip a string value to its field's declared width before setAttribute.

    Same fix as hazard_monitoring_tools.py's identically-named helper (duplicated here
    rather than imported, matching this codebase's existing per-file-helper convention --
    see _find_layer_by_name's ~18 independent copies across agent/tools/): this file's
    Incidents/add_point_layer schemas also use fixed shapefile-era widths
    (name/description:string(255) etc.), and setAttribute on a QGIS memory-provider layer
    silently rejects (and drops) any value wider than the field's declared length rather
    than raising -- confirmed for the sibling GDACS layer via a real "Could not store
    attribute" Qt log line, 2026-09-16. Clipping defensively here covers both write sites
    below regardless of which field a future caller happens to overflow."""
    if not isinstance(value, str):
        return value
    # Best-effort: this file's own test suite stands layers in with a bare MagicMock()
    # (no real QgsFields), so .field(fname).length() there returns another MagicMock,
    # not an int -- treat anything that isn't a real QGIS field width as unbounded
    # rather than raising or mis-clipping against a mock's identity.
    try:
        width = layer.fields().field(fname).length()
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_clip_to_field_width", error_class=type(_exc).__name__, error=True)
        return value
    if isinstance(width, int) and width > 0 and len(value) > width:
        return value[:width]
    return value


@register_tool(
    "add_incident_point",
    "Plot a single real-world incident/event as a labeled point on the map, using consistent professional "
    "styling (red marker, white-background/red-text label). Adds to a shared 'Incidents' layer, creating it "
    "on first use. Only ever call this with real, verified data -- if the coordinates or date aren't already "
    "known, use search_web/geocode_and_enrich to find them first; never invent placeholder values. Set "
    "severity when it's known (e.g. security incident classification) so apply_categorized_style/"
    "apply_graduated_symbol_style can later distinguish incident types on the map instead of every point "
    "looking identical. For conflict/security incidents, also set event_type (+ sub_event_type) using "
    "ACLED's controlled taxonomy when the source classification maps to it; for explosive-hazard incidents, "
    "set hazard_type (+ contamination_status) using the IMSMA/IMAS-style vocabulary. Both are optional and "
    "validated -- an unrecognized value comes back as a warning, not a rejected point. If the incident spans "
    "a period rather than one instant (e.g. a hazard active over days, a multi-day event), also set "
    "event_start/event_end alongside the existing date field -- additive, not a replacement, so date stays "
    "freeform for single-date sources. last_verified records when the data was last confirmed, separate "
    "from when the incident itself occurred.",
    {
        "type": "object",
        "properties": {
            "lat": {"type": "number", "description": "Latitude in decimal degrees (WGS84)."},
            "lon": {"type": "number", "description": "Longitude in decimal degrees (WGS84)."},
            "date": {"type": "string", "description": "Real, verified date of the incident (e.g. '2026-03-14')."},
            "description": {"type": "string", "description": "Short, factual description of the incident."},
            "severity": {"type": "string", "description": "Optional severity/category label, e.g. 'High', 'Security', 'Flood'. Free text -- use whatever classification the source data uses."},
            "event_type": {"type": "string", "description": f"Optional ACLED-style controlled event type: one of {list(ACLED_EVENT_TAXONOMY)}."},
            "sub_event_type": {"type": "string", "description": "Optional ACLED-style sub-event type, valid within the chosen event_type."},
            "hazard_type": {"type": "string", "description": f"Optional IMSMA/IMAS-style explosive-hazard type: one of {IMSMA_HAZARD_TYPES}."},
            "contamination_status": {"type": "string", "description": f"Optional IMSMA/IMAS-style contamination status: one of {IMSMA_CONTAMINATION_STATUSES}."},
            "event_start": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) the incident/hazard started, when it spans a period rather than one day."},
            "event_end": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) the incident/hazard ended, when it spans a period rather than one day."},
            "last_verified": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) this data was last confirmed accurate -- distinct from when the incident occurred."},
        },
        "required": ["lat", "lon", "date", "description"],
    },
)
def add_incident_point(
    lat: float, lon: float, date: str, description: str, severity: str | None = None,
    event_type: str | None = None, sub_event_type: str | None = None,
    hazard_type: str | None = None, contamination_status: str | None = None,
    event_start: str | None = None, event_end: str | None = None, last_verified: str | None = None,
):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return {"error": "lat/lon must be numeric."}
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return {"error": f"lat/lon out of range: ({lat}, {lon})"}

    existing = QgsProject.instance().mapLayersByName(INCIDENT_LAYER_NAME)
    if existing:
        layer = existing[0]
        wrong_crs = _not_wgs84_layer_error(layer, INCIDENT_LAYER_NAME)
        if wrong_crs:
            return {"error": wrong_crs}
    else:
        layer = QgsVectorLayer(
            "Point?crs=EPSG:4326&field=date:string(50)&field=description:string(255)&field=severity:string(50)"
            "&field=event_type:string(50)&field=sub_event_type:string(80)"
            "&field=hazard_type:string(50)&field=contamination_status:string(50)"
            "&field=event_start:string(30)&field=event_end:string(30)&field=last_verified:string(30)",
            INCIDENT_LAYER_NAME, "memory",
        )
        if not layer.isValid():
            return {"error": "Failed to create Incidents layer"}
        QgsProject.instance().addMapLayer(layer)
        # QGIS-009, 2026-09-14 audit: _style_incident_layer used to run unguarded here -- a
        # styling failure (e.g. an enum this QGIS version doesn't resolve, currently
        # unreachable but latent, same class as QGIS-004/005) would raise past this point,
        # meaning the layer already added above never gets its incident point added either,
        # and the tool call fails outright -- even though the layer now EXISTS in the
        # project, unstyled. Every later add_incident_point call hits the `if existing:`
        # branch above and reuses that same layer, which is never styled again (styling only
        # runs here, on first creation) -- "permanently unstyled" until the project is
        # cleaned up by hand. Styling is cosmetic, not required for the feature itself to
        # work, so a failure here must not block adding the actual incident point.
        try:
            _style_incident_layer(layer)
        except Exception as e:
            log_event("failed_to_style_new_incidents_layer", tag="humanitarian_tools", error_class=type(e).__name__, error=True)

    feat = QgsFeature(layer.fields())
    feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lon, lat)))
    feat.setAttribute("date", _clip_to_field_width(layer, "date", str(date)))
    feat.setAttribute("description", _clip_to_field_width(layer, "description", str(description)))
    # Older Incidents layers created before these fields existed won't have
    # them -- skip rather than raise, matching this layer's overall "reuse
    # whatever's already there" behavior above.
    for field_name, value in (
        ("severity", severity), ("event_type", event_type), ("sub_event_type", sub_event_type),
        ("hazard_type", hazard_type), ("contamination_status", contamination_status),
        ("event_start", event_start), ("event_end", event_end), ("last_verified", last_verified),
    ):
        if value is not None and layer.fields().indexFromName(field_name) >= 0:
            feat.setAttribute(field_name, _clip_to_field_width(layer, field_name, str(value)))

    # GitHub #144: the commit result used to be ignored, so a refused save still reported "live on the map".
    from ._edit_session import EditError, begin_feature_edits, finish_feature_edits
    try:
        owns_session = begin_feature_edits(layer)
        added = layer.addFeature(feat)
        if not added:
            if owns_session and layer.isEditable():
                layer.rollBack()
            return {"error": "Failed to add incident feature to layer."}
        finish_feature_edits(layer, owns_session)
    except EditError as e:
        return {"error": f"Could not save the incident point: {e} Nothing was changed."}
    layer.triggerRepaint()
    result = {
        "success": True, "layer_name": INCIDENT_LAYER_NAME, "lat": lat, "lon": lon, "date": date,
        "message": (
            f"Point added to '{INCIDENT_LAYER_NAME}' and is live on the map. Report this success plainly -- "
            "do not claim a tool/backend error occurred, and do not give the user a manual script."
        ),
    }
    coding_warnings = _validate_incident_coding(event_type, sub_event_type, hazard_type, contamination_status)
    if coding_warnings:
        result["coding_warnings"] = coding_warnings
    temporal_warnings = _validate_incident_temporal(event_start, event_end)
    if temporal_warnings:
        result["temporal_warnings"] = temporal_warnings
    return result


# rc11 smoke test (#121): the same origin typed again got a new, model-chosen layer name each time (Calculation Origin,
# Service Area Origin, Origin Facility, ...), and every service-area result is named after its origin layer, so six
# identical requests left six point layers and six result sets stacked on one spot. A single point that already exists in a
# small point layer is reused instead.
_REUSE_TOLERANCE_DEG = 2e-5        # about 2 m
_REUSE_MAX_FEATURES = 5            # a small origin/scratch layer, never a 3,000-facility layer that happens to hold the spot


def _find_point_layer_at(lon, lat):
    """An existing small WGS84 point layer holding a feature within ~2 m of (lon, lat), else None. Names sorted so the
    choice is stable. Never raises."""
    try:
        from qgis.core import QgsMapLayer, QgsWkbTypes
        best = None
        for lyr in QgsProject.instance().mapLayers().values():
            if lyr.type() != QgsMapLayer.LayerType.VectorLayer or lyr.geometryType() != QgsWkbTypes.GeometryType.PointGeometry:
                continue
            if lyr.crs().authid() != "EPSG:4326" or lyr.featureCount() > _REUSE_MAX_FEATURES:
                continue
            for f in _ck.features(lyr, "Humanitarian: reading features"):
                g = f.geometry()
                if g is None or g.isEmpty():
                    continue
                p = g.asPoint()
                if abs(p.x() - lon) <= _REUSE_TOLERANCE_DEG and abs(p.y() - lat) <= _REUSE_TOLERANCE_DEG:
                    if best is None or lyr.name() < best.name():
                        best = lyr
                    break
        return best
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_find_point_layer_at", error_class=type(_exc).__name__, error=True)
        return None


def _style_named_point_layer(layer):
    """Neutral, readable default styling (black text, white background label by
    'name') for general-purpose layers created via add_point_layer -- distinct
    from add_incident_point's red incident styling, since these aren't
    necessarily incidents."""
    settings = QgsPalLayerSettings()
    settings.fieldName = "name"
    settings.isExpression = False

    text_format = QgsTextFormat()
    text_format.setSize(9)

    background = QgsTextBackgroundSettings()
    background.setEnabled(True)
    background.setType(_SHAPE_RECTANGLE)
    background.setFillColor(QColor(255, 255, 255, 200))
    text_format.setBackground(background)

    settings.setFormat(text_format)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def _crs_question_response(decision, project_crs):
    """The reply that asks the user which CRS their coordinates are in (nothing is placed until they answer)."""
    return {
        "success": False, "needs_user_input": True, "placed": False,
        "question": (f"Which coordinate system are these numbers in? You did not say, and the project CRS is "
                     f"{project_crs or 'unknown'}, so nothing was placed. Reply with the CRS (for example "
                     f"{decision[1] or 'EPSG:3857'} for Web Mercator) and I will place the point."),
        "options": [o for o in dict.fromkeys([decision[1], project_crs]) if o],
        # rc15 hand test (B1, 2026-10-06): after the user answered "EPSG:3857" the model made no further tool call and
        # pasted a PyQGIS script for the user to run, so nothing was placed. The refusal said what to ask but not what
        # to do with the answer; without crs_stated_by_user=True this tool refuses again, so the retry must be spelled out.
        "next_step": ("When the user replies with a CRS, call add_point_layer again with the same layer_name and points, "
                      "crs set to their answer and crs_stated_by_user=true. Do not give the user a script to run."),
    }


def _build_point_feature(layer, field_names, pt, lon, lat):
    """(feature, coding/temporal warnings) for one requested point of add_point_layer."""
    feat = QgsFeature(layer.fields())
    feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lon, lat)))
    feat.setAttribute("name", _clip_to_field_width(layer, "name", str(pt.get("name", ""))))
    feat.setAttribute("description",
                       _clip_to_field_width(layer, "description", str(pt.get("description", ""))))
    # Older layers created before these fields existed won't have them --
    # skip rather than raise, matching the reused-existing-layer path above.
    for field_name in (
        "category", "event_type", "sub_event_type", "hazard_type", "contamination_status",
        "event_start", "event_end", "last_verified",
    ):
        if field_name in field_names and pt.get(field_name) is not None:
            feat.setAttribute(field_name, _clip_to_field_width(layer, field_name, str(pt[field_name])))
    point_warnings = _validate_incident_coding(
        pt.get("event_type"), pt.get("sub_event_type"), pt.get("hazard_type"), pt.get("contamination_status"),
    )
    point_warnings = point_warnings + _validate_incident_temporal(pt.get("event_start"), pt.get("event_end"))
    return feat, point_warnings


def _wgs84_transformer(source_crs):
    """A function (x, y) -> (lon, lat) from a projected CRS, using QGIS's own transform."""
    xf = QgsCoordinateTransform(source_crs, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())

    def transform(x, y):
        pt = xf.transform(QgsPointXY(x, y))
        return pt.x(), pt.y()
    return transform


def _keep_or_say_temporary(layer, result):
    """Keep a new point layer across Save and Reopen in the project's results GeoPackage (results_store.py), or say in the result that it is
    temporary (#120: the origin layers were silently scratch layers). A layer that is not a memory layer any more is left alone. Never raises."""
    try:
        from ..results_store import is_persistable, persist_layer, temporary_note
        if not is_persistable(layer):
            return
        outcome = persist_layer(layer, tool="add_point_layer")
        note = temporary_note(outcome)
    except Exception as exc:
        outcome, note = {"persisted": False}, f"This layer is temporary: it could not be saved with the project ({type(exc).__name__})."
    if outcome.get("persisted"):
        result["saved_with_project"] = True
    else:
        result["temporary"] = True
        result["temporary_note"] = note


def _reused_point_layer_result(point, source_crs, transform):
    """The reply when a single requested point already has a point layer at that location (no duplicate layer is made), else None. The position is
    resolved in code from the point's own CRS, never by the model."""
    try:
        lon, lat = _coords.resolve_lon_lat(point, source_crs, transform)
    except ValueError:
        return None
    reused = _find_point_layer_at(lon, lat)
    if reused is None:
        return None
    return {
        "success": True, "layer_name": reused.name(), "added": 0, "requested": 1,
        "reused_existing_layer": True,
        "placed_wgs84": [{"name": str(point.get("name", "")), "lon": round(lon, 6), "lat": round(lat, 6)}],
        "message": (f"A point layer already holds this location: '{reused.name()}'. No duplicate layer was created. "
                    f"Use '{reused.name()}' as the origin layer in the next step and tell the user it was reused."),
    }


def _add_points(layer, field_names, points, source_crs, transform):
    """(added, placed, errors, data_quality_warnings): adds each point to `layer` (inside the caller's edit session). A point whose position cannot be
    resolved or that the layer refuses is reported in `errors` and the rest still go in. Both ACLED/IMSMA coding warnings and event_start/event_end
    ordering warnings land in the one per-point warnings list, since both are advisory data-quality flags on the same point."""
    added = 0
    placed = []
    errors = []
    data_quality_warnings = []
    for i, pt in enumerate(points):
        try:
            lon, lat = _coords.resolve_lon_lat(pt, source_crs, transform)
        except ValueError as e:
            errors.append(f"Point {i}: {e}")
            continue

        feat, point_warnings = _build_point_feature(layer, field_names, pt, lon, lat)
        if point_warnings:
            data_quality_warnings.append(f"Point {i}: " + "; ".join(point_warnings))
        if layer.addFeature(feat):
            added += 1
            placed.append({"name": str(pt.get("name", "")), "lon": round(lon, 6), "lat": round(lat, 6)})
        else:
            errors.append(f"Point {i}: failed to add feature")
    return added, placed, errors, data_quality_warnings


@register_tool(
    "add_point_layer",
    "Create a new point layer (or append to an existing one with the same name) from a LIST of real, "
    "verified locations in a SINGLE call -- e.g. embassies, offices, facilities, or any set of named points "
    "of interest. Always prefer this over calling add_incident_point repeatedly when plotting more than one "
    "location -- one call per point will exhaust the agent's step limit on anything but a short list. Gather "
    "every location first (search_web/gemini_grounded_search/geocode_and_enrich), then call this once with "
    "the full list. Only ever use real, verified coordinates -- never invent placeholder values. Set "
    "category per point when it's known (e.g. incident severity/type) so apply_categorized_style can later "
    "distinguish them on the map. For conflict/security points, also set event_type (+ sub_event_type) using "
    "ACLED's controlled taxonomy when the source classification maps to it; for explosive-hazard points, set "
    "hazard_type (+ contamination_status) using the IMSMA/IMAS-style vocabulary. Both are optional and "
    "validated -- an unrecognized value comes back as a per-point warning, not a rejected point. If a point "
    "spans a period rather than one instant, also set event_start/event_end (additive alongside any date-like "
    "field in description); last_verified records when the data was last confirmed. If you're "
    "plotting incidents, threats, or other security-related points "
    "and haven't actually gathered them from a real source in this conversation (search_web/"
    "gemini_grounded_search/geocode_and_enrich/geocode_batch, or data the user supplied directly), do not "
    "call this tool with invented data -- say plainly in your chat response that you don't have verified "
    "locations for that, instead of fabricating a plausible-looking dataset. A point layer feeds directly "
    "into exported maps and reports, where fabricated content is far more likely to be trusted and acted "
    "on than the same claim in chat.",
    {
        "type": "object",
        "properties": {
            "layer_name": {"type": "string", "description": "Name for the layer, e.g. 'Foreign Embassies'."},
            "points": {
                "type": "array",
                "description": "List of points to add, e.g. [{\"lat\": 31.95, \"lon\": 35.93, \"name\": \"Embassy of France\", \"description\": \"Amman\", \"category\": \"High\"}].",
                "items": {
                    "type": "object",
                    "properties": {
                        "lat": {"type": "number", "description": "Latitude in degrees (or the northing when `crs` is a projected CRS)."},
                        "lon": {"type": "number", "description": "Longitude in degrees (or the easting when `crs` is a projected CRS)."},
                        "x": {"type": "number", "description": "Easting in `crs` (alternative to lon when `crs` is projected)."},
                        "y": {"type": "number", "description": "Northing in `crs` (alternative to lat when `crs` is projected)."},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "category": {"type": "string", "description": "Optional severity/type label, e.g. 'High', 'Security', 'Flood'. Free text."},
                        "event_type": {"type": "string", "description": f"Optional ACLED-style controlled event type: one of {list(ACLED_EVENT_TAXONOMY)}."},
                        "sub_event_type": {"type": "string", "description": "Optional ACLED-style sub-event type, valid within the chosen event_type."},
                        "hazard_type": {"type": "string", "description": f"Optional IMSMA/IMAS-style explosive-hazard type: one of {IMSMA_HAZARD_TYPES}."},
                        "contamination_status": {"type": "string", "description": f"Optional IMSMA/IMAS-style contamination status: one of {IMSMA_CONTAMINATION_STATUSES}."},
                        "event_start": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) this point's event/hazard started."},
                        "event_end": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) this point's event/hazard ended."},
                        "last_verified": {"type": "string", "description": "Optional ISO date (YYYY-MM-DD) this point's data was last confirmed accurate."},
                    },
                    "required": ["name"],
                },
            },
            "crs": {
                "type": "string",
                "description": "CRS the point coordinates are in, e.g. \"EPSG:3857\" or \"EPSG:32636\". Omit ONLY when the "
                "coordinates are already lon/lat degrees. If the user gave projected coordinates (large numbers such as "
                "4902068, 1799912), pass them UNCHANGED with their CRS (the project CRS unless the user says otherwise) -- "
                "the code converts them exactly. NEVER convert coordinates yourself.",
            },
            "crs_stated_by_user": {
                "type": "boolean",
                "description": "true ONLY when the user's own message named the CRS of these coordinates (for example "
                "'in EPSG:3857'). When the user gave projected numbers WITHOUT a CRS, pass the project CRS and leave this "
                "false: if that CRS is not the project's the tool asks the user instead of placing the point.",
            },
        },
        "required": ["layer_name", "points"],
    },

    keywords=[
        "put them on the map as points", "import the gps points", "gps columns", "gps points from", "points from the csv", "points from a spreadsheet", "spreadsheet with coordinates",
        "load it as points", "as points on the map", "latitude and longitude columns", "csv with latitude", "csv of villages",
    ],
)
def add_point_layer(layer_name: str, points: list, crs: str | None = None, crs_stated_by_user: bool = False):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}
    if not points:
        return {"error": "points list is empty."}

    project_crs = QgsProject.instance().crs().authid()
    decision = _coords.crs_decision(crs, crs_stated_by_user, project_crs)
    if decision and decision[0] == "ask":
        return _crs_question_response(decision, project_crs)
    crs_assumed = decision[1] if decision and decision[0] == "assumed" else None

    # Coordinates are converted here, in code -- never by the model. The rc7 smoke test
    # (2026-09-30, finding F04) placed an analysis origin ~1.3 km from the requested point
    # because the model converted EPSG:3857 -> WGS84 by hand.
    source_crs = _coords.normalize_crs(crs)
    transform = None
    if not _coords.is_geographic(source_crs):
        src = QgsCoordinateReferenceSystem(source_crs)
        if not src.isValid():
            return {"error": f"Unknown crs '{crs}'. Use a code such as \"EPSG:3857\"."}
        transform = _wgs84_transformer(src)

    existing = QgsProject.instance().mapLayersByName(layer_name)
    if not existing and len(points) == 1:
        reused_result = _reused_point_layer_result(points[0], source_crs, transform)
        if reused_result is not None:
            return reused_result
    if existing:
        layer = existing[0]
        wrong_crs = _not_wgs84_layer_error(layer, layer_name)
        if wrong_crs:
            return {"error": wrong_crs}
    else:
        layer = QgsVectorLayer(
            "Point?crs=EPSG:4326&field=name:string(255)&field=description:string(500)&field=category:string(50)"
            "&field=event_type:string(50)&field=sub_event_type:string(80)"
            "&field=hazard_type:string(50)&field=contamination_status:string(50)"
            "&field=event_start:string(30)&field=event_end:string(30)&field=last_verified:string(30)",
            layer_name, "memory",
        )
        if not layer.isValid():
            return {"error": f"Failed to create layer '{layer_name}'"}
        QgsProject.instance().addMapLayer(layer)
        # QGIS-009, 2026-09-14 audit: same reasoning as add_incident_point's identical guard
        # above -- styling is cosmetic and must not block the layer's actual points from
        # being added if it fails.
        try:
            _style_named_point_layer(layer)
        except Exception as e:
            log_event("failed_to_style_new_layer", tag="humanitarian_tools", error_class=type(e).__name__, error=True)

    field_names = [f.name() for f in layer.fields()]
    from ._edit_session import EditError, begin_feature_edits, finish_feature_edits
    try:
        owns_session = begin_feature_edits(layer)
    except EditError as e:
        return {"error": f"Could not edit layer '{layer_name}': {e}"}
    added, placed, errors, data_quality_warnings = _add_points(layer, field_names, points, source_crs, transform)
    try:
        finish_feature_edits(layer, owns_session)
    except EditError as e:
        return {"error": f"Could not save the points to '{layer_name}': {e} Nothing was changed."}
    layer.triggerRepaint()

    result = {"success": added > 0, "layer_name": layer_name, "added": added, "requested": len(points)}
    if added > 0:
        _keep_or_say_temporary(layer, result)
    if placed:
        # The exact WGS84 positions actually used -- report THESE, never numbers computed by hand.
        result["placed_wgs84"] = placed[:20]
    if source_crs and not _coords.is_geographic(source_crs):
        result["converted_from_crs"] = source_crs
    if crs_assumed:
        result["crs_assumed"] = f"The request gave no CRS, so the project CRS {crs_assumed} was assumed -- say so in the reply."
    if errors:
        result["errors"] = errors
    if data_quality_warnings:
        result["coding_warnings"] = data_quality_warnings
    if added > 0:
        result["message"] = (
            f"Layer '{layer_name}' now has {added}/{len(points)} point(s) added and is live on the map. "
            "Report this success plainly -- do not claim a tool/backend error occurred, and do not give the "
            "user a manual script or workaround; the layer already exists in the project."
        )
    return result
