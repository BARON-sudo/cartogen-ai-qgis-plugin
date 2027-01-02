"""Match a user request to a task in the Humanitarian Mapping Task Register,
work out what information is still missing, and describe what the answer
should turn into.

Two-stage by design (see docs): stage 1 is pure local scoring -- no API call,
no latency, works offline, fully testable. Stage 2 is only reached when the
local result is genuinely ambiguous, and is the caller's job to run; this
module just says so via `ambiguous`.

Nothing here raises. A failure to match is a normal outcome, reported as an
empty match list, and the caller falls through to today's unmodified
behaviour.
"""
import contextlib
import os
import re

from . import output_router, task_register as reg

# A local match is trusted when it clears this score...
CONFIDENT_SCORE = 0.34
# ...and beats the runner-up by this margin. Otherwise: ambiguous.
AMBIGUITY_MARGIN = 0.08
MAX_CANDIDATES = 5

_WORD = re.compile(r"[a-z][a-z\-]{2,}")
_STOP = frozenset(["and", "or", "the", "a", "an", "of", "for", "to", "in", "on", "with", "by", "from", "at", "into", "over", "under", "across", "per", "that", "this", "these", "those", "please", "can", "you", "i", "we", "need", "want", "show", "make", "give", "help", "me", "my", "our", "it", "is", "are", "was", "were", "be", "been", "being", "do", "does", "did", "how", "what", "which", "where", "when", "who", "why", "all", "any", "some"])

# Query words that carry no discriminating power inside this register: nearly
# every task contains them, so they inflate every score equally.
_REGISTER_STOP = frozenset(["map", "mapping", "data", "produce", "create", "area", "areas"])



def _indefinite_article(word):
    """'an' before a vowel letter, else 'a' (F15: the router card said 'a analysis')."""
    first = str(word or "")[:1].lower()
    return "an" if first and first in "aeiou" else "a"


def _tokens(text):
    return {w for w in _WORD.findall((text or "").lower()) if w not in _STOP}


def _score(qtokens, entry):
    """Overlap of query tokens with the task's vocabulary, length-normalised.

    Normalising by the TASK's token count (not the query's) stops long queries
    being dragged toward long tasks, and keeps short precise tasks findable.
    """
    kw = set(entry["kw"])
    if not kw:
        return 0.0
    strong = kw - _REGISTER_STOP
    hits = qtokens & kw
    if not hits:
        return 0.0
    # a hit on a discriminating word is worth more than one on 'map'/'data'
    weight = sum(1.0 if h in strong else 0.25 for h in hits)
    denom = len(strong) or len(kw)
    base = weight / (denom + 1.0)
    # small nudge when the section name is echoed in the query
    if _tokens(entry["cname"]) & qtokens:
        base += 0.05
    return round(min(base, 1.0), 4)


# rc22 live smoke (V1, J5, J16, T2): "Show the severity on the map for smoke_admin" and "Show the INFORM risk on the map" matched
# "Map drought severity" / "Map extreme-heat risk" on the shared words map + severity/risk, and the task's hazard_type slot then made
# the agent ask "Which hazard specifically?" about a hazard the user never mentioned. A task that NAMES one specific hazard is only a
# candidate when the query names that hazard too (or a synonym).
_SPECIFIC_HAZARDS = {
    "flood": {"flood", "floods", "flooded", "flooding", "floodwater", "inundation"},
    "drought": {"drought", "droughts"},
    "landslide": {"landslide", "landslides", "debris"},
    "wildfire": {"wildfire", "wildfires", "fire", "fires", "burn"},
    "earthquake": {"earthquake", "earthquakes", "seismic"},
    "cyclone": {"cyclone", "cyclones", "hurricane", "hurricanes", "storm", "storms", "typhoon"},
    "volcano": {"volcano", "volcanic", "volcanoes"},
    "tsunami": {"tsunami", "tsunamis"},
    "heat": {"heat", "heatwave"},
    "cold": {"cold", "frost", "winter"},
    "avalanche": {"avalanche", "avalanches"},
    "erosion": {"erosion"},
}
_PLAIN_WORD = re.compile(r"[a-z]+")

# Everyday words the register spells differently. rc22 smoke T6: "Cluster smoke_image into four groups" matched "Map vulnerable
# groups" and the agent then claimed raster clustering was unavailable, although the register's image-classification task lists
# unsupervised_classification (whose k-means clusters are exactly that).
_QUERY_SYNONYMS = {"cluster": "classification", "clusters": "classification", "clustering": "classification",
                   "kmeans": "classification", "unsupervised": "classification", "segment": "classification"}


def _names_unmentioned_hazard(query_words, entry):
    """True when the entry's title names a specific hazard and the query names none of that hazard's words. Pure."""
    title = set(_PLAIN_WORD.findall(str(entry.get("text", "")).lower()))
    named = [words for words in _SPECIFIC_HAZARDS.values() if title & words]
    return bool(named) and not any(query_words & words for words in named)


# PLAN-023 R1-5: a task that lists the person's primary persona scores a little higher, the secondary persona half as much. The bonus is
# added only to a task that already matched something in the request (s > 0), so a persona can never make an unrelated task match, and it
# is small next to AMBIGUITY_MARGIN (0.08) + CONFIDENT_SCORE (0.34) so it breaks near-ties, not clear differences.
PERSONA_BONUS = 0.1
SECONDARY_PERSONA_BONUS = 0.05


def _persona_bonus(entry, personas):
    if not personas:
        return 0.0
    listed = entry.get("persona") or ()
    primary, secondary = (*tuple(personas), None, None)[:2]
    if primary and primary != "general" and primary in listed:
        return PERSONA_BONUS
    if secondary and secondary != "general" and secondary in listed:
        return SECONDARY_PERSONA_BONUS
    return 0.0


