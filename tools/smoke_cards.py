"""Pure half of the computer-use smoke package (no QGIS, no Qt): turns smoke rows into one short card each, keeps the result log, and runs the one-row-at-a-time session the in-QGIS dock drives.

Why: the 2026-11-13/14 run asked a small agent to follow a long hand sheet AND to remember the evidence (console commands, screenshots, file names). It forgot. Here the agent only
does the steps on one card and writes ONE line into results/RESULTS_GUI.csv; a background watcher inside QGIS (tools/smoke_watch.py, no window, nothing to click) sees the new line and
takes the evidence by itself (window picture, layers, project state, the plugin's own tool record), so the agent has nothing to remember."""
import contextlib
import csv
import json
import ntpath
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import row_setup  # (pure half; PLAN-093: a script sets each row up, so the card says what is already done)

STATUSES = ("PASS", "PARTIAL", "FAIL", "SKIP")
CONSOLE = re.compile(r"snap\(|shot\(|begin\(|collect_evidence|Python console|exec\(open|EVIDENCE_HOWTO|\bsnap\b", re.I)
_NO = re.compile(r"\bno (?:real )?(?:model|key|network|internet)\b|\bwithout (?:a )?(?:model|key|network|internet)\b", re.I)       # "QGIS only (no model, no key, no network)" is not a need for a model, a key or a network: A1 was flagged as needing all three
HUMAN_ONLY = re.compile(r"fluent|GeoDa|MCP client|Antigravity|Claude Code, Codex|second tool", re.I)
HUMAN_IDS = {
    "V1-update": "it needs an older plugin version to update from, which this package does not contain",
    "C18-persona-upgrade": "it needs an older plugin build to install the new one over, which this package does not contain",
    "F3-check-evidence": "it checks the results file of the hand package, not this package (ANALYZE.bat makes this package's report)",
    "W6-mcp-probe": "its terminal checks are now run by the program as row H22 (the probe against the plugin's own MCP server, and the stopped server); only the screenshot of the 'MCP server running' dialog is left to a person",
    "W7-mcp-dialog": "the Deny, no-answer, Allow once and SENSITIVE outcomes are now run by the program as row H23; only judging the dialog's wording, at the real dialog, is left to a person",
    "W8-export": "the file checks are now run by the program as row H24 (preview first, file accepted, steps in order, no leak); asking a real model for the export in the chat is left to a person",
    "C12-run-processing-model": "it asks you to BUILD two models in the Graphical Modeler (dragging steps and wiring them), which is not something a click-by-click agent can do reliably; a person builds them in about ten minutes",
    "W12-guide": "it needs a second person who has not seen the guide, and a stopwatch: there is no such reader in an agent run",
    "W10-import-bad": "its terminal command is now run by the program as row H21 (the validator's six refusal sentences); only clicking each file in the Open workflow dialog is left to a person",
    "C45-release-blockers": "its agent part runs as row C45A first; left for you: restart the computer, open the project again, wait 30 minutes with QGIS open and check the boundary and population layers still draw (PLAN-117)",
    "C46-data-persistence": "its agent part runs as row C46A first (Project > Close and Open Recent stand in for closing QGIS); left for you: restart the computer, open C46A.qgz and check both layers draw (PLAN-118)",
    "C47-output-accuracy": "its agent part runs as row C47A first; left for you: open the atlas PDF and check the Scale 1:N line against the scale bar on every page (PLAN-119)",
    "C49-safe-defaults": "its agent part runs as row C49A first; left for you: only if no missing-package line showed there, uninstall pypdf from QGIS's Python, reload the plugin and read the command (PLAN-121)",
    "C50-visual-findings": "its agent part runs as row C50A first; left for you: Windows display scaling at 100 and 150 percent, the panel in Night Mapping after a QGIS restart, Narrator, and the notice after uninstalling pypdf and two restarts (PLAN-122)",
    "C51-owner-choices": "its agent part runs as row C51A first; left for you: turn the network off and open the dashboard file it made in a browser (PLAN-123)",
    "C53-dock-cards-context": "the whole row runs as row C53A first; nothing is left for you unless C53A was skipped (PLAN-125)",
    "C54-result-cards": "its agent part runs as row C54A first (a missing file stands in for the renamed one); left for you: press Open file and Show in folder on an Exported card (PLAN-126)",
    "C55-dock-layout-a11y-rtl": "its agent part runs as row C55A first; left for you: Narrator through the Tab order, QGIS restarted in Arabic for the right-to-left layout, and the narrow card at 200 percent scaling (PLAN-127)",
    "C56-windows-restyle": "the whole row runs as rows C56A (light) and C56B (Night Mapping) first; left for you: only the Cartogen panel itself in Night Mapping after a QGIS restart, which row C50 also checks (PLAN-128)",
    "C52-dock-header-composer": "its agent part runs as row C52A first; left for you: Windows display scaling at 150 percent, in the light and the dark QGIS theme (PLAN-124)",
}
SLOW = re.compile(r"overpass|osm|download|geofabrik|worldpop|stac|sentinel|isochrone|service area|large|mirror", re.I)
RESULT_FIELDS = ["row", "status", "note", "started", "finished", "seconds", "evidence_error"]


