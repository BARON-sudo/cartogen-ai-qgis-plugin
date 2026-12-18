# Autopilot: the live hand test with no person at the PC

Written 2026-12-16 for PLAN-085. Code: `tools/autopilot/`, entry point `tools/run_autopilot.py` (shipped in the computer-use package as `AUTOPILOT.bat`). Failure handling: [AUTOPILOT_PLAYBOOK.md](AUTOPILOT_PLAYBOOK.md).

## What it does
It runs every row of the computer-use smoke package (`cards.json`, 91 rows, about 60 for an agent) one at a time, on the real Windows QGIS, and writes the result lines and evidence that `tools/analyze_smoke_run.py` already grades (VERIFIED, CLAIMED, UNSUPPORTED). The only human step is the one-time grant. It builds on the existing parts and replaces none of them: the cards, the in-QGIS watcher (`tools/smoke_watch.py`), `prepare_run`, `verify_inputs`, `request_costs` and the report are used as they are.

```
run_autopilot.py run
  preflight: grant present? test files as built? pristine copies taken, QGIS settings copied, QGIS started, "watcher running"?
  loop, one row at a time
    clean state (restart QGIS after a non-PASS, a settings row, every 4 rows; restore test files and settings)
    pick the first healthy tester in the failover chain  codex -> gemini
    tester does the card on the screen; harness tools do files, copies, QGIS control and the result line
    wait for the watcher's "evidence taken for <row>", then grade it with the same judge() as the report
    any failure -> failures.classify -> failures.decide -> retry / failover / restart / fix screen / skip / park / stop
  report: REPORT.md + an "Autopilot" section (attempts, causes, recoveries)
```

## Who the tester is
Only the **Codex CLI** and the **Gemini CLI** (Alaa, 2026-12-16: "CLI only"). There is no Anthropic API path, no Haiku, no desktop executor and nothing to pip install. Each CLI brings its own computer-use skill for the screen, mouse and keyboard and reaches the harness tools by running `run_autopilot.py tool <name> --json ...`: `read_card`, `fs_read`, `fs_write`, `fs_list`, `make_work_copy`, `qgis` (status, bring_onscreen, restart) and `record_result`. The tester never writes `RESULTS_GUI.csv`: `record_result` does, with real timings and its own `observations.txt`, so a malformed line cannot happen and a PASS without a real observation is refused.

Command lines are in `drivers.CliDriver.TEMPLATES`, taken from the documented flags (`codex exec --sandbox danger-full-access --json`, `gemini --yolo --prompt`); `selftest` checks each installed CLI's `--help` for the flags the harness uses, and `--codex-args` / `--gemini-args` add flags (model, reasoning effort) when a flag changes.

### The same safety net around every CLI call
The recovery that was built for API calls now wraps the CLI process instead, and each item is also a saving:
- **Watchdog loop** (every 3 s): a QGIS crash, a window left on "Not Responding" past the limit, or a window that keeps opening off the screen kills the CLI at once and the runner restarts QGIS cleanly and runs the row again; the CLI never keeps clicking at a dead window.
- **Early finish**: when the row's result line appears on disk the CLI gets 20 s to leave, then it is stopped (and its helper processes with it): no tokens after the verdict.
- **Live usage-limit detection**: "usage limit", `RESOURCE_EXHAUSTED`, "exhausted your capacity", "quota will reset after 3h12m" in the output stops that CLI within seconds (not after the retry loop a CLI runs for an hour) and the other CLI takes the row; the reset time is parsed when the message has one, otherwise the CLI is held out for an hour. Both out: wait if the reset is within `--max-wait`, otherwise park (exit 75) and resume later.
- **Idle and wall-clock limits**: no output for 15 minutes is "stuck", 25 minutes is a timeout (75 for download rows); both end in a clean QGIS restart and one fresh session, then a SKIP with the reason.
- **Less to pay for**: the card is put into the prompt (no read round trip), one fresh session per attempt (no history carried between rows), per-row private copies of the test files, and cheap-model flags through `--codex-args` / `--gemini-args`.
- Auth errors ("not logged in", CLI missing) take that CLI out for the whole run; no key is ever read by the harness, and key-like text is refused by `fs_write` and removed from saved transcripts.

