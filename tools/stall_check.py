"""Decides whether the row that is open in a computer-use run has stalled or run out of time, and what to do about it. Pure Python, no QGIS, no model.

    python stall_check.py RESULTS_FOLDER --stall-minutes 30 --row-max-minutes 50 --give-up-minutes 40

Called by tools/supervisor.ps1 about once a minute (the supervisor lives outside QGIS, so it still works when QGIS shows "Not Responding").

Why this replaced the supervisor's own timer (Haiku L1-L6 run, 2026-12-20): the old timer wrote SKIP for a row that had produced no result line for 40 minutes, whatever the plugin was doing.
L1 was answering its fifth prompt when it was skipped (the plugin's last request finished a minute before the SKIP), because five prompts of a live row simply take about 40 minutes. So the
two limits are separate and honest:
  - stall    : nothing under the row's own output folder (the saved project, the plugin's per-request evidence, exported files) has changed for `stall` minutes.
  - row limit: the row has been open for `row_max` minutes, active or not, not counting the time the run was paused (tools/run_pause.py).
What a stall does (PLAN-108, Haiku rc22 re-check run 2026-12-20): a stalled row that sent requests to the plugin is recorded as PARTIAL (the program checks in REPORT.md judge the replies,
see tools/reply_checks.py). A stalled row that sent NONE is no longer a SKIP: L2, L3 and L4 were skipped that way while the tester was waiting for the owner's answer, and a SKIP counts as a
result, so a rerun would never have offered those rows again. Such a row now PAUSES the run (no result line; the row stays open). The pause ends by itself as soon as the row's folder changes
again, or when the tester writes 'ROW | RESUME | ...'. If a pause the supervisor made lasts `give-up-minutes`, the tester is gone: results\\TESTER_GONE.txt is written and the supervisor
stops the run; the rows without a result are simply run by the next RUN_EVERYTHING. A pause the TESTER made (usage limit, waiting for the owner) never gives up by itself; the whole-run
limit of the supervisor still applies. Idempotent: a row that already has a result line is left alone."""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_pause
import smoke_cards as cards_mod

ACTIVE_ROW = "ACTIVE_ROW.json"
TESTER_GONE = "TESTER_GONE.txt"


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def row_activity(results, row, floor):
    """(newest change time, number of plugin requests) under results/outputs/<row>. `floor` (the row's start) is the least the first value can be. Pure apart from reads."""
    folder = os.path.join(results, "outputs", row)
    newest, requests = floor, 0
    if os.path.isdir(folder):
        evidence = os.path.join(folder, "cartogen_evidence")
        if os.path.isdir(evidence):
            requests = sum(1 for name in os.listdir(evidence) if os.path.isdir(os.path.join(evidence, name)))
        for root, _dirs, files in os.walk(folder):
            for name in files:
                try:
                    newest = max(newest, os.path.getmtime(os.path.join(root, name)))
                except OSError:
                    continue
    return newest, requests


def decide(results, now, stall_s, row_max_s, give_up_s=0):
    """None when nothing needs doing, else a dict with 'action':
      'line'    -> also 'row', 'status', 'note', 'reason', 'requests', 'started': write that result line;
      'pause'   -> 'row', 'reason': the row stalled with no request, pause the run;
      'resume'  -> the supervisor's pause is over (the row's folder changed);
      'give_up' -> the supervisor's pause has lasted give_up_s: the tester is gone.
    A limit of 0 is off. Pure apart from reads."""
    active = _read_json(os.path.join(results, ACTIVE_ROW))
    if not active or not active.get("row"):
        return None
    row, started = active["row"], float(active.get("started") or 0)
    if not started or row in cards_mod.finished_rows(results):
        return None
    newest, requests = row_activity(results, row, started)
    held = run_pause.current(results)
    if held:
        if held.get("by") != "supervisor":
            return None                                            # the tester is waiting on purpose (usage limit, the owner's answer): never cut short
        since = float(held["since"])
        if newest > since + 1:
            return {"action": "resume", "row": row, "why": "the row's folder changed again"}
        if give_up_s > 0 and now - since >= give_up_s:
            return {"action": "give_up", "row": row, "minutes": int((now - since) // 60)}
        return None
    open_for = now - started - run_pause.paused_seconds(results, row, started, now)
    reason = None
    if row_max_s > 0 and open_for >= row_max_s:
        reason = "row_time_limit"
        why = f"the row was still open after {int(row_max_s // 60)} minutes (time paused not counted)"
    elif stall_s > 0 and now - newest >= stall_s:
        if not requests:
            return {"action": "pause", "row": row, "reason": f"nothing changed for {int(stall_s // 60)} minutes and no chat request reached the plugin, so the row was not skipped; the run waits for the tester"}
        reason = "stalled"
        why = f"nothing changed for {int(stall_s // 60)} minutes (the tester is idle or waiting)"
    if reason is None:
        return None
    if requests:
        status = "PARTIAL"
        note = (f"{why}; {requests} chat request(s) reached the plugin and are in the evidence, but the tester wrote no verdict. This line was written by the supervisor, not the tester: "
                "read the reply checks in REPORT.md")
    else:
        status = "SKIP"
        note = f"{why}, and no chat request reached the plugin. This line was written by the supervisor, not the tester"
    return {"action": "line", "row": row, "status": status, "note": note, "reason": reason, "requests": requests, "started": started}


def apply(results, decision, now):
    cards_mod.append_result(results, {"row": decision["row"], "status": decision["status"], "note": decision["note"], "started": round(decision["started"], 1),
                                      "finished": round(now, 1), "seconds": round(now - decision["started"], 1), "evidence_error": decision["reason"]})


def main(argv=None, clock=time.time):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results")
    parser.add_argument("--stall-minutes", type=float, default=0)
    parser.add_argument("--row-max-minutes", type=float, default=0)
    parser.add_argument("--give-up-minutes", type=float, default=0, help="stop the run when a pause the supervisor made has lasted this long (0 = never)")
    args = parser.parse_args(argv)
    now = clock()
    decision = decide(args.results, now, args.stall_minutes * 60, args.row_max_minutes * 60, args.give_up_minutes * 60)
    if decision is None:
        print("OK nothing to do")
        return 0
    action = decision["action"]
    if action == "line":
        apply(args.results, decision, now)
        print(f"WROTE {decision['status']} for {decision['row']} ({decision['reason']}, {decision['requests']} request(s))")
    elif action == "pause":
        run_pause.pause(args.results, decision["row"], "supervisor", decision["reason"], now)
        print(f"PAUSED on {decision['row']}: {decision['reason']}")
    elif action == "resume":
        run_pause.resume(args.results, now, decision["why"])
        print(f"RESUMED {decision['row']}: {decision['why']}")
    elif action == "give_up":
        with open(os.path.join(args.results, TESTER_GONE), "w", encoding="utf-8") as fh:
            fh.write(f"The run was paused on {decision['row']} for {decision['minutes']} minutes with nothing happening on screen and no chat request reaching the plugin: the tester stopped working "
                     "(a closed session, a usage limit, or another program in front of QGIS). The run was stopped. No row was skipped for it: start RUN_EVERYTHING.bat again and the run continues "
                     f"at {decision['row']}.\n")
        print("TESTER GONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
