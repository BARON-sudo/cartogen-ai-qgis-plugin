"""load_hdx_resource: put one file of a Humanitarian Data Exchange (HDX) dataset on the map, with its source, licence and date kept on the result.

search_hdx_datasets finds and ranks datasets; this is the step after it. The model names the dataset (the `name` from the search) and, if it wants one, a resource. The plugin asks HDX's own API
for the dataset, chooses the file, downloads it and loads it through the loader every other file goes through (add_layer_from_path), so geometry, encoding and sublayer handling are not duplicated.

What it will and will not do, and why:
  * The file URL is NEVER taken from the model. It is read from HDX's record of the dataset, and only a file HDX itself hosts (host data.humdata.org) is fetched. A resource that is only a link to
    another organisation's site is refused with the link, so the person can open it or load it on purpose. The earlier web prototype (deleted 2026-08-27) applied the same HDX-host rule.
  * A dataset HDX marks as available on request only is refused; an archived one is flagged. Nothing is guessed about either.
  * Files above the person's size setting wait for their Apply card (the model cannot send the confirmation); the download is size-capped and every redirect hop is re-checked (vector_tools).
  * Formats it opens: GeoJSON, GeoPackage, shapefile (zipped), KML/KMZ, CSV, XLSX and GeoTIFF. Anything else is listed, not fetched.
  * The licence is whatever HDX lists for the dataset, passed on as read (open, none stated, not open: dataset_ranking.licence_part); the plugin does not check the licence text or the data.
Honest status: tested against a local stand-in for HDX and against the real API's response shape; the load into QGIS runs in the live job, not yet in a person's QGIS."""
import contextlib
import json
import os
import re
from datetime import date
from urllib.parse import urlparse

from .. import dataset_ranking
from . import hdx_layer_record
from . import humanitarian_tools as ht
from .registry import register_tool
from .vector_tools import _prefetch_url_to_temp, add_layer_from_path

HDX_API = "https://data.humdata.org/api/3/action/package_show?id="
HDX_SEARCH_API = "https://data.humdata.org/api/3/action/package_search"
# HDX's own marker for the official OCHA Common Operational Datasets is the dataset field `cod_level`; on 2026-12-04 it held exactly two values (cod-ab 165, cod-ps 149).
COD_LEVELS = {"cod-ab": ("administrative boundaries", "fetch_hdx_admin_boundaries"), "cod-ps": ("population statistics", "load_hdx_resource")}
_ISO3 = re.compile(r"^[A-Za-z]{3}$")
HDX_FILE_HOST = "data.humdata.org"
# HOT's OpenStreetMap exports (health facilities, roads...) are listed on HDX but stored on HOT's own S3 bucket, so their address is not on data.humdata.org. Without this the chat refused them
# ("link to another website"), found in the L1-L6 crisis scenarios 2026-12-18. Exactly this one host, https only; it is the same host tools/crisis_data.py HOT_HOSTS already trusts for the runner.
# The address still comes only from HDX's own record of the dataset, never from the model or the person.
HOT_EXPORT_HOST = "production-raw-data-api.s3.amazonaws.com"
OSM_ATTRIBUTION = "Contains data from OpenStreetMap contributors, licensed under the Open Database License (ODbL) 1.0; exported by the Humanitarian OpenStreetMap Team (HOT)"
_DATASET_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,100}$")
# preference when the model names no resource: the format QGIS reads most faithfully first. Our own order, not a standard.
FORMAT_RANK = {"geojson": 6, "geopackage": 5, "gpkg": 5, "geotiff": 4, "shp": 4, "zipped shapefile": 4, "zipped shp": 4, "shapefile": 4,
               "kml": 2, "kmz": 2, "zip": 2, "csv": 1, "xlsx": 1}
_EXT_FORMAT = {".geojson": "geojson", ".json": "geojson", ".gpkg": "geopackage", ".tif": "geotiff", ".tiff": "geotiff", ".shp": "shp", ".kml": "kml", ".kmz": "kmz",
               ".zip": "zip", ".csv": "csv", ".xlsx": "xlsx"}


