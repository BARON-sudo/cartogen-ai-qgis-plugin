"""Start-of-run clean-up and the report's list of problems, for the computer-use smoke run (PLAN-131, owner's ask 2026-12-28: "fix all the problems i need fully
automated live smoke test ... with the troubleshooting of the issues during the test").

  python run_hygiene.py start <package folder> [--fresh]

is run by tools/supervisor.ps1 once per RUN_EVERYTHING, before QGIS starts. It
  - with --fresh, moves the results of an earlier run of this package folder into results/old_runs/<time>/, so a dry run and the real run never mix;
  - when no row of this run has a result yet, empties the kit's own short work folder (C:\\rc21test on Windows) of everything the kit itself writes there: the row
    copies, CARD.md, RESULT.txt and its .done/.stale files, PANEL.txt. A person used to delete that folder by hand before each run, and a Claude Code session on the
    owner's PC was refused deleting a folder directly under C:\\ (2026-12-28). Anything else in it is left alone and named.
A run that is carrying on (rows already have results, for example after a QGIS crash) keeps the folder as it is: the row driver copies each row's files afresh.

problems_section(results) reads the run's own logs and lists every problem the kit met and what it did about it, for REPORT.md (tools/analyze_smoke_run.py)."""
import argparse
import contextlib
import csv
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import row_setup  # noqa: E402

ROW_FOLDER = re.compile(r"^[A-Z]{1,2}\d{1,3}[A-Z]?$")          # C45A, C48, L5, E3: the row copies row_setup.fresh_files makes
KIT_FILES = re.compile(r"^(CARD\.md|RESULT\.txt(\.\w+)?|PANEL(_DONE)?\.txt|CURRENT_CARD\.md)$", re.I)
RESULT_LINES = "RESULTS_GUI.csv"


def _remove(path, attempts=3, wait=1.0):
    """Removes a file or a folder; a folder Windows still holds is renamed aside instead. Returns '' or why it stayed."""
    for i in range(attempts):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            return ""
        except OSError as e:
            reason = f"{type(e).__name__}: {e}"
            if i + 1 < attempts:
                time.sleep(wait)
    aside = f"{path}_stale_{time.strftime('%Y%m%d_%H%M%S')}"
    try:
        os.replace(path, aside)
        return f"held by another program, moved aside to {os.path.basename(aside)}"
    except OSError:
        return reason


def clean_short_root(root):
    """Empties the short work folder of what the kit writes there. Returns (removed, kept, problems): names removed, names left alone (not the kit's), and
    'name: why' for what could not be removed. A missing folder is made."""
    removed, kept, problems = [], [], []
    if not os.path.isdir(root):
        os.makedirs(root, exist_ok=True)
        return removed, kept, problems
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        ours = (os.path.isdir(path) and (ROW_FOLDER.match(name) or "_stale_" in name)) or (os.path.isfile(path) and KIT_FILES.match(name))
        if not ours:
            kept.append(name)
            continue
        why = _remove(path)
        if why and not why.startswith("held by another program"):
            problems.append(f"{name}: {why}")
        else:
            removed.append(name + (f" ({why})" if why else ""))
    return removed, kept, problems


def result_line_count(results):
    path = os.path.join(results, RESULT_LINES)
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        return max(0, sum(1 for line in fh if line.strip()) - 1)          # the header line is not a result


