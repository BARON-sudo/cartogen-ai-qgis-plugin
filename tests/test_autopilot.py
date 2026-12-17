"""Offline tests of the autopilot (tools/autopilot, tools/run_autopilot.py, PLAN-085): every failure rule, the consent guard, QGIS control and window rules with fakes, the contamination
restore, the Codex / Gemini CLI driver against fake processes (live usage limit, early finish, idle, timeout, QGIS crash), and the whole runner against a fake package (crash, quota
failover, parking and resume, missing evidence, contamination). Nothing here touches a real desktop, QGIS or CLI; the plan says plainly what only a real run can show."""
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_computer_use as bcu  # noqa: E402
import build_full_smoke as full  # noqa: E402
import smoke_cards as sc  # noqa: E402
from autopilot import agent_tools, consent, contamination, drivers, failures, prompt, qgis_ctl, report, runner, state, steps  # noqa: E402

_ALL_CARDS = sc.make_cards(full.all_rows(full.load()), bcu.machine_map()[0])
CARDS = [c for c in _ALL_CARDS if c["can_run"]][:4] + [c for c in _ALL_CARDS if not c["can_run"]][:1]


class TestFailures(unittest.TestCase):
    def test_classify_table(self):
        cases = [("You've hit your usage limit. Try again at 3:45 PM", None, failures.USAGE_LIMIT), ("RESOURCE_EXHAUSTED: quota exceeded", None, failures.USAGE_LIMIT),
                 ("credit balance is too low", 400, failures.USAGE_LIMIT), ("rate_limit_error", 429, failures.RATE_LIMIT), ("slow down", 429, failures.RATE_LIMIT), ("You have exhausted your capacity on this model", None, failures.USAGE_LIMIT),
                 ("Overloaded", 529, failures.OUTAGE), ("bad gateway", 502, failures.OUTAGE), ("ECONNRESET", None, failures.OUTAGE), ("invalid x-api-key", 401, failures.AUTH),
                 ("does not support tool types: computer_20251124", 400, failures.BAD_REQUEST), ("stop_reason: refusal", None, failures.REFUSAL),
                 ("qgiscrashhandler.exe is open", None, failures.QGIS_CRASH), ("QGIS (Not Responding)", None, failures.QGIS_HUNG), ("something odd", None, failures.UNKNOWN)]
        for text, status, want in cases:
            self.assertEqual(failures.classify(text, http_status=status), want, (text, status))
        self.assertEqual(failures.classify("x", timed_out=True), failures.TIMEOUT)

    def test_429_with_quota_words_is_a_usage_limit_not_a_rate_limit(self):
        self.assertEqual(failures.classify("You have reached your monthly usage limit", http_status=429), failures.USAGE_LIMIT)

    def test_wait_parsing(self):
        self.assertEqual(failures.parse_wait_seconds("retry-after: 30"), 30)
        self.assertEqual(failures.parse_wait_seconds("try again in 2h 15m"), 2 * 3600 + 15 * 60)
        self.assertEqual(failures.parse_wait_seconds("try again in 45 seconds"), 45)
        self.assertEqual(failures.parse_wait_seconds("try again at 3:45 PM", now_minutes_of_day=14 * 60), 105 * 60)
        self.assertEqual(failures.parse_wait_seconds("try again at 1:00 AM", now_minutes_of_day=23 * 60), 2 * 3600)      # wraps past midnight
        self.assertEqual(failures.parse_wait_seconds("Your quota will reset after 3h12m."), 3 * 3600 + 12 * 60)
        self.assertIsNone(failures.parse_wait_seconds("nothing here"))

    def test_backoff_grows_and_caps(self):
        rng = random.Random(1)
        waits = [failures.backoff_delay(i, 5, 120, rng, jitter=0) for i in range(8)]
        self.assertEqual(waits, [5, 10, 20, 40, 80, 120, 120, 120])

    def test_decide(self):
        self.assertEqual(failures.decide(failures.RATE_LIMIT, 0, 1)[0], "retry")
        self.assertEqual(failures.decide(failures.RATE_LIMIT, 6, 1)[0], "failover")
        self.assertEqual(failures.decide(failures.RATE_LIMIT, 6, 0)[0], "park")
        self.assertEqual(failures.decide(failures.USAGE_LIMIT, 0, 1)[0], "failover")
        step, wait = failures.decide(failures.USAGE_LIMIT, 0, 0, wait_hint_s=5400)
        self.assertEqual((step, wait), ("park", 5400.0))
        self.assertEqual(failures.decide(failures.AUTH, 0, 0)[0], "stop_run")
        self.assertEqual(failures.decide(failures.BAD_REQUEST, 0, 3)[0], "stop_run")
        self.assertEqual(failures.decide(failures.REFUSAL, 0, 3)[0], "skip_row")
        self.assertEqual(failures.decide(failures.QGIS_CRASH, 0, 0)[0], "restart_qgis")
        self.assertEqual(failures.decide(failures.QGIS_CRASH, 2, 0)[0], "skip_row")           # the third crash on one row is a finding, not a loop
        self.assertEqual(failures.decide(failures.NO_EVIDENCE, 1, 0)[0], "skip_row")
        self.assertEqual(failures.decide(failures.OFFSCREEN_DIALOG, 2, 0)[0], "clean_restart")

    def test_every_kind_has_a_policy_and_a_playbook_entry(self):
        entries = prompt.load_playbook()
        self.assertEqual(set(failures.ALL_KINDS), set(entries), "docs/autopilot_playbook.json must have exactly one entry per failure kind")
        self.assertEqual(set(failures.ALL_KINDS), set(failures.POLICY))
        for kind, e in entries.items():
            for key in ("title", "symptom", "detect", "harness", "agent", "owner"):
                self.assertTrue(e.get(key), (kind, key))

    def test_generated_playbook_doc_is_in_step(self):
        want = prompt.render_playbook_md(prompt.load_playbook()) + "\n"
        have = (ROOT / "docs" / "AUTOPILOT_PLAYBOOK.md").read_text(encoding="utf-8")
        self.assertEqual(have, want, "run: python tools/run_autopilot.py playbook")


class TestConsent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pkg = os.path.join(self.tmp, "pkg")
        self.qgis = os.path.join(self.tmp, "qgis")
        os.makedirs(os.path.join(self.pkg, "results"))
        os.makedirs(self.qgis)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_no_grant_expired_and_moved_package_are_refused(self):
        with self.assertRaises(consent.ConsentError):
            consent.load_grant(self.pkg)
        g = consent.make_grant(self.pkg, self.qgis, clock=lambda: 1000.0, ttl_s=10)
        consent.write_grant(g)
        with self.assertRaises(consent.ConsentError) as cm:
            consent.load_grant(self.pkg, clock=lambda: 2000.0)
        self.assertIn("expired", str(cm.exception))
        self.assertEqual(consent.load_grant(self.pkg, clock=lambda: 1005.0)["package"], os.path.abspath(self.pkg))
        data = json.loads(Path(consent.consent_path(self.pkg)).read_text())
        data["package"] = "/somewhere/else"
        Path(consent.consent_path(self.pkg)).write_text(json.dumps(data))
        with self.assertRaises(consent.ConsentError):
            consent.load_grant(self.pkg, clock=lambda: 1005.0)

    def test_guard_allows_package_blocks_outside_secrets_and_symlink_escape(self):
        guard = consent.PathGuard(consent.make_grant(self.pkg, self.qgis))
        ok = os.path.join(self.pkg, "results", "x.txt")
        self.assertEqual(guard.check(ok, write=True), os.path.realpath(ok))
        guard.check(os.path.join(self.qgis, "bin", "x"))                                  # QGIS folder: read
        with self.assertRaises(PermissionError):
            guard.check(os.path.join(self.qgis, "bin", "x"), write=True)                  # ... but never written
        for bad in (os.path.join(self.tmp, "other.txt"), os.path.join(self.pkg, ".env"), os.path.join(self.pkg, "my_api_key.txt"), os.path.join(self.pkg, "k.pem"), os.path.join(self.pkg, ".git", "config")):
            with self.assertRaises(PermissionError, msg=bad):
                guard.check(bad)
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        link = os.path.join(self.pkg, "link")
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symlinks here")
        with self.assertRaises(PermissionError):
            guard.check(os.path.join(link, "f.txt"))
        with self.assertRaises(PermissionError):
            guard.check(os.path.join(self.pkg, "..", "pkg2", "f"))

    def test_secret_detector(self):
        self.assertTrue(consent.looks_like_secret("sk-ant-api03-abc"))
        self.assertTrue(consent.looks_like_secret("key AIzaSyD..."))
        self.assertFalse(consent.looks_like_secret("buffer the roads by 500 m"))