def resource_format(resource):
    """The lower-case format of one HDX resource record, from its format field or, failing that, the file extension. '' when unknown. Pure."""
    fmt = str((resource or {}).get("format") or "").strip().lower()
    if fmt:
        return fmt
    path = urlparse(str((resource or {}).get("url") or "")).path.lower()
    return _EXT_FORMAT.get(os.path.splitext(path)[1], "")


def _host_of(resource):
    """The lower-case host of an https resource URL, '' for anything else (other scheme, bad URL, a port or login in the address). Pure."""
    try:
        parsed = urlparse(str((resource or {}).get("url") or ""))
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
            return ""
        return (parsed.hostname or "").lower()
    except ValueError:
        return ""


def hot_export(resource):
    """True when the file is a HOT OpenStreetMap export on HOT's trusted S3 host (OSM data, ODbL). Pure."""
    return _host_of(resource) == HOT_EXPORT_HOST


def hdx_hosted(resource):
    """True when the file is on a host this tool may fetch from: HDX itself (data.humdata.org) or HOT's export host. False for a link to any other site. Pure."""
    return _host_of(resource) in (HDX_FILE_HOST, HOT_EXPORT_HOST)


# A boundaries dataset lists its point companion (OCHA's COD-AB: "yem_adminpoints.geojson", one point per admin place) beside the polygon files. Haiku run 2026-12-20, C30: 'GeoJSON boundaries for Yemen'
# loaded those 358 points as "Yemen Administrative Boundaries" because GeoJSON ranks first and HDX listed the points file first. A file whose name says it holds points goes after every other file of the
# dataset; it is still chosen when it is the only one, or when the model names it (`wanted`).
_POINT_FILE = re.compile(r"point|[_\-.]pts?[_\-.]|[_\-.]poi[_\-.]")


def _is_point_file(resource):
    name = str((resource or {}).get("name") or "").lower()
    base = os.path.basename(urlparse(str((resource or {}).get("url") or "")).path).lower()
    return bool(_POINT_FILE.search(name) or _POINT_FILE.search(base))


def loadable_resources(resources):
    """The resources this tool can open, best first, as small plain records. Ties keep HDX's own order. Pure."""
    rows = []
    for position, r in enumerate(resources or []):
        if not isinstance(r, dict) or r.get("url") in (None, ""):
            continue
        fmt = resource_format(r)
        if fmt not in FORMAT_RANK:
            continue
        rows.append((_is_point_file(r), -FORMAT_RANK[fmt], position, {"id": r.get("id"), "name": r.get("name"), "format": fmt.upper() if fmt else "", "size_bytes": r.get("size"),
                                                    "last_modified": r.get("last_modified"), "hdx_hosted": hdx_hosted(r), "osm_export": hot_export(r), "url": r.get("url")}))
    return [row[3] for row in sorted(rows, key=lambda t: (t[0], t[1], t[2]))]


def choose_resource(resources, wanted=None):
    """(chosen record, the other loadable records, error text). `wanted` matches a resource id, exactly or as part of its name (case-blind); with no `wanted` the best format is chosen. Pure."""
    options = loadable_resources(resources)
    if not options:
        listed = sorted({resource_format(r) or "unknown" for r in resources or [] if isinstance(r, dict)})
        return None, [], ("This dataset has no file this tool can open (it opens GeoJSON, GeoPackage, zipped shapefile, KML/KMZ, CSV, XLSX and GeoTIFF). "
                          f"Its files are: {', '.join(listed) or 'none listed'}.")
    if wanted:
        w = str(wanted).strip().lower()
        hits = [o for o in options if str(o["id"] or "").lower() == w] or [o for o in options if w in str(o["name"] or "").lower()]
        if not hits:
            return None, options, f"No openable resource matches '{wanted}'. Choose one of: {', '.join(str(o['name']) for o in options)}."
        if len(hits) > 1 and not any(str(o["id"] or "").lower() == w for o in hits):
            return None, options, f"'{wanted}' matches {len(hits)} resources ({', '.join(str(o['name']) for o in hits)}); name one more exactly or pass its id."
        chosen = hits[0]
    else:
        chosen = options[0]
    return chosen, [o for o in options if o is not chosen], None


