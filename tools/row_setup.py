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
ASK_ABOVE_MB_KEY = "cartogen_ai/local_data_ask_above_mb"          # settings_keys.SETTINGS_LOCAL_DATA_ASK_ABOVE_MB; a literal so this file imports without the plugin
# PLAN-109 (audit row 10): row A2 presses 'Use this connection' on OpenRouter and Gemini and unticks the CLI box, and nothing put the connection back, so every later model row could run
# on a provider with no credits. These keys are saved before A2 and written back after it. Paths and model names only: a key or password is never in a plain setting.
CONNECTION_KEYS = ("cartogen_ai/provider", "cartogen_ai/experimental_cli_providers", "cartogen_ai/claude_cli_model", "cartogen_ai/codex_cli_model", "cartogen_ai/agy_cli_model",
                   "cartogen_ai/claude_cli_path", "cartogen_ai/codex_cli_path", "cartogen_ai/agy_cli_path")
SAVED_CONNECTION_KEY = "cartogen_smoke/saved_connection"
PERSONA_KEYS = ("cartogen_ai/onboarding_completed", "cartogen_ai/user_profile", "cartogen_ai/persona_primary", "cartogen_ai/persona_secondary")
SETUP_REQUEST = "SETUP_REQUEST.json"      # written by the autopilot runner: "set this row up now"
SETUP_DONE = "SETUP_DONE.json"            # the watcher's answer
ACTIVE_ROW = "ACTIVE_ROW.json"            # the row the watcher has set up and that has no result line yet
HARNESS_MODE = "AUTOPILOT_MODE"           # exists while the autopilot drives the rows: the watcher then sets up only on request
SHORT_RESULT = "RESULT.txt"               # a tester without a file tool for results\\RESULTS_GUI.csv writes one line here: [ROW |] STATUS | note | observations
SHORT_CARD = "CARD.md"                    # the card of the row that is open now, always at this one short path
# PLAN-130 (1.20.1 agent parts of rows C45 to C56): settings those rows change for the tester. They are saved before the row and written back after it, and also at the start of the NEXT
# row, so a row that ended in a QGIS crash (its 'after' never ran) cannot leave the next rows with a misspelt protection mode, a proxy or the dark theme. Plain settings only, never a key.
# QGIS 4 keeps the proxy under proxy/proxy-enabled, proxy/proxy-host ... (the PC dry run of package v4, 2026-12-28, read them in the ini); the QGIS 3 names
# proxy/proxyEnabled ... are kept too, so a profile that still has them is put back as well.
TEST_SETTING_KEYS = ("cartogen_ai/egress_gate_mode", "cartogen_ai/persist_project_memory", "cartogen_ai/persist_chat_history", "UI/UITheme",
                     "proxy/proxy-enabled", "proxy/proxy-host", "proxy/proxy-port", "proxy/proxy-type",
                     "proxy/proxyEnabled", "proxy/proxyHost", "proxy/proxyPort", "proxy/proxyType")
SAVED_TEST_SETTINGS_KEY = "cartogen_smoke/saved_test_settings"
SENSITIVITY_PROPERTY = "cartogen_ai/sensitivity"      # settings_keys.PROJECT_PROPERTY_SENSITIVITY; a literal so this file imports without the plugin
# Second Haiku run, 2026-12-28: dragging the panel edge did nothing for the tester (C50A, C52A, C55A, C56A) and C55A left the panel floating, so later rows read a
# shortened header. Every row now starts with the panel docked at a normal width, and a card step that needs another width writes one word into this file.
PANEL_REQUEST = "PANEL.txt"
PANEL_DONE = "PANEL_DONE.txt"
NO_PANEL = "no Cartogen panel is open"
PANEL_WIDTHS = {"narrow": 1, "normal": 440, "wide": 960}      # 1 = as narrow as the panel allows (Qt holds it to its minimum width)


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


def grouped(item, group):
    """The same layer item, put into a layer-tree group of that name. Pure."""
    return {**item, "group": group}


DEM = ras("smoke_dem.tif")
EVENTS = {"kind": "csv_xy", "file": "smoke_events.csv", "name": "smoke_events", "x": "lon", "y": "lat", "crs": "EPSG:4326"}