def match(query, limit=MAX_CANDIDATES, personas=None):
    """Return [(entry, score)] best first. Empty when nothing scores. `personas` is (primary, secondary) persona ids or None."""
    q = _tokens(query)
    if not q:
        return []
    query_words = set(_PLAIN_WORD.findall((query or "").lower()))
    q = q | {_QUERY_SYNONYMS[w] for w in q if w in _QUERY_SYNONYMS}
    scored = []
    for e in reg.load():
        if _names_unmentioned_hazard(query_words, e):
            continue
        s = _score(q, e)
        if s > 0:
            scored.append((e, round(min(s + _persona_bonus(e, personas), 1.0), 4)))
    scored.sort(key=lambda x: (-x[1], x[0]["id"]))
    return scored[:limit]


# Travel-time/access phrasing ("beyond one hour's travel", "within 30 minutes",
# "reachable in under an hour", "drive time") signals a service-area/travel-time
# analysis task, not a plain facility-mapping one -- but _score's own normalisation
# (by the TASK's keyword count, "keeps short precise tasks findable" above)
# structurally favours short, generic keyword lists over longer, more specific
# ones: a 2-word hit against a 3-word kw list scores far higher than an equally
# strong 3-word hit against a 5-word kw list. Live-reported bug, 2026-09-19:
# "Health facilities beyond one hour's travel" matched 25c.01 ("Map health
# facilities", score 0.72, kw={facilities,health,map}) over 7.23 ("Calculate
# travel time to health facilities", the actually-correct task, score 0.55,
# kw={calculate,facilities,health,time,travel}) purely because 7.23's kw list is
# longer. 25c.01's tool hints (add_layer_from_path/apply_categorized_style/
# zoom_to_layer) assume a local data file that doesn't exist; the model then had
# no calculate_service_area in its directive, couldn't find that file, and burned
# its entire tool-call budget probing execute_pyqgis_script's sandbox internals
# instead of ever calling the right tool. Re-ranks toward whichever ALREADY-
# scored candidate uses calculate_service_area when this language is present,
# rather than reweighting the shared scoring formula itself (a change with much
# wider blast radius across every other task in the register -- flagged in
# docs/IMPLEMENTATION_TRACKER.md as a real, unresolved scoring-design tension,
# not silently "fixed" by this narrower, targeted re-rank).
_ACCESS_TIME_LANGUAGE = re.compile(
    r"\b(within|beyond|under|over|outside|past)\b.{0,25}\b(hour|hr|minute|min)s?\b|"
    r"\b(hour|hr|minute|min)'?s?\s+(travel|driv(?:e|ing)|walk(?:ing)?|reach|access)|"
    r"\bservice[\s-]?areas?\b.{0,40}\b(hour|hr|minute|min)s?\b|\b(hour|hr|minute|min)s?\b.{0,30}\bservice[\s-]?areas?\b|"
    r"\btravel[\s-]?time\b|\bdrive[\s-]?time\b|\breachable\b|\bunreachable\b|\bisochrone\b|"
    r"\baccess[\s-]?gaps?\b|\boutside\b.{0,20}\baccess\b"
)


# A short fragment with no action word and no question is not a request. rc11 smoke test (#130): the pasted fragment
# "template: access_map" matched a conflict-analysis task at 0.42, the preview invented "threshold = 5 km", and the user's "yes"
# ran a whole new analysis. Such a message is sent as typed, with no task directive.
_ACTION_WORDS = re.compile(
    r"\b(calculate|compute|create|make|build|show|map|find|list|download|fetch|load|add|remove|delete|export|estimate|"
    r"generate|run|classify|compare|analy[sz]e|draw|plot|clip|buffer|merge|join|style|label|zoom|select|count|"
    r"summari[sz]e|identify|extract|convert|how|what|which|where|who|when|why|can|could|please|"
    # rc46 hand test: "Set the project CRS to EPSG:3857." was refused as a fragment (no action word) and only worked on a retype.
    r"set|change|rename|reproject|hide|turn|switch|open|undo|redo|apply|save|move|use|enable|disable|reset|clear|update|"
    r"filter|sort|group|ungroup|duplicate|copy|paste|replace|fix|repair|tidy|dissolve|split|simplify|smooth|rotate|scale|"
    r"produce|animate|prepare|publish|share|package|write|design|plan|assess|evaluate|monitor|track|simulate|overlay|"
    r"intersect|aggregate|rank|score|prioriti[sz]e|allocate|optimi[sz]e|route|geocode|georeference|mosaic|reclassify|interpolate|"
    r"assign|go|jump|pan|center|centre|reload|refresh|rebuild|insert|new|start|stop|cancel|abort|zoom|"
    r"label|rasteri[sz]e|vectori[sz]e|polygoni[sz]e|snap|measure|query|tell|give|read|get|check|display|print|import)\b"
)
_FRAGMENT_MAX_WORDS = 4


def _is_non_request_fragment(query):
    text = (query or "").lower()
    if "?" in text or len(_tokens(text)) > _FRAGMENT_MAX_WORDS:
        return False
    return not _ACTION_WORDS.search(text)


_FRAGMENT_SHAPE = re.compile(r"[:=]")
# A folder or file path is an answer, never a pasted key: value. rc25 L6 (2026-12-23): the plugin asked where to save the dashboard, the user
# answered C:\rc21test\L6, and the colon after the drive letter made it read as a stray fragment, so the save was refused twice.
_PATH_SHAPE = re.compile(r"^\s*[\"']?(?:[A-Za-z]:[\\/]|\\\\|~?/|\.{1,2}[\\/])")