dataset_facts = hdx_layer_record.dataset_facts


# Datasets that record individual security incidents (rc21 PC run, row C34 step 4, 2026-12-18: 'show me where individual attacks on aid workers happened in Sudan as points' loaded and plotted them at once,
# where the handling rules in find_hdx_security_datasets say to prefer counts per area and period and to plot single incidents only if the person wants and the source allows it). The words are the
# publishers' and datasets' own names, so a match is a statement about what the dataset IS, never about any one record in it.
_INCIDENT_WORDS = ("aid worker", "aid-worker", "awsd", "attacks on health", "attack on health", "attacks on aid", "security incident", "insecurity insight", "attacks on education",
                   "violence against health")


def is_incident_dataset(package):
    """True when HDX's record says the dataset holds individual security incidents (attacks on aid workers or health care, reported security incidents). Pure."""
    package = package if isinstance(package, dict) else {}
    text = " ".join(str(x or "") for x in (package.get("title"), package.get("name"), (package.get("organization") or {}).get("title"), (package.get("organization") or {}).get("name"))).lower()
    return any(word in text for word in _INCIDENT_WORDS)


def incident_data_card(facts, chosen, args):
    """The Apply card shown before an incident-level security dataset is loaded. Pure apart from building the card. Only the person's Apply loads the file."""
    from .attribute_edit_tools import preview
    size = chosen.get("size_bytes")
    size_text = f" The file is about {size / 1e6:,.1f} MB." if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0 else ""
    why = (f"'{facts.get('title') or facts.get('name')}' ({facts.get('organization') or 'publisher not stated'}) records individual security incidents as they were reported. It is a floor, not a complete count, "
           "and it says nothing about who was responsible. Counts per area and period are the safer view; single incidents plotted as points can put people at risk and the source's terms may not allow it. "
           f"Licence as HDX lists it: {facts.get('licence') or 'not stated'}.{size_text} Load the file so you can count or, if you choose, map it?")
    card = preview("load_hdx_resource", dict(args), why, "# load_hdx_resource: incident-level security data; nothing is loaded until you confirm")
    card["is_destructive"] = False
    card["requires_user_decision"] = True
    return card


def files_hosted_elsewhere(package):
    """The answer to "does this dataset have a file hosted somewhere other than HDX?" without loading anything. Pure.

    rc23 four-row rerun, C30 step 5 (2026-12-22): asked to "load a file from cod-ab-yem that is not hosted by HDX", the model called load_hdx_resource with only
    the dataset name to see what it held; with no resource named the tool loads the best HDX-hosted file, so an unwanted yem_admin_boundaries.geojson layer
    was added before the reply said that no such file exists. A file outside HDX is never downloaded by this tool anyway; this lists them, or says none."""
    facts = dataset_facts(package)
    elsewhere, hosted = [], []
    for r in package.get("resources") or []:
        if not isinstance(r, dict) or not r.get("url"):
            continue
        entry = {"name": r.get("name"), "format": (resource_format(r) or "").upper()}
        if hdx_hosted(r):
            hosted.append(entry)
        else:
            elsewhere.append({**entry, "link": r.get("url")})
    if not elsewhere:
        message = (f"Every file of '{facts.get('title') or facts.get('name')}' is hosted by HDX itself ({len(hosted)} file(s)); none is hosted elsewhere, so there is "
                   "nothing to load for this request. Nothing was loaded.")
    else:
        message = (f"{len(elsewhere)} file(s) of this dataset are links to other websites. They were not downloaded: give the person the links, and load one only "
                   "if they choose to, with add_layer_from_path. Nothing was loaded.")
    return {"success": True, "nothing_loaded": True, "dataset": facts, "hosted_elsewhere": elsewhere, "hosted_by_hdx": hosted, "message": message}