class TestQgisCtl(unittest.TestCase):
    def test_commands_for_both_platforms(self):
        self.assertEqual(qgis_ctl.kill_command("qgis-bin", "win32"), ["taskkill", "/F", "/IM", "qgis-bin.exe"])
        self.assertEqual(qgis_ctl.kill_command("qgis", "linux"), ["pkill", "-9", "-x", "qgis"])
        argv = qgis_ctl.start_command(r"C:\Program Files\QGIS 4.2.3", r"C:\pkg", "win32")
        self.assertTrue(argv[0].endswith("qgis-bin.exe"))
        self.assertIn("--code", argv)
        self.assertTrue(argv[2].endswith("smoke_watch_start.py"))
        self.assertTrue(argv[3].endswith("smoke_start.qgz"))

    def test_find_qgis_prefers_override_then_newest(self):
        exists = {r"C:\Program Files\QGIS 4.2.3\bin\qgis-bin.exe", r"C:\Program Files\QGIS 4.1.0\bin\qgis-bin.exe"}.__contains__
        g = lambda pat: [r"C:\Program Files\QGIS 4.1.0", r"C:\Program Files\QGIS 4.2.3"]  # noqa: E731
        self.assertEqual(qgis_ctl.find_qgis({}, "win32", exists, g), r"C:\Program Files\QGIS 4.2.3")
        self.assertEqual(qgis_ctl.find_qgis({"CARTOGEN_QGIS_DIR": r"C:\Program Files\QGIS 4.1.0"}, "win32", exists, g), r"C:\Program Files\QGIS 4.1.0")
        self.assertEqual(qgis_ctl.find_qgis({}, "win32", lambda p: False, g), "")

    def test_parse_running(self):
        self.assertTrue(qgis_ctl.parse_running("qgis-bin.exe   1234 Console", "qgis-bin", 0, "win32"))
        self.assertFalse(qgis_ctl.parse_running("INFO: No tasks are running which match", "qgis-bin", 0, "win32"))
        self.assertFalse(qgis_ctl.parse_running("", "qgis", 1, "linux"))

    def test_offscreen_geometry(self):
        screen = (0, 0, 1920, 1080)
        self.assertFalse(qgis_ctl.offscreen((100, 100, 500, 400), screen))
        self.assertTrue(qgis_ctl.offscreen((2500, 100, 2900, 400), screen))
        self.assertTrue(qgis_ctl.offscreen((-380, 100, 20, 400), screen))                  # 5 percent visible
        self.assertFalse(qgis_ctl.offscreen((1800, 100, 2000, 400), screen))               # 60 percent visible
        self.assertFalse(qgis_ctl.offscreen((0, 0, 0, 0), screen))
        self.assertEqual(qgis_ctl.centred((2500, 100, 2900, 500), screen), (760, 340))

    def test_classify_windows(self):
        screen = (0, 0, 1920, 1080)
        wins = [{"title": "QGIS Crash Handler", "rect": (10, 10, 300, 200), "visible": True}, {"title": "Project (Not Responding)", "rect": (0, 0, 1900, 1000), "visible": True},
                {"title": "Save As", "rect": (3000, 0, 3400, 300), "visible": True}, {"title": "Hidden", "rect": (5000, 0, 5100, 100), "visible": False}, {"title": "QGIS", "rect": (0, 0, 1920, 1040), "visible": True}]
        out = qgis_ctl.classify_windows(wins, screen)
        self.assertEqual([w["title"] for w in out["crash"]], ["QGIS Crash Handler"])
        self.assertEqual([w["title"] for w in out["hung"]], ["Project (Not Responding)"])
        self.assertEqual([w["title"] for w in out["offscreen"]], ["Save As"])

    def test_controller_restart_and_bring_onscreen_with_fakes(self):
        calls, state_ = [], {"up": True}

        def run(argv, **kw):
            calls.append(argv[0])
            if argv[0] == "pkill" and argv[-1] == "qgis":
                state_["up"] = False
            return SimpleNamespace(stdout="", returncode=0 if (argv[0] == "pgrep" and state_["up"]) else 1)
        started, moved = [], []
        wins = [{"hwnd": 7, "title": "Open", "rect": (3000, 0, 3400, 300), "visible": True}]
        ctl = qgis_ctl.QgisController("/pkg", "/q", platform="linux", run=run, popen=lambda argv, **kw: started.append(argv), windows=lambda: (wins, (0, 0, 1920, 1080)),
                                      mover=lambda h, x, y: moved.append((h, x, y)) or True, sleep=lambda s: None)
        self.assertTrue(ctl.running())
        self.assertEqual(ctl.bring_onscreen(), 1)
        self.assertEqual(moved, [(7, 760, 390)])
        ctl.restart(settle_s=0)
        self.assertFalse(ctl.running())
        self.assertEqual(len(started), 1)
        self.assertIn("pkill", calls)

    def test_profile_snapshot_keeps_the_first_copy_and_restores(self):
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, "QGIS4.ini")
            Path(ini).write_text("[a]\nx=1\n")
            snap = qgis_ctl.snapshot_profile(ini, os.path.join(d, "snap"))
            Path(ini).write_text("[a]\nx=2\n")
            self.assertEqual(qgis_ctl.snapshot_profile(ini, os.path.join(d, "snap")), snap)      # a later snapshot must not overwrite the pristine one
            self.assertTrue(qgis_ctl.restore_profile(ini, snap))
            self.assertEqual(Path(ini).read_text(), "[a]\nx=1\n")
            self.assertFalse(qgis_ctl.restore_profile(ini, snap))                                # nothing to do the second time

    def test_wait_for(self):
        t = {"now": 0.0}
        self.assertTrue(qgis_ctl.wait_for(lambda: t["now"] >= 3, 10, 1, clock=lambda: t["now"], sleep=lambda s: t.__setitem__("now", t["now"] + s)))
        t["now"] = 0.0
        self.assertFalse(qgis_ctl.wait_for(lambda: False, 5, 1, clock=lambda: t["now"], sleep=lambda s: t.__setitem__("now", t["now"] + s)))


def _make_package(tmp, cards=CARDS):
    pkg = os.path.join(tmp, "pkg")
    files = os.path.join(pkg, "3_test_files")
    os.makedirs(files)
    os.makedirs(os.path.join(pkg, "results"))
    body = {"a.gpkg": b"alpha", "b.csv": b"x,y\n1,2\n"}
    sums = []
    for name, data in body.items():
        Path(files, name).write_bytes(data)
        sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
    Path(files, "SHA256SUMS.txt").write_text("\n".join(sums) + "\n")
    Path(pkg, "cards.json").write_text(json.dumps(cards))
    return pkg


