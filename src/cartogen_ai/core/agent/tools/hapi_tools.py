"""fetch_hapi_data: put figures from OCHA's Humanitarian API (HAPI, hapi.humdata.org) on the map, by admin area, with the source of every figure kept.

Why this exists (2026-12-05 source inspection, docs/DATA_SOURCE_INSPECTION_2026-12-05.md): HAPI returned real records for nine themes with no key, every row names the HDX resource it came
from, and its areas carry the admin codes (P-codes) that the OCHA boundary files the plugin already loads carry. So one tool can turn "show food insecurity in Sudan by state" into a styled
layer without the person finding, cleaning and joining a spreadsheet.

Themes: population, food_security (IPC phase 3 or worse), conflict_events (aggregated counts), idps, humanitarian_needs (people in need), operational_presence (organisations per area, the 3W),
rainfall (anomaly against the long-term average), food_prices (market points) and funding (a table). The figures are what the source published, aggregated by this tool as stated in each reply:
HAPI's API gives most themes at admin 2 only, so an admin 1 request is rolled up by summing (organisations are counted once, rainfall is averaged), and the reply says so.

What the tool will not do: it invents nothing and gives no estimate; a theme HAPI holds nothing on for the country gets a plain "no data" naming what it does hold; it never plots individual
incidents (conflict events are counts per area and month); the licence is the one of each source dataset (listed in the reply), not one HAPI invents.
Honest status: the network phase and the aggregation are tested offline on records in HAPI's real shape and against the live API (2026-12-05, Sudan); the layer build runs in the live job,
not yet in a person's QGIS."""
import base64
import json
import re
from datetime import date, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode

from ._memory_layer import with_crs
from ...logger import log_event
from ...models.confidence import set_layer_confidence
from ...net import build_request as _net_build_request
from ...net import read_capped as _read_capped
from ._urllib_retry import urlopen_with_retry
from .registry import register_tool

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

