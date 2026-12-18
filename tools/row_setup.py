"""Row setup for the computer-use smoke run (PLAN-093): a SCRIPT does everything about a row that is files, projects and settings; the tester only clicks inside the Cartogen AI plugin and judges what it sees.

Why (PC runs of 2026-12-17, Haiku in the Claude desktop app): of 82 rows the first 9 gave 2 PASS, 6 PARTIAL, 1 FAIL and 1 SKIP, and almost every PARTIAL was a step the screen tool blocks on purpose:
typing a long path (File > Save As, a load line in the console, a path inside a chat prompt), a double-click in File Explorer, restarting QGIS, opening another program. The cards had never been run end
to end on Windows before they were handed over. Now, before each row, `apply()` (inside the running QGIS, by the watcher in tools/smoke_watch.py):
  1. makes the row's private copy of the test files in a SHORT folder (<short root>\\<row code>, for example C:\\rc21test\\C1), so a path typed into a chat prompt is about 30 characters;
  2. starts the row's project (new and empty, or a copy of smoke_start.qgz), loads the layers the card used to tell the tester to add by hand, fixes a missing CRS, and SAVES it into results\\outputs\\<row>
     (the plugin writes its own tool record next to a saved project);
  3. empties the chat (New chat), resets the settings the row needs reset, and writes the card with a plain list of what was done.
After the row (`finish()`), it lists the files the row made (name, size, first bytes) into the row's evidence, so a step like "check the file exists in File Explorer" needs no Explorer.
The QGIS half imports qgis lazily; everything else here is pure and tested offline (tests/test_row_setup.py). NOT yet run on Windows: the QGIS half is exercised by tests/test_row_setup_live.py in CI (Linux, QGIS 4.2.2)."""
import contextlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

WIN_ROOT = "C:\\rc21test"
DATA = "smoke_data.gpkg"
NET = "smoke_network.gpkg"
PERSONA_KEYS = ("cartogen_ai/onboarding_completed", "cartogen_ai/user_profile", "cartogen_ai/persona_primary", "cartogen_ai/persona_secondary")
SETUP_REQUEST = "SETUP_REQUEST.json"      # written by the autopilot runner: "set this row up now"
SETUP_DONE = "SETUP_DONE.json"            # the watcher's answer
ACTIVE_ROW = "ACTIVE_ROW.json"            # the row the watcher has set up and that has no result line yet
HARNESS_MODE = "AUTOPILOT_MODE"           # exists while the autopilot drives the rows: the watcher then sets up only on request
REDO_ROW = "REDO_ROW.txt"               # results/REDO_ROW.txt holding a row code or id (B5): the driver forgets that row's result and sets it up again, with no hand step
SHORT_RESULT = "RESULT.txt"               # a tester without a file tool for results\\RESULTS_GUI.csv writes one line here: STATUS | note | observations
SHORT_CARD = "CARD.md"                    # the card of the row that is open now, always at this one short path


def vec(file, layer=None, name=None):
    return {"kind": "vector", "file": file, "layer": layer, "name": name or layer or Path(file).stem}


def ras(file, name=None):
    return {"kind": "raster", "file": file, "name": name or Path(file).stem}


def gpkg(file, layer, name=None):
    """A layer of smoke_data.gpkg or smoke_network.gpkg."""
    return vec(file, layer, name)


def data(name):
    return gpkg(DATA, name)


def net(name):
    return gpkg(NET, name)


DEM = ras("smoke_dem.tif")
EVENTS = {"kind": "csv_xy", "file": "smoke_events.csv", "name": "smoke_events", "x": "lon", "y": "lat", "crs": "EPSG:4326"}