class TestContamination(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pkg = _make_package(self.tmp)

    def test_changed_file_and_leftover_evidence_are_restored(self):
        self.assertEqual(contamination.check_inputs(self.pkg), [])
        self.assertTrue(contamination.snapshot_pristine(self.pkg))
        Path(self.pkg, "3_test_files", "a.gpkg").write_bytes(b"CHANGED")
        os.makedirs(os.path.join(self.pkg, "3_test_files", "sub", "cartogen_evidence"))
        Path(self.pkg, "3_test_files", "b.csv").unlink()
        self.assertEqual(len(contamination.check_inputs(self.pkg)), 3)
        restored = contamination.restore_inputs(self.pkg)
        self.assertEqual(len(restored), 3)
        self.assertEqual(contamination.check_inputs(self.pkg), [])
        self.assertEqual(Path(self.pkg, "3_test_files", "a.gpkg").read_bytes(), b"alpha")

    def test_restart_rules(self):
        card = {"id": "X", "title": "t", "do": "send a prompt", "starts_from": "", "needs": "", "model_needed": False}
        self.assertFalse(contamination.needs_clean_restart(None, "", 0))
        self.assertTrue(contamination.needs_clean_restart(card, "FAIL", 1))
        self.assertTrue(contamination.needs_clean_restart(card, "qgis_crash", 1))
        self.assertFalse(contamination.needs_clean_restart(card, "PASS", 1))
        self.assertTrue(contamination.needs_clean_restart(card, "PASS", 4))
        self.assertTrue(contamination.needs_clean_restart({**card, "do": "open Settings and change the persona"}, "PASS", 1))
        self.assertTrue(contamination.needs_clean_restart({**card, "model_needed": True}, "PASS", 2))

    def test_remove_result_line_keeps_the_others_and_archives_the_removed(self):
        results = os.path.join(self.pkg, "results")
        for rid in ("A", "B"):
            sc.append_result(results, {"row": rid, "status": "PASS", "note": rid, "started": 1, "finished": 2, "seconds": 1, "evidence_error": ""})
        removed = contamination.remove_result_line(results, "A", "no evidence")
        self.assertEqual(removed["row"], "A")
        self.assertEqual(list(sc.load_results(results)), ["B"])
        archived = Path(results, "autopilot", "attempts.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(archived[0])["removed_line"]["row"], "A")
        self.assertIsNone(contamination.remove_result_line(results, "A", "again"))


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pkg = _make_package(self.tmp)
        self.results = os.path.join(self.pkg, "results")
        self.qgis_dir = os.path.join(self.tmp, "qgis")
        os.makedirs(self.qgis_dir)
        consent.write_grant(consent.make_grant(self.pkg, self.qgis_dir))


class TestToolBox(_Base):
    def box(self, card=None):
        return agent_tools.ToolBox(self.pkg, card or CARDS[0], consent.PathGuard(consent.load_grant(self.pkg)))

    def test_record_result_writes_a_well_formed_line_and_observations(self):
        b = self.box()
        text, err = b.call("record_result", {"status": "pass", "note": "layer shown,\nsecond line", "observations": "Opened the dock and saw the buffer layer drawn in red."})
        self.assertFalse(err, text)
        line = sc.load_results(self.results)[CARDS[0]["id"]]
        self.assertEqual((line["status"], line["evidence_error"]), ("PASS", ""))
        self.assertNotIn("\n", line["note"])
        self.assertGreater(float(line["seconds"]), -1)
        self.assertTrue(Path(self.results, "evidence", CARDS[0]["id"], "observations.txt").read_text().startswith("Opened"))
        self.assertTrue(b.call("record_result", {"status": "FAIL", "note": "x", "observations": "y"})[1])     # twice is refused

    def test_record_result_refuses_empty_pass_bad_status_and_empty_note(self):
        for args in ({"status": "PASS", "note": "ok", "observations": "ok"}, {"status": "MAYBE", "note": "x", "observations": "y" * 30}, {"status": "FAIL", "note": " ", "observations": "y" * 30}):
            _text, err = self.box().call("record_result", args)
            self.assertTrue(err, args)
        self.assertEqual(sc.load_results(self.results), {})

    def test_file_tools_obey_the_guard_and_never_write_the_results_csv(self):
        b = self.box()
        self.assertFalse(b.call("fs_write", {"path": "results/work/x.txt", "content": "hi"})[1])
        self.assertEqual(b.call("fs_read", {"path": "results/work/x.txt"})[0], "hi")
        self.assertIn("a.gpkg", b.call("fs_list", {"path": "3_test_files"})[0])
        for bad in ({"path": "results/RESULTS_GUI.csv", "content": "x"}, {"path": os.path.join(self.tmp, "outside.txt"), "content": "x"}):
            self.assertTrue(b.call("fs_write", bad)[1], bad)
        self.assertTrue(b.call("fs_read", {"path": os.path.join(self.tmp, "outside.txt")})[1])
        self.assertTrue(b.call("nope", {})[1])

    def test_work_copy_is_fresh_every_time(self):
        b = self.box()
        dst = b.call("make_work_copy", {})[0]
        Path(dst, "junk.txt").write_text("left by an earlier attempt")
        b.call("make_work_copy", {})
        self.assertFalse(Path(dst, "junk.txt").exists())
        self.assertTrue(Path(dst, "a.gpkg").is_file())

    def test_read_card_has_the_real_package_path(self):
        self.assertNotIn("<PACKAGE>", self.box().call("read_card", {})[0])

    def test_wait_for_evidence_ignores_an_older_attempts_line(self):
        smoke_log = Path(self.results, "watcher.log")
        smoke_log.write_text("t watcher: evidence taken for R1 (PASS)\n")
        since = agent_tools.log_size(self.results)
        self.assertFalse(agent_tools.wait_for_evidence(self.results, "R1", 0.05, since, sleep=lambda s: None))
        with open(smoke_log, "a") as fh:
            fh.write("t watcher: evidence taken for R1 (PASS)\n")
        self.assertTrue(agent_tools.wait_for_evidence(self.results, "R1", 0.05, since, sleep=lambda s: None))

    def test_tool_help_covers_every_tool_method(self):
        self.assertEqual(set(agent_tools.TOOL_HELP), set(agent_tools.tool_names()))
        self.assertIn("record_result", agent_tools.tool_names())

    def test_a_key_like_text_is_never_written(self):
        text, err = self.box().call("fs_write", {"path": "results/note.txt", "content": "key sk-ant-api03-abcdef"})
        self.assertTrue(err)
        self.assertIn("secret", text)


# ---- the CLI driver against a fake process (no real CLI is run)
class FakeProc:
    """A stand-in for subprocess.Popen: writes `lines` to the sink as the fake clock passes, exits after `exit_after` seconds with `code` (None = never)."""

    def __init__(self, clock, sink, plan, exit_after=None, code=0, on_poll=None):
        self.clock, self.plan, self.exit_after, self.code, self.on_poll = clock, list(plan), exit_after, code, on_poll
        self.path = sink.name                                  # the driver closes its handle after Popen; a real child keeps its own, so this one appends to the same file
        self.t0, self.pid, self.killed = clock(), 4242, False

    def poll(self):
        now = self.clock() - self.t0
        while self.plan and self.plan[0][0] <= now:
            with open(self.path, "ab") as fh:
                fh.write(self.plan.pop(0)[1].encode())
        if self.on_poll:
            self.on_poll(now)
        if self.killed:
            return -9
        if self.exit_after is not None and now >= self.exit_after:
            return self.code
        return None

    def kill(self):
        self.killed = True


class TestCliDriver(_Base):
    def setUp(self):
        super().setUp()
        self.t = {"now": 1000.0}
        self.clock = lambda: self.t["now"]
        self.killed = []

    def sleep(self, s):
        self.t["now"] += s

    def box(self, card=None):
        return agent_tools.ToolBox(self.pkg, card or CARDS[0], consent.PathGuard(consent.load_grant(self.pkg)), clock=time.time)

    def driver(self, make, which="codex", **kw):
        seen = {}

        def popen(argv, stdout=None, **k):
            seen["argv"], seen["env"], seen["cwd"] = argv, k["env"], k["cwd"]
            proc = make(stdout)
            seen["proc"] = proc
            return proc
        d = drivers.CliDriver(which, popen=popen, clock=self.clock, sleep=self.sleep, kill=lambda p: (self.killed.append(p), p.kill()), **kw)
        return d, seen

    def run_it(self, make, budget=None, monitor=None, box=None, **kw):
        d, seen = self.driver(make, **kw)
        res = d.run_row(CARDS[0], box or self.box(), "PROMPT", budget or drivers.Budget(), monitor=monitor)
        return res, seen

    def test_argv_is_one_prompt_before_which_extra_flags_go_and_the_env_names_the_row(self):
        res, seen = self.run_it(lambda sink: FakeProc(self.clock, sink, [], exit_after=3, code=0), extra_args=["-m", "small-model"])
        self.assertEqual(seen["argv"][:2], ["codex", "exec"])
        self.assertEqual(seen["argv"][-1], "PROMPT")
        self.assertLess(seen["argv"].index("-m"), len(seen["argv"]) - 1)
        self.assertIn(self.pkg, seen["argv"])
        self.assertEqual(sum("PROMPT" in a for a in seen["argv"]), 1)
        self.assertEqual(seen["env"]["AUTOPILOT_ROW"], CARDS[0]["id"])
        self.assertEqual(seen["cwd"], self.pkg)
        self.assertEqual(drivers.CliDriver("gemini").argv("P", "/pkg"), ["gemini", "--yolo", "--prompt", "P"])
        self.assertEqual(res.kind, failures.NO_RESULT)              # it exited without a result line

    def test_a_usage_limit_in_the_live_output_stops_the_cli_at_once(self):
        res, seen = self.run_it(lambda sink: FakeProc(self.clock, sink, [(5, "working\n"), (20, "ERROR: You've hit your usage limit. Try again at 3:45 PM.\n")]))
        self.assertEqual(res.kind, failures.USAGE_LIMIT)
        self.assertTrue(seen["proc"].killed)
        self.assertLess(self.t["now"] - 1000, 60)                     # stopped within seconds, not after the retry loop the CLI would run
        self.assertEqual(failures.parse_wait_seconds(res.detail, 14 * 60), 105 * 60)

    def test_gemini_quota_wording_is_a_usage_limit_too(self):
        res, _ = self.run_it(lambda sink: FakeProc(self.clock, sink, [(5, "You have exhausted your capacity on this model. Your quota will reset after 3h12m.\n")]), which="gemini")
        self.assertEqual(res.kind, failures.USAGE_LIMIT)
        self.assertEqual(failures.parse_wait_seconds(res.detail), 3 * 3600 + 12 * 60)

    def test_the_cli_is_stopped_shortly_after_the_result_line_appears(self):
        box = self.box()

        def record(now):
            if now >= 30 and not box.recorded:
                box.call("record_result", {"status": "SKIP", "note": "n", "observations": "blocked on purpose"})
        res, seen = self.run_it(lambda sink: FakeProc(self.clock, sink, [(10, "step\n")], on_poll=record), box=box)
        self.assertTrue(res.ok)
        self.assertTrue(seen["proc"].killed)                           # it was still talking: it is stopped after the grace period
        self.assertLess(self.t["now"] - 1000, 30 + drivers.Budget().grace_seconds + 10)

    def test_a_silent_cli_is_agent_stuck_and_a_long_one_is_a_timeout(self):
        res, seen = self.run_it(lambda sink: FakeProc(self.clock, sink, [(1, "hello\n")]), budget=drivers.Budget(max_seconds=5000, idle_seconds=60))
        self.assertEqual(res.kind, failures.AGENT_STUCK)
        self.assertTrue(seen["proc"].killed)
        self.t["now"] = 1000.0
        chatty = [(i, f"line {i}\n") for i in range(1, 400, 5)]
        res, _ = self.run_it(lambda sink: FakeProc(self.clock, sink, chatty), budget=drivers.Budget(max_seconds=120, idle_seconds=60))
        self.assertEqual(res.kind, failures.TIMEOUT)

    def test_a_qgis_crash_kills_the_cli_and_the_note_is_the_reason(self):
        calls = []

        def monitor():
            calls.append(1)
            return (failures.QGIS_CRASH, "crash window: QGIS has crashed") if len(calls) > 1 else ("", "")
        res, seen = self.run_it(lambda sink: FakeProc(self.clock, sink, [(1, "x\n"), (5, "y\n"), (9, "z\n"), (13, "w\n"), (17, "v\n"), (21, "u\n")]), monitor=monitor)
        self.assertEqual(res.kind, failures.QGIS_CRASH)
        self.assertIn("QGIS has crashed", res.detail)
        self.assertTrue(seen["proc"].killed)

    def test_missing_cli_is_an_auth_kind_and_other_start_errors_are_unknown(self):
        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])
        res = drivers.CliDriver("gemini", popen=missing).run_row(CARDS[0], self.box(), "P", drivers.Budget())
        self.assertEqual(res.kind, failures.AUTH)

        def broken(argv, **kw):
            raise PermissionError("denied")
        self.assertEqual(drivers.CliDriver("gemini", popen=broken).run_row(CARDS[0], self.box(), "P", drivers.Budget()).kind, failures.UNKNOWN)

    def test_a_cli_that_exits_with_an_auth_error_is_classified_from_its_output(self):
        res, _ = self.run_it(lambda sink: FakeProc(self.clock, sink, [(1, "Error: not logged in. Please sign in with codex login.\n")], exit_after=2, code=1))
        self.assertEqual(res.kind, failures.AUTH)

    def test_codex_json_usage_is_summed(self):
        text = '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":7}}\nnot json\n{"type":"turn.completed","usage":{"input_tokens":50,"output_tokens":3}}\n'
        self.assertEqual(drivers.parse_usage(text), {"input": 150, "output": 10})
        self.assertEqual(drivers.parse_usage(""), {"input": 0, "output": 0})

    def test_kill_tree_uses_taskkill_on_windows_and_kill_elsewhere(self):
        ran = []
        drivers.kill_tree(SimpleNamespace(pid=7, kill=lambda: ran.append("kill")), platform="win32", run=lambda argv, **k: ran.append(argv))
        self.assertEqual(ran[0][:3], ["taskkill", "/F", "/T"])
        drivers.kill_tree(SimpleNamespace(pid=7, kill=lambda: ran.append("kill")), platform="linux", run=lambda argv, **k: ran.append(argv))
        self.assertEqual(ran[-1], "kill")


