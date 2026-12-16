"""Autopilot: runs the live hand test (the computer-use smoke cards) with no person involved after the one-time grant.

Layout: failures (what went wrong and what to do), state (resume after any stop), consent (the one-time grant and the path guard), qgis_ctl (start, stop, crash, off-screen windows),
contamination (a clean start for every row), agent_tools (the only things the model may do besides use the screen), desktop (mouse, keyboard, screenshots), drivers (Haiku through the
Anthropic API, or the Codex / Gemini CLI as the simulated tester), runner (the loop), report (trust section). Plan: docs/plans/PLAN-085-autopilot-live-hand-test.md.
Status: the logic is tested offline with fakes; nothing here has run against a real desktop, a real QGIS on Windows or the real API (see the plan)."""
