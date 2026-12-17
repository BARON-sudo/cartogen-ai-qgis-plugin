"""The autopilot loop: one row at a time, every failure turned into a decision from failures.decide, state saved after every step so any stop can be resumed.

Exit codes: 0 every runnable row has a result and nothing is UNSUPPORTED or unrun; 1 finished but the report shows UNSUPPORTED / unrun / failed program rows; 3 stopped by a failure only the owner
can fix (key, bad request, no consent); 75 parked until a provider's quota resets (run the same command again, it resumes)."""
import contextlib
import json
import os
import sys
import time
from dataclasses import dataclass, field, replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyze_smoke_run
import prepare_run
import smoke_cards

import row_setup

from . import consent, contamination, failures, prompt, steps
from .agent_tools import ToolBox, log_size, wait_for_evidence
from .consent import ConsentError, PathGuard, load_grant
from .drivers import Budget, DriverResult
from .qgis_ctl import profile_ini, restore_profile, snapshot_profile, wait_for
from .state import RunState, next_row

EXIT_OK, EXIT_UNTRUSTED, EXIT_OWNER, EXIT_PARKED = 0, 1, 3, 75
SLOW_FACTOR = 3.0                       # rows the card marks slow (downloads, OSM, STAC) get this many times the time budget


@dataclass
class Config:
    package: str
    qgis_dir: str = ""
    max_wait_s: float = 2 * 3600        # longest in-process wait for a provider quota to reset before parking the run
    hung_limit_s: float = 480.0
    evidence_timeout_s: float = 90.0
    watcher_timeout_s: float = 180.0
    row_budget: Budget = field(default_factory=Budget)
    only_rows: tuple = ()               # run just these rows (a smoke test of the autopilot itself)
    max_total_attempts: int = 0         # 0 = 3 per runnable card
    restart_every: int = contamination.RESTART_EVERY
    manage_qgis: bool = True
    verdict_mode: bool = True           # the agent runs no harness tools and ends with a RESULT line (PC trial 3); False = the old tool-calling prompt
    setup_requests: bool = True         # ask the watcher inside QGIS to set each row up (tools/row_setup.py); False in the offline tests that have no watcher
    setup_timeout_s: float = 300.0      # how long to wait for the watcher to set a row up (the layout-check row renders pages)
    harness_steps: bool = True          # rows with a script the harness can run itself (steps.py) are run by it, the agent only looks at the pictures


class Monitor:
    """Called by the driver every few steps. Returns (failure kind or '', note for the model). Tracks how long QGIS has been 'Not Responding'."""

    def __init__(self, qgis, hung_limit_s, clock=time.monotonic):
        self.qgis, self.hung_limit, self.clock = qgis, hung_limit_s, clock
        self.hung_since = None
        self.moved = 0

    def __call__(self):
        if not self.qgis.running():
            return failures.QGIS_CRASH, "QGIS is no longer running"
        found = self.qgis.inspect()
        if found["crash"]:
            return failures.QGIS_CRASH, "crash window: " + "; ".join(w.get("title", "") for w in found["crash"])
        note = ""
        if found["hung"]:
            self.hung_since = self.clock() if self.hung_since is None else self.hung_since
            waited = self.clock() - self.hung_since
            if waited > self.hung_limit:
                return failures.QGIS_HUNG, f"QGIS has shown Not Responding for {int(waited)} s"
            note = f"QGIS shows Not Responding ({int(waited)} s so far). Some tools block it for minutes: wait and click nothing."
        else:
            self.hung_since = None
        if found["offscreen"]:
            self.moved += self.qgis.bring_onscreen()
            if self.moved > 4:
                return failures.OFFSCREEN_DIALOG, "a window keeps opening outside the screen"
            note = (note + " " if note else "") + "A window was outside the screen and has been moved to the middle: take a screenshot."
        return "", note


