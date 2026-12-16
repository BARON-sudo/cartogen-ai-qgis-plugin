# PLAN-088: Two or more CLI accounts in one chat, with smart routing

Status: in progress

## Goal
Alaa asked (2026-12-16) to use two CLI accounts in the same chat, with smart routing and priority, so replies come faster without losing quality. After this, the `router_cli` provider exists in the agent: its backends setting (`cartogen_ai/router_cli_path`) lists CLIs in priority order, e.g. `claude_cli; claude_cli@/path/to/second/login; codex_cli`. It is NOT yet selectable in Settings (see Scope).

## Scope
In: `providers/router.py` (`RouterProvider`, spec parser, error classifier), a per-account login folder for Claude Code (`CLAUDE_CONFIG_DIR`) and Codex (`CODEX_HOME`) in `_CliClient`, the orchestrator wiring, (no catalog entry).
Out: the Settings window entry (the connections dialog runs program detection, sign-in and consent for every CLI-group entry and would need router-specific handling; it cannot be exercised without live QGIS, so it is held for the next release), asking two backends at once and merging answers; a dedicated multi-row settings UI (the one text field is used); agy second accounts (no documented switch, refused); per-backend models beyond each CLI's own page.

Routing: complex requests go by priority (quality never rests on a speed measurement), equal priority shares load by calls in flight then latency; simple requests go to the clearly fastest measured backend (15 percent margin, unmeasured sampled first); a tool loop stays with the backend that made the previous call; quota, sign-in, timeout, missing program or crash puts a backend in cool-down and repeats the whole call on the next one with identical history; Stop never fails over. `mode=priority` turns speed and load off.

## Acceptance
Offline (`tests/test_cli_router.py`, fake backends): each rule above, plus failover on identical history, cool-down skip and recovery, all-cooling still tries, and env variable set only for the right CLI with API keys still scrubbed. NOT verified: real signed-in CLIs, that two logins really stay separate through the folder variables, latency behaviour on real prompts. Needs a hand test by an owner with two accounts.

## Guard tests
`tests/test_cli_router.py`, `tests/test_connections_window.py::TestGeminiCliIsGone::test_no_gemini_cli_in_the_provider_tables_or_the_settings_keys` (ledger entry `cli-router`).

## Rollback
Leave the provider unselected (it exists only behind the experimental-CLI switch), or revert the PR; the only change to existing CLI paths is the env passed to `run_cli`, which equals the old default when no folder is set.

## Status log
- 2026-12-16: built and unit-tested offline. Integrity audit: found the Settings entry unsafe to ship unverified (every CLI-group page runs detection, consent and sign-in keyed on the three known CLIs), so the entry was removed and the router is held dormant for the next release. Next step: a router page in the connections dialog plus a CI-live test.
