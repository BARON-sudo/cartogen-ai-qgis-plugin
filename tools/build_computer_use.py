"""Builds the computer-use smoke package for a Haiku-class agent driving a real desktop QGIS 4.2.3:

    python tools/build_computer_use.py --plugin-zip dist/cartogen_ai_v<version>.zip [--out-dir DIR]

Contents: every smoke row as ONE short card (cards.json / CARDS.md), the in-QGIS evidence watcher (no window) that saves the evidence when the agent writes its result line, the headless runner that checks the
numbers of the machine-checkable rows with no agent at all, the test inputs of the full smoke package (same files, same SHA-256 list), the plugin zip, one start script per job, a short
prompt for the agent, and the analysis script that refuses to trust a PASS without program-made evidence. Rows that need a second program or a fluent reader are on their cards as 'human row'."""
import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import build_full_smoke as full  # noqa: E402
import crisis_data  # noqa: E402
import smoke_cards  # noqa: E402

SIX_TOOLS = ("mcp_probe.py", "check_workflow_file.py", "summarize_usage_log.py", "verify_inputs.py")         # the rows say `python 6_tools/...`; PY.bat runs them with QGIS's own Python
TOOLS = ("record_result.py", "supervisor.ps1", "smoke_cards.py", "smoke_watch.py", "smoke_watch_start.py", "prepare_run.py", "smoke_core.py", "run_smoke_headless.py", "analyze_smoke_run.py", "request_costs.py", "collect_evidence.py",
         "make_full_smoke_fixtures.py", "verify_inputs.py", "mcp_probe.py", "check_workflow_file.py", "crisis_data.py", "crisis_scenarios.py")
# mcp_probe.py and check_workflow_file.py: run_smoke_headless imports them from tools/ for rows H22 to H24; with them only in 6_tools/ those rows
# ended in ModuleNotFoundError when the package ran (found by the rc13 test audit, 2026-12-10).

