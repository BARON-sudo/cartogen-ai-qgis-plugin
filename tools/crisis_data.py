"""Data side of the live crisis scenarios (PLAN-092): fetch real, current, open data at run time and fall back to a dated snapshot when the network or a service fails. No QGIS here.

Why a snapshot at all: the final live test run must not fail because HDX or HAPI had a bad minute, and CI must be able to check the map-making half without the internet. So every fetch
goes through acquire(): it first tries the real service (the plugin's own network phases, the same code the chat tools run), and only if that fails does it read the committed snapshot in
tools/crisis_cache/. Every result says which one it was ("live" or "cache"), when the data was fetched, where it came from and under which licence, and the runner prints it. A run that
used a snapshot says so in its report and in its attribution file; nothing is presented as live when it was not.

Modes: "live" (default: live first, snapshot if live fails), "cache" (snapshot only: deterministic, what CI uses), "live-only" (fail if live fails: for proving the services are up).

Snapshots are made by `python tools/crisis_data.py refresh` (needs the internet and the plugin source) and are trimmed: boundaries are simplified and keep only the admin code and name; facility
points keep only the facility type and name, never an address, a phone number or an operator. Do No Harm: nothing here fetches protection data, beneficiary lists or individual incidents.

Honest status: written and run in the cloud sandbox against the real services on 2026-12-17 (the network phases, the snapshots and every pure function are covered by tests/test_crisis_scenarios.py);
the QGIS half (tools/crisis_scenarios.py) runs in the qgis-live-tests CI job, not yet on a person's Windows QGIS."""
import argparse
import contextlib
import datetime
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CACHE_DIR = HERE / "crisis_cache"
SPEC_FILE = REPO / "docs" / "CRISIS_SCENARIOS.json"
MODES = ("live", "cache", "live-only")

# Hosts a HOT export may be downloaded from. The URL is read from HDX's own record of the dataset, never from a person or a model; this list is the second fence.
HOT_HOSTS = ("data.humdata.org", "production-raw-data-api.s3.amazonaws.com")
FACILITY_KEEP = ("id", "name_en", "name", "amenity", "healthcare")          # no address, phone, e-mail, operator or opening hours: not needed for a count, and a risk for small facilities
BOUNDARY_KEEP = ("adm1_pcode", "adm1_name", "adm0_pcode")
FILE_KINDS = ("cod_ab", "hot_export")


def find_plugin_src(hint=None):
    """The folder that contains the cartogen_ai package: --plugin-src, the repo's src/, or the package's plugin/ folder. Pure apart from reads."""
    for base in ([Path(hint)] if hint else [REPO / "src", REPO / "plugin", HERE.parent / "plugin"]):
        if (base / "cartogen_ai" / "core").is_dir():
            return base
    return None


def ensure_plugin_on_path(hint=None):
    with contextlib.suppress(ImportError):
        import cartogen_ai
        return True
    src = find_plugin_src(hint)
    if src and str(src) not in sys.path:
        sys.path.insert(0, str(src))
    try:
        import cartogen_ai  # noqa: F401
    except ImportError:
        return False
    return True


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def cache_key(kind, params):
    """A stable file stem for one request: kind plus its parameters in sorted order. Pure."""
    return kind + "__" + "__".join(f"{slug(k)}-{slug(v)}" for k, v in sorted(params.items()) if v not in (None, ""))


# ---- geometry trimming (pure) ---------------------------------------------------------------------------------------------------------------------------------------------------------

