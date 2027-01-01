"""Offline tests of the row setup (tools/row_setup.py, tools/row_driver.py, PLAN-093): the table of what a script does for each row, the rewritten cards (no step that needs a typed path, an
Explorer double-click, a restart or another program), the short folder, the file report, the one-line result file, and the driver that sets rows up one after the other. The QGIS half
(projects, layers, new chat, the page viewer) runs in tests/test_row_setup_live.py in the CI live job; nothing here claims it works on Windows."""
import json
import os
import re
import contextlib
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_computer_use as bcu  # noqa: E402
import build_full_smoke as full  # noqa: E402
import make_full_smoke_fixtures as fx  # noqa: E402
import row_driver  # noqa: E402
import row_setup as rs  # noqa: E402
import smoke_cards as sc  # noqa: E402

CARDS = sc.make_cards(bcu.agent_part_rows() + full.all_rows(full.load()), bcu.machine_map()[0])          # PLAN-130: the agent parts of C45 to C56 run first
RUNNABLE = [c for c in CARDS if c["can_run"]]
BY_ID = {c["id"]: c for c in CARDS}
INPUTS = ROOT / "docs" / "release_smoke_assets" / "inputs"
UNIVERSE = {p.name for p in INPUTS.iterdir()} | {p.name for p in (ROOT / "docs" / "hand_test_v2_inputs").iterdir()} | set(fx.FILES)           # every file a row can load: the shipped inputs and the generated ones


def gpkg_layers(name):
    with contextlib.closing(sqlite3.connect(str(INPUTS / name))) as db:           # `with connection` only commits; closing() releases the file
        return {r[0] for r in db.execute("select table_name from gpkg_contents")}


class TestTheTable(unittest.TestCase):
    def test_every_row_in_the_table_is_a_runnable_card(self):
        for row_id in {*rs.SETUP, *rs.DO_FIXES}:
            self.assertIn(row_id, BY_ID, row_id)
            self.assertTrue(BY_ID[row_id]["can_run"], row_id)

    def test_every_layer_a_row_loads_exists_in_the_shipped_files(self):
        for row_id, spec in rs.SETUP.items():
            for item in spec.get("layers", []):
                self.assertIn(item["file"], UNIVERSE, f"{row_id}: {item['file']}")
                if item["file"].endswith(".gpkg"):
                    self.assertIn(item["layer"], gpkg_layers(item["file"]), f"{row_id}: {item['layer']}")
            names = {i["name"] for i in spec.get("layers", [])}
            for layer in spec.get("crs", {}):
                self.assertIn(layer, names, f"{row_id}: crs for a layer it does not load")
            scratch = spec.get("scratch")
            if scratch:
                self.assertIn(scratch["like"], names, row_id)

    def test_the_short_row_codes_are_unique_so_two_rows_never_share_a_folder(self):
        codes = [rs.code(c["id"]) for c in CARDS]
        self.assertEqual(len(codes), len(set(codes)))

    def test_every_rewrite_matches_the_card_it_is_written_for(self):
        for row_id, fixes in rs.DO_FIXES.items():
            card = BY_ID[row_id]
            fields = " ".join(card[k] for k in ("do", "expect", "pass_if")).replace("<PACKAGE>\\3_test_files", rs.code(row_id))
            for pattern, _repl in fixes:
                if pattern is not None:
                    self.assertRegex(fields, re.compile(pattern, re.S), f"{row_id}: a card changed and its rewrite no longer matches: {pattern[:60]}")

    def test_the_default_setup_is_a_saved_empty_project_and_a_table_entry_overrides_it(self):
        self.assertEqual(rs.spec_for("C99-unknown")["project"], "empty")
        self.assertEqual(rs.spec_for("B1-routing-plain")["project"], "start")
        self.assertEqual(rs.spec_for("B6-mesh-to-raster")["crs"], {"smoke_mesh": "EPSG:32636"})
        self.assertEqual(rs.spec_for("R1-H1-persona-panel")["reset"], ["persona"])