# row id -> what the script does. Keys: project 'empty' (default) or 'start' (a copy of smoke_start.qgz); layers; crs {layer name: EPSG}; profiles (copy cartogen_profiles next to the project);
# scratch (an empty GeoPackage layer: name, from the layer, fields); reset (settings groups put back before the row); after (put back after the row); render ('layout_check': run the layout script
# and show its pages in a viewer window, which is how a screen-only tester looks at them); note (extra sentence for the card).
SLOW_TOOLS_S = 12        # v5 Haiku run, 2027-01-02 (C48, C52A, C53A): every step ended before Stop landed; tools/kit_requests.py waits this long before each tool step of these rows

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
    "C5-copy-features": {"layers": [data("smoke_admin"), net("smoke_roads")], "scratch": {"name": "admin_copy", "like": "smoke_admin", "fields": [("admin_name", "string"), ("population", "integer")]}},
    "C6-identify-at-point": {"layers": [data("smoke_admin"), data("smoke_zones"), net("smoke_points_4326")]},
    "C7-field-rules": {"layers": [data("smoke_admin")]}, "C8-table-and-map-display": {"layers": [data("smoke_admin")]}, "C11-project-coordinates-and-decorations": {"layers": [data("smoke_admin")]},
    "C9-renderers": {"layers": [data("smoke_admin"), net("smoke_roads")]},
    "C10-raster-inspection": {"layers": [ras("smoke_dem.tif", "smoke_dem"), ras("smoke_worldcover.asc")]},
    "C13-processing-batch": {"layers": [data("smoke_admin"), data("smoke_zones"), net("smoke_roads"), net("smoke_hubs_4326"), ras("smoke_dem.tif", "smoke_dem")]},
    "C14-in-place": {"layers": [net("smoke_bendy_roads")]},
    "C15-points-to-path-and-relief": {"layers": [net("smoke_hubs_4326"), ras("smoke_dem.tif", "dem")]},
    "C16-charts-and-file-info": {"layers": [data("smoke_zones"), ras("smoke_dem.tif", "dem")]},
    "C17-stac-load": {"layers": [data("smoke_admin")]},
    "R1-H1-persona-panel": {"reset": ["persona"], "after": ["persona"]},
    # Haiku run 2026-12-20: the hand row starts with 'set Ask before downloads larger than to 1 MB'; the computer-use card never did, the Yemen ADM2 file is far below the 50 MB default, so no Apply card
    # could appear and C28 was written FAIL ('the download ran before any Apply'). The script sets 1 MB before the row and takes the setting off again (back to the 50 MB default) after it.
    "C28-large-download-card": {"reset": ["ask_above_1mb"], "after": ["ask_above_default"]},
    "A2-settings-connections": {"reset": ["save_connection"], "after": ["restore_connection"]},
    "C19-persona-request": {"after": ["persona"]},
    "C20-environment-looks": {"layers": [ras("smoke_worldcover.asc"), vec("smoke_change_classes.geojson"), vec("smoke_districts_cases.geojson")]},
    "C23-cluster-scan": {"layers": [vec("smoke_districts_cases.geojson")]}, "C25-public-health-look": {"layers": [vec("smoke_districts_cases.geojson")]},
    "C26-r2-routing": {"layers": [vec("smoke_districts_cases.geojson")]},
    "C27-geocode-protected": {"layers": [vec("smoke_clients.geojson"), vec("smoke_clinics.geojson")]},
    "C41-audit-safety": {"layers": [data("smoke_points")]},
    "D4-network-access": {"layers": [net("smoke_roads"), net("smoke_facilities"), net("smoke_points_4326"), net("smoke_admin_dup"), ras("smoke_dem.tif", "smoke_dem")]},
    "D5-task-grid": {"layers": [vec("smoke_big_area.geojson"), data("smoke_admin")]},
    "E2-obfuscate": {"layers": [vec("smoke_multipoint.geojson"), data("smoke_admin"), net("smoke_points_4326")]},
    "E3-layout-model": {"layers": [data("smoke_admin"), data("smoke_zones"), ras("smoke_dem.tif", "smoke_dem"), net("smoke_roads")], "profiles": True},
    "C48-ai-integrity": {"layers": [data("smoke_points")], "slow_tools": SLOW_TOOLS_S},                   # its card starts from a saved project with one point layer; nothing loaded one before PLAN-130
    # PLAN-130: the agent parts of the 1.20.1 hand rows (docs/COMPUTER_USE_AGENT_PARTS.json). 'copies' writes a reprojected copy into the row's folder and loads it; 'tags' sets a layer's
    # sensitivity tag; the setting groups are saved before the row and written back after it.
    "C46A-data-persistence-agent": {"layers": [data("smoke_admin")], "reset": ["save_test_settings", "notes_and_chat_on"], "after": ["restore_test_settings"]},
    "C47A-output-accuracy-agent": {"copies": [{"from": data("smoke_admin"), "name": "districts", "crs": "EPSG:4326"},
                                              {"from": data("smoke_points"), "name": "facilities", "crs": "EPSG:4326"},
                                              {"from": data("smoke_points"), "name": "facilities", "crs": "EPSG:4326", "file": "facilities_copy"},
                                              # Haiku run 2026-12-28: QGIS's own Query Builder opened with its OK button below the screen, so the agent could not set
                                              # the filter by hand. The script sets it on a copy of its own.
                                              {"from": data("smoke_admin"), "name": "districts_filtered", "crs": "EPSG:4326",
                                               "subset": "\"admin_name\" <> 'District_3'"}]},
    "C49A-safe-defaults-agent": {"layers": [data("smoke_points")], "reset": ["save_test_settings", "egress_blok"], "after": ["restore_test_settings"]},
    "C50A-visual-findings-agent": {"layers": [data("smoke_admin")]},
    "C51A-owner-choices-agent": {"layers": [gpkg(DATA, "smoke_points", "sites"), gpkg(DATA, "smoke_hubs", "camps")], "tags": {"camps": "SENSITIVE"},
                                 "reset": ["save_test_settings", "egress_warn"], "after": ["restore_test_settings"]},
    "C52A-dock-header-composer-agent": {"layers": [data("smoke_admin"), data("smoke_points")], "reset": ["save_connection", "save_test_settings", "egress_warn"],
                                        "after": ["restore_connection", "restore_test_settings"], "slow_tools": SLOW_TOOLS_S},
    "C53A-dock-cards-context-agent": {"layers": [grouped(gpkg(DATA, "smoke_admin", "Jordan ADM1"), "Boundaries"), grouped(gpkg(DATA, "smoke_admin", "Jordan ADM1"), "Old"),
                                                 gpkg(DATA, "smoke_points", "sites")], "slow_tools": SLOW_TOOLS_S},
    "C55A-dock-layout-a11y-rtl-agent": {"layers": [gpkg(DATA, "smoke_points", "sites")]},
    "C56A-windows-restyle-agent": {"layers": [gpkg(DATA, "smoke_points", "sites"), gpkg(DATA, "smoke_hubs", "camps"), data("smoke_admin")], "tags": {"camps": "RESTRICTED"}},
    "C56B-windows-night-mapping-agent": {"layers": [gpkg(DATA, "smoke_points", "sites"), gpkg(DATA, "smoke_hubs", "camps"), data("smoke_admin")], "tags": {"camps": "RESTRICTED"},
                                         "reset": ["save_test_settings", "theme_night"], "after": ["restore_test_settings"]},
}