_DOC_REF = re.compile(r"\s*\((?:see )?(?:EVIDENCE_HOWTO|3_SHEET|CHECKLIST)[^)]*\)", re.I)
_EVIDENCE_SETTING = re.compile(r"'Save an evidence folder for each request' ticked( in Settings)?", re.I)
_FILLED = re.compile(r"\(replace <(?:PACKAGE|bundle)> with the full path of the (?:unzipped )?(?:package|bundle) folder\)", re.I)       # the watcher writes CARDS_FILLED.md with <PACKAGE> already replaced; telling the agent to do it too made it hunt for a path
_PY = re.compile(r"\bpython3? (?=(?:6_tools|2_layout_check|tools)[\\/])")


def fill_paths(text):
    """The terminal commands in the rows say `python 6_tools/x.py`: in this package they run through PY.bat (QGIS's own Python, always present), and <bundle> is the package folder. Pure."""
    text = _DOC_REF.sub("", str(text or ""))
    text = _FILLED.sub("(the package path is already filled in)", text)
    text = _EVIDENCE_SETTING.sub("evidence saving already switched on for you", text)
    # <bundle> first: the rows write r"<bundle>\\3_test_files\\x" and the next line prefixes every "3_test_files\\" with <PACKAGE>, so replacing <bundle> last (as before
    # 2026-11-24) left "<PACKAGE>\\<PACKAGE>\\3_test_files" in the console lines of C20 to C27: every load in those rows pointed at a folder that does not exist.
    text = text.replace("<bundle>", "<PACKAGE>").replace("\\\\", "\\")
    text = text.replace("results\\outputs\\", "<PACKAGE>\\results\\outputs\\").replace("3_test_files\\", "<PACKAGE>\\3_test_files\\")
    text = text.replace("<PACKAGE>\\<PACKAGE>\\", "<PACKAGE>\\").replace("<PACKAGE>\\<PACKAGE>\\", "<PACKAGE>\\")
    return _PY.sub("PY.bat ", text)


def clean(text):
    """Drops every sentence that tells the reader to run snap() or collect evidence by hand: the watcher does that. Pure."""
    parts = re.split(r"(?<=[.;])\s+(?=[A-Z(0-9'\"])", _DOC_REF.sub("", str(text or "")))       # a pointer to a document that is not in this package is removed BEFORE sentences are judged, so the sentence it sat in survives
    return fill_paths(" ".join(p for p in parts if not CONSOLE.search(p)).strip())


DO_OVERRIDES = {
    "A1-layout-script": ("In QGIS: Plugins > Python Console. Type this ONE line (it is the only console command you type in this whole test) and press Enter: "
                         "exec(open(r\"<PACKAGE>\\2_layout_check\\layout_check_script.py\", encoding=\"utf-8\").read())   "
                         "It runs by itself; wait for the table (if nothing prints after 2 minutes, type run() once and say so in the note). The pages are exported into the package folder, in "
                         "<PACKAGE>\\results\\outputs\\A1-layout-script. Open that folder in File Explorer, press Alt+P to switch on the Preview pane, and click each .png in turn (the script writes a .png beside every .pdf; there are about ten): its picture shows in the preview "
                         "pane, so no other program is needed. Do not open the .pdf files (they open in a browser, which you cannot use). Look at each page: footer complete and inside the page, "
                         "legend entries not cut, logo left of the title, sign-off readable, disclaimer not overlapping. If the Preview pane stays empty or there is no .png at all, say so and give Partial."),
}


