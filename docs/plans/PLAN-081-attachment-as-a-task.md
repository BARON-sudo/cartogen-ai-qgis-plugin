# PLAN-081: Attaching a file runs as a normal request, never beside another (AUD-29)

Status: in progress

## Goal
After this, attaching a file while a reply is running is refused with a plain line instead of starting a second agent turn on the same agent. The analysis of an attached file holds Send off and Stop on while it runs, and Stop ends it. Audit 2026-12-10, AUD-29, BUG-2026-12-10-7. The owner chose "all five confirmed" on 2026-12-10.

## Scope
In: `core/ui/chat_input_controller.py`: `attach_file` checks for a request in flight before opening the file dialog; the new `start_attachment` runs the read and analysis through `task_runner.run_background_call` as the widget's `_active_task`, passes `should_stop` to `agent.run`, and restores Send and Stop when it ends. The chat widget's thin delegators pass `should_stop` through.
Out: the image branch, which makes one direct `client.complete` call and has no loop to stop (it still runs inside the task, so it is serialised); queueing an attachment for later (refusing is simpler and matches send_message).

## Acceptance
1. CI-live (QGIS docker): with `_active_task` set, `start_attachment` starts nothing, says another request is running, and leaves the agent's history empty.
2. CI-live: a started attachment is the `_active_task`, with Send disabled and Stop enabled. Once it is done, both are restored, the reply is shown, and `agent.run` received a callable `should_stop`.
3. Hand (owner, Windows): send a long request, then press Attach. A line should say another request is running. Then attach a PDF and press Stop while it is analysed. The analysis should end.

## Guard tests
- tests/test_chat_widget_live.py::TestChatWidgetLive::test_an_attachment_is_refused_while_another_request_runs
- tests/test_chat_widget_live.py::TestChatWidgetLive::test_an_attachment_runs_as_the_active_task_with_stop

## Rollback
Revert the pull request. No setting or stored data change.

## Status log
- 2026-12-10: built. The two live tests run in the QGIS docker job (they are skipped offline here). The offline suite and ruff pass. CI only; not hand-tested.
- 2026-12-10: merged to main as #806 (34ce896) on the owner's "merge once green"; CI green on the merged head. Awaiting hand row C43-attach-while-busy on the next candidate; status stays in progress until then.