# row id -> what the script does. Keys: project 'empty' (default) or 'start' (a copy of smoke_start.qgz); layers; crs {layer name: EPSG}; profiles (copy cartogen_profiles next to the project);
# scratch (an empty GeoPackage layer: name, from the layer, fields); reset (settings groups put back before the row); after (put back after the row); render ('layout_check': run the layout script
# and show its pages in a viewer window, which is how a screen-only tester looks at them); note (extra sentence for the card).
SETUP = {
    "A1-layout-script": {"render": "layout_check"},
    "B1-routing-plain": {"project": "start"}, "B2-routing-places-data": {"project": "start"}, "D3-coverage-sitrep-jiaf": {"project": "start"},
    "E1-protection-lineage": {"project": "start"}, "E5-raster-styling": {"project": "start"}, "E6-terrain-flood-engineering": {"project": "start"},
    "F2-fetch-card": {"project": "start"}, "F4-new-chat": {"project": "start"}, "W1-gate-on": {"project": "start"}, "W2-gate-fetch": {"project": "start"},
    "W4-report": {"project": "start"}, "W5-hdx-ranked": {"project": "start"}, "W9-import-good": {"project": "start"}, "W11-import-egress": {"project": "start"},
    "E4-exports": {"project": "start", "layers": [{"kind": "mesh", "file": "smoke_mesh.2dm", "name": "smoke_mesh"}, data("smoke_points")]},
    "B5-chat-formatting": {"layers": [data("smoke_points"), data("smoke_hubs")]},
    "B6-mesh-to-raster": {"layers": [{"kind": "mesh", "file": "smoke_mesh.2dm", "name": "smoke_mesh"}], "crs": {"smoke_mesh": "EPSG:32636"}},
    "V2-stop": {"layers": [data("smoke_boundary"), data("smoke_points")]},
    "V3-contour": {"layers": [ras("smoke_dem.tif", "dem")]},
    "V4-animate": {"layers": [EVENTS]},
    "V5-profile": {"layers": [ras("smoke_dem.tif", "dem"), net("smoke_roads")]},
    "V6-charts": {"layers": [data("smoke_admin")]}, "V7-merge": {"layers": [data("smoke_points"), data("smoke_hubs")]}, "V8-raster": {"layers": [data("smoke_admin")]},
    "V9-undo-field": {"layers": [data("smoke_points")]},
    "C2-vertex-editing": {"layers": [net("smoke_bendy_roads"), data("smoke_points")]},
    "C3-parts-and-rings": {"layers": [data("smoke_admin")]},
    "C4-line-editing": {"layers": [net("smoke_bendy_roads")]},
    "C5-copy-features": {"layers": [data("smoke_admin"), net("smoke_roads")], "select": {"layer": "smoke_admin", "n": 3}, "scratch": {"name": "admin_copy", "like": "smoke_admin", "fields": [("admin_name", "string"), ("population", "integer")]}},
    "C6-identify-at-point": {"layers": [data("smoke_admin"), data("smoke_zones"), net("smoke_points_4326")]},
    "C7-field-rules": {"layers": [data("smoke_admin")]}, "C8-table-and-map-display": {"layers": [data("smoke_admin")]}, "C11-project-coordinates-and-decorations": {"layers": [data("smoke_admin")]},
    "C9-renderers": {"layers": [data("smoke_admin"), data("smoke_zones"), net("smoke_roads")]},
    "C10-raster-inspection": {"layers": [ras("smoke_dem.tif", "smoke_dem"), ras("smoke_worldcover.asc")]},
    "C13-processing-batch": {"layers": [data("smoke_admin"), data("smoke_zones"), net("smoke_roads"), net("smoke_hubs_4326"), ras("smoke_dem.tif", "smoke_dem")]},
    "C14-in-place": {"layers": [net("smoke_bendy_roads")]},
    "C15-points-to-path-and-relief": {"layers": [net("smoke_hubs_4326"), ras("smoke_dem.tif", "dem")]},
    "C16-charts-and-file-info": {"layers": [data("smoke_zones"), ras("smoke_dem.tif", "dem")]},
    "C17-stac-load": {"layers": [data("smoke_admin")]},
    "R1-H1-persona-panel": {"reset": ["persona"], "after": ["persona"]},
    "C19-persona-request": {"after": ["persona"]},
    "C20-environment-looks": {"layers": [ras("smoke_worldcover.asc"), vec("smoke_change_classes.geojson"), vec("smoke_districts_cases.geojson")]},
    "C23-cluster-scan": {"layers": [vec("smoke_districts_cases.geojson")]}, "C25-public-health-look": {"layers": [vec("smoke_districts_cases.geojson")]},
    "C26-r2-routing": {"layers": [vec("smoke_districts_cases.geojson")]},
    "C27-geocode-protected": {"layers": [vec("smoke_clients.geojson"), vec("smoke_clinics.geojson")]},
    "C41-audit-safety": {"layers": [data("smoke_points")]},
    # C42 asks for a PostGIS layer, which this PC does not have; a GeoPackage layer is what the script sandbox copies just the same, and the script (not the tester) counts the features before and after.
    "C42-script-db-copy": {"layers": [data("smoke_points")], "count": "smoke_points"},
    "D4-network-access": {"layers": [net("smoke_roads"), net("smoke_facilities"), net("smoke_points_4326"), net("smoke_admin_dup"), ras("smoke_dem.tif", "smoke_dem")]},
    "D5-task-grid": {"layers": [vec("smoke_big_area.geojson"), data("smoke_admin")]},
    "E2-obfuscate": {"layers": [vec("smoke_multipoint.geojson"), data("smoke_admin"), net("smoke_points_4326")]},
    "E3-layout-model": {"layers": [data("smoke_admin"), data("smoke_zones"), ras("smoke_dem.tif", "smoke_dem"), net("smoke_roads")], "profiles": True},
}

