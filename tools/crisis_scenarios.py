"""Live crisis scenarios (PLAN-092), headless QGIS half: real, current, open data from the Middle East and other crisis areas (Yemen, Ukraine, Syria, Iraq, Lebanon) turned into the products a
humanitarian analyst makes: a health-facility density map, overlays of needs, displacement, food insecurity, rainfall and reported-event counts, a situation-report layout, an interactive
dashboard, and the attribution and provenance files that go with them. Run with QGIS's own Python (Windows: the python-qgis.bat of the QGIS install):

    python-qgis.bat crisis_scenarios.py --out C:\\Cartogen-AI-Smoke\\crisis [--only CS1-yemen-health-access,CS6-middle-east-hazard-watch] [--mode live|cache|live-only] [--plugin-src <folder>]

Data comes from tools/crisis_data.py: the real service first (the plugin's own network phases), the dated snapshot in tools/crisis_cache/ only if the service fails (or with --mode cache, which is what CI
uses so it cannot fail on somebody else's outage). Every result says "live" or "cache" in RESULTS.csv, in provenance.json and in each scenario's ATTRIBUTION.md. Items whose licence does not allow a
snapshot in the repository (IOM displacement, ACLED-derived event counts, IODA) are live or skipped, never cached, and a skip is reported, not hidden.

What each scenario checks is true whatever the data is today (a count is not negative, the area of the country is plausible, a map was written, the dashboard has no tile server, no address or phone field
exists), never an exact figure that a new OpenStreetMap edit would change. Exit code 0 only if every selected scenario passed.

Honest status: the data side ran against the real services in the cloud sandbox on 2026-12-17; this QGIS side is exercised by tests/test_crisis_scenarios_live.py in the qgis-live-tests CI job and has NOT
yet been run on a person's Windows QGIS, so the first run on the PC is its first run there."""
import argparse
import contextlib
import csv
import json
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import crisis_data as cd  # noqa: E402

FORBIDDEN_FIELD = re.compile(r"phone|e-?mail|contact|addr|street|operator|opening|website|wheelchair|beneficiar|protection|survivor|victim", re.I)
SENSITIVE_WORDS = re.compile(r"\b(beneficiary|survivor|victim|gender-based|GBV|protection case)\b", re.I)


class Scenario:
    """The bookkeeping of one scenario run: checks, data provenance, files written."""

    def __init__(self, spec, scenario, out_dir, mode, cache_dir):
        self.spec, self.s, self.mode, self.cache_dir = spec, scenario, mode, cache_dir
        self.out = Path(out_dir) / scenario["id"]
        self.out.mkdir(parents=True, exist_ok=True)
        self.checks, self.provenance, self.files, self.facts, self.temp = [], [], [], {}, []
        self.started = time.time()

    def check(self, what, ok, detail=""):
        self.checks.append({"what": what, "ok": bool(ok), "detail": str(detail)[:300]})
        print(("  ok    " if ok else "  FAIL  ") + what + (f"  [{detail}]" if detail and not ok else ""))
        return bool(ok)

    def get(self, kind, params, snapshot=True):
        item = cd.acquire(kind, params, self.mode, self.cache_dir)
        info = self.spec["sources"].get(kind, {})
        record = {"key": item["key"], "kind": kind, "params": params, "source": item["source"], "fetched_at": item["fetched_at"], "note": item["note"],
                  "name": info.get("name", kind), "licence": info.get("licence", ""), "attribution": info.get("attribution", ""), "snapshot_allowed": snapshot,
                  "url": info.get("url", "").format(iso3_lower=str(params.get("iso3", "")).lower())}
        payload = item.get("payload")
        if payload:
            record.update(cd.fingerprint(item))
            if payload.get("local_path"):
                self.temp.append(payload["local_path"])
            for src in payload.get("sources") or []:             # HAPI names the original dataset, provider and date of every figure
                record.setdefault("original_sources", []).append(src)
            for key, target in (("dataset_title", "dataset_title"), ("licence", "dataset_licence"), ("organization", "dataset_organization"), ("dataset_modified", "dataset_modified"), ("page_url", "page_url")):
                if payload.get(key):
                    record[target] = payload[key]
        self.provenance.append(record)
        mark = {"live": "LIVE ", "cache": "CACHE", "none": "NONE "}[item["source"]]
        print(f"  data  {mark} {item['key']}" + (f"  ({item['note']})" if item["note"] else ""))
        return item

    def optional(self, kind, params):
        """A live-only item: a miss is reported, not a failure (its licence forbids a snapshot, so a bad minute at the provider must not fail a run)."""
        item = self.get(kind, params, snapshot=False)
        if item["source"] == "none":
            self.check(f"optional {kind} {params.get('theme') or params.get('country') or ''}".strip(), True, f"skipped, service did not answer: {item['note']}")
            self.facts.setdefault("skipped", []).append(f"{kind} {params.get('theme') or params.get('country') or ''}: {item['note']}")
            return None
        return item

    def cleanup(self):
        for path in self.temp:
            with contextlib.suppress(OSError):
                os.remove(path)


