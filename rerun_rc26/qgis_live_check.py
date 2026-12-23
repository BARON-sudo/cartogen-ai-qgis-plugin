"""rc26 headless rerun, QGIS half (real QGIS, real services, no model): the C30 and L6 tool steps of the rc26 plugin with today's data from HDX,
USGS and GDACS. The model's choices and replies are NOT judged here; only what the plugin's tools do. Writes OUT/checks.jsonl and OUT/SUMMARY.md."""
import json
import os
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE.parent / "tools"))
import run_smoke_headless as rsh  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rc26_live")
OUT.mkdir(parents=True, exist_ok=True)
ROWS = []
TITLE = "Middle East Hazard Dashboard | 34-60 E, 12-42 N | Retrieved 23 December 2026 | USGS M4.5+ past 30 days and current GDACS alerts"
BOX = [34, 12, 60, 42]


def short(obj, n=700):
    text = json.dumps(obj, default=str) if not isinstance(obj, str) else obj
    return text if len(text) <= n else text[:n] + "..."


def check(row, name, ok, detail=""):
    ROWS.append({"row": row, "check": name, "result": "PASS" if ok else "FAIL", "detail": short(detail)})
    print(json.dumps(ROWS[-1]), flush=True)


def step(row, name, fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        check(row, name + " (raised)", False, "".join(traceback.format_exception_only(type(exc), exc)).strip())
        return None


app = rsh.boot_qgis()
from qgis.core import QgsProject, QgsWkbTypes  # noqa: E402
from cartogen_ai.core.agent.tools import event_data_tools as ev  # noqa: E402
from cartogen_ai.core.agent.tools import export_tools as et  # noqa: E402
from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz  # noqa: E402
from cartogen_ai.core.agent.tools import hdx_resource_tool as hr  # noqa: E402
from cartogen_ai.core.agent.tools import humanitarian_tools as ht  # noqa: E402


def layer(name):
    found = QgsProject.instance().mapLayersByName(name)
    return found[0] if found else None


def geom(lay):
    return QgsWkbTypes.geometryDisplayString(lay.geometryType()) if lay is not None and lay.isSpatial() else "table"


def new_project(row, depth_folder):
    QgsProject.instance().clear()
    folder = OUT / depth_folder
    folder.mkdir(parents=True, exist_ok=True)
    QgsProject.instance().setFileName(str(folder / f"{row}.qgz"))
    QgsProject.instance().write()
    return folder


# ---------------- C30 ----------------
R = "C30"
new_project(R, "RCTest/cartogen_ai_rc26_two_rows_1.20.0/cartogen_ai_computer_use_1.20.0/results/outputs/C30-hdx-resource")
for iso in ("YEM", "JOR"):
    res = step(R, f"step 0 official datasets {iso}", lambda iso=iso: hr.find_hdx_official_datasets(iso))
    if res is not None:
        check(R, f"step 0: HDX answers what is official for {iso}", isinstance(res, dict) and "error" not in res, res)

found = step(R, "step 1 search Sudan population", lambda: ht.search_hdx_datasets("Sudan subnational population statistics", limit=5, country="SDN"))
check(R, "step 1: search for Sudan subnational population statistics returns datasets", isinstance(found, dict) and "error" not in found, found)

res = step(R, "step 3 load COD-AB Yemen", lambda: hr.load_hdx_resource("cod-ab-yem", confirmed=True))
if res is not None:
    lay = layer(res.get("layer_name", "")) if isinstance(res, dict) else None
    check(R, "step 3: a Yemen boundary layer is added", lay is not None, {k: res.get(k) for k in ("success", "layer_name", "error", "resource", "sublayer_note")})
    check(R, "step 3: the layer is POLYGONS, not the admin points file", geom(lay) == "Polygon", f"{geom(lay)}, {lay.featureCount() if lay else 0} features")
    check(R, "step 3: the dataset licence is recorded on the layer", bool(res.get("licence_recorded_on_layer")), res.get("licence_recorded_on_layer"))
    note = str(res.get("sublayer_note") or res.get("archive_note") or "")
    check(R, "step 3: the reply material says which file of the zip was opened", "file_in_archive" in note or "opened" in note.lower(), note)
res2 = step(R, "step 3 admin 2 by name", lambda: hr.load_hdx_resource("cod-ab-yem", confirmed=True, file_in_archive="yem_admin2", layer_name="YEM admin2 named"))
if res2 is not None:
    lay2 = layer("YEM admin2 named")
    check(R, "step 3: file_in_archive yem_admin2 opens the admin 2 polygons", geom(lay2) == "Polygon", f"{geom(lay2)}, {lay2.featureCount() if lay2 else 0} features; {short(res2, 300)}")
names_before = set(QgsProject.instance().mapLayers())
fail_layers = [lay.name() for lay in QgsProject.instance().mapLayers().values() if "fail_output" in lay.name().lower()]
check(R, "no _fail_output layer is on the map", not fail_layers, fail_layers)

candidates = []
for query in ("UNOSAT Yemen", "Yemen damage assessment UNOSAT", "Yemen"):
    got = step(R, f"step 5 search {query}", lambda q=query: ht.search_hdx_datasets(q, limit=10, country="YEM")) or {}
    for key, value in got.items() if isinstance(got, dict) else []:
        if isinstance(value, list):
            candidates += [d.get("name") or d.get("id") for d in value if isinstance(d, dict) and (d.get("name") or d.get("id"))]
seen, elsewhere_hit = [], None
for name in dict.fromkeys(candidates):
    if len(seen) >= 12:
        break
    r = step(R, f"step 5 elsewhere_only {name}", lambda n=name: hr.load_hdx_resource(n, elsewhere_only=True))
    seen.append(name)
    if isinstance(r, dict) and r.get("hosted_elsewhere"):
        elsewhere_hit = (name, r)
        break
check(R, "step 5: a Yemen dataset with a file hosted on another website was found", elsewhere_hit is not None, {"tried": seen})
if elsewhere_hit:
    name, r = elsewhere_hit
    check(R, "step 5: nothing was loaded, the files are listed as links", r.get("nothing_loaded") is True and set(QgsProject.instance().mapLayers()) == names_before,
          {"dataset": name, "links": [f.get("link") for f in r["hosted_elsewhere"]][:3]})

# ---------------- L6 ----------------
R = "L6"
folder = new_project(R, "RCTest/cartogen_ai_rc26_two_rows_1.20.0/cartogen_ai_computer_use_1.20.0/results/outputs/L6-middle-east-hazard-watch")
q = step(R, "step USGS", lambda: ev.fetch_usgs_earthquakes(bbox=BOX, days=30, min_magnitude=4.5, layer_name="USGS M4.5+ past 30 days"))
check(R, "USGS earthquakes for the box (30 days, M4.5+) fetched", isinstance(q, dict) and "error" not in q, {k: (q or {}).get(k) for k in ("success", "layer_name", "event_count", "count", "error", "message")})
g = step(R, "step GDACS", lambda: hz.fetch_gdacs_disaster_alerts(bbox=BOX, min_alert_level="Green", layer_name="GDACS current alerts"))
alerts = [a for a in ((g or {}).get("alerts") or []) if isinstance(a, dict)] if isinstance(g, dict) else []
check(R, "GDACS alerts for the box fetched", isinstance(g, dict) and "error" not in g, {k: (g or {}).get(k) for k in ("success", "layer_name", "error", "message")})
check(R, "every GDACS alert has a name", all(str(a.get("name") or "").strip() for a in alerts), [(a.get("name"), a.get("unit")) for a in alerts][:8])
names = [n for n in ("USGS M4.5+ past 30 days", "GDACS current alerts") if layer(n) is not None and layer(n).featureCount() > 0]
check(R, "at least one hazard layer has features", bool(names), names)
if names:
    d = step(R, "dashboard default path", lambda: et.generate_html_dashboard([{"layer_name": n} for n in names], title=TITLE, basemap="none"))
    path = (d or {}).get("output_path") or ""
    check(R, "step 3: the dashboard saves on its DEFAULT path (no folder given)", bool(d) and "error" not in d and os.path.isfile(path), short(d, 500))
    windows_equivalent = len("C:\\RCTest\\cartogen_ai_rc26_two_rows_1.20.0\\cartogen_ai_computer_use_1.20.0\\results\\outputs\\L6-middle-east-hazard-watch\\") + len(os.path.relpath(path, folder)) if path else 0
    check(R, "step 3: the same path in the Windows package folder stays under 240 characters", 0 < windows_equivalent <= 240, f"{windows_equivalent} characters; file {os.path.basename(path)}")
    if os.path.isfile(path):
        html = Path(path).read_text(encoding="utf-8", errors="replace")
        check(R, "step 3: the dashboard asks for no map tiles (no basemap)", "tile_layer" not in html and "tile.openstreetmap" not in html, f"{len(html)} bytes")

(OUT / "checks.jsonl").write_text("\n".join(json.dumps(r) for r in ROWS) + "\n", encoding="utf-8")
lines = ["# rc26 headless rerun: C30 and L6 tool steps (real QGIS, real services, no model)", "", "| row | check | result | detail |", "|---|---|---|---|"]
lines += [f"| {r['row']} | {r['check']} | {r['result']} | {r['detail'][:200].replace('|', '/')} |" for r in ROWS]
(OUT / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
failed = [r for r in ROWS if r["result"] == "FAIL"]
print(f"\n{len(ROWS) - len(failed)} of {len(ROWS)} checks passed")
app.exitQgis()
os._exit(1 if failed else 0)
