"""
Live Hazard Monitoring tools for Cartogen AI.

NASA FIRMS (active fire/thermal detections), NASA EONET (natural event tracker), and GDACS
(UN-coordinated disaster alerts) -- live, recurring-friendly hazard-data fetch tools, distinct
from humanitarian_tools.py's static reference-data fetches (HDX/geoBoundaries/WorldPop/building
footprints, which are one-shot lookups, not meant to be re-run on a schedule).

Bbox convention for all 3 tools here: [min_lon, min_lat, max_lon, max_lat] -- matches
multimodal_remote_sensing.py's search_stac_satellite_imagery, deliberately NOT
humanitarian_tools.py's fetch_building_footprints ([south, west, north, east], a real footgun
confirmed live during this project's own v1.8.3 release smoke test -- see
docs/RELEASE_SMOKE_TEST.md's Run log). Documented explicitly in every schema description below
so the model isn't caught by the same mistake twice.

Recurring-fetch layer reuse: unlike the one-shot fetch tools in humanitarian_tools.py, these are
designed to be re-run on a schedule via monitoring_tools.py's run_monitoring_workflow /
schedule_recurring_workflow. Each tool finds its own previously-created layer (by name) and
REPLACES its features in place on a repeat call, instead of creating a new layer every tick --
otherwise a 5-minute schedule would litter the project with duplicate layers within the hour.
This is new behavior humanitarian_tools.py's one-shot fetch tools don't need.
"""

import contextlib
import csv
import io
import json
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone

from ._layer_lookup import find_layer
from .registry import register_tool
from ._paths import resolve_output_path
from ._edit_session import EditError
from ._layer_checks import empty_fetch_result, whole_world_note
from ....infrastructure.auth import CredentialManager
from ....infrastructure.settings_keys import PROJECT_PROPERTY_FETCHED_AT
from ...models.confidence import set_layer_confidence
# API-003, 2026-09-14 audit: these 3 fetches had no retry/backoff at all, unlike every LLM
# provider call (post_with_retry/get_with_retry since 2026-09-12) -- a single transient
# network hiccup or 5xx failed the whole tool call outright, on tools specifically designed
# to be re-run on a recurring schedule (see module docstring).
from ._urllib_retry import urlopen_with_retry
from ...net import build_request as _net_build_request
from ...net import read_capped as _read_capped
from ...logger import log_event

try:
    from qgis.core import QgsProject, QgsVectorLayer, QgsFeature, QgsGeometry, QgsPointXY
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


FETCHED_AT_PROPERTY_KEY = PROJECT_PROPERTY_FETCHED_AT



def _style_hazard(layer, kind):
    """A readable default look for a newly created hazard layer (alert-level colours for GDACS, one small dot for fires,
    category colours for EONET) instead of QGIS's random single colour. Only on creation, so a re-fetch that replaces the
    features keeps whatever styling the user has since applied. Cosmetic; never raises."""
    with contextlib.suppress(Exception):
        from .humanitarian_style import style_hazard_layer
        style_hazard_layer(layer, kind)

def _stamp_fetched_at(layer):
    layer.setCustomProperty(FETCHED_AT_PROPERTY_KEY, datetime.now(timezone.utc).isoformat())


def _validate_bbox(bbox):
    """Shared bbox validation for all 3 tools here -- [min_lon, min_lat, max_lon, max_lat].
    Returns an error string, or None if bbox is None or valid."""
    if bbox is None:
        return None
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return "bbox must be [min_lon, min_lat, max_lon, max_lat] (4 numbers)."
    try:
        min_lon, min_lat, max_lon, max_lat = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return "bbox values must be numeric."
    if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180):
        return f"bbox longitude out of range: {bbox}"
    if not (-90 <= min_lat <= 90 and -90 <= max_lat <= 90):
        return f"bbox latitude out of range: {bbox}"
    if min_lat >= max_lat:
        return "bbox must have min_lat < max_lat -- [min_lon, min_lat, max_lon, max_lat]."
    # Note: min_lon > max_lon is explicitly permitted to support bounding boxes crossing the 180° antimeridian
    return None


def _point_in_bbox(lon, lat, bbox):
    if bbox is None:
        return True
    min_lon, min_lat, max_lon, max_lat = bbox
    lat_ok = min_lat <= lat <= max_lat
    if not lat_ok:
        return False
    if min_lon <= max_lon:
        return min_lon <= lon <= max_lon
    # Crosses antimeridian: point is either >= min_lon or <= max_lon
    return lon >= min_lon or lon <= max_lon


def _clip_to_field_width(layer, fname, value):
    """Clip a string value to its field's declared width before setAttribute.

    Real live crash, 2026-09-16: fetch_gdacs_disaster_alerts's memory layer declares
    field=country:string(255) (mirroring a shapefile-era convention), but GDACS's own
    `country` property is a comma-joined list of every country a regional event (e.g. a
    cyclone spanning several nations) touches -- observed at 261 chars, one event, no
    user action involved. QGIS's memory provider enforces the declared width same as a
    real shapefile would, so setAttribute silently fails (Qt logs "Could not store
    attribute", the point is dropped from the layer, and nothing in this tool's own
    return value reflects that -- the model then reports success on data that partly
    never landed). Clipping defensively here, once, covers every field on every call
    into this shared writer, rather than raising the field width per-source and hoping
    the next external API happens to fit under it."""
    if not isinstance(value, str):
        return value
    # Best-effort: a test double or an unusual provider may not expose a real
    # QgsFields/.length() int -- treat anything that isn't one as unbounded
    # rather than raising or mis-clipping against a mock's identity.
    try:
        width = layer.fields().field(fname).length()
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_clip_to_field_width", error_class=type(_exc).__name__, error=True)
        return value
    if isinstance(width, int) and width > 0 and len(value) > width:
        return value[:width]
    return value