def _perp_dist(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return ((x - (x1 + t * dx)) ** 2 + (y - (y1 + t * dy)) ** 2) ** 0.5


def simplify_line(points, tol):
    """Douglas-Peucker, iterative (no recursion limit on a 100,000-vertex coastline). Keeps the first and last point. Pure."""
    if len(points) < 3 or tol <= 0:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        lo, hi = stack.pop()
        far, far_d = -1, 0.0
        for i in range(lo + 1, hi):
            d = _perp_dist(points[i], points[lo], points[hi])
            if d > far_d:
                far, far_d = i, d
        if far_d > tol:
            keep[far] = True
            stack.extend(((lo, far), (far, hi)))
    return [p for p, k in zip(points, keep, strict=True) if k]


def _ring(ring, tol, dp):
    pts = simplify_line([(round(x, dp), round(y, dp)) for x, y, *_ in ring], tol)
    if len(pts) < 4 or pts[0] != pts[-1]:
        if pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        if len(pts) < 4:
            return None
    return [list(p) for p in pts]


def trim_geometry(geom, tol=0.0, dp=5):
    if not geom:
        return None
    kind, coords = geom.get("type"), geom.get("coordinates")
    if kind == "Point":
        return {"type": "Point", "coordinates": [round(coords[0], dp), round(coords[1], dp)]}
    if kind == "Polygon":
        rings = [r for r in (_ring(ring, tol, dp) for ring in coords) if r]
        return {"type": "Polygon", "coordinates": rings} if rings else None
    if kind == "MultiPolygon":
        polys = []
        for poly in coords:
            rings = [r for r in (_ring(ring, tol, dp) for ring in poly) if r]
            if rings and len(rings[0]) >= 4:
                polys.append(rings)
        return {"type": "MultiPolygon", "coordinates": polys} if polys else None
    return None


def trim_geojson(obj, keep, tol=0.0, dp=5):
    """A GeoJSON FeatureCollection with only the properties in `keep`, rounded coordinates and (for polygons) simplified rings. Pure."""
    out = []
    for feature in (obj or {}).get("features", []):
        geom = trim_geometry(feature.get("geometry"), tol, dp)
        if geom is None:
            continue
        props = {k: feature.get("properties", {}).get(k) for k in keep if (feature.get("properties") or {}).get(k) is not None}
        out.append({"type": "Feature", "properties": props, "geometry": geom})
    return {"type": "FeatureCollection", "features": out}


def whitelist_facilities(obj):
    """Facility features reduced to FACILITY_KEEP; polygons (buildings) become their first-ring midpoint so every feature is a point. Pure: no QGIS needed for a count."""
    out = []
    for feature in (obj or {}).get("features", []):
        geom = feature.get("geometry") or {}
        if geom.get("type") == "Point":
            point = [round(geom["coordinates"][0], 5), round(geom["coordinates"][1], 5)]
        elif geom.get("type") in ("Polygon", "MultiPolygon"):
            ring = geom["coordinates"][0] if geom["type"] == "Polygon" else geom["coordinates"][0][0]
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            point = [round((min(xs) + max(xs)) / 2, 5), round((min(ys) + max(ys)) / 2, 5)]
        else:
            continue
        props = {k: (feature.get("properties") or {}).get(k) for k in FACILITY_KEEP}
        out.append({"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": point}})
    return {"type": "FeatureCollection", "features": out}


# ---- live fetchers (the plugin's own network phases) ----------------------------------------------------------------------------------------------------------------------------------

def _live_cod_ab(params):
    from cartogen_ai.core.agent.tools import humanitarian_tools as ht
    return ht.fetch_hdx_admin_boundaries_network_phase(params["iso3"], "ADM1", True)


def _live_hot_export(params):
    """A HOT OpenStreetMap export from HDX. load_hdx_resource refuses these (the file is on HOT's own S3 bucket, not on HDX), so the scenarios read the link from HDX's record of the
    dataset, check its host against HOT_HOSTS, and download it with the plugin's own capped, redirect-checked downloader. Found 2026-12-17; reported, not changed (no src change in this PR)."""
    from cartogen_ai.core.agent.tools import humanitarian_tools as ht
    from cartogen_ai.core.agent.tools.vector_tools import _prefetch_url_to_temp
    name = f"hotosm_{params['iso3'].lower()}_{params.get('theme', 'health_facilities')}"
    show_url = f"https://data.humdata.org/api/3/action/package_show?id={name}"
    req = ht._net_build_request(show_url, headers={"User-Agent": "QGIS-AI-Assistant"})
    with ht._qgis_urlopen(req, timeout=30) as response:
        package = json.loads(ht._read_capped(response).decode()).get("result") or {}
    resource = next((r for r in package.get("resources", []) if str(r.get("format", "")).lower() == "geojson"), None)
    if not resource:
        return {"error": f"'{name}' lists no GeoJSON file on HDX."}
    url = resource.get("url") or ""
    host = re.sub(r"^https://([^/]+)/.*$", r"\1", url)
    if not url.startswith("https://") or host not in HOT_HOSTS:
        return {"error": f"The GeoJSON link of '{name}' points at '{host}', which is not on the list of hosts these scenarios download from."}
    path, _is_temp = _prefetch_url_to_temp(url)
    member_data = None
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            member = next((n for n in z.namelist() if n.lower().endswith(".geojson")), None)
            member_data = z.read(member) if member else None
    else:
        member_data = Path(path).read_bytes()
    with contextlib.suppress(OSError):
        os.remove(path)
    if not member_data:
        return {"error": f"The download for '{name}' held no GeoJSON file."}
    fd, tmp = tempfile.mkstemp(suffix=".geojson")
    with os.fdopen(fd, "wb") as f:
        f.write(member_data)
    return {"success": True, "iso3": params["iso3"].upper(), "dataset": name, "dataset_title": package.get("title"), "licence": package.get("license_title") or package.get("license_id"),
            "organization": (package.get("organization") or {}).get("title"), "dataset_modified": str(package.get("metadata_modified", ""))[:10],
            "page_url": f"https://data.humdata.org/dataset/{name}", "source_url": url, "local_path": tmp}