PROMPT = r"""You are the tester. Your job is to finish the whole Cartogen AI smoke test on this Windows 11 PC, by yourself, from the screen, the mouse and the keyboard. You may open
File Explorer, start and restart QGIS, change the Cartogen AI and QGIS settings that the cards ask for, and recover from failures. You never need to type in Command Prompt or PowerShell (the Claude app only lets you click there): everything is started by double-clicking the .bat files. Do not stop to ask unless the STOP list below applies. Work until every row has a result.

HOW THIS WORKS (there is no panel to use)
- You read the cards in CARDS_FILLED.md in the package folder (every path in it is already filled in; RUN_EVERYTHING.bat writes it before QGIS opens: open it with your file tools or File Explorer's Preview pane). If that file is missing, double-click RUN_EVERYTHING.bat again; do not guess paths.
- You do each card in QGIS, then write the result yourself into results\RESULTS_GUI.csv. That is the only report. A small program inside QGIS watches that file and, a few seconds after your line appears, saves the evidence by itself: a picture of the screen, the layer list, the project state, the log and the plugin's own record of the tools it called. You do not click anything for that and you cannot forget it.

START
1. Open File Explorer, go to the package folder and double-click RUN_EVERYTHING.bat. It runs the program-checked rows, opens QGIS and reopens it after a crash. Leave its black window open. (START_QGIS.bat alone opens just QGIS.)
   If its black window says "QGIS is still open", close QGIS (File > Exit; a frozen one: Task Manager > End task) and double-click RUN_EVERYTHING.bat again: it installs the plugin of this package first, and cannot while QGIS holds the old files.
2. Wait until QGIS has opened (up to 2 minutes). Open results\watcher.log: it should end with a line "watcher running". If it says START-UP FAILED, copy that line into results\evidence\START\observations.txt and carry on anyway.

THE LOOP (repeat until every row has a result)
1. Open results\RESULTS_GUI.csv. A row with a line is done (the program has already written SKIP lines for the rows that are not for you). Take the first row of CARDS_FILLED.md that has no line.
2. Before the first request of the row: File > Save As the open project into results\outputs\<ROW>\ (<ROW> is the card's id). The plugin writes its own record of the tools it called next to a SAVED project, and the report can only believe a PASS that this record backs.
3. If the card says WORK ON A COPY, copy the whole 3_test_files folder to results\work\<ROW>_copy and load from the copy. Never change a file inside 3_test_files.
4. Do exactly the steps under DO. Chat prompts go in the Cartogen AI chat exactly as written, one at a time; wait for each reply to finish before the next. Plugin downloads (OSM, HDX, WorldPop, STAC) are the plugin working, not you opening a website.
5. Use the card's FULL id everywhere (for example C6-identify-at-point, never just C6): <ROW> below is that full id. Write results\evidence\<ROW>\observations.txt (create the folder if it is missing): what you did and saw, one plain line each, and what you could not do. Then add ONE new line at the end of results\RESULTS_GUI.csv (it already exists with its header line; if it does not, create it with the header line first) with the columns row,status,note,started,finished,seconds,evidence_error (leave the last four empty). status is exactly PASS, PARTIAL, FAIL or SKIP; the note is one line with no commas or is in double quotes. Never edit another line of that file.
6. Wait 10 seconds before you touch QGIS again: that is when the watcher takes the evidence. Then check results\watcher.log: its last line should say "evidence taken for <ROW>". If it does not, say so in the note of the next row and carry on.
PASS only if every PASS ONLY IF condition is true on the screen. Not sure = PARTIAL. A step you could not do = FAIL, and say which step. The report marks every line as written by you and only believes it when the evidence from the watcher and the plugin's own record agree.

SETTINGS: you MAY change Cartogen AI's settings (Settings window, Connections window) and QGIS project settings (layer styles, project properties, layer properties) whenever a card tells you to; that is part of the test. Write each change into observations.txt and put it back at the end of the row, unless the card says otherwise. You never change Windows settings and never touch an API key.

WHEN SOMETHING GOES WRONG (fix it yourself)
- QGIS looks frozen ("Not Responding"): tools can block it for up to 6 minutes. Wait, look at the screen every minute, click nothing. After 8 minutes with no change: write FAIL with the note "no reply"; if QGIS still does not answer after 3 more minutes, open Task Manager (Ctrl+Shift+Esc), select QGIS, End task. RUN_EVERYTHING reopens it.
- QGIS closes or a crash window appears (qgiscrashhandler): click "Close" / "Don't send". Write FAIL for the row that was open with the note "QGIS crashed during this row". If RUN_EVERYTHING's window is still open, QGIS comes back within seconds; otherwise double-click START_QGIS.bat. If the same row crashes QGIS 3 times, write SKIP with the note "crashes QGIS" and go on.
- The QGIS window is hidden, or a browser or viewer has come to the front and blocks your clicks: click the QGIS button on the taskbar once, then carry on. (You cannot close a browser yourself; just bring QGIS forward.)
- A row cannot be done as written (a file or program the card names is not there): SKIP with the exact reason.
- The Claude app refuses an action you need (typing into the console or the chat, a click): do NOT retry it and do not look for another way round. Write SKIP for that row with the note "blocked by the Claude app: <the action>", go on to the next row, and list every blocked action in your final message so the owner can allow it.

PERMISSION PROMPTS: the Claude app asks the owner to allow each app once per session. If a prompt for QGIS, File Explorer or Task Manager is waiting, wait for it; do not try to work around it. A Windows "Open File - Security Warning" for a .bat file: click Run.

LIMITS (these are the only STOP cases)
- Never enter, read out, search for or change an API key or password. If a card needs the model and it is not connected, SKIP with the note "no key".
- Only touch the package folder, QGIS and File Explorer (and Task Manager when the prompt says so). Look at images with File Explorer's Preview pane (Alt+P), not another program. Web browsers are look-only for you (the Claude app does not let you click or type in them): never rely on one, skip a step that needs one and say so. Do not install software, change Windows settings, or open websites. Delete only files you created yourself inside results\work.
- The QGIS Python console is used ONLY for lines that a card gives you word for word. Type those exactly, nothing else. Do not try to type in Command Prompt or PowerShell.
- Do not paste with Ctrl+V yourself (the clipboard may hold old text). Typing with your type tool is fine even if it uses the clipboard inside: just read the chat box before you press Enter and retype if the text is not what the card says.
- Never claim a result you did not see. A wrong PASS is worse than a SKIP.

WHEN EVERY ROW HAS A LINE
Double-click ANALYZE.bat (or wait for RUN_EVERYTHING to finish), open results\REPORT.md, and reply with its totals and the rows marked UNSUPPORTED or FAIL, each with your note, plus the list of blocked actions if there were any. Then stop.

IF YOUR SESSION RUNS OUT OF ROOM: nothing is lost. A new session picks up at the first row with no line in RESULTS_GUI.csv. Say in your last message which row you were on.
"""