def load_hdx_resource_network_phase(dataset, resource=None, allow_large_download=False, elsewhere_only=False):
    """Background-thread phase: asks HDX for the dataset, chooses and checks the file, downloads it to a temp file. No QGIS object is touched.
    With `elsewhere_only`, nothing is downloaded: the answer lists the files hosted outside HDX (as links), or says there are none."""
    name = str(dataset or "").strip().lower()
    if not _DATASET_NAME.match(name):
        return {"error": "dataset must be the HDX dataset name, the 'name' field from search_hdx_datasets (for example 'cod-ab-yem'), not a title or a link."}
    show_url = HDX_API + name
    try:
        req = ht._net_build_request(show_url, headers={"User-Agent": "QGIS-AI-Assistant"})
        with ht._qgis_urlopen(req, timeout=20) as response:
            data = json.loads(ht._read_capped(response).decode())
    except Exception as e:
        code = getattr(e, "code", None)
        if code == 404:
            return {"error": f"No dataset named '{name}' on HDX. Use search_hdx_datasets to find the exact name."}
        return {"error": "HDX lookup failed: " + ht._net.describe_download_failure(e, show_url)}
    package = data.get("result") if isinstance(data, dict) else None
    if not isinstance(package, dict) or data.get("success") is False:
        return {"error": "HDX returned an unexpected answer for that dataset, so nothing was loaded."}
    if package.get("is_requestdata_type"):
        return {"error": f"'{name}' is on HDX by request only: the owner must approve access, so there is no file to download. Open https://data.humdata.org/dataset/{name} to request it."}
    if elsewhere_only:
        return files_hosted_elsewhere(package)
    chosen, others, problem = choose_resource(package.get("resources"), resource)
    if problem:
        return {"error": problem, "dataset": dataset_facts(package), "other_resources": [_public(o) for o in others]}
    if not chosen["hdx_hosted"]:
        return {"error": (f"The resource '{chosen['name']}' is a link to another website, not a file hosted by HDX, so it was not downloaded: {chosen['url']}. "
                          "Open it yourself, or load it deliberately with add_layer_from_path if you trust that site."),
                "dataset": dataset_facts(package), "other_resources": [_public(o) for o in others]}
    if not allow_large_download and is_incident_dataset(package):
        # `allow_large_download` is the person's Apply (the schema has no such flag for the model), so a call that arrives with it set has been confirmed on this card.
        return incident_data_card(dataset_facts(package), chosen, {"dataset": name, "resource": chosen["id"] or chosen["name"]})
    url = chosen["url"]
    unsafe = ht._is_safe_url(url)
    if unsafe:
        return {"error": f"Refusing to fetch the HDX file: {unsafe}"}
    label, args = f"The HDX file '{chosen['name']}'", {"dataset": name, "resource": chosen["id"] or chosen["name"]}
    # HDX refuses the HEAD request the generic size check uses (checked live 2026-12-04: the probe fails and the file would pass unchecked), so the size HDX itself lists
    # for the resource is used when it gives one; the generic Content-Length probe is the fallback.
    listed = chosen.get("size_bytes")
    if isinstance(listed, (int, float)) and not isinstance(listed, bool) and listed > 0:
        too_big = ht.large_download_gate(label, int(listed), ht._ask_threshold_bytes(), allow_large_download, "load_hdx_resource", args)
    else:
        too_big = ht.check_download_size(label, [url], allow_large_download, "load_hdx_resource", args)
    if too_big:
        return too_big
    try:
        local_path, _is_temp = _prefetch_url_to_temp(url)
    except Exception as e:
        return {"error": _scrub_file_address(f"The HDX file '{chosen['name']}' could not be downloaded: {ht._net.describe_download_failure(e, url)}", url)}
    return {"success": True, "local_path": local_path, "resource": _public(chosen), "other_resources": [_public(o) for o in others], "dataset": dataset_facts(package),
            "source_url": url}