def _replace_point_features(layer, rows, geometry_key="__geom__"):
    """Find-or-create-then-REPLACE helper shared by the 3 recurring-fetch tools below. Unlike
    humanitarian_tools.py's add_point_layer (which APPENDS to an existing layer), this REPLACES
    every existing feature -- a live-fire/disaster-alert layer re-fetched on a schedule should
    reflect only the latest fetch, not accumulate every prior run's points forever. `rows` is a
    list of dicts; each must have `geometry_key` (a QgsGeometry) plus any attribute keys matching
    the layer's field names (extra keys are ignored, matching add_point_layer's own
    forward-compatible pattern for layers created before a field existed)."""
    # GitHub #144 / audit A05: the refresh is ONE edit command. Every step is checked: a rejected deletion or a rejected row raises
    # EditError, the command is undone (and a session this call started is rolled back), so the previous observations are never
    # lost to a half-finished refresh. A layer the user is editing stays in the user's session. Callers turn EditError into an error.
    from ._edit_session import EditError, edit_command
    existing_ids = [f.id() for f in layer.getFeatures()]
    field_names = [f.name() for f in layer.fields()]
    added = 0
    with edit_command(layer, "Cartogen AI: refresh hazard layer"):
        if existing_ids and not layer.deleteFeatures(existing_ids):
            raise EditError("the previous observations could not be removed")
        for i, row in enumerate(rows, start=1):
            feat = QgsFeature(layer.fields())
            feat.setGeometry(row[geometry_key])
            for fname in field_names:
                if fname in row:
                    feat.setAttribute(fname, _clip_to_field_width(layer, fname, row[fname]))
            if not layer.addFeature(feat):
                raise EditError(f"the layer rejected observation {i} of {len(rows)}")
            added += 1
    layer.updateExtents()
    layer.triggerRepaint()
    return added


def _to_num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# NASA FIRMS -- active fire / thermal-anomaly detections
# ---------------------------------------------------------------------------

# VIIRS confidence is a string ("low"/"nominal"/"high", sometimes abbreviated "l"/"n"/"h"
# depending on the FIRMS product); MODIS confidence is 0-100 numeric. This module only requests
# VIIRS_SNPP_NRT (see fetch_nasa_active_fires_network_phase), so only the string form is ranked
# here -- an unrecognized value defaults to "nominal" rank rather than being silently dropped.
_FIRMS_CONFIDENCE_RANK = {"l": 0, "low": 0, "n": 1, "nominal": 1, "h": 2, "high": 2}


def fetch_nasa_active_fires_network_phase(bbox, days=1, min_confidence="nominal", source="VIIRS_SNPP_NRT"):
    """Pure network phase: queries NASA FIRMS's area API for active fire/thermal detections in
    bbox over the last `days` days. No qgis.core access -- safe to run on a background thread.
    Needs a free FIRMS API key (MAP_KEY), separate from any LLM provider key -- get one at
    https://firms.modaps.eosdis.nasa.gov/api/area/, then add it in Cartogen AI's Settings dialog
    ("NASA FIRMS API Key"). Stored/read via the same CredentialManager every LLM provider key
    already uses (infrastructure/auth.py), keyed by provider string "firms"."""
    bbox_error = _validate_bbox(bbox)
    if bbox_error:
        return {"error": bbox_error}
    if bbox is None:
        return {"error": "bbox is required for fetch_nasa_active_fires -- [min_lon, min_lat, max_lon, max_lat]."}
    try:
        days = int(days)
    except (TypeError, ValueError):
        return {"error": "days must be an integer."}
    if not (1 <= days <= 10):
        return {"error": "days must be between 1 and 10 (FIRMS area API's own limit)."}

    api_key = CredentialManager.get_credential("firms")
    if not api_key:
        return {
            "error": "No NASA FIRMS API key configured. Get a free key at "
            "https://firms.modaps.eosdis.nasa.gov/api/area/, then add it in Cartogen AI's "
            "Settings dialog (\"NASA FIRMS API Key\")."
        }

    min_lon, min_lat, max_lon, max_lat = (float(v) for v in bbox)
    area = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{api_key}/{source}/{area}/{days}"

    try:
        req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with urlopen_with_retry(req, timeout=30) as response:
            csv_text = _read_capped(response).decode()
    except Exception as e:
        return {"error": f"NASA FIRMS API request failed: {e}"}

    # FIRMS returns a plain-text error body (not CSV) for a bad key/params, per NASA's own API
    # docs -- that body has no header row a DictReader can use, so detect it up front rather than
    # surfacing a confusing "no such field" error later.
    lowered_head = csv_text[:200].lower()
    if "invalid" in lowered_head or "error" in lowered_head:
        return {"error": f"NASA FIRMS API returned an error: {csv_text[:300].strip()}"}

    reader = csv.DictReader(io.StringIO(csv_text))
    min_rank = _FIRMS_CONFIDENCE_RANK.get(str(min_confidence).strip().lower(), 1)
    detections = []
    for row in reader:
        try:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        conf_raw = str(row.get("confidence", "")).strip().lower()
        conf_rank = _FIRMS_CONFIDENCE_RANK.get(conf_raw, 1)
        if conf_rank < min_rank:
            continue
        acq_date = row.get("acq_date", "")
        acq_time = row.get("acq_time", "")
        detections.append({
            # No stable per-detection ID in FIRMS's CSV -- lat/lon rounded to ~11m precision
            # plus the acquisition date/time is stable enough to dedupe the SAME detection across
            # runs (the satellite re-observes the same fire pixel with the same acq_date/time
            # only once), which is what run_monitoring_workflow's _diff_unit_results needs.
            "unit": f"{lat:.4f}_{lon:.4f}_{acq_date}_{acq_time}",
            "lat": lat, "lon": lon,
            "confidence": row.get("confidence", ""),
            "brightness": row.get("bright_ti4") or row.get("brightness"),
            "frp": row.get("frp"),
            "acq_date": acq_date, "acq_time": acq_time,
            "satellite": row.get("satellite", ""), "daynight": row.get("daynight", ""),
        })

    return {"success": True, "source": source, "bbox": bbox, "days": days, "detections": detections}