HAPI_BASE = "https://hapi.humdata.org/api/v2/"
# HAPI asks every caller to identify itself with base64("application:email"); it is a label, not a secret, and a fixed generic one is used so nobody's address is sent.
APP_IDENTIFIER = base64.b64encode(b"cartogen-ai-qgis:no-reply@example.org").decode()
PAGE_SIZE = 5000
MAX_ROWS = 60000
RESPONSE_LIMIT_BYTES = 24 * 1024 * 1024
_ISO3 = re.compile(r"^[A-Za-z]{3}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# kind: area = a value per admin area joined to boundaries; point = market points; table = rows only. lookback_days: the default window when the person gives no start_date.
THEMES = {
    "population": {"path": "geography-infrastructure/baseline-population", "label": "Population", "kind": "area", "primary": "population", "lookback_days": None, "server": {"gender": "all"}},
    "food_security": {"path": "food-security-nutrition-poverty/food-security", "label": "Food insecurity (IPC phase 3+)", "kind": "area", "primary": "people_ipc3plus", "lookback_days": None, "server": {"ipc_type": "current"}},
    "conflict_events": {"path": "coordination-context/conflict-events", "label": "Conflict events (counts)", "kind": "area", "primary": "events", "lookback_days": 365},
    "idps": {"path": "affected-people/idps", "label": "Internally displaced people", "kind": "area", "primary": "idps", "lookback_days": None},
    "humanitarian_needs": {"path": "affected-people/humanitarian-needs", "label": "People in need", "kind": "area", "primary": "people_in_need", "lookback_days": None, "server": {"sector_code": "Intersectoral", "population_status": "INN"}},
    "operational_presence": {"path": "coordination-context/operational-presence", "label": "Organisations present (3W)", "kind": "area", "primary": "organisations", "lookback_days": None},
    "rainfall": {"path": "climate/rainfall", "label": "Rainfall anomaly (dekad)", "kind": "area", "primary": "rainfall_anomaly_pct", "lookback_days": 100, "server": {"aggregation_period": "dekad"}, "availability": ("climate", "hazards-rainfall")},
    "food_prices": {"path": "food-security-nutrition-poverty/food-prices-market-monitor", "label": "Food prices (markets)", "kind": "point", "primary": "price", "lookback_days": 365},
    "funding": {"path": "coordination-context/funding", "label": "Appeal funding", "kind": "table", "primary": "funding_usd", "lookback_days": None},
}
# Themes whose rows are counts a reader could mistake for an exact tally of incidents; the reply carries the caution.
SENSITIVE_THEMES = {"conflict_events"}


def _today():
    return date.today()


def validate_request(theme, country, admin_level=1, start_date=None, end_date=None, today=None):
    """({'theme', 'country', 'admin_level', 'start_date', 'end_date'}, None) or (None, plain error). Pure."""
    theme = str(theme or "").strip().lower()
    if theme not in THEMES:
        return None, f"theme must be one of: {', '.join(THEMES)}."
    if not _ISO3.match(str(country or "").strip()):
        return None, "country must be a three-letter ISO code such as 'SDN' (find_hdx_official_datasets and the boundary tools use the same code)."
    try:
        admin_level = int(admin_level)
    except (TypeError, ValueError):
        return None, "admin_level must be 1 or 2."
    if admin_level not in (1, 2):
        return None, "admin_level must be 1 or 2."
    for label, value in (("start_date", start_date), ("end_date", end_date)):
        if value and not _DATE.match(str(value)):
            return None, f"{label} must look like 2026-03-31."
    if not start_date and THEMES[theme]["lookback_days"]:
        start_date = ((today or _today()) - timedelta(days=THEMES[theme]["lookback_days"])).isoformat()
    return {"theme": theme, "country": str(country).strip().upper(), "admin_level": admin_level, "start_date": start_date or None, "end_date": end_date or None}, None


def build_url(path, params):
    """The request URL for one HAPI endpoint, empty parameters dropped, the app identifier always sent. Pure."""
    query = {k: v for k, v in params.items() if v not in (None, "")}
    query.update({"output_format": "json", "app_identifier": APP_IDENTIFIER})
    return HAPI_BASE + path + "?" + urlencode(query)


def get_json(url):
    """One HAPI call as parsed JSON, or raises HapiError with a plain message. Runs on the calling (background) thread."""
    try:
        with urlopen_with_retry(_net_build_request(url, headers={"User-Agent": "QGIS-AI-Assistant", "Accept": "application/json"}), timeout=60) as response:
            return json.loads(_read_capped(response, RESPONSE_LIMIT_BYTES).decode("utf-8"))
    except HTTPError as e:
        if e.code in (401, 403):
            raise HapiError("HAPI refused the application identifier this plugin sends. The plugin needs updating, or HAPI changed how callers identify themselves.") from e
        if e.code == 422:
            raise HapiError("HAPI did not accept the request parameters (HTTP 422); the plugin's request needs updating.") from e
        if e.code == 429:
            raise HapiError("HAPI says too many requests (HTTP 429); wait a little and try again.") from e
        raise HapiError(f"HAPI answered HTTP {e.code}.") from e
    except (OSError, ValueError) as e:
        raise HapiError(f"HAPI could not be reached or answered something unreadable ({type(e).__name__}).") from e


class HapiError(Exception):
    pass


def fetch_rows(path, params, max_rows=MAX_ROWS, fetch=get_json):
    """(rows, truncated): every row of an endpoint, page by page, up to max_rows. `fetch` is injectable so the paging is testable without a network. Pure given `fetch`."""
    rows, offset = [], 0
    while True:
        page = fetch(build_url(path, dict(params, limit=PAGE_SIZE, offset=offset)))
        data = page.get("data") if isinstance(page, dict) else None
        if not isinstance(data, list):
            raise HapiError("HAPI answered in a shape this plugin does not know (no 'data' list).")
        rows.extend(data)
        if len(data) < PAGE_SIZE:
            return rows, False
        offset += PAGE_SIZE
        if len(rows) >= max_rows:
            return rows[:max_rows], True


# ---------------------------------------------------------------------------------------------------------------------------------------------
# choosing and aggregating rows (pure)
# ---------------------------------------------------------------------------------------------------------------------------------------------
def pick_level(rows, level):
    """(rows, actual_level, rolled_up). HAPI rows carry the level the source reported at (0 country, 1 or 2). For a level-1 request each admin 1 area uses its OWN level-1 rows when the source gave
    any, and otherwise the level-2 rows of its districts (rolled up by the caller), so no area is dropped and none is counted twice. rolled_up is True when at least one area came from districts.
    A request for level 2 with only level-1 rows is answered at level 1 (it cannot be split). Pure.

    Why per area (audit of 2026-12-05, live data): Ethiopia's food-security series has 9 admin 1 areas, 6 with level-1 rows and 3 (ET07, ET08, ET11) only at level 2; Mozambique 1 of 12. The first
    version used only level-1 rows whenever any existed and silently left those areas off the map."""
    if level == 2:
        at2 = [r for r in rows if r.get("admin_level") == 2]
        if at2:
            return at2, 2, False
        return [r for r in rows if r.get("admin_level") == 1], 1, False
    own = [r for r in rows if r.get("admin_level") == 1]
    own_codes = {r.get("admin1_code") for r in own}
    below = [r for r in rows if r.get("admin_level") == 2 and r.get("admin1_code") not in own_codes]
    if own or below:
        return own + below, 1, bool(below)
    return [r for r in rows if r.get("admin_level") in (None, 0)] or [], 0, False


def _group(rows, actual_level):
    """{area_code: {'name', 'rows'}} for the chosen rows. Pure."""
    key_code, key_name = ("admin1_code", "admin1_name") if actual_level == 1 else ("admin2_code", "admin2_name")
    areas = {}
    for r in rows:
        code = r.get(key_code)
        if not code:
            continue
        entry = areas.setdefault(code, {"name": r.get(key_name) or code, "rows": []})
        entry["rows"].append(r)
    return areas


def _latest(rows, field="reference_period_end"):
    ends = [str(r.get(field) or "")[:10] for r in rows if r.get(field)]
    return max(ends) if ends else None


def _period(rows):
    starts = [str(r.get("reference_period_start") or "")[:10] for r in rows if r.get("reference_period_start")]
    ends = [str(r.get("reference_period_end") or "")[:10] for r in rows if r.get("reference_period_end")]
    return (min(starts) if starts else None), (max(ends) if ends else None)


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _agg_population(rows):
    rows = [r for r in rows if str(r.get("gender") or "").lower() == "all"] or rows
    year = _latest(rows, "reference_period_start")
    rows = [r for r in rows if str(r.get("reference_period_start") or "")[:10] == year] or rows
    whole = [r for r in rows if str(r.get("age_range") or "").lower() == "all"]
    return rows, {"population": sum(_num(r.get("population")) for r in (whole or rows))}


def _agg_food(rows):
    types = {str(r.get("ipc_type") or "") for r in rows}
    chosen = "current" if "current" in types else (sorted(types)[0] if types else "")
    rows = [r for r in rows if str(r.get("ipc_type") or "") == chosen]
    end = _latest(rows)
    rows = [r for r in rows if str(r.get("reference_period_end") or "")[:10] == end]
    plus = sum(_num(r.get("population_in_phase")) for r in rows if str(r.get("ipc_phase")) == "3+")
    total = sum(_num(r.get("population_in_phase")) for r in rows if str(r.get("ipc_phase")) in ("1", "2", "3", "4", "5"))
    return rows, {"people_ipc3plus": plus, "people_analysed": total, "share_ipc3plus_pct": round(100 * plus / total, 1) if total else None, "ipc_type": chosen}


def _agg_conflict(rows):
    return rows, {"events": sum(_num(r.get("events")) for r in rows), "fatalities": sum(_num(r.get("fatalities")) for r in rows)}


def _agg_idps(rows):
    end = _latest(rows)
    rows = [r for r in rows if str(r.get("reference_period_end") or "")[:10] == end]
    sub = {}
    for r in rows:        # several operations can report the same area: take the largest, not the sum, so people are not counted twice
        code = r.get("admin2_code") or r.get("admin1_code")
        sub[code] = max(sub.get(code, 0.0), _num(r.get("population")))
    return rows, {"idps": sum(sub.values())}


def _agg_needs(rows):
    """People in need. HAPI's needs rows hold the same people several times over (a 'total' row beside Male, Female, Adult, Children, a displacement status and a sector): the 'total' (or 'all')
    row is the whole number, and the breakdowns must never be added to it. With no such row the largest single breakdown is used and the result is marked a lower bound. 2026-12-05: summing
    them put 12.3 million people in need in a state of 5.4 million."""
    wanted = [r for r in rows if str(r.get("sector_code") or "").lower() == "intersectoral" and str(r.get("population_status") or "").upper() == "INN"] or rows
    year = _latest(wanted, "reference_period_start")
    wanted = [r for r in wanted if str(r.get("reference_period_start") or "")[:10] == year] or wanted
    whole = [r for r in wanted if str(r.get("category") or "").lower() in ("total", "all")]
    if whole:
        return whole, {"people_in_need": sum(_num(r.get("population")) for r in whole)}
    by_category = {}
    for r in wanted:
        by_category[r.get("category")] = by_category.get(r.get("category"), 0.0) + _num(r.get("population"))
    return wanted, {"people_in_need": max(by_category.values()) if by_category else 0.0, "lower_bound": 1.0}


def _agg_presence(rows):
    end = _latest(rows)
    rows = [r for r in rows if str(r.get("reference_period_end") or "")[:10] == end] or rows
    return rows, {"organisations": len({r.get("org_acronym") or r.get("org_name") for r in rows}), "sectors": len({r.get("sector_code") for r in rows})}


def _agg_rain(rows):
    rows = [r for r in rows if str(r.get("aggregation_period") or "") == "dekad"] or rows
    end = _latest(rows)
    rows = [r for r in rows if str(r.get("reference_period_end") or "")[:10] == end] or rows
    n = len(rows) or 1
    return rows, {"rainfall_anomaly_pct": round(sum(_num(r.get("rainfall_anomaly_pct")) for r in rows) / n, 1), "rainfall_mm": round(sum(_num(r.get("rainfall")) for r in rows) / n, 1),
                  "rainfall_long_term_mm": round(sum(_num(r.get("rainfall_long_term_average")) for r in rows) / n, 1)}


_AGGREGATORS = {"population": _agg_population, "food_security": _agg_food, "conflict_events": _agg_conflict, "idps": _agg_idps, "humanitarian_needs": _agg_needs,
                "operational_presence": _agg_presence, "rainfall": _agg_rain}


def summarise_areas(theme, rows, level):
    """({area_code: {'name', **values}}, meta) for an area theme. meta: actual_level, rolled_up, period_start, period_end, resource_ids. Pure."""
    chosen, actual, rolled = pick_level(rows, level)
    areas = {}
    used = []
    rolled_codes = []
    for code, entry in _group(chosen, actual).items():
        used_rows, values = _AGGREGATORS[theme](entry["rows"])
        areas[code] = {"name": entry["name"], **values, "as_of": _period(used_rows)[1]}      # each area's own date: sources assess different areas in different years
        if actual == 1 and entry["rows"] and all(r.get("admin_level") == 2 for r in entry["rows"]):
            rolled_codes.append(code)
        used.extend(used_rows)
    start, end = _period(used)
    if theme == "idps":
        start = end        # displacement figures are as-of the latest round; the rounds' own start dates reach back years and would read as a period
    return areas, {"actual_level": actual, "rolled_up": rolled, "rolled_up_areas": sorted(rolled_codes), "period_start": start, "period_end": end, "resource_ids": sorted({r.get("resource_hdx_id") for r in used if r.get("resource_hdx_id")})}


def summarise_prices(rows, commodity=None):
    """(markets, meta): the latest retail price per market and commodity (any price type when no retail row exists). Pure."""
    listed = sorted({str(r.get("commodity_name")) for r in rows if r.get("commodity_name")})[:40]       # every commodity of the period, so a filter that matches nothing can say what exists
    if commodity:
        rows = [r for r in rows if commodity.lower() in str(r.get("commodity_name") or "").lower()]
    best = {}
    for r in rows:
        if r.get("lat") is None or r.get("lon") is None:
            continue
        key = (r.get("market_code"), r.get("commodity_name"))
        rank = (str(r.get("price_type") or "").lower() == "retail", str(r.get("reference_period_end") or ""))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, r)
    markets = [{"market": r.get("market_name"), "admin1": r.get("admin1_name"), "commodity": r.get("commodity_name"), "price": _num(r.get("price")), "currency": r.get("currency_code"),
                "unit": r.get("unit"), "price_type": r.get("price_type"), "date": str(r.get("reference_period_end") or "")[:10], "lat": _num(r.get("lat")), "lon": _num(r.get("lon")),
                "resource_hdx_id": r.get("resource_hdx_id")} for _, r in best.values()]
    start, end = _period([r for _, r in best.values()])
    return markets, {"period_start": start, "period_end": end, "resource_ids": sorted({m["resource_hdx_id"] for m in markets if m["resource_hdx_id"]}),
                     "commodities": listed}