def _public(option):
    """A resource record without its URL, for the reply: the model is never handed a file URL to pass on. Pure."""
    return {k: v for k, v in option.items() if k != "url"}


def _hosted_label(dataset, url):
    """What add_layer_from_path is given as the 'original source' of an HDX file instead of its address: 'hdx://<dataset>/<file name>'. The loader reads the file extension from it to choose
    vector, raster or table, so the file name stays; the host, path and any signed query do not. Pure."""
    return f"hdx://{dataset}/{os.path.basename(urlparse(str(url)).path) or 'file'}"


def _scrub_file_address(value, url):
    """`value` (a result, error text, list or dict) with the HDX file address, with or without its query, replaced by 'the HDX file'. Pure.

    rc21 PC run, row C30 (2026-12-18): the reply and an error message showed the full HDX file address, which the card forbids (the address can carry a signed token, and the model is meant to pass on
    a dataset name, never an address). The loader's own errors ('Invalid layer: <source>') were the way it got into the reply, so the result is cleaned after the fact as well as fed a label."""
    if not url:
        return value
    bare = str(url).split("?")[0]
    if isinstance(value, str):
        return value.replace(str(url), "the HDX file").replace(bare, "the HDX file")
    if isinstance(value, dict):
        return {k: _scrub_file_address(v, url) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_file_address(v, url) for v in value]
    return value


_write_layer_metadata = hdx_layer_record.write_layer_metadata


def add_hdx_resource_layer_main_thread_phase(fetch_result, layer_name=None, file_in_archive=None):
    """Main-thread phase: loads the downloaded file through add_layer_from_path (local disk only) and adds the dataset's source facts to its result."""
    if not isinstance(fetch_result, dict) or "error" in fetch_result or fetch_result.get("status") == "PREVIEW_REQUIRED" or fetch_result.get("nothing_loaded"):
        return fetch_result
    local_path = fetch_result.get("local_path")
    if not local_path:
        return {"error": "The HDX file was not downloaded, so no layer was added."}
    facts = fetch_result["dataset"]
    resource = fetch_result["resource"]
    label = layer_name or (str(resource.get("name") or facts.get("name") or "hdx_resource").rsplit(".", 1)[0])
    source_url = fetch_result.get("source_url")
    # BUG-2026-12-24-1 and R01 (1.20.1): the two-phase caller deletes local_path after this phase, so the layer must read a file of its own. A source label
    # marks the file as a download, and add_layer_from_path then keeps a copy of it (a zip unpacked, or the zip itself) before making the layer and fails if it
    # cannot. Without a source URL the temporary path itself is the label, so the extension still comes from the file (it used to get no copy at all for a zip).
    source_label = _hosted_label(facts.get("name") or "hdx", source_url) if source_url else str(local_path)
    result = add_layer_from_path(local_path, label, source_label, file_in_archive or None)
    result = _scrub_file_address(result, source_url)
    if not isinstance(result, dict) or "error" in result:
        return result
    note = facts.get("licence_reading")
    result.update({"success": True, "dataset": facts, "resource": resource, "other_resources": fetch_result.get("other_resources"),
                   "licence_note": note, "source_record_override": {"name": f"HDX dataset: {facts.get('title')}" + (f" ({facts['organization']})" if facts.get("organization") else ""),
                                                                    "url": facts.get("page_url") or "https://data.humdata.org",
                                                                    "licence": facts.get("licence") or "not stated on HDX",
                                                                    "attribution": (f"{facts.get('organization') or 'The data owner'}, through the Humanitarian Data Exchange"
                                                                                    + (f". {OSM_ATTRIBUTION}" if resource.get("osm_export") else ""))}})
    if resource.get("osm_export"):
        result["osm_attribution"] = OSM_ATTRIBUTION
    if facts.get("archived"):
        result["archived_note"] = "HDX lists this dataset as archived: it may be out of date."
    if result.get("layer_name"):
        result["licence_recorded_on_layer"] = _write_layer_metadata(result["layer_name"], facts, resource, date.today().isoformat())
    return result