# Text added to a card for a step this agent cannot do as the hand sheet wrote it (2026-11-24 review of every card after the first rc4 run: the agent stopped on A1 because the
# promised PNG pages did not exist, and the same kind of gap sat in other rows). key -> sentence. tests/test_smoke_cards.py proves every row id here exists.
APPEND = {
    "C6-identify-at-point": {
        "do": (" STEP (3) CHANGED 2026-11-30 (rc9 run: the model turned 500 m into 0.005 degrees by itself): the tool now has a radius in METRES (radius_m) that is converted for the latitude. "
               "Ask 'what is within 500 m of ...' as the card says; the reply must say 500 m (not 0.005 degrees) and find the point. Also ask once 'what is within 5 degrees of that point': "
               "that one is refused with the degrees explanation."),
        "pass_if": " Step (3) passes when the 500 m question finds the point and states 500 m, and the 5-degree question is refused.",
    },
    "C28-large-download-card": {
        "do": (" FIRST A 'WHY THIS PROMPT' PANEL (added 2026-11-30 after the rc9 run, where the agent stopped here and wrote Fail): after your request the chat first shows a panel 'Why this prompt' ending "
               "'Reply to send this, or tell me what to change.' That panel is NOT the download card. Type yes in the chat box and press Enter: the download card (size in MB, licence line, Apply and Cancel) comes next, "
               "after a few seconds. Only write that no card appeared if it is still missing about a minute after you replied yes."
               " EVIDENCE FOR BOTH CLICKS (added 2026-11-26): the 2026-11-25 run wrote that Cancel and Apply worked, but the plugin log has no line for either click, so that note could not be "
               "trusted. After you press Cancel, and again after you press Apply, take a screenshot straight away and write in the observations what you SAW on screen (did the card disappear, "
               "did a line starting with Cancelled or Confirmed appear in the chat). Then read the last lines of the plugin log (the card's evidence folder, log_cartogenai.txt): after an Apply "
               "there must be a line with tool_call, via=apply, status=done or failed. Write that line, or 'no apply line in the log'. If a click is blocked or does nothing, write SKIP for the "
               "row with the words 'click did not reach the plugin' and do not mark it Fail or Pass."
               " SETTING (2026-12-20): the script already set 'Ask before downloads larger than' to 1 MB for this row (the Yemen file is far below the 50 MB default, so without it no card could appear) and "
               "puts it back afterwards: do NOT change that setting, and skip step (4)."),
        "pass_if": " A Pass needs the screenshot after Apply and the via=apply log line; a row written without them is a Skip, not a Pass or a Fail.",
    },
    "A2-settings-connections": {
        "do": (" 6. (added for 1.20.0-rc4) On the Claude Code CLI, Codex CLI and Antigravity CLI pages look at the Model box: it must show a small drop-down arrow at its right end. Click the "
               "arrow: a list opens with 'auto (recommended)' and at least one more name; pick one and the box shows it. 7. If Antigravity (or another CLI) is installed on this PC: press its "
               "Check connection button; when the status line says it answered, its entry in the list on the left must show a tick, not a filled dot. If no CLI is installed, write 'no CLI installed' "
               "for step 7. Typing the plain text bad-key in step 3 is allowed: it is not a key. Never type a real key."),
        "pass_if": " Steps 6 and 7 count too: a model box with no arrow or an empty list is a Fail; step 7 without a CLI installed is not a Fail.",
    },
    "R1-H1-persona-panel": {
        "do": (" For step (6) 'reset the profile': in Plugins > Python Console type this line exactly and press Enter: "
               "from qgis.core import QgsSettings; s = QgsSettings(); [s.remove(k) for k in ('cartogen_ai/onboarding_completed', 'cartogen_ai/user_profile', 'cartogen_ai/persona_primary', 'cartogen_ai/persona_secondary')]  "
               "Then close and reopen Cartogen AI Settings and press Edit My Profile to start the onboarding. You may change these settings: that is the test. "
               "Scroll the mouse wheel only over empty space (over a number box it changes the number: a scroll once changed Max tool-call rounds from 49 to 44). "
               "At the end type the same console line once more so the persona is back to the default."),
        "pass_if": " All six steps as Expect. Settings you changed during the row are put back at the end.",
        "expect": (" CORRECTED 2026-12-16: since 2026-12-04 (owner rule 'no missing features') the panel no longer shows a 'Not built yet' heading or 'due in R2': in step (2) look for the persona's title, "
                   "'Available (checked by automatic tests)', 'Data it can read:' and the closing 'Every tool stays available' line instead, and do not mark the missing 'Not built yet' as a fail. In step (4) the "
                   "Defense / Intelligence panel carries 'Not built as written ...' and the sentence 'Classified or restricted data must never be used with this plugin.' under 'The assistant will'. "
                   "In step (6) the persona you picked in the onboarding window must still be there when you reopen Settings after Save and continue (fixed 2026-12-16, PR 819)."),
    },
    # 2026-12-16: card and harness corrections from the 2026-12-15 computer-use run (rows that came out Partial or Fail for a reason that was the card, the sample data or the harness, not the plugin).
    "D5-task-grid": {
        "expect": (" CORRECTED 2026-12-16: in (3) the GeoJSON is named after the layer (mapping_tasks_district_1.geojson); the word 'auto' asks for a safe unique name and is not used literally, so do not fail the row for that. "
                   "The reply should name the system temp folder; if it does not, say so in the note and keep the row Partial rather than Fail."),
    },
    "E2-obfuscate": {
        "expect": (" CORRECTED 2026-12-16: the tool calls the radius method 'jitter'; since 2026-12-16 its result says 'radius method: each point moved by a random offset within the stated radius (also called jitter)'. "
                   "Either wording is a match. A side check that failed must be named in the answer; if the reply hides one, write that in the note."),
    },
    "E1-protection-lineage": {
        "do": (" TWO RENAMES ARE TWO REQUESTS (2026-12-16: one message with both renames only executed the first, so area_x never existed and steps 3 and 4 could not be judged): send step (3) as two "
               "messages, 'rename zones_buf to area_x', confirm its card, then 'rename smoke_zones to area_src', confirm its card."),
    },
    "E4-exports": {
        "do": (" FOLDER NAME (2026-12-16): the work copy folder 3_test_files_copy may already exist and cannot be deleted by the agent: copy 3_test_files to a NEW folder name such as 3_test_files_E4_<time> and use that. "
               "The DXF, Excel and PDF files cannot be opened here (no CAD viewer, Excel or PDF reader): check the file exists, its size and its header, say that, and keep those steps Partial."),
    },
    "B6-mesh-to-raster": {
        "do": (" SAMPLE DATA (2026-12-16): smoke_mesh has no CRS, so the extent tool refuses it and a model that guesses a CRS is wrong. Before sending, right-click smoke_mesh > Layer CRS (or Layer > Set CRS) and set "
               "EPSG:32636 (the CRS of the other smoke layers). Tell the assistant the CRS only if it asks."),
    },
    "B5-chat-formatting": {
        "do": (" LAYERS FIRST (2026-12-16): the project must contain smoke_points and smoke_hubs before step 1 (the run found neither, so the table had no real content). Add smoke_points from 3_test_files\\smoke_data.gpkg and "
               "smoke_hubs from the same file (or write in the note which layers you used instead). Ask 'list the layers in this project' only as a spare: it is answered locally and is not in the chat export."),
    },
    "B4-long-request": {
        "do": (" CLEAN CHAT (2026-12-16): do not type anything or click in the chat while a request runs. In the 2026-12-15 run an unexplained 'You' bubble asking to call print_map appeared during request 1 and spoiled the row; "
               "if a message appears that you did not type AND that does not follow your answer to a confirm panel, write CONTAMINATED in the note, press New chat and rerun request 1 once. "
               "The rewritten version of your request that the plugin shows as a You bubble right after you typed yes at a confirm panel is normal and is NOT contamination (PLAN-109)."),
    },
    "B2-routing-places-data": {
        "do": (" LIVE SERVICES (2026-12-16): prompts 6 and 7 need Overpass and prompt 8 needs an HDX link that downloads; if the service answers with a 502/overload, that is an outside failure: write what the reply said, "
               "and the row is Partial, not Fail. The browser steps cannot be done by the agent: write 'browser steps not done'."),
    },
    "D1-fetch-live": {
        "do": (" SAVE PATH (2026-12-16): save the project with the full path <PACKAGE>\\results\\outputs\\D1-fetch-live\\smoke_start.qgz, with the backslash before the file name (one run saved 'D1-fetch-livesmoke_start.qgz'). "
               "Step (2): since 2026-12-16 the GDACS tool has a days window, so 'last week' must show only alerts from the last 7 days."),
    },
    "V6-charts": {
        "do": " SAVE FIRST (2026-12-16): save the project to <PACKAGE>\\results\\outputs\\V6-charts\\v6.qgz before sending, otherwise the watcher writes no evidence folder and the row cannot be Verified.",
    },
    "V8-raster": {
        "do": " SAVE FIRST (2026-12-16): save the project to <PACKAGE>\\results\\outputs\\V8-raster\\v8.qgz before sending, otherwise the watcher writes no evidence folder and the row cannot be Verified.",
    },
    "V2-stop": {
        "do": (" STOP OFF SCREEN (2026-12-16): if the panel is wider than the screen and the Stop button is out of view, undock the panel (the float button at its top right) and drag its left edge in, or press the Escape key "
               "with the chat box focused. If Stop still cannot be reached, write SKIP with 'Stop control off screen'. The Task Manager shortcut needs a permission the agent does not have: skip the memory reading and say so."),
    },
    "W9-import-good": {
        "expect": (" CORRECTED 2026-12-16: the provenance record shows the workflow file's fingerprint and the feature-count check; layers.txt and layer_properties.json are NOT produced by this tool "
                   "(the lineage is in steps.jsonl and summary.md of the evidence folder), so do not require them."),
    },
    "C1-load-and-scripts": {"do": " For step 6 you cannot use a browser or switch the internet off: confirm the dashboard HTML file exists (File Explorer) and write its name; then read the first lines of the file with your file tools and look for the sentence that says it needs an internet connection."},
    "C16-charts-and-file-info": {"do": " You cannot open a browser: for (1) and (2) check that the reply gives the path of a .html file and that the file exists in File Explorer; the chart picture itself is not checked (Partial at best for that part)."},
    "C8-table-and-map-display": {"do": " For (5) the browser opens by itself: you may only look at it. If it comes to the front, click the QGIS button on the taskbar. For (6) the plugin must refuse; you do not open Notepad."},
    "W5-hdx-ranked": {"do": " You cannot use a browser: do not open the HDX page. Write the first result's title and its HDX link from the reply in the note.",
                      "pass_if": " The HDX-page checks (licence, last-modified date, country) need a browser: without one the row is Partial at best, never Fail."},
    "W13-environment": {"do": (" You cannot use a text editor: skip the paste. Instead press Copy in the Settings Diagnostics section and say in the note that the paste was not checked."
                               " CLEAN LOG (2026-12-16): the 'no red line' check is only meaningful in a fresh QGIS session. Restart QGIS before this row, or clear the CartogenAI log tab first (right-click > Clear), and ignore red lines "
               "from earlier rows (the bad-key test in A2 and a failed zoom in D1 caused the two found). Settings is reachable from Plugins > Cartogen AI > Settings... (new 2026-12-16).")},
    "C23-cluster-scan": {"do": " Skip step 5 (SaTScan is another program): write 'SaTScan comparison not done' in the note; steps 1 to 4 decide the row."},
    "C13-processing-batch": {"do": " For step (4) use the raster 3_test_files\\smoke_dem.tif."},
    "C10-raster-inspection": {"do": " The DEM is 3_test_files\\smoke_dem.tif and the classified (land-cover) raster is 3_test_files\\smoke_worldcover.asc."},
    "C15-points-to-path-and-relief": {"do": " The elevation GeoTIFF is 3_test_files\\smoke_dem.tif (name the layer dem)."},
}


