"""Decides whether the row that is open in a computer-use run has stalled or run out of time, and what to do about it. Pure Python, no QGIS, no model.

    python stall_check.py RESULTS_FOLDER --stall-minutes 30 --row-max-minutes 50 --minutes-per-prompt 8 --give-up-minutes 40

Called by tools/supervisor.ps1 about once a minute (the supervisor lives outside QGIS, so it still works when QGIS shows "Not Responding").

Why this replaced the supervisor's own timer (Haiku L1-L6 run, 2026-12-20): the old timer wrote SKIP for a row that had produced no result line for 40 minutes, whatever the plugin was doing.
L1 was answering its fifth prompt when it was skipped (the plugin's last request finished a minute before the SKIP), because five prompts of a live row simply take about 40 minutes. So the
two limits are separate and honest:
  - stall    : nothing under the row's own output folder (the saved project, the plugin's per-request evidence, exported files) has changed for `stall` minutes.
  - row limit: the row has been open for `row_max` minutes, active or not, not counting the time the run was paused (tools/run_pause.py).
What a stall does (PLAN-108, PLAN-109; Haiku rc22 re-check run 2026-12-20): a stalled row PAUSES the run (no result line, the row stays open), because a SKIP or PARTIAL counts as a result
and a rerun never offers that row again (L2, L3 and L4 were skipped while the tester was waiting for the owner's answer). The pause ends by itself as soon as the row's folder changes
again, or when the tester writes 'ROW | RESUME | ...'. If a stall pause lasts `give-up-minutes`, the tester is gone: a row that had sent requests gets its PARTIAL then (its replies are
judged by the reply checks in REPORT.md), results\\TESTER_GONE.txt is written and the supervisor stops the run; the next RUN_EVERYTHING carries on at the first row with no result.
The run also pauses by itself when the plugin's own record of the open row (summary.md, its 'Final reply') shows a usage-limit or quota error from the model (PLAN-109 F10); that pause,
like one the TESTER made, never gives up by itself, and only the supervisor's whole-run limit ends it. The row limit is `row_max` minutes, or `minutes-per-prompt` for each numbered prompt
of the row's card when that is longer (E6 has 16 prompts), never counting time paused. When it is reached a row with requests gets PARTIAL and one without gets SKIP. The whole-run
limit of the supervisor still applies. Idempotent: a row that already has a result line is left alone."""
import argparse
import csv
import json
import os
import re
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


LIMIT_WORDS = re.compile(r"usage limit|hit your (?:usage )?limit|quota (?:reached|exceeded|exhausted)|individual quota|resource_exhausted|rate.?limit(?:ed)?|too many requests|"
                         r"insufficient (?:credits|funds|quota)|no credits|out of credits", re.I)


def prompt_count(card):
    """How many numbered prompts a card's steps have: the highest '(N)' in its DO text (E6 names '(12)' twice, so the highest, not the count). 0 when it numbers none. Pure."""
    numbers = [int(n) for n in re.findall(r"\((\d{1,2})\)", str(card.get("do", "")))]
    return max(numbers) if numbers else 0


def row_limit_s(results, row, row_max_s, per_prompt_s):
    """The row's own time limit: `row_max_s`, or `per_prompt_s` for each numbered prompt of its card when that is longer (PLAN-109 F4: E6 has 16 prompts and was cut at 50 minutes
    while still answering). cards.json sits in the package folder, next to results. Pure apart from reads."""
    if per_prompt_s <= 0:
        return row_max_s
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(results)), "cards.json"), encoding="utf-8") as fh:
            card = next((c for c in json.load(fh) if c.get("id") == row), {})
    except (OSError, ValueError):
        card = {}
    return max(row_max_s, per_prompt_s * prompt_count(card))


def limit_error(results, row, since):
    """The first usage-limit or quota wording in the FINAL REPLY of a plugin request of this row written after `since`, or ''. The plugin writes summary.md per request
    (core/agent/evidence.py); only its 'Final reply' part is read, so a prompt that mentions a quota does not count. Pure apart from reads."""
    evidence = os.path.join(results, "outputs", row, "cartogen_evidence")
    if not os.path.isdir(evidence):
        return ""
    for name in sorted(os.listdir(evidence)):
        path = os.path.join(evidence, name, "summary.md")
        try:
            if os.path.getmtime(path) <= since:
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                reply = fh.read().split("## Final reply", 1)[-1][:4000]
        except OSError:
            continue
        found = LIMIT_WORDS.search(reply)
        if found:
            return " ".join(reply[max(0, found.start() - 80):found.end() + 80].split())
    return ""