def add_nasa_active_fires_layer_main_thread_phase(fetch_result, layer_name="NASA Active Fires"):
    """Main-thread phase: builds/updates the point layer from already-fetched detections. Local
    operations only -- fast, safe to run through the normal main-thread-blocking dispatch."""
    if "error" in fetch_result:
        return fetch_result
    if not QGIS_AVAILABLE:
        return {"success": True, "detection_count": len(fetch_result.get("detections", []))}

    created = False
    layer = _find_layer_by_name(layer_name)
    if layer is None:
        layer = QgsVectorLayer(
            "Point?crs=EPSG:4326&field=confidence:string(20)&field=brightness:double"
            "&field=frp:double&field=acq_date:string(20)&field=acq_time:string(10)"
            "&field=satellite:string(30)&field=daynight:string(5)",
            layer_name, "memory",
        )
        if not layer.isValid():
            return {"error": f"Failed to create layer '{layer_name}'"}
        QgsProject.instance().addMapLayer(layer)
        created = True

    rows = [{
        "__geom__": QgsGeometry.fromPointXY(QgsPointXY(d["lon"], d["lat"])),
        "confidence": d.get("confidence", ""),
        "brightness": _to_num(d.get("brightness")),
        "frp": _to_num(d.get("frp")),
        "acq_date": d.get("acq_date", ""),
        "acq_time": d.get("acq_time", ""),
        "satellite": d.get("satellite", ""),
        "daynight": d.get("daynight", ""),
    } for d in fetch_result.get("detections", [])]

    try:
        added = _replace_point_features(layer, rows)
    except EditError as e:
        return {"error": f"Could not update layer '{layer_name}': {e} The previous contents were kept."}
    if created:
        # styled AFTER the features are in: the EONET categories come from the values present
        _style_hazard(layer, "fires")
    set_layer_confidence(layer, "OBSERVED", reason="NASA FIRMS VIIRS/MODIS satellite thermal-anomaly detection")
    _stamp_fetched_at(layer)

    return {
        "success": True, "layer_name": layer_name, "detection_count": added,
        "detections": fetch_result.get("detections", []),
        "message": f"'{layer_name}' now has {added} active fire detection(s) and is live on the map. "
                    "Report this success plainly.",
    }


@register_tool(
    "fetch_nasa_active_fires",
    "Fetch near-real-time active fire/thermal-anomaly detections from NASA FIRMS (VIIRS satellite "
    "instrument) for a bounding box, and load them as a point layer. Needs a free NASA FIRMS API "
    "key configured in Settings -- if missing, this returns a clear error with a link to get one. "
    "IMPORTANT: bbox is [min_lon, min_lat, max_lon, max_lat] (matches "
    "search_stac_satellite_imagery's convention) -- NOT the [south, west, north, east] order "
    "fetch_building_footprints uses. Re-running this tool (e.g. via schedule_recurring_workflow) "
    "REPLACES the layer's features with the latest fetch rather than accumulating duplicates, so "
    "it's safe to schedule on a recurring interval to watch for new fire activity -- "
    "run_monitoring_workflow will then report new/disappeared detections automatically.",
    {
        "type": "object",
        "properties": {
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "[min_lon, min_lat, max_lon, max_lat] in WGS84 degrees."},
            "days": {"type": "integer", "description": "How many days back to look, 1-10. Defaults to 1."},
            "min_confidence": {"type": "string", "description": "Minimum detection confidence to include: 'low', 'nominal' (default), or 'high'."},
            "layer_name": {"type": "string", "description": "Name for the layer. Defaults to 'NASA Active Fires'. Re-fetching with the same name replaces its features rather than duplicating them."},
        },
        "required": ["bbox"],
    },
    keywords=[
        "active fire", "live fire", "fire detection", "current wildfire", "wildfire location", "fire alert", "wildfire",
    ],
)
def fetch_nasa_active_fires(bbox, days=1, min_confidence="nominal", layer_name="NASA Active Fires"):
    fetch_result = fetch_nasa_active_fires_network_phase(bbox, days, min_confidence)
    return add_nasa_active_fires_layer_main_thread_phase(fetch_result, layer_name)


# ---------------------------------------------------------------------------
# NASA EONET -- natural event tracker (wildfires, storms, volcanoes, floods, ...)
# ---------------------------------------------------------------------------

_EONET_BASE_URL = "https://eonet.gsfc.nasa.gov/api/v3/events"


