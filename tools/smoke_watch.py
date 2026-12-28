"""The evidence watcher for the computer-use smoke run: NO window, nothing to click, nothing for the agent to remember.

The agent writes its result as ONE line at the end of results/RESULTS_GUI.csv (and its notes into results/evidence/<row>/observations.txt). This module runs inside QGIS (started by
tools/smoke_watch_start.py), looks at that file every few seconds and, for every row that is new, saves the evidence next to the notes: a picture of the screen (taken from outside QGIS,
with a checked fallback to a picture of the QGIS window), the layer list, the project state, the log and the plugin's own tool-call record. The cards with the real package folder in every path (CARDS_FILLED.md) are written by tools/prepare_run.py, which the .bat files run before QGIS opens.

Replaces the 'Smoke test' dock (tools/smoke_dock.py, removed 2026-11-25): the owner did not want a panel, the dock's buttons were blocked by the Claude app's own safety check, and its
layout hid its buttons on a small screen. Status: the pure parts are tested offline (tests/test_smoke_cards.py); the QGIS half is exercised with fakes by tests/test_smoke_watch_live.py in the
CI live job. NOT yet run in a real desktop QGIS 4.2.3 session."""
import contextlib
import json
import os
import sys
import time

import smoke_cards as cards_mod
from row_driver import RowDriver
from qgis.PyQt.QtCore import QTimer

EXPECTED_QGIS = "4.2.3"
POLL_MS = 3000
HEARTBEAT_POLLS = 20          # one log line a minute
SETTLE_S = 8.0                # after a row's screen picture is saved, wait this long before the next row's setup clears the screen
PICTURE_WAIT_S = 40.0         # a picture that never reports back must not hold the run
_KEEP = []          # the watcher and its timer must stay referenced, or Qt may collect them


def _capture(path):
    """Starts the out-of-process screen capture and returns at once (never waits, never raises): a screenshot must not be able to take QGIS down with it."""
    import subprocess
    argv = cards_mod.screen_capture_command(path)
    if argv is None:
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # The error text goes to results/capture_errors.txt (the 2026-11-29 run lost every out-of-process picture and nothing said why).
    errors = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(path))), "capture_errors.txt")
    try:
        with open(errors, "ab") as err_file:
            subprocess.Popen(argv, creationflags=flags, stdout=subprocess.DEVNULL, stderr=err_file, stdin=subprocess.DEVNULL)  # noqa: S603
    except OSError as e:
        with contextlib.suppress(OSError), open(errors, "ab") as err_file:
            err_file.write(f"could not start {argv[0]}: {type(e).__name__}: {e}\n".encode("utf-8", "replace"))
        return False
    return True


def _grab_window(path):
    """The picture taken from INSIDE QGIS (its main window), used only when the out-of-process capture left no file."""
    from qgis.utils import iface
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return bool(iface.mainWindow().grab().save(path))


def capture_with_fallback(path, start=None, grab=None, schedule=None, delay_ms=6000, done=None):
    """Starts the out-of-process screen capture and, `delay_ms` later, checks that a file really exists; when it does not, takes the picture from inside QGIS instead.
    Why: the capture function returns True as soon as PowerShell has been STARTED, so a blocked PowerShell (an antivirus window was open on the owner's PC in the 2026-11-24 run) left no
    PNG while the old dock still said 'saved screenshot'. `done(ok, how)` is told the truth. Never raises."""
    start = start or _capture
    grab = grab or _grab_window
    schedule = schedule or QTimer.singleShot

    def check():
        try:
            ok = os.path.isfile(path) and os.path.getsize(path) > 0
            how = "screen capture"
            if not ok:
                how = "QGIS window picture (the screen capture left no file)"
                ok = bool(grab(path)) and os.path.isfile(path)
        except Exception as e:                     # a screenshot must never be able to take the run down
            ok, how = False, f"failed: {type(e).__name__}"
        if done is not None:
            with contextlib.suppress(Exception):
                done(ok, how)
    started = False
    with contextlib.suppress(Exception):
        started = start(path)
    schedule(delay_ms, check)
    return started


