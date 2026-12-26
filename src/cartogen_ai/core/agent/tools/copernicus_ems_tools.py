"""Copernicus Emergency Management Service (EMS) rapid mapping: observed flood and damage extents for real events, as independent ground truth and as a situation picture. No key.

Why (2026-12-05 source inspection, accepted the same day): the flood work of this month had no independent extent to check a modelled footprint against, and a humanitarian map of a flood or an earthquake
is far stronger on an analysed extent than on a model. EMS publishes, for each activation, delineations and grading products made from satellite images by analysts, with the image dates and
statistics (flooded hectares, affected roads in km), as shapefiles and rasters with official styles.

  find_copernicus_ems_activations  the activations (EMSR code, event, category, dates, countries, products), newest first, filtered by country, category and date.
  load_copernicus_ems_activation   one activation's area(s) of interest, the chosen product's vector layers and depth rasters in the project (with the official style where the product carries it), and
                                   the product statistics, image dates and the attribution in the reply.

What it will not do: it never takes a file address from the model (the address is read from the service's own record and must be https on the EMS host), it honours an activation's own `sensitive` flag
by returning no data for it, and it never calls an extent complete: a delineation shows what the analysts could see on the image dates (cloud, shadow and 'not analysed' areas are part of the product).
Honest status: the list, detail and product-file shapes were read live on 2026-12-05 (activation EMSR936, a 5 MB product zip reached through a redirect to Copernicus's S3 bucket); parsing and selection
are tested offline on those shapes; the layer build runs in the live job."""
import contextlib
import os
import re
import zipfile
from datetime import date
from urllib.parse import urlparse

from ...models.confidence import set_layer_confidence
from ...net import build_request as _net_build_request
from ...net import read_capped as _read_capped
from . import _kept_downloads as kd
from ._urllib_retry import urlopen_with_retry
from .registry import register_tool

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsRasterLayer, QgsVectorLayer
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

EMS_API = "https://rapidmapping.emergency.copernicus.eu/backend/dashboard-api/"
EMS_HOST = "rapidmapping.emergency.copernicus.eu"
PAGE = 100
MAX_PAGES = 5
MAX_ZIPS = 2
MAX_LAYERS = 14
_CODE = re.compile(r"^EMS[RN]\d{2,5}$")
PRODUCT_PREFERENCE = ("DEL", "GRA", "FEP", "REF", "VAP")
PRODUCT_NAMES = {"DEL": "delineation (extent of the event)", "GRA": "grading (damage per feature)", "FEP": "first estimate product (a quick extent)", "REF": "reference map", "VAP": "value-added product"}
LICENCE = "Copernicus EMS products: free, full and open access; confirm the current terms on emergency.copernicus.eu before redistributing"
CAVEAT = ("A delineation shows what analysts could see on the image dates named in the reply: clouds, shadows and the areas listed as 'not analysed' are not covered, and 'modelled' layers are model "
          "output, not observation. An extent is not a count of people or damage unless the product's statistics say so.")


class EmsError(Exception):
    pass


class EmsNotFoundError(EmsError):
    """The service answered 404: the activation (or page) does not exist."""


def _get_json(url, timeout=60):
    import json
    from urllib.error import HTTPError
    try:
        with urlopen_with_retry(_net_build_request(url, headers={"User-Agent": "QGIS-AI-Assistant", "Accept": "application/json"}), timeout=timeout) as response:
            return json.loads(_read_capped(response, 16 * 1024 * 1024).decode("utf-8"))
    except HTTPError as e:
        if e.code == 404:
            raise EmsNotFoundError("The Copernicus EMS service has no such page (HTTP 404).") from e
        raise EmsError(f"The Copernicus EMS service answered HTTP {e.code}.") from e
    except (OSError, ValueError) as e:
        raise EmsError(f"The Copernicus EMS service could not be reached or answered something unreadable ({type(e).__name__}).") from e