def fetch_nasa_eonet_events_network_phase(bbox=None, category=None, days=20, status="open"):
    """Pure network phase: queries NASA EONET v3 for categorized natural events (wildfires,
    severe storms, volcanoes, floods, sea/lake ice, drought, dust/haze, etc). No qgis.core access
    -- safe off-thread. Free, no API key. Live-verified against the real API 2026-09-12:
    eonet.gsfc.nasa.gov's bbox filter accepted both [min_lon, min_lat, max_lon, max_lat] and
    [min_lon, max_lat, max_lon, min_lat] identically against a known active event, and appears to
    normalize internally -- this tool always sends [min_lon, min_lat, max_lon, max_lat] anyway,
    for consistency with the other 2 tools in this module, plus a client-side bbox re-check below
    as a defensive backstop since EONET's own filtering behavior across every geometry shape
    (tracks, polygons) wasn't exhaustively verified."""
    bbox_error = _validate_bbox(bbox)
    if bbox_error:
        return {"error": bbox_error}
    try:
        days = int(days)
    except (TypeError, ValueError):
        return {"error": "days must be an integer."}
    if days < 1:
        return {"error": "days must be at least 1."}
    if status not in ("open", "closed", "all"):
        return {"error": "status must be 'open', 'closed', or 'all'."}

    params = {"status": status, "days": days}
    if category:
        params["category"] = category
    if bbox:
        params["bbox"] = ",".join(str(v) for v in bbox)
    url = f"{_EONET_BASE_URL}?{urllib.parse.urlencode(params)}"

    try:
        req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
        with urlopen_with_retry(req, timeout=30) as response:
            data = json.loads(_read_capped(response).decode())
    except Exception as e:
        return {"error": f"NASA EONET API request failed: {e}"}
    # A real live crash traced this exact shape (2026-09-13): the request/decode above
    # only guarantees `data` is valid JSON, not that it's a dict -- an API returning a
    # bare string/list/null error body (rate limiting, a CDN error page served as JSON)
    # would otherwise reach `data.get(...)` below and crash with an uncaught
    # AttributeError, escaping all the way out of the tool-calling loop uncaught (see
    # agent_orchestrator.py's _execute_tool for the matching generic safety net added at the same
    # time -- this specific check gives a clear, attributable error instead of relying
    # on that net alone).
    if not isinstance(data, dict):
        return {"error": f"NASA EONET API returned an unexpected response shape ({type(data).__name__}, expected an object)."}

    bbox_f = [float(v) for v in bbox] if bbox else None
    events_out = []
    for ev in data.get("events", []):
        geometry = ev.get("geometry") or []
        if not geometry:
            continue
        # An event can carry a whole track (e.g. a storm's path over several days) -- use the
        # MOST RECENT geometry entry as this event's current position, not the first (earliest),
        # so a scheduled re-fetch reflects where the event is now.
        latest = geometry[-1]
        coords = latest.get("coordinates")
        if latest.get("type") != "Point" or not coords or len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        if bbox_f and not _point_in_bbox(lon, lat, bbox_f):
            continue
        categories = [c.get("title", c.get("id", "")) for c in ev.get("categories", [])]
        events_out.append({
            "unit": ev.get("id"),
            "lat": lat, "lon": lon,
            "title": ev.get("title", ""),
            "category": ", ".join(categories),
            "date": latest.get("date", ""),
            "closed": ev.get("closed"),
            "link": ev.get("link", ""),
        })

    return {"success": True, "status": status, "days": days, "events": events_out}


def add_nasa_eonet_events_layer_main_thread_phase(fetch_result, layer_name="NASA EONET Events"):
    """Main-thread phase: builds/updates the point layer from already-fetched events."""
    if "error" in fetch_result:
        return fetch_result
    if not QGIS_AVAILABLE:
        return {"success": True, "event_count": len(fetch_result.get("events", []))}

    created = False
    layer = _find_layer_by_name(layer_name)
    if layer is None and not fetch_result.get("events"):
        return empty_fetch_result(layer_name, "EONET events")
    if layer is None:
        layer = QgsVectorLayer(
            # event_id: same fix and same rationale as GDACS's identical field, added
            # the same day -- EONET's own event id (e.g. "EONET_6543") was already
            # returned in this tool's JSON result but never stored as an attribute, so
            # a request naming a specific event had no field to select it by.
            "Point?crs=EPSG:4326&field=event_id:string(30)&field=title:string(255)"
            "&field=category:string(255)&field=date:string(30)&field=closed:string(30)"
            "&field=link:string(500)",
            layer_name, "memory",
        )
        if not layer.isValid():
            return {"error": f"Failed to create layer '{layer_name}'"}
        QgsProject.instance().addMapLayer(layer)
        created = True

    rows = [{
        "__geom__": QgsGeometry.fromPointXY(QgsPointXY(e["lon"], e["lat"])),
        "event_id": e.get("unit") or "",
        "title": e.get("title", ""),
        "category": e.get("category", ""),
        "date": e.get("date", ""),
        "closed": e.get("closed") or "",
        "link": e.get("link", ""),
    } for e in fetch_result.get("events", [])]

    try:
        added = _replace_point_features(layer, rows)
    except EditError as e:
        return {"error": f"Could not update layer '{layer_name}': {e} The previous contents were kept."}
    if created:
        # styled AFTER the features are in: the EONET categories come from the values present
        _style_hazard(layer, "eonet")
    set_layer_confidence(layer, "OBSERVED", reason="NASA EONET satellite/instrument-detected natural event")
    _stamp_fetched_at(layer)

    return {
        "success": True, "layer_name": layer_name, "event_count": added,
        "events": fetch_result.get("events", []),
        "message": f"'{layer_name}' now has {added} natural event(s) and is live on the map. "
                    "Report this success plainly.",
    }


