"""Builds the computer-use smoke package for a Haiku-class agent driving a real desktop QGIS 4.2.3:

    python tools/build_computer_use.py --plugin-zip dist/cartogen_ai_v<version>.zip [--out-dir DIR]

Contents: every smoke row as ONE short card (cards.json / CARDS.md), the in-QGIS evidence watcher (no window) that saves the evidence when the agent writes its result line, the headless runner that checks the
numbers of the machine-checkable rows with no agent at all, the test inputs of the full smoke package (same files, same SHA-256 list), the plugin zip, one start script per job, a short
prompt for the agent, and the analysis script that refuses to trust a PASS without program-made evidence. Rows that need a second program or a fluent reader are on their cards as 'human row'."""
import argparse
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import build_full_smoke as full  # noqa: E402
import crisis_data  # noqa: E402
import row_setup  # noqa: E402
import smoke_cards  # noqa: E402

SIX_TOOLS = ("mcp_probe.py", "check_workflow_file.py", "summarize_usage_log.py", "verify_inputs.py")         # the rows say `python 6_tools/...`; PY.bat runs them with QGIS's own Python
TOOLS = ("record_result.py", "supervisor.ps1", "smoke_cards.py", "smoke_watch.py", "smoke_watch_start.py", "prepare_run.py", "row_setup.py", "row_driver.py", "kit_requests.py", "smoke_core.py", "run_smoke_headless.py", "analyze_smoke_run.py", "request_costs.py", "collect_evidence.py",
         "make_full_smoke_fixtures.py", "verify_inputs.py", "mcp_probe.py", "check_workflow_file.py", "crisis_data.py", "crisis_scenarios.py", "stall_check.py", "reply_checks.py", "run_pause.py", "model_preflight.py",
         "run_hygiene.py")
# mcp_probe.py and check_workflow_file.py: run_smoke_headless imports them from tools/ for rows H22 to H24; with them only in 6_tools/ those rows
# ended in ModuleNotFoundError when the package ran (found by the rc13 test audit, 2026-12-10).