# ---- the whole runner against a fake package
class FakeQgis:
    """Stands in for QgisController and for the watcher inside QGIS: start() writes 'watcher running' to watcher.log."""

    def __init__(self, results):
        self.results, self.up, self.starts, self.stops, self.found = results, False, 0, 0, {"crash": [], "hung": [], "offscreen": []}
        self.moved = 0

    def running(self):
        return self.up

    def start(self):
        self.up = True
        self.starts += 1
        smoke_log = Path(self.results, "watcher.log")
        with open(smoke_log, "a") as fh:
            fh.write("t watcher running (fake)\n")

    def stop(self):
        self.up = False
        self.stops += 1
        return True

    def restart(self):
        self.stop()
        self.start()

    def inspect(self):
        return self.found

    def bring_onscreen(self):
        self.moved += 1
        return 1


def watcher_evidence(results, row, status="PASS", model=False):
    """What the real watcher would leave for a row (window picture, layers.json, the log line)."""
    folder = Path(results, "evidence", row)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "layers.json").write_text("[]")
    Path(results, "screens").mkdir(exist_ok=True)
    Path(results, "screens", f"{row}.png").write_bytes(b"\x89PNG" + b"0" * 20)
    if model:
        out = Path(results, "outputs", row, "cartogen_evidence", "t1")
        out.mkdir(parents=True, exist_ok=True)
        (out / "steps.jsonl").write_text('{"tool": "buffer"}\n')
    with open(Path(results, "watcher.log"), "a") as fh:
        fh.write(f"t watcher: evidence taken for {row} ({status})\n")


