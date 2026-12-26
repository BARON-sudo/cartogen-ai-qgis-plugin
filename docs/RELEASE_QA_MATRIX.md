# Release QA matrix (R40)

One release candidate is one ZIP, built once by `.github/workflows/release.yml`, and every row below is run against that same file. Record
the ZIP's SHA-256 (from `dist/SHA256.txt`, also in the release notes) at the top of the results, and again in every row's result: a row
run on another file does not count. Built for 1.20.1 (task list phase 5, register A24); nothing here builds or uploads anything.

## Candidate

| Field | Value |
|---|---|
| Version (metadata.txt) | |
| Commit | |
| ZIP SHA-256 | |
| Built by | release.yml run number |

## Matrix

Each row: who runs it, where, and what counts as a pass. Write Pass, Fail (with the evidence file) or Not run (with the reason) in the
result column. A release needs every row Pass, or a Not run the owner has accepted in writing.

| # | Run | Where | Pass when | Result |
|---|---|---|---|---|
| 1 | Install from ZIP on a clean profile with QPIP | Windows 11, QGIS 4.2.x (OSGeo4W or standalone) | QPIP offers requirements.txt, installs it, the plugin loads with no dependency notice | |
| 2 | Install from ZIP on a clean profile with QPIP | Linux (Ubuntu 24.04), QGIS 4.2.x | as row 1 | |
| 3 | Manual install with the constraints file | Windows and Linux | `python -m pip install -r requirements.txt -c constraints.txt` with QGIS's own Python succeeds; the notice's command names that Python, not qgis-bin.exe | |
| 4 | Upgrade from 1.18.4 | Windows, a profile that used 1.18.4 with chat history, notes and connections | settings, connections, notes and saved chats are all there after the upgrade; no error in the log | |
| 5 | QGIS 4.4 | Linux CI (QGIS live tests 4.4.0) and one Windows hand run | CI job green on the candidate commit; the hand run loads and answers one request | |
| 6 | macOS | macOS 14 or later, QGIS 4.2.x | plugin loads; one request with a local model; one PDF export | |
| 7 | A live model | one free or local model (Ollama) and one cloud model | smoke row C48 step 1 (a claim with no tool gets the warning) and one full analysis request each | |
| 8 | Full tool matrix | Linux CI | the QGIS live tests job (every tool, `tests/test_every_tool_live.py`) green on the candidate commit | |
| 9 | Hand rows for 1.20.1 | Windows | smoke rows C45, C46, C47 and C48 all Pass | |
| 10 | Unload and exit | Windows and Linux | Plugins > Manage: untick and tick again twice, then quit QGIS after a save: no crash, no "Python error" dialog, QGIS exits (R33, R34) | |
| 11 | Offline dashboard | any | an exported dashboard opened with the network off (R36; not done in 1.20.1 unless the owner decides it) | |
| 12 | plugins.qgis.org checks | the upload page's validator | the ZIP passes the directory's automatic checks (Bandit, secrets, QGIS 4 enums) | |

## After the matrix

The owner uploads the same ZIP (same SHA-256) to plugins.qgis.org and attaches it to the GitHub release. A rebuilt ZIP restarts the matrix.