def summarise_funding(rows):
    out = [{"appeal": r.get("appeal_name"), "type": r.get("appeal_type"), "requirements_usd": _num(r.get("requirements_usd")), "funding_usd": _num(r.get("funding_usd")),
            "funding_pct": r.get("funding_pct"), "year": str(r.get("reference_period_start") or "")[:4]} for r in rows]
    out.sort(key=lambda r: r["year"], reverse=True)
    start, end = _period(rows)
    return out[:40], {"period_start": start, "period_end": end, "resource_ids": sorted({r.get("resource_hdx_id") for r in rows if r.get("resource_hdx_id")})}


# ---------------------------------------------------------------------------------------------------------------------------------------------
# the network phase
# ---------------------------------------------------------------------------------------------------------------------------------------------
def availability_note(theme, country, fetch=get_json):
    """None when HAPI holds this theme for the country, else a plain sentence naming what it does hold. Pure given `fetch`."""
    category, sub = THEMES[theme].get("availability") or tuple(THEMES[theme]["path"].split("/", 1))      # HAPI's availability label differs from the endpoint name for rainfall
    probe = fetch(build_url("metadata/data-availability", {"location_code": country, "category": category, "subcategory": sub, "limit": 1}))
    if probe.get("data"):
        return None
    every = fetch(build_url("metadata/data-availability", {"location_code": country, "limit": 10000}))
    held = sorted({f"{r.get('subcategory')}" for r in every.get("data", []) if r.get("subcategory")})
    base = f"HAPI holds no {THEMES[theme]['label'].lower()} data for {country}."
    return base + (f" It does hold: {', '.join(held)}." if held else " It holds nothing for that code; check the country code.")