def good_script(results, status="PASS", evidence=True):
    def script(card, box):
        text, err = box.call("record_result", {"status": status, "note": "fine", "observations": "I saw it on the screen and it matched the card."})
        assert not err, text
        if evidence:
            watcher_evidence(results, card["id"], status, model=card["model_needed"])
        return drivers.DriverResult(steps=3)
    return script


def _in_turn(seq):
    def script(card, box):
        return seq.pop(0)(card, box)
    return script


def failing(kind, detail="x"):
    return lambda card, box: drivers.DriverResult(kind=kind, detail=detail)


class TestRunner(_Base):
    def make(self, providers, **cfg):
        self.qgis = FakeQgis(self.results)
        c = runner.Config(self.pkg, qgis_dir=self.qgis_dir, evidence_timeout_s=0.05, watcher_timeout_s=0.5, setup_requests=False, only_rows=tuple(cfg.pop("only", ())), **{"harness_steps": False, "verdict_mode": False, **cfg})
        self.clock = {"t": time.time()}

        def sleep(s):
            self.clock["t"] += s
            self.slept.append(s)
        self.slept = []
        r = runner.Runner(c, providers, self.qgis, sleep=sleep, clock=lambda: self.clock["t"], log=lambda t: None)
        r.ini = ""                                       # no real QGIS profile here
        return r

    def ids(self, n):
        return [c["id"] for c in CARDS if c["can_run"]][:n]

    def test_happy_path_runs_every_row_and_writes_the_autopilot_report(self):
        r = self.make([drivers.ScriptedDriver(good_script(self.results), "p1")], only=self.ids(2))
        code = r.run()
        rows = sc.load_results(self.results)
        for rid in self.ids(2):
            self.assertEqual(rows[rid]["status"], "PASS")
        self.assertIn(code, (runner.EXIT_OK, runner.EXIT_UNTRUSTED))
        text = Path(self.results, "REPORT.md").read_text()
        self.assertIn("## Autopilot", text)
        self.assertIn(self.ids(1)[0], text)
        self.assertEqual(r.state.row(self.ids(1)[0])["status"], "done")
        self.assertTrue(Path(self.results, "autopilot", "transcripts").is_dir())
        # human rows were written as SKIP before anything ran, by prepare_run
        human = [c["id"] for c in CARDS if not c["can_run"]]
        self.assertEqual(rows[human[0]]["status"], "SKIP")

    def test_no_grant_stops_with_owner_exit_code(self):
        os.remove(consent.consent_path(self.pkg))
        r = self.make([drivers.ScriptedDriver(good_script(self.results))])
        self.assertEqual(r.run(), runner.EXIT_OWNER)

    def test_usage_limit_fails_over_to_the_next_provider_and_holds_the_first_out(self):
        first, second = self.ids(2)
        calls = []

        def p1(card, box):
            calls.append(("p1", card["id"]))
            return drivers.DriverResult(kind=failures.USAGE_LIMIT, detail="You've hit your usage limit. Try again in 2h")

        def p2(card, box):
            calls.append(("p2", card["id"]))
            return good_script(self.results)(card, box)
        r = self.make([drivers.ScriptedDriver(p1, "p1"), drivers.ScriptedDriver(p2, "p2")], only=(first, second))
        r.run()
        self.assertEqual(calls, [("p1", first), ("p2", first), ("p2", second)])           # p1 is not asked again while its quota is out
        self.assertGreater(r.state.provider("p1")["disabled_until"], self.clock["t"] + 7000)
        self.assertEqual(r.state.row(first)["history"][0]["kind"], "usage_limit")

    def test_every_provider_out_beyond_max_wait_parks_then_resumes(self):
        first = self.ids(1)[0]
        r = self.make([drivers.ScriptedDriver(failing(failures.USAGE_LIMIT, "usage limit. try again in 5h"), "p1")], only=(first,), max_wait_s=3600)
        self.assertEqual(r.run(), runner.EXIT_PARKED)
        self.assertIn("Run parked", Path(self.results, "autopilot", "PARKED.txt").read_text())
        # the quota resets (time passes) and a new process resumes at the same row
        self.clock["t"] += 6 * 3600
        r2 = self.make([drivers.ScriptedDriver(good_script(self.results), "p1")], only=(first,))
        r2.clock = lambda: self.clock["t"] + 6 * 3600 + 1
        r2.state.clock = r2.clock
        r2.run()
        self.assertEqual(sc.load_results(self.results)[first]["status"], "PASS")

    def test_short_quota_wait_is_slept_in_process(self):
        first = self.ids(1)[0]
        seq = [failing(failures.USAGE_LIMIT, "usage limit, try again in 10 minutes"), good_script(self.results)]
        r = self.make([drivers.ScriptedDriver(_in_turn(seq), "only")], only=(first,))
        r.run()
        self.assertEqual(sc.load_results(self.results)[first]["status"], "PASS")
        self.assertTrue(any(s >= 600 for s in self.slept), self.slept)

    def test_auth_failure_on_one_provider_moves_on_and_on_the_last_stops_the_run(self):
        first = self.ids(1)[0]
        r = self.make([drivers.ScriptedDriver(failing(failures.AUTH, "invalid x-api-key"), "bad"), drivers.ScriptedDriver(good_script(self.results), "good")], only=(first,))
        r.run()
        self.assertEqual(sc.load_results(self.results)[first]["status"], "PASS")
        os.remove(os.path.join(self.results, "RESULTS_GUI.csv"))
        os.remove(os.path.join(self.results, "autopilot", "state.json"))
        r = self.make([drivers.ScriptedDriver(failing(failures.AUTH, "invalid x-api-key"), "bad")], only=(first,))
        self.assertEqual(r.run(), runner.EXIT_OWNER)

    def test_qgis_crash_restarts_cleanly_and_the_row_is_run_again(self):
        first = self.ids(1)[0]
        seq = [failing(failures.QGIS_CRASH, "QGIS is no longer running"), good_script(self.results)]
        r = self.make([drivers.ScriptedDriver(_in_turn(seq), "p")], only=(first,))
        r.run()
        self.assertEqual(sc.load_results(self.results)[first]["status"], "PASS")
        self.assertGreaterEqual(self.qgis.starts, 2)                               # the initial start plus the recovery
        self.assertEqual([h["outcome"] for h in r.state.row(first)["history"]], ["failed", "recorded"])

    def test_a_row_that_keeps_crashing_is_skipped_with_the_reason_not_looped(self):
        first, second = self.ids(2)

        def script(card, box):
            return failing(failures.QGIS_CRASH, "gone")(card, box) if card["id"] == first else good_script(self.results)(card, box)
        r = self.make([drivers.ScriptedDriver(script, "p")], only=(first, second))
        r.run()
        rows = sc.load_results(self.results)
        self.assertEqual(rows[first]["status"], "SKIP")
        self.assertIn("qgis_crash", rows[first]["note"])
        self.assertEqual(rows[second]["status"], "PASS")                            # the run went on
        self.assertLessEqual(r.state.attempts(first), 3)

    def test_missing_evidence_triggers_one_clean_retry_and_is_never_upgraded(self):
        first = self.ids(1)[0]
        r = self.make([drivers.ScriptedDriver(good_script(self.results, evidence=False), "p")], only=(first,))
        r.run()
        self.assertEqual(r.state.attempts(first), 2)                               # one retry, not a loop
        self.assertTrue(Path(self.results, "autopilot", "attempts.jsonl").is_file())     # the first line was archived before the retry
        text = Path(self.results, "REPORT.md").read_text()
        self.assertIn("UNSUPPORTED", text)                                         # still a claim without evidence: the report says so
        self.assertEqual(r.state.row(first)["history"][0]["kind"], "no_evidence")

    def test_evidence_that_arrives_on_the_retry_makes_the_row_verified(self):
        first = self.ids(1)[0]
        seq = [good_script(self.results, evidence=False), good_script(self.results)]
        r = self.make([drivers.ScriptedDriver(_in_turn(seq), "p")], only=(first,))
        r.run()
        card = next(c for c in CARDS if c["id"] == first)
        trust, _ = r.judge(card, first)
        self.assertEqual(trust, "VERIFIED")

    def test_agent_that_never_records_is_retried_once_then_skipped(self):
        first = self.ids(1)[0]
        r = self.make([drivers.ScriptedDriver(failing(failures.NO_RESULT, "stopped"), "p")], only=(first,))
        r.run()
        self.assertEqual(sc.load_results(self.results)[first]["status"], "SKIP")
        self.assertLessEqual(r.state.attempts(first), 3)

    def test_contaminated_inputs_are_restored_before_the_next_row(self):
        first, second = self.ids(2)

        def script(card, box):
            if card["id"] == first:
                Path(self.pkg, "3_test_files", "a.gpkg").write_bytes(b"row one wrote into the original")
            return good_script(self.results)(card, box)
        r = self.make([drivers.ScriptedDriver(script, "p")], only=(first, second))
        r.run()
        self.assertEqual(Path(self.pkg, "3_test_files", "a.gpkg").read_bytes(), b"alpha")
        self.assertTrue(any("test files restored" in e["text"] for e in r.state.data["events"]))

    def test_resume_does_not_redo_finished_rows(self):
        first, second = self.ids(2)
        r = self.make([drivers.ScriptedDriver(good_script(self.results), "p")], only=(first,))
        r.run()
        seen = []

        def script(card, box):
            seen.append(card["id"])
            return good_script(self.results)(card, box)
        r2 = self.make([drivers.ScriptedDriver(script, "p")], only=(first, second))
        r2.run()
        self.assertEqual(seen, [second])

    def test_a_non_passing_row_forces_a_clean_restart_before_the_next(self):
        first, second = self.ids(2)
        r = self.make([drivers.ScriptedDriver(lambda c, b: good_script(self.results, status="FAIL" if c["id"] == first else "PASS")(c, b), "p")], only=(first, second))
        r.run()
        self.assertGreaterEqual(self.qgis.stops, 2)