def _apply_append(row_id, key, text):
    return fill_paths(str(text or "") + APPEND.get(row_id, {}).get(key, "")).strip()


def make_cards(rows, machine_rows=None):
    """One card per row, in running order. machine_rows maps a hand row id to the ids of the agent-run rows that already check its numbers. Pure."""
    machine_rows = machine_rows or {}
    cards = []
    for row in rows:
        needs = str(row.get("needs", ""))
        human = bool(HUMAN_ONLY.search(needs)) or row["id"] in HUMAN_IDS
        cards.append({
            "id": row["id"], "session": row.get("session", ""), "title": row.get("title", ""), "needs": needs,
            "model_needed": bool(re.search(r"model|key", _NO.sub("", needs), re.I)), "internet_needed": bool(re.search(r"internet|network", _NO.sub("", needs), re.I)),
            "can_run": not human, "why_not": HUMAN_IDS.get(row["id"], "needs a second program or a fluent reader a computer-use agent does not have") if human else "",
            "slow": bool(SLOW.search(" ".join([needs, str(row.get("do", ""))]))),
            "starts_from": clean(row.get("starts_from", "")), "do": _apply_append(row["id"], "do", fill_paths(DO_OVERRIDES.get(row["id"]) or clean(row.get("do", "")))), "expect": _apply_append(row["id"], "expect", clean(row.get("expect", ""))),
            "pass_if": _apply_append(row["id"], "pass_if", clean(row.get("pass_if", ""))), "also_capture": clean(row.get("evidence", "")), "files": list(row.get("files", [])),
            "machine_checked_by": machine_rows.get(row["id"], []),
            "ci_live_tests": list(row.get("ci_live_tests", [])),     # real-QGIS tests CI runs for a TOOL row (see build_full_smoke.ci_live_tests_for); [] for a row about model choices or looks
        })
    return cards


