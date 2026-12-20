# PLAN-082: No tool runs inside another; a stopped MCP server runs nothing (AUD-30, AUD-31, AUD-32)

Status: in progress

## Goal
After this:
- A queued call (a chat turn's next tool, or an MCP request) never runs in the middle of another GUI-thread tool's slice pump or nested event loop, and never while the MCP approval dialog is open. It gets a retryable BUSY answer instead.
- A layer removed while a tool is reading it stops the tool with a plain message.
- An MCP request queued just before Stop does not run after it.

Audit 2026-12-10: AUD-30, AUD-31, AUD-32 (BUG-2026-12-10-8, -9, -10). The owner asked for these in the project chat on 2026-12-10, after the five confirmed fixes.

## Scope
In:
- New leaf module `core/reentry.py`, a GUI-thread depth counter.
- These places mark themselves as nested: `_chunked._default_pump`, the two `QEventLoop.exec()` waits and the repaint pump in `_background_processing.py`, and the MCP approval in `McpServer._ask`.
- `ToolDispatcher`'s two slots refuse with `reentry.busy_result()` while nested.
- `_chunked.features` watches the layer's `willBeDeleted` signal and raises `LayerRemovedError`, a subclass of the Stop error, on the next slice.
- `McpServer` checks, on the GUI thread, that it is still running before it runs a queued call.

Out:
- `net.py`'s event loops. They run on whichever thread makes the request, and the GUI-thread case is a short metadata call.
- The confirmation card clicked during a pump. The card is user input, and the slice pump must keep user input so Stop works. A card's Apply goes through `execute_confirmed` directly, not the dispatcher, so it is still not guarded. This is recorded as open.
- Retrying a BUSY call automatically. The model or the MCP client retries.

## Acceptance
1. Offline: a dispatcher call made while nested returns BUSY and does not reach the agent. The slice pump runs `processEvents` inside nested. Removing the layer in the middle of a loop raises with the layer's name and drops the signal connection. Stop still works. The approval runs inside nested. A call made after `stop()` returns STOPPED and does not run.
2. CI-live: the existing live suites (chunked, MCP, chat widget, background processing) still pass. In those, the counter is only ever raised on the GUI thread.
3. Hand (owner, Windows): start a long attribute loop (for example statistics on a 500,000-feature layer) and remove that layer from the Layers panel. The reply should say the layer was removed, and QGIS should not crash.

## Guard tests
- tests/test_audit_2026_12_10_reentry.py::TestDispatcherRefusesANestedCall::test_a_chat_tool_arriving_while_another_tool_pumps_is_refused
- tests/test_audit_2026_12_10_reentry.py::TestDispatcherRefusesANestedCall::test_an_mcp_call_arriving_while_another_tool_pumps_is_refused
- tests/test_audit_2026_12_10_reentry.py::TestTheSlicePumpIsMarked::test_default_pump_runs_process_events_inside_nested
- tests/test_audit_2026_12_10_reentry.py::TestARemovedLayerStopsTheLoop::test_removing_the_layer_mid_loop_raises_with_its_name
- tests/test_audit_2026_12_10_reentry.py::TestMcpApprovalAndStop::test_the_approval_dialog_is_marked_nested
- tests/test_audit_2026_12_10_reentry.py::TestMcpApprovalAndStop::test_a_call_queued_before_stop_does_not_run_after_it
- tests/test_chunked_layer_removed_live.py::TestRemovingALayerMidRead::test_field_statistics_stops_with_the_layer_name_and_qgis_survives

## Rollback
Revert the pull request. No setting and no stored data change.

## Status log
- 2026-12-10: built. 11 offline tests that fail on main at 1781c43; the full offline suite passes; ruff is clean. CI-live runs with this pull request. Not hand-tested.
- 2026-12-10: merged to main as #807 (9bce539) on the owner's "merge once green"; CI green on the merged head. Awaiting hand row C44-remove-layer-mid-tool on the next candidate; status stays in progress until then.
- 2026-12-10: follow-up BUG-2026-12-10-11. The rc13 test audit removed a 2,000,000-point layer while field_statistics read it in real QGIS 4.2.2 and QGIS crashed: the finally block disconnected the signal of the destroyed layer. Fixed by not disconnecting once willBeDeleted has fired; new live test `tests/test_chunked_layer_removed_live.py` (crashes on main, passes with the fix). Not hand-tested.