def _project():
    from qgis.core import QgsProject
    return QgsProject.instance()


def _layer(name):
    found = _project().mapLayersByName(name)
    return found[0] if found else None


def _set_visible(layer, on):
    node = _project().layerTreeRoot().findLayer(layer.id())
    if node is not None:
        node.setItemVisibilityChecked(on)


def _write_geojson(obj, path):
    Path(path).write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    return str(path)             # QgsVectorLayer rejects a pathlib.Path (CI 2026-12-17)


def _save_layer(run, layer, filename):
    import processing
    path = str(run.out / filename)
    processing.run("native:savefeatures", {"INPUT": layer, "OUTPUT": path})
    run.files.append(filename)
    return path


def _png_ok(path):
    from qgis.PyQt.QtGui import QImage
    img = QImage(str(path))
    return (not img.isNull()) and img.width() > 200 and img.height() > 200 and os.path.getsize(path) > 15000


def load_boundaries(run, iso):
    """The COD-AB admin 1 layer through the plugin's own main-thread phase. Returns (layer, pcode_field) or (None, None)."""
    from cartogen_ai.core.agent.tools import humanitarian_tools as ht
    item = run.get("cod_ab", {"iso3": iso})
    if not run.check(f"{iso} admin 1 boundaries obtained ({item['source']})", item["payload"] is not None, item["note"]):
        return None, None
    res = ht.add_hdx_admin_boundaries_layer_main_thread_phase(item["payload"])
    layer = _layer(res.get("layer_name", "")) if res.get("success") else None
    run.check("boundary layer added to the project", layer is not None and layer.featureCount() > 0, res.get("error", ""))
    if layer is None:
        return None, None
    field = res.get("pcode_field") or "adm1_pcode"
    run.check("boundaries carry P-codes", layer.fields().indexFromName(field) >= 0, f"field {field}")
    return layer, field


def load_facilities(run, iso):
    """OSM health facilities as one point layer with no address, phone or operator field. Returns the layer or None."""
    from qgis.core import QgsVectorLayer
    item = run.get("hot_export", {"iso3": iso})
    if not run.check(f"{iso} health facilities obtained ({item['source']})", item["payload"] is not None, item["note"]):
        return None
    obj = cd.whitelist_facilities(json.loads(Path(item["payload"]["local_path"]).read_text(encoding="utf-8")))
    path = _write_geojson(obj, run.out / f"{iso}_health_facilities.geojson")
    layer = QgsVectorLayer(path, f"{iso}_health_facilities", "ogr")
    run.check("facility layer is valid with points", layer.isValid() and layer.featureCount() > 0, f"{layer.featureCount()} features")
    if not layer.isValid():
        return None
    _project().addMapLayer(layer)
    run.files.append(Path(path).name)
    run.facts["facilities"] = layer.featureCount()
    run.check(f"at least {run.s.get('min_facilities', 1)} facilities mapped", layer.featureCount() >= run.s.get("min_facilities", 1), layer.featureCount())
    bad = [f.name() for f in layer.fields() if FORBIDDEN_FIELD.search(f.name())]
    run.check("Do No Harm: no address, phone, e-mail, operator or similar field on the facility layer", not bad, bad)
    return layer