def parse_point(wkt):
    """(lon, lat) from 'POINT (x y)', else None. Pure."""
    m = re.match(r"^\s*POINT\s*\(\s*(-?[\d.]+)\s+(-?[\d.]+)\s*\)", str(wkt or ""))
    return (float(m.group(1)), float(m.group(2))) if m else None


def filter_activations(rows, country=None, category=None, since=None):
    """The activation records matching a country name (part of it, any listed country), a category (part of it) and an event date on or after `since` ('YYYY-MM-DD'), newest event first. Pure."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or not r.get("code"):
            continue
        if country and not any(str(country).lower() in str(c).lower() for c in r.get("countries") or []):
            continue
        if category and str(category).lower() not in str(r.get("category") or "").lower():
            continue
        if since and str(r.get("eventTime") or "")[:10] < str(since)[:10]:
            continue
        out.append(r)
    out.sort(key=lambda r: str(r.get("eventTime") or ""), reverse=True)
    return out


def brief(record):
    """One activation as the finder reports it. Pure."""
    point = parse_point(record.get("centroid"))
    code = record["code"]
    return {"code": code, "name": record.get("name"), "category": record.get("category"), "countries": record.get("countries"), "event_time": record.get("eventTime"),
            "activation_time": record.get("activationTime"), "closed": record.get("closed"), "products": record.get("n_products"), "areas_of_interest": record.get("n_aois"),
            "lon": point[0] if point else None, "lat": point[1] if point else None, "page": f"https://rapidmapping.emergency.copernicus.eu/{code}/", "load_with": f"load_copernicus_ems_activation(code='{code}')"}


def find_activations_with(fetch, country=None, category=None, since=None, limit=10):
    """The finder with the HTTP call injected. Pure given `fetch`."""
    if since and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(since)):
        return {"error": "since must look like 2026-03-31."}
    try:
        limit = min(max(int(limit), 1), 50)
    except (TypeError, ValueError):
        return {"error": "limit must be a number."}
    rows, total = [], None
    try:
        for page in range(MAX_PAGES):
            data = fetch(f"{EMS_API}public-activations-info/?limit={PAGE}&offset={page * PAGE}")
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise EmsError("The Copernicus EMS service answered in a shape this tool does not know (no list of results); the tool needs updating.")
            rows.extend(data["results"])
            total = data.get("count")
            if not data.get("next"):
                break
    except EmsError as e:
        return {"error": str(e)}
    matched = filter_activations(rows, country, category, since)
    if not matched:
        return {"success": True, "no_data": True, "message": "No Copernicus EMS activation matches"
                + "".join(f" {k} '{v}'" for k, v in (("country", country), ("category", category), ("since", since)) if v)
                + f" among the {len(rows)} newest activations read. Say so; the service maps only events someone asked it to map."}
    truncated = isinstance(total, int) and len(rows) < total
    return {"success": True, "activations": [brief(r) for r in matched[:limit]], "matched": len(matched), "read": len(rows), "total_in_service": total,
            **({"truncation_warning": f"Only the newest {len(rows)} of {total} activations were read, so older ones that match are not listed; say so."} if truncated else {}),
            "note": "Only events that were activated are mapped; a flood or an earthquake with no activation has no EMS product. Use load_copernicus_ems_activation with a code to put one on the map."}


def find_copernicus_ems_activations_network(country=None, category=None, since=None, limit=10):
    return find_activations_with(_get_json, country, category, since, limit)


@register_tool(
    "find_copernicus_ems_activations",
    "List Copernicus Emergency Management Service rapid-mapping activations (real floods, earthquakes, fires, landslides and other events mapped from satellite images), newest first, filtered by country "
    "name, category (Flood, Wildfire, Earthquake, Mass movement ...) and the earliest event date. Each has its EMSR code, dates, countries, how many products it has and the call that loads it. Free, no "
    "key. Only events that were activated are mapped: no result means no EMS product, not that nothing happened. Read-only.",
    {"type": "object", "properties": {"country": {"type": "string", "description": "Country name or part of it, e.g. 'Ecuador'."}, "category": {"type": "string", "description": "e.g. 'Flood'."},
                                      "since": {"type": "string", "description": "Earliest event date 'YYYY-MM-DD'."}, "limit": {"type": "integer", "description": "How many to list (default 10, at most 50)."}}, "required": []},
    keywords=["copernicus ems", "emergency mapping", "rapid mapping", "emsr", "activation", "flood extent", "observed flood", "satellite flood map", "damage assessment extent", "emergency management service"],
)
def find_copernicus_ems_activations(country: str | None = None, category: str | None = None, since: str | None = None, limit: int = 10):
    return find_copernicus_ems_activations_network(country, category, since, limit)


# ---------------------------------------------------------------------------------------------------------------------------------------------
# loading one activation
# ---------------------------------------------------------------------------------------------------------------------------------------------
def choose_products(detail, product_type=None, max_products=MAX_ZIPS):
    """The products to download, as plain records, newest delivery first within the preferred types. Only products with a download address on the EMS host, a delivered ('F') version and a type the person
    asked for (or the preferred ones: delineation, grading, first estimate ...). Pure."""
    found = []
    for aoi in detail.get("aois") or []:
        for p in aoi.get("products") or []:
            url = str(p.get("downloadPath") or "")
            parsed = urlparse(url)
            if parsed.scheme != "https" or (parsed.hostname or "").lower() != EMS_HOST:
                continue
            if (p.get("version") or {}).get("statusCode") not in (None, "F"):
                continue
            ptype = str(p.get("type") or "")
            if product_type and ptype.upper() != str(product_type).upper():
                continue
            if not product_type and ptype not in PRODUCT_PREFERENCE:
                continue
            found.append({"type": ptype, "aoi": p.get("aoiName") or aoi.get("name"), "aoi_number": p.get("aoiNumber") or aoi.get("number"), "monitoring": bool(p.get("monitoring")),
                          "monitoring_number": p.get("monitoringNumber") or 0, "version": (p.get("version") or {}).get("number"), "delivered": str((p.get("version") or {}).get("deliveryTime") or "")[:19],
                          "url": url, "stats": p.get("stats") or {}, "images": [{"sensor": i.get("sensorName"), "type": i.get("sensorType"), "acquired": i.get("acquisitionTime")} for i in p.get("images") or []],
                          "layers": [(layer.get("name") or "").rsplit("/", 1)[-1] for layer in p.get("layers") or []]})
    found.sort(key=lambda p: p["delivered"], reverse=True)                                                           # newest delivery first ...
    found.sort(key=lambda p: PRODUCT_PREFERENCE.index(p["type"]) if p["type"] in PRODUCT_PREFERENCE else 99)       # ... within the preferred order of types (a stable sort keeps it)
    return found[:max_products]


def compact_stats(stats):
    """{'Flooded area': {'None': '3437 ha'}, 'Transportation': {'Local Road': '2.1 km of 80 km affected'}} from a product's statistics. Pure."""
    out = {}
    for group, items in (stats or {}).items():
        if not isinstance(items, dict):
            continue
        for name, v in items.items():
            if not isinstance(v, dict):
                continue
            unit = str(v.get("unit") or "").strip()
            total, affected = v.get("total"), v.get("affected")
            text = []
            if isinstance(affected, (int, float)):
                text.append(f"{affected:g} {unit} affected".strip())
            if isinstance(total, (int, float)):
                text.append(f"{total:g} {unit} in the area".strip() if text else f"{total:g} {unit}".strip())
            if text:
                out.setdefault(str(group).strip(), {})[str(name).strip()] = "; ".join(text)
    return out