def decide(results, now, stall_s, row_max_s, give_up_s=0, per_prompt_s=0):
    """None when nothing needs doing, else a dict with 'action':
      'line'    -> also 'row', 'status', 'note', 'reason', 'requests', 'started': write that result line;
      'pause'   -> 'row', 'by', 'reason': pause the run (the row stalled, or the plugin's record shows a usage limit);
      'resume'  -> a pause the supervisor made is over (the row's folder changed);
      'give_up' -> 'row', 'minutes', 'requests', 'started': the supervisor's stall pause has lasted give_up_s, the tester is gone.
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
        if held.get("by") not in ("supervisor", "model"):
            return None                                            # the tester is waiting on purpose (usage limit, the owner's answer): never cut short
        since = float(held["since"])
        if newest > since + 1:
            return {"action": "resume", "row": row, "why": "the row's folder changed again"}
        if held.get("by") == "supervisor" and give_up_s > 0 and now - since >= give_up_s:
            return {"action": "give_up", "row": row, "minutes": int((now - since) // 60), "requests": requests, "started": started}
        return None                                                # a usage-limit pause waits as long as the reset takes; only -MaxMinutes ends it
    # PLAN-109 F10: the plugin's own record says the model hit a usage limit. Pause at once, so nothing depends on the tester noticing it; the run carries on by itself when the row
    # moves again. Only replies written after the row started, or after its last pause ended, are read, so one error pauses the run once.
    found = limit_error(results, row, max(started, _last_resume(results, row)))
    if found:
        return {"action": "pause", "row": row, "by": "model", "reason": f"the model hit a usage limit or quota ({found[:200]})"}
    open_for = now - started - run_pause.paused_seconds(results, row, started, now)
    limit = row_limit_s(results, row, row_max_s, per_prompt_s)
    if limit > 0 and open_for >= limit:
        if requests:
            status, note = "PARTIAL", (f"the row was still open after {int(limit // 60)} minutes (time paused not counted); {requests} chat request(s) reached the plugin and are in the "
                                       "evidence, but the tester wrote no verdict. This line was written by the supervisor, not the tester: read the reply checks in REPORT.md")
        else:
            status, note = "SKIP", (f"the row was still open after {int(limit // 60)} minutes (time paused not counted), and no chat request reached the plugin. "
                                    "This line was written by the supervisor, not the tester")
        return {"action": "line", "row": row, "status": status, "note": note, "reason": "row_time_limit", "requests": requests, "started": started}
    if stall_s > 0 and now - newest >= stall_s:
        # PLAN-109 F11: a stalled row pauses whether or not requests reached the plugin (the tester is usually waiting for the owner); a row with requests gets its PARTIAL only
        # if the run gives up on it, so its replies are still judged by the reply checks.
        what = f"{requests} chat request(s) had reached the plugin" if requests else "no chat request reached the plugin"
        return {"action": "pause", "row": row, "by": "supervisor", "reason": f"nothing changed for {int(stall_s // 60)} minutes ({what}), so the row was not cut short; the run waits for the tester"}
    return None


def _last_resume(results, row):
    """When the last finished pause of `row` ended (0 when none). Pure apart from a read."""
    try:
        with open(os.path.join(results, run_pause.PAUSES), encoding="utf-8", newline="") as fh:
            ends = [float(r.get("until") or 0) for r in csv.DictReader(fh) if r.get("row") == row]
    except (OSError, ValueError):
        return 0.0
    return max(ends) if ends else 0.0


def apply(results, decision, now):
    cards_mod.append_result(results, {"row": decision["row"], "status": decision["status"], "note": decision["note"], "started": round(decision["started"], 1),
                                      "finished": round(now, 1), "seconds": round(now - decision["started"], 1), "evidence_error": decision["reason"]})


def main(argv=None, clock=time.time):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results")
    parser.add_argument("--stall-minutes", type=float, default=0)
    parser.add_argument("--row-max-minutes", type=float, default=0)
    parser.add_argument("--give-up-minutes", type=float, default=0, help="stop the run when a pause the supervisor made has lasted this long (0 = never)")
    parser.add_argument("--minutes-per-prompt", type=float, default=0, help="a row's limit is at least this many minutes per numbered prompt of its card (0 = off)")
    args = parser.parse_args(argv)
    now = clock()
    decision = decide(args.results, now, args.stall_minutes * 60, args.row_max_minutes * 60, args.give_up_minutes * 60, args.minutes_per_prompt * 60)
    if decision is None:
        print("OK nothing to do")
        return 0
    action = decision["action"]
    if action == "line":
        apply(args.results, decision, now)
        print(f"WROTE {decision['status']} for {decision['row']} ({decision['reason']}, {decision['requests']} request(s))")
    elif action == "pause":
        run_pause.pause(args.results, decision["row"], decision.get("by", "supervisor"), decision["reason"], now)
        print(f"PAUSED on {decision['row']}: {decision['reason']}")
    elif action == "resume":
        run_pause.resume(args.results, now, decision["why"])
        print(f"RESUMED {decision['row']}: {decision['why']}")
    elif action == "give_up":
        if decision.get("requests"):
            run_pause.resume(args.results, now, "the run gave up on the tester")
            apply(args.results, {"row": decision["row"], "status": "PARTIAL", "reason": "stalled", "started": decision["started"],
                                 "note": (f"nothing changed for a long time and the run gave up after {decision['minutes']} paused minutes; {decision['requests']} chat request(s) reached the "
                                          "plugin and are in the evidence, but the tester wrote no verdict. This line was written by the supervisor, not the tester: read the reply checks in REPORT.md")}, now)
            print(f"WROTE PARTIAL for {decision['row']} (gave up, {decision['requests']} request(s))")
        with open(os.path.join(args.results, TESTER_GONE), "w", encoding="utf-8") as fh:
            fh.write(f"The run was paused on {decision['row']} for {decision['minutes']} minutes with nothing changing on screen: the tester stopped working "
                     "(a closed session, a usage limit, or another program in front of QGIS). The run was stopped. "
                     + (f"{decision['row']} got a PARTIAL line, because chat requests had reached the plugin; start RUN_EVERYTHING.bat again and the run continues at the next row with no result.\n"
                        if decision.get("requests") else f"No row was skipped for it: start RUN_EVERYTHING.bat again and the run continues at {decision['row']}.\n"))
        print("TESTER GONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