def _live_hapi(params):
    from cartogen_ai.core.agent.tools import hapi_tools as hp
    return hp.fetch_hapi_data_network_phase(params["theme"], params["iso3"], int(params.get("admin_level", 1)))


def bbox_of(params):
    """'34.0,12.0,60.0,42.0' (a cache-key-friendly string) -> [34.0, 12.0, 60.0, 42.0], or None. Pure."""
    text = params.get("bbox")
    return [float(x) for x in str(text).split(",")] if text else None


def _live_usgs(params):
    from cartogen_ai.core.agent.tools import event_data_tools as ev
    return ev.fetch_usgs_earthquakes_network_phase(bbox_of(params), int(params.get("days", 30)), float(params.get("min_magnitude", 4.5)), 1000)


def _live_gdacs(params):
    from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz
    return hz.fetch_gdacs_disaster_alerts_network_phase(bbox_of(params), params.get("min_alert_level", "Green"), None, int(params.get("days", 60)))


def _live_eonet(params):
    from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz
    return hz.fetch_nasa_eonet_events_network_phase(bbox_of(params), None, int(params.get("days", 30)), "open")


def _live_ioda(params):
    from cartogen_ai.core.agent.tools import ioda_tools as io
    return io.fetch_internet_outage_events(params["country"], int(params.get("days", 30)), 25, 0.5)


LIVE = {"cod_ab": _live_cod_ab, "hot_export": _live_hot_export, "hapi": _live_hapi, "usgs": _live_usgs, "gdacs": _live_gdacs, "eonet": _live_eonet, "ioda": _live_ioda}


def payload_ok(payload):
    """A live answer counts as live when it is a dict without an error. A plain 'no data' from HAPI is a real answer and stays one. Pure."""
    return isinstance(payload, dict) and "error" not in payload and payload.get("status") != "PREVIEW_REQUIRED"


# ---- snapshots --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _trim_file(kind, data):
    obj = json.loads(data)
    if kind == "cod_ab":
        return json.dumps(trim_geojson(obj, BOUNDARY_KEEP, tol=0.004, dp=4), separators=(",", ":")).encode()
    return json.dumps(whitelist_facilities(obj), separators=(",", ":")).encode()