_BROWSER = re.compile(r"\bbrowser\b|chrome|firefox|\bedge\b|web page|HDX page", re.I)


WRITES_SOURCE_FILE = {"C7-field-rules", "D2-damage-and-risk"}        # rows whose tools wrote into 3_test_files\\smoke_data.gpkg in the 2026-11-20 run


# The plugin often answers a request first with a panel that is NOT the result: 'Why this prompt ... Reply to send this, or tell me what to change', or a task card ending 'Reply to confirm, or type what to change'.
# Haiku run 2026-12-20: B2 (prompt 7), B4, L5 and L6 stopped at such a panel because their cards never mentioned it, and three rows were written FAIL or PARTIAL for that alone; C30 and the hand rows
# called the rewritten request that follows an 'unexplained You message'. C28 explains its own (its card is longer), so it is left out.
CONFIRM_PANEL_HELP = ("CONFIRM PANEL (applies to every request you send): the chat may first show a panel instead of an answer, a 'Why this prompt' box ending 'Reply to send this, or tell me what to change', "
                      "or a task card (task number, a suggested tool order) ending 'Reply to confirm, or type what to change', or a short question such as 'Which hazard specifically?'. "
                      "That is NOT the result and NOT a failure, and answering it is NOT a resend. Type yes in the chat box and press Enter. For a question, answer it in a few words with the answer that fits "
                      "this row's scenario (the place, data and goal this card names); if the card names no answer, reply 'all of them'. List each answer in the last part of your result line as "
                      "'answered: <panel or question> -> <what you typed>' (PLAN-108: in the rc22 re-check run the tester would not answer a panel or question its card did not name, so L5 and L6 stopped). "
                      "A second 'You' bubble then appears with the plugin's rewritten version of your request: that is normal, the plugin wrote it, it is not an unexplained message. "
                      "Judge the row on the answer that comes after your yes. Only write that a panel blocked the row if the answer still has not come about a minute after you replied.")
CONFIRM_PANEL_EXPLAINED = frozenset({"C28-large-download-card"})


def helps(card):
    """The general rules a card relies on (the hand sheet held them; the cards had lost them). Pure."""
    body = " ".join(str(card.get(k, "")) for k in ("starts_from", "do", "expect", "pass_if"))
    out = []
    scripted = bool(card.get("scripted"))        # PLAN-093: the script already saved the project, copied the files and emptied the chat
    if not scripted and re.search(r"fresh chat|new chat", body, re.I):
        out.append("FRESH CHAT: click the New chat button in the chat's message row (next to the layer-context button); it empties the conversation and the model's memory. "
                   "Opening a different project (File > New or the row's project file) also starts a fresh chat. If the old conversation is still on screen after that, say so in the note and carry on.")
    if not scripted and (re.search(r"save the project", body, re.I) or card.get("model_needed")):
        out.append(f"SAVE FIRST: File > Save As into <PACKAGE>\\results\\outputs\\{card['id']}\\ BEFORE the first request; the plugin writes its evidence next to a saved project (an unsaved project leaves none: "
                   "rows V6, V7, V8, G6 and G7 of the 2026-12-15 run had no record for that reason).")
    if not scripted and re.search(r"a copy of", str(card.get("starts_from", "")), re.I):
        out.append(f"COPY: you do not need to copy files. Open the project, then File > Save As into <PACKAGE>\\results\\outputs\\{card['id']}\\ before you change anything, so the original in 3_test_files is never altered.")
    if not scripted and card.get("id") in WRITES_SOURCE_FILE:
        out.append(f"WORK ON A COPY ({card['id']}): this row's tools change the data file they load (a new field, a changed value). Your files are already a private copy (see YOUR FILES), so change them freely. "
                   "The 2026-11-20 run changed smoke_data.gpkg in 3_test_files during C7 and D2 and had to restore it.")
    if re.search(r"iface\.add|\bfrom cartogen_ai\b|QgsSettings\(\)", body):
        out.append("CONSOLE: this row gives you exact lines to type in Plugins > Python Console. Type ONLY those lines, character for character (the package folder path is already filled in), press Enter once per line and read the output. Never type any other command there.")
    if _BROWSER.search(body):
        out.append("BROWSERS: the Claude app lets you only LOOK at a web browser, not click or type in it. Skip any step that needs one, say so in the note, and give the row Partial at best.")
    if card.get("can_run") and re.search(r"\bsend\b|\bask\b|\btype\b", body, re.I) and card.get("id") not in CONFIRM_PANEL_EXPLAINED:
        out.append(CONFIRM_PANEL_HELP)
    if re.search(r"\bNotepad\b|\bExcel\b|\bLibreOffice\b", body):
        out.append("OTHER PROGRAMS: a step that needs a program other than QGIS and File Explorer: skip that step, say so in the note, and give the row Partial at best.")
    return out