class TestMonitor(unittest.TestCase):
    def test_hung_waits_then_fails_and_offscreen_is_moved(self):
        t = {"now": 0.0}
        q = FakeQgis(tempfile.gettempdir())
        q.up = True
        m = runner.Monitor(q, 100, clock=lambda: t["now"])
        q.found = {"crash": [], "hung": [{"title": "x (Not Responding)"}], "offscreen": []}
        kind, note = m()
        self.assertEqual(kind, "")
        self.assertIn("Not Responding", note)
        t["now"] = 150
        self.assertEqual(m()[0], failures.QGIS_HUNG)
        q.found = {"crash": [], "hung": [], "offscreen": [{"title": "Save"}]}
        kind, note = m()
        self.assertEqual((kind, q.moved), ("", 1))
        self.assertIn("moved", note)
        q.found = {"crash": [{"title": "Crash Handler"}], "hung": [], "offscreen": []}
        self.assertEqual(m()[0], failures.QGIS_CRASH)
        q.up = False
        self.assertEqual(m()[0], failures.QGIS_CRASH)


class TestState(unittest.TestCase):
    def test_persistence_corrupt_file_and_breaker(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            clock = {"t": 100.0}
            s = state.RunState(p, clock=lambda: clock["t"])
            s.start_attempt("R", "a")
            s.end_attempt("R", "failed", "qgis_crash", "x")
            s.provider_down("a", 60, "outage")
            self.assertEqual(s.available(["a", "b"]), ["b"])
            clock["t"] = 200.0
            self.assertEqual(s.available(["a", "b"]), ["a", "b"])
            s2 = state.RunState(p, clock=lambda: clock["t"])
            self.assertEqual(s2.attempts("R"), 1)
            Path(p).write_text("{broken")
            s3 = state.RunState(p)
            self.assertEqual(s3.attempts("R"), 0)
            self.assertTrue(os.path.isfile(p + ".unreadable"))

    def test_provider_failures_do_not_exhaust_a_row(self):
        with tempfile.TemporaryDirectory() as d:
            s = state.RunState(os.path.join(d, "s.json"))
            for _ in range(5):
                s.start_attempt("R", "a")
                s.end_attempt("R", "failed", "usage_limit")
            self.assertFalse(s.row_exhausted("R"))
            for _ in range(3):
                s.start_attempt("R", "a")
                s.end_attempt("R", "failed", "agent_stuck")
            self.assertTrue(s.row_exhausted("R"))


class TestPromptAndReport(unittest.TestCase):
    def test_prompt_carries_the_playbook_limits_and_rules(self):
        p = prompt.system_prompt("/pkg", tool_cmd="python run_autopilot.py tool", card_text="CARD-BODY-123")
        for needle in ("authorised", "record_result", "make_work_copy", "MAY NOT DO", "API keys", "qgis tool", "Not Responding", "a wrong PASS is worse than a SKIP", "run_autopilot.py tool", "CARD-BODY-123"):
            self.assertIn(needle, p)
        for name in agent_tools.tool_names():                       # every harness tool is described to the CLI
            self.assertIn(name, p)
        self.assertNotIn("computer tool", p)                        # the CLI brings its own screen skill

    def test_report_section_counts_failures(self):
        with tempfile.TemporaryDirectory() as d:
            s = state.RunState(os.path.join(d, "s.json"))
            s.start_attempt(CARDS[0]["id"], "p")
            s.end_attempt(CARDS[0]["id"], "failed", "qgis_crash")
            text = report.section(d, s, CARDS)
            self.assertIn("qgis_crash 1", text)
            self.assertIn("CI", text)


class TestEntryPoint(_Base):
    def test_grant_needs_yes_and_selftest_names_what_is_missing(self):
        import io
        from contextlib import redirect_stdout

        import run_autopilot as ra
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(ra.main(["--package", self.pkg, "--qgis", self.qgis_dir, "grant"]), 2)
        os.remove(consent.consent_path(self.pkg))
        with redirect_stdout(buf):
            self.assertEqual(ra.main(["--package", self.pkg, "--qgis", self.qgis_dir, "grant", "--yes"]), 0)
            ra.main(["--package", self.pkg, "--qgis", self.qgis_dir, "selftest"])
        self.assertTrue(Path(consent.consent_path(self.pkg)).is_file())
        self.assertIn("codex CLI on PATH", buf.getvalue())
        self.assertNotIn("ANTHROPIC", buf.getvalue())             # CLI only: no API key is asked for

    @unittest.skipIf(sys.platform.startswith("win"), "uses a shell stub")
    def test_selftest_checks_the_flags_each_cli_advertises(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        import run_autopilot as ra
        bindir = Path(self.tmp, "bin")
        bindir.mkdir()
        for name, text in (("codex", "Usage: codex exec --sandbox MODE --json"), ("gemini", "Usage: gemini --prompt P")):        # gemini lacks --yolo on purpose
            stub = bindir / name
            stub.write_text(f"#!/bin/sh\necho '{text}'\n")
            stub.chmod(0o755)
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": str(bindir) + os.pathsep + os.environ.get("PATH", "")}), redirect_stdout(buf):
            ra.main(["--package", self.pkg, "--qgis", self.qgis_dir, "selftest"])
        out = buf.getvalue()
        self.assertRegex(out, r"ok\s+codex CLI has the flags")
        self.assertRegex(out, r"MISSING\s+gemini CLI has the flags")
        self.assertIn("ready testers, in failover order: codex", out)

    def test_build_providers_defaults_to_the_two_clis_and_passes_extra_flags(self):
        from unittest import mock

        import run_autopilot as ra
        with mock.patch.object(drivers, "find_cli", lambda n, override="": ("/x/" + n, (1, 0, 0), [])):
            chain = ra.build_providers(SimpleNamespace(providers="codex,gemini,haiku", codex_args="-m small -c effort=low", gemini_args=""))
        self.assertEqual([d.name for d in chain], ["cli:codex", "cli:gemini"])        # an old 'haiku' entry is refused, not honoured
        self.assertEqual(chain[0].template[-5:-1], ["-m", "small", "-c", "effort=low"])
        self.assertEqual(chain[0].template[-1], "{prompt}")

    def test_the_chosen_cli_path_replaces_the_program_name_in_the_command(self):
        d = drivers.CliDriver("codex", path="C:/npm/codex.cmd")
        self.assertEqual(d.argv("P", "/pkg")[0], "C:/npm/codex.cmd")
        self.assertEqual(d.argv("P", "/pkg")[-1], "P")

    def test_tool_subcommand_records_for_the_current_row(self):
        import io
        from contextlib import redirect_stdout

        import run_autopilot as ra
        Path(self.results, "autopilot").mkdir(exist_ok=True)
        Path(self.results, "autopilot", "current_row.json").write_text(json.dumps({"row": CARDS[0]["id"], "started": time.time() - 5, "attempt": 1}))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ra.main(["--package", self.pkg, "tool", "record_result", "--json", json.dumps({"status": "SKIP", "note": "blocked", "observations": "the app blocked typing"})])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertEqual(sc.load_results(self.results)[CARDS[0]["id"]]["status"], "SKIP")


class TestInThePackage(unittest.TestCase):
    """The built computer-use package carries the autopilot and it starts from the unzipped layout (imports resolve there, not only in the repo)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        plugin = Path(cls.tmp.name) / f"cartogen_ai_v{full.v2.version()}.zip"
        with zipfile.ZipFile(plugin, "w") as z:
            z.writestr("stub.txt", "stand-in")
        path, _n, _k = bcu.build(plugin, cls.tmp.name)
        with zipfile.ZipFile(path) as z:
            z.extractall(cls.tmp.name)
            cls.top = Path(cls.tmp.name) / z.namelist()[0].split("/")[0]

    def test_files_and_bats_are_shipped(self):
        for need in ("tools/run_autopilot.py", "tools/autopilot/runner.py", "tools/autopilot/failures.py", "docs/autopilot_playbook.json", "AUTOPILOT_PLAYBOOK.md", "AUTOPILOT.bat"):
            self.assertTrue((self.top / need).is_file(), need)
        self.assertFalse((self.top / "AUTOPILOT_SETUP.bat").exists())          # CLI only: nothing to pip install
        self.assertFalse((self.top / "tools" / "autopilot" / "desktop.py").exists())
        bat = (self.top / "AUTOPILOT.bat").read_text()
        self.assertNotIn("venv", bat)
        self.assertIn("%*", bat)

    def test_the_unzipped_autopilot_runs_selftest_and_reports_what_is_missing(self):
        import subprocess
        env = dict(os.environ)
        p = subprocess.run([sys.executable, "-I", str(self.top / "tools" / "run_autopilot.py"), "--package", str(self.top), "selftest"], capture_output=True, text=True, env=env, timeout=60, check=False)
        self.assertIn("grant for this folder", p.stdout)
        self.assertIn("tester CLI ready", p.stdout)
        self.assertNotEqual(p.returncode, 0)                      # no grant and no QGIS in this sandbox, said plainly


if __name__ == "__main__":
    unittest.main()


class TestVerdictProtocolAndHarnessSteps(_Base):
    """PC trial 3 (2026-12-17): every harness tool call the agent made opened a PowerShell window, and it wrote a chat summary instead of recording. The agent now runs no tools and
    ends with a RESULT line; the harness records it and runs script rows itself."""

    def test_parse_verdict_reads_the_last_result_line_of_a_json_stream_and_of_plain_text(self):
        line = 'RESULT {"status": "PASS", "note": "ok", "observations": "I opened Settings and saw the groups"}'
        stream = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Done.\n" + line}}) + "\n" + json.dumps({"type": "turn.completed"})
        self.assertEqual(drivers.parse_verdict(stream)[0], "PASS")
        self.assertEqual(drivers.parse_verdict("noise\n" + line + "\n")[1], "ok")
        self.assertIsNone(drivers.parse_verdict('RESULT {"status": "PASS", "note": "one line", "observations": "x"}'))          # the prompt's own example, echoed back
        self.assertIsNone(drivers.parse_verdict("no verdict here"))

    def test_the_driver_records_the_agents_result_line_itself(self):
        clock = [1000.0]
        line = 'RESULT {"status": "PASS", "note": "all steps behaved", "observations": "opened Settings, saw the headings, closed them"}\n'

        class Proc:
            pid = 1

            def __init__(self, sink):
                sink.write(line.encode())
                sink.flush()

            def poll(self):
                return 0

            def kill(self):
                pass
        box = agent_tools.ToolBox(self.pkg, CARDS[0], consent.PathGuard(consent.load_grant(self.pkg)), clock=time.time)
        box.verdict_mode = True
        d = drivers.CliDriver("codex", popen=lambda argv, stdout=None, **k: Proc(stdout), clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        res = d.run_row(CARDS[0], box, "P", drivers.Budget())
        self.assertTrue(res.ok, res.detail)
        self.assertEqual(sc.load_results(self.results)[CARDS[0]["id"]]["status"], "PASS")

    def test_images_go_before_a_double_dash_and_the_prompt_stays_last(self):
        argv = drivers.CliDriver("codex").argv("PROMPT", "/pkg", ["/a.png", "/b.png"])
        self.assertEqual(argv[-2:], ["--", "PROMPT"])
        self.assertEqual(argv[argv.index("--image") + 1], "/a.png")
        self.assertEqual(drivers.CliDriver("codex").argv("PROMPT", "/pkg")[-1], "PROMPT")

    def test_the_verdict_prompt_gives_the_agent_no_tools_and_asks_for_one_result_line(self):
        text = prompt.verdict_prompt("C:/pkg", card_text="the card", harness_notes="the harness ran X")
        self.assertIn("Do NOT run any shell command", text)
        self.assertIn("RESULT {", text)
        self.assertIn("the harness ran X", text)
        self.assertNotIn("--set", text)

    def test_script_rows_are_found_and_run_by_the_harness(self):
        card = next(c for c in _ALL_CARDS if c["id"] == "A1-layout-script")
        self.assertTrue(steps.script_path(card, "C:\\pkg").endswith("layout_check_script.py"))
        self.assertEqual(steps.script_path(CARDS[0] if "exec(open" not in CARDS[0]["do"] else {"do": ""}, "C:\\pkg"), "")
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            out = os.path.join(self.pkg, "results", "outputs", card["id"])
            with open(os.path.join(out, "layout_check.json"), "w", encoding="utf-8") as fh:
                json.dump({"passed": 9, "failed": [], "checks": []}, fh)
            open(os.path.join(out, "page1.png"), "wb").close()
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        pre = steps.pre_steps(card, self.pkg, self.qgis_dir, run=fake_run, platform="win32")
        self.assertIsNone(pre["verdict"])
        self.assertEqual(len(pre["images"]), 1)
        self.assertIn("9 checks passed", pre["notes"])
        self.assertTrue(calls[0][0].endswith("python-qgis.bat"))
        self.assertIn("Do not run it again", pre["notes"])

    def test_a_failed_check_is_recorded_by_the_harness_without_the_agent(self):
        card = next(c for c in _ALL_CARDS if c["id"] == "A1-layout-script")

        def fake_run(cmd, **kw):
            out = os.path.join(self.pkg, "results", "outputs", card["id"])
            with open(os.path.join(out, "layout_check.json"), "w", encoding="utf-8") as fh:
                json.dump({"passed": 7, "failed": ["L4", "L7"], "checks": []}, fh)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        pre = steps.pre_steps(card, self.pkg, self.qgis_dir, run=fake_run, platform="win32")
        self.assertEqual(pre["verdict"][0], "FAIL")
        self.assertIn("L4", pre["verdict"][1])

    def test_a_script_that_wrote_nothing_is_a_fail_not_a_hang(self):
        card = next(c for c in _ALL_CARDS if c["id"] == "A1-layout-script")
        pre = steps.pre_steps(card, self.pkg, self.qgis_dir, run=lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="boom", stderr=""), platform="win32")
        self.assertEqual(pre["verdict"][0], "FAIL")

    def test_the_launcher_keeps_the_application_referenced_and_exits_it(self):
        src = steps.launcher_source("S.py", "OUT", "PLUGIN")
        compile(src, "launcher", "exec")
        self.assertIn("app = QgsApplication(", src)
        self.assertIn("app.exitQgis()", src)

    def test_the_runner_uses_the_verdict_protocol_by_default(self):
        self.assertTrue(runner.Config("x").verdict_mode)
        self.assertTrue(runner.Config("x").harness_steps)


class TestTrial2Fixes(unittest.TestCase):
    """PC trial 2 (2026-12-17): Codex 0.178.0 rejected approval requests, wandered into package scripts, and a maximised QGIS on a 1280x720 screen counted as off-screen."""

    def test_codex_runs_with_approvals_off(self):
        self.assertIn('approval_policy="never"', drivers.CliDriver.TEMPLATES["codex"])

    def test_a_window_bigger_than_the_screen_is_not_offscreen(self):
        screen = (0, 0, 1280, 720)
        self.assertFalse(qgis_ctl.offscreen((-8, -8, 1288, 728), screen))
        self.assertFalse(qgis_ctl.offscreen((0, 0, 1600, 900), screen))             # 64 percent of its own area, but it fills the screen
        self.assertTrue(qgis_ctl.offscreen((1400, 100, 1800, 400), screen))
        self.assertTrue(qgis_ctl.offscreen((-380, 100, 20, 400), screen))

    def test_prompt_keeps_the_tester_on_the_card(self):
        text = prompt.system_prompt("C:/pkg", entries=prompt.load_playbook(), tool_cmd="python run", card_text="card")
        self.assertIn("STAY ON THE CARD", text)
        self.assertIn("do not run python", text)


class TestPowerShellQuotingAndCodexChoice(unittest.TestCase):
    """PC run 2026-12-17: PowerShell 5.1 dropped the inner quotes of --json, the selftest looked for codex's `exec` flags in `codex --help`, and an older bundled codex shadowed the newer one."""

    def test_set_pairs_need_no_json_quoting(self):
        import run_autopilot as ra
        args = ra.tool_arguments("{}", ["status=PASS", "note=a note, with: punctuation", "observations=saw the layer", "append=false"])
        self.assertEqual(args, {"status": "PASS", "note": "a note, with: punctuation", "observations": "saw the layer", "append": False})

    def test_json_from_a_file_and_from_stdin_and_the_old_inline_form_all_work(self):
        import io

        import run_autopilot as ra
        f = Path(tempfile.mkdtemp(), "a.json")
        f.write_text("\ufeff" + json.dumps({"status": "FAIL", "note": "n"}), encoding="utf-8")          # a BOM, as Windows PowerShell's Out-File writes
        self.assertEqual(ra.tool_arguments("{}", [], str(f)), {"status": "FAIL", "note": "n"})
        self.assertEqual(ra.tool_arguments("-", [], "", io.StringIO('{"status": "SKIP"}')), {"status": "SKIP"})
        self.assertEqual(ra.tool_arguments('{"status": "PASS"}'), {"status": "PASS"})
        self.assertEqual(ra.tool_arguments('{"status": "PASS"}', ["status=FAIL"]), {"status": "FAIL"})         # --set wins

    def test_quotes_lost_by_powershell_give_a_message_that_names_the_fix(self):
        import run_autopilot as ra
        with self.assertRaises(ValueError) as cm:
            ra.tool_arguments("{status:PASS,note:x}")
        self.assertIn("--set", str(cm.exception))
        with self.assertRaises(ValueError):
            ra.tool_arguments("{}", ["no equals sign"])

    def test_the_prompt_tells_the_cli_to_use_set_not_inline_json(self):
        text = prompt.system_prompt("/pkg", entries={}, tool_cmd="python run_autopilot.py tool")
        self.assertIn("--set key=value", text)
        self.assertNotIn("--json '{{", text)

    def test_the_newest_codex_wins_over_an_earlier_older_one_and_an_override_wins_over_both(self):
        self.assertEqual(drivers.parse_version("codex-cli 0.178.0"), (0, 178, 0))
        self.assertIsNone(drivers.parse_version("no version here"))
        self.assertEqual(drivers.pick_newest([("/app/codex", (0, 173, 0)), ("/npm/codex", (0, 178, 0))]), "/npm/codex")
        self.assertEqual(drivers.pick_newest([("/a", (0, 9, 0)), ("/b", (0, 10, 0))]), "/b")                  # numbers, not text
        self.assertEqual(drivers.pick_newest([("/a", None), ("/b", (0, 1, 0))]), "/b")
        self.assertEqual(drivers.pick_newest([("/first", (1, 0, 0)), ("/second", (1, 0, 0))]), "/first")
        self.assertIsNone(drivers.pick_newest([]))
        versions = {"/app/codex": "codex-cli 0.173.0", "/npm/codex": "codex-cli 0.178.0"}

        def fake_run(argv, **_kw):
            return SimpleNamespace(stdout=versions[argv[0]], stderr="")
        path, version, others = drivers.find_cli("codex", run=fake_run, candidates=["/app/codex", "/npm/codex"])
        self.assertEqual((path, version, others), ("/npm/codex", (0, 178, 0), [("/app/codex", (0, 173, 0))]))
        self.assertEqual(drivers.find_cli("codex", override="/mine/codex", run=lambda argv, **_kw: SimpleNamespace(stdout="codex-cli 0.1.0", stderr=""))[0], "/mine/codex")

    def test_every_codex_on_the_path_is_listed_once_in_path_order(self):
        found = {"/a": "/a/codex", "/b": "/b/codex", "/c": "/a/codex"}
        out = drivers.candidates_on_path("codex", os.pathsep.join(["/a", "/b", "", "/c", "/none"]), which=lambda name, path: found.get(path))
        self.assertEqual(out, ["/a/codex", "/b/codex"])

    def test_codex_flags_are_looked_up_in_exec_help(self):
        self.assertEqual(drivers.CliDriver.HELP_ARGS["codex"], ("exec", "--help"))
        self.assertEqual(drivers.CliDriver.HELP_ARGS["gemini"], ("--help",))
