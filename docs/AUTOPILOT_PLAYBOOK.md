# Autopilot troubleshooting playbook

Generated from `docs/autopilot_playbook.json` by `python tools/run_autopilot.py playbook`; edit the JSON, not this file. Each row says what the harness does by itself, what the tester model is told to do on screen, and the only cases that need a person.

## Provider quota or usage limit reached (`usage_limit`)

- **Symptom:** A message in the CLI output such as 'usage limit', 'RESOURCE_EXHAUSTED', 'exhausted your capacity', 'quota will reset after 3h12m', 'try again at 3:45 PM' (the Codex agent hit this in the 2026-12-15 run).
- **How it is detected:** The CLI output is watched while it runs (so a CLI that would retry for an hour is stopped at once) and classified by failures.classify after it exits; the reset time is parsed when the message has one.
- **Harness does:** Marks that provider unavailable until the reset time (default one hour), switches to the next provider in the chain and runs the same row again. If every provider is out, waits when the reset is within --max-wait (default 2 h), otherwise writes results/autopilot/PARKED.txt and exits with code 75; running the same command later resumes at the same row.
- **Agent does:** Nothing: the CLI is stopped and the next one takes the row.
- **Owner:** Only if both CLIs are out for longer than --max-wait: run the same command again after the reset time.

## Too many requests per minute (`rate_limit`)

- **Symptom:** '429', 'too many requests', 'rate limited' in the CLI output without a quota message.
- **How it is detected:** classify -> rate_limit.
- **Harness does:** Waits (5 s, 10 s, 20 s ... up to 120 s, with jitter) and runs the row again with the same CLI up to 6 times, then fails over to the other CLI.
- **Agent does:** Nothing.
- **Owner:** None.

## Provider outage or network failure (`outage`)

- **Symptom:** '503', 'overloaded', connection reset, timeout or DNS failure in the CLI output.
- **How it is detected:** classify -> outage (status first, then words).
- **Harness does:** Waits (10 s up to 300 s with jitter) and runs the row again up to 6 times, then fails over; the failing CLI is held out for a minute so a flapping one is not hammered.
- **Agent does:** Nothing.
- **Owner:** None unless the whole internet connection is down for longer than --max-wait.

## CLI missing or not signed in (`auth`)

- **Symptom:** 'not logged in', 'unauthorized', 401 or 403 in the CLI output, or the CLI is not installed or not on PATH.
- **How it is detected:** classify -> auth.
- **Harness does:** Stops that CLI for the whole run (retrying cannot help) and uses the other one. If no CLI is left the run stops with exit code 3 and says which one.
- **Agent does:** Never enters, reads or searches for a key or password.
- **Owner:** Install the CLI and sign in with its own login once (the harness never handles a key), then run the same command again.

## The CLI refuses an action (`refusal`)

- **Symptom:** The CLI says it cannot or will not do an action (a safety refusal, or a blocked computer-use action).
- **How it is detected:** classify -> refusal.
- **Harness does:** Records the row as SKIP with the refusal as the reason and goes on. It does not look for another way round.
- **Agent does:** Do not retry the action or look for a workaround; record SKIP 'blocked: <action>'.
- **Owner:** None; the report lists every blocked action.

## The CLI rejects its own flags or model (`bad_request`)

