# PLAN-099: QgsField types move from QVariant.Type to QMetaType.Type

Status: done

## Goal
QGIS deprecated `QVariant.Type` for field types in 3.38 (`QgsField(name, QMetaType.Type.X)` and `QgsField.type()`, which returns `QMetaType.Type` in QGIS 4, replace it). The plugin still used the old form at 26 call sites and four by-name lookups, which print deprecation warnings on 4.2 and can break when QGIS drops the shim. Found by the 2026-12-18 code audit (docs: project report CODE_AUDIT_2026-12-18).

## Scope
In: every `QgsField(...)` constructor, every `field.type() == QVariant.X` test and every by-name type lookup in `src/` now go through `core/field_types.py` (`field_type(word)`, `has_type(field, word)`) or use `QMetaType.Type` directly; the isolated script worker also offers `QMetaType` (it still offers `QVariant`, because scripts a person wrote may use it).
Out: test files that build layers with `QVariant` (test code, works on 4.2.2).

## Acceptance
Offline: `tests/test_field_types.py` (mapping, and a guard that fails if `QVariant.<Type>` returns to shipped code), the unit tests whose stubs were moved to `QMetaType`. CI-live (4.2.2 and 4.4.0): `test_edit_session_live`, the field-adding and type-checking live tests.

## Guard tests
tests/test_field_types.py, tests/test_edit_session_live.py, tests/test_schema_contracts.py

## Rollback
Revert the pull request.

## Status log
- 2026-12-18: code and unit tests moved; CI result recorded on the pull request.
- 2026-12-19: merged as PR 869 with Linux, Windows and live QGIS 4.2.2 and 4.4.0 green (one 4.2.2 run aborted in an unrelated render-concurrency test, a known heap-corruption bug, and passed on its single re-run).