def sources_for(resource_ids, fetch=get_json, limit=5):
    """[{'dataset', 'provider', 'data_updated', 'hdx_link'}] for the first few source resources of a result, from HAPI's own metadata. A lookup that fails is skipped, not guessed. Pure given `fetch`."""
    out, seen = [], set()
    for rid in resource_ids[:limit]:
        try:
            res = (fetch(build_url("metadata/resource", {"resource_hdx_id": rid, "limit": 1})).get("data") or [None])[0]
            if not res:
                continue
            ds = (fetch(build_url("metadata/dataset", {"dataset_hdx_id": res.get("dataset_hdx_id"), "limit": 1})).get("data") or [{}])[0]
        except HapiError:
            continue
        title = res.get("dataset_hdx_title") or ds.get("dataset_hdx_title")
        if title in seen:
            continue
        seen.add(title)
        out.append({"dataset": title, "provider": ds.get("hdx_provider_name") or res.get("dataset_hdx_provider_name"), "data_updated": str(res.get("update_date") or "")[:10] or None,
                    "hdx_link": ds.get("hdx_link")})
    return out


def fetch_hapi_data_network_phase(theme=None, country=None, admin_level=1, start_date=None, end_date=None, commodity=None):
    """Pure network phase (no qgis.core): validates, checks that HAPI holds the theme, pages the rows, aggregates and names the sources."""
    return network_phase_with(get_json, theme, country, admin_level, start_date, end_date, commodity)