PROMPT = r"""You are the tester. Your job is to finish the whole Cartogen AI smoke test on this Windows 11 PC, by yourself, from the screen, the mouse and the keyboard. A SCRIPT inside QGIS does all the setup and file work for every row; you only click inside the Cartogen AI plugin and judge what you see. You never need to type in Command Prompt or PowerShell, never type a file path of your own (a path that a card's chat prompt gives word for word is part of that prompt: type it exactly as written), never open File Explorer to look for a file, never start or restart QGIS yourself (the script and RUN_EVERYTHING do), and never open another program. Do not stop to ask unless the STOP list below applies. Work until every row has a result.

HOW THIS WORKS (there is no panel to use)
- Everything for the row that is open now is in ONE file with a short path: C:\rc21test\CARD.md. Open it with your file tools (or File Explorer's Preview pane). The script writes the next row's card into the same file by itself, about 30 seconds after you finish a row. If the file says EVERY ROW HAS A RESULT you are done. If it is missing, results\CURRENT_CARD.md holds the same text, and CARDS_FILLED.md in the package folder lists every card as a last resort (read it only; the script sets rows up, you do not).
- Before you see a card the script has already: made the row's own copy of the test files in C:\rc21test\<row code>, started the row's project (empty, or a copy of smoke_start.qgz), loaded the layers the old hand sheet told a tester to add, SAVED the project, and started a fresh chat. The card lists what was done under "DONE FOR YOU BY THE SCRIPT". Do not repeat any of it. When a chat prompt needs a file path, the card gives it in full, starting with C:\rc21test\. Typing that path as part of the prompt is allowed and expected (in the 2026-12-20 run row E3 never ran because the tester thought it was not).
- You do the card's steps on the QGIS screen. Then you write ONE line into C:\rc21test\RESULT.txt (create it if it is missing) in exactly this form:   ROW | STATUS | note | what you did and saw
  ROW is the row's id exactly as the card's heading gives it (for example L5-lebanon-health-access), so the line can never be taken for another row. STATUS is PASS, PARTIAL, FAIL or SKIP. The note is one line. The last part says what you did and saw, in plain sentences. Write only the open row's line, one line, and replace whatever RESULT.txt held: never write lines for rows you have not done. The script moves each line it has read into RESULT.txt.done; that is normal, never write into RESULT.txt.done. Writing that file is the only report. A program inside QGIS reads it a few seconds later, records the result line itself and saves the evidence: a picture of the screen, the layer list, the project state, the log and the plugin's own record of the tools it called. After the result line you wait: do not touch QGIS until C:\rc21test\CARD.md shows a new row id on its first line.
- Some cards ask you to make the Cartogen panel narrow, normal or wide by writing ONE word into C:\rc21test\PANEL.txt (narrow, normal or wide). Write it with your file tools, the same way as RESULT.txt; the script sets the panel within a few seconds and writes what it did into C:\rc21test\PANEL_DONE.txt. Never drag the panel's edge or title bar.
- A card may ask you to make an open Cartogen window as narrow as it goes by writing ONE word into C:\rc21test\WINDOW.txt (narrow or normal), the same way; the script resizes the window and writes what it did into C:\rc21test\WINDOW_DONE.txt. Never drag a window's edge.

START
1. Open File Explorer, go to the package folder and double-click RUN_EVERYTHING.bat ONCE. It runs the program-checked rows, opens QGIS and reopens it after a crash. Leave its black window open. It takes up to a minute before anything shows: never start it a second time while a black window of it is open (a second start now stops by itself and says so; close that second window).
   If its black window says "QGIS is still open", close QGIS (File > Exit; a frozen one: Task Manager > End task) and double-click RUN_EVERYTHING.bat again.
2. RUN_EVERYTHING first asks the plugin's model one tiny question (up to 8 minutes with its one retry). If its black window says MODEL CHECK FAILED, QGIS does not open: read C:\rc21test\CARD.md, tell the owner its first line and stop. Otherwise it runs the live crisis program without a model and then opens QGIS: wait until QGIS has opened and C:\rc21test\CARD.md exists (look every 2 minutes, up to 20 minutes). Open results\watcher.log: it should end with "watcher running" and then "row driver: <row> is ready". If it says START-UP FAILED, write that line as the note of a SKIP for the first row and carry on.

THE LOOP (repeat until CARD.md says every row has a result)
1. Read C:\rc21test\CARD.md. Use the row id on its first line.
2. Do exactly the steps under DO on the QGIS screen. Chat prompts go in the Cartogen AI chat exactly as written, one at a time; wait for each reply to finish before the next. Plugin downloads (OSM, HDX, WorldPop, STAC) are the plugin working, not you opening a website.
3. Write the one line into C:\rc21test\RESULT.txt. PASS only if every PASS ONLY IF condition is true on the screen. Not sure = PARTIAL. A step that fails = FAIL, and say which step. A step the card says you cannot do (a browser, another program) is not a fail: say so in the note and give PARTIAL at best.
The report marks every line as written by you and only believes it when the evidence from the script and the plugin's own record agree.

PANELS AND QUESTIONS FROM THE PLUGIN (answer them: the owner allows it and the rows need it)
- The plugin often answers a request first with a confirm panel instead of the result: a 'Why this prompt' box ending 'Reply to send this, or tell me what to change', or a task card ending 'Reply to confirm, or type what to change'. Type yes in the chat box and press Enter. This is part of the row, whether or not the card mentions it.
- When the plugin asks a clarifying question ('Which hazard specifically?', 'Which neighbourhood?'), answer it in a few words with the answer that fits the row's scenario as the card describes it (the place, the data, the goal the card names). If the card gives no answer, reply 'all of them' (or 'the whole area the card names').
- A second 'You' bubble with the plugin's rewritten request may then appear: the plugin wrote it, it is normal.
- A card with buttons (Send to cloud, Apply, Cancel ...) is part of the row: press the button the step names, or else the card's main button, ONCE. When the step says what to do with a second card, do that. Do only what each step asks; do not repeat a step to get a different answer, and list every card you pressed in your result line as: card: <its title> -> <button>.
- Answering a panel or a question is NOT resending the prompt. Do it each time one appears, and list every answer in the last part of your result line as:  answered: <panel or question> -> <what you typed>.

PAUSE INSTEAD OF SKIP (a pause keeps the row open; nothing is lost)
- If you have to wait for the owner, or the model cannot answer (usage limit, quota, no credits, not signed in, rate limit), do NOT write SKIP. Write this one line into C:\rc21test\RESULT.txt:   ROW | PAUSE | the exact words on screen
  then reply to the owner with those words and what they need to do, and stop. The script stops the row's timers and puts a PAUSED note on top of CARD.md.
- When the owner says it works again: write   ROW | RESUME | what changed   into RESULT.txt, then carry on with the open row from the step that stopped (sending the prompt that failed once more is allowed after a RESUME). If QGIS is closed by then, double-click RUN_EVERYTHING.bat first: it starts again at the open row, set up again from nothing, so do that row from its FIRST step (CARD.md says so).
- The script may pause the run by itself (CARD.md then starts with PAUSED by the supervisor): when nothing has changed for 30 minutes, or when the plugin's own record shows a usage-limit error. Read why; when you carry on working the pause ends by itself.
- If CARD.md starts with PAUSED when you open it (for example in a new session), the run is waiting: read why, and write RESUME only when the cause is gone.
- If CARD.md starts with MODEL CHECK FAILED, the run never started: tell the owner those words and stop. Write nothing into RESULT.txt.

SETTINGS: you MAY change Cartogen AI's settings (Settings window, Connections window, Privacy window), QGIS project settings, QGIS's own Settings > Options pages and the Plugins > Manage and Install Plugins list whenever a card tells you to, exactly as it says; that is part of the test. The first rows (C45A to C56B) test the build itself and ask for these. Write each change into the last part of your line. The script puts the settings it resets back by itself. You never change Windows settings and never touch an API key.

WHEN SOMETHING GOES WRONG (fix it yourself)
- QGIS looks frozen ("Not Responding"): tools can block it for up to 6 minutes. Wait, look at the screen every minute, click nothing. After 8 minutes with no change: write FAIL with the note "no reply"; if QGIS still does not answer after 3 more minutes, open Task Manager (Ctrl+Shift+Esc), select QGIS, End task. RUN_EVERYTHING reopens it and the script sets the same row up again from the start.
- QGIS closes or a crash window appears (qgiscrashhandler): click "Close" / "Don't send". Write FAIL for the row that was open with the note "QGIS crashed during this row". QGIS comes back within seconds (RUN_EVERYTHING's window must stay open); the script then sets up the next row, or the same one again. If the same row crashes QGIS 3 times, write SKIP with the note "crashes QGIS" and go on.
- The QGIS window is hidden, or a browser or viewer has come to the front and blocks your clicks: click the QGIS button on the taskbar once, then carry on.
- The card says THE SCRIPT COULD NOT DO something and a step depends on it: SKIP with those words. Do not work around it.
- A row cannot be done as written (a file or program the card names is not there): SKIP with the exact reason.
- The Claude app refuses an action you need: do NOT retry it and do not look for another way round. Write SKIP for that row with the note "blocked by the Claude app: <the action>", go on, and list every blocked action in your final message.

PERMISSION PROMPTS: the Claude app asks the owner to allow each app once per session. If a prompt for QGIS, File Explorer or Task Manager is waiting, wait for it; do not try to work around it. If you have waited more than 2 minutes, write a PAUSE line (see PAUSE INSTEAD OF SKIP) so the row is not cut short. A Windows "Open File - Security Warning" for a .bat file: click Run.

LIMITS (these are the only STOP cases)
- Never enter, read out, search for or change an API key or password. If a card needs the model and it is not connected or cannot answer, write a PAUSE line with the words on screen (see PAUSE INSTEAD OF SKIP), never a SKIP.
- Only touch QGIS, C:\rc21test\CARD.md and RESULT.txt, and the package folder's RUN_EVERYTHING.bat (you may read any file in its results folder). Web browsers are look-only for you: never rely on one, skip a step that needs one and say so. Do not install software, change Windows settings, or open websites.
- The QGIS Python console is used ONLY for lines that a card gives you word for word (a few cards have a short one). Type those exactly, nothing else.
- Do not paste with Ctrl+V yourself. Typing with your type tool is fine: just read the chat box before you press Enter and retype if the text is not what the card says.
- Never claim a result you did not see. A wrong PASS is worse than a SKIP.

WHEN EVERY ROW HAS A RESULT
Do not run ANALYZE.bat. RUN_EVERYTHING writes results\REPORT.md by itself within about 2 minutes of the last result line, once the last row's evidence is saved, while QGIS stays open. Look for it every 2 minutes (up to 15 minutes; if it is still missing, say so and name results\supervisor.log), open it, and reply with its totals and the rows marked UNSUPPORTED or FAIL, each with your note, plus the list of blocked actions if there were any. Then stop.

IF YOUR SESSION RUNS OUT OF ROOM: nothing is lost. A new session picks up at the first row with no line in results\RESULTS_GUI.csv, which is the row C:\rc21test\CARD.md shows. Say in your last message which row you were on.
"""