def load_ems_network_with(fetch, download, code=None, product_type=None, include_vectors=True):
    """The network phase with the HTTP calls injected. `download(url)` returns a local path. Pure given the two."""
    code = str(code or "").strip().upper()
    if not _CODE.match(code):
        return {"error": "code must be a Copernicus EMS activation code such as 'EMSR936' (find_copernicus_ems_activations lists them)."}
    try:
        data = fetch(f"{EMS_API}public-activations/?code={code}")
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            return {"success": True, "no_data": True, "code": code, "message": f"The Copernicus EMS service has no public activation {code}. Say so."}
        detail = results[0]
        if detail.get("sensitive"):
            return {"success": True, "restricted": True, "code": code, "message": f"Activation {code} is marked sensitive by the service, so its products are not public. Say so; do not look for them elsewhere."}
        products = choose_products(detail, product_type) if include_vectors else []
        downloaded = []
        for p in products:
            try:
                downloaded.append(dict(p, zip_path=download(p["url"])))
            except (OSError, ValueError, EmsError) as e:      # a product that cannot be fetched is reported, the rest still load
                downloaded.append(dict(p, zip_path=None, download_error=f"{type(e).__name__}: {e}"[:200]))
    except EmsNotFoundError:
        return {"success": True, "no_data": True, "code": code, "message": f"The Copernicus EMS service has no public activation {code}. Say so."}
    except EmsError as e:
        return {"error": str(e)}
    return {"success": True, "code": code, "name": detail.get("name"), "category": detail.get("category"), "sub_category": detail.get("subCategory"), "event_time": detail.get("eventTime"),
            "activation_time": detail.get("activationTime"), "closed": detail.get("closed"), "countries": [c.get("name") for c in detail.get("countries") or [] if isinstance(c, dict)],
            "reason": str(detail.get("reason") or "")[:600], "report_link": detail.get("reportLink"), "activator": detail.get("activator"),
            "aois": [{"name": a.get("name"), "number": a.get("number"), "extent": a.get("extent")} for a in detail.get("aois") or [] if a.get("extent")], "products": downloaded,
            "products_available": sum(len(a.get("products") or []) for a in detail.get("aois") or []), "type_filter": product_type}


