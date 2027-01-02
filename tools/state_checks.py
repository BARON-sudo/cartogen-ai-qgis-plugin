"""State checks for the 1.20.1 test build (owner's plan, 2027-01-02): run inside QGIS on the PC, with the Cartogen plugin, and no model and no agent.

Each check does one thing through the plugin's own code and then measures the result directly: a file on disk and its size, a layout's map extent against
the layer's, the features a layer still reads after its download is deleted. The same
build gives the same answer every run. Nothing here judges a screenshot by eye: the pictures saved next to the results are for a person to look at.

This is the set for the small 1.20.1 the owner chose on 2027-01-02: the three P0 fixes (R01 downloads keep their file, R02 layouts show the whole
area, R03 WorldPop survives the cache) and the C47A file guard. Every check is a release check.

Run: tools/state_checks_start.py (qgis --code), which RUN_STATE_CHECKS.bat starts. Writes <package>/results/STATE_CHECKS.txt (one line per check),
state_checks.json and state_screens/*.png, then closes QGIS."""
import json
import os
import platform
import re
import tempfile
import time
import traceback

CHECKS = []


def check(check_id, row, scope, what):
    """Registers a check. The function returns (ok, measured): ok True/False, or None for SKIP with the reason in `measured`."""
    def wrap(fn):
        CHECKS.append({"id": check_id, "row": row, "scope": scope, "what": what, "fn": fn})
        return fn
    return wrap


# ------------------------------------------------------------------ helpers (QGIS only)

def pump(ms=300, until=None):
    from qgis.PyQt.QtWidgets import QApplication
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        QApplication.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return bool(until and until())


def plugin():
    import qgis.utils as qu
    return qu.plugins.get("cartogen_ai_plugin")


def dock():
    p = plugin()
    if p is not None and getattr(p, "dock_widget", None) is None:
        p.toggle_dock(True)
        pump(800)
    return getattr(p, "dock_widget", None)


def fresh_project():
    from qgis.core import QgsProject
    project = QgsProject.instance()
    project.clear()
    project.setDirty(False)
    pump(200)
    return project


def memory_polygon(name, rings, crs="EPSG:4326"):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
    layer = QgsVectorLayer(f"Polygon?crs={crs}&field=name:string", name, "memory")
    feats = []
    for i, ring in enumerate(rings):
        f = QgsFeature(layer.fields())
        f.setAttributes([f"{name}_{i + 1}"])
        f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in ring]]))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def save_as_gpkg(layer, path):
    from qgis.core import QgsCoordinateTransformContext, QgsProject, QgsVectorFileWriter, QgsVectorLayer
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsCoordinateTransformContext(), options)
    name = layer.name()
    QgsProject.instance().removeMapLayer(layer.id())
    saved = QgsVectorLayer(path, name, "ogr")
    QgsProject.instance().addMapLayer(saved)
    return saved


def save_project_to(path):
    from qgis.core import QgsProject
    QgsProject.instance().write(path)
    pump(200)


def map_extent_holds_layer(layout_name, layer, margin=0.0):
    """(holds, detail): whether the layout's MAP_MAIN extent contains the layer's extent, in the map's CRS."""
    from qgis.core import QgsCoordinateTransform, QgsProject
    layout = QgsProject.instance().layoutManager().layoutByName(layout_name)
    if layout is None:
        return False, f"no layout named {layout_name!r}"
    item = layout.itemById("MAP_MAIN")
    if item is None:
        return False, "the layout has no MAP_MAIN map"
    extent = item.extent()
    map_crs = item.crs() if item.crs().isValid() else QgsProject.instance().crs()
    layer_extent = QgsCoordinateTransform(layer.crs(), map_crs, QgsProject.instance()).transformBoundingBox(layer.extent())
    holds = (extent.xMinimum() <= layer_extent.xMinimum() - margin and extent.xMaximum() >= layer_extent.xMaximum() + margin
             and extent.yMinimum() <= layer_extent.yMinimum() - margin and extent.yMaximum() >= layer_extent.yMaximum() + margin)
    return holds, f"map {extent.toString(2)} vs layer {layer_extent.toString(2)}"


def file_facts(paths):
    return [(os.path.basename(p), os.path.getsize(p) if os.path.isfile(p) else None) for p in paths]


def grab(widget, name):
    """Saves a picture of a widget for a person to look at. Returns its luminance (0 dark .. 1 light) averaged over a 24 x 24 grid."""
    picture = widget.grab()
    path = os.path.join(STATE["screens"], name + ".png")
    picture.save(path)
    image = picture.toImage()
    if image.width() == 0 or image.height() == 0:
        return None
    total, n = 0.0, 0
    for i in range(24):
        for j in range(24):
            c = image.pixelColor(int((i + 0.5) * image.width() / 24), int((j + 0.5) * image.height() / 24))
            total += (0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF())
            n += 1
    return total / n