FIRST_MESSAGE = r"""I AM THE OWNER OF THIS PC AND OF THIS TEST, AND I AUTHORISE YOU TO RUN THE WHOLE THING NOW. I am typing this myself. Do not ask me to confirm and do not summarise the plan first: do the work below, in order, until every row has a result. I will be nearby for the first few minutes to click Allow on app permission prompts, then away.

PACKAGE FOLDER: <PASTE THE FULL PATH OF THE NEW, FRESHLY UNZIPPED cartogen_ai_computer_use FOLDER HERE>
CHECK FIRST: open BUILD.txt in the package folder (File Explorer, Preview pane). It must read "{stamp}" (the commit and the build time). If it reads anything else, or the folder has no BUILD.txt, you are in an OLD folder: stop and tell me.
MODEL IN THE PLUGIN: <NAME OF THE MODEL OR CLI CONNECTION ALREADY SET UP IN CARTOGEN AI> (it is already connected and tested in this QGIS profile; you never need a key).

{prompt}
FIRST ACTION: open File Explorer, go to the PACKAGE FOLDER above, double-click RUN_EVERYTHING.bat (if Windows shows an "Open File - Security Warning", click Run), and wait for the QGIS window (there is no panel). Then open C:\rc21test\CARD.md and do the rows as described above.
Reply only when every row has a result (then give the REPORT.md summary), or when a STOP case applies.
"""