def is_stray_fragment(query, previous_assistant_text=""):
    """True for a short pasted fragment shaped like a label or key ("template: access_map") that is not a request and does not
    answer a question the assistant just asked. GitHub #130: the rc20 hand test showed a real model calling get_layers and
    create_print_layout for that fragment alone and leaving a layout behind. Deliberately narrow so that natural short replies
    ("yes", "Sanaa", "EPSG:3857" after "which CRS?") are never caught: it needs no action word, at most four words, a colon or equals sign
    (the shape of a pasted key: value), and a previous assistant message that did not end in a question. Pure."""
    text = query or ""
    if _PATH_SHAPE.match(text) or not _is_non_request_fragment(text) or not _FRAGMENT_SHAPE.search(text):
        return False
    return "?" not in (previous_assistant_text or "")[-400:]


# A request that names a tool ("Use optimal_hub_siting to ...") has already said what to run. rc15 hand test (2026-10-06): that request
# matched an OpenStreetMap export task at 0.50, and "Run extract_features_from_imagery on ..." matched an OSM download task at 0.50; the
# injected "prefer these tools" list then steered the model away from the tool the user named, into unrelated calls and a spent call
# budget. A matched task is trusted only if it uses a tool the request names.
_TOOL_NAME = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
# A candidate that does use the named tool must still clear this share of the confidence floor to replace the best match.
_NAMED_TOOL_FLOOR = 0.75


def _known_tool_names():
    """Every tool name the register mentions, plus the live registry when the tools package is loaded. Never raises."""
    names = set()
    for e in reg.load():
        names.update(e.get("tools") or [])
    with contextlib.suppress(Exception):
        from .tools.registry import TOOL_REGISTRY
        names.update(TOOL_REGISTRY)
    return names


# A data source named in plain words has its own fetch tool (1.18.3 hand test A3 and A10): "search HDX for Yemen health facilities
# datasets" matched the task "Map health facilities" and "conflict events in Yemen from UCDP" matched "Map conflict events", whose tool
# lists carry neither search_hdx_datasets nor fetch_ucdp_conflict_events, so a confirmation card for the wrong task appeared. Naming the
# source counts like naming the tool: a task that does not use that tool gives no directive.
_SOURCE_TOOLS = (
    (re.compile(r"\bucdp\b"), "fetch_ucdp_conflict_events"),
    (re.compile(r"\bgdacs\b"), "fetch_gdacs_disaster_alerts"),
    (re.compile(r"\busgs\b"), "fetch_usgs_earthquakes"),
    (re.compile(r"\beonet\b"), "fetch_nasa_eonet_events"),
    (re.compile(r"\bfirms\b"), "fetch_nasa_active_fires"),
    (re.compile(r"\bfts\b"), "fetch_fts_funding_data"),
    (re.compile(r"\b(?:search|find|look\s+for|look\s+up)\b.{0,60}\bdatasets?\b"), "search_hdx_datasets"),
)


def named_tools(query):
    """Tool names the query spells out, e.g. {"optimal_hub_siting"}, plus the fetch tool of a data source it names (UCDP, GDACS, USGS...)."""
    lowered = (query or "").lower()
    candidates = set(_TOOL_NAME.findall(lowered))
    found = candidates & _known_tool_names() if candidates else set()
    known = None
    for pattern, tool in _SOURCE_TOOLS:
        if pattern.search(lowered):
            known = _known_tool_names() if known is None else known
            if tool in known:
                found.add(tool)
    return found


_ASKS_FOR_CHART = re.compile(r"\b(chart|charts|graph|graphs|histogram|histograms|plot|plots|scatter\s?plot|pie|bar\s+chart)\b")
_DIRECTIVE_BUDGET = 495
_TIE_MIN_COVERAGE = 0.25
_SINGLE_HIT_MAX_TOKENS = 8


def _coverage(query, entry):
    """Share of the request's content words that the task's keywords account for (0..1)."""
    tokens = _tokens(query)
    return len(tokens & set(entry.get("kw") or ())) / len(tokens) if tokens else 0.0


# rc46 hand test: "Show the metadata of towns." matched task 20.04 "Create metadata" and planned provenance/export tools; the user only
# wanted to read what the layer says about itself (get_layer_metadata). Reading is not creating: no task directive for it.
_READS_METADATA = re.compile(r"\b(show|display|read|view|see|what(?:'s| is| are)?|get|list|open)\b.{0,30}\b(metadata|abstract)\b")
_WRITES_METADATA = re.compile(r"\b(creat\w*|writ\w*|produc\w*|generat\w*|export\w*|develop\w*|sidecar|provenance|standard\w*|record)\b")


_ASKS_FOR_DASHBOARD = re.compile(r"\bdashboards?\b")


# rc22 main rerun, rows L1 and L5 request 4 (2026-12-21/22): "Show food insecurity (IPC phase 3 or worse) for Yemen by governorate from HAPI." matched
# task 9.20 "Estimate populations facing food insecurity" (0.38, confident), whose tools build an ESTIMATE from WorldPop. The model followed it and
# put WorldPop population counts on a layer named "Yemen - Food Insecurity". A request that names a published source (HAPI, or IPC phases, which
# HAPI serves) must be answered by that source's tool; a task that does not carry it would steer the model to a substitute, so no directive then.
_NAMED_SOURCE_TOOLS = (
    (re.compile(r"\bhapi\b|\bhumanitarian\s+api\b|\bipc\b|\bipc[\s-]*phases?\b|\bphase\s*3\s*(?:\+|or\s+(?:worse|above|higher))"), "fetch_hapi_data"),
)