# Text the card shows INSTEAD of the hand sheet's "START FROM" paragraph, and rewrites of steps that need the keyboard for a path (the second element must occur in the card, tests prove it).
DO_FIXES = {
    "C5-copy-features": [(r"Select three features of smoke_admin on the map\. ", "Three features of smoke_admin are already selected (the script did it; do not click on the map). ")],
    "C8-table-and-map-display": [(r"then right-click a feature and choose it", "then, with the Identify Features tool, click a district and right-click its entry in the results panel to choose the action")],
    "C42-script-db-copy": [(r"<name>", "smoke_points"),
                           (r"\(3\) Refresh the layer and check its feature count, in QGIS and in the database\.", "(3) send: How many features does smoke_points have now? (Do not open the table or the database yourself: the script counted the features before and counts them again after, and records both.)"),
                           (r"\(3\) the database table still has every row\.", "(3) the reply gives the same feature count as the number the script gave in the list above."),
                           (r"\(3\) the row count is unchanged\.", "(3) the count in the reply equals the script's count above.")],
    "A1-layout-script": [(None, ("The script has already run the layout check and shows its pages in the window titled 'Layout check pages' (Next and Previous buttons, one page picture at a time). Click through ALL pages and look at each: "
                                 "footer complete and inside the page, legend entries not cut, logo left of the title, sign-off readable, disclaimer not overlapping. The table of checks (L1 to L10) is in the box under the picture: "
                                 "any line starting FAIL decides the row, say which. Do not open the console, File Explorer or any .pdf. If the window is missing, give SKIP with the reason."))],
    "R1-H1-persona-panel": [(r"\(6\) reset the profile, start onboarding.*$", "(6) the profile was reset for you before this row: do step (6) FIRST, now: close and reopen Cartogen AI Settings, press Edit My Profile, choose the role 'Urban Planner' in the onboarding window, read the panel, then choose Primary yourself and change the role again; then do steps (1) to (5). Scroll the mouse wheel only over empty space (over a number box it changes the number). The script puts the persona back to the default after the row; you type nothing in the console.")],
    "C1-load-and-scripts": [(r"Replace <F> by the full path of 3_test_files \(with backslashes, e\.g\. [^)]*\)\.", "<F> is {files} (already filled in below)."),
                            (r"For step 6 you cannot use a browser.*$", "For step 6 you cannot use a browser or switch the internet off: the script lists the dashboard HTML file (name, size and its first lines, including the sentence that says it needs an internet connection) in the row's evidence after you finish, so you only note the file name the reply gives.")],
    "C16-charts-and-file-info": [(r"You cannot open a browser: for \(1\) and \(2\) check that the reply gives the path of a \.html file and that the file exists in File Explorer;", "You cannot open a browser: for (1) and (2) check that the reply gives the path of a .html file (the script lists the files the row made, with their sizes, in the evidence after you finish);")],
    "E4-exports": [(r"save the project and reopen it", "save the project (Ctrl+S), then Project > Close, then Project > Open Recent and click the first entry"),
                   (r" FOLDER NAME \(2026-12-16\):.*?copy 3_test_files to a NEW folder name such as 3_test_files_E4_<time> and use that\. ", " The files are already in a private copy ({files}). "),
                   (r"check the file exists, its size and its header, say that, and keep those steps Partial\.", "the script lists every file the row made (name, size, first bytes) in the evidence after you finish; judge those steps from the reply and the file list there and keep them Partial.")],
    "W13-environment": [(r"Restart QGIS before this row, or clear the CartogenAI log tab first \(right-click > Clear\), and ignore red lines from earlier rows", "The script has put a mark in the log at the start of this row, so only red lines after it count; ignore red lines from earlier rows")],
    "B5-chat-formatting": [(r"3\. Save the project, close QGIS, reopen the project, open the chat\.", "3. Save the project (Ctrl+S), then Project > Close, then Project > Open Recent and click the first entry (QGIS itself stays open: restarting it is not possible on screen), then open the chat."),
                           (r" LAYERS FIRST \(2026-12-16\):.*$", " smoke_points and smoke_hubs are already loaded. Ask 'list the layers in this project' only as a spare: it is answered locally and is not in the chat export.")],
    "C11-project-coordinates-and-decorations": [(r"then save the project, close it and open it again\.", "then save the project (Ctrl+S), then Project > Close, then Project > Open Recent and click the first entry.")],
    "C20-environment-looks": [(r"\(1\) in the console, load the inputs \(the package path is already filled in\):.*?  \(2\) from", "(1) the three input layers are already loaded; (2) from")],
    "C23-cluster-scan": [(r"\(1\) iface\.addVectorLayer\(r\"[^\"]+\", \"smoke_districts_cases\", \"ogr\"\)  \(2\)", "(1) smoke_districts_cases is already loaded; (2)")],
    "C25-public-health-look": [(r"\(1\) iface\.addVectorLayer\(r\"[^\"]+\", \"smoke_districts_cases\", \"ogr\"\)  then create", "(1) smoke_districts_cases is already loaded; create")],
    "D1-fetch-live": [(r" SAVE PATH \(2026-12-16\):.*?\(one run saved '[^']*'\)\. ", " ")],
    "W3-provenance": [(r"copy it into <PACKAGE>\\results\\outputs\\W3-provenance\\report\.md and look for", "look for")],
    "V6-charts": [(r" SAVE FIRST \(2026-12-16\):.*$", "")],
    "V8-raster": [(r" SAVE FIRST \(2026-12-16\):.*$", "")],
    "C7-field-rules": [(r"\(6\) save the project, close it and open it again\.", "(6) save the project (Ctrl+S), then Project > Close, then Project > Open Recent and click the first entry.")],
}