FIRST_MESSAGE = r"""I AM THE OWNER OF THIS PC AND OF THIS TEST, AND I AUTHORISE YOU TO RUN THE WHOLE THING NOW. I am typing this myself. Do not ask me to confirm and do not summarise the plan first: do the work below, in order, until every row has a result. I will be nearby for the first few minutes to click Allow on app permission prompts, then away.

PACKAGE FOLDER: <PASTE THE FULL PATH OF THE NEW, FRESHLY UNZIPPED cartogen_ai_computer_use FOLDER HERE>
CHECK FIRST: open BUILD.txt in the package folder (File Explorer, Preview pane). It must read "{stamp}" (the commit and the build time). If it reads anything else, or the folder has no BUILD.txt, you are in an OLD folder: stop and tell me.
MODEL IN THE PLUGIN: <NAME OF THE MODEL OR CLI CONNECTION ALREADY SET UP IN CARTOGEN AI> (it is already connected and tested in this QGIS profile; you never need a key).

{prompt}
FIRST ACTION: open File Explorer, go to the PACKAGE FOLDER above, double-click RUN_EVERYTHING.bat (if Windows shows an "Open File - Security Warning", click Run), and wait for the QGIS window (there is no panel). Then do the rows as described above.
Reply only when every row has a result (then give the REPORT.md summary), or when a STOP case applies.
"""