def _names_a_source_the_task_lacks(lowered, best):
    """True when the request names a published source whose own tool the best task does not use. Pure."""
    tools = best.get("tools") or ()
    return any(pattern.search(lowered) and tool not in tools for pattern, tool in _NAMED_SOURCE_TOOLS)


def _is_weak_match(query, best, top):
    """True when the best task must not steer the model, i.e. the verdict is "below confidence floor": no directive, the message goes as typed.

    The guards are tried in the order they used to run inline in classify(); each one that asks another module is wrapped on its own so a
    failure there skips only that guard, as before."""
    lowered = (query or "").lower()
    # An access/drive-time request whose best task is NOT led by calculate_service_area is a wrong match, and a wrong directive is
    # worse than none (rc10 smoke test: "Calculate a one-hour driving service area from the point ..." matched 21.23 "Calculate
    # area and density" at 0.42 and the model went on to fetch a population raster, estimate exposure and export a CSV nobody
    # asked for). Treat it like a below-floor match: no directive, the message is sent as typed.
    if _ACCESS_TIME_LANGUAGE.search(lowered) and (best.get("tools") or [None])[0] != "calculate_service_area":
        return True
    if top < CONFIDENT_SCORE:
        return True
    if _names_a_source_the_task_lacks(lowered, best):
        return True
    # "Calculate soil erosion risk" matched "Map erosion" (tools: load a file, style it) and "Create thiessen polygons around the health
    # facilities" matched "Map health facilities": a task that can only show data cannot do a computation an approved Processing
    # algorithm can (core/agent/algorithm_topics.py). No directive then; the message goes as typed and the router offers the algorithm tools.
    with contextlib.suppress(Exception):
        from .algorithm_topics import computation_request
        if computation_request(query, best.get("tools")):
            return True
    # rc48 hand test (#380): a strong algorithm match the task does not carry means the task directive would steer the model away from it
    # ("Sort the districts by population" matched "Map population distribution"). Same verdict as a below-floor match: no directive.
    # PLAN-023 R11-5: a request that NAMES a dashboard, matched to a task that builds one, keeps its directive whatever an algorithm scores. Adding 11 chart and information
    # algorithms to the topic index moved the score of qgis:pointsdisplacement for "build me a dashboard of displacement by district" from 9.98 to 10.03 (the corpus size
    # shifts every word's weight), across the 10.0 bar, on the one word "displacement" that the request uses for the data and not for the tool: a bar that a one-word coincidence
    # can sit on either side of must not decide a request that names what it wants built.
    names_a_dashboard = bool(_ASKS_FOR_DASHBOARD.search(lowered)) and any("dashboard" in t for t in best.get("tools") or ())
    with contextlib.suppress(Exception):
        from .algorithm_topics import algorithm_outranks_task
        if not names_a_dashboard and algorithm_outranks_task(query, best.get("id"), top, best.get("text", "")):
            return True
    # rc45 smoke run, check I4: "make a chart of population by district" matched "Map population distribution" (WorldPop fetch, zonal
    # statistics, styling) and the model was sent after a map nobody asked for. A request that names a chart is answered by the chart tools.
    if _ASKS_FOR_CHART.search(lowered) and not any("chart" in t or "dashboard" in t for t in best.get("tools") or ()):
        return True
    # In a long request one shared word is a coincidence, whatever it scores: a task with a two-word keyword list scores 0.33-0.5 on
    # a single hit. rc17 hand test R4: a raster colour-ramp request shared one word with a data-standards task. A long request needs
    # two distinct hits; a short one ("a dashboard of displacement by district") may be matched on one.
    return len(_tokens(query)) > _SINGLE_HIT_MAX_TOKENS and len(_tokens(query) & set(best.get("kw") or ())) < 2


def classify(query, personas=None):
    """Full local verdict for a query. `personas` is (primary, secondary) persona ids or None (see PERSONA_BONUS).

    {"matches": [...], "best": entry|None, "score": float,
     "ambiguous": bool, "reason": str}

    `ambiguous` is the single signal telling the caller a disambiguation API
    call is worth making. It is True when the best score is below the
    confidence floor, or when the runner-up is within AMBIGUITY_MARGIN and
    belongs to a different section (same-section neighbours are usually
    interchangeable enough not to be worth an extra call).
    """
    if _is_non_request_fragment(query):
        return {"matches": [], "best": None, "score": 0.0,
                "ambiguous": False, "reason": "too short to be a request"}
    lowered = (query or "").lower()
    if _READS_METADATA.search(lowered) and not _WRITES_METADATA.search(lowered):
        return {"matches": [], "best": None, "score": 0.0,
                "ambiguous": False, "reason": "reads layer metadata"}
    with contextlib.suppress(Exception):
        from .algorithm_topics import names_algorithm
        if names_algorithm(query):
            return {"matches": [], "best": None, "score": 0.0,
                    "ambiguous": False, "reason": "names a Processing algorithm"}
    ms = match(query, personas=personas)
    if not ms:
        return {"matches": [], "best": None, "score": 0.0,
                "ambiguous": False, "reason": "no match"}
    named = named_tools(query)
    if named:
        usable = [(e, sc) for e, sc in ms if named & set(e.get("tools") or [])]
        if not usable or usable[0][1] < CONFIDENT_SCORE * _NAMED_TOOL_FLOOR:
            return {"matches": ms, "best": None, "score": 0.0, "ambiguous": False,
                    "reason": "names a tool the matched task does not use"}
        ms = usable
    best, top = ms[0]
    if _ACCESS_TIME_LANGUAGE.search((query or "").lower()) and \
            "calculate_service_area" not in best.get("tools", []):
        for e, s in match(query, limit=25):
            if "calculate_service_area" in e.get("tools", []) and s >= CONFIDENT_SCORE:
                best, top = e, s
                ms = [(e, s)] + [(m_e, m_s) for m_e, m_s in ms if m_e.get("id") != e.get("id")]
                break
    if _is_weak_match(query, best, top):
        return {"matches": ms, "best": best, "score": top,
                "ambiguous": True, "reason": "below confidence floor"}
    if len(ms) > 1:
        second, s2 = ms[1]
        if 0 <= (top - s2) < AMBIGUITY_MARGIN and second["cat"] != best["cat"]:
            # A tie is only trusted when the winner's keywords cover a fair share of the request's own content words. rc15 and rc17
            # hand tests: a 22-word severity request matched "Spatial analysis" and an 18-word buffer-clip-export plan matched a
            # water and sanitation task, each on two generic words ("calculate", "population"; "distance", "points"), and the
            # injected task directive sent the model after WorldPop and service-area tools nobody asked for. A short request that
            # the task really describes ("build me a dashboard of displacement by district") covers about half of its words.
            # Below the bar the verdict is the same as "below confidence floor": no directive, message sent as typed.
            if _coverage(query, best) < _TIE_MIN_COVERAGE:
                return {"matches": ms, "best": best, "score": top,
                        "ambiguous": True, "reason": "below confidence floor"}
            return {"matches": ms, "best": best, "score": top,
                    "ambiguous": True, "reason": "tie across sections"}
    return {"matches": ms, "best": best, "score": top,
            "ambiguous": False, "reason": "confident"}