def code(row_id):
    """The short code of a row ('C11' for C11-project-coordinates-and-decorations): the folder name under the short root. Pure."""
    return str(row_id).split("-")[0]


def short_root(package, env=None, platform=sys.platform):
    """Where the row files live: a SHORT folder, because a path typed into a chat prompt or a dialog is what the screen tool blocks when it is long. CARTOGEN_SHORT_ROOT overrides; C:\\rc21test on Windows. Pure."""
    env = os.environ if env is None else env
    if env.get("CARTOGEN_SHORT_ROOT"):
        return env["CARTOGEN_SHORT_ROOT"]
    return WIN_ROOT if platform.startswith("win") else os.path.join(package, "results", "short")


def files_dir(root, row_id):
    return os.path.join(root, code(row_id))


def outputs_dir(package, row_id):
    return os.path.join(package, "results", "outputs", row_id)


def project_path(package, row_id):
    return os.path.join(outputs_dir(package, row_id), code(row_id) + ".qgz")


def spec_for(row_id):
    """The setup of a row: its table entry on top of the default (a new empty project, saved, fresh chat). Pure."""
    return {"project": "empty", "layers": [], "crs": {}, "profiles": False, "reset": [], "after": [], "render": "", **SETUP.get(row_id, {})}


def describe(row_id, files):
    """The plain list of what the script did for the row, for the top of its card. Pure."""
    spec = spec_for(row_id)
    lines = [f"A new project was started{' from a copy of smoke_start.qgz' if spec['project'] == 'start' else ' (empty)'} and SAVED, so the plugin's own tool record exists. You never save, copy or open anything by path.",
             f"The test files for this row are in your own private folder {files} (a fresh copy; other rows never see it). When a prompt needs a path, it starts with that folder.",
             "A new chat was started and evidence saving is on."]
    if spec["layers"]:
        lines.append("Already loaded: " + ", ".join(item["name"] for item in spec["layers"]) + (" (smoke_mesh was given CRS " + spec["crs"]["smoke_mesh"] + ")" if "smoke_mesh" in spec["crs"] else "") + ".")
    if spec.get("scratch"):
        lines.append(f"The empty scratch layer {spec['scratch']['name']} was made and loaded.")
    if spec["profiles"]:
        lines.append("cartogen_profiles\\smoke_cod.json was copied next to the saved project.")
    if spec["reset"]:
        lines.append("Settings put back before the row: " + ", ".join(spec["reset"]) + ".")
    if spec["render"]:
        lines.append("The layout check was run for you and its pages are shown in a window.")
    return lines