@register_tool(
    "load_hdx_resource",
    "Load one file of a Humanitarian Data Exchange (HDX) dataset onto the map. Use it after search_hdx_datasets: pass the dataset's `name` and, if you want a particular file, its resource id or part of its name "
    "(otherwise the best openable format is chosen, GeoJSON first). Opens GeoJSON, GeoPackage, zipped shapefile, KML/KMZ, CSV, XLSX and GeoTIFF files that HDX itself hosts, and the OpenStreetMap exports HOT (Humanitarian OpenStreetMap Team) lists on HDX, which are ODbL-licensed and carry the OpenStreetMap attribution; a link to any other website is refused, a dataset "
    "available only on request is refused, and a large file waits for the person's Apply. The reply carries the dataset's publisher, licence as HDX lists it, dates, caveats and the other files of the dataset, and the layer "
    "keeps its source for reports. For national admin boundaries with P-codes use fetch_hdx_admin_boundaries instead.",
    {
        "type": "object",
        "properties": {
            "dataset": {"type": "string", "description": "The HDX dataset name (the 'name' field from search_hdx_datasets), e.g. 'cod-ab-yem'."},
            "resource": {"type": "string", "description": "Optional: a resource id, or part of a resource name, from the search result. Omit to take the best openable format."},
            "layer_name": {"type": "string", "description": "Optional name for the new layer."},
            "file_in_archive": {"type": "string", "description": "Optional: when the file is a zip of several data files (the reply's sublayer_note lists them), the one to open, e.g. 'yem_admin2' for the "
                                                                "admin 2 boundaries of a COD-AB archive. Omit to open the default (admin 1 polygons for a COD-AB archive)."},
            "elsewhere_only": {"type": "boolean", "description": "Set true when the person asks for a file of the dataset that is NOT hosted by HDX (or asks whether there is one): nothing is "
                                                                 "loaded; the answer lists such files as links, or says there are none. Never load a file just to see what a dataset holds."},
        },
        "required": ["dataset"],
    },
    keywords=["load hdx", "hdx resource", "hdx dataset file", "download from hdx", "open the hdx file", "add the hdx data", "load the dataset from hdx", "humanitarian data exchange file"],
)
def load_hdx_resource(dataset: str, resource: str | None = None, layer_name: str | None = None, confirmed: bool = False, elsewhere_only: bool = False,
                      file_in_archive: str | None = None):
    """Both phases inline for direct callers; the agent's two-phase dispatch calls the phase functions separately to keep the download off the GUI thread."""
    fetched = load_hdx_resource_network_phase(dataset, resource, confirmed, bool(elsewhere_only))
    try:
        return add_hdx_resource_layer_main_thread_phase(fetched, layer_name, file_in_archive)
    finally:
        local_path = fetched.get("local_path") if isinstance(fetched, dict) else None
        if local_path:
            with contextlib.suppress(OSError):
                os.remove(local_path)