@register_tool(
    "fetch_nasa_eonet_events",
    "Fetch open (or closed/all) natural events from NASA EONET -- wildfires, severe storms, "
    "volcanoes, floods, sea/lake ice, drought, dust/haze, and more -- for an optional bounding "
    "box, and load them as a point layer (each event's most recent known position). Free, no API "
    "key. IMPORTANT: bbox is [min_lon, min_lat, max_lon, max_lat], same convention as "
    "fetch_nasa_active_fires and search_stac_satellite_imagery. Re-running this tool REPLACES the "
    "layer's features with the latest fetch, so it's safe to schedule on a recurring interval. "
    "Each returned event's 'unit' value is also stored on the layer as an 'event_id' field -- to "
    "act on a SPECIFIC named event, select by that field (select_by_attribute, or "
    "highlight_features for several) rather than operating on the whole layer.",
    {
        "type": "object",
        "properties": {
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "Optional [min_lon, min_lat, max_lon, max_lat] in WGS84 degrees. Omit for global coverage."},
            "category": {"type": "string", "description": "Optional EONET category id to filter to, e.g. 'wildfires', 'severeStorms', 'volcanoes', 'floods', 'drought'."},
            "days": {"type": "integer", "description": "How many days back to look. Defaults to 20."},
            "status": {"type": "string", "description": "'open' (default), 'closed', or 'all'."},
            "layer_name": {"type": "string", "description": "Name for the layer. Defaults to 'NASA EONET Events'. Re-fetching with the same name replaces its features rather than duplicating them."},
        },
        "required": [],
    },
    keywords=[
        "natural event", "live event", "current event", "live hazard", "current hazard", "natural incident", "live incident",
        "ongoing hazard", "what hazards", "hazard incident", "hazard", "incident",
    ],
)
def fetch_nasa_eonet_events(bbox=None, category=None, days=20, status="open", layer_name="NASA EONET Events"):
    fetch_result = fetch_nasa_eonet_events_network_phase(bbox, category, days, status)
    return add_nasa_eonet_events_layer_main_thread_phase(fetch_result, layer_name)


# ---------------------------------------------------------------------------
# GDACS -- UN-coordinated disaster alerts
# ---------------------------------------------------------------------------

_GDACS_EVENTLIST_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
_GDACS_ALERT_RANK = {"green": 0, "orange": 1, "red": 2}


def _gdacs_event_list():
    """(parsed JSON, None) or (None, plain-language failure). 1.18.3 hand test A7: the bare SEARCH URL answered HTTP 400 once on the owner's
    machine (it answers 200 from elsewhere), so a 400 is retried once with the documented query parameters spelled out. The failure text
    names the site and the kind of failure and never quotes the exception, which can hold a full link."""
    from ...net import describe_download_failure
    explicit = _GDACS_EVENTLIST_URL + "?" + urllib.parse.urlencode({"eventlist": "EQ;TC;FL;VO;DR;WF", "alertlevel": "Green;Orange;Red"}, safe=";")
    last = None
    not_json = None
    for url in (_GDACS_EVENTLIST_URL, explicit):
        try:
            req = _net_build_request(url, headers={'User-Agent': 'QGIS-AI-Assistant'})
            with urlopen_with_retry(req, timeout=30) as response:
                body = _read_capped(response)
            try:
                return json.loads(body.decode()), None
            except ValueError:
                # Seen in CI on 2026-12-18 (L6 chat path): the site answered, but not with JSON. That used to surface as "check the internet
                # connection and the proxy", which is wrong (the connection worked) and hid the cause. Try the other URL form, then say what came back.
                not_json = f"{len(body)} bytes starting {body[:60].decode('utf-8', 'replace')!r}"
                continue
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 400:
                break
        except Exception as e:
            last = e
            break
    if not_json and last is None:
        return None, f"GDACS API request failed. www.gdacs.org answered, but not with event data ({not_json}). Try again later; no alerts were assumed."
    return None, f"GDACS API request failed. {describe_download_failure(last, _GDACS_EVENTLIST_URL)}"


def _alert_in_last_days(from_date, to_date, days, now=None):
    """True when an alert's period touches the last `days` days (it ended no earlier than `days` ago), or when its dates cannot be read.
    Smoke run 2026-12-15, row D1: "GDACS alerts for France last week" came back with alerts from July and August and a layer dated 21 Dec 2025 to 13 Dec 2026, because the tool had no
    date argument at all and returned the whole current list. An alert whose dates cannot be parsed is kept, not hidden: dropping it would silently lose data. Pure."""
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    for value in (to_date, from_date):
        try:
            end = datetime.fromisoformat(str(value).strip().replace("Z", "")[:19])
        except ValueError:
            continue
        return end >= now - timedelta(days=days)
    return True



def gdacs_event_name(props):
    """The event's name: GDACS's eventname, else its name, else its description, else ''. Pure.

    rc24 four-row rerun (2026-12-23, row L6, request t9): the Turkey earthquake came back with "name": "" although GDACS gave "Earthquake in Turkey". GDACS
    sends eventname as an EMPTY string for earthquakes, and props.get("eventname", fallback) only falls back when the key is missing."""
    for key in ("eventname", "name", "description"):
        value = str(props.get(key) or "").strip()
        if value:
            return value
    return ""