README = """Cartogen AI {v} - computer-use smoke package ({n} rows)

WHO DOES WHAT
  A program (no model) checks the numbers and refusals of {m} rows:           RUN_HEADLESS.bat      -> results\\RESULTS.csv + evidence\\H*
  Haiku 5 (Claude desktop app, computer use) does the {k} rows that need a screen, and starts, restarts and recovers QGIS itself:   RUN_EVERYTHING.bat + HAIKU_PROMPT.md
  {h} rows are 'human rows' (a second program or a fluent reader is needed); the program writes them as SKIP before the agent starts.
  A program then reads everything:                                        ANALYZE.bat           -> results\\REPORT.md

BEFORE THE RUN (once, by you, because it needs secrets and choices an agent should not make)
  1. QGIS 4.2.3 installed (watcher.log says so if the version differs).
  2. Open START_QGIS.bat once. It opens your normal QGIS profile, so the connection you already set up in Cartogen AI (the Claude Code or Codex CLI connection, or a key you saved earlier) is used as it is: you enter nothing new. Open Settings > Connections, press Test on the one the rows should use and check it says OK. Only if none is set up yet, set one up now. An agent is never given a key.
  3. Rows with 'needs: a real model' are only as good as that choice: write the model name in results\\ENVIRONMENT_NOTE.txt.
  4. Windows 11: Settings > System > Display: scale 100 percent, one monitor; Settings > System > Power: screen and sleep "Never" while the test runs.
  5. Claude desktop app with Haiku and computer use: allow it to use the screen, File Explorer and Command Prompt. It must not need your API key: the model is the connection you checked in step 2.
  6. After a crash the supervisor (RUN_EVERYTHING) reopens QGIS by itself, up to 8 times; the agent writes FAIL 'QGIS crashed during this row' for the row that was open and goes on.
  7. UNZIP INTO A NEW, EMPTY FOLDER (never over an older copy). results\\ENVIRONMENT.json must show "package <commit> built <date>"; "no BUILD.txt" means old files.
  8. STAY FOR THE FIRST 5 MINUTES. The Claude app asks your permission once per app per session ("Allow for this session"): allow QGIS, File Explorer and Task Manager when asked. Browsers are look-only and terminals
     click-only for the agent (fixed by the app), so rows that need them are skipped or marked Partial. Windows may ask "Open File - Security Warning" for the first .bat: choose Run.

LIVE CRISIS DATA (added 2026-12-17, PLAN-092)
  RUN_CRISIS.bat runs six scenarios on real, current open data (Yemen, Ukraine, Syria, Iraq, Lebanon, a regional hazard watch) with no model: results\\crisis\\SUMMARY.md, one folder per scenario with the map
  picture, the dashboard and ATTRIBUTION.md. A dated snapshot is used only for an item whose live service failed, and every result says which. RUN_EVERYTHING runs it too. The agent also has six live-data rows (L1 to L6).

THE RUN
  1. RUN_HEADLESS.bat dry   (one row, under a minute)   then   RUN_HEADLESS.bat   (all {m} rows). Open results\\SUMMARY.md.
  2. Open the Claude desktop app, choose Haiku, switch computer use on, fill the two <...> lines of FIRST_MESSAGE.txt (the package folder and the model name) and send it as the first message (HAIKU_PROMPT.md is the same instructions without the opening lines). Haiku opens RUN_EVERYTHING.bat itself (or you double-click it first).
     RUN_EVERYTHING runs the program-checked rows, opens QGIS (no panel) and reopens it after a crash. Haiku reads CARDS_FILLED.md, does the rows in order and writes each result line into results\\RESULTS_GUI.csv; a watcher inside QGIS saves the evidence by itself for each new line.
  3. Haiku runs ANALYZE.bat at the end. Open results\\REPORT.md. Send back the whole results folder.
  If a Haiku session ends early, start a new one with the same message: it carries on at the first row with no result.

HOW A RESULT IS TRUSTED
  An agent's PASS counts only when the program-made evidence exists (window screenshot, layer table, and for model rows the plugin's own tool-call record). Otherwise the report says UNSUPPORTED.

STATUS (said plainly)
  The headless rows ran on a real Windows QGIS 4.2.3 (all 15 PASS). The old 'Smoke test' panel is gone (2026-11-25): Haiku's result clicks were blocked by the Claude app and the panel hid its own buttons on a small screen. The agent now
  writes its result line into results\\RESULTS_GUI.csv itself and a watcher inside QGIS takes the evidence. The watcher has NOT yet run in a real QGIS session: check results\\watcher.log
  after the first row (its last line must say 'evidence taken for <row>'). Rows V1, C12 and W12 are human rows.
  Window pictures: the supervisor also saves the whole screen itself, one a minute and one at each new result line, into results\\screens\\timed (unverified until a Windows run: the
  agent's own screenshot tool cannot save files, so these are the pictures a person can look at).
"""

START = """@echo off
rem Opens QGIS 4.2.3 with the Cartogen plugin installed from 1_plugin and the evidence watcher (no window).
setlocal
set PKG=%~dp0
set PKG=%PKG:~0,-1%
set QGIS=C:\\Program Files\\QGIS 4.2.3
if not exist "%QGIS%\\bin\\qgis-bin.exe" for /d %%D in ("C:\\Program Files\\QGIS*") do if exist "%%D\\bin\\qgis-bin.exe" set QGIS=%%D
if not exist "%QGIS%\\bin\\qgis-bin.exe" (echo Cannot find qgis-bin.exe. Edit the QGIS line of this file. & exit /b 2)
set CARTOGEN_SMOKE_DIR=%PKG%
set PLUGINS=%APPDATA%\\QGIS\\QGIS4\\profiles\\default\\python\\plugins
rem Always install the plugin that is IN THIS PACKAGE (an older copy left in the profile made earlier runs test the wrong version). QGIS must be closed, or the old files are locked.
tasklist /fi "imagename eq qgis-bin.exe" 2>nul | find /i "qgis-bin.exe" >nul
if not errorlevel 1 (echo QGIS is still open. Close it first, then run this file again, so the plugin of this package can be installed. & exit /b 3)
if exist "%PLUGINS%\\cartogen_ai_plugin" rmdir /s /q "%PLUGINS%\\cartogen_ai_plugin"
mkdir "%PLUGINS%" 2>nul
powershell -NoProfile -Command "Expand-Archive -Force -Path (Get-ChildItem '%PKG%\\1_plugin\\cartogen_ai_v*.zip' | Select-Object -First 1).FullName -DestinationPath '%PLUGINS%'"
rem Write CARDS_FILLED.md and the results file before anything else, with plain Python, so the agent has its cards even if QGIS fails to start.
rem setlocal/endlocal: python-qgis.bat changes PATH, PYTHONPATH and other settings, and QGIS must NOT inherit those when it is started below.
setlocal
call "%PKG%\\PY.bat" "%PKG%\\tools\\prepare_run.py" "%PKG%"
endlocal
start "" /max "%QGIS%\\bin\\qgis-bin.exe" --code "%PKG%\\tools\\smoke_watch_start.py" "%PKG%\\3_test_files\\smoke_start.qgz"
"""