def write_cache(kind, params, payload, cache_dir=None):
    """Writes the snapshot of one live answer (refresh only). File answers are trimmed and gzipped next to a small JSON sidecar. Returns the sidecar path."""
    cache_dir = Path(cache_dir or CACHE_DIR)
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = cache_key(kind, params)
    body = {k: v for k, v in payload.items() if k != "local_path"}
    meta = {"kind": kind, "params": params, "fetched_at": now_iso(), "trimmed": kind in FILE_KINDS}
    if kind in FILE_KINDS:
        data = _trim_file(kind, Path(payload["local_path"]).read_bytes())
        (cache_dir / f"{key}.geojson.gz").write_bytes(gzip.compress(data, 9, mtime=0))
        meta["file"] = f"{key}.geojson.gz"
        meta["features"] = len(json.loads(data)["features"])
    sidecar = cache_dir / f"{key}.json"
    sidecar.write_text(json.dumps({"_cache": meta, "payload": body}, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return sidecar


def read_cache(kind, params, cache_dir=None):
    """The snapshot of one request as a payload (a file answer gets a fresh temp file as local_path), or None. Pure apart from reads."""
    cache_dir = Path(cache_dir or CACHE_DIR)
    sidecar = cache_dir / f"{cache_key(kind, params)}.json"
    if not sidecar.is_file():
        return None
    doc = json.loads(sidecar.read_text(encoding="utf-8"))
    payload, meta = dict(doc["payload"]), doc["_cache"]
    if meta.get("file"):
        fd, tmp = tempfile.mkstemp(suffix=".geojson")
        with os.fdopen(fd, "wb") as f:
            f.write(gzip.decompress((cache_dir / meta["file"]).read_bytes()))
        payload["local_path"] = tmp
    return {"payload": payload, "fetched_at": meta["fetched_at"], "meta": meta}


def acquire(kind, params, mode="live", cache_dir=None, live=None):
    """One data item: {"payload", "source": "live"|"cache"|"none", "fetched_at", "note", "key"}. `live` replaces the real fetcher (tests). Never raises on a network failure."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    key, why = cache_key(kind, params), ""
    if mode != "cache":
        try:
            payload = (live or LIVE[kind])(params)
            if payload_ok(payload):
                return {"payload": payload, "source": "live", "fetched_at": now_iso(), "note": "", "key": key}
            why = str(payload.get("error") if isinstance(payload, dict) else payload)[:300]
        except Exception as e:                                       # a service that is down raises in many ways; the snapshot is the answer to all of them
            why = f"{type(e).__name__}: {e}"[:300]
        if mode == "live-only":
            return {"payload": None, "source": "none", "fetched_at": "", "note": f"live fetch failed: {why}", "key": key}
    cached = read_cache(kind, params, cache_dir)
    if cached is None:
        return {"payload": None, "source": "none", "fetched_at": "", "note": (f"live fetch failed ({why}) and " if why else "") + "no snapshot is stored for this request", "key": key}
    return {"payload": cached["payload"], "source": "cache", "fetched_at": cached["fetched_at"], "key": key,
            "note": (f"live fetch failed ({why}); " if why else "snapshot only by request; ") + f"showing the snapshot taken {cached['fetched_at']}"}


def fingerprint(item):
    """sha256 and size of what an acquired item holds, for the provenance file. Pure apart from reading the temp file."""
    payload = item.get("payload") or {}
    path = payload.get("local_path")
    data = Path(path).read_bytes() if path and os.path.isfile(path) else json.dumps(payload, sort_keys=True, default=str).encode()
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


# ---- cards for the autopilot ---------------------------------------------------------------------------------------------------------------------------------------------------------

def card_rows(spec):
    """One smoke-package row per scenario for the autopilot (model-driven, real services, real chat). The program-run half is crisis_scenarios.py; these rows check what a person would see when they
    ask the same things in the chat, with the real tools fetching live. Pure."""
    rows = []
    for number, scenario in enumerate(spec["scenarios"], start=1):
        prompts = scenario.get("chat_prompts") or []
        if not prompts:
            continue
        rows.append({
            "id": f"L{number}-{slug(scenario['id'].split('-', 1)[1])}", "session": "G", "title": f"Live data from real services: {scenario['country']}", "issue": "S",
            "needs": "QGIS and the plugin with a working model key; internet access to the live services (HDX, OCHA HAPI, USGS, GDACS; IODA for Ukraine)",
            "starts_from": "A new empty project. Save it first (File > Save As into the row's results folder). Use a fresh chat.",
            "do": " ".join(f"({i}) send: {text}" for i, text in enumerate(prompts, start=1)) + " Wait for each reply to finish before the next. Confirm any download card with Apply.",
            "expect": scenario["card"]["expect"], "pass_if": scenario["card"]["pass_if"] + " A service that answers 'no data' or is down for the whole row is a Skip with the words 'service down', not a Fail; a wrong or invented figure is a Fail.",
            "evidence": "Screenshot of the map with the layers and of the last reply; the figures quoted in the reply with their sources.", "files": [], "covers": [],
            "story": scenario["story"]})
    return rows


# ---- refresh (command line) -------------------------------------------------------------------------------------------------------------------------------------------------------------

def data_requests(spec):
    """Every distinct (kind, params) the scenarios of a spec ask for AND may keep a snapshot of, in first-use order. Pure."""
    seen, out = set(), []
    for scenario in spec["scenarios"]:
        for item in scenario.get("data", []):
            key = cache_key(item["kind"], item["params"])
            if key not in seen and item.get("snapshot", True):          # snapshot=false: the licence does not allow keeping it in the repository
                seen.add(key)
                out.append((item["kind"], item["params"]))
    return out


def refresh(spec, cache_dir=None, only=None):
    problems = []
    for kind, params in data_requests(spec):
        if only and cache_key(kind, params) not in only:
            continue
        item = acquire(kind, params, "live-only", cache_dir)
        if item["source"] != "live":
            problems.append((cache_key(kind, params), item["note"]))
            continue
        path = write_cache(kind, params, item["payload"], cache_dir)
        print("snapshot", path.name, f"{path.stat().st_size} bytes")
    return problems


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["refresh", "list"])
    ap.add_argument("--plugin-src")
    ap.add_argument("--only", nargs="*", help="cache keys to refresh (default: all)")
    a = ap.parse_args()
    spec_doc = json.loads(SPEC_FILE.read_text(encoding="utf-8"))
    if a.command == "list":
        for k, p in data_requests(spec_doc):
            print(cache_key(k, p))
        sys.exit(0)
    if not ensure_plugin_on_path(a.plugin_src):
        sys.exit("cannot find the cartogen_ai package: pass --plugin-src <folder that holds it>")
    bad = refresh(spec_doc, only=set(a.only or []))
    for key, note in bad:
        print("FAILED", key, note)
    sys.exit(1 if bad else 0)