def fetch_gdacs_disaster_alerts_network_phase(bbox=None, min_alert_level="Orange", country=None, days=None):
    """Pure network phase: queries GDACS's public event-list API for UN-coordinated disaster
    alerts (earthquakes, floods, tropical cyclones, volcanoes, wildfires, droughts), each with a
    human-assigned Green/Orange/Red severity. No qgis.core access -- safe off-thread. Free, no API
    key. Live-verified against the real API 2026-09-12: the endpoint's own bbox query parameter
    does NOT actually filter server-side (confirmed: a bbox nowhere near a known event still
    returned it) -- so this fetches the full current event list (~99 events at verification time,
    a manageable size) and filters by bbox and alert level client-side, the same
    "server doesn't reliably filter, filter after fetching" pattern fetch_building_footprints
    already uses for its own tile-crop step. GDACS's default Green ("Advisory," minor/localized
    impact) is excluded unless min_alert_level is lowered -- matches the clutter-reduction
    convention a comparable product (WorldMonitor) uses for the same source.

    country (2026-09-15, direct live report -- "my request was for yemen the client brought all
    the incidents in the world"): a request naming a place, not a bbox, previously had no way to
    scope this tool -- bbox defaults to None/"omit for global coverage", so a model that skips
    geocoding the place first (nothing forced it to) got every alert on Earth. GDACS's own feed
    already carries a per-alert `country` string (extracted into the result below, but never
    filtered on before this) -- a case-insensitive substring match against it is a second,
    independent way to scope a request by name, without requiring the model to derive a bbox
    first. bbox and country can be combined (both must match); either alone is enough to avoid
    the global-fallback case this fix closes."""
    bbox_error = _validate_bbox(bbox)
    if bbox_error:
        return {"error": bbox_error}
    min_rank = _GDACS_ALERT_RANK.get(str(min_alert_level).strip().lower(), 1)
    country_needle = str(country).strip().lower() if country else None
    if days is not None:
        try:
            days = int(days)
        except (TypeError, ValueError):
            return {"error": "days must be a whole number."}
        if days < 1:
            return {"error": "days must be at least 1."}

    data, failure = _gdacs_event_list()
    if failure:
        return {"error": failure}
    # See fetch_nasa_eonet_events_network_phase's identical comment above -- same real
    # live crash, same fix, GDACS's own docs already warn its data "may require further
    # validation" so a malformed non-dict body here is a real, not hypothetical, risk.
    if not isinstance(data, dict):
        return {"error": f"GDACS API returned an unexpected response shape ({type(data).__name__}, expected an object)."}

    bbox_f = [float(v) for v in bbox] if bbox else None
    alerts = []
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        geom = feat.get("geometry", {})
        coords = geom.get("coordinates")
        if geom.get("type") != "Point" or not coords or len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        if bbox_f and not _point_in_bbox(lon, lat, bbox_f):
            continue
        country_value = props.get("country", "")
        if country_needle and country_needle not in str(country_value).strip().lower():
            continue
        alert_level = props.get("alertlevel", "")
        rank = _GDACS_ALERT_RANK.get(str(alert_level).strip().lower(), -1)
        if rank < min_rank:
            continue
        if days is not None and not _alert_in_last_days(props.get("fromdate", ""), props.get("todate", ""), days):
            continue
        raw_eventid = props.get("eventid")
        # str(None) is the literal string "None", not an absent value -- this used to
        # leak into both the JSON handed to the model and (once event_id became a real
        # layer field below) the actual attribute table, wrongly implying every
        # ID-less alert shared one real event ID "None".
        eventid = str(raw_eventid) if raw_eventid is not None else ""
        alerts.append({
            "unit": eventid,
            "lat": lat, "lon": lon,
            "event_type": props.get("eventtype", ""),
            "name": gdacs_event_name(props),
            "description": props.get("description", ""),
            "alert_level": alert_level,
            "country": country_value,
            "from_date": props.get("fromdate", ""),
            "to_date": props.get("todate", ""),
        })

    return {"success": True, "bbox": bbox, "min_alert_level": min_alert_level, "country": country, "days": days, "alerts": alerts}


def add_gdacs_disaster_alerts_layer_main_thread_phase(fetch_result, layer_name="GDACS Disaster Alerts"):
    """Main-thread phase: builds/updates the point layer from already-fetched alerts."""
    if "error" in fetch_result:
        return fetch_result
    if not QGIS_AVAILABLE:
        return {"success": True, "alert_count": len(fetch_result.get("alerts", []))}

    created = False
    layer = _find_layer_by_name(layer_name)
    if layer is None and not fetch_result.get("alerts"):
        return empty_fetch_result(layer_name, "GDACS alerts")
    if layer is None:
        layer = QgsVectorLayer(
            # event_id (added 2026-09-24, live report: "buffer 5 km around active GDACS
            # alerts X,Y" had no field to select those specific alerts by -- GDACS's own
            # eventid was returned in this tool's JSON result but never stored as an
            # attribute, so a request naming specific alerts had nothing to filter on and
            # burned many tool calls trying other ways to identify/isolate them).
            "Point?crs=EPSG:4326&field=event_id:string(20)&field=event_type:string(10)"
            "&field=name:string(255)&field=description:string(500)&field=alert_level:string(20)"
            "&field=country:string(255)&field=from_date:string(30)&field=to_date:string(30)",
            layer_name, "memory",
        )
        if not layer.isValid():
            return {"error": f"Failed to create layer '{layer_name}'"}
        QgsProject.instance().addMapLayer(layer)
        created = True

    rows = [{
        "__geom__": QgsGeometry.fromPointXY(QgsPointXY(a["lon"], a["lat"])),
        "event_id": a.get("unit", ""),
        "event_type": a.get("event_type", ""),
        "name": a.get("name", ""),
        "description": a.get("description", ""),
        "alert_level": a.get("alert_level", ""),
        "country": a.get("country", ""),
        "from_date": a.get("from_date", ""),
        "to_date": a.get("to_date", ""),
    } for a in fetch_result.get("alerts", [])]

    try:
        added = _replace_point_features(layer, rows)
    except EditError as e:
        return {"error": f"Could not update layer '{layer_name}': {e} The previous contents were kept."}
    if created:
        # styled AFTER the features are in: the EONET categories come from the values present
        _style_hazard(layer, "gdacs")
    set_layer_confidence(layer, "DERIVED", reason="GDACS computed multi-input alert level, human-reviewed")
    _stamp_fetched_at(layer)

    return {
        "success": True, "layer_name": layer_name, "alert_count": added,
        "alerts": fetch_result.get("alerts", []),
        "message": f"'{layer_name}' now has {added} disaster alert(s) and is live on the map. "
                    "Report this success plainly.",
    }


