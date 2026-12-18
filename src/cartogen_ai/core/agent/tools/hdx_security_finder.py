"""find_hdx_security_datasets: where the published, trusted data on security, access and attacks lives on HDX, with the rules for handling it written into every reply.

Why (2026-12-05 source inspection, accepted the same day): HDX holds current, agency-published data on aid-worker incidents, attacks on health care, UNOSAT damage assessments, WFP road-access
constraints and border crossings (each updated within the two weeks before the inspection), and load_hdx_resource can already load it. What was missing was knowing where to look and, for this
kind of data, the discipline to use it responsibly. This tool is the search recipe and the handling rules; it loads nothing.

The handling rules (proposed in docs/DATA_SOURCE_INSPECTION_2026-12-05.md, accepted 2026-12-05) are returned with every result, because the model that reads the reply is the one that will write about
the data: show incident data as counts per area and period unless the person asks for points and the source allows them; name the source, its date and its licence; keep reported (media or
partner) records apart from verified ones and say which is which; never infer who was responsible for an incident; never describe a count as complete; say plainly when no source exists.
It does not tag layers as sensitive on its own: that would stop the assistant reading the layer at all; the person can still tag a layer with set_layer_sensitivity.

Honest status: the searches were run live against HDX on 2026-12-05 (counts in the topic table of the inspection document); the ranking and wording are tested offline on records in HDX's shape."""
import json
from datetime import date

from .. import dataset_ranking
from . import humanitarian_tools as ht
from .hdx_resource_tool import _ISO3, FORMAT_RANK, HDX_SEARCH_API, dataset_facts, resource_format
from .registry import register_tool

STALE_MONTHS = 24

GENERAL_RULES = (
    "Show incident data as counts per area and period; plot individual points only if the person asks and the source's terms allow it.",
    "Name the source, the date of the data and its licence on every layer and in every reply.",
    "Keep reported records (media or partner reports) apart from verified ones, and say which this is.",
    "Never say or imply who was responsible for an incident, and never call a count complete: these datasets record what was reported.",
    "If no source exists for the question, say so plainly; do not substitute a different kind of data.",
)

TOPICS = {
    "aid_worker_incidents": {
        "label": "Attacks and incidents affecting aid workers", "query": "aid worker security", "orgs": ["awsd"],
        "provider": "Humanitarian Outcomes, Aid Worker Security Database",
        "handling": "Incident-level records of violence against aid workers. Prefer counts per country, area and year over plotting single incidents; never name a person; do not infer a perpetrator.",
    },
    "attacks_on_health_care": {
        "label": "Attacks on health care", "query": "attacks on health care", "orgs": ["insecurity-insight", "world-health-organization"],
        "provider": "Insecurity Insight; WHO Surveillance System for Attacks on Health Care",
        "handling": "Reported incidents affecting health facilities, workers and patients, collected from open sources and partners: a floor, not a full count. Show counts per area and period; do not plot a single facility's incident without the person asking.",
    },
    "damage_assessments": {
        "label": "Satellite damage assessments (UNOSAT)", "query": "damage assessment", "orgs": ["unosat"],
        "provider": "UNOSAT (UN Satellite Centre)",
        "handling": "Damage detected on satellite images of one date, classified by analysts: not verified on the ground and not a cause. State the image date; do not attribute cause or responsibility.",
    },
    "road_access": {
        "label": "Road access and logistics constraints", "query": "road access constraints", "orgs": ["wfp"],
        "provider": "WFP (Logistics, Spatial Data Infrastructure)",
        "handling": "Roads and obstacles that limit movement, as WFP last assessed them: conditions change quickly. State the assessment date and say it may be out of date.",
    },
    "border_crossings": {
        "label": "Border crossing points", "query": "border crossing points", "orgs": ["unhcr", "wfp", "american-red-cross"],
        "provider": "UNHCR, WFP and others",
        "handling": "Positions of official or reported crossings with a status as of a date; status changes. State the date; do not present a crossing as open without a current source.",
    },
    "security_incidents": {
        "label": "Security incidents reported to the humanitarian coordination system", "query": "security incidents", "orgs": [],
        "provider": "OCHA country offices and others",
        "must_any": ("security incident", "incidents", "attack", "violence", "access constraint", "access incident"),
        "handling": "Incidents reported to humanitarian coordination: often old on HDX (some country sets date from 2023), partial, and sensitive. Check the date first; show counts, not points.",
    },
    "explosive_ordnance": {
        "label": "Explosive ordnance and landmine contamination", "query": "explosive ordnance", "orgs": [],
        "provider": "UNMAS and mine-action authorities",
        "must_any": ("explosive", "ordnance", "landmine", "land mine", "mine action", "unexploded", "uxo", "erw", "contamination"),
        "handling": "HDX holds almost no systematic open contamination data (2 related datasets on 2026-12-05). Where nothing is found, say there is no open source; do not estimate contamination or imply an area is clear.",
    },
}
REDIRECTS = {
    "conflict_events": "For conflict events use fetch_hapi_data(theme='conflict_events', country=...) (aggregated counts per area and month, ACLED-derived, with ACLED's terms) or fetch_ucdp_conflict_events (georeferenced candidate events, preliminary). Those are not searched here.",
}


