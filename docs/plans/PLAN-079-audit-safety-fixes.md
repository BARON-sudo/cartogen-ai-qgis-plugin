# PLAN-079: Close three safety findings of the 2026-12-10 audit (AUD-25, AUD-27, AUD-28)

Status: in progress

## Goal
After this, the model cannot approve its own undo or HEC-RAS overwrite, a model-written script cannot reach QGIS's own network, file-writing, settings or credential classes, and `find_broken_layers` no longer sends a stored password or a protected layer's path to the model or to an MCP client. Findings and evidence: `docs/AUDIT_2026-12-10.md`; bug tracker BUG-2026-12-10-3, -5 and -6. Owner chose "all five confirmed" on 2026-12-10; AUD-26 and AUD-29 have their own plans (PLAN-080, PLAN-081).

## Scope
In: (1) drop `confirmed` from the hand-written schemas of `undo_last_operation` and `export_hecras_geometry`, plus a repository-wide test that no schema advertises an argument in `registry.UNADVERTISED_ARGUMENTS`; (2) add QgsBlockingNetworkRequest, QgsNetworkAccessManager, QgsFileDownloader, the QgsNetworkContentFetcher family, QgsVectorFileWriter, QgsRasterFileWriter, QgsZipUtils, QgsFileUtils, QgsSettings, QgsAuthManager and QgsPythonRunner to the script validator's blocked names; (3) `find_broken_layers` masks passwords and keys in each source, and names a RESTRICTED or SENSITIVE layer (own tag, inherited, or unknown ancestry) without its source.
Out: redacting every tool result centrally (a larger change, not asked for); an allow-list for scripts (the standing question in `docs/EXECUTE_PYQGIS_SCRIPT_ISOLATION_SCOPE_2026-09-24.md`); the database-write gap in the script worker (PLAN-080).

## Acceptance
1. Offline: a model-sent `{"confirmed": true}` to `undo_last_operation` returns PREVIEW_REQUIRED and removes nothing; the person's Confirm still runs it.
2. Offline: each blocked QGIS name is refused as an import and as an attribute; an ordinary layer script still passes.
3. Offline: `find_broken_layers` over a broken PostGIS layer with `password='...'`, a RESTRICTED layer, a layer derived from a SENSITIVE one, and a failing protection lookup sends no password and no protected path; an open broken file layer still shows its path.
4. Hand (owner, Windows): ask "undo that" after a buffer; the card must appear. Run "find broken layers" with a moved PostGIS layer whose URI holds a password; the reply must not show it.

## Guard tests
- tests/test_audit_2026_12_10_fixes.py::TestNoSchemaAdvertisesConfirmed::test_no_tool_schema_offers_an_unadvertised_argument
- tests/test_audit_2026_12_10_fixes.py::TestModelCannotSelfApproveUndo::test_a_model_sent_confirmed_still_gets_the_card
- tests/test_audit_2026_12_10_fixes.py::TestModelCannotSelfApproveUndo::test_the_persons_confirm_still_runs_the_undo
- tests/test_audit_2026_12_10_fixes.py::TestScriptValidatorBlocksQgisCapabilityClasses::test_each_name_is_refused_as_an_import
- tests/test_audit_2026_12_10_fixes.py::TestScriptValidatorBlocksQgisCapabilityClasses::test_an_ordinary_layer_script_still_passes
- tests/test_audit_2026_12_10_fixes.py::TestFindBrokenLayersSendsNoSecretOrProtectedPath::test_a_database_password_is_masked
- tests/test_audit_2026_12_10_fixes.py::TestFindBrokenLayersSendsNoSecretOrProtectedPath::test_a_restricted_layer_is_named_without_its_path

## Rollback
Revert the pull request. No setting, no data migration. A script that legitimately used one of the newly blocked classes now gets "Blocked import" and should use export_layer or a fetch tool instead.

## Status log
- 2026-12-10: built in one pull request (AUD-25, AUD-27, AUD-28). The new tests fail on main at 1781c43 and pass with the change; full offline suite 7,969 tests OK. Schema snapshot updated for the two removed `confirmed` properties only (a deliberate removal). CI only; not hand-tested.
- 2026-12-10: merged to main as #804 (3fc7653) on the owner's "merge once green"; CI green on the merged head. Awaiting hand row C41-audit-safety on the next candidate; status stays in progress until then.