def conflicting_rows(results):
    """Rows whose lines in RESULTS_GUI.csv give more than one verdict. A row recorded twice with the same verdict (a status line rewritten with its evidence) is not one."""
    path = os.path.join(results, RESULT_LINES)
    seen = {}
    with contextlib.suppress(OSError), open(path, encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            seen.setdefault(rec.get("row", ""), set()).add(str(rec.get("status", "")).upper())
    return sorted(row for row, verdicts in seen.items() if len(verdicts) > 1)


def archive_previous_run(results, stamp=None):
    """Moves everything in results/ (but old_runs/ and the run lock the supervisor holds) into results/old_runs/<stamp>/. Returns the folder, or '' when there was
    nothing to move."""
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    names = [n for n in os.listdir(results) if n not in ("old_runs", "RUN.lock")] if os.path.isdir(results) else []
    if not names:
        return ""
    target = os.path.join(results, "old_runs", stamp)
    os.makedirs(target, exist_ok=True)
    for name in names:
        try:
            shutil.move(os.path.join(results, name), os.path.join(target, name))
        except OSError as e:
            print(f"RUN HYGIENE: could not move results\\{name} aside ({type(e).__name__}); it stays")
    return target


def start(package, fresh=False, env=None):
    """What the supervisor runs before QGIS starts. Returns the lines it printed."""
    out = []
    results = os.path.join(package, "results")
    os.makedirs(results, exist_ok=True)
    if fresh:
        moved = archive_previous_run(results)
        out.append(f"RUN HYGIENE: fresh run: the earlier results were moved to {os.path.relpath(moved, package)}" if moved else "RUN HYGIENE: fresh run: no earlier results")
    done = result_line_count(results)
    root = row_setup.short_root(package, env=env)
    if done:
        out.append(f"RUN HYGIENE: carrying on a run that has {done} result lines: the work folder {root} is kept; each row's files are copied afresh")
    else:
        removed, kept, problems = clean_short_root(root)
        out.append(f"RUN HYGIENE: work folder {root} emptied of the kit's own files ({len(removed)} removed)" + (f"; left alone, not the kit's: {', '.join(kept)}" if kept else ""))
        out += [f"RUN HYGIENE: could not remove {p}" for p in problems]
    for line in out:
        print(line)
    return out


# ---- the report's problem list --------------------------------------------------------------------------------------------------------------------------------

# (pattern in a log line, what it means, what the kit did). The first pattern that matches a line decides; lines that match none are not problems.
PROBLEMS = (
    (r"ANOTHER (RUN_EVERYTHING|QGIS) IS ALREADY RUNNING", "a second copy of the run was started", "the second copy stopped by itself; the first carried on"),
    (r"QGIS exited, code (?!0\b)", "QGIS closed or crashed", "QGIS was started again and the open row was offered again (twice at most)"),
    (r"WATCHDOG", "QGIS stopped answering (no heartbeat from the watcher)", "QGIS was closed and started again; the open row was offered again"),
    (r"starting QGIS, attempt (?!1,)", "QGIS had to be started again", "the run carried on with the rows left"),
    (r"STALL CHECK: .*WROTE", "a row stalled or ran over its time", "the kit wrote the row's result line and moved on"),
    (r"STALL CHECK: .*PAUSED|run paused", "the run was paused (the tester waiting, or a usage limit)", "the row stayed open; the pause ends when work starts again"),
    (r"TESTER GONE|tester has stopped working", "the tester stopped working", "QGIS was closed and the report written"),
    (r"MODEL CHECK FAILED", "the plugin's model did not answer before the run", "nothing was started; the run needs a working connection"),
    (r"time limit of .* reached", "the run reached its time limit", "QGIS was closed and the report written"),
    (r"SKIP written by the kit", "a row could not be set up", "the kit tried twice, wrote SKIP with the reason and moved on"),
    (r"could not:", "part of a row's set-up failed", "the card named it, and the row went on"),
    (r"screen picture NOT saved", "a row picture could not be taken", "the row's other evidence was kept"),
    (r"START-UP FAILED", "the evidence watcher did not start", "see watcher_errors.txt; rows had no evidence until a restart"),
    (r"timed screenshot failed", "a minute picture failed", "the run carried on"),
    (r"RUN HYGIENE: could not", "a leftover in the work folder could not be removed", "it was moved aside or left; each row's files are copied afresh"),
    (r"set aside|duplicate", "a result line gave a row a second, different verdict, or came late", "the first line stands; the extra one is kept as RESULT.txt.duplicate"),
    (r"could not read RESULTS_GUI\.csv|row driver.*(Error|failed)", "the row driver hit an error", "the error was caught and the next poll carried on"),
)
LOGS = ("supervisor.log", "watcher.log")


def problem_lines(results):
    """[(time, what, did, line)] from the run's own logs, oldest first. Pure apart from reads."""
    found = []
    for name in LOGS:
        path = os.path.join(results, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                text = line.strip()
                for pattern, what, did in PROBLEMS:
                    if re.search(pattern, text):
                        found.append((text[:19], what, did, text[20:220]))
                        break
    for name, what in (("watcher_errors.txt", "an error inside the watcher"), ("capture_errors.txt", "a picture from outside QGIS failed")):
        path = os.path.join(results, name)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            with open(path, encoding="utf-8", errors="replace") as fh:
                first = next((ln.strip() for ln in fh if ln.strip()), "")
            found.append(("", what, f"caught; the run carried on (see results/{name})", first[:200]))
    return sorted(found, key=lambda f: f[0])


def problems_section(results, duplicates=()):
    """The REPORT.md section that lists every problem the run met and what the kit did about it."""
    rows = problem_lines(results)
    lines = ["## Problems during the run and what the kit did\n"]
    if duplicates:
        rows.append(("", "RESULTS_GUI.csv gives a row more than one verdict", "the report uses the last line of each row", ", ".join(duplicates)))
    if not rows:
        return "\n".join([*lines, "None found in supervisor.log, watcher.log, watcher_errors.txt or capture_errors.txt.", ""])
    lines += ["| when | problem | what the kit did | log line |", "|---|---|---|---|"]
    lines += [f"| {t} | {what} | {did} | {line.replace('|', '/')} |" for t, what, did, line in rows]
    return "\n".join([*lines, ""])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["start"])
    ap.add_argument("package")
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args(argv)
    start(os.path.abspath(args.package), fresh=args.fresh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