def network_phase_with(fetch, theme=None, country=None, admin_level=1, start_date=None, end_date=None, commodity=None):
    """The network phase with the HTTP call injected, so the whole of it is testable without a network. Pure given `fetch`."""
    clean, error = validate_request(theme, country, admin_level, start_date, end_date)
    if error:
        return {"error": error}
    spec = THEMES[clean["theme"]]
    try:
        note = availability_note(clean["theme"], clean["country"], fetch)
        if note:
            return {"success": True, "no_data": True, "theme": clean["theme"], "country": clean["country"], "message": note + " Say so plainly; do not substitute another theme or invent figures."}
        # server-side filters keep the overlapping series (every age band, every IPC type, every sector) out of the download, which is also what keeps big countries under the row cap
        params = {"location_code": clean["country"], "start_date": clean["start_date"], "end_date": clean["end_date"], **spec.get("server", {})}
        rows, truncated = fetch_rows(spec["path"], params, fetch=fetch)
    except HapiError as e:
        return {"error": str(e)}
    if not rows:
        return {"success": True, "no_data": True, "theme": clean["theme"], "country": clean["country"],
                "message": f"HAPI returned no {spec['label'].lower()} rows for {clean['country']}" + (f" from {clean['start_date']}" if clean["start_date"] else "")
                           + ". Say so plainly; offer a wider date range if one was set."}
    result = {"success": True, "theme": clean["theme"], "kind": spec["kind"], "country": clean["country"], "label": spec["label"], "primary": spec["primary"],
              "requested_level": clean["admin_level"], "rows_read": len(rows), "truncated": truncated}
    if spec["kind"] == "area":
        areas, meta = summarise_areas(clean["theme"], rows, clean["admin_level"])
        if not areas:
            return {"success": True, "no_data": True, "theme": clean["theme"], "country": clean["country"],
                    "message": f"HAPI has {clean['theme']} rows for {clean['country']} but none that carry an admin {clean['admin_level']} code, so none can be placed on an area. Say so plainly."}
        result.update(areas=areas, **meta)
    elif spec["kind"] == "point":
        markets, meta = summarise_prices(rows, commodity)
        if not markets:
            return {"success": True, "no_data": True, "theme": clean["theme"], "country": clean["country"],
                    "message": "No market price matched" + (f" '{commodity}'" if commodity else "") + f" for {clean['country']}. Commodities HAPI lists for the period: "
                               + ", ".join(sorted({str(r.get('commodity_name')) for r in rows if r.get('commodity_name')})[:25]) + "."}
        result.update(markets=markets, **meta)
    else:
        table, meta = summarise_funding(rows)
        result.update(table=table, **meta)
    result["sources"] = sources_for(result.get("resource_ids", []), fetch)
    return result


# ---------------------------------------------------------------------------------------------------------------------------------------------
# the layer (main thread)
# ---------------------------------------------------------------------------------------------------------------------------------------------
def _remove_previous(layer_name):
    for existing in QgsProject.instance().mapLayersByName(layer_name):
        if existing.customProperty("cartogen/hapi_theme"):
            QgsProject.instance().removeMapLayer(existing.id())


def fold_name(text):
    """A place name reduced to lower-case letters and digits (accents, spaces, hyphens and apostrophes gone) so "Al-Sulaymaniyah" and "Al Sulaymaniyah" compare equal. Pure."""
    import unicodedata
    decomposed = unicodedata.normalize("NFKD", str(text if text is not None else "")).casefold()
    return "".join(ch for ch in decomposed if ch.isalnum())


def best_field_match(fields, wanted, fold=False):
    """(layer_key, field_name, hits) for the candidate field holding the most of `wanted`, or (None, None, 0). `fields` is an iterable of (layer_key, field_name, values); with `fold` both sides
    are compared as fold_name() text. Ties keep the first candidate, so a field the person named (listed first) wins. Pure."""
    target = {fold_name(w) for w in wanted} if fold else set(wanted)
    best = (None, None, 0)
    for layer_key, field_name, values in fields:
        have = {fold_name(v) for v in values} if fold else set(values)
        hit = len(have & target)
        if hit > best[2]:
            best = (layer_key, field_name, hit)
    return best


def _polygon_layers(layer_name=None):
    from qgis.core import QgsWkbTypes
    return [layer for layer in QgsProject.instance().mapLayers().values()
            if isinstance(layer, QgsVectorLayer) and layer.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry and not layer.customProperty("cartogen/hapi_theme")
            and (not layer_name or layer.name() == layer_name)]


def _candidate_fields(layers, only_field=None, skip_field=None):
    """Yields (layer, field_name, values) for the text values of every field of `layers` (just `only_field` when given, never `skip_field`). A provider that cannot list its values is skipped,
    not fatal; logged so it is not silent. Main thread."""
    for layer in layers:
        for field in layer.fields():
            if (only_field and field.name() != only_field) or field.name() == skip_field:
                continue
            try:
                values = {str(v) for v in layer.uniqueValues(layer.fields().indexOf(field.name()), 5000) if v}
            except Exception as e:
                log_event("swallowed_exception", tag="Tools", tool="find_boundary", error_class=type(e).__name__, error=True)
                continue
            yield layer, field.name(), values