def _download(url):
    from .vector_tools import _prefetch_url_to_temp
    path, _ = _prefetch_url_to_temp(url)
    return path


def load_copernicus_ems_activation_network_phase(code=None, product_type=None, include_vectors=True):
    return load_ems_network_with(_get_json, _download, code, product_type, include_vectors)


def sld_is_safe(path, max_bytes=256 * 1024):
    """True when a style file is a small, plain SLD: no DOCTYPE or ENTITY (external-entity reads) and no href to a web or file address (an SLD can name remote symbols or images that QGIS would then fetch from a
    host the product never vouched for). A product's style that fails this is skipped and the layer keeps QGIS's default look. Audit 2026-12-05. Pure apart from reading the file."""
    try:
        if os.path.getsize(path) > max_bytes:
            return False
        with open(path, "rb") as f:
            text = f.read().decode("utf-8", "replace").lower()
    except OSError:
        return False
    if "<!doctype" in text or "<!entity" in text:
        return False
    # namespace and schemaLocation addresses (xmlns="http://www.opengis.net/sld") are ordinary in an SLD and are not fetched; an href that points off the file is what is refused
    return not re.search(r"href\s*=\s*[\"']\s*(?:https?:|ftp:|file:|//|\\\\)", text)


def extract_layers(zip_path, folder, limit=MAX_LAYERS):
    """([{'file', 'kind', 'name', 'sld'}], note) of the vector and raster layers inside a product zip, extracted into `folder`. Only .shp/.dbf/.shx/.prj/.cpg, .tif and .sld members are read, by plain
    names with no path (a member with a path or '..' is skipped), and the extracted size is capped. Areas of interest and image footprints are skipped (the activation's own area layer covers them). Pure
    apart from the file writes."""
    layers, skipped = [], 0
    with zipfile.ZipFile(zip_path) as z:
        total = sum(i.file_size for i in z.infolist())
        if total > 400 * 1024 * 1024:
            return [], "the product expands to more than 400 MB, so it was not unpacked"
        members = {os.path.basename(i.filename): i for i in z.infolist() if i.filename and not i.is_dir() and ".." not in i.filename and not os.path.isabs(i.filename) and "/" not in i.filename.strip("/")}
        for name in sorted(members):
            stem, ext = os.path.splitext(name)
            if ext.lower() not in (".shp", ".tif"):
                continue
            if any(k in stem for k in ("areaOfInterest", "imageFootprint")):
                continue
            if len(layers) >= limit:
                skipped += 1
                continue
            for sibling in (".shp", ".dbf", ".shx", ".prj", ".cpg", ".tif", ".sld"):
                if stem + sibling in members and (ext.lower() == ".shp" or sibling in (".tif", ".sld")):
                    z.extract(members[stem + sibling], folder)
            sld = os.path.join(folder, stem + ".sld")
            layers.append({"file": os.path.join(folder, name), "kind": "raster" if ext.lower() == ".tif" else "vector", "name": stem, "sld": sld if os.path.exists(sld) and sld_is_safe(sld) else None})
    return layers, (f"{skipped} more layer(s) in the product were not loaded (limit {limit})" if skipped else None)