def count_and_density(run, iso, boundaries, pcode_field, facilities):
    """Facilities per admin 1 unit and per 1,000 km2 (ellipsoidal area). Returns the result layer or None."""
    import processing
    from qgis.core import QgsDistanceArea, QgsFeature, QgsProject, QgsVectorLayer
    # CI 2026-12-17: COD-AB outlines (live and simplified alike) can hold invalid rings, and Processing refuses them; repair a copy for the count, the project layer stays as published.
    fixed = processing.run("native:fixgeometries", {"INPUT": boundaries, "METHOD": 1, "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"]
    counted = processing.run("native:countpointsinpolygon", {"POLYGONS": fixed, "POINTS": facilities, "WEIGHT": "", "CLASSFIELD": "", "FIELD": "facilities", "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"]
    name_field = "adm1_name" if boundaries.fields().indexFromName("adm1_name") >= 0 else pcode_field
    da = QgsDistanceArea()
    da.setSourceCrs(boundaries.crs(), QgsProject.instance().transformContext())
    da.setEllipsoid("WGS84")
    name = f"{iso}_facilities_by_adm1"
    result = QgsVectorLayer("MultiPolygon?crs=EPSG:4326&field=adm1_pcode:string(40)&field=adm1_name:string(120)&field=facilities:integer&field=area_km2:double&field=fac_per_1000km2:double", name, "memory")
    feats, total_area, total_count = [], 0.0, 0
    for f in counted.getFeatures():
        area_km2 = da.measureArea(f.geometry()) / 1e6
        count = int(f["facilities"] or 0)
        total_area += area_km2
        total_count += count
        out = QgsFeature(result.fields())
        out.setGeometry(f.geometry())
        out.setAttributes([str(f[pcode_field]), str(f[name_field]), count, round(area_km2, 1), round(count / area_km2 * 1000.0, 3) if area_km2 > 0 else 0.0])
        feats.append(out)
    result.dataProvider().addFeatures(feats)
    result.updateExtents()
    QgsProject.instance().addMapLayer(result)
    low, high = run.s["area_km2_range"]
    run.check(f"the {len(feats)} units add up to a plausible country area", low <= total_area <= high, f"{total_area:,.0f} km2, expected {low:,} to {high:,}")
    run.check("every unit has a count of zero or more and the counts add up", all(f["facilities"] >= 0 for f in result.getFeatures()) and total_count > 0, total_count)
    run.check("most facilities fall inside a unit (the rest sit outside the simplified outline)", total_count >= 0.9 * facilities.featureCount(), f"{total_count} of {facilities.featureCount()}")
    densest = max(result.getFeatures(), key=lambda f: f["fac_per_1000km2"])
    thinnest = min(result.getFeatures(), key=lambda f: f["fac_per_1000km2"])
    run.facts.update({"units": len(feats), "counted": total_count, "densest": [densest["adm1_name"], densest["fac_per_1000km2"]], "thinnest": [thinnest["adm1_name"], thinnest["fac_per_1000km2"]],
                      "area_km2": round(total_area)})
    _save_layer(run, result, f"{name}.geojson")
    return result


def style_result(run, result):
    from cartogen_ai.core.agent.tools.humanitarian_look_tools import apply_humanitarian_look
    res = apply_humanitarian_look(result.name(), "measure", "fac_per_1000km2")
    run.check("humanitarian look applied to the density field", bool(res.get("success")), res.get("error", ""))
    return res


def overlays(run, iso, boundaries, pcode_field):
    """The HAPI themes of the scenario, joined to the boundaries by P-code through the plugin's own layer phase, plus USGS and IODA when the scenario lists them."""
    from cartogen_ai.core.agent.tools import event_data_tools as ev
    from cartogen_ai.core.agent.tools import hapi_tools as hp
    made = []
    for item_spec in run.s["data"]:
        kind, params = item_spec["kind"], item_spec["params"]
        if kind == "hapi":
            item = run.get(kind, params) if item_spec.get("snapshot", True) else run.optional(kind, params)
            if item is None:
                continue
            if item["payload"] is None:
                run.check(f"HAPI {params['theme']} obtained", False, item["note"])
                continue
            payload = item["payload"]
            if payload.get("no_data"):
                run.check(f"HAPI {params['theme']}: no data is reported plainly, not invented", "message" in payload, payload.get("message", "")[:120])
                run.facts.setdefault("no_data", []).append(params["theme"])
                continue
            layer_name = f"{iso}_{params['theme']}"
            res = hp.add_hapi_layer_main_thread_phase(payload, layer_name, boundaries.name(), pcode_field)
            layer = _layer(res.get("layer_name", layer_name)) if res.get("success") else None
            ok = layer is not None and layer.featureCount() > 0
            run.check(f"HAPI {params['theme']} joined to the boundaries ({item['source']})", ok, res.get("error", "") or res.get("hint", ""))
            if ok:
                made.append(layer)
                run.facts.setdefault("overlays", {})[params["theme"]] = {"features": layer.featureCount(), "joined_to": res.get("joined_to"), "source": item["source"],
                                                                        "period": [payload.get("period_start"), payload.get("period_end")], "rolled_up": payload.get("rolled_up")}
                _set_visible(layer, False)
                if params["theme"] == "conflict_events":
                    run.check("conflict events are counts per area, never individual incidents", payload.get("kind") == "area" and "areas" in payload)
        elif kind == "usgs":
            item = run.get(kind, params)
            if item["payload"] is None:
                run.check("USGS earthquakes obtained", False, item["note"])
                continue
            res = ev.add_usgs_earthquakes_layer_main_thread_phase(item["payload"], f"{iso}_earthquakes")
            layer = _layer(f"{iso}_earthquakes")
            events = len(item["payload"].get("events") or [])
            run.check(f"USGS earthquakes ({item['source']}): {events} event(s), a layer when there is at least one", events == 0 or layer is not None, res.get("error", ""))
            run.facts["earthquakes"] = events
            if layer is not None:
                made.append(layer)
        elif kind == "ioda":
            item = run.optional(kind, params)
            if item is None:
                continue
            payload = item["payload"]
            events = payload.get("events") or []
            run.check("IODA answer has a caution and a source line", bool(payload.get("caution")) and bool(payload.get("terms_note")))
            run.facts["ioda"] = {"events": len(events), "scope": payload.get("scope"), "message": payload.get("message", "")[:240], "longest_hours": max([e.get("duration_hours", 0) for e in events] or [0])}
    return made


def body_text(run):
    f, s = run.facts, run.s
    first = (f"{s['country']}: {f.get('facilities', 0):,} health facilities are mapped in OpenStreetMap across {f.get('units', 0)} first-level administrative units "
             f"({f.get('counted', 0):,} fall inside a unit outline). Density ranges from {f['thinnest'][1]:.2f} per 1,000 km2 ({f['thinnest'][0]}) to {f['densest'][1]:.2f} ({f['densest'][0]}).")
    parts = [first]
    for theme, info in (f.get("overlays") or {}).items():
        parts.append(f"{theme.replace('_', ' ').capitalize()} from OCHA HAPI, {info['period'][0] or ''} to {info['period'][1] or ''} ({info['source']}).")
    if "earthquakes" in f:
        parts.append(f"{f['earthquakes']} earthquake(s) of the stated magnitude in the region over the period (USGS).")
    if f.get("ioda"):
        parts.append(f"IODA: {f['ioda']['events']} internet disruption event(s) in the period.")
    parts.append("A low count can mean thin OpenStreetMap mapping, not thin services. Counts of reported events are aggregated per area and are not a complete tally.")
    return " ".join(parts)


def make_layout(run, iso, result, visible_extra):
    from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
    png = str(run.out / f"sitrep_{iso}.png")
    for layer in _project().mapLayers().values():
        _set_visible(layer, layer.id() == result.id() or layer in visible_extra)
    sources = ["OCHA COD-AB boundaries (CC BY-IGO) via HDX", "OpenStreetMap health facilities, HOT export via HDX (ODbL)",
               *sorted({f"{o['provider']}: {o['dataset']}" for rec in run.provenance for o in rec.get("original_sources", []) if o.get("provider")})]
    res = create_print_layout(f"{run.s['country']}: mapped health facilities per 1,000 km2", template="sitrep", body_text=body_text(run), page_orientation="Portrait", page_size="A4", dpi=100,
                              output_path=png, zoom_to_layer=result.name(), include_inset_map=False, sources=sources,
                              key_figures_from={"layer_name": result.name(), "label_field": "adm1_name", "value_field": "fac_per_1000km2", "top_n": 3, "order": "lowest"})
    ok = bool(res.get("success")) and os.path.isfile(png) and _png_ok(png)
    run.check("situation-report layout written as a picture", ok, res.get("error", "") or res.get("message", ""))
    if ok:
        run.files.append(Path(png).name)
        run.facts["layout"] = res.get("layout_name")
        layout = _project().layoutManager().layoutByName(res.get("layout_name", ""))
        text = layout.itemById("BODY_TEXT").text() if layout is not None and layout.itemById("BODY_TEXT") is not None else ""
        run.check("the sitrep text carries its sources and the handling note", "SOURCES" in text and "HANDLING" in text, text[:80])
    return ok


def make_dashboard(run, iso, layer_names, backdrop):
    from cartogen_ai.core.agent.tools.export_tools import generate_html_dashboard
    html = str(run.out / f"dashboard_{iso}.html")
    res = generate_html_dashboard([{"layer_name": n} for n in layer_names], title=f"{run.s['country']}: health-facility density and overlays", output_path=html, basemap="none", backdrop_layer=backdrop)
    if "error" in res and len(layer_names) > 1:                   # a very large point layer can be refused: the dashboard is still worth making from the polygons
        res = generate_html_dashboard([{"layer_name": layer_names[0]}], title=f"{run.s['country']}: health-facility density", output_path=html, basemap="none", backdrop_layer=backdrop)
    ok = "error" not in res and os.path.isfile(html) and os.path.getsize(html) > 2000
    run.check("interactive dashboard written", ok, res.get("error", ""))
    if ok:
        text = Path(html).read_text(encoding="utf-8", errors="replace")
        run.files.append(Path(html).name)
        run.check("dashboard asks for no map tiles (no watermarked or keyed basemap)", "tile_layer" not in text and "tile.openstreetmap" not in text)
        keys = {m.group(1) for m in re.finditer(r'"([A-Za-z_ ]{2,40})"\s*:', text)}
        run.check("Do No Harm: the dashboard holds no address, phone or e-mail property", not [k for k in keys if FORBIDDEN_FIELD.search(k)], sorted(k for k in keys if FORBIDDEN_FIELD.search(k)))
    return ok


def write_attribution(run):
    lines = [f"# Data sources and licences: {run.s['title']}", "", f"Run mode: {run.mode}. Written {cd.now_iso()}.", ""]
    for rec in run.provenance:
        lines.append(f"- **{rec['name']}** ({rec['kind']}): {rec['source'].upper()}" + (f", data fetched {rec['fetched_at']}" if rec["fetched_at"] else "") + f". Licence: {rec['licence']}. {rec['attribution']}" +
                     (f" Link: {rec['url']}" if rec["url"] else ""))
        lines.extend(f"  - original dataset: {o.get('dataset')} ({o.get('provider')}), updated {o.get('data_updated')}, {o.get('hdx_link')}" for o in rec.get("original_sources", []))
        if rec["note"]:
            lines.append(f"  - note: {rec['note']}")
    if run.facts.get("skipped"):
        lines += ["", "Left out because the live service did not answer (no snapshot is kept for these, by licence):", *[f"- {item}" for item in run.facts["skipped"]]]
    lines += ["", "Facility counts come from OpenStreetMap, which is crowd-sourced: a low count can mean thin mapping, not thin services. Reported-event counts are aggregated per area and are not a complete tally.", "AI-assisted product: verify before use."]
    path = run.out / "ATTRIBUTION.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run.files.append("ATTRIBUTION.md")


def facility_access(run):
    iso = run.s["iso3"]
    boundaries, pcode = load_boundaries(run, iso)
    facilities = load_facilities(run, iso)
    if boundaries is None or facilities is None:
        return
    result = count_and_density(run, iso, boundaries, pcode, facilities)
    if result is None:
        return
    style_result(run, result)
    extra = overlays(run, iso, boundaries, pcode)
    _set_visible(boundaries, False)
    point_layers = [layer for layer in extra if layer.geometryType() == 0]
    make_layout(run, iso, result, [facilities, *point_layers])
    names = [result.name()] + [layer.name() for layer in extra if layer.isSpatial()] + [facilities.name()]
    make_dashboard(run, iso, names, boundaries.name())
    run.check("a product exists for the demo: layout picture and dashboard", {f"sitrep_{iso}.png", f"dashboard_{iso}.html"} <= set(run.files))


def hazard_watch(run):
    import processing
    from cartogen_ai.core.agent.tools import event_data_tools as ev
    from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz
    from cartogen_ai.core.agent.tools import humanitarian_tools as ht
    from cartogen_ai.core.agent.tools.export_tools import generate_html_dashboard
    from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
    layers = []
    for iso in run.s["backdrop_iso3"]:
        item = run.get("cod_ab", {"iso3": iso})
        res = ht.add_hdx_admin_boundaries_layer_main_thread_phase(item["payload"]) if item["payload"] else {}
        layer = _layer(res.get("layer_name", "")) if res.get("success") else None
        if run.check(f"{iso} boundaries for the backdrop", layer is not None, item["note"]):
            layers.append(layer)
    if not layers:
        return
    merged = processing.run("native:mergevectorlayers", {"LAYERS": layers, "CRS": "EPSG:4326", "OUTPUT": "TEMPORARY_OUTPUT"})["OUTPUT"]
    merged.setName("MENA_backdrop")
    _project().addMapLayer(merged)
    for layer in layers:
        _set_visible(layer, False)
    run.check("backdrop merged from the countries' boundaries", merged.featureCount() == sum(lay.featureCount() for lay in layers), merged.featureCount())
    found = []
    for item_spec in run.s["data"]:
        kind, params = item_spec["kind"], item_spec["params"]
        if kind == "cod_ab":
            continue
        item = run.get(kind, params)
        if item["payload"] is None:
            run.check(f"{kind} obtained", False, item["note"])
            continue
        payload = item["payload"]
        if kind == "usgs":
            ev.add_usgs_earthquakes_layer_main_thread_phase(payload, "MENA_earthquakes")
            count, name = len(payload.get("events") or []), "MENA_earthquakes"
        elif kind == "gdacs":
            hz.add_gdacs_disaster_alerts_layer_main_thread_phase(payload, "MENA_gdacs_alerts")
            count, name = len(payload.get("alerts") or []), "MENA_gdacs_alerts"
        else:
            hz.add_nasa_eonet_events_layer_main_thread_phase(payload, "MENA_eonet_events")
            count, name = len(payload.get("events") or []), "MENA_eonet_events"
        layer = _layer(name)
        run.check(f"{kind} ({item['source']}): {count} event(s); a layer exists exactly when there are events", (layer is not None and layer.featureCount() > 0) == (count > 0), f"{count} events, layer {layer is not None}")
        run.facts.setdefault("events", {})[kind] = count
        if layer is not None and layer.featureCount() > 0:
            found.append(layer)
            _set_visible(layer, True)
    html = str(run.out / "dashboard_hazard_watch.html")
    chosen = [{"layer_name": layer.name()} for layer in found] or [{"layer_name": merged.name()}]
    res = generate_html_dashboard(chosen, title="Middle East: hazards in the last 30 to 60 days", output_path=html, basemap="none", backdrop_layer=merged.name())
    ok = "error" not in res and os.path.isfile(html) and os.path.getsize(html) > 2000
    run.check("interactive hazard dashboard written (an empty hazard list is a valid answer)", ok, res.get("error", ""))
    if ok:
        run.files.append(Path(html).name)
        run.check("dashboard asks for no map tiles", "tile_layer" not in Path(html).read_text(encoding="utf-8", errors="replace"))
    png = str(run.out / "sitrep_hazard_watch.png")
    total = sum((run.facts.get("events") or {}).values())
    for layer in _project().mapLayers().values():
        _set_visible(layer, layer.id() == merged.id() or layer in found)
    text = (f"Hazards in the region (longitude 34 to 60, latitude 12 to 42): {total} event(s) found by USGS, GDACS and NASA EONET in the stated windows"
            + (" - an empty list is a real answer, not a fault." if total == 0 else ".") + " No cause or impact is implied by a hazard point.")
    res = create_print_layout("Middle East: hazard watch", template="sitrep", body_text=text, page_orientation="Landscape", page_size="A4", dpi=100, output_path=png, zoom_to_layer=merged.name(),
                              include_inset_map=False, sources=["USGS Earthquake Catalog", "GDACS", "NASA EONET", "OCHA COD-AB boundaries (CC BY-IGO) via HDX"])
    ok = bool(res.get("success")) and os.path.isfile(png) and _png_ok(png)
    run.check("hazard-watch layout written as a picture", ok, res.get("error", ""))
    if ok:
        run.files.append(Path(png).name)


RECIPES = {"facility_access": facility_access, "hazard_watch": hazard_watch}


def run_scenario(spec, scenario, out_dir, mode="live", cache_dir=None):
    print(f"\n== {scenario['id']}: {scenario['title']}")
    _project().clear()
    run = Scenario(spec, scenario, out_dir, mode, cache_dir)
    try:
        RECIPES[scenario["recipe"]](run)
    except Exception as e:                              # a crash is a failed scenario with its traceback kept, not a dead run
        run.check("the scenario ran to the end", False, f"{type(e).__name__}: {e}")
        (run.out / "traceback.txt").write_text(traceback.format_exc(), encoding="utf-8")
    finally:
        write_attribution(run)
        run.cleanup()
    sources_used = sorted({r["source"] for r in run.provenance})
    status = "PASS" if run.checks and all(c["ok"] for c in run.checks) else "FAIL"
    summary = {"id": scenario["id"], "title": scenario["title"], "status": status, "mode": mode, "data_sources_used": sources_used, "seconds": round(time.time() - run.started, 1),
               "facts": run.facts, "checks": run.checks, "provenance": run.provenance, "files": run.files}
    (run.out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return summary


def run_all(spec, out_dir, only=None, mode="live", cache_dir=None):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    summaries = [run_scenario(spec, s, out_dir, mode, cache_dir) for s in spec["scenarios"] if not only or s["id"] in only]
    with open(Path(out_dir) / "RESULTS.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["scenario", "status", "data", "seconds", "failed_checks"])
        for s in summaries:
            writer.writerow([s["id"], s["status"], "+".join(s["data_sources_used"]), s["seconds"], "; ".join(c["what"] for c in s["checks"] if not c["ok"])])
    lines = ["# Live crisis scenarios", "", f"Mode: {mode}. Written {cd.now_iso()}.", "", "| scenario | result | data | files |", "|---|---|---|---|"]
    lines += [f"| {s['id']} | {s['status']} | {', '.join(s['data_sources_used']) or '-'} | {len(s['files'])} |" for s in summaries]
    (Path(out_dir) / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (Path(out_dir) / "provenance.json").write_text(json.dumps({s["id"]: s["provenance"] for s in summaries}, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return summaries


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "cartogen_crisis"))
    ap.add_argument("--only", help="comma-separated scenario ids")
    ap.add_argument("--mode", choices=cd.MODES, default=os.environ.get("CARTOGEN_CRISIS_MODE", "live"))
    ap.add_argument("--plugin-src")
    a = ap.parse_args(argv)
    if not cd.ensure_plugin_on_path(a.plugin_src):
        sys.exit("cannot find the cartogen_ai package: pass --plugin-src <folder that holds it>")
    import run_smoke_headless as rsh
    # The returned QgsApplication must stay referenced for the whole run. The first version dropped it (`rsh.boot_qgis()` as a bare statement), so Python freed
    # the application object at once and the first QgsProject.instance().clear() in run_scenario hit freed memory: an access violation on the owner's Windows
    # QGIS 4.2.3 PC (2026-12-17, both live and cache mode, no SUMMARY.md). Linux CI survived the same use-after-free by luck. run_smoke_headless.py keeps `app`.
    app = rsh.boot_qgis()
    cache_dir = cd.CACHE_DIR if cd.CACHE_DIR.is_dir() else HERE / "crisis_cache"
    spec = json.loads(cd.SPEC_FILE.read_text(encoding="utf-8")) if cd.SPEC_FILE.is_file() else json.loads((HERE.parent / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
    summaries = run_all(spec, a.out, set(a.only.split(",")) if a.only else None, a.mode, cache_dir)
    failed = [s["id"] for s in summaries if s["status"] != "PASS"]
    print("\n" + ("ALL PASS" if not failed else "FAILED: " + ", ".join(failed)), f"({len(summaries)} scenarios, output in {a.out})")
    app.exitQgis()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