def find_boundary(codes, layer_name=None, code_field=None):
    """(layer, field, matched) of the polygon layer in the project whose text field holds the most of `codes` (needs at least half of them), or (None, None, 0). A named layer is used as given.
    The named `code_field` is tried first; when it holds fewer than half of the codes the layer's OTHER text fields are searched too.
    Why the fallback (Haiku L4 run, 2026-12-20): the OCHA COD-AB boundary files now carry a new-style code in adm1_pcode ("IRQ.001") and keep the code the other humanitarian sources
    use ("IQG01", HAPI's) in adm1_srcid. The tool was told adm1_pcode, found nothing, and added a table with no map, so the reply fell back to a name join and showed "No data"
    governorates. Checked against the real boundary files of Iraq, Yemen, Lebanon, Syria and Ukraine: adm1_srcid carries HAPI's code for all five. Main thread."""
    wanted = set(codes)
    layers = _polygon_layers(layer_name)
    layer, field, hit = best_field_match(((lyr, name, values) for lyr, name, values in _candidate_fields(layers, only_field=code_field)), wanted)
    if layer is None or hit * 2 < len(wanted):
        layer, field, hit = best_field_match(((lyr, name, values) for lyr, name, values in _candidate_fields(layers, skip_field=code_field)), wanted)
    if layer is None or hit * 2 < len(wanted):
        return None, None, hit
    return layer, field, hit


def find_boundary_by_name(names, layer_name=None):
    """(layer, field, matched) of the polygon layer whose text field holds the most of the area `names` (accent, case and punctuation ignored; at least half of them), or (None, None, 0).
    The last resort after find_boundary found no code scheme in common. It refuses when two areas fold to one name, because a name join would then put a figure on the wrong polygon. Main thread."""
    folded = [fold_name(n) for n in names]
    if not folded or len(set(folded)) != len(folded):
        return None, None, 0
    layer, field, hit = best_field_match(_candidate_fields(_polygon_layers(layer_name)), names, fold=True)
    if layer is None or hit * 2 < len(folded):
        return None, None, hit
    return layer, field, hit


def _style(layer_name, field, theme):
    try:
        from .styling_tools import apply_graduated_style
        ramp = {"conflict_events": ("#fee5d9", "#a50f15"), "food_security": ("#fff5eb", "#7f2704"), "rainfall": ("#fff7bc", "#08306b")}.get(theme)
        kwargs = {"color_from": ramp[0], "color_to": ramp[1]} if ramp else {}
        return apply_graduated_style(layer_name, field, **kwargs)
    except Exception as e:      # a style that fails must not lose the layer: the numbers are the deliverable
        return {"error": f"The layer was added but could not be styled: {e}"}


