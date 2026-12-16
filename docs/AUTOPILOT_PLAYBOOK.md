# Autopilot troubleshooting playbook

Generated from `docs/autopilot_playbook.json` by `python tools/run_autopilot.py playbook`; edit the JSON, not this file. Each row says what the harness does by itself, what the tester model is told to do on screen, and the only cases that need a person.

## Provider quota or usage limit reached (`usage_limit`)

- **Symptom:** HTTP 429 or a message such as 'usage limit', 'RESOURCE_EXHAUSTED', 'credit balance too low', 'try again at 3:45 PM' (the Codex agent hit this in the 2026-12-15 run).
- **How it is detected:** Exception or CLI output classified by failures.classify; the retry-after or reset time is parsed when the message has one.
- **Harness does:** Marks that provider unavailable until the reset time (default one hour), switches to the next provider in the chain and runs the same row again. If every provider is out, waits when the reset is within --max-wait (default 2 h), otherwise writes results/autopilot/PARKED.txt and exits with code 75; running the same command later resumes at the same row.
- **Agent does:** Nothing: the agent never sees it.
- **Owner:** Only if every provider is out for longer than --max-wait: run the same command again after the reset time, or add a provider key.

## Too many requests per minute (`rate_limit`)

- **Symptom:** HTTP 429 without a quota message.
- **How it is detected:** classify -> rate_limit.
- **Harness does:** Waits (5 s, 10 s, 20 s ... up to 120 s, with jitter) and retries the same call up to 6 times, then fails over to the next provider.
- **Agent does:** Nothing.
- **Owner:** None.

## Provider outage or network failure (`outage`)

- **Symptom:** HTTP 500, 502, 503, 529 (overloaded), connection reset, timeout, DNS failure.
- **How it is detected:** classify -> outage (status first, then words).
- **Harness does:** Waits (10 s up to 300 s with jitter) and retries up to 6 times, then fails over; the failing provider is held out for a minute so a flapping one is not hammered.
- **Agent does:** Nothing.
- **Owner:** None unless the whole internet connection is down for longer than --max-wait.

## Key missing, expired or refused (`auth`)

- **Symptom:** HTTP 401 or 403, 'invalid x-api-key', 'not logged in', a CLI that is not installed.
- **How it is detected:** classify -> auth.
- **Harness does:** Stops that provider for the whole run (retrying cannot help) and uses the next one. If no provider is left the run stops with exit code 3 and says which one.
- **Agent does:** Never enters, reads or searches for a key.
- **Owner:** Set ANTHROPIC_API_KEY (or sign in to the CLI) once and run the same command again.

## The model or the desktop app refuses an action (`refusal`)

- **Symptom:** stop_reason 'refusal', or the Claude app says an action is blocked.
- **How it is detected:** classify -> refusal.
- **Harness does:** Records the row as SKIP with the refusal as the reason and goes on. It does not look for another way round.
- **Agent does:** Do not retry the action or look for a workaround; record SKIP 'blocked: <action>'.
- **Owner:** None; the report lists every blocked action.

## The API rejects the request itself (`bad_request`)

- **Symptom:** HTTP 400, 'does not support tool types', an image over the size limit.
- **How it is detected:** classify -> bad_request.
- **Harness does:** Stops the run (every row would fail the same way) and prints the message. Usually a wrong model name or a screenshot that is too large.
- **Agent does:** Nothing.
- **Owner:** Read the message in results/autopilot/state.json, fix the model name or the screen scale (see Windows display settings) and run again.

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

- **Symptom:** The model ended its turn, or the CLI exited, with no line for the row in RESULTS_GUI.csv.
- **How it is detected:** After the attempt the harness looks for the row's line.
- **Harness does:** Restarts QGIS cleanly and gives a fresh agent session one more try, then records SKIP 'agent did not finish' with the last words of the transcript.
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

## The agent repeats itself or runs out of steps (`agent_stuck`)

- **Symptom:** The same action on the same screen 6 times in a row, or 120 model turns with no result.
- **How it is detected:** Screenshot fingerprint plus action signature; step counter.
- **Harness does:** Ends the session, restarts QGIS cleanly and tries a fresh session once, then records SKIP 'agent stuck at <step>'.
- **Agent does:** If an action does not change the screen twice, try something else once, then record SKIP with the reason.
- **Owner:** None.

## The row ran past its time budget (`timeout`)

- **Symptom:** Wall clock over 25 minutes (75 for download rows).
- **How it is detected:** Clock check each turn.
- **Harness does:** As agent_stuck.
- **Agent does:** Same.
- **Owner:** None.

## Anything not recognised (`unknown`)

- **Symptom:** An error whose text matches no rule.
- **How it is detected:** classify -> unknown.
- **Harness does:** Retries once after a short wait, then records SKIP with the error text. The error is in results/autopilot/state.json for the next version of the rules.
- **Agent does:** Nothing.
- **Owner:** Send results/autopilot/state.json if the same unknown error repeats.