- **Symptom:** 'unknown option', 'unrecognized arguments', 'model not found' or a 400 in the CLI output.
- **How it is detected:** classify -> bad_request.
- **Harness does:** Stops the run (every row would fail the same way) and prints the message. Usually a CLI version that changed a flag, or a wrong model name in --codex-args / --gemini-args.
- **Agent does:** Nothing.
- **Owner:** Run AUTOPILOT.bat selftest (it checks each CLI's flags), update the CLI or fix the model name in --codex-args / --gemini-args, and run again.

## QGIS closed or crashed (`qgis_crash`)

- **Symptom:** qgis-bin.exe is no longer running, or the crash handler window (qgiscrashhandler) is on screen.
- **How it is detected:** The harness checks the process and the window titles every few steps and after the attempt.
- **Harness does:** Closes the crash handler, stops QGIS, restores the QGIS settings file and the test files, starts QGIS again with the watcher, waits for 'watcher running', and runs the row again from the start (twice at most, then SKIP 'crashes QGIS').
- **Agent does:** If it notices QGIS is gone, call the qgis tool with action restart, then start the row again from its first step.
- **Owner:** None. A row that crashes QGIS three times is a finding for the report.

## QGIS shows 'Not Responding' (`qgis_hung`)

- **Symptom:** A window title ends with '(Not Responding)'. Some tools legitimately block QGIS for minutes (ingest_osm_features 164 s, a processing algorithm 320 s in the 2026-11-18 run).
- **How it is detected:** Window title check; the harness lets it run up to --hung-limit (default 480 s) because slow rows are normal.
- **Harness does:** While under the limit it tells the agent that waiting is correct. Past the limit it kills and restarts QGIS and runs the row again once; the second time the row is recorded FAIL 'no reply'.
- **Agent does:** Wait, look once a minute, click nothing.
- **Owner:** None.

## A dialog or window is outside the visible screen (`offscreen_dialog`)

- **Symptom:** Less than half of a window is on the screen (a modal dialog that opened on a monitor that is no longer there, or a window dragged away). The agent cannot click it and QGIS ignores everything else.
- **How it is detected:** Win32 window list against the virtual screen rectangle.
- **Harness does:** Moves every such window to the middle of the screen (MoveWindow) and tells the agent. If the same window is off screen again after two moves, restarts QGIS cleanly.
- **Agent does:** If a click does nothing and no dialog is visible, call qgis with action bring_onscreen and take a screenshot.
- **Owner:** None.

## The agent stopped without recording a result (`no_result`)

- **Symptom:** The CLI exited, or was stopped, with no line for the row in RESULTS_GUI.csv.
- **How it is detected:** After the attempt the harness looks for the row's line.
- **Harness does:** Restarts QGIS cleanly and gives a fresh CLI session one more try, then records SKIP 'agent did not finish' with the last words of the CLI output.
- **Agent does:** Always finish with record_result, even SKIP or FAIL with the reason.
- **Owner:** None.

## A result line but no evidence (`no_evidence`)

- **Symptom:** The watcher never wrote 'evidence taken for <row>' within 90 s, or the report would grade the PASS UNSUPPORTED (no window picture, no layer table, no plugin tool record for a model row).
- **How it is detected:** wait_for_evidence plus the same judge() the report uses.
- **Harness does:** Takes the row's line out (kept in results/autopilot/attempts.jsonl), restarts QGIS cleanly so the watcher starts fresh, and runs the row again once. If the second attempt is also unsupported the line stays and the report shows UNSUPPORTED: a PASS is never upgraded.
- **Agent does:** Save the project into results/outputs/<row> before the first request (the plugin writes its tool record next to a saved project) and wait for the watcher after record_result.
- **Owner:** If watcher.log has 'START-UP FAILED', send results/watcher_errors.txt.

## Left-over state from an earlier row (`contaminated`)

- **Symptom:** A test file differs from the package's SHA-256 list, an evidence folder sits inside 3_test_files, the QGIS settings differ from the start of the run, or a project from an earlier row is open.
- **How it is detected:** verify_inputs before every row; settings file compared with the copy taken at the start; QGIS is restarted after any row that did not PASS, after rows that change settings, every 4 rows, and after 2 model rows.
- **Harness does:** Restores changed files from the pristine copy (results/autopilot/pristine), puts the QGIS settings file back, restarts QGIS, gives the row its own copy of the test files.
- **Agent does:** Use make_work_copy when the card says to work on a copy; never edit 3_test_files.
- **Owner:** None.

## The CLI repeats itself or goes silent (`agent_stuck`)

- **Symptom:** No output from the CLI for 15 minutes (it prints progress during any real screen work).
- **How it is detected:** Idle watchdog on the CLI output file.
- **Harness does:** Kills the CLI and its helper processes, restarts QGIS cleanly and tries a fresh session once, then records SKIP 'agent stuck'.
- **Agent does:** If an action does not change the screen twice, try something else once, then record SKIP with the reason.
- **Owner:** None.

## The row ran past its time budget (`timeout`)

- **Symptom:** Wall clock over 25 minutes for the attempt (75 for download rows).
- **How it is detected:** Wall-clock check every few seconds while the CLI runs.
- **Harness does:** As agent_stuck.
- **Agent does:** Same.
- **Owner:** None.

## Anything not recognised (`unknown`)

- **Symptom:** An error whose text matches no rule.
- **How it is detected:** classify -> unknown.
- **Harness does:** Retries once after a short wait, then records SKIP with the error text. The error is in results/autopilot/state.json for the next version of the rules.
- **Agent does:** Nothing.
- **Owner:** Send results/autopilot/state.json if the same unknown error repeats.

