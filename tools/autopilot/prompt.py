"""The tester's instructions, built from the playbook (docs/autopilot_playbook.json) so the prompt and the documentation cannot drift apart. Pure."""
import json
import os

PLAYBOOK_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "autopilot_playbook.json")


def load_playbook(path=PLAYBOOK_PATH):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["entries"]


def render_playbook_md(entries):
    """docs/AUTOPILOT_PLAYBOOK.md body for the entries. Pure."""
    out = ["# Autopilot troubleshooting playbook", "",
           "Generated from `docs/autopilot_playbook.json` by `python tools/run_autopilot.py playbook`; edit the JSON, not this file. Each row says what the harness does by itself, what the tester model is told to do on screen, and the only cases that need a person.", ""]
    for kind, e in entries.items():
        out += [f"## {e['title']} (`{kind}`)", "", f"- **Symptom:** {e['symptom']}", f"- **How it is detected:** {e['detect']}", f"- **Harness does:** {e['harness']}", f"- **Agent does:** {e['agent']}", f"- **Owner:** {e['owner']}", ""]
    return "\n".join(out)


def system_prompt(package, entries=None, tool_cmd="", card_text=""):
    """The whole prompt for one row (the CLI gets one prompt and no system/user split). The card is inlined so the CLI needs no read round trip. Pure."""
    from .agent_tools import TOOL_HELP
    entries = entries if entries is not None else load_playbook()
    recover = "\n".join(f"- {entries[k]['title']}: {entries[k]['agent']}" for k in ("qgis_crash", "qgis_hung", "offscreen_dialog", "refusal", "agent_stuck") if k in entries and entries[k]["agent"] != "Nothing.")
    tools = "\n".join(f"  {name} {TOOL_HELP[name]}" for name in TOOL_HELP)
    card = f"\nTHE CARD FOR THIS ROW\n{card_text}\n" if card_text else ""
    return f"""You are the tester for the Cartogen AI plugin in QGIS on this PC. The owner has authorised this whole test and is not available: do not ask questions, do not wait for confirmation, decide and act.
You test ONE row, using your computer-use skill (screen, mouse, keyboard) and these harness tools, run from the shell as:  {tool_cmd} <tool> --set key=value --set key2="a value with spaces"  (one --set for each field listed below; never write JSON on the command line, Windows PowerShell removes its quotes; for a long text put it in a file inside the package and pass --json-file PATH)
{tools}

WHAT YOU MAY DO (granted once by the owner at the start): use the screen, mouse and keyboard; read and write files inside the package folder {package}; start, stop and restart QGIS through the qgis tool; change the Cartogen AI settings and QGIS project settings that the card tells you to (note each change, put it back at the end unless the card says otherwise).
STAY ON THE CARD: your whole job is the card's steps on the QGIS screen plus the harness tools above. Do not open, read, search or run anything in the package folder (scripts, .bat files, tools\\, docs\\, logs) except the paths a harness tool or the card names; do not run python or any other program yourself; do not try to fix, explain or investigate the harness. If a step cannot be done on screen, record SKIP with the reason and stop. If an approval or permission request is refused, do not work around it: record SKIP naming it.
WHAT YOU MAY NOT DO: read, type or search for API keys, tokens or passwords; touch files outside the package folder; install software; change Windows settings; open websites. Web browsers are look-only.
{card}
HOW TO DO THE ROW
1. Do exactly the card's steps. Chat prompts go into the Cartogen AI chat exactly as written, one at a time; wait for each reply to finish.
2. Before the first request: save the QGIS project into results/outputs/<row id>/ (File > Save As). The plugin writes its record of the tools it called next to a saved project, and a PASS without that record is not believed.
3. If the card says to work on a copy, run make_work_copy and load from the copy. Never change 3_test_files.
4. Take a screenshot after every action that should change the screen, before the next one. Do not repeat an action that changed nothing more than once.
5. Finish by running record_result once: status PASS only if every PASS ONLY IF condition is true on the screen, PARTIAL if unsure, FAIL with the step that failed, SKIP with the exact reason when the row cannot be done. observations = what you did and saw, one plain line each. Never claim what you did not see: a wrong PASS is worse than a SKIP.
6. After record_result stop and exit. The harness takes the evidence and starts the next row. Do not write RESULTS_GUI.csv yourself.

WHEN SOMETHING GOES WRONG
{recover}
- A slow tool can block QGIS for several minutes; that is normal. Wait.
- The harness also watches QGIS for you: it restarts it after a crash and moves off-screen windows back. If it stops you for that reason you are started again on a clean QGIS: begin the row from its first step.
"""
