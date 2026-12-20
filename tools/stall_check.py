"""Decides whether the row that is open in a computer-use run has stalled or run out of time, and if so writes its result line. Pure Python, no QGIS, no model.

    python stall_check.py RESULTS_FOLDER --stall-minutes 20 --row-max-minutes 50

Called by tools/supervisor.ps1 about once a minute (the supervisor lives outside QGIS, so it still works when QGIS shows "Not Responding").

Why this replaced the supervisor's own timer (Haiku L1-L6 run, 2026-12-20): the old timer wrote SKIP for a row that had produced no result line for 40 minutes, whatever the plugin was doing.
L1 was answering its fifth prompt when it was skipped (the plugin's last request finished a minute before the SKIP), because five prompts of a live row simply take about 40 minutes. Three
rows lost their verdict that way, and a SKIP also hid that the prompts HAD run. So the two limits are separate and honest:
  - stall    : nothing under the row's own output folder (the saved project, the plugin's per-request evidence, exported files) has changed for `stall` minutes: the tester is idle or waiting.
  - row limit: the row has been open for `row_max` minutes, active or not.
When the last `give-up-after` rows in a row were all stalled with no request at all, the tester is gone (Haiku run 2026-12-20: E6, L1, L2, L3 and L4 each waited their 20 minutes, 105 minutes in all, while the
desktop showed an e-mail program instead of QGIS), so results\\TESTER_GONE.txt is written and the supervisor stops the run instead of marking every remaining row SKIP one at a time.
A row that sent requests to the plugin is recorded as PARTIAL (the program checks in REPORT.md judge the replies, see tools/reply_checks.py); one that sent none is a SKIP. Either way the
note says the line was written by the supervisor, not the tester. Idempotent: a row that already has a result line is left alone."""
import argparse
import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


def decide(results, now, stall_s, row_max_s):
    """None when nothing needs doing, else {'row', 'status', 'note', 'reason', 'requests'} for the open row. A limit of 0 is off. Pure apart from reads."""
    active = _read_json(os.path.join(results, ACTIVE_ROW))
    if not active or not active.get("row"):
        return None
    row, started = active["row"], float(active.get("started") or 0)
    if not started or row in cards_mod.finished_rows(results):
        return None
    newest, requests = row_activity(results, row, started)
    reason = None
    if row_max_s > 0 and now - started >= row_max_s:
        reason = "row_time_limit"
        why = f"the row was still open after {int(row_max_s // 60)} minutes"
    elif stall_s > 0 and now - newest >= stall_s:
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
    return {"row": row, "status": status, "note": note, "reason": reason, "requests": requests, "started": started}


def apply(results, decision, now):
    cards_mod.append_result(results, {"row": decision["row"], "status": decision["status"], "note": decision["note"], "started": round(decision["started"], 1),
                                      "finished": round(now, 1), "seconds": round(now - decision["started"], 1), "evidence_error": decision["reason"]})


def tester_gone(results, give_up_after):
    """True when the newest `give_up_after` result lines are all supervisor-written stalls that saw no request (0 = never). Pure apart from reads."""
    if give_up_after <= 0:
        return False
    try:
        with open(os.path.join(results, "RESULTS_GUI.csv"), encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return False
    last = rows[-give_up_after:]
    return len(last) == give_up_after and all(r.get("evidence_error") == "stalled" and r.get("status") == "SKIP" for r in last)


def main(argv=None, clock=time.time):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results")
    parser.add_argument("--stall-minutes", type=float, default=0)
    parser.add_argument("--row-max-minutes", type=float, default=0)
    parser.add_argument("--give-up-after", type=int, default=0, help="stop the run after this many stalled rows in a row that saw no request (0 = off)")
    args = parser.parse_args(argv)
    now = clock()
    decision = decide(args.results, now, args.stall_minutes * 60, args.row_max_minutes * 60)
    if decision is None:
        print("OK nothing to do")
        return 0
    apply(args.results, decision, now)
    print(f"WROTE {decision['status']} for {decision['row']} ({decision['reason']}, {decision['requests']} request(s))")
    if tester_gone(args.results, args.give_up_after):
        with open(os.path.join(args.results, TESTER_GONE), "w", encoding="utf-8") as fh:
            fh.write(f"The last {args.give_up_after} rows stalled with no chat request reaching the plugin: the tester stopped working (usage limit, a closed session, or another program in front of QGIS). "
                     "The run was stopped so it does not wait out every remaining row. Rows without a result were not run: start the run again to continue.\n")
        print("TESTER GONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