def summarize_official(iso3, packages, today=None):
    """What official (OCHA COD) data HDX lists for one country, what is missing, and what to use instead. Pure over the CKAN `results` list.

    A dataset counts as official only when HDX itself marks it with a cod_level; nothing here judges the data. A `*-global` dataset is flagged because it covers many countries and may not
    include this one (cod-ps-global is listed under Sudan, Syria, Afghanistan and South Sudan but not under Yemen or Jordan on 2026-12-04)."""
    found, seen = [], set()
    for item in packages or []:
        if not isinstance(item, dict):
            continue
        level = str(item.get("cod_level") or "").strip().lower()
        if level not in COD_LEVELS or item.get("name") in seen:
            continue
        seen.add(item.get("name"))
        facts = dataset_facts(item)
        changed = dataset_ranking.parse_date(item.get("last_modified"))          # the DATA's change date, not metadata_modified (an edit of the record)
        months = dataset_ranking.months_between(changed, today or date.today()) if changed else None
        kind, tool = COD_LEVELS[level]
        formats = sorted({resource_format(r).upper() for r in item.get("resources") or [] if isinstance(r, dict) and resource_format(r) in FORMAT_RANK})
        found.append({"name": item.get("name"), "level": level, "kind": kind, "title": facts["title"], "licence": facts["licence"], "licence_reading": facts["licence_reading"],
                      "last_modified": facts["last_modified"], "dataset_date": facts["dataset_date"], "months_since_data_change": months,
                      "formats": formats, "covers_many_countries": str(item.get("name") or "").endswith("-global"), "use": f"{tool}('{iso3}')" if tool == "fetch_hdx_admin_boundaries" else f"{tool}(dataset='{item.get('name')}')"})
    found.sort(key=lambda f: (f["level"], f["covers_many_countries"], str(f["name"])))
    have = {f["level"] for f in found if not f["covers_many_countries"]}
    missing = []
    if "cod-ab" not in have:
        missing.append({"level": "cod-ab", "kind": "administrative boundaries", "instead": "fetch_geoboundaries (broad coverage, but no P-codes), or a boundary file the person already has with add_layer_from_path"})
    if "cod-ps" not in have:
        missing.append({"level": "cod-ps", "kind": "population statistics", "instead": "fetch_worldpop_population, an ESTIMATE from a gridded model, never to be called official; or ask the person for the national statistics"})
    return {"iso3": iso3.upper(), "official": found, "missing": missing}


@register_tool(
    "find_hdx_official_datasets",
    "List the official OCHA Common Operational Datasets (COD) that HDX has for a country: administrative boundaries (cod-ab, with P-codes) and population statistics (cod-ps), each with its licence as HDX "
    "lists it, how recently it changed, its file formats and the tool to load it. Also says which official dataset is MISSING for that country and what to use instead (coverage is uneven: for example HDX "
    "has no COD boundaries for Jordan). Use it before downloading boundaries or population figures for a country so the answer rests on an official source or says plainly that none exists. Read-only.",
    {"type": "object", "properties": {"iso3": {"type": "string", "description": "3-letter ISO country code, e.g. 'YEM'."}}, "required": ["iso3"]},
    keywords=["official dataset", "official data", "cod dataset", "common operational dataset", "ocha cod", "official boundaries", "official population", "cod-ab", "cod-ps", "what data does hdx have",
              "is there official data"],
)
def find_hdx_official_datasets(iso3: str):
    code = str(iso3 or "").strip()
    if not _ISO3.match(code):
        return {"error": "iso3 must be a 3-letter ISO country code, for example 'YEM'."}
    code = code.lower()
    cache_key = ("hdx_official", code)
    cached = ht._LOOKUP_CACHE.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}
    url = f"{HDX_SEARCH_API}?q=cod_level:*&fq=groups:{code}&rows=20"
    try:
        req = ht._net_build_request(url, headers={"User-Agent": "QGIS-AI-Assistant"})
        with ht._qgis_urlopen(req, timeout=15) as response:
            data = json.loads(ht._read_capped(response).decode())
    except Exception as e:
        return {"error": "HDX lookup failed: " + ht._net.describe_download_failure(e, url)}
    results = (data.get("result") or {}).get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return {"error": "HDX returned an unexpected answer, so nothing is known about this country's official datasets."}
    out = summarize_official(code, results)
    out.update({"success": True, "note": "Official means HDX marks the dataset as an OCHA Common Operational Dataset (cod_level); the files were not opened and the licence was not checked beyond what HDX lists. "
                                         "If HDX has no group for this country code the list is empty: that is not proof that no official data exists elsewhere."})
    ht._LOOKUP_CACHE.set(cache_key, out)
    return out
