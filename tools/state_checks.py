"""State checks for the 1.20.1 test build (owner's plan, 2027-01-02): run inside QGIS on the PC, with the Cartogen plugin, and no model and no agent.

Each check does one thing through the plugin's own code and then measures the result directly: a file on disk and its size, a layout's map extent against
the layer's, a note inside the saved .qgz, a dialog that opens on a real mouse click, a window's width, the brightness of a window's picture. The same
build gives the same answer every run. Nothing here judges a screenshot by eye: the pictures saved next to the results are for a person to look at.

Scope: a check marked 1.20.1 must pass for the release; one marked 1.21 is a UI polish row moved to 1.21 by the owner, reported on its own line.

Run: tools/state_checks_start.py (qgis --code), which RUN_STATE_CHECKS.bat starts. Writes <package>/results/STATE_CHECKS.txt (one line per check),
state_checks.json and state_screens/*.png, then closes QGIS."""
import json
import os
import platform
import re
import tempfile
import time
import traceback
import zipfile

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


@check("C47A.page_map_needs_a_layout", "C47A", "1.20.1", "'an A3 landscape map ... with the sources ... as PDF' can only be met by a print layout")
def _page_map():
    from cartogen_ai.core.agent import output_router, task_matcher
    query = "Make an A3 landscape map of the districts with the sources OpenStreetMap, OCHA via HDX and WorldPop, and export it as PDF."
    contract = task_matcher.output_contract({"id": "t", "out": "layout", "tools": []}, query)
    ok = contract["render"] == ["create_print_layout"] and not output_router.satisfied(contract, ["print_map"])
    return ok, f"render={contract['render']}, format={contract.get('format')}"


@check("C53A.change_opens_the_picker", "C53A", "1.20.1", "a real mouse click on Change opens the layer picker; unticking the Old copy leaves the Boundaries one")
def _change():
    fresh_project()
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import Qt, QTimer
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication
    root = QgsProject.instance().layerTreeRoot()
    ids = {}
    for group in ("Boundaries", "Old"):
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=n:integer", "Jordan ADM1", "memory")
        QgsProject.instance().addMapLayer(layer, False)
        (root.findGroup(group) or root.addGroup(group)).addLayer(layer)
        ids[group] = layer.id()
    d = dock()
    if d is None:
        return False, "the Cartogen panel could not be opened"
    d.show()
    d.raise_()
    d.refresh_context_row()
    pump(500)
    seen = {}

    def act():
        modal = QApplication.activeModalWidget()
        seen["dialog"] = type(modal).__name__ if modal else None
        if modal is not None and hasattr(modal, "_checkboxes"):
            grab(modal, "C53A_picker")
            box = modal._checkboxes.get(ids["Old"])
            if box is not None:
                box.setChecked(False)
            modal.accept()
        elif modal is not None:
            modal.reject()
    QTimer.singleShot(1200, act)
    change = d.context_row.change
    import cartogen_ai.core.ui.chat_tab_widget as ctw
    said, original_log = [], ctw.log_event
    ctw.log_event = lambda event, **kw: (said.append(kw.get("status")) if event == "context_picker" else None, original_log(event, **kw))[1]
    QTest.mouseClick(change, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, change.rect().center())
    try:
        pump(2500, until=lambda: "dialog" in seen)
        pump(400)
    finally:
        ctw.log_event = original_log
    row = d.context_row.summary.text()
    chosen = dict(getattr(d.chat_tab_widget, "_layer_context_selection", {}) or {})
    grab(d, "C53A_panel_after")
    ok = (seen.get("dialog") == "LayerContextPickerDialog" and chosen.get(ids["Old"]) is False and chosen.get(ids["Boundaries"]) is not False
          and "1 layer" in row)
    return ok, f"dialog={seen.get('dialog')}; picker log {said}; Old copy chosen={chosen.get(ids['Old'])}; context row now reads {row!r}; Change at {change.mapToGlobal(change.rect().center())}, visible={change.isVisible()}"


