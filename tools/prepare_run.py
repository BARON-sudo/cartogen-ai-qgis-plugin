"""Prepares a computer-use run BEFORE QGIS opens, with plain Python (no QGIS, no Qt): writes CARDS_FILLED.md (every card with the real package folder in its paths, which is what the agent
reads) and makes sure results/RESULTS_GUI.csv exists with its header and a SKIP line for every row that is not for the agent. START_QGIS.bat and the supervisor run it first.

Why: the first version of the watcher-based package wrote both from inside QGIS, so if QGIS or the watcher failed to start the agent had no cards to read and no CSV to append to.
Safe to run again (it never rewrites a result line). Usage:  python prepare_run.py <package folder>"""
import csv
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import row_setup  # noqa: E402
import smoke_cards as cards_mod  # noqa: E402

LEFTOVERS = ("RESULT.txt", "RESULT.txt.done", "RESULT.txt.stale", "RESULT.txt.duplicate", "RESULT.txt.other_row", "CARD.md")


def set_aside_leftovers(root, stamp):
    """Moves the result and card files an EARLIER package left in the short folder into <root>\\old_<stamp>. PLAN-109 F6 (audit row 18): the folder (C:\\rc21test) is shared by every
    package, and a RESULT.txt line from an older run that names one of this run's rows was recorded for it at the first look. Returns the names moved. Pure apart from files."""
    moved = []
    if not os.path.isdir(root):
        return moved
    for name in LEFTOVERS:
        path = os.path.join(root, name)
        if os.path.isfile(path):
            target = os.path.join(root, f"old_{stamp}")
            os.makedirs(target, exist_ok=True)
            shutil.move(path, os.path.join(target, name))
            moved.append(name)
    return moved


def make_row_copies(package_dir, cards):
    """A private copy of 3_test_files for every runnable card that uses it: results/work/<row>/3_test_files. Never overwrites a copy that exists (a re-run keeps what a row did), and
    never copies an evidence folder an earlier run left inside the files. Returns the row ids copied. Plain files only, so it is cheap (about 2 MB a row)."""
    source = os.path.join(package_dir, "3_test_files")
    made = []
    if not os.path.isdir(source):
        return made
    for card in cards:
        if not card.get("can_run") or not cards_mod.uses_test_files(card):
            continue
        target = os.path.join(package_dir, "results", "work", card["id"], "3_test_files")
        if os.path.isdir(target):
            continue
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("cartogen_evidence"))
        made.append(card["id"])
    return made


def prepare(package_dir):
    package_dir = os.path.abspath(package_dir)
    results = os.path.join(package_dir, "results")
    first_run = not os.path.isfile(os.path.join(results, "RESULTS_GUI.csv"))
    os.makedirs(results, exist_ok=True)
    with open(os.path.join(package_dir, "cards.json"), encoding="utf-8") as fh:
        cards = json.load(fh)
    text = "\n\n---\n\n".join(cards_mod.card_text(c) for c in cards) + "\n"
    filled = os.path.join(package_dir, "CARDS_FILLED.md")
    with open(filled, "w", encoding="utf-8") as fh:
        fh.write(cards_mod.fill(text, package_dir))
    # PLAN-093: the row setup makes a fresh private copy in the short folder before each row (tools/row_setup.py); the long-path copies are no longer used
    recorded = cards_mod.record_human_rows(results, cards)
    csv_path = os.path.join(results, "RESULTS_GUI.csv")
    if first_run:                                                       # only before this package's first row: a later RUN_EVERYTHING may find a line this run still has to read
        moved = set_aside_leftovers(row_setup.short_root(package_dir), time.strftime("%Y%m%d_%H%M%S"))
        if moved:
            cards_mod.start_log(results, f"prepare_run: moved files an earlier package left in the short folder aside: {', '.join(moved)}")
    if not os.path.isfile(csv_path):                                    # a package with no human rows still gets its header, so the agent only ever appends
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            csv.DictWriter(fh, cards_mod.RESULT_FIELDS).writeheader()
    cards_mod.start_log(results, f"prepare_run: CARDS_FILLED.md written ({len(cards)} cards), {len(recorded)} human rows recorded as SKIP, private file copies are made per row by the row setup")
    return filled, recorded


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python prepare_run.py <package folder>")
        sys.exit(2)
    path, rows = prepare(sys.argv[1])
    print(f"wrote {path}; recorded {len(rows)} human rows as SKIP")
