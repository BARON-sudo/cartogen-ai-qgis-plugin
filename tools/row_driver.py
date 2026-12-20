"""The row driver of the computer-use run (PLAN-093): sets the next row up with tools/row_setup.py and keeps its card at one short path. Pure apart from files and the injected `apply` / `finish`
(QGIS is touched only inside row_setup.apply), so tests/test_row_driver.py runs it offline. The watcher in tools/smoke_watch.py owns one and calls tick() after every look at RESULTS_GUI.csv."""
import contextlib
import os
import time

import row_setup
import smoke_cards as cards_mod


class RowDriver:
    """Sets the next row up (tools/row_setup.py) and keeps its card at one short path, so the tester only has to click and judge. Two ways to be told which row:
    on its own (the Claude app tester: the first row with no result line, after the previous row's evidence is complete) or by the autopilot (a SETUP_REQUEST.json it writes while AUTOPILOT_MODE exists).
    It also accepts the result as one line in <short root>\\RESULT.txt and records it. `apply` and `finish` are injected so the logic runs without QGIS (tests/test_smoke_watch_live.py)."""

    def __init__(self, package, results, cards, apply=None, finish=None, log=None, clock=time.time, only=(), ready=None, grace_s=90.0):
        self.package, self.results, self.cards, self.clock, self.only = package, results, cards, clock, tuple(only)
        self.ready, self.grace_s, self.born = ready or row_setup.plugin_ready, grace_s, clock()
        self.root = row_setup.short_root(package)
        self.apply = apply or (lambda card, skip_render: row_setup.apply(card, package, self.root, results, skip_render=skip_render))
        self.finish = finish or (lambda card, started: row_setup.finish(card, package, self.root, results, started))
        self.log = log or (lambda text: cards_mod.start_log(results, text))
        self.active = None               # {'card', 'started'}
        self.last_seq = None
        self.said_done = False

    def tick(self, watcher):
        self._ingest_short_result()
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
                self._write_card("EVERY ROW HAS A RESULT. Nothing more to do on screen: run ANALYZE.bat (or wait for RUN_EVERYTHING to finish) and read results\\REPORT.md.\n")
                self.log("row driver: every runnable row has a result")
            return
        self._open(card, skip_render=False)

    def _open(self, card, skip_render, answer=None):
        row = card["id"]
        self.log(f"row driver: setting up {row}")
        started = self.clock()
        out = self.apply(card, skip_render)
        self.active = {"card": card, "started": started}
        for problem in out.get("problems", []):
            self.log(f"row driver: {row}: could not: {problem}")
        row_setup.write_json(os.path.join(self.results, row_setup.ACTIVE_ROW), {"row": row, "started": started, "project": out.get("project", "")})
        self._write_card(out.get("card", ""))
        if answer is not None:
            row_setup.write_json(os.path.join(self.results, row_setup.SETUP_DONE), {"seq": answer.get("seq"), "row": row, "ok": out.get("ok", False), "notes": out.get("notes", []),
                                                                                       "problems": out.get("problems", []), "images": out.get("images", []), "files": out.get("files", "")})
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

    def _ingest_short_result(self):
        """A tester that cannot write results/RESULTS_GUI.csv (a long path) writes one line into <short root>\\RESULT.txt; it becomes the row's result line, once.
        The line is 'ROW | STATUS | note | observations' (the old 'STATUS | note | observations' still works). Which row it belongs to is never guessed from what is open now:
          - a line that names a row is recorded under THAT row (when it has no result yet), whatever row is open;
          - a line that names none is taken only if the file was written after the open row was set up; an older one is a leftover from before a QGIS restart and is set aside as RESULT.txt.stale.
        Why (Haiku L5 run, 2026-12-20): QGIS crashed with the L5 verdict written but unread; the next QGIS set L5 up again and took the line two seconds later, as 'L5 took 3.0 seconds'."""
        path = os.path.join(self.root, row_setup.SHORT_RESULT)
        if not os.path.isfile(path) or self.active is None:
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            written = os.path.getmtime(path)
        except OSError:
            return
        card_ids = [c["id"] for c in self.cards]
        named, body = row_setup.split_row_prefix(text, card_ids)
        parsed = row_setup.parse_short_result(body)
        if parsed is None:
            if text.strip():
                self.log(f"row driver: RESULT.txt is not in the form ROW | STATUS | note | observations: {text.strip()[:120]!r}")
            return
        status, note, observations = parsed
        active_row, started = self.active["card"]["id"], self.active["started"]
        row = named or active_row
        if named is None and written < started - 1:
            self._set_aside(path, ".stale", f"RESULT.txt (written before {active_row} was set up, and naming no row) was set aside, not recorded: {status} {note[:80]!r}")
            return
        if row in cards_mod.finished_rows(self.results):
            # Haiku run 2026-12-20: the tester wrote E3's verdict twice, nine seconds apart. The second line passed the old test (it named the OPEN row, so `row != active_row` was false)
            # and RESULTS_GUI.csv held E3 twice. The first verdict stands for every row, open or not; the extra line is kept as RESULT.txt.duplicate for a person to read.
            self._set_aside(path, ".duplicate" if row == active_row else ".other_row", f"RESULT.txt names {row}, which already has a result; set aside, the first line stands")
            return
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
        with contextlib.suppress(OSError):
            os.replace(path, path + ".done")
        self.log(f"row driver: result for {row} taken from RESULT.txt: {status}" + (" (written before the restart; the screen evidence is of the restarted row)" if after_restart else ""))

    def _set_aside(self, path, suffix, message):
        with contextlib.suppress(OSError):
            os.replace(path, path + suffix)
        self.log(f"row driver: {message}")