class TestTheAgentParts(unittest.TestCase):
    """PLAN-130: the agent parts of the 1.20.1 hand rows run first, each points back at its hand row, and the hand row's card says only what is left for a person."""

    def test_the_parts_run_first_and_each_names_a_hand_row(self):
        parts = bcu.agent_part_rows()
        self.assertEqual([c["id"] for c in CARDS[:len(parts)]], [r["id"] for r in parts])
        for row in parts:
            self.assertIn(row["part_of"], BY_ID, row["id"])
            self.assertTrue(BY_ID[row["id"]]["can_run"], row["id"])
            self.assertFalse(BY_ID[row["part_of"]]["can_run"], row["part_of"])
            self.assertIn(rs.code(row["id"]), sc.HUMAN_IDS[row["part_of"]], row["part_of"])

    def test_every_copy_reads_a_shipped_file_and_every_setting_group_is_known(self):
        known = {"persona", "ask_above_1mb", "ask_above_default", "save_connection", "restore_connection", "save_test_settings", "restore_test_settings", *rs.TEST_SETTING_VALUES}
        for row_id, spec in rs.SETUP.items():
            for copy in spec.get("copies", []):
                self.assertIn(copy["from"]["file"], UNIVERSE, row_id)
                self.assertIn(copy["from"]["layer"], gpkg_layers(copy["from"]["file"]), row_id)
            for group in [*spec.get("reset", []), *spec.get("after", [])]:
                self.assertIn(group, known, f"{row_id}: {group}")
            if "save_test_settings" in spec.get("reset", []):
                self.assertIn("restore_test_settings", spec.get("after", []), row_id)
            for key in [k for g in spec.get("reset", []) for k in rs.TEST_SETTING_VALUES.get(g, {})]:
                self.assertIn(key, rs.TEST_SETTING_KEYS, f"{row_id}: {key} is changed but never put back")

    def test_the_test_settings_snapshot_puts_back_a_value_and_removes_a_key_that_was_not_set(self):
        store = {"cartogen_ai/egress_gate_mode": "enforce"}
        saved = rs.snapshot_connection(lambda k, d=None: store.get(k, d), rs.TEST_SETTING_KEYS)
        store.update({"cartogen_ai/egress_gate_mode": "blok", "UI/UITheme": "Night Mapping"})
        rs.restore_connection(saved, store.__setitem__, lambda k: store.pop(k, None), rs.TEST_SETTING_KEYS)
        self.assertEqual(store, {"cartogen_ai/egress_gate_mode": "enforce"})


class TestTheCards(unittest.TestCase):
    """The point of the whole change: a screen-only tester is never told to do what the screen tool blocks."""

    HAND = re.compile(r"File > Save As|Layer > Add|Add Layer|double-click|Alt\+P|iface\.add|Export > Save Features|Copy the whole|results\\work|<PACKAGE>\\3_test_files|SAVE FIRST|SAVE PATH|"
                      r"Open that folder|File Explorer's|Restart QGIS before|close QGIS|close it and open it again|reopen it|results\\outputs\\", re.I)

    def text(self, card):
        return sc.fill(sc.card_text(card), "C:\\test", "win32")

    def test_no_runnable_card_tells_the_tester_to_do_a_blocked_step(self):
        for card in RUNNABLE:
            hit = self.HAND.search(self.text(card))
            self.assertIsNone(hit, f"{card['id']}: {hit.group(0) if hit else ''}")

    def test_every_card_starts_with_what_the_script_did_and_names_the_short_folder(self):
        for card in RUNNABLE:
            text = self.text(card)
            self.assertIn("DONE FOR YOU BY THE SCRIPT", text, card["id"])
            self.assertIn("C:\\rc21test\\" + rs.code(card["id"]), text, card["id"])
            self.assertNotIn("<SHORT>", text)
            self.assertNotIn("<PACKAGE>", text)

    def test_a_path_a_card_tells_the_tester_to_type_is_short(self):
        for card in RUNNABLE:
            for path in re.findall(r"[A-Za-z]:\\[^\s\"')]+", self.text(card)):
                self.assertLess(len(path), 60, f"{card['id']}: {path}")

    def test_a_human_row_gets_no_script_text(self):
        human = next(c for c in CARDS if not c["can_run"])
        self.assertNotIn("DONE FOR YOU", sc.card_text(human))

    def test_the_layout_row_points_at_the_viewer_window_and_not_the_console(self):
        text = self.text(BY_ID["A1-layout-script"])
        self.assertIn("Layout check pages", text)
        self.assertNotIn("exec(open", text)

    def test_the_persona_row_is_reset_by_the_script_and_asks_for_no_console_line(self):
        text = self.text(BY_ID["R1-H1-persona-panel"])
        self.assertNotIn("QgsSettings", text)
        self.assertIn("reset for you", text)


