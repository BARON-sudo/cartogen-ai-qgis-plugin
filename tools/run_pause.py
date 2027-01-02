"""Pausing a computer-use run without losing a row (PLAN-108). Pure Python, no QGIS, no model; used by tools/row_driver.py (inside QGIS) and tools/stall_check.py (called by the supervisor).

Why (Haiku rc22 re-check run, 2026-12-20): every way the run had of waiting for the owner turned into a SKIP. The model connection hit its usage limit and the prompt told the tester to
write SKIP for every remaining row (E6, L1); while the tester waited for the owner's answer the supervisor wrote SKIP for L2, L3 and L4 after 20 idle minutes. Those rows then counted as
"has a result", so a rerun would not have offered them again. A pause keeps the open row open: no result line is written, the stall and row timers stop, and the row carries on (or a later
RUN_EVERYTHING starts again at it) once the cause is gone.

Files, all in the results folder:
  PAUSED.json  exists while the run is paused: {"row", "since", "by" ("tester" or "supervisor"), "reason"}
  PAUSES.csv   one line per finished pause: row, since, until, seconds, by, reason (the report and the row timer read it)
A pause ends when the tester writes 'ROW | RESUME | ...' into RESULT.txt, writes the row's verdict, or (for a pause the supervisor made) when the row's output folder changes again."""
import contextlib
import csv
import json
import os
import time

PAUSED = "PAUSED.json"
PAUSES = "PAUSES.csv"
FIELDS = ["row", "since", "until", "seconds", "by", "reason"]


def current(results):
    """The open pause as a dict, or None. Pure apart from a read."""
    try:
        with open(os.path.join(results, PAUSED), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and data.get("since") is not None else None
    except (OSError, ValueError):
        return None


def pause(results, row, by, reason, now):
    """Starts a pause (a second PAUSE while one is open keeps the first start time, so the paused time is never counted twice). Returns the open pause."""
    open_one = current(results)
    if open_one:
        return open_one
    data = {"row": row, "since": round(float(now), 1), "by": by, "reason": " ".join(str(reason or "").split())[:300]}
    os.makedirs(results, exist_ok=True)
    tmp = os.path.join(results, PAUSED + ".tmp")
    # Haiku run of 2026-12-28: os.replace raised PermissionError when another process had PAUSED.json open for a read (on Windows a file being read cannot be
    # replaced), and the row driver stopped issuing cards. A few short retries; the pause stands in memory even if the file cannot be written this time.
    for attempt in range(5):
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
            os.replace(tmp, os.path.join(results, PAUSED))
            break
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.3)
    return data


def resume(results, now, why=""):
    """Ends the open pause, if any: one line in PAUSES.csv, PAUSED.json removed, and a RESUMED.txt in the row's output folder so the stall timer counts from now, not from
    the last file the row wrote before the pause. Returns the finished pause or None."""
    open_one = current(results)
    if not open_one:
        return None
    since = float(open_one["since"])
    line = {"row": open_one.get("row", ""), "since": since, "until": round(float(now), 1), "seconds": round(max(0.0, float(now) - since), 1), "by": open_one.get("by", ""),
            "reason": (open_one.get("reason", "") + (f" (resumed: {' '.join(str(why).split())[:160]})" if why else "")).strip()}
    path = os.path.join(results, PAUSES)
    new = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(line)
    with contextlib.suppress(OSError):
        os.remove(os.path.join(results, PAUSED))
    if line["row"]:
        folder = os.path.join(results, "outputs", line["row"])
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "RESUMED.txt"), "a", encoding="utf-8") as fh:
            fh.write(f"resumed at {line['until']} after {line['seconds']} s paused ({line['by']}): {line['reason']}\n")
    return line


def paused_seconds(results, row, since=0.0, now=None):
    """Seconds the run was paused on `row` after `since` (finished pauses, plus the open one up to `now`). Pure apart from reads."""
    total = 0.0
    try:
        with open(os.path.join(results, PAUSES), encoding="utf-8", newline="") as fh:
            for line in csv.DictReader(fh):
                try:
                    if line.get("row") == row and float(line.get("since") or 0) >= since - 1:
                        total += float(line.get("seconds") or 0)
                except ValueError:
                    continue
    except OSError:
        pass
    open_one = current(results)
    if open_one and now is not None and open_one.get("row") == row:
        total += max(0.0, float(now) - float(open_one["since"]))
    return total


WHO = {"supervisor": "the supervisor (nothing changed on screen for a long time)",
       "model": "the supervisor (the plugin's own record of this row shows a usage-limit or quota error from the model)"}


def banner(pause_info, restarted=False):
    """The lines put above the open row's card while the run is paused, so a tester (or a new session) that opens CARD.md sees why and what to do. `restarted`: QGIS was started
    again during the pause, so the row was set up again from nothing (PLAN-109, audit row 15: the banner used to say 'carry on from where it stopped', which was no longer possible). Pure."""
    if not pause_info:
        return ""
    who = WHO.get(pause_info.get("by"), "the tester")
    row = pause_info.get("row", "this row")
    where = ("QGIS was started again during the pause, so this row was SET UP AGAIN: empty project, fresh chat. Start the card below from its FIRST step." if restarted else
             "carry on with the card below from where it stopped.")
    return (f"PAUSED by {who}: {pause_info.get('reason', '')}\n"
            f"Nothing has been skipped: {row} stays open. When the cause is gone (the model answers again, the owner has replied), write this line into RESULT.txt:   {row} | RESUME | what changed\n"
            f"Then {where}\n\n")