def row_files_dir(row_id):
    """Where a row's own copy of the test files lives: <SHORT>\\<row code> (made by the row setup, tools/row_setup.py, before the row). <SHORT> is a short folder (C:\\rc21test) so a
    path typed into a chat prompt stays short; fill() puts the real folder in. Pure."""
    return f"<SHORT>\\{row_setup.code(row_id)}"


def fill(text, package, platform=sys.platform, root=None):
    """The card text with <PACKAGE> (the package folder) and <SHORT> (the short row-files root) filled in. Pure."""
    root = root or row_setup.short_root(package, platform=platform)
    sep = "\\" if str(platform).startswith("win") else "/"          # the cards are written with backslashes; on a non-Windows host the joint after the short root must be that host's own (CI-live found 'short\\C6')
    return str(text).replace("<SHORT>\\", root + sep).replace("<SHORT>", root).replace("<PACKAGE>", package)


def uses_test_files(card):
    return "3_test_files" in " ".join(str(card.get(k, "")) for k in ("starts_from", "do", "expect", "pass_if", "also_capture"))


def card_text(card):
    """The text of one card (CARDS.md holds every card in this form). Pure.

    PLAN-093: for a row the agent runs, a script has already made the row's private copy of the test files in a SHORT folder, started and SAVED its project with the layers the hand sheet
    told the tester to add, and emptied the chat. The card lists that under DONE FOR YOU and drops every step that needed a typed path, an Explorer double-click or a restart. Before that
    (2026-12-15 and 2026-12-17 runs) rows were contaminated by earlier ones and most Partial results were steps the screen tool blocks on purpose."""
    if not card.get("can_run"):
        return _card_text(card)
    files = row_files_dir(card["id"])
    adj = dict(card, scripted=True, starts_from="")
    for key in ("do", "expect", "pass_if"):
        adj[key] = str(card.get(key, "")).replace("<PACKAGE>\\3_test_files", files)
    adj["also_capture"] = ""                 # the watcher takes the pictures and the layer list; the script lists the files the row made; nothing is copied by hand
    for key in ("do", "expect", "pass_if"):
        adj[key] = row_setup.adjust_do(card["id"], adj[key], files, key)
    return _card_text(adj, done=row_setup.describe(card["id"], files), original=card)


def _card_text(card, done=None, original=None):
    lines = [f"ROW {card['id']}  -  {card['title']}", ""]
    if not card["can_run"]:
        return "\n".join([*lines, f"NOT FOR THIS AGENT: {card['why_not']}. Write SKIP with the note 'human row' (the program has already written that line)."])
    if done:
        lines += ["DONE FOR YOU BY THE SCRIPT (do not repeat any of it):", *(f"- {d}" for d in done), ""]
    for label, key in (("START FROM", "starts_from"), ("DO", "do"), ("EXPECT", "expect"), ("PASS ONLY IF", "pass_if"), ("EXTRA EVIDENCE (the program saves a window picture, the layer list and the plugin's tool record by itself when your result line appears; do this only if easy)", "also_capture")):
        if card.get(key):
            lines += [f"{label}: {card[key]}", ""]
    for line in helps(card):
        lines += [line, ""]
    if card.get("slow"):
        lines.append("SLOW ROW: a tool here can run for up to 6 minutes and QGIS then looks frozen ('Not Responding'). That is normal: wait, do NOT click, do NOT restart QGIS. "
                     "If nothing has changed after 8 minutes, write FAIL with the note 'no reply'.")
        lines.append("")
    if card["machine_checked_by"]:
        lines.append(f"(A program already checks the numbers of this row: {', '.join(card['machine_checked_by'])}. You judge what you can see.)")
    return "\n".join(lines)


def append_result(out_dir, record):
    path = os.path.join(out_dir, "RESULTS_GUI.csv")
    new = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, RESULT_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(record)


def load_results(out_dir):
    path = os.path.join(out_dir, "RESULTS_GUI.csv")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8", newline="") as fh:
        return {r["row"]: r for r in csv.DictReader(fh)}                   # a later line for the same row replaces the earlier one