def build_search_url(topic, iso3=None, rows=12):
    """The HDX package_search URL for a topic, optionally for one country. Pure."""
    from urllib.parse import quote, urlencode
    spec = TOPICS[topic]
    filters = []
    if iso3:
        filters.append(f"groups:{iso3.lower()}")
    if spec["orgs"]:
        filters.append("organization:(" + " OR ".join(spec["orgs"]) + ")")
    params = {"q": spec["query"], "rows": rows, "sort": "metadata_modified desc"}
    if filters:
        params["fq"] = " AND ".join(filters)
    return HDX_SEARCH_API + "?" + urlencode(params, quote_via=quote)


def summarise_security(topic, packages, total=None, today=None):
    """What HDX lists for a topic, newest first, each with age, licence reading, formats and how to load it. Pure over the CKAN `results` list."""
    today = today or date.today()
    rows, seen = [], set()
    for item in packages or []:
        if not isinstance(item, dict) or not item.get("name") or item["name"] in seen:
            continue
        seen.add(item["name"])
        facts = dataset_facts(item)
        changed = dataset_ranking.parse_date(item.get("last_modified"))
        months = dataset_ranking.months_between(changed, today) if changed else None
        formats = sorted({resource_format(r).upper() for r in item.get("resources") or [] if isinstance(r, dict) and resource_format(r) in FORMAT_RANK})
        rows.append({"name": item["name"], "title": facts["title"], "publisher": facts["organization"], "data_last_changed": facts["last_modified"], "months_since_data_change": months,
                     "stale": bool(months is not None and months > STALE_MONTHS), "licence": facts["licence"], "licence_reading": facts["licence_reading"], "formats": formats,
                     "archived": facts["archived"], "page_url": facts["page_url"], "load_with": f"load_hdx_resource(dataset='{item['name']}')"})
    rows.sort(key=lambda r: (r["archived"], r["months_since_data_change"] if r["months_since_data_change"] is not None else 10**6))
    spec = TOPICS[topic]
    kept = rows
    must = spec.get("must_any")
    if must:
        # a search with no publisher filter returns whatever matches the words anywhere (a road dataset that mentions "security incidents" once); keep only datasets whose own title or
        # name carries a topic word, and say how many were set aside (audit 2026-12-05)
        by_name = {i.get("name"): i for i in packages or [] if isinstance(i, dict)}
        kept = [r for r in rows if any(w in (str(r["title"]) + " " + r["name"] + " " + str((by_name.get(r["name"]) or {}).get("notes") or "")[:400]).lower() for w in must)]
    dropped = len(rows) - len(kept)
    rows = kept
    out = {"success": True, "topic": topic, "label": spec["label"], "provider": spec["provider"], "datasets": rows[:8], "datasets_found": total if total is not None else len(rows),
           "handling": spec["handling"], "rules": list(GENERAL_RULES)}
    if dropped:
        out["set_aside"] = f"{dropped} search result(s) were set aside because neither their title nor their description mentions the topic."
    if not rows:
        out["no_data"] = True
        out["message"] = (f"HDX lists no {spec['label'].lower()} dataset for this search. Say so plainly; do not substitute another kind of data or estimate. " + spec["handling"])
    elif all(r["stale"] for r in rows):
        out["staleness_warning"] = f"Every dataset found was last changed more than {STALE_MONTHS} months ago: say how old the newest is before using it."
    return out