class TestPureHelpers(unittest.TestCase):
    def test_code_and_folders(self):
        self.assertEqual(rs.code("C11-project-coordinates-and-decorations"), "C11")
        self.assertEqual(rs.short_root("C:\\pkg", env={}, platform="win32"), "C:\\rc21test")
        self.assertEqual(rs.short_root("/p", env={"CARTOGEN_SHORT_ROOT": "/s"}, platform="win32"), "/s")
        self.assertEqual(rs.short_root("/p", env={}, platform="linux"), os.path.join("/p", "results", "short"))

    def test_a_fresh_private_copy_replaces_a_dirty_one_and_leaves_the_original_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg, root = Path(tmp, "pkg"), Path(tmp, "short")
            (pkg / "3_test_files" / "cartogen_evidence").mkdir(parents=True)
            (pkg / "3_test_files" / "a.txt").write_text("fixture", encoding="utf-8")
            (pkg / "3_test_files" / "cartogen_evidence" / "old.txt").write_text("old run", encoding="utf-8")
            folder = rs.fresh_files(str(pkg), str(root), "C1-load")
            self.assertEqual(folder, str(root / "C1"))
            (root / "C1" / "a.txt").write_text("changed by the row", encoding="utf-8")
            (root / "C1" / "extra.txt").write_text("left over", encoding="utf-8")
            rs.fresh_files(str(pkg), str(root), "C1-load")
            self.assertEqual((root / "C1" / "a.txt").read_text(encoding="utf-8"), "fixture")
            self.assertFalse((root / "C1" / "extra.txt").exists())
            self.assertFalse((root / "C1" / "cartogen_evidence").exists())
            self.assertEqual((pkg / "3_test_files" / "a.txt").read_text(encoding="utf-8"), "fixture")

    def test_the_file_report_lists_new_files_with_size_and_head_and_the_internet_line_of_a_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp, "old.csv")
            old.write_text("a,b", encoding="utf-8")
            os.utime(old, (1, 1))
            Path(tmp, "dash.html").write_text("<html>\n<p>This page needs an internet connection to load its charts.</p>\n</html>", encoding="utf-8")
            Path(tmp, "p.qgz").write_bytes(b"PK")
            Path(tmp, "cartogen_evidence").mkdir()
            Path(tmp, "cartogen_evidence", "x.json").write_text("{}", encoding="utf-8")
            text = rs.file_report([tmp], time.time() - 60)
            self.assertIn("dash.html", text)
            self.assertIn("needs an internet connection", text)
            self.assertNotIn("old.csv", text)
            self.assertNotIn("p.qgz", text)
            self.assertNotIn("x.json", text)
            self.assertEqual(rs.file_report([tmp + "-none"], 0), "(the row made no files)")

    def test_the_one_line_result_is_parsed_or_refused(self):
        self.assertEqual(rs.parse_short_result("PASS | all good | clicked and saw it"), ("PASS", "all good", "clicked and saw it"))
        self.assertEqual(rs.parse_short_result("partial|one step blocked"), ("PARTIAL", "one step blocked", ""))
        self.assertEqual(rs.parse_short_result("FAIL | a | b | c with a bar")[2], "b | c with a bar")
        for bad in ("", "MAYBE | x", "PASS", "PASS |  | x"):
            self.assertIsNone(rs.parse_short_result(bad), bad)

    def test_next_row_skips_finished_and_human_rows_and_honours_only(self):
        cards = [{"id": "A", "can_run": True}, {"id": "H", "can_run": False}, {"id": "B", "can_run": True}, {"id": "C", "can_run": True}]
        self.assertEqual(rs.next_row(cards, {"A"})["id"], "B")
        self.assertEqual(rs.next_row(cards, set(), only=("C",))["id"], "C")
        self.assertIsNone(rs.next_row(cards, {"A", "B", "C"}))


