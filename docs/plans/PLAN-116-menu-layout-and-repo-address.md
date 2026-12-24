# PLAN-116: a grouped Plugins > Cartogen AI menu, and the repository's new address

Status: in progress

## Goal
The owner moved the repository to `BARON-sudo/cartogen-ai-qgis-plugin` on 2026-12-24 and asked for the new address everywhere in the plugin and its GitHub
documentation, and for the plugin's menu to be organized. Afterwards the plugin directory page (homepage, tracker, repository), the README badges and links, the issue
templates, SECURITY.md, the wiki and the documentation site all point at the new address, and Plugins > Cartogen AI reads as groups instead of the order entries were
added in over time.

## Scope
In: every current link and repository name in `metadata.txt` (homepage, tracker, repository), README, SECURITY.md, CODE_OF_CONDUCT.md, the issue-template
config, the wiki and site builders (`site/build.py`, `site/build_wiki.py`, `site/wiki-home.md`, `site/content/`), CLAUDE.md, the release plan and the live-smoke
failure protocol. The menu in `plugin_main.py`, top to bottom:

    Cartogen AI                 (panel toggle, also the toolbar button)
    ----
    Connections...
    Settings...                 (QGIS options icon)
    ----
    Open workflow file...       (QGIS open-file icon)
    MCP server (local)...       (ticked while the server runs)
    ----
    Help                        (QGIS help icon)

Labels are unchanged, so Help, the docs, the translations and the hand-test rows that name them stay correct. Every entry that existed is still there.

Out: frozen history keeps the old address on purpose (CHANGELOG past entries, the `metadata.txt` changelog, the 1.16.1 "What's new" line, `docs/archive/`, dated
reports, tracker entries and smoke logs; CLAUDE.md's editions note says so). Local folder names such as `C:\http-solution\...` in old logs are paths, not links.
The HTTP-Solution company name in `service/` is a name, not an address. No version bump and no release zip: whether this ships as 1.20.1 or a rebuilt 1.20.0 is the
owner's call. Repository settings (Pages, wiki first page, branch protection) are not changed here.

## Acceptance
Offline: no `github.com/http-solution/cartogen-ai-qgis-plugin` link is left outside frozen history; `tests/test_metadata_parses.py` reads the new homepage;
`tests/test_plugin_menu_layout.py` reads the menu order from source. CI-live (QGIS 4.2.2): the real actions come out in the order above with the three dividers, unload
leaves no entry behind, and a declined MCP start leaves the entry unticked. Hand test (full smoke row A4-plugin-menu): open Plugins > Cartogen AI in QGIS on Windows and see the groups and icons;
after a plugin reload there is one Cartogen AI submenu, not two and not an empty one.

## Guard tests
`tests/test_plugin_menu_layout.py::TestMenuLayout::test_the_menu_is_grouped_in_the_agreed_order`,
`tests/test_plugin_menu_layout.py::TestMenuLayout::test_dividers_are_removed_before_the_entries_so_qgis_can_drop_the_empty_submenu`,
`tests/test_plugin_menu_layout.py::TestMenuLayout::test_the_mcp_entry_is_ticked_only_while_the_server_runs`,
`tests/test_plugin_main_live.py::TestPluginMainLifecycleLive::test_the_menu_is_grouped_and_unload_leaves_nothing_behind`,
`tests/test_plugin_main_live.py::TestPluginMainLifecycleLive::test_a_declined_mcp_start_leaves_the_menu_entry_unticked`,
`tests/test_metadata_parses.py` (homepage).

## Rollback
Revert the pull request. The old address still works while GitHub redirects it; the menu goes back to its previous order with no dividers or icons.

## Status log
- 2026-12-24: address change and grouped menu built on branch `claude/baron-sudo-repo-and-menu`; offline tests pass, live tests run in CI; not yet seen in QGIS on Windows.
- 2026-12-24: the owner chose to fold this into a rebuilt 1.20.0 rather than a 1.20.1; the 1.20.0 notes list it as "A grouped menu and the new repository address".