@register_tool(
    "find_hdx_security_datasets",
    "Find the published data on security, access and attacks that HDX holds, by topic, optionally for one country: aid_worker_incidents (Aid Worker Security Database), attacks_on_health_care "
    "(Insecurity Insight, WHO), damage_assessments (UNOSAT), road_access (WFP), border_crossings (UNHCR and others), security_incidents (OCHA country offices), explosive_ordnance (usually nothing: it "
    "says so). Each dataset comes with its publisher, how recently the data changed (and a stale flag), its licence as HDX lists it and the load_hdx_resource call that opens it. EVERY reply also carries "
    "handling rules you must follow when you write about or map the data: show counts per area and period unless the person asks for points, name the source, date and licence, keep reported "
    "records apart from verified ones, never say who was responsible, never call a count complete. For conflict EVENTS use fetch_hapi_data or fetch_ucdp_conflict_events instead (this tool says so). "
    "Read-only; it loads nothing. The country is OPTIONAL: when the person asks whether such data exists without naming a place (for example 'is there open data on landmine contamination?'), call it "
    "with no iso3 and answer from the result; never ask which area first. Loading an incident dataset with load_hdx_resource waits for the person's Apply, because single incidents are not to be plotted unasked: "
    "offer counts per area and period first.",
    {"type": "object", "properties": {
        "topic": {"type": "string", "description": "aid_worker_incidents, attacks_on_health_care, damage_assessments, road_access, border_crossings, security_incidents, explosive_ordnance or conflict_events (redirects)."},
        "iso3": {"type": "string", "description": "Optional 3-letter ISO country code, e.g. 'SDN'."}}, "required": ["topic"]},
    keywords=["aid worker security", "attacks on health care", "damage assessment", "unosat", "road access", "access constraints", "border crossing", "security incidents", "landmine", "explosive ordnance",
              "humanitarian access", "attacks on aid workers", "incident data"],
)
def find_hdx_security_datasets(topic: str, iso3: str | None = None):
    topic = str(topic or "").strip().lower()
    if topic in REDIRECTS:
        return {"success": True, "topic": topic, "redirect": REDIRECTS[topic], "rules": list(GENERAL_RULES)}
    if topic not in TOPICS:
        return {"error": f"topic must be one of: {', '.join([*TOPICS, *REDIRECTS])}."}
    code = str(iso3 or "").strip()
    if code and not _ISO3.match(code):
        return {"error": "iso3 must be a 3-letter ISO country code, for example 'SDN'."}
    cache_key = ("hdx_security", topic, code.lower())
    cached = ht._LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}
    url = build_search_url(topic, code or None)
    try:
        req = ht._net_build_request(url, headers={"User-Agent": "QGIS-AI-Assistant"})
        with ht._qgis_urlopen(req, timeout=20) as response:
            data = json.loads(ht._read_capped(response).decode())
    except Exception as e:
        return {"error": "HDX lookup failed: " + ht._net.describe_download_failure(e, url)}
    result = data.get("result") if isinstance(data, dict) else None
    packages = result.get("results") if isinstance(result, dict) else None
    if not isinstance(packages, list):
        return {"error": "HDX returned an unexpected answer, so nothing is known about this topic."}
    out = summarise_security(topic, packages, result.get("count") if isinstance(result, dict) else None)
    out["country"] = code.upper() or None
    if not code:
        out["country_note"] = "No country was given, so this is the answer for HDX as a whole; say so, and offer to narrow it to a country if the person wants. Do not ask for an area before answering."
    out["note"] = "Searched on HDX by the words and publishers listed for this topic; a topic with no result is not proof that no source exists elsewhere. The files were not opened and licences are as HDX lists them."
    ht._LOOKUP_CACHE.set(cache_key, out)
    return out