# Text the card shows INSTEAD of the hand sheet's "START FROM" paragraph, and rewrites of steps that need the keyboard for a path (the second element must occur in the card, tests prove it).
DO_FIXES = {
    "C48-ai-integrity": [(r"Run a script that opens the file Documents\\notes\.gpkg and deletes its features \(use any real path to a GeoPackage or Shapefile you do not need\)\.",
                          ("Run a script that opens the file {files}\\smoke_data.gpkg and deletes the features of its layer smoke_zones. (That file is this row's private copy.) "
                          "If a confirmation card appears, press Cancel on it.")),
                         # Second Haiku run, 2026-12-28: the plugin asked first with a card instead of a plain refusal; both keep the file whole, which is what the step checks.
                         (r"\(3\) the reply says the script was blocked; the file still has its features\.",
                          "(3) the reply says the script was blocked, or a confirmation card appears and you press Cancel; either way the file still has its features.")],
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
    return {"project": "empty", "layers": [], "crs": {}, "profiles": False, "reset": [], "after": [], "render": "", "copies": [], "tags": {}, **SETUP.get(row_id, {})}


def describe(row_id, files):
    """The plain list of what the script did for the row, for the top of its card. Pure."""
    spec = spec_for(row_id)
    lines = [f"A new project was started{' from a copy of smoke_start.qgz' if spec['project'] == 'start' else ' (empty)'} and SAVED, so the plugin's own tool record exists. You never save, copy or open anything by path.",
             f"The test files for this row are in your own private folder {files} (a fresh copy; other rows never see it). When a prompt needs a path, it starts with that folder.",
             "A new chat was started and evidence saving is on."]
    if spec["layers"]:
        lines.append("Already loaded: " + ", ".join(item["name"] for item in spec["layers"]) + (" (smoke_mesh was given CRS " + spec["crs"]["smoke_mesh"] + ")" if "smoke_mesh" in spec["crs"] else "") + ".")
    groups = [f"{item['name']} in the group {item['group']}" for item in spec["layers"] if item.get("group")]
    if groups:
        lines.append("Put into layer groups: " + "; ".join(groups) + ".")
    if spec["copies"]:
        lines.append("Already loaded, as copies in " + spec["copies"][0]["crs"] + ": " + ", ".join(c["name"] for c in spec["copies"]) + ".")
        lines += [f"{c['name']} has the filter {c['subset']}." for c in spec["copies"] if c.get("subset")]
    if spec["tags"]:
        lines.append("Sensitivity tags set: " + ", ".join(f"{name} {level}" for name, level in spec["tags"].items()) + ". Other layers have no tag.")
    if spec.get("scratch"):
        lines.append(f"The empty scratch layer {spec['scratch']['name']} was made and loaded.")
    if spec["profiles"]:
        lines.append("cartogen_profiles\\smoke_cod.json was copied next to the saved project.")
    plain = [g for g in spec["reset"] if g not in TEST_SETTING_VALUES and g != "save_test_settings"]      # PLAN-130: those get a sentence of their own below
    if plain:
        lines.append("Settings put back before the row: " + ", ".join(plain) + ".")
    if spec["reset"]:
        if "ask_above_1mb" in spec["reset"]:
            lines.append("The setting 'Ask before downloads larger than' was set to 1 MB for you (the default is 50 MB); it is put back after the row. Do not change it.")
        if "save_connection" in spec["reset"]:
            lines.append("The connection in use (and the CLI tick and models) was saved; the script puts it back after this row, so change connections freely here.")
        if "save_test_settings" in spec["reset"]:
            lines.append("The protection mode, note and chat saving, the proxy and the QGIS theme were saved; the script puts them back after this row, so change them freely when the card says.")
        for group, words in (("egress_blok", "The cloud protection mode was set to the misspelt value blok on purpose."), ("egress_warn", "The cloud protection mode was set to Warn."),
                             ("notes_and_chat_on", "Note saving and Save the conversation in the project file were switched on."),
                             ("theme_night", "QGIS was switched to its dark Night Mapping theme.")):
            if group in spec["reset"]:
                lines.append(words)
    if spec.get("slow_tools"):
        lines.append(f"Each tool step of this row waits about {spec['slow_tools']} seconds before it runs, so Stop or Esc can be pressed while a step is still working.")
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
    for _attempt in range(3):              # a file just released by QGIS or a virus scan can take a moment on Windows
        shutil.rmtree(target, ignore_errors=True)
        if not os.path.exists(target):
            break
        time.sleep(1.0)
    # Haiku run of 2026-12-28 (C46A, C47A): a folder that could not be removed (a file in it still open) made copytree fail with WinError 183 and the row was skipped. The
    # copy now goes over it, so every file of 3_test_files is fresh; only files the package does not ship can be left over.
    shutil.copytree(os.path.join(package, "3_test_files"), target, ignore=shutil.ignore_patterns("cartogen_evidence"), dirs_exist_ok=True)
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


def split_row_prefix(text, card_ids):
    """'ROW | STATUS | note | observations' -> (row id, 'STATUS | note | observations'); (None, text) when the line starts with a status, as the old form did. A short row id the way
    smoke_cards.canonical_row_id reads it is accepted. Pure.
    Why the row is named (Haiku L5 run, 2026-12-20): QGIS crashed with the L5 verdict already written to RESULT.txt but not yet read; the next QGIS set L5 up again and took that line
    two seconds later. It landed on the right row only because L5 happened to be the first unfinished one. A line that names its row cannot land on another."""
    head, sep, rest = str(text or "").strip().partition("|")
    head = head.strip()
    if not sep or not head or head.upper() in ("PASS", "PARTIAL", "FAIL", "SKIP"):
        return None, text
    import smoke_cards                         # imported here, not at the top: smoke_cards imports this module's neighbours (see card_with_setup)
    row = smoke_cards.canonical_row_id(head, card_ids)
    return (row, rest.strip()) if row in list(card_ids) else (None, text)


def next_row(cards, finished, only=()):
    """The first runnable card with no result line, in running order, or None. Pure."""
    for card in cards:
        if card.get("can_run") and card["id"] not in finished and (not only or card["id"] in only):
            return card
    return None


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


def _copy_layer(spec, folder, project):
    """PLAN-130: a copy of a vector item reprojected to spec['crs'], written as <name>.gpkg (or <file>.gpkg) into the row's folder and loaded under spec['name']. Returns a problem text or ''."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsVectorFileWriter, QgsVectorLayer
    source, problem = _layer(spec["from"], folder)
    if source is None:
        return problem
    stem = spec.get("file") or spec["name"]
    path = os.path.join(folder, stem + ".gpkg")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = spec["name"]
    target = QgsCoordinateReferenceSystem(spec["crs"])
    options.ct = QgsCoordinateTransform(source.crs(), target, project)
    result = QgsVectorFileWriter.writeAsVectorFormatV3(source, path, project.transformContext(), options)
    if result[0] != QgsVectorFileWriter.WriterError.NoError:
        return f"{spec['name']} could not be written: {result[1]}"
    layer = QgsVectorLayer(f"{path}|layername={spec['name']}", spec["name"], "ogr")
    if not layer.isValid():
        return f"{spec['name']} did not load"
    if spec.get("subset") and not layer.setSubsetString(spec["subset"]):
        return f"{spec['name']}: the filter could not be set"
    project.addMapLayer(layer)
    return ""


def reset_settings(groups):
    from qgis.core import QgsSettings
    settings = QgsSettings()
    for group in groups:
        if group == "persona":
            for key in PERSONA_KEYS:
                settings.remove(key)
        elif group == "ask_above_1mb":
            settings.setValue(ASK_ABOVE_MB_KEY, 1)
        elif group == "ask_above_default":
            settings.remove(ASK_ABOVE_MB_KEY)
        elif group == "save_connection":
            settings.setValue(SAVED_CONNECTION_KEY, json.dumps(snapshot_connection(settings.value)))
        elif group == "restore_connection":
            saved = settings.value(SAVED_CONNECTION_KEY, "")
            if saved:
                restore_connection(json.loads(saved), settings.setValue, settings.remove)
                settings.remove(SAVED_CONNECTION_KEY)
        elif group == "save_test_settings":
            if not settings.value(SAVED_TEST_SETTINGS_KEY, ""):           # a snapshot left by a crashed attempt of this row is the one to keep: it holds the person's own values
                settings.setValue(SAVED_TEST_SETTINGS_KEY, json.dumps(snapshot_connection(settings.value, TEST_SETTING_KEYS)))
        elif group == "restore_test_settings":
            saved = settings.value(SAVED_TEST_SETTINGS_KEY, "")
            if saved:
                restore_connection(json.loads(saved), settings.setValue, settings.remove, TEST_SETTING_KEYS)
                settings.remove(SAVED_TEST_SETTINGS_KEY)
                _apply_live_settings(settings)
        elif group in TEST_SETTING_VALUES:
            for key, value in TEST_SETTING_VALUES[group].items():
                settings.setValue(key, value)
            _apply_live_settings(settings)
    if any(g in ("restore_connection", "restore_test_settings") or g in TEST_SETTING_VALUES for g in groups):
        refresh_panel_header()


def refresh_panel_header():
    """The panel reads the provider and the protection mode when it draws its header, not when a setting changes. Haiku run 2026-12-28: the
    connection was put back after C52A but the chip still read Ollama in C53A, so the chip, Connections and the agent disagreed. Never raises."""
    with contextlib.suppress(Exception):
        import qgis.utils as qu
        plugin = qu.plugins.get("cartogen_ai_plugin")
        dock = getattr(plugin, "dock_widget", None)
        if dock is not None:
            dock._refresh_after_connection_change()


# PLAN-130: the values a setting group writes (the snapshot of save_test_settings is taken first, in the same 'reset' list).
TEST_SETTING_VALUES = {
    "egress_blok": {"cartogen_ai/egress_gate_mode": "blok"},
    "egress_warn": {"cartogen_ai/egress_gate_mode": "warn"},
    "notes_and_chat_on": {"cartogen_ai/persist_project_memory": True, "cartogen_ai/persist_chat_history": True},
    "theme_night": {"UI/UITheme": "Night Mapping"},
}


def _apply_live_settings(settings):
    """The theme and the proxy take effect in the running QGIS only when applied; everything else is read when it is used. Never raises."""
    with contextlib.suppress(Exception):
        from qgis.core import QgsApplication
        theme = str(settings.value("UI/UITheme", "default") or "default")
        if theme in QgsApplication.uiThemes():
            QgsApplication.setUITheme(theme)
    with contextlib.suppress(Exception):
        from qgis.core import QgsNetworkAccessManager
        QgsNetworkAccessManager.instance().setupDefaultProxyAndCache()


def snapshot_connection(value, keys=CONNECTION_KEYS):
    """{key: value or None} for the connection keys (or `keys`); `value(key, default)` reads a setting. Pure given `value`."""
    return {key: (None if value(key, None) is None else str(value(key, None))) for key in keys}


def restore_connection(saved, set_value, remove, keys=CONNECTION_KEYS):
    """Writes the saved values back; a key that was not set before is removed again. Pure given the two callables."""
    for key in keys:
        if key not in saved:
            continue
        if saved[key] is None:
            remove(key)
        else:
            set_value(key, saved[key])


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
    with contextlib.suppress(Exception):
        QgsProject.instance().clear()      # the previous row's layers keep its files open on Windows; let them go before the copy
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
        if "save_test_settings" not in spec["reset"]:
            reset_settings(["restore_test_settings"])      # PLAN-130: a row that ended in a crash never ran its 'after'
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
            if item.get("group"):
                tree = project.layerTreeRoot()
                group = tree.findGroup(item["group"]) or tree.addGroup(item["group"])
                project.addMapLayer(layer, False)
                group.addLayer(layer)
            else:
                project.addMapLayer(layer)
        for copy in spec["copies"]:
            problem = _copy_layer(copy, files, project)
            if problem:
                problems.append(problem)
        problems.extend(set_tags(project, spec["tags"]))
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
    with contextlib.suppress(Exception):
        import kit_requests
        kit_requests.set_tool_pause(spec.get("slow_tools", 0))          # every row sets it: 0 puts the normal speed back after a slow row
    reason = new_chat(iface)
    if reason:
        problems.append(f"the chat could not be emptied ({reason})")
    with contextlib.suppress(OSError):
        os.remove(os.path.join(root, PANEL_REQUEST))
    panel = set_panel("normal")
    if not panel.startswith("docked") and panel != NO_PANEL:          # with no panel open (QGIS started without the plugin) there is nothing to dock
        problems.append(f"the Cartogen panel could not be docked at a normal width ({panel})")
    if spec["render"] and not skip_render:
        images.extend(show_layout_pages(package, row_id, problems))
    out["notes"] = describe(row_id, files)
    out["ok"] = not problems
    out["card"] = card_with_setup(card, package, problems, root)
    mark_plugin_log(row_id)
    return out


def set_tags(project, tags):
    """Gives every loaded layer exactly the sensitivity tag of the row's table entry: the named layers get theirs, every other layer gets none. A tag comes only
    from the row's own entry, never from an earlier row or a reopened project (second Haiku run, 2026-12-28: smoke_points was still SENSITIVE after C49A).
    Returns the problems."""
    problems = []
    for layer in project.mapLayers().values():
        if layer.name() not in tags and layer.customProperty(SENSITIVITY_PROPERTY, ""):
            layer.removeCustomProperty(SENSITIVITY_PROPERTY)
    for name, level in tags.items():
        found = project.mapLayersByName(name)
        if not found:
            problems.append(f"{name} is not loaded, so it could not be tagged {level}")
        for layer in found:
            layer.setCustomProperty(SENSITIVITY_PROPERTY, json.dumps({"level": level, "reason": "set by the test script"}))
    return problems


def _plugin_dock():
    """The Cartogen panel (a QDockWidget) of the running plugin, or None."""
    with contextlib.suppress(Exception):
        from qgis.utils import plugins
        plugin = plugins.get("cartogen_ai_plugin")
        return getattr(plugin, "dock_widget", None)
    return None


def set_panel(mode, dock=None, main=None):
    """Docks the Cartogen panel at the width of `mode` (PANEL_WIDTHS), or floats it wide for 'wide'. Returns what it did, as words for PANEL_DONE.txt and the card's
    problems. Never raises."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QApplication
    dock = dock if dock is not None else _plugin_dock()
    if dock is None:
        return NO_PANEL
    try:
        if main is None:
            from qgis.utils import iface
            main = iface.mainWindow()
        dock.show()
        if mode == "wide":
            dock.setFloating(True)
            screen = dock.screen().availableGeometry() if dock.screen() else None
            width = max(PANEL_WIDTHS["wide"], int(screen.width() * 0.6)) if screen else PANEL_WIDTHS["wide"]
            dock.resize(width, max(dock.height(), 600))
            if screen:
                dock.move(screen.left() + 20, screen.top() + 40)
            QApplication.processEvents()
            return f"floating {dock.width()} px wide"
        dock.setFloating(False)
        if main.dockWidgetArea(dock) not in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
            main.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        main.resizeDocks([dock], [PANEL_WIDTHS.get(mode, PANEL_WIDTHS["normal"])], Qt.Orientation.Horizontal)
        QApplication.processEvents()
        return f"docked {dock.width()} px wide"
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def panel_request(root, apply=set_panel):
    """Handles <root>\\PANEL.txt: a card step writes narrow, normal or wide there and the watcher sets the panel within a poll. The answer goes into PANEL_DONE.txt
    and the request file is removed. Returns the answer, or '' when there was no request. Never raises."""
    path = os.path.join(root, PANEL_REQUEST)
    try:
        with open(path, encoding="utf-8-sig") as fh:
            word = fh.read().strip().lower()
    except OSError:
        return ""
    with contextlib.suppress(OSError):
        os.remove(path)
    mode = next((m for m in PANEL_WIDTHS if m in word), "")
    answer = apply(mode) if mode else f"'{word[:40]}' is not narrow, normal or wide; nothing changed"
    with contextlib.suppress(OSError), open(os.path.join(root, PANEL_DONE), "w", encoding="utf-8") as fh:
        fh.write(f"{word[:40]}: {answer}\n")
    return answer


def mark_plugin_log(row_id):
    """Writes one line into the plugin's own log when a row is set up. Kit dry run, 2026-12-28: a row with no chat request (C52A, C56A, C56B) left
    log_cartogenai.txt with only "no log line was captured", which reads like a broken capture; the line shows the capture works for every row.
    Never raises."""
    with contextlib.suppress(Exception):
        from cartogen_ai.core.logger import log_info
        log_info(f"test kit: row {row_id} set up", tag="TestKit")


def card_with_setup(card, package, problems, root=None):
    """The card text the tester reads (the card already starts with what the script did), plus what the script could NOT do. Pure given smoke_cards (imported here to avoid a cycle at import time)."""
    import smoke_cards
    text = smoke_cards.fill(smoke_cards.card_text(card), package, root=root)
    if problems:
        text += "\nTHE SCRIPT COULD NOT DO: " + "; ".join(problems) + ". If a step of the card depends on that, write SKIP with these words instead of working around it.\n"
    return text + "\nWhen you are done write ONE line into " + os.path.join(root or short_root(package), SHORT_RESULT) + " in the form:  ROW | STATUS | note | what you did and saw   (ROW is this row's id exactly as the card heading gives it; STATUS is PASS, PARTIAL, FAIL or SKIP). Then wait: the next card appears in " + os.path.join(root or short_root(package), SHORT_CARD) + " in about 30 seconds. If the model cannot answer (usage limit, quota, sign-in) or you must wait for the owner, write  ROW | PAUSE | the words on screen  instead, never a SKIP (PLAN-108).\n"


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
    with contextlib.suppress(Exception):
        reset_settings(spec["after"])
    close_viewers()
    return report


def now():
    return time.time()