def _short(stem, code):
    """Short layer label from a product file stem: EMSR936_AOI01_DEL_PRODUCT_floodDepthA_v1 gives 'EMSR936 AOI01 DEL floodDepthA'. Pure.

    The example stem is unquoted on purpose: plugins.qgis.org's detect-secrets scan flagged it as a Base64 high-entropy string on the
    1.20.0 upload (2026-12-24) when it was written in quotes. The old example also left out the AOI part that the label really has."""
    m = re.match(rf"^({code})_AOI(\d+)_([A-Z]+)_(PRODUCT|MONIT\d+)_(.+?)_v\d+$", stem)
    return f"{m.group(1)} AOI{m.group(2)} {m.group(3)}{'' if m.group(4) == 'PRODUCT' else ' ' + m.group(4)} {m.group(5)}" if m else stem


def add_ems_layers_main_thread_phase(res, layer_prefix=None):
    if "error" in res or res.get("no_data") or res.get("restricted") or not QGIS_AVAILABLE:
        return res
    code = res["code"]
    prefix = layer_prefix or code
    for existing in list(QgsProject.instance().mapLayers().values()):
        if existing.customProperty("cartogen/ems_code") == code:
            QgsProject.instance().removeMapLayer(existing.id())
    added = []
    aoi_layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=aoi:string(120)&field=number:int", f"{prefix} area of interest", "memory")
    feats = []
    for a in res.get("aois", []):
        g = QgsGeometry.fromWkt(a["extent"])
        if g.isNull():
            continue
        f = QgsFeature(aoi_layer.fields())
        f.setGeometry(g)
        f.setAttributes([a.get("name"), a.get("number")])
        feats.append(f)
    aoi_layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(aoi_layer)
    aoi_layer.setCustomProperty("cartogen/ems_code", code)
    set_layer_confidence(aoi_layer, "OBSERVED", f"Copernicus EMS activation {code}: the area the analysts were asked to map")
    added.append(aoi_layer.name())
    product_reports, notes = [], []
    for p in res.get("products", []):
        report = {"type": p["type"], "type_meaning": PRODUCT_NAMES.get(p["type"]), "aoi": p.get("aoi"), "version": p.get("version"), "delivered": p.get("delivered"), "images": p.get("images"),
                  "statistics": compact_stats(p.get("stats")), "layers_loaded": []}
        if p.get("zip_path") is None:
            report["error"] = p.get("download_error") or "the product could not be downloaded"
            product_reports.append(report)
            continue
        # R04: under the project's data folder (the profile folder until first save), not the OS temp folder a reboot may empty.
        folder = kd.new_output_folder(prefix=f"ems_{code}_")
        try:
            layers, note = extract_layers(p["zip_path"], folder)
        except (zipfile.BadZipFile, OSError) as e:
            report["error"] = f"the downloaded file is not a readable product zip ({type(e).__name__})"
            product_reports.append(report)
            continue
        finally:
            with contextlib.suppress(OSError):
                os.remove(p["zip_path"])
        if note:
            notes.append(note)
        for item in layers:
            base = _short(item["name"], code) if not layer_prefix else f"{prefix} {_short(item['name'], code).split(' ', 1)[-1]}"
            name = base + (" (depth raster)" if item["kind"] == "raster" else "")
            layer = QgsRasterLayer(item["file"], name) if item["kind"] == "raster" else QgsVectorLayer(item["file"], name, "ogr")
            if not layer.isValid():
                notes.append(f"{item['name']} could not be opened as a layer")
                continue
            if item["sld"]:
                with contextlib.suppress(Exception):
                    layer.loadSldStyle(item["sld"])         # the product's own official style; a style that will not load leaves the default
            layer.setCustomProperty("cartogen/ems_code", code)
            layer.setCustomProperty("cartogen/source", f"Copernicus EMS {code}")
            layer.setCustomProperty("cartogen/attribution", f"© European Union, Copernicus Emergency Management Service ({code})")
            QgsProject.instance().addMapLayer(layer)
            level = "MODELED" if "modelled" in item["name"].lower() else "OBSERVED"
            set_layer_confidence(layer, level, f"Copernicus EMS {code} {p['type']}: " + ("model output, not observation" if level == "MODELED" else "analyst delineation of satellite images"))
            added.append(name)
            report["layers_loaded"].append(name)
        product_reports.append(report)
    out = {"success": True, "code": code, "name": res.get("name"), "category": res.get("category"), "event_time": res.get("event_time"), "countries": res.get("countries"), "reason": res.get("reason"),
           "layers_added": added, "products": product_reports, "products_available": res.get("products_available"), "report_link": res.get("report_link"), "licence": LICENCE,
           "attribution": f"© European Union, Copernicus Emergency Management Service ({code})", "caveats": CAVEAT, "retrieved": date.today().isoformat()}
    if notes:
        out["notes"] = notes
    if len(added) > 1:
        out["storage_note"] = ("The layers were extracted into a temporary folder: they will not reopen with the project unless exported (save the project data to a project folder first). "
                               "Loading the same activation again adds a second copy of its layers.")
    out["message"] = (f"{code} ({res.get('name')}): {len(added)} layer(s) added. State the image dates and sensors from `products`, say which layers are OBSERVED (analyst delineation) and which MODELLED, and name "
                      "Copernicus EMS and the activation code. " + CAVEAT)
    return out