@check("C46A.note_is_in_the_saved_project", "C46A", "1.20.1", "a project note stored and then saved is inside the .qgz and the project is not marked changed")
def _note():
    fresh_project()
    from cartogen_ai.core.agent.tools.project_tools import save_project
    from qgis.core import QgsSettings
    QgsSettings().setValue("cartogen_ai/persist_project_memory", True)
    from cartogen_ai.core.agent.memory import SpatialMemoryManager
    manager = SpatialMemoryManager()
    districts_layer()
    manager.store_project_note("survey_team_base", "Mafraq")
    target = os.path.join(STATE["work"], "C46A_check.qgz")
    result = save_project(target, confirmed=True)
    from qgis.core import QgsProject
    dirty = QgsProject.instance().isDirty()
    inside = False
    if os.path.isfile(target):
        with zipfile.ZipFile(target) as z:
            inside = any("Mafraq" in z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".qgs"))
    return inside and not dirty, f"save={str(result)[:80]}; note inside the .qgz={inside}; project marked changed={dirty}"


# ---- 1.21 (UI polish rows the owner moved to 1.21): reported, not release blockers

@check("C56A.settings_narrowest", "C56A", "1.21", "the Settings window goes down to its minimum width with no sideways scroll bar")
def _settings_width():
    from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
    from qgis.PyQt.QtWidgets import QScrollArea
    w = CartogenAiSettingsDialog(dock())
    w.show()
    pump(300)
    w.resize(1, w.height())
    pump(300)
    bars = [a.horizontalScrollBar().isVisible() for a in w.findChildren(QScrollArea)]
    grab(w, "C56A_settings_narrowest")
    width = w.width()
    w.reject()
    return width == w.minimumWidth() and not any(bars), f"width {width} px (minimum {w.minimumWidth()}), sideways scroll bar shown={any(bars)}"


@check("C56B.night_windows_dark", "C56B", "1.21", "in Night Mapping, Settings, Connections, Memory and Layer sensitivity open dark")
def _night():
    from qgis.core import QgsApplication, QgsSettings
    from cartogen_ai.core.ui.connections_dialog import CartogenAiConnectionsDialog
    from cartogen_ai.core.ui.layer_sensitivity_dialog import LayerSensitivityDialog
    from cartogen_ai.core.ui.memory_dialog import CartogenAiMemoryDialog
    from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
    if "Night Mapping" not in QgsApplication.uiThemes():
        return None, "SKIP: this QGIS has no Night Mapping theme"
    settings = QgsSettings()
    before = settings.value("UI/UITheme", "default")
    settings.setValue("UI/UITheme", "Night Mapping")
    QgsApplication.setUITheme("Night Mapping")
    pump(500)
    d = dock()
    found = {}
    try:
        for name, make in (("Settings", lambda: CartogenAiSettingsDialog(d)), ("Connections", lambda: CartogenAiConnectionsDialog(d)),
                           ("Memory", lambda: CartogenAiMemoryDialog(d)), ("Layer sensitivity", lambda: LayerSensitivityDialog(d))):
            w = make()
            w.show()
            pump(400)
            found[name] = round(grab(w, "C56B_" + name.replace(" ", "_")) or 1.0, 2)
            w.reject()
    finally:
        settings.setValue("UI/UITheme", before)
        QgsApplication.setUITheme(str(before or "default"))
        pump(300)
    return all(v < 0.4 for v in found.values()), f"brightness (0 dark, 1 light): {found}"


@check("C54A.load_card_geometry_line", "C54A", "1.21", "a layer loaded from a file gets a card with its geometry and coordinate system line")
def _load_card():
    fresh_project()
    from cartogen_ai.core.agent import receipt as rc
    from cartogen_ai.core.ui import result_model as rm
    path = os.path.join(STATE["work"], "districts.gpkg")
    if not os.path.isfile(path):
        districts_layer()
        fresh_project()
    from qgis.core import QgsProject, QgsVectorLayer
    layer = QgsVectorLayer(path, "districts", "ogr")
    QgsProject.instance().addMapLayer(layer)
    built = rc.build_receipt("add_layer_from_path", {"file_path": path}, {"success": True, "layer_name": "districts"}, new_layer_ok=True)
    checked = rc.verify_receipt(built, rc.qgis_lookup, existing_ids=set())
    lines = [text for _kind, text in rm.lines(checked)] if checked else []
    return any(t.startswith("Geometry:") for t in lines), f"card lines: {lines[:6]}"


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
    for scope in ("1.20.1", "1.21"):
        mine = [r for r in rows if r["scope"] == scope]
        counts = {v: sum(1 for r in mine if r["verdict"] == v) for v in ("PASS", "FAIL", "SKIP")}
        title = "Release checks for 1.20.1" if scope == "1.20.1" else "UI polish moved to 1.21 (not release blockers)"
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