class Watcher:
    """The two things the driver asks the evidence watcher: is a row's evidence complete."""

    def __init__(self):
        self.done = set()

    def evidence_complete(self, row, now=None):
        return row in self.done


class TestTheDriver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pkg = self.tmp.name
        self.results = os.path.join(self.pkg, "results")
        os.makedirs(self.results)
        self.root = os.path.join(self.tmp.name, "short")
        os.environ["CARTOGEN_SHORT_ROOT"] = self.root
        self.addCleanup(os.environ.pop, "CARTOGEN_SHORT_ROOT", None)
        self.cards = [{"id": "A1-x", "can_run": True}, {"id": "B2-y", "can_run": True}]
        self.log, self.applied, self.finished = [], [], []
        self.clock = {"t": 1000.0}
        self.watcher = Watcher()

    def driver(self, ready=lambda: True):
        def apply(card, skip_render):
            self.applied.append((card["id"], skip_render))
            return {"card": f"CARD {card['id']}", "ok": True, "problems": [], "notes": ["n"], "images": [], "files": "f", "project": "p.qgz"}
        return row_driver.RowDriver(self.pkg, self.results, self.cards, apply=apply, finish=lambda card, started: self.finished.append(card["id"]),
                                    log=self.log.append, clock=lambda: self.clock["t"], ready=ready, grace_s=90, result_settle_s=0)

    def write_result(self, row, status="PASS"):
        sc.append_result(self.results, {"row": row, "status": status, "note": "n", "started": 1, "finished": 2, "seconds": 1, "evidence_error": ""})

    def card_text(self):
        return Path(self.root, "CARD.md").read_text(encoding="utf-8")

    def test_it_sets_the_first_row_up_and_waits_for_the_result_and_the_evidence_before_the_next(self):
        d = self.driver()
        d.tick(self.watcher)
        self.assertEqual(self.applied, [("A1-x", False)])
        self.assertEqual(self.card_text(), "CARD A1-x")
        self.assertEqual(json.loads(Path(self.results, "ACTIVE_ROW.json").read_text())["row"], "A1-x")
        d.tick(self.watcher)
        self.assertEqual(len(self.applied), 1)                                 # no result yet: nothing changes
        self.write_result("A1-x")
        d.tick(self.watcher)
        self.assertEqual(len(self.applied), 1)                                 # a result line, but the evidence is not complete: the screen is not cleared under it
        self.watcher.done.add("A1-x")
        d.tick(self.watcher)
        self.assertEqual(self.finished, ["A1-x"])
        d.tick(self.watcher)
        self.assertEqual(self.applied[-1][0], "B2-y")
        self.assertEqual(self.card_text(), "CARD B2-y")

    def test_when_every_row_has_a_result_the_card_says_so_once(self):
        self.write_result("A1-x")
        self.write_result("B2-y")
        d = self.driver()
        d.tick(self.watcher)
        d.tick(self.watcher)
        self.assertEqual(self.applied, [])
        self.assertIn("EVERY ROW HAS A RESULT", self.card_text())
        self.assertEqual(sum("every runnable row" in line for line in self.log), 1)

    def test_it_waits_for_the_plugin_but_not_forever(self):
        d = self.driver(ready=lambda: False)
        d.tick(self.watcher)
        self.assertEqual(self.applied, [])
        self.clock["t"] += 91
        d.tick(self.watcher)
        self.assertEqual(self.applied[0][0], "A1-x")

    def test_a_result_written_as_one_line_in_the_short_folder_becomes_the_rows_result_once(self):
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("PARTIAL | one step blocked | I clicked Settings and saw the list", encoding="utf-8")
        d.tick(self.watcher)
        got = sc.load_results(self.results)["A1-x"]
        self.assertEqual((got["status"], got["note"]), ("PARTIAL", "one step blocked"))
        self.assertIn("clicked Settings", Path(self.results, "evidence", "A1-x", "observations.txt").read_text())
        self.assertFalse(Path(self.root, "RESULT.txt").exists())
        d.tick(self.watcher)
        self.assertEqual(len(sc.load_results(self.results)), 1)

    def test_a_line_that_names_its_row_is_recorded_under_that_row_and_the_open_row_stays_open(self):
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("B2-y | FAIL | step 2 failed | saw an error", encoding="utf-8")
        d.tick(self.watcher)
        got = sc.load_results(self.results)
        self.assertEqual(list(got), ["B2-y"])
        self.assertEqual((got["B2-y"]["status"], got["B2-y"]["evidence_error"]), ("FAIL", ""))
        self.assertEqual(json.loads(Path(self.results, "ACTIVE_ROW.json").read_text())["row"], "A1-x")

    def test_a_line_left_over_from_before_a_restart_that_names_no_row_is_set_aside_not_given_to_the_open_row(self):
        # Haiku L5 run 2026-12-20: QGIS crashed with the verdict unread; the next QGIS took it for whatever row it had just set up.
        d = self.driver()
        d.tick(self.watcher)
        path = Path(self.root, "RESULT.txt")
        path.write_text("PARTIAL | old verdict | from the crashed session", encoding="utf-8")
        os.utime(path, (100, 100))                                             # written long before the open row (set up at the fake clock's 1000)
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results), {})
        self.assertFalse(path.exists())
        self.assertTrue(Path(self.root, "RESULT.txt.stale").exists())
        self.assertTrue(any("set aside" in line for line in self.log))

    def test_a_left_over_line_that_names_the_open_row_is_kept_and_marked_as_written_before_the_restart(self):
        d = self.driver()
        d.tick(self.watcher)
        path = Path(self.root, "RESULT.txt")
        path.write_text("A1-x | PARTIAL | prompts 1 to 3 ran | saw the layers", encoding="utf-8")
        os.utime(path, (100, 100))
        d.tick(self.watcher)
        got = sc.load_results(self.results)["A1-x"]
        self.assertEqual((got["status"], got["evidence_error"], got["seconds"]), ("PARTIAL", "recorded_after_restart", "0.0"))
        self.assertTrue(any("written before the restart" in line for line in self.log))

    def test_a_line_naming_a_row_that_already_has_a_result_is_set_aside(self):
        self.write_result("B2-y")
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("B2-y | FAIL | a different verdict | x", encoding="utf-8")
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results)["B2-y"]["note"], "n")
        self.assertTrue(Path(self.root, "RESULT.txt.other_row").exists())

    def test_a_second_line_for_the_open_row_that_already_has_a_result_is_set_aside_so_the_row_is_never_listed_twice(self):
        # Haiku run 2026-12-20: E3 was written twice nine seconds apart and RESULTS_GUI.csv listed it twice.
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("A1-x | SKIP | usage limit | first", encoding="utf-8")
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | a different verdict | second", encoding="utf-8")
        d.tick(self.watcher)
        self.assertEqual(Path(self.results, "RESULTS_GUI.csv").read_text(encoding="utf-8").count("A1-x,"), 1)
        self.assertEqual(sc.load_results(self.results)["A1-x"]["note"], "usage limit")
        self.assertTrue(Path(self.root, "RESULT.txt.duplicate").exists())

    def test_the_whole_results_file_written_again_records_only_the_new_line_and_reports_no_problem(self):
        # v5 Haiku run, 2027-01-02: the tester kept every row's line in one file and wrote all of it each time; REPORT.md listed each earlier line as a problem.
        self.write_result("B2-y")
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("B2-y | PASS | n | x\nA1-x | PARTIAL | one step | saw it\n", encoding="utf-8")
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results)["A1-x"]["status"], "PARTIAL")
        self.assertEqual(Path(self.results, "RESULTS_GUI.csv").read_text(encoding="utf-8").count("B2-y,"), 1)
        self.assertFalse(any("set aside" in line for line in self.log), self.log)
        self.assertTrue(Path(self.root, "RESULT.txt.done").exists())
        self.assertFalse(Path(self.root, "RESULT.txt.other_row").exists())

    def test_several_lines_in_one_file_are_each_taken_and_none_is_swallowed(self):
        # PLAN-108, rc22 re-check run 2026-12-20: the tester wrote eight lines at once; the old reader split the whole file on '|', so lines 2 to 8 became the first row's observations.
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | all checks | saw 11 PASS\nB2-y | FAIL | prompt 7 | saw a card\n", encoding="utf-8")
        d.tick(self.watcher)
        got = sc.load_results(self.results)
        self.assertEqual({k: v["status"] for k, v in got.items()}, {"A1-x": "PASS", "B2-y": "FAIL"})
        self.assertNotIn("B2-y", Path(self.results, "evidence", "A1-x", "observations.txt").read_text())

    def test_the_done_file_keeps_every_line_the_script_took(self):
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | one | a", encoding="utf-8")
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("B2-y | PARTIAL | two | b", encoding="utf-8")
        d.tick(self.watcher)
        done = Path(self.root, "RESULT.txt.done").read_text(encoding="utf-8")
        self.assertIn("A1-x | PASS", done)
        self.assertIn("B2-y | PARTIAL", done)

    def test_a_pause_line_keeps_the_row_open_shows_on_the_card_and_a_resume_takes_it_off(self):
        # PLAN-108: a usage limit or a wait for the owner made the tester write SKIP for the open row and every row after it.
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("A1-x | PAUSE | model connection: You've hit your usage limit", encoding="utf-8")
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results), {})
        paused = json.loads(Path(self.results, "PAUSED.json").read_text())
        self.assertEqual((paused["row"], paused["by"]), ("A1-x", "tester"))
        self.assertTrue(self.card_text().startswith("PAUSED by the tester: model connection"))
        self.assertTrue(self.card_text().endswith("CARD A1-x"))
        self.clock["t"] += 600
        Path(self.root, "RESULT.txt").write_text("A1-x | RESUME | Claude CLI connected", encoding="utf-8")
        d.tick(self.watcher)
        self.assertFalse(Path(self.results, "PAUSED.json").exists())
        self.assertEqual(self.card_text(), "CARD A1-x")
        self.assertIn("600.0", Path(self.results, "PAUSES.csv").read_text(encoding="utf-8"))

    def test_a_verdict_ends_a_pause_and_a_pause_from_the_supervisor_shows_on_the_card_too(self):
        d = self.driver()
        d.tick(self.watcher)
        import run_pause
        run_pause.pause(self.results, "A1-x", "supervisor", "nothing changed for 30 minutes", self.clock["t"])
        d.tick(self.watcher)
        self.assertTrue(self.card_text().startswith("PAUSED by the supervisor"))
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | done | saw it", encoding="utf-8")
        d.tick(self.watcher)
        self.assertIsNone(run_pause.current(self.results))
        self.assertEqual(sc.load_results(self.results)["A1-x"]["status"], "PASS")

    def test_the_last_card_does_not_send_the_tester_to_analyze_bat(self):
        self.write_result("A1-x")
        self.write_result("B2-y")
        self.driver().tick(self.watcher)
        self.assertIn("do not run ANALYZE.bat", self.card_text())

    def test_a_pause_goes_on_the_open_row_and_other_words_for_it_are_understood(self):
        # PLAN-109 F7: a PAUSE naming a finished row stood under that row and switched off the next row's stall checks; PAUSED, WAIT and HOLD were not understood.
        self.write_result("A1-x")
        d = self.driver()
        d.tick(self.watcher)                                                    # B2-y is open
        for word in ("PAUSED", "wait", "Hold:"):
            Path(self.root, "RESULT.txt").write_text(f"A1-x | {word} | usage limit", encoding="utf-8")
            d.tick(self.watcher)
            self.assertEqual(json.loads(Path(self.results, "PAUSED.json").read_text())["row"], "B2-y", word)
            Path(self.root, "RESULT.txt").write_text("B2-y | CONTINUE | back", encoding="utf-8")
            d.tick(self.watcher)
            self.assertFalse(Path(self.results, "PAUSED.json").exists(), word)

    def test_a_row_set_up_again_during_its_pause_says_to_start_from_the_first_step(self):
        # PLAN-109 F8: after QGIS restarts the row has an empty project and a fresh chat, so 'carry on from where it stopped' was wrong.
        import run_pause
        run_pause.pause(self.results, "A1-x", "tester", "usage limit", self.clock["t"])
        d = self.driver()
        d.tick(self.watcher)
        self.assertIn("SET UP AGAIN", self.card_text())
        self.assertIn("FIRST step", self.card_text())
        d.tick(self.watcher)
        self.assertIn("SET UP AGAIN", self.card_text())                       # the banner keeps saying so while the pause stands

    def test_a_result_file_younger_than_two_seconds_waits_for_the_next_look(self):
        # PLAN-109 F12: a file read while the tester was still writing it could be recorded with a cut note.
        wall = {"t": time.time()}
        d = row_driver.RowDriver(self.pkg, self.results, self.cards, apply=lambda card, skip_render: {"card": f"CARD {card['id']}", "ok": True, "problems": [], "files": "f", "project": "p.qgz"},
                                 finish=lambda card, started: None, log=self.log.append, clock=lambda: self.clock["t"], ready=lambda: True, wall=lambda: wall["t"])
        d.tick(self.watcher)
        path = Path(self.root, "RESULT.txt")
        path.write_text("A1-x | PASS | done | saw it", encoding="utf-8")
        os.utime(path, (wall["t"] - 1, wall["t"] - 1))
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results), {})
        wall["t"] += 2
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results)["A1-x"]["status"], "PASS")

    def test_with_no_settle_time_a_file_whose_time_reads_ahead_of_the_clock_is_still_taken(self):
        # Windows CI on PR 883: the file's time read a few milliseconds ahead of time.time(), so two driver tests found nothing to take.
        d = self.driver()
        d.tick(self.watcher)
        path = Path(self.root, "RESULT.txt")
        path.write_text("A1-x | PASS | done | saw it", encoding="utf-8")
        ahead = time.time() + 1
        os.utime(path, (ahead, ahead))
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results)["A1-x"]["status"], "PASS")

    def test_the_connection_saved_before_a2_is_written_back_after_it(self):
        # PLAN-109 F1 (audit row 10): A2 can leave OpenRouter (no credits) in use for every later model row.
        self.assertEqual(rs.spec_for("A2-settings-connections")["reset"], ["save_connection"])
        self.assertEqual(rs.spec_for("A2-settings-connections")["after"], ["restore_connection"])
        before = {"cartogen_ai/provider": "codex_cli", "cartogen_ai/experimental_cli_providers": "true", "cartogen_ai/codex_cli_model": "auto"}
        saved = rs.snapshot_connection(lambda key, default=None: before.get(key, default))
        self.assertEqual(saved["cartogen_ai/provider"], "codex_cli")
        self.assertIsNone(saved["cartogen_ai/claude_cli_path"])
        after = {"cartogen_ai/provider": "openrouter", "cartogen_ai/experimental_cli_providers": "false", "cartogen_ai/claude_cli_path": "C:/x/claude.exe"}
        rs.restore_connection(json.loads(json.dumps(saved)), after.__setitem__, lambda key: after.pop(key, None))
        self.assertEqual(after, before)
        self.assertTrue(any("puts it back after this row" in line for line in rs.describe("A2-settings-connections", "C:\\rc21test\\A2")))

    def test_a_first_run_moves_an_older_packages_result_and_card_files_aside_and_a_rerun_does_not(self):
        # PLAN-109 F6 (audit row 18): C:\\rc21test is shared by every package; an older RESULT.txt naming one of this run's rows was recorded for it at once.
        import prepare_run
        card = [c for c in sc.make_cards(full.all_rows(full.load()), {}) if c["id"] == "A1-layout-script"]
        Path(self.pkg, "cards.json").write_text(json.dumps(card), encoding="utf-8")
        os.makedirs(self.root, exist_ok=True)
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | old run | x", encoding="utf-8")
        Path(self.root, "CARD.md").write_text("old card", encoding="utf-8")
        os.remove(Path(self.results, "RESULTS_GUI.csv")) if Path(self.results, "RESULTS_GUI.csv").exists() else None
        prepare_run.prepare(self.pkg)
        self.assertFalse(Path(self.root, "RESULT.txt").exists())
        self.assertEqual(len(list(Path(self.root).glob("old_*/RESULT.txt"))), 1)
        Path(self.root, "RESULT.txt").write_text("A1-x | PASS | this run | y", encoding="utf-8")
        prepare_run.prepare(self.pkg)                                            # a second RUN_EVERYTHING of the same package keeps a line still to be read
        self.assertTrue(Path(self.root, "RESULT.txt").exists())

    def test_split_row_prefix(self):
        ids = ["A1-x", "B2-y"]
        self.assertEqual(rs.split_row_prefix("A1-x | PASS | n | o", ids), ("A1-x", "PASS | n | o"))
        self.assertEqual(rs.split_row_prefix("B2 | FAIL | n", ids), ("B2-y", "FAIL | n"))                    # a short id is read as the card's real id
        self.assertEqual(rs.split_row_prefix("PASS | n | o", ids), (None, "PASS | n | o"))                  # the old form
        self.assertEqual(rs.split_row_prefix("Z9-none | PASS | n", ids), (None, "Z9-none | PASS | n"))     # an unknown row is not guessed
        self.assertEqual(rs.split_row_prefix("", ids), (None, ""))

    def test_a_badly_written_result_file_is_left_for_the_tester_to_fix_and_logged(self):
        d = self.driver()
        d.tick(self.watcher)
        Path(self.root, "RESULT.txt").write_text("it went fine", encoding="utf-8")
        d.tick(self.watcher)
        self.assertEqual(sc.load_results(self.results), {})
        self.assertTrue(Path(self.root, "RESULT.txt").exists())
        self.assertTrue(any("not in the form" in line for line in self.log))

    def test_in_autopilot_mode_only_a_request_sets_a_row_up_and_the_answer_is_written(self):
        Path(self.results, row_setup_name("HARNESS_MODE")).write_text("x", encoding="utf-8")
        d = self.driver()
        d.tick(self.watcher)
        self.assertEqual(self.applied, [])
        rs.write_json(os.path.join(self.results, rs.SETUP_REQUEST), {"seq": 7, "row": "B2-y", "skip_render": True})
        d.tick(self.watcher)
        self.assertEqual(self.applied, [("B2-y", True)])
        answer = json.loads(Path(self.results, rs.SETUP_DONE).read_text())
        self.assertEqual((answer["seq"], answer["row"], answer["ok"]), (7, "B2-y", True))
        d.tick(self.watcher)
        self.assertEqual(len(self.applied), 1)                                 # the same request is not answered twice

    def test_a_new_request_replaces_a_row_the_autopilot_gave_up(self):
        Path(self.results, rs.HARNESS_MODE).write_text("x", encoding="utf-8")
        d = self.driver()
        rs.write_json(os.path.join(self.results, rs.SETUP_REQUEST), {"seq": 1, "row": "A1-x"})
        d.tick(self.watcher)
        rs.write_json(os.path.join(self.results, rs.SETUP_REQUEST), {"seq": 2, "row": "B2-y"})
        d.tick(self.watcher)
        self.assertEqual([a[0] for a in self.applied], ["A1-x", "B2-y"])
        self.assertEqual(self.finished, ["A1-x"])                              # closed without a result, so its settings are still put back


def row_setup_name(name):
    return getattr(rs, name)


if __name__ == "__main__":
    unittest.main()