def add_hapi_layer_main_thread_phase(fetch_result, layer_name=None, boundary_layer=None, boundary_code_field=None):
    """Builds the layer from the network phase's result. Area themes are joined to a boundary layer found in the project (or named); with none, a table is added and the reply says how to get
    boundaries. Prices become points; funding a table."""
    if "error" in fetch_result or fetch_result.get("no_data"):
        return fetch_result
    if not QGIS_AVAILABLE:
        return {"success": True, "features": len(fetch_result.get("areas") or fetch_result.get("markets") or fetch_result.get("table") or [])}
    theme, iso = fetch_result["theme"], fetch_result["country"]
    name = layer_name or f"HAPI {fetch_result['label']} {iso}"
    _remove_previous(name)
    out = {"success": True, "layer_name": name, "theme": theme, "country": iso, "period_start": fetch_result.get("period_start"), "period_end": fetch_result.get("period_end"),
           "sources": fetch_result.get("sources", []), "rows_read": fetch_result["rows_read"]}
    if fetch_result.get("truncated"):
        out["truncated_note"] = f"Only the first {MAX_ROWS:,} rows HAPI returned were read, so the figures may be incomplete; narrow the dates or ask for admin 1."
    confidence_reason = "Figures as published by the sources named in the reply, aggregated by this plugin as stated; via OCHA HAPI"
    if fetch_result["kind"] == "area":
        areas, primary = fetch_result["areas"], fetch_result["primary"]
        sample = next(iter(areas.values()))
        value_fields = [k for k, v in sample.items() if k != "name" and isinstance(v, (int, float))]
        boundary, field, matched = find_boundary(areas.keys(), boundary_layer, boundary_code_field)
        by_name = False
        if boundary is None:                       # no code scheme in common: join on the area NAME, and say so (never silently)
            boundary, field, matched = find_boundary_by_name([v["name"] for v in areas.values() if v.get("name")], boundary_layer)
            by_name = boundary is not None
        code_of_name = {fold_name(v["name"]): code for code, v in areas.items() if v.get("name")} if by_name else {}
        schema = "&field=code:string(40)&field=name:string(120)" + "".join(f"&field={k}:double" for k in value_fields) + "&field=period_end:string(10)"
        if boundary is not None:
            layer = with_crs(QgsVectorLayer(f"Polygon?crs={boundary.crs().authid()}{schema}", name, "memory"), boundary.crs())
            features = []
            for src in boundary.getFeatures():
                raw = src[field]
                code = code_of_name.get(fold_name(raw)) if by_name else (str(raw) if raw is not None else None)
                if code not in areas:
                    continue
                feat = QgsFeature(layer.fields())
                feat.setGeometry(src.geometry())
                feat.setAttributes([code, areas[code]["name"], *[areas[code].get(k) for k in value_fields], areas[code].get("as_of") or fetch_result.get("period_end")])
                features.append(feat)
            layer.dataProvider().addFeatures(features)
            out.update(joined_to=boundary.name(), join_field=field, join_method="area name" if by_name else "area code", areas_matched=matched, areas_in_data=len(areas), features=len(features))
            if by_name:
                out["join_note"] = (f"No field of '{boundary.name()}' holds HAPI's area codes, so the areas were matched by NAME on '{field}' ({matched} of {len(areas)}). Say that the match is by name, "
                                    "not by P-code.")
            elif boundary_code_field and field != boundary_code_field:
                out["join_note"] = (f"'{boundary_code_field}' of '{boundary.name()}' does not hold HAPI's area codes (a different P-code scheme), so the join used '{field}' instead, which does "
                                    f"({matched} of {len(areas)} matched). Say which field was used.")
            if matched < len(areas):
                out["unmatched_note"] = f"{len(areas) - matched} of {len(areas)} areas in the data have no polygon in '{boundary.name()}' (different or older P-codes); they are not on the map."
        else:
            layer = QgsVectorLayer(f"NoGeometry?{schema.lstrip('&')}", name, "memory")
            rows = []
            for code, values in areas.items():
                feat = QgsFeature(layer.fields())
                feat.setAttributes([code, values["name"], *[values.get(k) for k in value_fields], values.get("as_of") or fetch_result.get("period_end")])
                rows.append(feat)
            layer.dataProvider().addFeatures(rows)
            out.update(features=len(rows), joined_to=None,
                       hint=f"No polygon layer in the project carries these area codes, so a TABLE was added. For a map, fetch the OCHA boundaries for {iso} (fetch_hdx_admin_boundaries) and run this again with the same arguments.")
        QgsProject.instance().addMapLayer(layer)
        layer.setCustomProperty("cartogen/hapi_theme", theme)
        if boundary is not None:
            out["style"] = _style(name, primary, theme)
        dates = sorted({v.get("as_of") for v in areas.values() if v.get("as_of")})
        if len(dates) > 1:
            out["mixed_dates_note"] = (f"The areas are not all from the same date: their data run from {dates[0]} to {dates[-1]} (the layer's period_end field gives each area's own date). "
                                       "Say so; do not present them as one moment.")
        out["values_by_area"] = {code: dict(vals) for code, vals in list(areas.items())[:60]}
        out.update(value_field=primary, requested_level=fetch_result["requested_level"], shown_level=fetch_result["actual_level"], rolled_up=fetch_result["rolled_up"])
        if fetch_result["actual_level"] != fetch_result["requested_level"] and not fetch_result["rolled_up"]:
            out["level_note"] = f"You asked for admin {fetch_result['requested_level']} but HAPI holds this theme only at admin {fetch_result['actual_level']} for {iso}, so that is what is shown."
        if fetch_result["rolled_up"]:
            n_rolled, n_all = len(fetch_result.get("rolled_up_areas") or []), len(areas)
            which = ("HAPI holds this theme at admin 2 only for this country, so every admin 1 value" if n_rolled == n_all
                     else f"For {n_rolled} of the {n_all} areas ({', '.join((fetch_result.get('rolled_up_areas') or [])[:8])}) HAPI holds data only for districts, so those admin 1 values")
            out["roll_up_note"] = (f"{which} are the sum of the admin 2 values (organisations counted once, rainfall averaged): a roll-up by this plugin, not a figure the source published at admin 1."
                                   + ("" if n_rolled == n_all else " The other areas are the source's own admin 1 figures; the two kinds are not the same method, so say so."))
            out["rolled_up_areas"] = fetch_result.get("rolled_up_areas")
            confidence_reason += "; rolled up from admin 2 by the plugin"
        set_layer_confidence(layer, "DERIVED" if fetch_result["rolled_up"] else "OBSERVED", confidence_reason)
        features = out.get("features", 0)
    elif fetch_result["kind"] == "point":
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=market:string(120)&field=admin1:string(120)&field=commodity:string(120)&field=price:double&field=currency:string(10)&field=unit:string(20)"
                               "&field=price_type:string(20)&field=date:string(10)", name, "memory")
        feats = []
        for m in fetch_result["markets"]:
            feat = QgsFeature(layer.fields())
            feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(m["lon"], m["lat"])))
            feat.setAttributes([m["market"], m["admin1"], m["commodity"], m["price"], m["currency"], m["unit"], m["price_type"], m["date"]])
            feats.append(feat)
        layer.dataProvider().addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)
        layer.setCustomProperty("cartogen/hapi_theme", theme)
        set_layer_confidence(layer, "OBSERVED", confidence_reason + "; market prices as monitored by WFP")
        out.update(features=len(feats), commodities=fetch_result.get("commodities"), note="One point per market and commodity, the latest price in the period (retail where there is one). Prices in different currencies and units are not comparable with each other.")
        features = len(feats)
    else:
        layer = QgsVectorLayer("NoGeometry?field=appeal:string(160)&field=type:string(60)&field=requirements_usd:double&field=funding_usd:double&field=funding_pct:double&field=year:string(4)", name, "memory")
        feats = []
        for r in fetch_result["table"]:
            feat = QgsFeature(layer.fields())
            feat.setAttributes([r["appeal"], r["type"], r["requirements_usd"], r["funding_usd"], _num(r["funding_pct"]), r["year"]])
            feats.append(feat)
        layer.dataProvider().addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)
        layer.setCustomProperty("cartogen/hapi_theme", theme)
        set_layer_confidence(layer, "OBSERVED", confidence_reason)
        out.update(features=len(feats), note="A table of appeals (no geometry): the newest 40.")
        features = len(feats)
    caution = ""
    if theme in SENSITIVE_THEMES:
        caution = (" Conflict figures are COUNTS of reported events and fatalities per area and month (from ACLED, republished by OCHA), media- and partner-reported and not a verified tally; they are not "
                   "individual incidents and must not be presented as who did what. ACLED's own terms apply: read them on the source dataset before redistributing.")
    out["message"] = (f"'{name}' has {features} feature(s): {fetch_result['label']} for {iso}, period {fetch_result.get('period_start')} to {fetch_result.get('period_end')}, via OCHA HAPI. "
                      "Name the source datasets listed in `sources` and say the figures are as that source published them." + caution)
    out["source_record_override"] = {"name": "OCHA Humanitarian API (HAPI): " + (", ".join(s["dataset"] for s in out["sources"][:2] if s.get("dataset")) or "source datasets listed in the reply"),
                                     "url": "https://hapi.humdata.org", "attribution": "OCHA Humanitarian API (HAPI), and the publishers of the source datasets: "
                                     + ", ".join(sorted({s["provider"] for s in out["sources"] if s.get("provider")}))}
    return out