class Session:
    """One row at a time. start() opens a row, finish() takes the evidence through `snapshot(row_id, note)` and only then writes the result line.
    A result with no start, a second start while a row is open, an unknown status or an unknown row is refused with a message. Pure apart from files."""

    def __init__(self, out_dir, cards, snapshot, clock=time.time):
        self.out_dir, self.cards, self.snapshot, self.clock = out_dir, {c["id"]: c for c in cards}, snapshot, clock
        self.current, self.started = None, None
        os.makedirs(out_dir, exist_ok=True)

    def start(self, row_id):
        if row_id not in self.cards:
            return False, f"no such row {row_id}"
        if self.current and self.current != row_id:
            return False, f"row {self.current} is still open: finish it first (or click Skip)"
        self.current, self.started = row_id, self.clock()
        with open(os.path.join(self.out_dir, "CURRENT_ROW.txt"), "w", encoding="utf-8") as fh:
            fh.write(row_id)
        return True, f"started {row_id}"

    def finish(self, status, note=""):
        """The result line is written FIRST (evidence_error 'pending'), then the evidence is taken, then the line is rewritten with the outcome. In the 2026-11-17 run pressing a result
        button crashed QGIS while the evidence was being taken and the verdict was lost with it; now a crash leaves a line the analysis reads as unsupported, never nothing."""
        if status not in STATUSES:
            return False, f"status must be one of {', '.join(STATUSES)}"
        if not self.current:
            return False, "press Start on a row first"
        row_id = self.current
        now = self.clock()
        record = {"row": row_id, "status": status, "note": note, "started": round(self.started, 1), "finished": round(now, 1),
                  "seconds": round(now - self.started, 1), "evidence_error": "pending"}
        append_result(self.out_dir, record)
        self._clear_current()
        self.current = self.started = None
        error = ""
        try:
            self.snapshot(row_id, note)
        except Exception as e:                         # the result stays recorded, but marked so the analysis does not trust it
            error = f"{type(e).__name__}: {e}"
        append_result(self.out_dir, {**record, "evidence_error": error})
        return True, f"{row_id}: {status}" + (f" (evidence problem: {error})" if error else "")

    def _clear_current(self):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(self.out_dir, "CURRENT_ROW.txt"))


MAX_INTERRUPTIONS = 2


def finished_rows(out_dir):
    """Rows that have a result and need nothing more. A row recorded as 'interrupted' (QGIS closed while it was open) is NOT finished until it has been interrupted MAX_INTERRUPTIONS times, so a row
    that was only cut short is offered again, and one that really crashes QGIS cannot loop forever. Pure apart from reads."""
    return {row for row, rec in load_results(out_dir).items() if rec.get("evidence_error") != "interrupted"}


def recover_interrupted(out_dir, clock=time.time):
    """If QGIS closed or crashed while a row was open, CURRENT_ROW.txt is still there at the next start: record that row as FAIL 'interrupted' so it is never silently lost, remove the
    marker, and return the row id (or None). Pure apart from files."""
    marker = os.path.join(out_dir, "CURRENT_ROW.txt")
    if not os.path.isfile(marker):
        return None
    with open(marker, encoding="utf-8") as fh:
        row_id = fh.read().strip()
    os.remove(marker)
    previous = load_results(out_dir).get(row_id)
    if not row_id or (previous and previous.get("evidence_error") != "interrupted"):
        return None
    attempts = 1 + (int(re.search(r"attempt (\d+)", previous.get("note", "")).group(1)) if previous and re.search(r"attempt (\d+)", previous.get("note", "")) else 0)
    now = round(clock(), 1)
    append_result(out_dir, {"row": row_id, "status": "FAIL", "note": f"QGIS closed or crashed while this row was open (attempt {attempts}; recorded automatically at the next start)",
                            "started": now, "finished": now, "seconds": 0,
                            "evidence_error": "interrupted" if attempts < MAX_INTERRUPTIONS else "interrupted-final"})
    return row_id


def canonical_row_id(row_id, card_ids):
    """The card id a result line means. An agent wrote 'C6', 'C7', 'C10' (the part before the first dash) in the owner's rc5 run, so the report showed those rows as 'no result'
    and the evidence went into a folder the report did not look at. An exact id wins; a short one is accepted only when exactly one card starts with it. Pure."""
    row_id = str(row_id or "").strip()
    ids = list(card_ids)
    if row_id in ids:
        return row_id
    matches = [c for c in ids if c.split("-", 1)[0] == row_id or c.startswith(row_id + "-")]
    return matches[0] if len(matches) == 1 else row_id


def new_result_rows(out_dir, seen):
    """The result lines written since the last look: [(row_id, line_dict)] for every row in RESULTS_GUI.csv whose id is not in `seen` (a set the caller keeps). The watcher in QGIS calls
    this every few seconds and takes the evidence for each new row. A row the agent corrects later is not re-snapped. Pure apart from reading the file."""
    fresh = []
    for row_id, line in load_results(out_dir).items():
        if row_id not in seen:
            fresh.append((row_id, line))
    return fresh


def record_human_rows(out_dir, cards, clock=time.time):
    """Records every row that is not for the agent as SKIP (with the reason) unless it already has a result, so the agent only ever has real work left. Returns the ids recorded. Pure apart from files."""
    have = load_results(out_dir)
    now = round(clock(), 1)
    recorded = []
    for card in cards:
        if not card["can_run"] and card["id"] not in have:
            append_result(out_dir, {"row": card["id"], "status": "SKIP", "note": f"human row: {card['why_not']}", "started": now, "finished": now, "seconds": 0, "evidence_error": ""})
            recorded.append(card["id"])
    return recorded


