# Autopilot: the live hand test with no person at the PC

Written 2026-12-16 for PLAN-085. Code: `tools/autopilot/`, entry point `tools/run_autopilot.py` (shipped in the computer-use package as `AUTOPILOT.bat`). Failure handling: [AUTOPILOT_PLAYBOOK.md](AUTOPILOT_PLAYBOOK.md).

## What it does
It runs every row of the computer-use smoke package (`cards.json`, 91 rows, about 60 for an agent) one at a time, on the real Windows QGIS, and writes the result lines and evidence that `tools/analyze_smoke_run.py` already grades (VERIFIED, CLAIMED, UNSUPPORTED). The only human step is the one-time grant. It builds on the existing parts and replaces none of them: the cards, the in-QGIS watcher (`tools/smoke_watch.py`), `prepare_run`, `verify_inputs`, `request_costs` and the report are used as they are.

```
run_autopilot.py run
  preflight: grant present? test files as built? pristine copies taken, QGIS settings copied, QGIS started, "watcher running"?
  loop, one row at a time
    clean state (restart QGIS after a non-PASS, a settings row, every 4 rows; restore test files and settings)
    pick the first healthy tester in the failover chain  haiku -> codex -> gemini
    tester does the card on the screen; harness tools do files, copies, QGIS control and the result line
    wait for the watcher's "evidence taken for <row>", then grade it with the same judge() as the report
    any failure -> failures.classify -> failures.decide -> retry / failover / restart / fix screen / skip / park / stop
  report: REPORT.md + an "Autopilot" section (attempts, causes, recoveries)
```

## Who the tester is
- **Claude Haiku 5.5 (`claude-haiku-5-5`)** through the Anthropic API with the computer toolset `computer_toolset_20260801` (GA, no beta header). The harness executes every mouse, key and screenshot action (`desktop.py`, pyautogui plus Pillow), so the Claude app's per-app permission prompts and its "click only in a terminal" limits do not apply. The model also gets a few harness tools: `read_card`, `fs_read`, `fs_write`, `fs_list`, `make_work_copy`, `qgis` (status, bring_onscreen, restart) and `record_result`. It never writes `RESULTS_GUI.csv`: `record_result` does, with real timings and its own `observations.txt`, so a malformed line cannot happen and a PASS without a real observation is refused.
- **Codex CLI or Gemini CLI** as the simulated human tester: used as a fallback in the chain, or alone with `--providers codex`. They bring their own computer-use skill and reach the harness tools by running `run_autopilot.py tool <name> --json ...`. Command lines are in `drivers.CliDriver.TEMPLATES`, taken from the documented flags (`codex exec --sandbox danger-full-access`, `gemini --yolo --prompt`); `selftest` shows whether the CLIs are installed. A usage limit in their output (the 2026-12-15 Codex failure) is read by the same classifier and moves the run to the next tester.

## The grant, and what it covers
`AUTOPILOT.bat grant --yes` writes `results/AUTOPILOT_CONSENT.json`: read and write inside this package folder, read and start the installed QGIS, 48 hours by default. The run refuses to start without a current grant for this exact folder. File tools go through `PathGuard` (symlinks and `..` resolved, key and token file names always refused). Typing a key-like string is refused by the desktop layer too. This is the "full access to the test directory and the local QGIS" Alaa asked for, with the secrets carved out.

## First run on the PC (everything that needs you, once)
1. Python 3.10+ with the `py` launcher, then `AUTOPILOT_SETUP.bat` (installs `anthropic pyautogui pillow` into a private venv).
2. **An Anthropic API key in your own shell** (`setx ANTHROPIC_API_KEY ...`, new window). The agent never reads it. Optional fallbacks: the `codex` and/or `gemini` CLI installed and signed in.
3. Windows display at 100 percent scale, one monitor, sleep off (as in the package README).
4. `AUTOPILOT.bat selftest --ping`, then `AUTOPILOT.bat grant --yes`, then a two-row trial `AUTOPILOT.bat run --only A1-layout-script,A2-settings-connections`, then `AUTOPILOT.bat run`.
After that, nobody has to be there. If a quota runs out for longer than `--max-wait` the run parks (exit 75, `results/autopilot/PARKED.txt`); run the same command later and it resumes at the same row. `AUTOPILOT.bat status` shows attempts and failure causes.

## Trust, unchanged
A PASS is VERIFIED only with the watcher's window picture and layer table (and, for a model row, the plugin's own tool record). The harness never upgrades a result: a PASS whose evidence is missing gets one clean retry with a fresh QGIS, and if it is still unsupported the report says UNSUPPORTED. Policy of 2026-12-16 (Alaa): CI-live evidence counts as verified for rows that check a tool, not for rows about the model's choices or how a page looks; the autopilot runs the rows that need a model or an eye.

## Not verified (said plainly)
Everything is tested offline with fakes (`tests/test_autopilot.py`): the failure rules, the consent guard, QGIS control, the Haiku loop against a scripted client, and the whole runner against a fake package. No real API call, no real desktop, no Windows, no real Codex or Gemini run has happened from the cloud session, so the first real run is the check: pyautogui coordinate scaling on the actual display, the Win32 window list, how well Haiku 5.5 does the cards, and the exact CLI flags. See PLAN-085.