## The grant, and what it covers
`AUTOPILOT.bat grant --yes` writes `results/AUTOPILOT_CONSENT.json`: read and write inside this package folder, read and start the installed QGIS, 48 hours by default. The run refuses to start without a current grant for this exact folder. File tools go through `PathGuard` (symlinks and `..` resolved, key and token file names always refused). Key-like text is refused by `fs_write` and cut from saved transcripts. This is the "full access to the test directory and the local QGIS" Alaa asked for, with the secrets carved out.

## First run on the PC (everything that needs you, once)
1. Python 3.10+ (the `py` launcher, or the package's own `PY.bat` falls back to QGIS's Python); nothing to install with pip.
2. The `codex` and/or `gemini` CLI installed and **signed in with their own login**, once. The harness reads no key and asks for none.
3. Windows display at 100 percent scale, one monitor, sleep off (as in the package README).
4. `AUTOPILOT.bat selftest` (it says exactly what is missing), then `AUTOPILOT.bat grant --yes`, then a two-row trial `AUTOPILOT.bat run --only A1-layout-script,A2-settings-connections`, then `AUTOPILOT.bat run`.
After that, nobody has to be there. If a quota runs out for longer than `--max-wait` the run parks (exit 75, `results/autopilot/PARKED.txt`); run the same command later and it resumes at the same row. `AUTOPILOT.bat status` shows attempts and failure causes.

## Row setup by script (PLAN-093, 2026-12-17)
Before the tester sees a row, the watcher inside QGIS sets it up (`tools/row_setup.py`, driven by `tools/row_driver.py`): a fresh private copy of the test files in a short folder (`C:\\rc21test\\<row code>`), the row's project started (empty, or a copy of `smoke_start.qgz`), its layers loaded, the project saved into `results\\outputs\\<row>`, the chat emptied, the settings the row needs reset. The card begins with "DONE FOR YOU BY THE SCRIPT" and no longer tells the tester to use Save As, Add Layer, File Explorer, the console to load a layer, or a long typed path. The runner asks for this through `results/SETUP_REQUEST.json` (the watcher answers in `SETUP_DONE.json`); while the autopilot runs, `results/AUTOPILOT_MODE` tells the watcher to set a row up only on request. The Claude app tester has no harness, so the watcher picks the next row itself, keeps its card at `C:\\rc21test\\CARD.md` and takes the result as one line in `C:\\rc21test\\RESULT.txt` (`STATUS | note | what you did and saw`). After a row the script lists the files it made (name, size, first bytes) into `results/evidence/<row>/files_made.txt`. To repeat one row (for example after the connection was switched) write its code or id into `<package>\\results\\REDO_ROW.txt` (for example `B5`): the watcher drops that row's old result line, forgets its evidence, sets it up again and rewrites `C:\\rc21test\\CARD.md`, whatever state it is in. In the QGIS console: `open(r'<package>\\results\\REDO_ROW.txt','w').write('B5')`; from PowerShell: `Set-Content <package>\\results\\REDO_ROW.txt B5`. Not verified on Windows: see the status log of PLAN-093.

## Trust, unchanged
A PASS is VERIFIED only with the watcher's window picture and layer table (and, for a model row, the plugin's own tool record). The harness never upgrades a result: a PASS whose evidence is missing gets one clean retry with a fresh QGIS, and if it is still unsupported the report says UNSUPPORTED. Policy of 2026-12-16 (Alaa): CI-live evidence counts as verified for rows that check a tool, not for rows about the model's choices or how a page looks; the autopilot runs the rows that need a model or an eye.

## Not verified (said plainly)
Everything is tested offline with fakes (`tests/test_autopilot.py`): the failure rules, the consent guard, QGIS control, the CLI driver against fake processes (live usage limit, early finish, idle, timeout, QGIS crash), and the whole runner against a fake package. No real desktop, no Windows, no real Codex or Gemini run has happened from the cloud session, so the first real run is the check: the Win32 window list, how well each CLI does the cards on a real screen, and the exact CLI flags (`selftest` checks the flags against `--help`). See PLAN-085.

## Windows PowerShell and the newest CLI (2026-12-17)
The tester calls the harness tools as `tool <name> --set key=value --set key2="text"`; PowerShell 5.1 strips the inner quotes of `--json '{...}'`, so JSON on the command line is no longer used (`--json-file PATH` and `--json -` still work). The selftest lists every `codex` on PATH, uses the newest, and says which others it ignored; point to one with `--codex-path PATH` or the `AUTOPILOT_CODEX` variable (same for gemini). Codex's flags are checked in `codex exec --help`.
