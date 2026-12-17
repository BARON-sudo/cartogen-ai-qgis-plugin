# Testing, CI and the autopilot test runner

How the plugin is checked, what each check proves, and what still needs a person.

## Offline test suite
No QGIS needed. Every module that touches `qgis.core` degrades gracefully through its own `QGIS_AVAILABLE` guard, so the suite runs on any machine:

```bash
python -m unittest discover -s tests -t . -p "test_*.py" -v
```
`-t .` matters: without it the `src/` bootstrap in `tests/__init__.py` never runs. Regenerate generated docs after changing a tool: `python docs/generate_tools_reference.py` and `python docs/generate_tools_by_task.py`. Build the release zip with `python plugin_upload.py`.

## Continuous integration
Every push and pull request runs, on GitHub Actions: the offline suite (Ubuntu and Windows, Python 3.10 and 3.11), `ruff`, `mypy`, a secret scan, a release-zip packaging check, and **`qgis-live-tests`**, which runs the `*_live.py` modules (Qt widgets, layouts, tool calls against real QGIS objects) inside pinned official QGIS Docker images. A tool result read back from a real QGIS object in that job counts as verified for rows that check a tool. It does **not** count for rows about a model's choices or how a page looks.

## Before you push
`python tools/ledger_guard.py` (the feature ledger in `docs/FEATURE_LEDGER.json` names each feature's source files and guard tests) and `tools/local_ci.sh --offline`. Behaviour changes need a plan in `docs/plans/` and a regression test; see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Smoke and hand tests
Things only a real session can show (a page's look, a model's choice, a Windows install) are run from the smoke package: [RELEASE_SMOKE_TEST.md](RELEASE_SMOKE_TEST.md), [LEAN_HAND_TEST_PROTOCOL.md](LEAN_HAND_TEST_PROTOCOL.md), [HUMANITARIAN_SMOKE_TEST_PROTOCOL.md](HUMANITARIAN_SMOKE_TEST_PROTOCOL.md). Each run writes evidence folders that `tools/analyze_smoke_run.py` grades as VERIFIED, CLAIMED or UNSUPPORTED, and groups non-passing rows by cause (service down, not saved, screen, card, model wording).

## The autopilot runner
`tools/run_autopilot.py` (shipped in the computer-use package as `AUTOPILOT.bat`) runs the whole live hand test on a real Windows QGIS with no person at the PC. It does each card in turn through the **Codex CLI** or the **Gemini CLI** as the tester (failing over from one to the other), restarts QGIS after any failure, settings row and every 4 rows, grades the evidence with the same judge as the report, and writes `REPORT.md`. Start with `AUTOPILOT.bat selftest`, which checks each installed CLI for the flags the harness uses. Details, recovery rules and the failure playbook: [AUTOPILOT.md](AUTOPILOT.md) and [AUTOPILOT_PLAYBOOK.md](AUTOPILOT_PLAYBOOK.md). Status: built and unit-tested; the first real run on a Windows PC is still to do.

## Headless renders
The layout and dialog images in this documentation are produced headless (QGIS 4.2.3, offscreen Qt) from public data by calling the plugin's own tools; the same approach works in any cloud session, see [CLAUDE.md](../CLAUDE.md) for the palette note for dialogs.