@register_tool(
    "fetch_gdacs_disaster_alerts",
    "Fetch current UN-coordinated disaster alerts from GDACS (Global Disaster Alert and "
    "Coordination System) -- earthquakes, floods, tropical cyclones, volcanoes, wildfires, "
    "droughts -- each with a human-assigned Green/Orange/Red severity, and load them as a point "
    "layer. GDACS's own terms of use (verified 2026-09-12) state that its automated alerts and "
    "impact estimations 'may require further validation' and 'should not be used for decision "
    "making without prior confirmation of their validity' -- pass this caveat along if a user "
    "asks about acting on a specific alert. Free, no API key. Defaults to Orange and above (excludes minor/localized Green "
    "advisories) -- pass min_alert_level='Green' to include everything. IMPORTANT: bbox (when "
    "given) is [min_lon, min_lat, max_lon, max_lat], same convention as fetch_nasa_active_fires "
    "and fetch_nasa_eonet_events. IMPORTANT: if the user names a specific place ('the latest "
    "GDACS alerts for Yemen') rather than giving coordinates, pass country (e.g. country='Yemen') "
    "-- omitting BOTH bbox and country returns every alert worldwide, which is very rarely what a "
    "place-scoped request actually wants. Re-running this tool REPLACES the layer's features with "
    "the latest fetch, so it's safe to schedule on a recurring interval. Each returned alert's "
    "'unit' value is also stored on the layer as an 'event_id' field -- to act on SPECIFIC named "
    "alerts (e.g. 'buffer around alerts 123,456'), select by that field (select_by_attribute for "
    "one, or highlight_features with \"event_id IN ('123','456')\" for several) rather than "
    "operating on the whole layer.",
    {
        "type": "object",
        "properties": {
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "Optional [min_lon, min_lat, max_lon, max_lat] in WGS84 degrees. Omit for global coverage."},
            "min_alert_level": {"type": "string", "description": "Minimum alert level to include: 'Green', 'Orange' (default), or 'Red'."},
            "country": {"type": "string", "description": "Optional country name to scope results to (case-insensitive substring match against GDACS's own per-alert country field, e.g. 'Yemen'). Use this or bbox (or both) whenever the user named a specific place -- don't leave both empty for a place-scoped request."},
            "days": {"type": "integer", "description": "Optional: keep only alerts that are still active or ended within the last this-many days (use 7 for 'last week'). Omit for the whole current list."},
            "layer_name": {"type": "string", "description": "Name for the layer. Defaults to 'GDACS Disaster Alerts'. Re-fetching with the same name replaces its features rather than duplicating them."},
        },
        "required": [],
    },
    # Added 2026-09-13, live user report: "show live incedent in jordan... natural, crime,
    # haszard" -- fetch_gdacs_disaster_alerts scored zero relevance for this phrasing (its
    # description names specific hazard TYPES -- earthquakes, floods, wildfires -- but never
    # the generic words "disaster"/"hazard"/"incident" a real user reaches for first). The
    # single-word "hazard"/"disaster"/"incident"/"wildfire" entries below exist specifically so
    # _expand_query_with_fuzzy_corrections() (see its docstring) has something to land a
    # corrected "haszard"->"hazard" or "incedent"->"incident" on -- bare-substring matching
    # alone still can't see a misspelled word, but the fuzzy-correction pass runs before this
    # check and appends the corrected form to the string these aliases are matched against.
    # rule 48 (prompts.py) is the complementary fix for when the tool IS already a candidate
    # but the model doesn't know to reach for it.
    keywords=[
        "disaster alert", "current disaster", "live disaster", "ongoing disaster", "disaster incident", "hazard alert",
        "what disasters", "natural disaster", "hazard", "disaster", "emergency",
    ],
)
def fetch_gdacs_disaster_alerts(bbox=None, min_alert_level="Orange", country=None, layer_name="GDACS Disaster Alerts", days=None):
    fetch_result = fetch_gdacs_disaster_alerts_network_phase(bbox, min_alert_level, country, days)
    return whole_world_note(add_gdacs_disaster_alerts_layer_main_thread_phase(fetch_result, layer_name), "disaster alert at this level", bool(bbox or country))


# ---------------------------------------------------------------------------
# Composite: one-call hazard situation dashboard
# ---------------------------------------------------------------------------

@register_tool(
    "generate_situation_dashboard",
    "Fetch live hazard data (NASA active fires, NASA EONET natural events, GDACS disaster "
    "alerts, USGS earthquakes M4.5+ of the last 30 days) for a bounding box and export it all as one interactive HTML situation dashboard in "
    "a single call -- the fastest way to answer 'what hazards are happening in this area right "
    "now'. Internally calls fetch_nasa_active_fires/fetch_nasa_eonet_events/"
    "fetch_gdacs_disaster_alerts (each skipped gracefully, not fatally, if its source errors -- "
    "e.g. no FIRMS API key configured) then generate_html_dashboard. IMPORTANT: bbox is "
    "[min_lon, min_lat, max_lon, max_lat], same convention as the 3 fetch tools it calls.",
    {
        "type": "object",
        "properties": {
            "bbox": {"type": "array", "items": {"type": "number"}, "description": "[min_lon, min_lat, max_lon, max_lat] in WGS84 degrees."},
            "output_path": {"type": "string", "description": "Optional output HTML file path."},
            "title": {"type": "string", "description": "Optional dashboard title."},
            "include_fires": {"type": "boolean", "description": "Include NASA FIRMS active fires. Defaults to true."},
            "include_eonet": {"type": "boolean", "description": "Include NASA EONET natural events. Defaults to true."},
            "include_disasters": {"type": "boolean", "description": "Include GDACS disaster alerts. Defaults to true."},
            "include_earthquakes": {"type": "boolean", "description": "Include USGS earthquakes of magnitude 4.5 or more from the last 30 days. Defaults to true."},
        },
        "required": ["bbox"],
    },
)
def generate_situation_dashboard(bbox, output_path=None, title=None,
                                  include_fires=True, include_eonet=True, include_disasters=True, include_earthquakes=True):
    fetched = generate_situation_dashboard_network_phase(bbox, include_fires, include_eonet, include_disasters, include_earthquakes)
    return build_situation_dashboard_main_thread_phase(fetched, output_path, title)