HEADLESS = """@echo off
set PKG=%~dp0
set QGIS=C:\\Program Files\\QGIS 4.2.3
if not exist "%QGIS%\\bin\\python-qgis.bat" for /d %%D in ("C:\\Program Files\\QGIS*") do if exist "%%D\\bin\\python-qgis.bat" set QGIS=%%D
if not exist "%QGIS%\\bin\\python-qgis.bat" (echo Cannot find python-qgis.bat. Edit the QGIS line of this file. & exit /b 2)
set ROWS=
if /i "%1"=="dry" set ROWS=--rows H1-rates-crude
call "%QGIS%\\bin\\python-qgis.bat" "%PKG%tools\\run_smoke_headless.py" --out "%PKG%results" --plugin-src "%PKG%plugin" --rows-file "%PKG%docs\\AGENT_RUN_ROWS.json" %ROWS%
echo Exit code %errorlevel%. Now open results\\SUMMARY.md.
"""

PYBAT = """@echo off
rem Runs QGIS's own Python with the given arguments:  PY.bat 6_tools\\mcp_probe.py ...
set QGIS=C:\\Program Files\\QGIS 4.2.3
if not exist "%QGIS%\\bin\\python-qgis.bat" for /d %%D in ("C:\\Program Files\\QGIS*") do if exist "%%D\\bin\\python-qgis.bat" set QGIS=%%D
if not exist "%QGIS%\\bin\\python-qgis.bat" (echo Cannot find python-qgis.bat. Edit the QGIS line of this file. & exit /b 2)
call "%QGIS%\\bin\\python-qgis.bat" %*
"""

CRISIS = """@echo off
rem RUN_CRISIS.bat [cache]: the live crisis scenarios (Yemen, Ukraine, Syria, Iraq, Lebanon, regional hazard watch) with QGIS's own Python: real data from HDX, OCHA HAPI, USGS, GDACS and NASA EONET,
rem each item falling back to a dated snapshot only if its live service fails. Writes results\\crisis\\ (RESULTS.csv, SUMMARY.md, provenance.json and, per scenario, the map picture, dashboard and ATTRIBUTION.md).
set PKG=%~dp0
set QGIS=C:\\Program Files\\QGIS 4.2.3
if not exist "%QGIS%\\bin\\python-qgis.bat" for /d %%D in ("C:\\Program Files\\QGIS*") do if exist "%%D\\bin\\python-qgis.bat" set QGIS=%%D
if not exist "%QGIS%\\bin\\python-qgis.bat" (echo Cannot find python-qgis.bat. Edit the QGIS line of this file. & exit /b 2)
set MODE=live
if /i "%1"=="cache" set MODE=cache
call "%QGIS%\\bin\\python-qgis.bat" "%PKG%tools\\crisis_scenarios.py" --out "%PKG%results\\crisis" --plugin-src "%PKG%plugin" --mode %MODE%
echo Exit code %errorlevel%. Now open results\\crisis\\SUMMARY.md.
"""

RECORD = """@echo off
rem RECORD.bat <row id> <PASS|PARTIAL|FAIL|SKIP> "one line"   : records a result from a terminal (the agent writes the CSV line itself)
call "%~dp0PY.bat" "%~dp0tools\\record_result.py" %*
"""