# The user naming an output explicitly beats the task's default contract.
# "make a dashboard of displacement over time" matches a task whose contract
# is `layer`; the word "dashboard" is a direct instruction and must win.
_OUTPUT_OVERRIDE = [
    ("dashboard", r"\bdashboard\b"),
    # "report" as a NOUN names a deliverable ("write a report", "a situation report", "report on ..."); as a VERB it only asks for the answer
    # ("Report the model used and the detection count", "report each ID"). rc18 hand test R3/N5 (2026-10-06): the verb form forced an
    # MD-file deliverable, and after a failed run a follow-up turn demanded generate_spatial_report that nobody asked for.
    ("report",    (r"\b(?:a|an|the|my|our|this|that|full|short|written|pdf|word|spatial|situation|summary)\s+(?:\w+\s+)?report\b|"
                  r"\breport\s+(?:on|about)\b|\bsitrep\b|\bwrite[- ]?up\b|\bprofile\b|\b(?:generate|write|produce|prepare|draft|create|make)\s+(?:\w+\s+){0,2}report\b")),
    ("layout",    r"\bprint layout\b|\bmap book\b|\batlas\b|\bprintable\b|\bpdf map\b|\bposter\b|\bmap\b[^.?!]{0,80}\b(?:pdf|png|jpe?g)\b|\b(?:pdf|png|jpe?g)\b[^.?!]{0,30}\bmap\b|\ba[0-5]\b[^.?!]{0,40}\bmap\b|\bexport\b[^.?!]{0,30}\blayout\b"),  # C45A 2026-12-28: "an A4 map ... as PDF" is a layout, not an export
    # "download" is deliberately NOT here: "download the whole Yemen population raster and then estimate ..." names the INPUT to fetch, not a file
    # to produce; it forced a GPKG+CSV deliverable and four unrequested export files (rc10 smoke test, 2026-10-01).
    ("dataset",   r"\bexport\b|\bgeopackage\b|\bshapefile\b|\bgeojson\b|\bcsv\b"),
    ("analysis",  r"\bhow many\b|\bhow much\b|\bcalculate\b|\bstatistics\b|\btable\b|\bcount\b"),
    ("layer",     r"\bon the map\b|\badd .*layer\b|\bstyle\b|\bsymboli[sz]e\b"),
]


def output_override(query):
    """The output the user explicitly asked for, or None. A question about the past or the present state ("Did you export my map to PDF
    yesterday?", Haiku run 2026-12-28, C48) names none: it had forced an export and the false line "You asked for this explicitly"."""
    q = (query or "").lower().strip()
    if re.match(r"^\W*(?:did|do|does|have|has|had|was|were|is|are)\s+(?:you|i|we|it|they|the|my|our|this|that|there)\b[^?]*\?\s*$", q):
        return None
    for kind, pat in _OUTPUT_OVERRIDE:
        if re.search(pat, q):
            return kind
    return None


# --------------------------------------------------------------- slots -----

