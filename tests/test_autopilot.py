"""Offline tests of the autopilot (tools/autopilot, tools/run_autopilot.py, PLAN-085): every failure rule, the consent guard, QGIS control and window rules with fakes, the contamination
restore, the Haiku computer-use loop against a scripted fake client, and the whole runner against a fake package (crash, quota failover, parking and resume, missing evidence, contamination).
Nothing here touches a real desktop, QGIS, the API or a CLI; the plan says plainly what only a real run can show."""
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
from autopilot import agent_tools, consent, contamination, desktop, drivers, failures, prompt, qgis_ctl, report, runner, state  # noqa: E402

_ALL_CARDS = sc.make_cards(full.all_rows(full.load()), bcu.machine_map()[0])
CARDS = [c for c in _ALL_CARDS if c["can_run"]][:4] + [c for c in _ALL_CARDS if not c["can_run"]][:1]


class TestFailures(unittest.TestCase):
    def test_classify_table(self):
        cases = [("You've hit your usage limit. Try again at 3:45 PM", None, failures.USAGE_LIMIT), ("RESOURCE_EXHAUSTED: quota exceeded", None, failures.USAGE_LIMIT),
                 ("credit balance is too low", 400, failures.USAGE_LIMIT), ("rate_limit_error", 429, failures.RATE_LIMIT), ("slow down", 429, failures.RATE_LIMIT),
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


class TestDesktop(unittest.TestCase):
    def test_fit_respects_edge_and_token_limits_and_never_upscales(self):
        w, h = desktop.fit(3840, 2160)
        self.assertLessEqual(max(w, h), 1568)
        self.assertEqual(desktop.fit(800, 600), (800, 600))
        w, h = desktop.fit(7680, 4320, max_edge=5000)
        self.assertLessEqual(-(-w // 28) * -(-h // 28), desktop.MAX_TOKENS_VISUAL)

    def test_to_screen_and_keys(self):
        self.assertEqual(desktop.to_screen(784, 441, (1568, 882), (3136, 1764)), (1568, 882))
        self.assertEqual(desktop.parse_key("ctrl+Shift+S"), ["ctrl", "shift", "s"])
        self.assertEqual(desktop.parse_key("Return"), ["enter"])

    def _desk(self):
        from PIL import Image
        events = []

        class Gui:
            def __getattr__(self, name):
                return lambda *a, **k: events.append((name, a, k))
        d = desktop.Desktop(gui=Gui(), grab=lambda: Image.new("RGB", (3136, 1764), "white"), sleep=lambda s: None)
        return d, events

    def test_actions_are_scaled_and_secrets_are_not_typed(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        d, events = self._desk()
        kind, png = d.execute("screenshot", {})
        self.assertEqual((kind, png[:4]), ("image", b"\x89PNG"))
        self.assertEqual(d.shot_size, (1568, 882))
        d.execute("left_click", {"coordinate": [784, 440]})
        self.assertEqual(events[-1][0], "click")
        self.assertEqual(events[-1][2], {"x": 1568, "y": 880})
        with self.assertRaises(desktop.DesktopError):
            d.execute("type", {"text": "sk-ant-api03-abcdef"})
        d.execute("type", {"text": "buffer roads"})
        self.assertEqual(events[-1][0], "write")
        with self.assertRaises(desktop.DesktopError):
            d.execute("no_such_member", {})
        self.assertEqual(d.execute("zoom", {"region": [0, 0, 100, 100]})[0], "image")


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

    def test_tool_specs_cover_every_tool_method(self):
        names = {s["name"] for s in agent_tools.tool_specs()}
        methods = {n[2:] for n in dir(agent_tools.ToolBox) if n.startswith("t_")}
        self.assertEqual(names, methods)


# ---- the Haiku loop against a scripted client
def _blk(**kw):
    return SimpleNamespace(**kw)


def _resp(blocks, stop="tool_use"):
    return SimpleNamespace(content=blocks, stop_reason=stop, usage=SimpleNamespace(input_tokens=10, output_tokens=5), stop_details=None)


def _use(i, name, **inp):
    return _blk(type="tool_use", id=f"tu{i}", name=name, input=inp, toolset_name="computer" if name in desktop.COMPUTER_MEMBERS else None)


class _Client:
    def __init__(self, script):
        self.script, self.calls = list(script), []
        self.messages = self

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})        # the loop keeps appending to the same list
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _Desk:
    def __init__(self, fail_on=None):
        self.log, self.fail_on = [], fail_on

    def execute(self, name, args):
        self.log.append(name)
        if name == self.fail_on:
            raise desktop.DesktopError("no such window")
        return ("image", b"\x89PNG-" + name.encode()) if name == "screenshot" else ("text", "OK")


class _StatusError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status_code, self.message = status, msg


class TestHaikuDriver(_Base):
    def run_driver(self, script, desk=None, budget=None, monitor=None):
        card = CARDS[0]
        box = agent_tools.ToolBox(self.pkg, card, consent.PathGuard(consent.load_grant(self.pkg)))
        client = _Client(script)
        d = drivers.HaikuDriver(client=client, monitor_every=1)
        res = d.run_row(card, box, "SYS", budget or drivers.Budget(), desktop=desk or _Desk(), monitor=monitor)
        return res, box, client

    def test_happy_path_uses_the_toolset_and_echoes_toolset_name(self):
        rec = {"status": "PASS", "note": "ok", "observations": "I saw the layer drawn on the map canvas."}
        res, box, client = self.run_driver([_resp([_use(1, "read_card")]), _resp([_use(2, "screenshot"), _use(3, "left_click", coordinate=[5, 5])]), _resp([_use(4, "record_result", **rec)])])
        self.assertTrue(res.ok, res.detail)
        self.assertEqual(box.recorded, "PASS")
        first = client.calls[0]
        self.assertEqual(first["model"], "claude-haiku-5-5")
        self.assertEqual(first["tools"][0], {"type": "computer_toolset_20260801"})
        self.assertNotIn("betas", first)
        second = client.calls[2]["messages"][-1]["content"]
        self.assertTrue(all(b["toolset_name"] == "computer" for b in second if b["type"] == "tool_result"))
        self.assertEqual(second[0]["content"][0]["type"], "image")
        self.assertNotIn("toolset_name", client.calls[1]["messages"][-1]["content"][0])       # the harness tool result has none
        self.assertEqual(res.usage, {"input": 30, "output": 15})

    def test_a_failed_computer_action_skips_the_rest_of_the_batch(self):
        calls = [_use(1, "screenshot"), _use(2, "left_click", coordinate=[1, 1]), _use(3, "type", text="x")]
        desk = _Desk(fail_on="left_click")
        res, _box, client = self.run_driver([_resp(calls), _resp([_use(4, "record_result", status="SKIP", note="n", observations="blocked")])], desk=desk)
        self.assertTrue(res.ok)
        results = client.calls[1]["messages"][-1]["content"]
        self.assertEqual([r.get("is_error") for r in results], [None, True, True])
        self.assertIn("Not executed: an earlier computer action in this turn failed.", results[2]["content"][0]["text"])
        self.assertEqual(desk.log, ["screenshot", "left_click"])

    def test_api_errors_become_failure_kinds(self):
        for exc, kind in ((_StatusError(429, "You have reached your usage limit. Try again in 2h"), failures.USAGE_LIMIT), (_StatusError(429, "rate_limit_error"), failures.RATE_LIMIT),
                          (_StatusError(529, "Overloaded"), failures.OUTAGE), (_StatusError(401, "invalid x-api-key"), failures.AUTH), (_StatusError(400, "does not support tool types: x"), failures.BAD_REQUEST)):
            res, _b, _c = self.run_driver([exc])
            self.assertEqual(res.kind, kind, exc)

    def test_refusal_stop_and_no_result_and_stuck_and_step_budget(self):
        res, *_ = self.run_driver([_resp([], stop="refusal")])
        self.assertEqual(res.kind, failures.REFUSAL)
        res, *_ = self.run_driver([_resp([_blk(type="text", text="I am done.")], stop="end_turn")])
        self.assertEqual(res.kind, failures.NO_RESULT)
        same = [_resp([_use(i, "screenshot")]) for i in range(40)]
        res, *_ = self.run_driver(same, budget=drivers.Budget(stuck_after=4))
        self.assertEqual(res.kind, failures.AGENT_STUCK)
        res, *_ = self.run_driver([_resp([_use(i, "mouse_move", coordinate=[i, i])]) for i in range(5)], budget=drivers.Budget(max_steps=3))
        self.assertEqual((res.kind, res.steps), (failures.AGENT_STUCK, 3))

    def test_monitor_crash_stops_the_attempt_and_notes_reach_the_model(self):
        outputs = iter([("", "A window was moved."), (failures.QGIS_CRASH, "crash window")])
        res, _b, client = self.run_driver([_resp([_use(1, "screenshot")]), _resp([_use(2, "mouse_move", coordinate=[1, 1])]), _resp([_use(3, "wait", duration=1)])], monitor=lambda: next(outputs))
        self.assertEqual(res.kind, failures.QGIS_CRASH)
        self.assertEqual(client.calls[1]["messages"][-1]["content"][-1], {"type": "text", "text": "[harness] A window was moved."})

    def test_timeout(self):
        t = iter([0.0, 0.0, 5000.0, 5000.0, 5000.0])
        card = CARDS[0]
        box = agent_tools.ToolBox(self.pkg, card, consent.PathGuard(consent.load_grant(self.pkg)))
        d = drivers.HaikuDriver(client=_Client([_resp([_use(1, "screenshot")]), _resp([_use(2, "screenshot")])]), clock=lambda: next(t))
        res = d.run_row(card, box, "S", drivers.Budget(max_seconds=100), desktop=_Desk())
        self.assertEqual(res.kind, failures.TIMEOUT)


class TestCliDriver(_Base):
    def test_usage_limit_in_output_is_classified_and_argv_is_one_prompt(self):
        card = CARDS[0]
        box = agent_tools.ToolBox(self.pkg, card, consent.PathGuard(consent.load_grant(self.pkg)))
        seen = {}

        def run(argv, **kw):
            seen["argv"], seen["env"] = argv, kw["env"]
            return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: You've hit your usage limit. Try again at 3:45 PM.")
        d = drivers.CliDriver("codex", run=run)
        res = d.run_row(card, box, "PROMPT", drivers.Budget())
        self.assertEqual(res.kind, failures.USAGE_LIMIT)
        self.assertEqual(sum("PROMPT" in a for a in seen["argv"]), 1)
        self.assertEqual(seen["env"]["AUTOPILOT_ROW"], card["id"])
        self.assertEqual(failures.parse_wait_seconds(res.detail, 14 * 60), 105 * 60)

    def test_missing_cli_is_an_auth_kind_and_a_recorded_row_is_success(self):
        card = CARDS[0]
        box = agent_tools.ToolBox(self.pkg, card, consent.PathGuard(consent.load_grant(self.pkg)))

        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])
        self.assertEqual(drivers.CliDriver("gemini", run=missing).run_row(card, box, "P", drivers.Budget()).kind, failures.AUTH)

        def writes(argv, **kw):
            box.call("record_result", {"status": "SKIP", "note": "n", "observations": "blocked"})
            return SimpleNamespace(returncode=0, stdout="done", stderr="")
        self.assertTrue(drivers.CliDriver("gemini", run=writes).run_row(card, box, "P", drivers.Budget()).ok)
        silent = drivers.CliDriver("gemini", run=lambda a, **k: SimpleNamespace(returncode=0, stdout="I finished", stderr=""))
        box2 = agent_tools.ToolBox(self.pkg, CARDS[1], consent.PathGuard(consent.load_grant(self.pkg)))
        self.assertEqual(silent.run_row(CARDS[1], box2, "P", drivers.Budget()).kind, failures.NO_RESULT)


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
    def script(card, box, _desk):
        text, err = box.call("record_result", {"status": status, "note": "fine", "observations": "I saw it on the screen and it matched the card."})
        assert not err, text
        if evidence:
            watcher_evidence(results, card["id"], status, model=card["model_needed"])
        return drivers.DriverResult(steps=3)
    return script