STATE = {"out": "", "screens": "", "work": ""}


# ------------------------------------------------------------------ the checks

@check("plugin.loaded", "all", "1.20.1", "the Cartogen plugin is installed and active")
def _plugin_loaded():
    import qgis.utils as qu
    active = "cartogen_ai_plugin" in qu.active_plugins
    version = ""
    try:
        from qgis.utils import pluginMetadata
        version = pluginMetadata("cartogen_ai_plugin", "version")
    except (ImportError, KeyError):
        version = "?"
    return active, f"active={active}, version {version}"


_GEOJSON = ('{"type":"FeatureCollection","features":['
            '{"type":"Feature","properties":{"n":1},"geometry":{"type":"Point","coordinates":[35.9,31.9]}},'
            '{"type":"Feature","properties":{"n":2},"geometry":{"type":"Point","coordinates":[36.1,32.5]}},'
            '{"type":"Feature","properties":{"n":3},"geometry":{"type":"Point","coordinates":[35.0,29.5]}}]}')


@check("R01.download_keeps_its_file", "C45A", "1.20.1", "a layer made from a downloaded GeoJSON reads a kept copy in the project folder, after the download is deleted and the project reopened")
def _download_kept():
    fresh_project()
    from qgis.core import QgsProject
    from cartogen_ai.core.agent.tools.vector_tools import add_layer_from_path
    project_file = os.path.join(STATE["work"], "r01", "r01.qgz")
    os.makedirs(os.path.dirname(project_file), exist_ok=True)
    QgsProject.instance().setFileName(project_file)
    temp = os.path.join(STATE["work"], "tmp_download.geojson")
    with open(temp, "w", encoding="utf-8") as fh:
        fh.write(_GEOJSON)
    res = add_layer_from_path(temp, "jordan_health", "https://data.humdata.org/x/jordan_health.geojson")
    if not isinstance(res, dict) or not res.get("success"):
        return False, f"add_layer_from_path: {str(res)[:200]}"
    os.remove(temp)                                        # what the download step does next
    layer = QgsProject.instance().mapLayersByName(res["layer_name"])[0]
    source = layer.source().split("|")[0]
    kept = os.path.join("data", "00_raw", "downloads") in os.path.normpath(source)
    QgsProject.instance().write(project_file)
    QgsProject.instance().clear()
    QgsProject.instance().read(project_file)
    again = QgsProject.instance().mapLayersByName(res["layer_name"])
    count = sum(1 for _ in again[0].getFeatures()) if again and again[0].isValid() else None
    return kept and count == 3, f"reads {source}; after reopening: {count} of 3 features"


@check("R03.worldpop_survives_the_cache", "C45A", "1.20.1", "when the 30-minute lookup cache entry expires, the WorldPop raster its layer reads is still there")
def _worldpop_cache():
    fresh_project()
    from osgeo import gdal
    from qgis.core import QgsProject
    from cartogen_ai.core.agent.tools import humanitarian_tools as ht
    tif = os.path.join(STATE["work"], "worldpop_state_check.tif")
    ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((44.0, 0.01, 0, 15.5, 0, -0.01))
    ds.GetRasterBand(1).Fill(12.0)
    ds = None
    fetch = {"success": True, "iso3": "YEM", "year": "2020", "local_path": tif, "layer_reads_local_path": True, "clipped_to_bbox": [44.0, 15.46, 44.04, 15.5]}
    added = ht.add_worldpop_population_layer_main_thread_phase(fetch)
    if not added.get("success"):
        return False, f"adding the layer: {str(added)[:200]}"
    key = ("state-check-r03",)
    ht._LOOKUP_CACHE.set(key, fetch)
    stamp, value = ht._LOOKUP_CACHE._store[key]
    ht._LOOKUP_CACHE._store[key] = (stamp - ht._LOOKUP_CACHE._ttl - 1, value)
    evicted = ht._LOOKUP_CACHE.get(key) is None
    layer = QgsProject.instance().mapLayersByName(added["layer_name"])[0]
    layer.dataProvider().reloadData()
    top = layer.dataProvider().bandStatistics(1).maximumValue
    return evicted and os.path.exists(tif) and abs(top - 12.0) < 0.001, f"entry expired={evicted}; raster on disk={os.path.exists(tif)}; layer reads a maximum of {top}"