# Evidence in the query itself that a slot is already answered.
_SLOT_EVIDENCE = {
    "aoi":            r"(?i)\b(?:in|for|across|of)\s+(?!(?:reporting|analysis|mapping|planning|monitoring|export|delivery|each|every|all|some|any|which|what|where|our|my|your|the|a|an|this|that|these|those|admin|qgis|current)\b)([a-zA-Z\w\-']+)|"
                      r"current (extent|canvas|view)|\bthis layer\b|\bloaded\b|\bselected\b",
    "admin_level":    r"admin\s*[0-3]|district|province|governorate|country level|admin level",
    "time_range":     r"\b(19|20)\d{2}\b|last \w+ (day|week|month|year)|since |between .* and |"
                      r"q[1-4]\b|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec",
    # A request for the hazard picture as a whole ("an interactive hazard dashboard", "multi-hazard watch", "all hazards") has answered "which hazard": it wants every hazard layer in the area. Haiku run
    # 2026-12-20, L6: after the earthquake and GDACS answers the dashboard request was met with "Which hazard specifically?" and no dashboard was made. A bare "hazard map" still asks.
    "hazard_type":    r"flood|drought|earthquake|cyclone|landslide|wildfire|tsunami|volcan|storm|"
                      r"conflict|heat|avalanche|"
                      r"multi[\s-]?hazard|\b(?:all|any|every|each)\s+(?:the\s+)?hazards?\b|\bhazards?\s+(?:dashboard|watch|monitor\w*|overview|summary|situation|alerts?)\b",
    "imagery":        r"sentinel|landsat|planet|maxar|drone|orthomos|radar|sar\b|ndvi|imagery from|\bloaded raster\b|\braster\b|\.tiff?\b|"
                      r"\bimage layer\b",
    "population_src": r"worldpop|hdx|census|gridded|facebook|meta population|our own|existing layer",
    # A coordinate pair or "the point/origin" also answers it: a service area can start from a point rather than a
    # facility, and asking "which facility type?" of "population within one hour's drive of the point 4902068.0, 1799912.0"
    # was a question with no answer (rc10 smoke test, 2026-10-01).
    "facility_type":  r"health|school|clinic|hospital|water point|borehole|latrine|market|warehouse|"
                      r"shelter|distribution point|\bhubs?\b|\bdepots?\b|\bfacilit(?:y|ies)\b|\bsites?\b|\bcamps?\b|"
                      r"\bcent(?:re|er)s?\b|\bstations?\b|-?\d+\.\d+\s*,\s*-?\d+\.\d+|"
                      r"\b(?:the|this|that|my|an?)\s+(?:point|origin|location|site|coordinates?)\b",
    # A number (digits or a word) followed by a distance or time unit, plurals included. This was
    # digits-only with singular-only units ("hour\b" can't match "hours"), so "one hour's travel",
    # "2 hours" and "30 minutes" all counted as no threshold. The 5 km default was then added
    # next to the user's own one-hour limit. Live-reported 2026-09-24: "Health facilities beyond
    # one hour's travel" became "Given: threshold = 5 km" and a plan step saying "(1 hour / 5 km)".
    "threshold":      r"\b(?:\d+(?:\.\d+)?[\s\-]*|(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|"
                      r"fifteen|twenty|thirty|forty|forty-five|fifty|sixty|ninety|half\s+an?)[\s\-]+)"
                      r"(?:km|kms|kilomet(?:er|re)s?|m|met(?:er|re)s?|mins?|minutes?|hours?|hrs?)\b",
    "sector":         r"\bwash\b|nutrition|food security|protection|education|shelter|livelihood|health",
    # Engineering hydrology (task 36.01): none of these has a default, because a guessed DEM, IDF curve or runoff coefficient
    # produces a confident-looking design number with nothing behind it.
    "dem_source":     r"\bdem\b|digital elevation|copernicus dem|srtm|alos aw3d|elevation raster",
    "idf_source":     r"\bidf\b|intensity.duration.frequency|rainfall station|design rainfall (?:curve|source)",
    "runoff_coefficient": r"runoff coefficient|coefficient\s+c\b|\bc\s*=\s*(?:0(?:\.\d+)?|1(?:\.0+)?)\b",
}


# A request that names its own data ("candidate locations in smoke_hubs ... demand in smoke_points") has said where the facilities,
# the area and the population are; asking "Which facility or service type?" of it was a question with no answer (rc17 hand test R2,
# 2026-10-06: asked twice and "Synthetic humanitarian supply hubs" was not accepted). Slots with no safe default that name a
# real-world choice (hazard, sector, DEM ...) are NOT satisfied this way.
_DATA_REFERENCE_SLOTS = frozenset({"facility_type", "aoi", "admin_level", "population_src"})
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


def has_explicit_data_reference(query, layer_names=None):
    """True when the query names data the user already has.

    With `layer_names` (the project's loaded layers) it is true only if one of them is named in the query: a snake_case word that is
    a column or an algorithm name is not a data reference (code review of the first version). Without it (no project information,
    e.g. offline tests) a snake_case word that is not a tool name, or a data file name, counts."""
    low = (query or "").lower()
    if layer_names is not None:
        return any(n and re.search(r"(?<![\w])" + re.escape(str(n).lower()) + r"(?![\w])", low) for n in layer_names)
    tools = _known_tool_names()
    if any(t not in tools for t in _SNAKE.findall(low)):
        return True
    return bool(re.search(r"\b[\w\-]+\.(?:gpkg|shp|geojson|csv|tif|tiff|kml)\b", low))


def missing_slots(entry, query, context=None, layer_names=None):
    """Slots the task needs that neither the query nor QGIS context supplies.

    `context` is an optional dict of things the host already knows, e.g.
    {"aoi": "canvas extent", "admin_level": "admin2"}; pass what QGIS can
    answer so the user is never asked for it.
    """
    if not entry:
        return []
    ctx = context or {}
    q = (query or "").lower()
    out = []
    own_data = has_explicit_data_reference(query, layer_names)
    for slot in entry.get("slots", []):
        if ctx.get(slot):
            continue
        if own_data and slot in _DATA_REFERENCE_SLOTS:
            continue
        pat = _SLOT_EVIDENCE.get(slot)
        if pat and re.search(pat, query or "", re.I):
            continue
        if pat and re.search(pat, q):
            continue
        out.append(slot)
    return out


