"""Every row starts from the same clean state, however the row before it ended.

The 2026-12-15 run showed rows contaminating each other (a layer or project left open, a changed Settings value, test files written in place, a copy that collided with an earlier one).
The rules here are cheap and run before every row: check the test files against the package's SHA-256 list and restore any that changed from a pristine copy made at the start; put the QGIS
settings file back; restart QGIS between rows whenever the last one could have left something behind. Pure apart from files."""
import contextlib
import csv
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import smoke_cards
import verify_inputs

RESTART_EVERY = 4                       # rows; QGIS leaks memory and layers over a long session
SETTINGS_WORDS = ("settings", "persona", "connections", "onboarding", "reset the profile", "project properties")


def pristine_dir(package):
    return os.path.join(package, "results", "autopilot", "pristine")


def snapshot_pristine(package):
    """Copies 3_test_files once, before the first row, so a changed file can be put back. Returns True when a copy exists afterwards."""
    src = os.path.join(package, "3_test_files")
    dst = os.path.join(pristine_dir(package), "3_test_files")
    if os.path.isdir(dst):
        return True
    if not os.path.isdir(src):
        return False
    shutil.copytree(src, dst)
    return True


def check_inputs(package):
    """Problems with the test files: changed, missing, or an evidence folder left inside (a row ran in the original). Empty list = clean."""
    _entries, problems = verify_inputs.check(os.path.join(package, "3_test_files"))
    return problems


def restore_inputs(package):
    """Puts back every file that changed or went missing and removes evidence folders left inside 3_test_files. Returns the names restored (may be empty). Never touches files that are fine."""
    folder = os.path.join(package, "3_test_files")
    pristine = os.path.join(pristine_dir(package), "3_test_files")
    restored = []
    for leftover in [p for p in _walk_dirs(folder) if os.path.basename(p) == "cartogen_evidence"]:
        shutil.rmtree(leftover, ignore_errors=True)
        restored.append(os.path.relpath(leftover, folder) + " (removed)")
    entries, _ = verify_inputs.check(folder)
    for name, status, _d in entries:
        if status in ("CHANGED", "MISSING"):
            src = os.path.join(pristine, name)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
                shutil.copy2(src, os.path.join(folder, name))
                restored.append(name)
    return restored


def _walk_dirs(folder):
    for root, dirs, _files in os.walk(folder):
        for d in dirs:
            yield os.path.join(root, d)


def needs_clean_restart(previous_card, previous_outcome, rows_since_restart, limit=RESTART_EVERY):
    """Whether QGIS must be restarted (with the settings restored) before the next row. Pure.
    previous_outcome: '' (first row), 'PASS', 'PARTIAL', 'FAIL', 'SKIP' or a failure kind."""
    if previous_outcome == "":
        return False
    if previous_outcome != "PASS":
        return True
    if rows_since_restart >= limit:
        return True
    text = " ".join(str(previous_card.get(k, "")) for k in ("title", "do", "starts_from", "needs", "id")).lower() if previous_card else ""
    return any(w in text for w in SETTINGS_WORDS) or bool(previous_card and previous_card.get("model_needed") and rows_since_restart >= 2)


def remove_result_line(results, row_id, why, clock=time.time):
    """Takes a row's line out of RESULTS_GUI.csv so the row can be run again and the watcher (which skips rows that already have a line) takes fresh evidence. The removed line is kept in
    results/autopilot/attempts.jsonl, so nothing is lost. Returns the removed line or None."""
    path = os.path.join(results, "RESULTS_GUI.csv")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    kept = [r for r in rows if r.get("row") != row_id]
    removed = [r for r in rows if r.get("row") == row_id]
    if not removed:
        return None
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, smoke_cards.RESULT_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(kept)
    os.replace(tmp, path)
    os.makedirs(os.path.join(results, "autopilot"), exist_ok=True)
    with open(os.path.join(results, "autopilot", "attempts.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": round(clock(), 1), "row": row_id, "removed_line": removed[-1], "why": why}, ensure_ascii=False) + "\n")
    return removed[-1]


def clear_markers(results):
    """Removes the 'row is open' marker a crash leaves behind, which would otherwise be recorded as an interrupted row at the next start."""
    with contextlib.suppress(OSError):
        os.remove(os.path.join(results, "CURRENT_ROW.txt"))