class Runner:
    def __init__(self, cfg, providers, qgis, sleep=time.sleep, clock=time.time, log=print, playbook=None):
        """providers: ordered list of Driver (the failover chain)."""
        self.cfg, self.providers, self.qgis, self.sleep, self.clock, self.log = cfg, providers, qgis, sleep, clock, log
        self.package = os.path.abspath(cfg.package)
        self.results = os.path.join(self.package, "results")
        self.auto_dir = os.path.join(self.results, "autopilot")
        os.makedirs(self.auto_dir, exist_ok=True)
        self.state = RunState(os.path.join(self.auto_dir, "state.json"), clock=clock)
        self.chain = [d.name for d in providers]
        self.by_name = {d.name: d for d in providers}
        self.playbook = playbook if playbook is not None else prompt.load_playbook()
        self.cards = []
        self.prev_card, self.prev_outcome, self.rows_since_restart = None, "", 0
        self.ini = profile_ini()

    # ---- helpers
    def say(self, text):
        self.log(f"[autopilot] {text}")
        smoke_cards.start_log(self.results, f"autopilot: {text}")

    def _watcher_ready(self, since):
        log = os.path.join(self.results, "watcher.log")

        def ready():
            try:
                with open(log, "rb") as fh:
                    fh.seek(since)
                    return "watcher running" in fh.read().decode("utf-8", errors="replace")
            except OSError:
                return False
        return wait_for(ready, self.cfg.watcher_timeout_s, 2.0, sleep=self.sleep)

    def start_qgis(self):
        """Starts QGIS if it is not running and waits for the watcher's 'watcher running' line. Returns True when the watcher is up."""
        if not self.cfg.manage_qgis:
            return True
        if self.qgis.running() and not self.qgis.inspect()["crash"]:
            return True
        since = log_size(self.results)
        self.qgis.stop()
        contamination.clear_markers(self.results)
        self.qgis.start()
        ok = self._watcher_ready(since)
        self.say("QGIS started, watcher " + ("running" if ok else "did NOT report within the time limit (see results/watcher.log and watcher_errors.txt)"))
        return ok

    def clean_restart(self, why):
        if not self.cfg.manage_qgis:
            return
        self.say(f"clean restart of QGIS: {why}")
        self.qgis.stop()
        contamination.clear_markers(self.results)
        restored = contamination.restore_inputs(self.package)
        if restored:
            self.state.event("test files restored: " + ", ".join(restored))
        if restore_profile(self.ini, os.path.join(self.auto_dir, "QGIS4.ini.pristine")):
            self.state.event("QGIS settings file put back")
        self.rows_since_restart = 0
        self.start_qgis()

    # ---- preflight
    def preflight(self):
        grant = load_grant(self.package, clock=self.clock)            # raises ConsentError
        self.guard = PathGuard(grant)
        with open(os.path.join(self.package, "cards.json"), encoding="utf-8") as fh:
            self.cards = json.load(fh)
        problems = contamination.check_inputs(self.package)
        if problems:
            self.say("test files are not as built: " + "; ".join(problems[:5]))
        if not contamination.snapshot_pristine(self.package):
            self.say("WARNING: no 3_test_files folder to snapshot")
        snapshot_profile(self.ini, self.auto_dir)
        prepare_run.prepare(self.package)                               # CARDS_FILLED.md and the SKIP lines for human rows
        for name in (row_setup.SETUP_REQUEST, row_setup.SETUP_DONE, row_setup.ACTIVE_ROW):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(self.results, name))
        if self.cfg.setup_requests:
            with open(os.path.join(self.results, row_setup.HARNESS_MODE), "w", encoding="utf-8") as fh:
                fh.write("the autopilot is driving: the watcher in QGIS sets a row up only when asked (SETUP_REQUEST.json)\n")
        if problems:
            contamination.restore_inputs(self.package)
        return self.start_qgis()

    # ---- one attempt
    def pick_provider(self):
        """The first healthy provider, waiting (or parking) when none is. Returns the Driver, or ('park', seconds)."""
        while True:
            avail = self.state.available(self.chain)
            if avail:
                return self.by_name[avail[0]]
            wait = self.state.next_available_in(self.chain)
            if wait > self.cfg.max_wait_s:
                return ("park", wait)
            self.say(f"every provider is cooling down; waiting {int(wait)} s")
            self.sleep(min(wait + 1, 600))

    def request_setup(self, card, skip_render):
        """Asks the watcher inside QGIS to set the row up (private files, saved project, layers, empty chat; tools/row_setup.py) and waits for its answer. Returns the answer dict or None."""
        if not (self.cfg.manage_qgis and self.cfg.setup_requests):
            return None
        done_path = os.path.join(self.results, row_setup.SETUP_DONE)
        with contextlib.suppress(OSError):
            os.remove(done_path)
        seq = int(self.clock() * 1000)
        row_setup.write_json(os.path.join(self.results, row_setup.SETUP_REQUEST), {"seq": seq, "row": card["id"], "skip_render": bool(skip_render)})

        def answered():
            answer = row_setup.read_json(done_path)
            return bool(answer) and answer.get("seq") == seq
        if not wait_for(answered, self.cfg.setup_timeout_s, 2.0, sleep=self.sleep):
            self.say(f"{card['id']}: the watcher did not answer the setup request in {int(self.cfg.setup_timeout_s)} s")
            return None
        return row_setup.read_json(done_path)

    def run_attempt(self, card, driver):
        row_id = card["id"]
        since = log_size(self.results)
        attempt = self.state.start_attempt(row_id, driver.name)
        base = self.cfg.row_budget
        budget = replace(base, max_seconds=base.max_seconds * (SLOW_FACTOR if card.get("slow") else 1))
        toolbox = ToolBox(self.package, card, self.guard, qgis=self.qgis, clock=self.clock)
        with open(os.path.join(self.auto_dir, "current_row.json"), "w", encoding="utf-8") as fh:
            json.dump({"row": row_id, "started": toolbox.started, "attempt": attempt}, fh)
        pre = steps.pre_steps(card, self.package, self.cfg.qgis_dir) if self.cfg.harness_steps else None
        setup = self.request_setup(card, skip_render=bool(pre))
        if setup and setup.get("problems"):
            self.state.event(f"{row_id}: setup problems: " + "; ".join(setup["problems"])[:300])
        if pre and pre["verdict"]:                                    # the harness already knows the answer: no agent, no cost
            status, note, observations = pre["verdict"]
            toolbox.call("record_result", {"status": status, "note": note, "observations": observations})
            res = DriverResult()
            self._save_transcript(row_id, attempt, "harness", res)
            return self._finish_attempt(card, row_id, res, since)
        if self.cfg.verdict_mode:
            toolbox.verdict_mode, toolbox.images = True, list((pre or {}).get("images", [])) + list((setup or {}).get("images", []))
            notes = " ".join(x for x in ((pre or {}).get("notes", ""), ("The script could not do: " + "; ".join(setup["problems"]) + ". Say SKIP with these words if a step depends on it.") if setup and setup.get("problems") else "") if x)
            sys_prompt = prompt.verdict_prompt(self.package, card_text=toolbox.t_read_card(), harness_notes=notes)
        else:
            sys_prompt = prompt.system_prompt(self.package, self.playbook, tool_cmd=f"{sys.executable} {os.path.join(self.package, 'tools', 'run_autopilot.py')} tool", card_text=toolbox.t_read_card())
        monitor = Monitor(self.qgis, self.cfg.hung_limit_s) if self.cfg.manage_qgis else None
        res = driver.run_row(card, toolbox, sys_prompt, budget, monitor=monitor)
        self._save_transcript(row_id, attempt, driver.name, res)
        return self._finish_attempt(card, row_id, res, since)

    def _finish_attempt(self, card, row_id, res, since):
        if res.ok and not smoke_cards.load_results(self.results).get(row_id):
            res.kind, res.detail = failures.NO_RESULT, res.detail or "no line was written"
        if res.ok:
            status = smoke_cards.load_results(self.results)[row_id]["status"]
            if not wait_for_evidence(self.results, row_id, self.cfg.evidence_timeout_s, since, sleep=self.sleep):
                res.kind, res.detail = failures.NO_EVIDENCE, "the watcher did not report evidence for this row"
            else:
                trust, why = self.judge(card, row_id)
                if trust == "UNSUPPORTED" and status == "PASS":
                    res.kind, res.detail = failures.NO_EVIDENCE, why
            res.detail = res.detail or status
        return res

    def judge(self, card, row_id):
        claim = smoke_cards.load_results(self.results).get(row_id)
        ev = analyze_smoke_run.evidence_for(self.results, row_id)
        return analyze_smoke_run.judge(card, claim, ev, dock_shown=True)

    def _save_transcript(self, row_id, attempt, driver_name, res):
        folder = os.path.join(self.auto_dir, "transcripts")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{row_id}_attempt{attempt}.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"driver {driver_name}; steps {res.steps}; tokens {res.usage}; outcome {res.kind or 'recorded'}: {res.detail}\n")
            fh.write("\n".join("[redacted: looks like a key]" if consent.looks_like_secret(str(line)) else str(line) for line in res.transcript) + "\n")

    # ---- the loop
    def handle_failure(self, card, driver, res):
        """Turns a failed attempt into the next step. Returns 'again' (retry the row), 'next' (row closed) or 'park' / 'stop'."""
        row_id, kind = card["id"], res.kind
        self.state.end_attempt(row_id, "failed", kind, res.detail)
        hint = failures.parse_wait_seconds(res.detail, self._minutes_of_day())
        same = sum(1 for h in self.state.row(row_id)["history"] if h.get("outcome") == "failed" and h.get("kind") == kind and h.get("provider") == driver.name) - 1
        others = len([n for n in self.state.available(self.chain) if n != driver.name])
        step, wait = failures.decide(kind, max(0, same), others, wait_hint_s=hint, max_park_s=self.cfg.max_wait_s)
        if kind == failures.AUTH and others > 0:
            step, wait = "failover", 0.0                 # one provider's key is bad: use the next, stop the run only when none is left
        if kind in failures.PROVIDER_KINDS and step in ("failover", "park", "stop_run"):
            cooldown = {failures.USAGE_LIMIT: hint or 3600, failures.RATE_LIMIT: hint or 120, failures.OUTAGE: 60}.get(kind, 10 ** 9)
            self.state.provider_down(driver.name, cooldown, f"{kind}: {res.detail[:120]}")
        if kind not in failures.PROVIDER_KINDS and self.state.row_exhausted(row_id) and step not in ("skip_row", "stop_run"):
            step = "skip_row"
        self.say(f"{row_id}: {kind} ({res.detail[:100]}) -> {step}" + (f" after {int(wait)} s" if wait else ""))
        if step == "stop_run":
            self.state.event(f"stopped: {kind}: {res.detail[:200]}")
            self.state.save()
            return "stop"
        if step == "park":
            if wait <= self.cfg.max_wait_s:
                return "again"                            # pick_provider waits for the cooldown in this process
            self.state.park(wait, f"{kind}: {res.detail[:120]}")
            return "park"
        if step == "skip_row":
            self._skip(card, kind, res.detail)
            return "next"
        if step == "retry":
            self.sleep(wait)
        elif step == "fix_screen":
            self.qgis.bring_onscreen()
        elif step in ("restart_qgis", "clean_restart"):
            if smoke_cards.load_results(self.results).get(row_id) and kind in (failures.NO_EVIDENCE, failures.NO_RESULT, failures.QGIS_CRASH):
                contamination.remove_result_line(self.results, row_id, f"{kind}: {res.detail[:150]}", clock=self.clock)
            self.sleep(wait)
            self.clean_restart(f"{row_id} {kind}")
        # failover needs no action here: the failing provider is in cooldown, pick_provider takes the next
        return "again"

    def _skip(self, card, kind, detail):
        row_id = card["id"]
        if not smoke_cards.load_results(self.results).get(row_id):          # an unsupported PASS line stays as it is: the report shows it as UNSUPPORTED
            smoke_cards.append_result(self.results, {"row": row_id, "status": "SKIP", "note": f"autopilot gave up ({kind}): {' '.join(detail.split())[:200]}",
                                                     "started": round(self.clock(), 1), "finished": round(self.clock(), 1), "seconds": 0, "evidence_error": f"autopilot-{kind}"})
        self.state.mark(row_id, "skipped")
        self.prev_card, self.prev_outcome = card, kind

    def _minutes_of_day(self):
        t = time.localtime(self.clock())
        return t.tm_hour * 60 + t.tm_min

    def run(self):
        try:
            if not self.preflight():
                self.say("the evidence watcher is not running: results would be unsupported; continuing, the report will say so")
        except ConsentError as e:
            self.say(str(e))
            return EXIT_OWNER
        if not self.providers:
            self.say("no provider configured")
            return EXIT_OWNER
        runnable = [c for c in self.cards if c.get("can_run") and (not self.cfg.only_rows or c["id"] in self.cfg.only_rows)]
        cap = self.cfg.max_total_attempts or 3 * max(1, len(runnable))
        total = 0
        while total < cap:
            finished = smoke_cards.finished_rows(self.results)
            card = next_row(runnable, finished, self.state)
            if card is None:
                break
            if contamination.needs_clean_restart(self.prev_card, self.prev_outcome, self.rows_since_restart, self.cfg.restart_every) or contamination.check_inputs(self.package):
                self.clean_restart("before " + card["id"])
            elif not self.qgis.running() and self.cfg.manage_qgis:
                self.start_qgis()
            picked = self.pick_provider()
            if isinstance(picked, tuple):
                self.state.park(picked[1], "every provider is out of quota")
                return self._parked(picked[1])
            total += 1
            res = self.run_attempt(card, picked)
            self.rows_since_restart += 1
            if res.ok:
                status = smoke_cards.load_results(self.results)[card["id"]]["status"]
                self.state.end_attempt(card["id"], "recorded", "", status)
                self.state.provider_ok(picked.name)
                self.state.mark(card["id"], "done")
                self.prev_card, self.prev_outcome = card, status
                self.say(f"{card['id']}: {status} ({res.steps} steps, {res.usage['input']}+{res.usage['output']} tokens, {picked.name})")
                continue
            outcome = self.handle_failure(card, picked, res)
            if outcome == "stop":
                return EXIT_OWNER
            if outcome == "park":
                return self._parked(self.state.data["parked_until"] - self.clock())
        return self.finish(total >= cap)

    def _parked(self, seconds):
        path = os.path.join(self.auto_dir, "PARKED.txt")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.clock() + max(0, seconds)))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"Run parked: every provider is out of quota or unavailable. Run the same command again after {when}; it carries on at the first row with no result.\n")
        self.say(f"parked until about {when}; run the same command again then (exit {EXIT_PARKED})")
        return EXIT_PARKED

    def finish(self, hit_cap=False):
        from . import report
        self.say("writing the report" + (" (stopped at the attempt cap)" if hit_cap else ""))
        with contextlib.suppress(OSError):
            os.remove(os.path.join(self.results, row_setup.HARNESS_MODE))      # a later run with the Claude app must find the watcher driving the rows again
        text, counts, machine = analyze_smoke_run.build_report(self.results, self.cards)
        text += report.section(self.results, self.state, self.cards)
        with open(os.path.join(self.results, "REPORT.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        bad = counts.get("UNSUPPORTED", 0) + counts.get("NO RESULT", 0) + machine.get("FAIL", 0) + machine.get("ERROR", 0)
        return EXIT_UNTRUSTED if bad or hit_cap else EXIT_OK