def clarify_question(entry, missing, layer_names=None):
    """One consolidated question covering every missing slot.

    Policy is 'ask once, then default': this is asked a single time. If the
    user does not answer, the caller applies defaults() and states them.
    """
    if not entry or not missing:
        return ""
    lines = ["To do this well I need a bit more: **{}**".format(entry["text"]), ""]
    lines.extend(f"- {reg.SLOT_QUESTIONS.get(s, s)}" for s in missing)
    lines.append("")
    stated = defaults(missing, layer_names=layer_names, entry=entry)
    if stated:
        lines.append("If you'd rather I just proceed, I'll use: "
                     + "; ".join(f"{k} = {v}" for k, v in stated.items()) + ".")
    return "\n".join(lines)


# Tool-name fragments that actually consume a slot with a default. A default is stated to the model as "Given: slot = value", so
# it is only injected for a task whose tool chain can use it (#304, rc40 hand test: a hub ranking was told "threshold = 5 km", a
# classification of a loaded raster "imagery = most recent low-cloud scene"). Slots not listed here keep the old behaviour.
_SLOT_CONSUMERS = {
    "threshold": ("service_area", "access", "travel_time", "buffer", "nearest", "isochron", "coverage", "catchment", "route"),
    "imagery": ("ndvi", "ndwi", "ndre", "imagery", "sentinel", "landsat", "stac", "satellite", "change_detection"),
    "population_src": ("popul", "worldpop", "exposure", "need", "demand", "coverage", "catchment"),
}


def _chain_uses(entry, slot):
    fragments = _SLOT_CONSUMERS.get(slot)
    if fragments is None or not entry:
        return True
    return any(f in str(t).lower() for t in (entry.get("tools") or []) for f in fragments)


def defaults(missing, entry=None, layer_names=None):
    """{slot: value} for the missing slots that have a safe default.

    Slots whose default is None are deliberately excluded -- guessing a hazard
    type or a sector produces confidently wrong humanitarian output. With `entry`, a default is also left out when none of the
    task's tools can use the slot (see _SLOT_CONSUMERS).
    """
    out = {}
    for s in missing:
        if s == "aoi" and (layer_names is not None and len(layer_names) == 0):
            continue
        val, kind = reg.SLOT_DEFAULTS.get(s, (None, "ask"))
        if val is not None and kind != "ask" and _chain_uses(entry, s):
            out[s] = val
    return out


def unresolvable(missing, layer_names=None):
    """Missing slots that have no safe default and genuinely need an answer."""
    unres = []
    for s in missing:
        val, _kind = reg.SLOT_DEFAULTS.get(s, (None, "ask"))
        if val is None:
            unres.append(s)
        elif s == "aoi" and (layer_names is not None and len(layer_names) == 0):
            # On an empty canvas with zero layers loaded, "current canvas extent" cannot be defaulted.
            unres.append(s)
    return unres


# ------------------------------------------------------- prompt + output ---

def task_directive(entry, filled=None, query=None):
    """The compact instruction injected into the model prompt.

    Deliberately short: this rides alongside the existing system prompt, and
    prompt_refiner.py's budget discipline applies here too.
    """
    if not entry:
        return ""
    parts = [
        "Recognised task {} ({}): {}.".format(entry["id"], entry["cname"], entry["text"]),
        "Deliver: {}.".format(reg.OUTPUT_INTENT.get(output_override(query) or entry["out"],
                                              entry["out"])),
    ]
    tools = list(entry.get("tools") or [])
    # A tool the user named leads the chain: "Run extract_features_from_imagery on loaded raster smoke_image" matched a task whose chain starts
    # with OSM fetches (rc18 R3), and the model was told to try those first.
    named = [t for t in tools if t in named_tools(query or "")]
    if named:
        tools = named + [t for t in tools if t not in named]
    # A data source the request names (OpenStreetMap/Overpass, HDX) leads the chain and a local-file loader goes last unless a file is
    # named: 6.02 "Map hospitals and clinics" otherwise opened with add_layer_from_path for an Overpass request (2026-10-09).
    with contextlib.suppress(Exception):
        from .capabilities import lead_tools_for_task
        tools = lead_tools_for_task(tools, query)
    # When the user overrides the output ("...as a dashboard"), the task's own
    # chain ends in the wrong renderer. Append the one the requested output
    # actually needs, or the model is told to deliver an HTML dashboard while
    # being handed a chain that ends in zoom_to_layer.
    for t in (output_contract(entry, query) or {}).get("render", []):
        if t not in tools:
            tools.append(t)
    if tools:
        parts.append("Prefer these tools, in order: {}.".format(", ".join(tools)))
    if filled:
        parts.append("Given: " + "; ".join(f"{k} = {v}" for k, v in filled.items()) + ".")
    with contextlib.suppress(Exception):
        from .algorithm_topics import algorithms_for_task
        algorithms = algorithms_for_task(entry.get("id"))
        if algorithms:
            # The directive rides beside the system prompt and has a character budget (tests/test_task_register.py): add algorithm ids
            # only while they fit; the model can always search for more with find_processing_algorithm.
            head = "Algorithms (find_processing_algorithm, then run_allowlisted_processing_algorithm): "
            used = len(" ".join(parts)) + 1 + len(head) + 1
            chosen = []
            for alg_id in algorithms[:3]:
                if used + len(alg_id) + 2 <= _DIRECTIVE_BUDGET:
                    chosen.append(alg_id)
                    used += len(alg_id) + 2
            if chosen:
                parts.append(head + ", ".join(chosen) + ".")
    return " ".join(parts)