SCENARIO_LIMITS = r"""
HARD LIMITS AGAINST LOOPING (the owner is not at the PC, so these are binding; the supervisor enforces the first two even if you do not)
- At most 40 minutes per row, not counting time paused. When 40 working minutes have passed since the row's card appeared, write the result with what you have (PARTIAL if some prompts worked, else FAIL or SKIP) and wait for the next card.
- At most 5 hours for the whole run. After that, stop and give your final message.
- A prompt is sent ONCE. If the chat does not reply, wait up to 8 minutes (a tool can block QGIS that long), then write FAIL with the note "no reply to prompt N" for the row. Never send the same prompt again, never rephrase it, never try a different route. Typing yes at a confirm panel, or answering the plugin's question, is not a resend: do it (see PANELS AND QUESTIONS FROM THE PLUGIN). The one allowed resend is the prompt that failed because of the model connection, after a RESUME.
- The same screen action (a click, a key, a scroll) at most 2 times in a row. If the screen did not change after the second try, stop trying: write FAIL with the exact step and go on.
- Never take more than 3 screenshots without doing a step; look, then act, then look.
- If the model connection in the plugin shows an error (usage limit, no credits, no key, not signed in, rate limit), do NOT fix it and do NOT write SKIP: write the PAUSE line "ROW | PAUSE | model connection: <the words on screen>" for the open row only, tell the owner, and stop (see PAUSE INSTEAD OF SKIP). Never write lines for rows you have not run.
- If a data service is down (the reply says so), that is SKIP "service down" for that prompt, not a reason to retry.
- If you notice you are repeating yourself or are unsure which row you are on: stop, read C:\\rc21test\\CARD.md once, and carry on from its first line. Do not start over.
"""

SCENARIO_PROMPT = PROMPT.replace("finish the whole Cartogen AI smoke test", "finish the six live crisis scenarios L1 to L6 of the Cartogen AI smoke test").replace(
    "\nWHEN EVERY ROW HAS A RESULT", SCENARIO_LIMITS + "\nWHEN EVERY ROW HAS A RESULT")

