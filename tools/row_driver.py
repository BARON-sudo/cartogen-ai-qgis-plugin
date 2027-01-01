"""The row driver of the computer-use run (PLAN-093): sets the next row up with tools/row_setup.py and keeps its card at one short path. Pure apart from files and the injected `apply` / `finish`
(QGIS is touched only inside row_setup.apply), so tests/test_row_driver.py runs it offline. The watcher in tools/smoke_watch.py owns one and calls tick() after every look at RESULTS_GUI.csv."""
import contextlib
import os
import time

import kit_requests
import row_setup
import run_pause
import smoke_cards as cards_mod

RESULT_SETTLE_S = 2.0        # PLAN-109 F12: a RESULT.txt written less than this long ago may still be half written; it is read on the next look (the watcher looks every 3 s)
PAUSE_WORDS = {"PAUSE": "PAUSE", "PAUSED": "PAUSE", "WAIT": "PAUSE", "WAITING": "PAUSE", "HOLD": "PAUSE", "RESUME": "RESUME", "RESUMED": "RESUME", "CONTINUE": "RESUME"}


class RowDriver:
    """Sets the next row up (tools/row_setup.py) and keeps its card at one short path, so the tester only has to click and judge. Two ways to be told which row:
    on its own (the Claude app tester: the first row with no result line, after the previous row's evidence is complete) or by the autopilot (a SETUP_REQUEST.json it writes while AUTOPILOT_MODE exists).
    It also accepts the result as one line in <short root>\\RESULT.txt and records it. `apply` and `finish` are injected so the logic runs without QGIS (tests/test_smoke_watch_live.py)."""

    def __init__(self, package, results, cards, apply=None, finish=None, log=None, clock=time.time, only=(), ready=None, grace_s=90.0, result_settle_s=RESULT_SETTLE_S, wall=time.time):
        self.package, self.results, self.cards, self.clock, self.only = package, results, cards, clock, tuple(only)
        self.ready, self.grace_s, self.born = ready or row_setup.plugin_ready, grace_s, clock()
        self.result_settle_s, self.wall = result_settle_s, wall        # PLAN-109 F12: the real clock, compared with the file's own time
        self.root = row_setup.short_root(package)
        self.apply = apply or (lambda card, skip_render: row_setup.apply(card, package, self.root, results, skip_render=skip_render))
        self.finish = finish or (lambda card, started: row_setup.finish(card, package, self.root, results, started))
        self.log = log or (lambda text: cards_mod.start_log(results, text))
        self.active = None               # {'card', 'started'}
        self.last_seq = None
        self.said_done = False
        self.card_text = ""              # the open row's card as row_setup wrote it, so a pause banner can be put above it and taken off again
        self.banner = ""                 # the pause banner now shown above it ('' = none)
        self.restarted = False           # the open row was set up while a pause on it was already standing: QGIS was started again, so it starts from step 1

    def tick(self, watcher):
        row_setup.panel_request(self.root)          # a card step that needs the panel narrow, normal or wide writes one word into PANEL.txt
        kit_requests.window_request(self.root)      # C56A: a card step that needs the Cartogen window at its narrowest writes narrow into WINDOW.txt
        self._ingest_short_result()
        self._show_pause()
        harness = os.path.exists(os.path.join(self.results, row_setup.HARNESS_MODE))
        if harness:
            request = row_setup.read_json(os.path.join(self.results, row_setup.SETUP_REQUEST))
            if request and request.get("seq") != self.last_seq and (self.ready() or self.clock() - self.born >= self.grace_s):
                self.last_seq = request.get("seq")
                if self.active is not None:                          # the autopilot gave the row up (no result): the next row replaces it
                    self._close(self.active["card"]["id"], abandoned=True)
                card = next((c for c in self.cards if c["id"] == request.get("row")), None)
                if card is not None:
                    self._open(card, skip_render=bool(request.get("skip_render")), answer=request)
                return
        if self.active is not None:
            row = self.active["card"]["id"]
            if row in cards_mod.finished_rows(self.results) and watcher.evidence_complete(row, self.clock()):
                self._close(row)
            return
        if harness:
            return                                                   # the autopilot says which row; nothing on its own
        if not self.ready() and self.clock() - self.born < self.grace_s:
            return                                                   # the plugin is still starting: a row set up now would have no chat to empty
        card = row_setup.next_row(self.cards, cards_mod.finished_rows(self.results), self.only)
        if card is None:
            if not self.said_done:
                self.said_done = True
                # PLAN-108: the tester is no longer sent to ANALYZE.bat (the Claude app did not let it run a .bat from the shell in the rc22 re-check run, so REPORT.md never appeared);
                # the supervisor writes the report itself as soon as every row has a result, while QGIS stays open.
                self._write_card("EVERY ROW HAS A RESULT. Nothing more to do on screen. RUN_EVERYTHING writes results\\REPORT.md by itself within about 2 minutes; "
                                 "do not run ANALYZE.bat. Read REPORT.md when it is there.\n")
                self.log("row driver: every runnable row has a result")
            return
        self._open(card, skip_render=False)

    def _open(self, card, skip_render, answer=None):
        row = card["id"]
        self.log(f"row driver: setting up {row}")
        started = self.clock()
        out = self.apply(card, skip_render)
        if not out.get("files") or not out.get("project"):
            # Owner's ask, 2026-12-28 ("fully automated ... with the troubleshooting of the issues during the test"): a row whose files could not be copied or whose
            # project could not be saved used to wait on the tester with a card that said so. The kit tries once more, and then writes SKIP with the reason itself.
            self.log(f"row driver: {row}: the set-up failed ({'; '.join(out.get('problems', [])) or 'no reason given'}); trying once more")
            out = self.apply(card, skip_render)
        self.active = {"card": card, "started": started}
        held = run_pause.current(self.results)
        self.restarted = bool(held and held.get("row") == row)
        self.card_text, self.banner = out.get("card", ""), run_pause.banner(held, self.restarted)
        for problem in out.get("problems", []):
            self.log(f"row driver: {row}: could not: {problem}")
        row_setup.write_json(os.path.join(self.results, row_setup.ACTIVE_ROW), {"row": row, "started": started, "project": out.get("project", "")})
        self._write_card(self.banner + self.card_text)
        if answer is not None:
            row_setup.write_json(os.path.join(self.results, row_setup.SETUP_DONE), {"seq": answer.get("seq"), "row": row, "ok": out.get("ok", False), "notes": out.get("notes", []),
                                                                                       "problems": out.get("problems", []), "images": out.get("images", []), "files": out.get("files", "")})
        if not out.get("files") or not out.get("project"):
            why = "; ".join(out.get("problems", [])) or "no reason given"
            cards_mod.append_result(self.results, {"row": row, "status": "SKIP", "note": f"the kit could not set this row up after two tries: {why}"[:400],
                                                   "started": round(started, 1), "finished": round(self.clock(), 1), "seconds": round(self.clock() - started, 1),
                                                   "evidence_error": "setup_failed"})
            self.log(f"row driver: {row}: SKIP written by the kit after two failed set-ups: {why[:200]}")
            return
        self.log(f"row driver: {row} is ready ({'ok' if out.get('ok') else 'with problems'}); its card is in {os.path.join(self.root, row_setup.SHORT_CARD)}")

    def _close(self, row, abandoned=False):
        card, started = self.active["card"], self.active["started"]
        try:
            self.finish(card, started)
        except Exception as e:
            cards_mod.start_error(self.results, f"finishing {row}", e)
        self.active = None
        with contextlib.suppress(OSError):
            os.remove(os.path.join(self.results, row_setup.ACTIVE_ROW))
        self.log(f"row driver: {row} closed" + (" without a result (replaced by the next request)" if abandoned else ""))

    def _write_card(self, text):
        for path in (os.path.join(self.root, row_setup.SHORT_CARD), os.path.join(self.results, "CURRENT_CARD.md")):
            with contextlib.suppress(OSError):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)

    def _show_pause(self):
        """Keeps the pause banner above the open row's card in step with results\\PAUSED.json (a pause may be started by the supervisor, outside QGIS). Pure apart from files."""
        if self.active is None:
            return
        want = run_pause.banner(run_pause.current(self.results), self.restarted)
        if want != self.banner:
            self.banner = want
            self._write_card(want + self.card_text)

    def _ingest_short_result(self):
        """A tester that cannot write results/RESULTS_GUI.csv (a long path) writes into <short root>\\RESULT.txt; each line becomes a row's result line, once.
        A line is 'ROW | STATUS | note | observations' (the old 'STATUS | note | observations' still works), or a control line 'ROW | PAUSE | why' / 'ROW | RESUME | what changed'
        (tools/run_pause.py). Which row a verdict belongs to is never guessed from what is open now:
          - a line that names a row is recorded under THAT row (when it has no result yet), whatever row is open;
          - a line that names none is taken only if the file was written after the open row was set up; an older one is a leftover from before a QGIS restart and is set aside as RESULT.txt.stale.
        Why (Haiku L5 run, 2026-12-20): QGIS crashed with the L5 verdict written but unread; the next QGIS set L5 up again and took the line two seconds later, as 'L5 took 3.0 seconds'.
        Every line is read on its own (PLAN-108, rc22 re-check run 2026-12-20): the tester wrote eight lines into the file at once, and the old reader split the whole file on '|', so lines 2 to 8
        became the 'observations' of the first row and were lost. The file is then appended to RESULT.txt.done (it used to replace it, so every row's line overwrote the one before)."""
        path = os.path.join(self.root, row_setup.SHORT_RESULT)
        if not os.path.isfile(path) or self.active is None:
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            written = os.path.getmtime(path)
        except OSError:
            return
        # Windows CI (PR 883): a file's time can read a few milliseconds AHEAD of time.time(), so with no settle time asked for the file is taken as it is.
        if self.result_settle_s > 0 and self.wall() - written < self.result_settle_s:
            return                                                   # possibly still being written: a half line would be recorded with a cut note
        lines = [ln for ln in text.splitlines() if ln.strip()]
        outcomes = [self._take_line(line, written) for line in lines]
        if not lines or all(o == "bad" for o in outcomes):
            if text.strip():
                self.log(f"row driver: RESULT.txt is not in the form ROW | STATUS | note | observations: {text.strip()[:120]!r}")
            return
        taken = [o for o in outcomes if o in ("taken", "pause", "resume", "repeat")]
        suffix = ".done" if taken else "." + next(o for o in outcomes if o != "bad")
        try:
            with open(path + suffix, "a", encoding="utf-8") as fh:
                fh.write(text if text.endswith("\n") else text + "\n")
            os.remove(path)
        except OSError:
            pass

    def _take_line(self, line, written):
        """Handles one line of RESULT.txt. Returns 'taken', 'pause', 'resume', 'repeat', 'stale', 'duplicate', 'other_row' or 'bad'."""
        card_ids = [c["id"] for c in self.cards]
        named, body = row_setup.split_row_prefix(line, card_ids)
        active_row, started = self.active["card"]["id"], self.active["started"]
        control = body.strip().partition("|")
        word = PAUSE_WORDS.get(control[0].strip().upper().rstrip(".:!"))
        if word:
            why = control[2].strip()
            if word == "PAUSE":
                # PLAN-109 F7: a pause is about the run, so it goes on the row that is OPEN. A PAUSE naming a finished row (written between two rows) used to stand under that
                # row's name and switch off the stall checks of the next row; PAUSED, WAIT and HOLD used not to be understood at all.
                held = run_pause.pause(self.results, active_row, "tester", why or "the tester is waiting", self.clock())
                self.log(f"row driver: run paused by the tester on {held.get('row')}: {held.get('reason', '')[:160]}")
                return "pause"
            done = run_pause.resume(self.results, self.clock(), why)
            self.log(f"row driver: run resumed on {active_row}" + (f" after {done['seconds']} s" if done else " (it was not paused)"))
            return "resume"
        parsed = row_setup.parse_short_result(body)
        if parsed is None:
            self.log(f"row driver: a line of RESULT.txt is not in the form ROW | STATUS | note | observations: {line.strip()[:120]!r}")
            return "bad"
        status, note, observations = parsed
        row = named or active_row
        if named is None and written < started - 1:
            self.log(f"row driver: RESULT.txt (written before {active_row} was set up, and naming no row) was set aside, not recorded: {status} {note[:80]!r}")
            return "stale"
        recorded = cards_mod.load_results(self.results).get(row) if row in cards_mod.finished_rows(self.results) else None
        if recorded is not None and str(recorded.get("status", "")).upper() == status.upper():
            # v5 Haiku run, 2027-01-02: the tester kept every row's line in one file and wrote the whole file each time, so each earlier line came back once per row and
            # REPORT.md listed them as problems. A line that repeats a recorded verdict is already recorded: it is dropped without a log line.
            return "repeat"
        if recorded is not None:
            # Haiku run 2026-12-20: the tester wrote E3's verdict twice, nine seconds apart. The second line passed the old test (it named the OPEN row, so `row != active_row` was false)
            # and RESULTS_GUI.csv held E3 twice. The first verdict stands for every row, open or not; the extra line is kept as RESULT.txt.duplicate for a person to read.
            self.log(f"row driver: RESULT.txt gives {row} a different verdict ({status}) from the one recorded ({recorded.get('status')}); set aside, the first line stands")
            return "duplicate" if row == active_row else "other_row"
        held = run_pause.current(self.results)
        if held and held.get("row") == row:
            run_pause.resume(self.results, self.clock(), "the tester wrote the row's verdict")          # a verdict means the tester is back at work
        after_restart = row == active_row and written < started - 1
        folder = os.path.join(self.results, "evidence", row)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "observations.txt"), "w", encoding="utf-8") as fh:
            fh.write((observations or note) + "\n")
        if row == active_row and not after_restart:
            began = ended = None
        else:                                                      # the real start of that work is not known: only when the line was written
            began = ended = written
        began, ended = (started, self.clock()) if began is None else (began, ended)
        cards_mod.append_result(self.results, {"row": row, "status": status, "note": note, "started": round(began, 1), "finished": round(ended, 1), "seconds": round(ended - began, 1),
                                               "evidence_error": "recorded_after_restart" if after_restart else ""})
        self.log(f"row driver: result for {row} taken from RESULT.txt: {status}" + (" (written before the restart; the screen evidence is of the restarted row)" if after_restart else ""))
        return "taken"