# Per source: (key in the fetched dict, label for source_warnings, count key in the layer reply, layer-config popup fields, popup labels).
_DASHBOARD_SOURCES = (
    ("fires", "Active fires", "detection_count",
     ["confidence", "brightness", "frp", "acq_date", "acq_time"], ["Confidence", "Brightness", "Fire Radiative Power", "Date", "Time"]),
    ("eonet", "EONET events", "event_count", ["title", "category", "date"], ["Event", "Category", "Date"]),
    ("disasters", "GDACS alerts", "alert_count",
     ["name", "alert_level", "description", "country"], ["Event", "Alert Level", "Description", "Country"]),
    ("earthquakes", "USGS earthquakes (M4.5+, 30 days)", "event_count", ["title", "magnitude", "depth_km", "time", "link"],
     ["Event", "Magnitude", "Depth (km)", "Time (UTC)", "USGS page"]),
)
DASHBOARD_EARTHQUAKE_DAYS = 30
DASHBOARD_EARTHQUAKE_MIN_MAGNITUDE = 4.5

# Sources defined in modules that import THIS one (event_data_tools -> earthquakes) register here instead of being imported, which would be an import
# cycle (tests/test_import_architecture.py). key -> (network phase fn(bbox), layer phase fn(fetch_result)); both are looked up when called.
_EXTRA_DASHBOARD_SOURCES: dict[str, tuple] = {}


def register_dashboard_source(key, network_phase, layer_phase):
    _EXTRA_DASHBOARD_SOURCES[key] = (network_phase, layer_phase)


def generate_situation_dashboard_network_phase(bbox, include_fires=True, include_eonet=True, include_disasters=True, include_earthquakes=True):
    """Network phase: the three source fetches, run one after another with no QGIS access, so the dispatcher can run it on the worker thread.

    generate_situation_dashboard used to call the three fetch tools whole, which put three sequential HTTP fetches on QGIS's GUI thread
    (found by reading the code, LR-21 follow-up, 2026-11-21). Returns {"fetched": {source: network-phase result}} or {"error": ...}."""
    bbox_error = _validate_bbox(bbox)
    if bbox_error:
        return {"error": bbox_error}
    if bbox is None:
        return {"error": "bbox is required -- [min_lon, min_lat, max_lon, max_lat]."}
    fetched = {}
    if include_fires:
        fetched["fires"] = fetch_nasa_active_fires_network_phase(bbox)
    if include_eonet:
        fetched["eonet"] = fetch_nasa_eonet_events_network_phase(bbox)
    if include_disasters:
        fetched["disasters"] = fetch_gdacs_disaster_alerts_network_phase(bbox)
    if include_earthquakes:
        source = _EXTRA_DASHBOARD_SOURCES.get("earthquakes")
        fetched["earthquakes"] = source[0](bbox) if source else {"error": "the earthquake source is not loaded"}
    return {"fetched": fetched}


def _dashboard_layer_for(key, fetch_result):
    """Main-thread step for one source: adds its layer. Returns (error text or None, layer config or None)."""
    _key, label, count_key, fields, labels = next(src for src in _DASHBOARD_SOURCES if src[0] == key)
    if key in _EXTRA_DASHBOARD_SOURCES:
        add_layer = _EXTRA_DASHBOARD_SOURCES[key][1]
    else:
        add_layer = {"fires": add_nasa_active_fires_layer_main_thread_phase, "eonet": add_nasa_eonet_events_layer_main_thread_phase,
                     "disasters": add_gdacs_disaster_alerts_layer_main_thread_phase}[key]
    layer = add_layer(fetch_result)
    if "error" in layer:
        return f"{label}: {layer['error']}", None
    # .get("layer_name"): without QGIS the layer step returns a count-only stub with no layer_name (this repo's non-QGIS tests), and this must degrade, not KeyError.
    if layer.get("layer_name") and layer.get(count_key, 0) > 0:
        return None, {"layer_name": layer["layer_name"], "popup_fields": list(fields), "popup_labels": dict(zip(fields, labels, strict=True))}
    return None, None      # the source answered and had no events here


def build_situation_dashboard_main_thread_phase(fetched, output_path=None, title=None):
    """Main-thread phase: adds the layers from the already-fetched data and writes the HTML. Result shape is the one the single-call tool always had."""
    if "error" in fetched:
        return fetched
    output_path = resolve_output_path(output_path)   # rc22 smoke N3/N8/N9: anchor relative paths to the project (see _paths.py)
    from .export_tools import generate_html_dashboard

    layers_config = []
    source_errors = []
    empty_sources = []
    for key, fetch_result in fetched["fetched"].items():
        error, config = _dashboard_layer_for(key, fetch_result)
        if error:
            source_errors.append(error)
        elif config:
            layers_config.append(config)
        else:
            empty_sources.append(next(src[1] for src in _DASHBOARD_SOURCES if src[0] == key))

    if not layers_config:
        # Said apart on purpose (2026-12-18 L6 run): a source that FAILED (no FIRMS key, GDACS down) is not the same as a source that answered with
        # nothing, and a reader must not take "failed" for "no hazards".
        parts = []
        if source_errors:
            parts.append("these sources failed: " + "; ".join(source_errors))
        if empty_sources:
            parts.append("these sources answered with no events in this bbox: " + ", ".join(empty_sources))
        return {"error": "No hazard data available to build a dashboard -- " + ("; and ".join(parts) if parts else "no source was selected.")}

    result = generate_html_dashboard(layers_config, title=title or "Hazard Situation Dashboard", output_path=output_path)
    if source_errors:
        result["source_warnings"] = source_errors
    if empty_sources:
        result["sources_without_events"] = empty_sources
    return result