@register_tool(
    "fetch_hapi_data",
    "Put figures from OCHA's Humanitarian API (HAPI) on the map by admin area, with the source of every figure kept. Free, no key. theme: population, food_security (people in IPC phase 3 "
    "or worse), conflict_events (counts of reported events and fatalities per area, NOT individual incidents), idps (displaced people), humanitarian_needs (people in need), "
    "operational_presence (how many organisations work in each area, the 3W), rainfall (latest dekad anomaly against the long-term average), food_prices (market points, one per market and "
    "commodity) or funding (appeals, a table). country is the three-letter ISO code ('SDN'). Area themes are joined to the OCHA boundary layer already in the project (fetch_hdx_admin_boundaries "
    "first); with none, a table is added and the reply says how to get one. HAPI holds most themes at admin 2 only, so admin_level 1 is a roll-up and the reply says so. A theme HAPI holds nothing "
    "on for the country gets a plain 'no data' naming what it does hold: say that, do not substitute. Always name the source datasets in `sources` and the period; the licence is each source dataset's own.",
    {
        "type": "object",
        "properties": {
            "theme": {"type": "string", "description": "population, food_security, conflict_events, idps, humanitarian_needs, operational_presence, rainfall, food_prices or funding."},
            "country": {"type": "string", "description": "Three-letter ISO code, e.g. 'SDN'."},
            "admin_level": {"type": "integer", "description": "1 (states, the default) or 2 (districts)."},
            "start_date": {"type": "string", "description": "Earliest date 'YYYY-MM-DD'. Defaults: conflict_events and food_prices 365 days, rainfall 100 days, others none."},
            "end_date": {"type": "string", "description": "Latest date 'YYYY-MM-DD'."},
            "commodity": {"type": "string", "description": "food_prices only: part of a commodity name, e.g. 'wheat'. Omit to see the commodities HAPI lists."},
            "boundary_layer": {"type": "string", "description": "Name of the polygon layer to join to; default: the layer in the project whose code field matches."},
            "boundary_code_field": {"type": "string", "description": "The boundary layer's P-code field (e.g. 'admin1Pcode'); default: found by matching."},
            "layer_name": {"type": "string", "description": "Name for the new layer. Re-running with the same name replaces it."},
        },
        "required": ["theme", "country"],
    },
    keywords=["hapi", "humanitarian api", "food insecurity", "ipc phase", "people in need", "idp", "displaced", "3w", "who is working where", "operational presence", "food prices", "market prices",
              "rainfall anomaly", "appeal funding", "conflict counts", "population by state", "population by district"],
)
def fetch_hapi_data(theme: str, country: str, admin_level: int = 1, start_date: str | None = None, end_date: str | None = None, commodity: str | None = None,
                    boundary_layer: str | None = None, boundary_code_field: str | None = None, layer_name: str | None = None):
    return add_hapi_layer_main_thread_phase(fetch_hapi_data_network_phase(theme, country, admin_level, start_date, end_date, commodity), layer_name, boundary_layer, boundary_code_field)