@register_tool(
    "load_copernicus_ems_activation",
    "Put one Copernicus EMS rapid-mapping activation on the map: its area of interest and the layers of its delineation, grading or first-estimate product (flood extent, flood depth, damage) with the "
    "product's own official style, plus the product statistics (flooded hectares, affected roads), the satellite image dates and the attribution in the reply. Give the EMSR code from "
    "find_copernicus_ems_activations. product_type optionally picks DEL, GRA, FEP, REF or VAP; by default the preferred products are loaded (at most two). Free, no key. An activation the service marks "
    "sensitive returns nothing. Layers sit in a temporary folder until exported. A delineation shows what the analysts could see on the image dates; say so, and say which layers are modelled and which observed.",
    {"type": "object", "properties": {"code": {"type": "string", "description": "Activation code, e.g. 'EMSR936'."}, "product_type": {"type": "string", "description": "DEL, GRA, FEP, REF or VAP. Optional."},
                                      "include_vectors": {"type": "boolean", "description": "False: only the area of interest and the statistics, no product download (default true)."},
                                      "layer_prefix": {"type": "string", "description": "Prefix for the layer names (default the code)."}}, "required": ["code"]},
    keywords=["load copernicus ems", "load the activation", "emsr", "observed flood extent", "flood delineation", "flood depth ems", "emergency mapping product", "rapid mapping product"],
)
def load_copernicus_ems_activation(code: str, product_type: str | None = None, include_vectors: bool = True, layer_prefix: str | None = None):
    return add_ems_layers_main_thread_phase(load_copernicus_ems_activation_network_phase(code, product_type, include_vectors), layer_prefix)