def start_log(out_dir, text, clock=time.time):
    """Appends one line to results/watcher.log. The 2026-11-20 Haiku run (package 7cef7bc4, QGIS 4.2.3) left no trace of whether the dock ever appeared: an error while the start-up
    timer built it went only to the QGIS Python console, which nobody could read, and no dock_errors.txt existed because the button handler never ran. Never raises. Pure apart from files."""
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "watcher.log"), "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(clock()))} {text}\n")
    except OSError:
        pass


def start_error(out_dir, where, exc, clock=time.time):
    """Writes a start-up failure to watcher.log AND watcher_errors.txt with the full traceback, so the report can say the watcher did not start and why. Never raises."""
    import traceback
    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    start_log(out_dir, f"START-UP FAILED in {where}: {type(exc).__name__}: {exc}", clock)
    try:
        with open(os.path.join(out_dir, "watcher_errors.txt"), "a", encoding="utf-8") as fh:
            fh.write(f"--- start-up failure in {where} ---\n{trace}\n")
    except OSError:
        pass


def powershell_program(environ=None, exists=os.path.isfile):
    """The full path of Windows PowerShell when it is where Windows puts it, else the bare name. Why (rc9 Windows run, 2026-11-29): QGIS started the screen capture as 'powershell' and in all 66
    rows no picture was left by it (the watcher fell back to a picture of the QGIS window every time). A program started from QGIS is looked up on QGIS's own PATH, which need not hold the
    PowerShell folder (it is not in System32 itself), so the name alone is not enough. Pure given the arguments."""
    environ = os.environ if environ is None else environ
    root = environ.get("SystemRoot") or environ.get("windir") or "C:\\Windows"
    full = ntpath.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return full if exists(full) else "powershell"


# Win32 calls for a picture of ONE window, whatever is in front of it (PrintWindow with PW_RENDERFULLCONTENT = 2). The process is made DPI aware first, so the
# window rectangle and the picture are in real pixels on a scaled screen. Shared by window_capture_command and tools/supervisor.ps1 (which holds its own copy).
WINDOW_SHOT_TYPE = ("using System; using System.Runtime.InteropServices; public static class CgShot { "
                    "[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware(); "
                    "[DllImport(\"user32.dll\")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags); "
                    "[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h, out RECT r); "
                    "[DllImport(\"user32.dll\")] public static extern bool IsIconic(IntPtr h); "
                    "public struct RECT { public int Left, Top, Right, Bottom; } }")


def window_capture_script(target, hwnd=None):
    """PowerShell that saves a picture of the QGIS main window (the window handle `hwnd`, or the window of the running qgis-bin process) to `target`, even when
    another program is in front of it. Second Haiku run, 2026-12-28: the old command copied the whole SCREEN, so every row's picture showed the Claude app the
    tester works in, never QGIS. A minimised or missing QGIS window is an error, never a picture of something else. Pure."""
    target = str(target).replace("'", "''")
    find = (f"$h = [IntPtr]{int(hwnd)}" if hwnd else
            "$h = (Get-Process -Name qgis-bin, qgis -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1).MainWindowHandle")
    return ("$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Drawing; "
            f"if (-not ('CgShot' -as [type])) {{ Add-Type -TypeDefinition '{WINDOW_SHOT_TYPE}' }}; [CgShot]::SetProcessDPIAware() | Out-Null; "
            f"{find}; if (-not $h -or $h -eq [IntPtr]::Zero) {{ throw 'no QGIS window is open' }}; "
            "if ([CgShot]::IsIconic($h)) { throw 'the QGIS window is minimised' }; "
            "$r = New-Object CgShot+RECT; [CgShot]::GetWindowRect($h, [ref]$r) | Out-Null; $w = $r.Right - $r.Left; $t = $r.Bottom - $r.Top; "
            "if ($w -lt 50 -or $t -lt 50) { throw ('the QGIS window is too small: ' + $w + 'x' + $t) }; "
            "$bmp = New-Object System.Drawing.Bitmap $w, $t; $g = [System.Drawing.Graphics]::FromImage($bmp); $dc = $g.GetHdc(); "
            "$ok = [CgShot]::PrintWindow($h, $dc, 2); $g.ReleaseHdc($dc); if (-not $ok) { throw 'PrintWindow failed' }; "
            f"New-Item -ItemType Directory -Force -Path (Split-Path '{target}') | Out-Null; $bmp.Save('{target}', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()")


def window_capture_command(path, hwnd=None, platform=sys.platform, program=None):
    """argv that saves a picture of the QGIS window to `path` from OUTSIDE QGIS (Windows PowerShell), or None off Windows. The script goes as -EncodedCommand
    (UTF-16LE, base64), so no quote in it or in the path is ever parsed by the command line. Pure."""
    if not platform.startswith("win"):
        return None
    import base64
    encoded = base64.b64encode(window_capture_script(path, hwnd).encode("utf-16-le")).decode("ascii")
    return [program or powershell_program(), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded]


def write_cards(path, cards):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cards, fh, indent=1, ensure_ascii=False)