def adjust_do(row_id, text, files, key="do"):
    """The card's DO (or EXPECT / PASS ONLY IF) text with the steps that needed a typed path rewritten. A pattern of None replaces the whole DO text. Each rewrite is regex-matched; tests prove every
    pattern matches the built cards (in at least one of the three fields). Pure."""
    for pattern, template in DO_FIXES.get(row_id, []):
        repl = template.replace("{files}", files)
        if pattern is None:
            if key == "do":
                return repl
            continue
        text = re.sub(pattern, lambda m, r=repl: r, text, flags=re.S)
    return text


# ---- pure file work -------------------------------------------------------------------------------------------------------------------------------------------

def fresh_files(package, root, row_id):
    """A fresh private copy of 3_test_files in <root>\\<code>; a copy left by an earlier attempt is the contamination this prevents. Returns the folder. Plain files, no evidence folders."""
    target = files_dir(root, row_id)
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(os.path.join(package, "3_test_files"), target, ignore=shutil.ignore_patterns("cartogen_evidence"))
    return target


def file_report(folders, since, limit=60):
    """Text listing every file under `folders` made or changed since `since` (epoch seconds): name, size, first bytes (hex), and for .html the first lines. Pure apart from reading files."""
    lines, seen = [], set()
    for folder in folders:
        for base, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if d != "cartogen_evidence"]
            for name in sorted(names):
                path = os.path.join(base, name)
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                if stat.st_mtime < since or path in seen or name.lower().endswith((".qgz", ".qgs", ".qgz~", ".lock")):
                    continue
                seen.add(path)
                with open(path, "rb") as fh:
                    head = fh.read(16)
                entry = f"{path} | {stat.st_size} bytes | starts {head.hex(' ')}"
                if name.lower().endswith((".html", ".htm")):
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read(4000)
                    needs_net = [ln.strip()[:160] for ln in text.splitlines() if re.search(r"internet|online|offline|cdn", ln, re.I)][:3]
                    entry += " | html; lines about the internet: " + ("; ".join(needs_net) if needs_net else "none in the first 4000 characters")
                lines.append(entry)
                if len(lines) >= limit:
                    return "\n".join(lines) + "\n[cut]"
    return "\n".join(lines) if lines else "(the row made no files)"


def parse_short_result(text):
    """'STATUS | note | observations' (or two parts) -> (status, note, observations) or None. The tester writes this one line into <root>\\RESULT.txt. Pure."""
    parts = [p.strip() for p in str(text or "").strip().split("|", 2)]
    if len(parts) < 2 or parts[0].upper() not in ("PASS", "PARTIAL", "FAIL", "SKIP") or not parts[1]:
        return None
    return parts[0].upper(), " ".join(parts[1].split()), (parts[2] if len(parts) > 2 else "")


def next_row(cards, finished, only=()):
    """The first runnable card with no result line, in running order, or None. Pure."""
    for card in cards:
        if card.get("can_run") and card["id"] not in finished and (not only or card["id"] in only):
            return card
    return None