@check("R02.tall_area_not_clipped", "C45A", "1.20.1", "a layout of a tall, narrow area shows the whole area (print extent fix)")
def _tall_area():
    fresh_project()
    from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
    tall = memory_polygon("tall_area", [[(-72.0, -55.0), (-68.0, -55.0), (-68.0, -17.0), (-70.5, -17.0), (-72.0, -55.0)]])
    tall = save_as_gpkg(tall, os.path.join(STATE["work"], "tall_area.gpkg"))
    save_project_to(os.path.join(STATE["work"], "tall.qgz"))
    pdf = os.path.join(STATE["work"], "tall_area.pdf")
    result = create_print_layout("Tall area", zoom_to_layer="tall_area", output_path=pdf, confirmed=True)
    if not isinstance(result, dict) or not result.get("success"):
        return False, f"create_print_layout: {str(result)[:200]}"
    holds, detail = map_extent_holds_layer(result.get("layout_name", "Tall area"), tall)
    size = os.path.getsize(pdf) if os.path.isfile(pdf) else None
    return holds and bool(size), f"{detail}; PDF {size} bytes"


@check("R02.a3_landscape_not_clipped", "C45A", "1.20.1", "an A3 landscape layout of three districts shows all of them and writes its PDF")
def _a3():
    fresh_project()
    from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
    districts = districts_layer()
    save_project_to(os.path.join(STATE["work"], "a3.qgz"))
    pdf = os.path.join(STATE["work"], "districts_A3.pdf")
    result = create_print_layout("Districts A3", page_orientation="landscape", page_size="A3", zoom_to_layer="districts", output_path=pdf,
                                 sources=["OpenStreetMap", "OCHA via HDX", "WorldPop"], confirmed=True)
    if not isinstance(result, dict) or not result.get("success"):
        return False, f"create_print_layout: {str(result)[:200]}"
    holds, detail = map_extent_holds_layer(result.get("layout_name", "Districts A3"), districts)
    size = os.path.getsize(pdf) if os.path.isfile(pdf) else None
    return holds and bool(size), f"{detail}; PDF {size} bytes"


def districts_layer():
    rings = [[(35.0, 31.0), (35.5, 31.0), (35.5, 31.5), (35.0, 31.5), (35.0, 31.0)],
             [(35.5, 31.0), (36.0, 31.0), (36.0, 31.5), (35.5, 31.5), (35.5, 31.0)],
             [(35.0, 31.5), (36.0, 31.5), (36.0, 32.0), (35.0, 32.0), (35.0, 31.5)]]
    layer = memory_polygon("districts", rings)
    return save_as_gpkg(layer, os.path.join(STATE["work"], "districts.gpkg"))


@check("C47A.atlas_writes_its_pages", "C47A", "1.20.1", "an atlas of three districts writes three PDFs that are on disk and not empty, and says so")
def _atlas():
    fresh_project()
    from cartogen_ai.core.agent import result_gate
    from cartogen_ai.core.agent.tools.layout_tools import create_print_layout, export_layout_atlas
    districts_layer()
    save_project_to(os.path.join(STATE["work"], "atlas.qgz"))
    made = create_print_layout("Districts atlas", zoom_to_layer="districts", confirmed=True)
    if not isinstance(made, dict) or not made.get("success"):
        return False, f"create_print_layout: {str(made)[:200]}"
    out_dir = os.path.join(STATE["work"], "atlas")
    result = export_layout_atlas(made.get("layout_name", "Districts atlas"), "districts", out_dir, "name", output_format="pdf", confirmed=True)
    result = result_gate.attach_checks("export_layout_atlas", result, "PUBLISH") if isinstance(result, dict) else result
    files = result.get("output_files", []) if isinstance(result, dict) else []
    on_disk = [p for p in files if os.path.isfile(p) and os.path.getsize(p) > 0]
    really = sorted(f for f in os.listdir(out_dir) if f.lower().endswith(".pdf")) if os.path.isdir(out_dir) else []
    ok = isinstance(result, dict) and result.get("success") is True and len(files) == 3 and len(on_disk) == 3 and len(really) == 3
    return ok, f"success={result.get('success') if isinstance(result, dict) else result}; listed {file_facts(files)}; in the folder {really}"


@check("C47A.no_layout_no_success", "C47A", "1.20.1", "an atlas asked of a layout that does not exist fails and names why")
def _atlas_without_layout():
    fresh_project()
    from cartogen_ai.core.agent.tools.layout_tools import export_layout_atlas
    districts_layer()
    result = export_layout_atlas("No such layout", "districts", os.path.join(STATE["work"], "atlas_none"), "name", confirmed=True)
    ok = isinstance(result, dict) and result.get("success") is not True and "not found" in str(result.get("error", ""))
    return ok, str(result)[:200]


@check("C47A.missing_file_is_a_failure", "C47A", "1.20.1", "a tool result that lists a file that is not on disk is turned into a failure")
def _guard_result():
    from cartogen_ai.core.agent import result_gate
    gone = os.path.join(STATE["work"], "never_written", "District_1.pdf")
    result = result_gate.attach_checks("export_layout_atlas", {"success": True, "output_files": [gone]}, "PUBLISH")
    return result.get("success") is False and result.get("missing_files") == [gone], str(result.get("error", ""))[:200]


