"""The harness tools the tester (the Codex or Gemini CLI) may run besides using the screen: read the card, read and write files in the granted folder, make the row's private copy of the test
files, check or restart QGIS, and record the result. The CLI runs them as `python tools/run_autopilot.py tool <name> --json '{...}'`.

Why they exist: an agent that clicks in a terminal or a file manager lost rows in the earlier runs (typing blocked, CSV lines mistyped, copies that collided).
Here the harness does those jobs itself, behind PathGuard, and the tester asks for them by name. The model never writes RESULTS_GUI.csv: record_result does, with the real timings, so a
malformed line is impossible and a PASS without notes is refused. Pure apart from files; QGIS control is injected."""
import json
import os
import shutil
import time

import smoke_cards

from .consent import PathGuard, looks_like_secret

MAX_READ = 60_000


TOOL_HELP = {
    "read_card": "{} the card again (it is already in your prompt)",
    "fs_read": '{"path": "..."} read a text file inside the package folder (or the installed QGIS folder, read only); large files are cut',
    "fs_write": '{"path": "...", "content": "...", "append": false} write a text file inside the package folder; never for RESULTS_GUI.csv, use record_result',
    "fs_list": '{"path": "..."} list a folder inside the package folder',
    "make_work_copy": "{} make this row's own copy of 3_test_files in results/work/<row>_copy and print its path; never edit the original",
    "qgis": '{"action": "status"|"bring_onscreen"|"restart"} check QGIS (running? crash, frozen or off-screen window), move off-screen windows to the middle, or restart it (the open row\'s work is lost)',
    "record_result": '{"status": "PASS"|"PARTIAL"|"FAIL"|"SKIP", "note": "one line", "observations": "what you did and saw, one line each"} call exactly once; a PASS needs observations of what you saw on screen',
}


def tool_names():
    """The tools the tester may run, found from the ToolBox methods so the list in the prompt cannot drift from the code."""
    return [n[2:] for n in dir(ToolBox) if n.startswith("t_")]


class ToolBox:
    def __init__(self, package, card, guard, qgis=None, clock=time.time, wait_evidence=None):
        self.package, self.card, self.guard, self.qgis, self.clock = package, card, guard, qgis, clock
        self.results = os.path.join(package, "results")
        self.row_id = card["id"]
        self.started = clock()
        self.recorded = None            # the status once record_result has run
        self.wait_evidence = wait_evidence
        self.images = []                # pictures the harness attaches to the agent's message
        self.verdict_mode = False       # True: the agent runs no tools and ends with a RESULT line that the driver records

    # --- dispatch
    def call(self, name, args):
        """(text, is_error). Never raises: a failing tool is an error result the model can read and react to."""
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            return f"unknown tool {name}", True
        try:
            return fn(**(args or {})), False
        except PermissionError as e:
            return f"not allowed: {e}", True
        except (OSError, ValueError, TypeError) as e:
            return f"{type(e).__name__}: {e}", True

    # --- tools
    def t_read_card(self):
        return smoke_cards.card_text(self.card).replace("<PACKAGE>", self.package)

    def t_fs_read(self, path):
        real = self.guard.check(self._abs(path))
        with open(real, encoding="utf-8", errors="replace") as fh:
            text = fh.read(MAX_READ + 1)
        return text[:MAX_READ] + ("\n[cut: file is longer]" if len(text) > MAX_READ else "")

    def t_fs_write(self, path, content, append=False):
        real = self.guard.check(self._abs(path), write=True)
        if looks_like_secret(content):
            raise PermissionError("the text looks like an API key or secret; nothing like that is written")
        if os.path.basename(real).lower() == "results_gui.csv":
            raise PermissionError("RESULTS_GUI.csv is written by record_result only")
        os.makedirs(os.path.dirname(real), exist_ok=True)
        with open(real, "a" if append else "w", encoding="utf-8") as fh:
            fh.write(content)
        return f"wrote {len(content)} characters to {real}"

    def t_fs_list(self, path):
        real = self.guard.check(self._abs(path))
        return "\n".join(sorted(f"{n}/" if os.path.isdir(os.path.join(real, n)) else n for n in os.listdir(real))[:300])

    def t_make_work_copy(self):
        src = os.path.join(self.package, "3_test_files")
        dst = os.path.join(self.results, "work", f"{self.row_id}_copy")
        self.guard.check(dst, write=True)
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)         # a copy left by an earlier attempt is the contamination this exists to prevent
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("cartogen_evidence"))
        return dst

    def t_qgis(self, action):
        if self.qgis is None:
            return "QGIS control is not available in this run"
        if action == "status":
            found = self.qgis.inspect()
            return json.dumps({"running": self.qgis.running(), **{k: [w.get("title", "") for w in v] for k, v in found.items()}})
        if action == "bring_onscreen":
            return f"moved {self.qgis.bring_onscreen()} window(s) onto the screen"
        if action == "restart":
            self.qgis.restart()
            return "QGIS was closed and is opening again; wait about a minute, take a screenshot, and start the row again from its first step"
        raise ValueError(f"unknown action {action}")

    def t_record_result(self, status, note, observations):
        if self.recorded:
            raise ValueError(f"the result for {self.row_id} is already recorded ({self.recorded})")
        status = str(status).upper()
        if status not in smoke_cards.STATUSES:
            raise ValueError(f"status must be one of {', '.join(smoke_cards.STATUSES)}")
        if status == "PASS" and len((observations or "").strip()) < 20:
            raise ValueError("a PASS needs observations that say what you saw (at least one real line)")
        if not (note or "").strip():
            raise ValueError("note must not be empty")
        folder = os.path.join(self.results, "evidence", self.row_id)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "observations.txt"), "w", encoding="utf-8") as fh:
            fh.write(observations.strip() + "\n")
        now = self.clock()
        smoke_cards.append_result(self.results, {"row": self.row_id, "status": status, "note": " ".join(str(note).split()), "started": round(self.started, 1),
                                                 "finished": round(now, 1), "seconds": round(now - self.started, 1), "evidence_error": ""})
        self.recorded = status
        return f"recorded {self.row_id}: {status}. The evidence is taken by the watcher in about 10 seconds; stop now, do not touch QGIS."

    def _abs(self, path):
        path = str(path)
        return path if os.path.isabs(path) else os.path.join(self.package, path)


def log_size(results):
    """Size of watcher.log now, taken BEFORE an attempt so that evidence lines of an earlier attempt at the same row are not mistaken for this one's."""
    try:
        return os.path.getsize(os.path.join(results, "watcher.log"))
    except OSError:
        return 0


def wait_for_evidence(results, row_id, timeout_s=90.0, since=0, sleep=time.sleep, clock=time.monotonic):
    """Waits until watcher.log (past byte `since`) says 'evidence taken for <row>' (written by the watcher, tools/smoke_watch.py). Returns True/False. Pure given the clock and sleep."""
    log = os.path.join(results, "watcher.log")
    marker = f"evidence taken for {row_id} "
    end = clock() + timeout_s
    while True:
        try:
            with open(log, "rb") as fh:
                fh.seek(since)
                if marker in fh.read().decode("utf-8", errors="replace"):
                    return True
        except OSError:
            pass
        if clock() >= end:
            return False
        sleep(2.0)


__all__ = ["TOOL_HELP", "PathGuard", "ToolBox", "tool_names", "wait_for_evidence"]