def drop_result(results, row_ids):
    """Removes the result lines of the given rows from RESULTS_GUI.csv (the old file is kept as RESULTS_GUI.csv.redo.bak) so a redone row is no longer 'finished'. Returns how many lines went. Pure apart from files."""
    import csv
    path = os.path.join(results, "RESULTS_GUI.csv")
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        fields, rows = reader.fieldnames, list(reader)
    keep = [r for r in rows if r.get("row") not in row_ids]
    if len(keep) == len(rows):
        return 0
    shutil.copyfile(path, path + ".redo.bak")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(keep)
    return len(rows) - len(keep)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# ---- QGIS half (imports qgis lazily; exercised by tests/test_row_setup_live.py) -----------------------------------------------------------------------------------------

def _layer(item, folder):
    """(layer, problem) for one table item, loaded from the row's private folder. Never raises."""
    from qgis.core import QgsMeshLayer, QgsRasterLayer, QgsVectorLayer
    path = os.path.join(folder, item["file"])
    kind = item["kind"]
    if not os.path.isfile(path):
        return None, f"{item['file']} is not in {folder}"
    if kind == "raster":
        layer = QgsRasterLayer(path, item["name"])
    elif kind == "mesh":
        layer = QgsMeshLayer(path, item["name"], "mdal")
    elif kind == "csv_xy":
        layer = QgsVectorLayer(f"{Path(path).as_uri()}?type=csv&delimiter=,&xField={item['x']}&yField={item['y']}&crs={item['crs']}&detectTypes=yes", item["name"], "delimitedtext")
    else:
        layer = QgsVectorLayer(f"{path}|layername={item['layer']}" if item.get("layer") else path, item["name"], "ogr")
    if not layer.isValid():
        return None, f"{item['name']} did not load from {item['file']}"
    return layer, ""


def _select(spec, project):
    """Selects the first n features of a loaded layer (clicking features on the map is a step the screen tool cannot do reliably). Returns a problem text or ''."""
    found = project.mapLayersByName(spec["layer"])
    if not found:
        return f"{spec['layer']} is not loaded, so its features cannot be selected"
    ids = [f.id() for f in found[0].getFeatures()][: spec["n"]]
    found[0].selectByIds(ids)
    return "" if len(ids) == spec["n"] else f"{spec['layer']} has only {len(ids)} features to select"


def _scratch(spec, folder, project):
    """The empty GeoPackage layer of row C5 (same geometry type and CRS as `like`), written into the row's folder and loaded. Returns a problem text or ''."""
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes
    like = project.mapLayersByName(spec["like"])
    if not like:
        return f"{spec['like']} is not loaded, so {spec['name']} cannot be made"
    src = like[0]
    geom = QgsWkbTypes.displayString(src.wkbType())
    fields = "".join(f"&field={n}:{t}" for n, t in spec["fields"])
    memory = QgsVectorLayer(f"{geom}?crs={src.crs().authid()}{fields}", spec["name"], "memory")
    path = os.path.join(folder, spec["name"] + ".gpkg")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = spec["name"]
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsCoordinateTransformContext(), options)
    if result[0] != QgsVectorFileWriter.WriterError.NoError:
        return f"{spec['name']} could not be written: {result[1]}"
    layer = QgsVectorLayer(f"{path}|layername={spec['name']}", spec["name"], "ogr")
    if not layer.isValid():
        return f"{spec['name']} did not load"
    project.addMapLayer(layer)
    return ""


def reset_settings(groups):
    from qgis.core import QgsSettings
    settings = QgsSettings()
    for group in groups:
        if group == "persona":
            for key in PERSONA_KEYS:
                settings.remove(key)


def plugin_ready():
    """True once the Cartogen AI plugin is running in this QGIS (the watcher starts a few seconds after QGIS; a row set up before that has no chat to empty)."""
    try:
        import qgis.utils as qu
        return "cartogen_ai_plugin" in qu.plugins
    except Exception:
        return False


