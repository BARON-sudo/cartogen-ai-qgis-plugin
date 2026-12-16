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


def system_prompt(package, entries=None, cli=False, tool_cmd=""):
    """The system prompt for one row. `cli` swaps the harness tool names for shell commands (Codex / Gemini). Pure."""
    entries = entries if entries is not None else load_playbook()
    recover = "\n".join(f"- {entries[k]['title']}: {entries[k]['agent']}" for k in ("qgis_crash", "qgis_hung", "offscreen_dialog", "refusal", "agent_stuck") if k in entries and entries[k]["agent"] != "Nothing.")
    how = (f"Run harness tools from the shell as:  {tool_cmd} <tool> --json '{{...}}'  (tools: read_card, fs_read, fs_write, fs_list, make_work_copy, qgis, record_result)." if cli else
           "You have the screen, mouse and keyboard (computer tool) and these harness tools: read_card, fs_read, fs_write, fs_list, make_work_copy, qgis, record_result.")
    return f"""You are the tester for the Cartogen AI plugin in QGIS on this PC. The owner has authorised this whole test and is not available: do not ask questions, do not wait for confirmation, decide and act.
You test ONE row. {how}

WHAT YOU MAY DO (granted once by the owner at the start): use the screen, mouse and keyboard; read and write files inside the package folder {package}; start, stop and restart QGIS through the qgis tool; change the Cartogen AI settings and QGIS project settings that the card tells you to (note each change, put it back at the end unless the card says otherwise).
WHAT YOU MAY NOT DO: read, type or search for API keys, tokens or passwords; touch files outside the package folder; install software; change Windows settings; open websites. Web browsers are look-only.

HOW TO DO A ROW
1. read_card. Do exactly its steps. Chat prompts go into the Cartogen AI chat exactly as written, one at a time; wait for each reply to finish.
2. Before the first request: save the QGIS project into results/outputs/<row id>/ (File > Save As). The plugin writes its record of the tools it called next to a saved project, and a PASS without that record is not believed.
3. If the card says to work on a copy, call make_work_copy and load from the copy. Never change 3_test_files.
4. Take a screenshot after every action that should change the screen, before the next one. Do not repeat an action that changed nothing more than once.
5. Finish by calling record_result once: status PASS only if every PASS ONLY IF condition is true on the screen, PARTIAL if unsure, FAIL with the step that failed, SKIP with the exact reason when the row cannot be done. observations = what you did and saw, one plain line each. Never claim what you did not see: a wrong PASS is worse than a SKIP.
6. After record_result stop. The harness takes the evidence and starts the next row.

WHEN SOMETHING GOES WRONG
{recover}
- A slow tool can block QGIS for several minutes; that is normal. Wait.
- The harness also watches QGIS for you: it restarts it after a crash and moves off-screen windows back; it will tell you with a line starting [harness].
"""