class Watcher:
    """Takes the evidence for every row that gets a new line in RESULTS_GUI.csv. `snap(row, note)` and `capture(path, done=...)` are injected so the logic runs without QGIS."""

    def __init__(self, results, snap, capture=capture_with_fallback, log=None, card_ids=()):
        self.results, self.snap, self.capture = results, snap, capture
        self.card_ids = list(card_ids)
        self.log = log or (lambda text: cards_mod.start_log(results, text))
        self.seen = set(cards_mod.load_results(results))        # rows that already have a line when we start are not re-snapped
        self.polls = 0
        self.captured = {}              # row -> when its screen picture was reported saved (or the evidence snapped, when no picture callback comes)
        self.snapped = {}
        self.driver = None              # RowDriver, set by start(); None in the unit tests of the evidence part

    def poll(self):
        """One look at the file. Returns the row ids handled. Never raises (a Qt timer must not let anything escape)."""
        handled = []
        self.polls += 1
        if self.polls % HEARTBEAT_POLLS == 0:                    # proof in watcher.log that the timer is really running, whether or not anything was written
            self.log(f"watcher alive: {len(self.seen)} rows have a result line")
        try:
            fresh = cards_mod.new_result_rows(self.results, self.seen)
        except Exception as e:
            self.log(f"watcher: could not read RESULTS_GUI.csv ({type(e).__name__}: {e})")
            return handled
        for written_id, line in fresh:
            self.seen.add(written_id)
            row_id = cards_mod.canonical_row_id(written_id, self.card_ids)        # the evidence goes under the card's real id even when the agent wrote a short one
            handled.append(row_id)
            try:
                if row_id != written_id:
                    self.log(f"watcher: the line for '{written_id}' is taken as row {row_id}")
                self.capture(os.path.join(self.results, "screens", f"{row_id}.png"), done=lambda ok, how, r=row_id: self._picture_done(r, ok, how))
                self.snap(row_id, str(line.get("note", "")))
                self.snapped[row_id] = time.time()
                self.log(f"watcher: evidence taken for {row_id} ({line.get('status', '')})")
            except Exception as e:
                cards_mod.start_error(self.results, f"taking the evidence for {row_id}", e)
        if self.driver is not None:
            try:
                self.driver.tick(self)
            except Exception as e:                      # a Qt timer must never see an exception
                cards_mod.start_error(self.results, "the row driver", e)
        return handled

    def _picture_done(self, row_id, ok, how):
        self.log(f"watcher: {row_id} screen picture {'saved' if ok else 'NOT saved'} ({how})")
        self.captured[row_id] = time.time()

    def evidence_complete(self, row_id, now=None, settle=SETTLE_S, wait=PICTURE_WAIT_S):
        """True when the row's evidence is taken and its screen picture is saved (or has been waited for long enough), so the next row may clear the screen. Pure given the clock."""
        now = time.time() if now is None else now
        if row_id in self.captured:
            return now - self.captured[row_id] >= settle
        return row_id in self.snapped and now - self.snapped[row_id] >= wait


def hold_watcher_lock(results, name="WATCHER.lock"):
    """Takes an exclusive lock on results/WATCHER.lock for as long as this process runs, so only one watcher and one row driver work on a package. Returns the open
    file, or None when another process holds the lock. The operating system frees the lock when the process ends, even after a crash, so a stale file never blocks."""
    os.makedirs(results, exist_ok=True)
    fh = open(os.path.join(results, name), "a+")          # noqa: SIM115 (kept open on purpose: closing it frees the lock)
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    _KEEP.append(fh)
    return fh


def start(package_dir):
    """Wires the evidence collector, writes the filled cards, records the human rows and starts the timer. Returns the watcher."""
    from qgis.core import Qgis, QgsSettings
    package_dir = os.path.abspath(package_dir)
    tools = os.path.join(package_dir, "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import collect_evidence as ce
    results = os.path.join(package_dir, "results")
    cards_mod.start_log(results, "start(): building the watcher")
    if hold_watcher_lock(results) is None:
        # Haiku run of 2026-12-28: two QGIS windows ran this package at once (RUN_EVERYTHING started twice), each with its own watcher and row driver. Both set the same
        # rows up (WinError 183 on the row folder, a project replaced on disk under the tester, cards ahead of the project on screen) and fought over PAUSED.json.
        cards_mod.start_log(results, "ANOTHER QGIS IS ALREADY RUNNING THIS TEST: this QGIS does not set rows up. Close this QGIS window; the other one carries on.")
        with contextlib.suppress(Exception):
            from qgis.utils import iface
            iface.messageBar().pushMessage("Smoke test", "Another QGIS is already running this test. Close this QGIS window; the other one carries on.",
                                           level=Qgis.MessageLevel.Critical, duration=0)
        return None
    ce.setup(results)
    QgsSettings().setValue("cartogen_ai/evidence_enabled", True)       # the plugin writes its own per-request evidence folder: arguments, results and tools actually called
    with open(os.path.join(package_dir, "cards.json"), encoding="utf-8") as fh:
        cards = json.load(fh)
    version = Qgis.version()
    build = ""
    with contextlib.suppress(OSError), open(os.path.join(package_dir, "BUILD.txt"), encoding="utf-8") as fh:
        build = fh.read().strip()
    with open(os.path.join(results, "ENVIRONMENT.json"), "w", encoding="utf-8") as fh:
        json.dump({"qgis": version, "expected": EXPECTED_QGIS, "plugin": ce._plugin_version(), "python": sys.version, "package": build or "no BUILD.txt"}, fh, indent=1, default=str)
    import prepare_run
    filled, _recorded = prepare_run.prepare(package_dir)       # CARDS_FILLED.md and the SKIP lines for human rows (the .bat files already ran this; it is safe to repeat)
    watcher = Watcher(results, lambda row, note: ce.snap(row, note, screenshots=False), card_ids=[c["id"] for c in cards])
    watcher.driver = RowDriver(package_dir, results, cards, only=[r for r in os.environ.get("CARTOGEN_ONLY_ROWS", "").split(",") if r])
    timer = QTimer()
    timer.setInterval(POLL_MS)
    timer.timeout.connect(watcher.poll)
    timer.start()
    _KEEP.extend([watcher, timer])
    with contextlib.suppress(Exception):                       # a visible sign that the watcher is on (a message bar, not a panel); its absence tells the owner it did not start
        from qgis.utils import iface
        iface.messageBar().pushMessage("Smoke test", "Evidence watcher running: it saves the evidence when a result line is added to results\\RESULTS_GUI.csv", level=Qgis.MessageLevel.Info, duration=0)
    warning = "" if str(version).startswith(EXPECTED_QGIS) else f" WARNING: this run expects QGIS {EXPECTED_QGIS}"
    cards_mod.start_log(results, f"watcher running (rows={len(cards)}, package={build or 'no BUILD.txt'}, qgis={version}, cards={filled}){warning}")
    return watcher
