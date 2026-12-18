# PLAN-094: fixes for the plugin bugs the rc21 PC run found

Status: in progress

## Goal
The rc21 computer-use run on the PC (2026-12-17/18) showed four real plugin defects. After this plan: a large boundary download always waits for the person's Apply card even when the server answers HEAD badly (C28); a file loaded from HDX keeps its licence, publisher and dates in the layer's own QGIS metadata and no HDX file address reaches the reply or an error (C30); a question about whether open data exists, with no place named, is answered instead of answered with a question, and an incident-level security dataset (attacks on aid workers or health care) waits for an Apply card instead of being loaded and plotted at once (C34); a blank final reply after tools ran is asked for once more instead of ending the turn with no answer (C26, request 11).

## Scope
In: `humanitarian_tools._content_length` (ranged-GET fallback), `hdx_resource_tool` (layer metadata, address scrub, incident card), `search_hdx_datasets` (no HDX file URLs in its result), `find_hdx_security_datasets` (description and no-country note), `agent_orchestrator` (one blank-answer nudge).
Out: the cause of C28 on the PC was not seen (no plugin log was kept), so the fix closes the one way the code could answer "size unknown"; C26 request 11's cause was not seen either (no transcript), so the fix is a general safety net, not a claim about that request. Nothing about the video recording or the test harness.

## Acceptance
- C28: with the setting at 1 MB, `fetch_geoboundaries` for Yemen ADM2 (5,119,846 bytes) returns an Apply card whether or not HEAD carries Content-Length (offline, `tests/test_download_size_guard.py`). Hand row: C28-large-download-card.
- C30: after `load_hdx_resource`, Layer Properties > Information shows the licence as HDX lists it, the publisher, dates and the dataset page (CI-live: `tests/test_hdx_resource_metadata_live.py`); no reply or error holds the file address (offline, `tests/test_hdx_resource_tool.py`). Hand row: C30-hdx-resource.
- C34: step 3 is answered without asking for an area; step 4 returns a card naming the counts-first handling before the file loads (offline). Hand row: C34-security-finder.
- C26: a blank final message after a tool call gets one request to answer, a second blank ends with the neutral line (offline, `tests/test_agent_runner.py`). Hand row: C26-r2-routing request 11.

## Guard tests
tests/test_download_size_guard.py::TestContentLengthProbe, tests/test_hdx_resource_tool.py::TestMainPhaseAndRecord, tests/test_hdx_resource_tool.py::TestIncidentDataWaitsForApply, tests/test_hdx_security_finder.py::TestNoCountryIsNotAReasonToAsk, tests/test_agent_runner.py::TestBlankAnswerAfterToolsIsAskedAgain, tests/test_hdx_resource_metadata_live.py.

## Rollback
Revert the pull request. The incident card can also be passed by the person's Apply, so it never blocks a load for good.

## Status log
- 2026-12-18: written with the four fixes; offline tests and ruff pass (CI only, nothing hand-verified; none of the four causes was seen directly in the PC run's logs).