def new_chat(iface=None):
    """Empties the chat of the Cartogen AI panel (opening the panel first when it does not exist yet). Returns '' or the reason it could not."""
    try:
        import qgis.utils as qu
        plugin = qu.plugins.get("cartogen_ai_plugin")
        if plugin is None:
            return "the Cartogen AI plugin is not running"
        if getattr(plugin, "dock_widget", None) is None:
            plugin.toggle_dock(True)
        plugin.dock_widget.chat_tab_widget.start_new_chat()
        return ""
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def apply(card, package, root, results, skip_render=False, iface=None):
    """Sets the row up inside the running QGIS. Returns {'row', 'ok', 'files', 'project', 'notes', 'problems', 'images', 'card'}. Never raises: a step that fails is a named problem on the card and in the log."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject
    row_id = card["id"]
    spec = spec_for(row_id)
    problems, images = [], []
    out = {"row": row_id, "ok": False, "files": "", "project": "", "notes": [], "problems": problems, "images": images, "card": ""}
    try:
        files = fresh_files(package, root, row_id)
    except OSError as e:
        problems.append(f"the private file copy could not be made: {e}")
        return out
    out["files"] = files
    project = QgsProject.instance()
    folder = outputs_dir(package, row_id)
    os.makedirs(folder, exist_ok=True)
    target = project_path(package, row_id)
    try:
        reset_settings(spec["reset"])
        project.clear()
        if spec["project"] == "start":
            start = os.path.join(files, "smoke_start.qgz")
            try:
                from qgis.utils import iface as gui           # in the running QGIS the canvas follows the project only when it is opened through the interface
            except ImportError:
                gui = None
            opened = gui.addProject(start) if gui is not None else project.read(start)
            if not opened:
                problems.append("smoke_start.qgz could not be opened")
        if not project.crs().isValid():
            project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        with contextlib.suppress(Exception):
            from qgis.core import QgsMessageLog
            QgsMessageLog.logMessage(f"=== row {row_id} starts: log lines before this belong to earlier rows ===", "CartogenSmoke")
        for item in spec["layers"]:
            layer, problem = _layer(item, files)
            if layer is None:
                problems.append(problem)
                continue
            if item["name"] in spec["crs"]:
                layer.setCrs(QgsCoordinateReferenceSystem(spec["crs"][item["name"]]))
            project.addMapLayer(layer)
        if spec.get("select"):
            problem = _select(spec["select"], project)
            if problem:
                problems.append(problem)
        if spec.get("scratch"):
            problem = _scratch(spec["scratch"], files, project)
            if problem:
                problems.append(problem)
        if spec["profiles"]:
            source = os.path.join(files, "cartogen_profiles")
            if os.path.isdir(source):
                shutil.copytree(source, os.path.join(folder, "cartogen_profiles"), dirs_exist_ok=True)
            else:
                problems.append("cartogen_profiles is missing from the test files")
        if not project.write(target):
            problems.append(f"the project could not be saved to {target}")
        else:
            out["project"] = target
        with contextlib.suppress(Exception):
            from qgis.PyQt.QtWidgets import QApplication
            QApplication.processEvents()
    except Exception as e:
        problems.append(f"{type(e).__name__}: {e}")
    reason = new_chat(iface)
    if reason:
        problems.append(f"the chat could not be emptied ({reason})")
    if spec["render"] and not skip_render:
        images.extend(show_layout_pages(package, row_id, problems))
    out["notes"] = describe(row_id, files)
    if spec.get("count"):
        out["notes"].append(_count_note(row_id, spec["count"], results, "before"))
    out["ok"] = not problems
    out["card"] = card_with_setup(card, package, problems, root, extra=out["notes"][-1:] if spec.get("count") else ())
    return out


def _feature_count(name):
    """Features of the loaded layer called `name` as its own provider reports them (None when it is not loaded)."""
    from qgis.core import QgsProject
    found = QgsProject.instance().mapLayersByName(name)
    return found[0].dataProvider().featureCount() if found else None


def _count_note(row_id, name, results, when):
    """Counts the layer's features, writes the number into the row's evidence (feature_counts.txt) and returns the sentence for the card. The tester never opens a database."""
    n = _feature_count(name)
    folder = os.path.join(results, "evidence", row_id)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "feature_counts.txt"), "a", encoding="utf-8") as fh:
        fh.write(f"{when}: {name} has {n} features\n")
    return f"The script counted {n} features in {name} before the test (and counts them again afterwards)."


def card_with_setup(card, package, problems, root=None, extra=()):
    """The card text the tester reads (the card already starts with what the script did), plus what the script could NOT do. Pure given smoke_cards (imported here to avoid a cycle at import time)."""
    import smoke_cards
    text = smoke_cards.fill(smoke_cards.card_text(card), package, root=root)
    for line in extra:
        text = text.replace("\n\nDO:", f"\n- {line}\n\nDO:", 1)
    if problems:
        text += "\nTHE SCRIPT COULD NOT DO: " + "; ".join(problems) + ". If a step of the card depends on that, write SKIP with these words instead of working around it.\n"
    return text + "\nWhen you are done write ONE line into " + os.path.join(root or short_root(package), SHORT_RESULT) + " in the form:  STATUS | note | what you did and saw   (STATUS is PASS, PARTIAL, FAIL or SKIP). Then wait: the next card appears in " + os.path.join(root or short_root(package), SHORT_CARD) + " in about 30 seconds.\n"


def show_layout_pages(package, row_id, problems):
    """Runs the layout check script in this QGIS (the way its console line did) and shows its page pictures in a window with Next and Previous. Returns the picture paths."""
    out_dir = outputs_dir(package, row_id)
    script = os.path.join(package, "2_layout_check", "layout_check_script.py")
    try:
        os.environ["CARTOGEN_LAYOUT_CHECK_DIR"] = out_dir
        ns = {"__name__": "autopilot_step"}
        with open(script, encoding="utf-8") as fh:
            exec(compile(fh.read(), script, "exec"), ns)       # noqa: S102 - the package's own script, the same thing the card used to have typed
        ns["run"](quiet=True)
    except Exception as e:
        problems.append(f"the layout check script failed: {type(e).__name__}: {e}")
    try:
        with open(os.path.join(out_dir, "layout_check.txt"), encoding="utf-8") as fh:
            table = fh.read()
    except OSError:
        table = "layout_check.txt was not written"
    pngs = sorted(str(p) for p in Path(out_dir).glob("*.png"))
    if not pngs:
        problems.append("the layout check wrote no page pictures")
        return []
    _open_viewer(pngs, table)
    return pngs


_VIEWERS = []


def _open_viewer(pngs, table):
    """A plain non-modal window: one page picture, Previous / Next, the check table underneath. A screen-only tester can click it and its screenshot shows the page."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QPixmap
    from qgis.PyQt.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout
    dialog = QDialog()
    dialog.setWindowTitle("Layout check pages")
    dialog.resize(900, 760)
    picture, caption = QLabel(), QLabel()
    picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
    box = QPlainTextEdit(table)
    box.setReadOnly(True)
    box.setMaximumHeight(170)
    state = {"i": 0}
    previous, following = QPushButton("Previous page"), QPushButton("Next page")

    def show():
        pixmap = QPixmap(pngs[state["i"]])
        picture.setPixmap(pixmap.scaled(860, 520, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        caption.setText(f"Page {state['i'] + 1} of {len(pngs)}: {os.path.basename(pngs[state['i']])}")

    def step(delta):
        state["i"] = (state["i"] + delta) % len(pngs)
        show()
    previous.clicked.connect(lambda: step(-1))
    following.clicked.connect(lambda: step(1))
    buttons = QHBoxLayout()
    buttons.addWidget(previous)
    buttons.addWidget(following)
    layout = QVBoxLayout(dialog)
    for widget in (caption, picture):
        layout.addWidget(widget)
    layout.addLayout(buttons)
    layout.addWidget(box)
    show()
    dialog.show()
    _VIEWERS.append(dialog)


def close_viewers():
    for dialog in _VIEWERS:
        with contextlib.suppress(Exception):
            dialog.close()
    _VIEWERS.clear()


def finish(card, package, root, results, started):
    """After the row (its evidence is taken): the files it made go into the row's evidence, the 'after' settings are put back, viewer windows closed. Returns the text written."""
    row_id = card["id"]
    spec = spec_for(row_id)
    report = file_report([outputs_dir(package, row_id), files_dir(root, row_id)], started - 2)
    folder = os.path.join(results, "evidence", row_id)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "files_made.txt"), "w", encoding="utf-8") as fh:
        fh.write(report + "\n")
    if spec.get("count"):
        with contextlib.suppress(Exception):
            _count_note(row_id, spec["count"], results, "after")
    with contextlib.suppress(Exception):
        reset_settings(spec["after"])
    close_viewers()
    return report


def now():
    return time.time()