EVERYTHING = """@echo off
rem Runs the whole test: the program-checked rows, then QGIS with the evidence watcher, reopened after a crash, then the report. Keep this window open.
setlocal
set PKG=%~dp0
set PKG=%PKG:~0,-1%
set PLUGINS=%APPDATA%\\QGIS\\QGIS4\\profiles\\default\\python\\plugins
rem Always install the plugin that is IN THIS PACKAGE (an older copy left in the profile made earlier runs test the wrong version). QGIS must be closed, or the old files are locked.
tasklist /fi "imagename eq qgis-bin.exe" 2>nul | find /i "qgis-bin.exe" >nul
if not errorlevel 1 (echo QGIS is still open. Close it first, then run this file again, so the plugin of this package can be installed. & exit /b 3)
if exist "%PLUGINS%\\cartogen_ai_plugin" rmdir /s /q "%PLUGINS%\\cartogen_ai_plugin"
mkdir "%PLUGINS%" 2>nul
powershell -NoProfile -Command "Expand-Archive -Force -Path (Get-ChildItem '%PKG%\\1_plugin\\cartogen_ai_v*.zip' | Select-Object -First 1).FullName -DestinationPath '%PLUGINS%'"
rem Write CARDS_FILLED.md and the results file before anything else, with plain Python, so the agent has its cards even if QGIS fails to start.
rem setlocal/endlocal: python-qgis.bat changes PATH, PYTHONPATH and other settings, and QGIS must NOT inherit those when it is started below.
setlocal
call "%PKG%\\PY.bat" "%PKG%\\tools\\prepare_run.py" "%PKG%"
endlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%PKG%\\tools\\supervisor.ps1" -Pkg "%PKG%"
echo.
echo Finished. Open results\\REPORT.md.
"""

AUTOPILOT = """@echo off
rem The autopilot (testers: the Codex and Gemini CLIs only). Nothing to install except the CLIs themselves, signed in once. First time:  AUTOPILOT.bat selftest ,  AUTOPILOT.bat grant --yes ,
rem AUTOPILOT.bat run --only A1-layout-script,A2-settings-connections  (a two-row trial), then  AUTOPILOT.bat run     Other commands: status, playbook.
rem Exit code 0 ok, 1 untrusted rows, 3 needs the owner, 75 parked for a quota (run the same command again later).
setlocal
set PKG=%~dp0
set PKG=%PKG:~0,-1%
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%PKG%\\tools\\run_autopilot.py" --package "%PKG%" %*
) else (
  call "%PKG%\\PY.bat" "%PKG%\\tools\\run_autopilot.py" --package "%PKG%" %*
)
"""

ANALYZE = """@echo off
rem Writes results\\REPORT.md. Uses QGIS's own Python (PY.bat), so no separate Python install is needed.
call "%~dp0PY.bat" "%~dp0tools\\analyze_smoke_run.py" "%~dp0results" "%~dp0cards.json"
echo.
echo Done. Open results\\REPORT.md.
"""


def build_stamp():
    """Which commit the package was built from, so the watcher (and the owner) can tell a new package from an old one unzipped over the same folder name. Pure apart from a git call."""
    import datetime
    import subprocess
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=20, check=False).stdout.strip() or "unknown"  # noqa: S607
    except (OSError, subprocess.SubprocessError):
        sha = "unknown"
    return f"{sha} built {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"


def machine_map():
    doc = json.loads((REPO / "docs" / "AGENT_RUN_ROWS.json").read_text(encoding="utf-8"))
    out = {}
    for r in doc["rows"]:
        out.setdefault(r["covers_row"], []).append(r["id"])
    return out, doc["rows"]