@check("C47A.reply_naming_missing_files_is_flagged", "C47A", "1.20.1", "a reply that names files that are not on disk gets a warning naming them")
def _guard_reply():
    from cartogen_ai.core.agent import file_claims
    reply = "I exported 3 A3 landscape PDFs, one per district: District_1.pdf, District_2.pdf, District_3.pdf."
    flagged = file_claims.apply_missing_files_banner(reply, evidence="", project_home=STATE["work"])
    real = os.path.join(STATE["work"], "real_export.csv")
    with open(real, "w", encoding="utf-8") as fh:
        fh.write("a\n1\n")
    clean = file_claims.apply_missing_files_banner("Exported the table to real_export.csv.", evidence=real, project_home=STATE["work"])
    ok = flagged.startswith("\u26a0") and "District_3.pdf" in flagged.split("\n\n")[0] and clean == "Exported the table to real_export.csv."
    return ok, flagged.split("\n\n")[0][:200]


# ------------------------------------------------------------------ running them

def run_all(package):
    results_dir = os.path.join(package, "results")
    STATE["out"] = results_dir
    STATE["screens"] = os.path.join(results_dir, "state_screens")
    STATE["work"] = tempfile.mkdtemp(prefix="cartogen_state_")
    os.makedirs(STATE["screens"], exist_ok=True)
    closer = start_dialog_closer()
    rows = []
    for c in CHECKS:
        started = time.monotonic()
        try:
            ok, measured = c["fn"]()
            verdict = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
        except Exception as e:           # a check that breaks is a FAIL with its reason, and the next check still runs
            verdict, measured = "FAIL", f"{type(e).__name__}: {e} | {traceback.format_exc(limit=3)[-400:]}"
        rows.append({"verdict": verdict, "id": c["id"], "row": c["row"], "scope": c["scope"], "what": c["what"], "measured": str(measured),
                     "seconds": round(time.monotonic() - started, 1)})
        write(results_dir, rows, done=False)             # after every check, so a crash keeps what was measured
    closer.stop()
    write(results_dir, rows)
    return rows


EXPECTED_DIALOGS = ("LayerContextPickerDialog",)
CLOSED = []


def start_dialog_closer():
    """Closes a modal window that no check opened (the plugin's first-use welcome, a QGIS message) every half second, and notes it in the results:
    one such window left open would sit over every later check. A clean QGIS start showed the plugin's welcome window over the second check."""
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QDialog

    def close_strays():
        modal = QApplication.activeModalWidget()
        if isinstance(modal, QDialog) and type(modal).__name__ not in EXPECTED_DIALOGS:
            CLOSED.append(f"{type(modal).__name__} ({modal.windowTitle()})")
            modal.reject()
    timer = QTimer()
    timer.timeout.connect(close_strays)
    timer.start(500)
    STATE["closer"] = timer
    return timer


def write(results_dir, rows, done=True):
    from qgis.core import Qgis
    build = ""
    with_build = os.path.join(os.path.dirname(results_dir), "BUILD.txt")
    if os.path.isfile(with_build):
        with open(with_build, encoding="utf-8") as fh:
            build = fh.readline().strip()
    head = f"Cartogen AI state checks, {time.strftime('%Y-%m-%d %H:%M')} on {platform.system()} {platform.release()}, QGIS {Qgis.version()}, {build}"
    lines = [head, ""]
    if CLOSED:
        lines += ["Windows that opened by themselves and were closed so the checks could go on: " + "; ".join(dict.fromkeys(CLOSED)), ""]
    for scope in ("1.20.1",):
        mine = [r for r in rows if r["scope"] == scope]
        counts = {v: sum(1 for r in mine if r["verdict"] == v) for v in ("PASS", "FAIL", "SKIP")}
        title = "Release checks for 1.20.1"
        lines += [f"{title}: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['SKIP']} SKIP", ""]
        lines += [" | ".join((r["verdict"], r["row"], r["id"], r["what"], re.sub(r"\s+", " ", r["measured"])[:400])) for r in mine]
        lines.append("")
    if not done:
        lines.append(f"STILL RUNNING: {len(rows)} of {len(CHECKS)} checks done. If QGIS has closed, it stopped at the next check.")
    lines.append(f"Pictures for a person to look at: {os.path.join(results_dir, 'state_screens')}")
    with open(os.path.join(results_dir, "STATE_CHECKS.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(results_dir, "state_checks.json"), "w", encoding="utf-8") as fh:
        json.dump({"head": head, "checks": rows}, fh, indent=1)