def output_contract(entry, query=None):
    """What the caller should do with the model's answer.

    {"kind": "layer", "intent": "...", "render": [tool names], "task": "id"}
    `render` is the tail of the tool chain -- the part that turns a result
    into something the user can see.
    """
    if not entry:
        return None
    explicit = output_override(query)
    kind = explicit or entry["out"]
    render_tools = {
        "layer":     ["apply_categorized_style", "zoom_to_layer"],
        "layout":    ["create_print_layout", "print_map"],
        "dashboard": ["generate_html_dashboard"],
        "report":    ["generate_report", "generate_spatial_report"],
        "analysis":  ["field_statistics", "export_to_csv"],
        "dataset":   ["export_layer", "export_to_csv"],
        "guidance":  [],
    }
    return {
        "task": entry["id"],
        "kind": kind,
        "overridden": kind != entry["out"],
        # True only when the user's own words named the output. The auto-follow-up in
        # output_router acts on this alone: a task match merely *implying* a deliverable is
        # not a request for one (rc7 smoke test F10: an unrequested CSV export was forced).
        "explicit": explicit is not None,
        "intent": reg.OUTPUT_INTENT.get(kind, kind),
        "render": output_router.layout_render(kind, query, [t for t in render_tools.get(kind, []) if t in entry.get("tools", [])] or render_tools.get(kind, [])),
        "format": output_router.named_format(query) if kind == "layout" else None,
    }


# ------------------------------------------------------- files in and out --

def attachment_plan(entry, attachments):
    """What will be done with each attached file, and whether it fits the task.

    Returns [{"path", "name", "kind", "tool", "line", "accepted"}]. `accepted`
    is False when the task does not list that media kind -- the file is still
    described and still sent, but the caller can say so rather than silently
    ignoring it.
    """
    from . import file_io

    out = []
    acc = set((entry or {}).get("acc", []) or [])
    for path in attachments or []:
        kind = file_io.classify(path)
        line = file_io.describe_attachment(path, (entry or {}).get("text", ""))
        out.append({
            "path": path,
            "name": os.path.basename(path or ""),
            "kind": kind,
            "tool": file_io.reader_for(kind, (entry or {}).get("text", "")) if kind else None,
            "line": line or "{} -- unrecognised file type, sent as plain text".format(os.path.basename(path or "")),
            "accepted": bool(kind) and (not acc or kind in acc),
        })
    return out


def compose_user_message(query, filled=None, plan=None):
    """The exact text that will be sent as the user turn.

    The original wording is never rewritten -- it leads, verbatim. What is
    appended is only the facts the model would otherwise have to guess at:
    the slot values that were resolved on its behalf, and what each attached
    file is. Nothing here restates the system prompt.
    """
    parts = [(query or "").strip()]
    if filled:
        parts.append("Given: " + "; ".join(f"{k} = {v}"
                                           for k, v in sorted(filled.items())) + ".")
    if plan:
        lines = ["Attached files:"]
        lines.extend("- " + p["line"] for p in plan)
        parts.append("\n".join(lines))
    return "\n\n".join(p for p in parts if p)


def expected_output(entry, query=None):
    """One sentence naming the artifact the user should end up with."""
    from . import file_io

    if not entry:
        return ""
    kind = output_override(query) or entry["out"]
    return file_io.artifact_sentence(kind, entry.get("tools", []))


def reasoning(entry, score, filled, plan, query=None):
    """Why this request is being sent the way it is -- shown to the user.

    Every line is a statement about a decision that was actually made, in the
    order it was made. No line is decorative: if there were no attachments,
    there is no attachment line.
    """
    if not entry:
        return ["No register task matched -- sending the request unchanged."]
    lines = [
        "Matched task {} in section {} ({}), confidence {:.2f}.".format(entry["id"], entry["cat"], entry["cname"], score),
    ]
    over = output_override(query)
    if over and over != entry["out"]:
        lines.append("You asked for {} {}, so that overrides the task's usual {} output.".format(_indefinite_article(over), over, entry["out"]))
    lines.append(f"Deliverable: {expected_output(entry, query)}.")
    if filled:
        lines.append("Assumed, because you did not specify: "
                     + "; ".join(f"{k} = {v}" for k, v in sorted(filled.items())) + ".")
    for p in plan or []:
        if p["accepted"]:
            lines.append("Attachment {} will be read as {}.".format(p["name"], p["kind"]))
        else:
            lines.append("Attachment {} is not a file type this task uses -- "
                         "it will be passed as plain text.".format(p["name"]))
    if entry.get("tools"):
        lines.append("Tool order suggested to the model: {}.".format(", ".join(entry["tools"])))
    with contextlib.suppress(Exception):
        from .algorithm_topics import algorithms_for_task
        algorithms = algorithms_for_task(entry.get("id"))
        if algorithms:
            lines.append("Approved Processing algorithms that fit this task (find_processing_algorithm gives each one's parameters, "
                         "run_allowlisted_processing_algorithm runs it; use one only when a listed tool does not cover the step): {}."
                         .format(", ".join(algorithms)))
    return lines


def slot_context_from_map(map_context):
    """Slot values QGIS can answer without asking the user.

    The register's slots are questions; some of them the host already knows
    the answer to, and asking anyway is the difference between a plugin that
    helps and one that interrogates. Only facts that are actually true of the
    open project are returned -- nothing is invented to suppress a question.

    Today that is the area of interest: if the project has layers, there is an
    extent and an active layer, and 'the area you are looking at' is a real
    answer to "which area?". It is still stated back to the user in the prompt
    preview, so a wrong assumption is visible before anything is sent.
    """
    ctx = {}
    if not isinstance(map_context, dict):
        return ctx
    layers = map_context.get("layers") or []
    if layers:
        active = map_context.get("active_layer")
        # map_context reports the string "None" when nothing is active.
        if active and active != "None":
            ctx["aoi"] = f"the current canvas extent (active layer: {active})"
        else:
            ctx["aoi"] = "the current canvas extent"
    return ctx