SCENARIO_README = """Cartogen AI {v} - the six crisis scenarios L1 to L6 for Haiku on the screen (computer use)

WHAT IT IS
  Six rows, one per live scenario: L1 Yemen, L2 Ukraine, L3 Syria, L4 Iraq, L5 Lebanon, L6 Middle East hazard watch. Each row is a short list of chat prompts that Haiku types into the Cartogen AI chat in QGIS
  (see CARDS.md; the prompts are the ones of L1-L6_chat_prompts.md). A script inside QGIS sets every row up (saved empty project, fresh chat) and a watcher saves the evidence (screen picture, layer table, the plugin's own
  tool record) when Haiku writes its result line. Haiku only types the prompts, looks, and judges. A program (no model) runs the same six scenarios as RUN_CRISIS.bat first and writes results\\crisis\\SUMMARY.md, so you can
  compare what the chat produced with what the tools can produce.

BEFORE THE RUN (once, by you; these need a login or a choice an agent must not make)
  1. QGIS 4.2.3 installed. Unzip this package into a NEW, EMPTY, short folder (for example C:\\test\\l1l6). results\\ENVIRONMENT.json must show the commit of BUILD.txt.
  2. Open START_QGIS.bat once, then in Cartogen AI open Settings > Connections and press Test on the connection that works (Codex CLI is the one used for tests; the OpenRouter key has no credits). It must say OK.
     Write the connection name into results\\ENVIRONMENT_NOTE.txt. If it is not OK, RUN_EVERYTHING stops at its model check (MODEL CHECK FAILED); fix it first. Close QGIS.
  3. Windows 11: display scale 100 percent, one monitor, screen and sleep set to Never.
  4. Claude desktop app, model Haiku, computer use on. Allow QGIS and File Explorer when it asks (once per session).

THE RUN
  Open the Claude desktop app, choose Haiku, switch computer use on, fill the two <...> lines of FIRST_MESSAGE.txt and send it as the first message. Haiku double-clicks RUN_EVERYTHING.bat, which runs the crisis
  scenarios without a model, opens QGIS, sets rows up and reopens QGIS after a crash. Nobody has to do anything after the first 5 minutes.

LIMITS THAT STOP A LOOP (nothing here can run for ever)
  - Haiku: 40 minutes per row, 5 hours in all, every prompt sent once, no repeated click more than twice, no model-connection repair (HAIKU_PROMPT.md, "HARD LIMITS").
  - The supervisor (RUN_EVERYTHING.bat): first asks the plugin's model one tiny question and stops with MODEL CHECK FAILED (nothing run, nothing skipped) if it cannot answer; closes everything after
    600 minutes (time paused not counted, up to 8 hours of it), and starts QGIS at most 8 times. A row still open after 50 minutes, or 8 minutes per numbered prompt of its card when that is
    longer (time paused not counted), gets its line from tools\\stall_check.py: PARTIAL when requests reached the plugin (the replies are then judged by program, see below), SKIP when none did.
    A row in which nothing has changed for 30 minutes is not cut short: the run PAUSES (results\\PAUSED.json, a note on top of CARD.md) and carries on by itself when the row moves again; after
    40 paused minutes the supervisor stops the run (a row that had sent requests then gets PARTIAL) and the next RUN_EVERYTHING starts at the first row with no result. The run also pauses by
    itself when the plugin's own record shows a usage-limit error from the model (PLAN-108, PLAN-109).
  - Haiku pauses instead of skipping when the model hits a usage limit or it has to wait for you ('ROW | PAUSE | why' in RESULT.txt); you tell it when to carry on ('ROW | RESUME').
  - Haiku answers the plugin's confirm panels (yes) and its clarifying questions (the answer that fits the scenario) and lists each answer in its result line.
  - REPORT.md is written by the supervisor as soon as every row has a result and the last row's evidence is saved; Haiku is never asked to run ANALYZE.bat.
  - After the run, REPORT.md has a section "Reply checks made by the program": the HOT credit wording, the density figures per area and the HAPI join are read from the plugin's own records, not left to the tester.

WHEN IT IS OVER
  Open results\\REPORT.md (the totals; a PASS counts only with the program-made evidence), results\\crisis\\SUMMARY.md (the no-model run of the same scenarios) and results\\request_costs.md. Send back the results folder.

SAID PLAINLY
  Not yet run: Haiku on a real screen with these six rows has never been done. The row setup and the watcher ran on a real Windows QGIS before, the stall breaker and time limit in supervisor.ps1 are new and were not run
  on Windows (no PowerShell in the cloud session where this was built). Haiku's choices and how the maps look are judged on the screen; only the evidence is checked by a program.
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
  6. After a crash the supervisor (RUN_EVERYTHING) reopens QGIS by itself, up to 40 times; the agent writes FAIL 'QGIS crashed during this row' for the row that was open and goes on.
  7. UNZIP INTO A NEW, EMPTY FOLDER (never over an older copy). results\\ENVIRONMENT.json must show "package <commit> built <date>"; "no BUILD.txt" means old files.
  8. STAY FOR THE FIRST 5 MINUTES. The Claude app asks your permission once per app per session ("Allow for this session"): allow QGIS, File Explorer and Task Manager when asked. Browsers are look-only and terminals
     click-only for the agent (fixed by the app), so rows that need them are skipped or marked Partial. Windows may ask "Open File - Security Warning" for the first .bat: choose Run.

LIVE CRISIS DATA (added 2026-12-17, PLAN-092)
  RUN_CRISIS.bat runs six scenarios on real, current open data (Yemen, Ukraine, Syria, Iraq, Lebanon, a regional hazard watch) with no model: results\\crisis\\SUMMARY.md, one folder per scenario with the map
  picture, the dashboard and ATTRIBUTION.md. A dated snapshot is used only for an item whose live service failed, and every result says which. RUN_EVERYTHING runs it too. The agent also has six live-data rows (L1 to L6).

THE RUN
  1. RUN_HEADLESS.bat dry   (one row, under a minute)   then   RUN_HEADLESS.bat   (all {m} rows). Open results\\SUMMARY.md.
  2. Open the Claude desktop app, choose Haiku, switch computer use on, fill the two <...> lines of FIRST_MESSAGE.txt (the package folder and the model name) and send it as the first message (HAIKU_PROMPT.md is the same instructions without the opening lines). Haiku opens RUN_EVERYTHING.bat itself (or you double-click it first).
     RUN_EVERYTHING runs the program-checked rows, opens QGIS (no panel) and reopens it after a crash. A script inside QGIS (tools\\row_setup.py) sets each row up (private files in C:\\rc21test, saved project with its layers, empty chat) and writes its card to C:\\rc21test\\CARD.md; Haiku only clicks in the plugin, judges, and writes one line into C:\\rc21test\\RESULT.txt; the same watcher records it and saves the evidence by itself.
  3. Haiku runs ANALYZE.bat at the end. Open results\\REPORT.md. Send back the whole results folder.
  If a Haiku session ends early, start a new one with the same message: it carries on at the first row with no result.

PAUSES, NOT SKIPS (PLAN-108, after the rc22 re-check run of 2026-12-20)
  RUN_EVERYTHING checks the plugin's model connection with one tiny question before row 1 and stops with MODEL CHECK FAILED if it cannot answer (results\\MODEL_CHECK.txt; nothing is run or
  skipped). During the run a usage limit, or a wait for you, makes the agent write 'ROW | PAUSE | why' instead of SKIP: the row stays open, its timers stop and CARD.md says PAUSED; it
  carries on after 'ROW | RESUME | what changed'. A row where nothing changes for 30 minutes is paused by the supervisor, not cut short, and so is a run whose model hits a usage limit. The agent answers the plugin's
  confirm panels and clarifying questions and lists its answers in the result line. REPORT.md is written as soon as every row has a result, with QGIS still open.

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
powershell -NoProfile -ExecutionPolicy Bypass -File "%PKG%\\tools\\supervisor.ps1" -Pkg "%PKG%" %*
if errorlevel 3 if not errorlevel 4 (echo. & echo MODEL CHECK FAILED: nothing was run. Read results\\MODEL_CHECK.txt, fix the connection, then run this file again. & exit /b 3)
if errorlevel 4 if not errorlevel 5 (echo. & echo This was a second start: the test is already running in another window. Close this window. & exit /b 4)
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


def build_stamp(plugin_label=""):
    """Which commit the package was built from, so the watcher (and the owner) can tell a new package from an old one unzipped over the same folder name. With `plugin_label` (the plugin
    zip is a build of another commit) it reads like the rc25 package: 'kit <commit> + plugin <label> built <time>'. Pure apart from a git call."""
    import datetime
    import subprocess
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=20, check=False).stdout.strip() or "unknown"  # noqa: S607
    except (OSError, subprocess.SubprocessError):
        sha = "unknown"
    when = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    return f"kit {sha} + plugin {plugin_label} built {when}" if plugin_label else f"{sha} built {when}"


def agent_part_rows():
    """PLAN-130: the parts of the 1.20.1 hand rows C45 to C56 that the agent can do inside QGIS. They run first, before sessions A to F, because they test the build under test. Pure."""
    doc = json.loads((REPO / "docs" / "COMPUTER_USE_AGENT_PARTS.json").read_text(encoding="utf-8"))
    return [dict(row) for row in doc["rows"]]


def machine_map():
    doc = json.loads((REPO / "docs" / "AGENT_RUN_ROWS.json").read_text(encoding="utf-8"))
    out = {}
    for r in doc["rows"]:
        out.setdefault(r["covers_row"], []).append(r["id"])
    return out, doc["rows"]


def build(plugin_zip, out_dir, scenarios_only=False, only_rows=(), plugin_label=""):
    plugin_zip = Path(plugin_zip).resolve()
    v = full.v2.version()
    if f"_v{v}.zip" not in plugin_zip.name:
        raise SystemExit(f"{plugin_zip.name} is not the {v} build")
    crisis_spec = json.loads((REPO / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
    rows = agent_part_rows() + full.all_rows(full.load()) + crisis_data.card_rows(crisis_spec)           # PLAN-092: the live-data rows (session G) follow the rows of sessions A to F
    mm, machine_rows = machine_map()
    if scenarios_only:                                         # L1 to L6 only: no program-checked rows, so nothing of docs/AGENT_RUN_ROWS.json is shipped or run
        rows = [r for r in rows if r["id"][:1] == "L" and r["id"][1:2].isdigit()]
        mm, machine_rows = {}, []
    if only_rows:                                              # a short package of named rows, like the rc25 four-row package (2026-12-22): no program-checked rows, no human rows
        wanted = [r.strip() for r in only_rows if r.strip()]
        missing = [w for w in wanted if not any(r["id"] == w or r["id"].split("-")[0] == w for r in rows)]
        if missing:
            raise SystemExit(f"--rows names rows that do not exist: {missing}")
        rows = [r for w in wanted for r in rows if r["id"] == w or r["id"].split("-")[0] == w]
        mm, machine_rows = {}, []
    cards = smoke_cards.make_cards(rows, mm)
    unknown = sorted(set(mm) - {r["id"] for r in rows})
    if unknown:
        raise SystemExit(f"agent-run rows cover hand rows that do not exist: {unknown}")
    top = f"cartogen_ai_scenarios_haiku_{v}" if scenarios_only else f"cartogen_ai_computer_use_{v}"
    prompt = SCENARIO_PROMPT if scenarios_only else PROMPT
    out = Path(out_dir) / f"{top}.zip"
    if only_rows and any(not c["can_run"] for c in smoke_cards.make_cards(rows, mm)):
        raise SystemExit("--rows named a human row; a short package holds only rows the agent can run")
    with tempfile.TemporaryDirectory() as tmp:
        full.main(["x", "--plugin-zip", str(plugin_zip), "--out-dir", tmp])             # the same inputs, plugin zip and SHA-256 list as the full smoke package
        base = zipfile.ZipFile(next(Path(tmp).glob("cartogen_ai_full_smoke_*.zip")))
        runnable = [c for c in cards if c["can_run"]]
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in base.namelist():
                parts = name.split("/", 1)
                if len(parts) == 2 and parts[1].startswith(("3_test_files/", "1_plugin/")):
                    data = base.read(name)
                    if plugin_label and parts[1] == "1_plugin/BUILD.txt":                  # the zip is a build of another commit than this kit: say which
                        data = re.sub(rb"(?m)^commit: .*$", f"commit: plugin {plugin_label}; test kit of this package: see BUILD.txt at the top".encode(), data)
                    z.writestr(f"{top}/{parts[1]}", data)
            readme = SCENARIO_README.format(v=v) if scenarios_only else README.format(v=v, n=len(cards), m=len(machine_rows), k=len(runnable), h=len(cards) - len(runnable))
            z.writestr(f"{top}/README.txt", readme.replace("\n", "\r\n"))
            z.writestr(f"{top}/HAIKU_PROMPT.md", prompt + "\n")
            stamp = build_stamp(plugin_label)
            z.writestr(f"{top}/BUILD.txt", stamp + "\n")
            z.writestr(f"{top}/FIRST_MESSAGE.txt", FIRST_MESSAGE.format(stamp=stamp, prompt=prompt))
            z.writestr(f"{top}/cards.json", json.dumps(cards, indent=1, ensure_ascii=False))
            z.writestr(f"{top}/CARDS.md", "\n\n---\n\n".join(smoke_cards.card_text(c) for c in cards).replace("<SHORT>", row_setup.WIN_ROOT) + "\n")
            scripts = (("START_QGIS.bat", START), ("ANALYZE.bat", ANALYZE), ("PY.bat", PYBAT), ("RECORD.bat", RECORD), ("RUN_CRISIS.bat", CRISIS),
                       ("RUN_EVERYTHING.bat", EVERYTHING.replace('-Pkg "%PKG%"', '-Pkg "%PKG%" -MaxMinutes 600 -StallMinutes 30 -RowMaxMinutes 50 -MinutesPerPrompt 8 -MaxStarts 8 -GiveUpMinutes 40')))
            if machine_rows:                                                                      # PLAN-109 F13: no program-checked rows, no scripts for them
                scripts += (("RUN_HEADLESS.bat", HEADLESS), ("AUTOPILOT.bat", AUTOPILOT))
            for name, text in scripts:
                z.writestr(f"{top}/{name}", text.replace("\n", "\r\n"))
            for t in TOOLS:
                z.write(HERE / t, f"{top}/tools/{t}")
            z.write(REPO / "tests" / "fixtures" / "routing_requests.json", f"{top}/tools/routing_requests.json")      # request_costs.py judges the first tool of each C26 request against it
            if machine_rows:
                z.write(HERE / "run_autopilot.py", f"{top}/tools/run_autopilot.py")                  # PLAN-085: the no-person runner
                for p in sorted((HERE / "autopilot").glob("*.py")):
                    z.write(p, f"{top}/tools/autopilot/{p.name}")
                z.write(REPO / "docs" / "autopilot_playbook.json", f"{top}/docs/autopilot_playbook.json")
                z.write(REPO / "docs" / "AUTOPILOT_PLAYBOOK.md", f"{top}/AUTOPILOT_PLAYBOOK.md")
            for t in SIX_TOOLS:
                z.write(HERE / t, f"{top}/6_tools/{t}")
            z.write(HERE / "layout_check_script.py", f"{top}/2_layout_check/layout_check_script.py")
            if machine_rows:                                                                      # its absence tells supervisor.ps1 to skip the program-checked rows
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
    ap.add_argument("--scenarios-only", action="store_true", help="build the lean L1-L6 package for Haiku (cartogen_ai_scenarios_haiku_<v>.zip)")
    ap.add_argument("--rows", default="", help="comma-separated row ids or codes (C45A,C48): a short package of only those rows, in that order")
    ap.add_argument("--plugin-label", default="", help="what the plugin zip is, for BUILD.txt, e.g. '1.20.1 test build 759ed151'")
    a = ap.parse_args()
    path, n, k = build(a.plugin_zip, a.out_dir, a.scenarios_only, a.rows.split(",") if a.rows else (), a.plugin_label)
    print(f"wrote {path}: {n} cards, {k} for the agent")