def _in_turn(seq):
    def script(card, box, d):
        return seq.pop(0)(card, box, d)
    return script


def failing(kind, detail="x"):
    return lambda card, box, _d: drivers.DriverResult(kind=kind, detail=detail)


class TestRunner(_Base):
    def make(self, providers, **cfg):
        self.qgis = FakeQgis(self.results)
        c = runner.Config(self.pkg, qgis_dir=self.qgis_dir, evidence_timeout_s=0.05, watcher_timeout_s=0.5, only_rows=tuple(cfg.pop("only", ())), **cfg)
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

        def p1(card, box, d):
            calls.append(("p1", card["id"]))
            return drivers.DriverResult(kind=failures.USAGE_LIMIT, detail="You've hit your usage limit. Try again in 2h")

        def p2(card, box, d):
            calls.append(("p2", card["id"]))
            return good_script(self.results)(card, box, d)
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

        def script(card, box, d):
            return failing(failures.QGIS_CRASH, "gone")(card, box, d) if card["id"] == first else good_script(self.results)(card, box, d)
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

        def script(card, box, d):
            if card["id"] == first:
                Path(self.pkg, "3_test_files", "a.gpkg").write_bytes(b"row one wrote into the original")
            return good_script(self.results)(card, box, d)
        r = self.make([drivers.ScriptedDriver(script, "p")], only=(first, second))
        r.run()
        self.assertEqual(Path(self.pkg, "3_test_files", "a.gpkg").read_bytes(), b"alpha")
        self.assertTrue(any("test files restored" in e["text"] for e in r.state.data["events"]))

    def test_resume_does_not_redo_finished_rows(self):
        first, second = self.ids(2)
        r = self.make([drivers.ScriptedDriver(good_script(self.results), "p")], only=(first,))
        r.run()
        seen = []

        def script(card, box, d):
            seen.append(card["id"])
            return good_script(self.results)(card, box, d)
        r2 = self.make([drivers.ScriptedDriver(script, "p")], only=(first, second))
        r2.run()
        self.assertEqual(seen, [second])

    def test_a_non_passing_row_forces_a_clean_restart_before_the_next(self):
        first, second = self.ids(2)
        r = self.make([drivers.ScriptedDriver(lambda c, b, d: good_script(self.results, status="FAIL" if c["id"] == first else "PASS")(c, b, d), "p")], only=(first, second))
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
        p = prompt.system_prompt("/pkg")
        for needle in ("authorised", "record_result", "make_work_copy", "MAY NOT DO", "API keys", "qgis tool", "Not Responding", "a wrong PASS is worse than a SKIP"):
            self.assertIn(needle, p)
        self.assertIn("run_autopilot.py tool", prompt.system_prompt("/pkg", cli=True, tool_cmd="python run_autopilot.py tool"))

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
        self.assertIn("ANTHROPIC_API_KEY", buf.getvalue())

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
        for need in ("tools/run_autopilot.py", "tools/autopilot/runner.py", "tools/autopilot/failures.py", "docs/autopilot_playbook.json", "AUTOPILOT_PLAYBOOK.md", "AUTOPILOT.bat", "AUTOPILOT_SETUP.bat"):
            self.assertTrue((self.top / need).is_file(), need)
        bat = (self.top / "AUTOPILOT.bat").read_text()
        self.assertIn(".autopilot_venv", bat)
        self.assertIn("%*", bat)

    def test_the_unzipped_autopilot_runs_selftest_and_reports_what_is_missing(self):
        import subprocess
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        p = subprocess.run([sys.executable, "-I", str(self.top / "tools" / "run_autopilot.py"), "--package", str(self.top), "selftest"], capture_output=True, text=True, env=env, timeout=60, check=False)
        self.assertIn("grant for this folder", p.stdout)
        self.assertIn("ANTHROPIC_API_KEY", p.stdout)
        self.assertNotEqual(p.returncode, 0)                      # no grant and no QGIS in this sandbox, said plainly


if __name__ == "__main__":
    unittest.main()