def build(plugin_zip, out_dir):
    plugin_zip = Path(plugin_zip).resolve()
    v = full.v2.version()
    if f"_v{v}.zip" not in plugin_zip.name:
        raise SystemExit(f"{plugin_zip.name} is not the {v} build")
    crisis_spec = json.loads((REPO / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
    rows = full.all_rows(full.load()) + crisis_data.card_rows(crisis_spec)           # PLAN-092: the live-data rows (session G) follow the rows of sessions A to F
    mm, machine_rows = machine_map()
    cards = smoke_cards.make_cards(rows, mm)
    unknown = sorted(set(mm) - {r["id"] for r in rows})
    if unknown:
        raise SystemExit(f"agent-run rows cover hand rows that do not exist: {unknown}")
    top = f"cartogen_ai_computer_use_{v}"
    out = Path(out_dir) / f"{top}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        full.main(["x", "--plugin-zip", str(plugin_zip), "--out-dir", tmp])             # the same inputs, plugin zip and SHA-256 list as the full smoke package
        base = zipfile.ZipFile(next(Path(tmp).glob("cartogen_ai_full_smoke_*.zip")))
        runnable = [c for c in cards if c["can_run"]]
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in base.namelist():
                parts = name.split("/", 1)
                if len(parts) == 2 and parts[1].startswith(("3_test_files/", "1_plugin/")):
                    z.writestr(f"{top}/{parts[1]}", base.read(name))
            readme = README.format(v=v, n=len(cards), m=len(machine_rows), k=len(runnable), h=len(cards) - len(runnable))
            z.writestr(f"{top}/README.txt", readme.replace("\n", "\r\n"))
            z.writestr(f"{top}/HAIKU_PROMPT.md", PROMPT + "\n")
            stamp = build_stamp()
            z.writestr(f"{top}/BUILD.txt", stamp + "\n")
            z.writestr(f"{top}/FIRST_MESSAGE.txt", FIRST_MESSAGE.format(stamp=stamp, prompt=PROMPT))
            z.writestr(f"{top}/cards.json", json.dumps(cards, indent=1, ensure_ascii=False))
            z.writestr(f"{top}/CARDS.md", "\n\n---\n\n".join(smoke_cards.card_text(c) for c in cards) + "\n")
            for name, text in (("START_QGIS.bat", START), ("RUN_HEADLESS.bat", HEADLESS), ("ANALYZE.bat", ANALYZE), ("PY.bat", PYBAT), ("RECORD.bat", RECORD), ("RUN_EVERYTHING.bat", EVERYTHING), ("AUTOPILOT.bat", AUTOPILOT), ("RUN_CRISIS.bat", CRISIS)):
                z.writestr(f"{top}/{name}", text.replace("\n", "\r\n"))
            for t in TOOLS:
                z.write(HERE / t, f"{top}/tools/{t}")
            z.write(REPO / "tests" / "fixtures" / "routing_requests.json", f"{top}/tools/routing_requests.json")      # request_costs.py judges the first tool of each C26 request against it
            z.write(HERE / "run_autopilot.py", f"{top}/tools/run_autopilot.py")                  # PLAN-085: the no-person runner
            for p in sorted((HERE / "autopilot").glob("*.py")):
                z.write(p, f"{top}/tools/autopilot/{p.name}")
            z.write(REPO / "docs" / "autopilot_playbook.json", f"{top}/docs/autopilot_playbook.json")
            z.write(REPO / "docs" / "AUTOPILOT_PLAYBOOK.md", f"{top}/AUTOPILOT_PLAYBOOK.md")
            for t in SIX_TOOLS:
                z.write(HERE / t, f"{top}/6_tools/{t}")
            z.write(HERE / "layout_check_script.py", f"{top}/2_layout_check/layout_check_script.py")
            z.write(REPO / "docs" / "AGENT_RUN_ROWS.json", f"{top}/docs/AGENT_RUN_ROWS.json")
            z.write(REPO / "docs" / "CRISIS_SCENARIOS.json", f"{top}/docs/CRISIS_SCENARIOS.json")                # PLAN-092: the live crisis scenarios and their snapshots
            for p in sorted((HERE / "crisis_cache").glob("*")):
                z.write(p, f"{top}/tools/crisis_cache/{p.name}")
            for p in sorted((REPO / "src" / "cartogen_ai").rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                    z.write(p, f"{top}/plugin/cartogen_ai/{p.relative_to(REPO / 'src' / 'cartogen_ai').as_posix()}")
            z.writestr(f"{top}/results/README.txt", "Everything the run writes goes here. Send this whole folder back.\r\n")
        base.close()
    return out, len(cards), len(runnable)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin-zip", required=True)
    ap.add_argument("--out-dir", default=str(REPO / "dist"))
    a = ap.parse_args()
    path, n, k = build(a.plugin_zip, a.out_dir)
    print(f"wrote {path}: {n} cards, {k} for the agent")
