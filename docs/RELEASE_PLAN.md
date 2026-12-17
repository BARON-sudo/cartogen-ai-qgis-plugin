# Cartogen AI: Development, Testing, and Release Plan

Repository: https://github.com/http-solution/cartogen-ai-qgis-plugin (public, GPL-2.0)
Current version and stage: 1.20.0 · **release candidate, not published** (every 1.20.0 release so far, rc1 to rc18, is an unpublished draft pre-release; the last published release is cartogen-ai-v1.18.5)
Release approver: the repository owner
Upstream dependency: none. This repository is the single source; it is not a fork or variant of anything. (`.github/workflows/sync-to-private.yml` is an inactive scaffold for a possible future private mirror and has no target.)
Target platform: QGIS 4.2 to 4.99 (Qt 6) only.

This is a living document. The state of each gate is in the ledger at the end; the per-item hand-check list is `docs/RELEASE_1.20_TRACKER.md` (regenerated from its CSV by `tools/release_tracker.py`), and `python tools/release_tracker.py gate` prints every item still blocking.

## 1. Development

- One `main` branch and short-lived branches. A change to behaviour starts from the feature in `docs/FEATURE_LEDGER.json` (its source files and guard tests are the contract), has a plan in `docs/plans/` when it is more than a fix, and lands with a regression test (CONTRIBUTING.md section 10).
- Pull requests merge when the `tests` workflow is green: offline test suite (Ubuntu and Windows, Python 3.10 and 3.11), byte-compile, `ruff` at zero violations, `mypy`, release-zip packaging check, gitleaks secret scan, the service-reach check and the live QGIS job (real `QgsApplication` in the pinned official QGIS 4.2.2 image, including the humanitarian golden suite and a plugin load, unload, reload smoke test). Also before pushing: `python tools/ledger_guard.py` and `tools/local_ci.sh --offline`.
- **Merging does not release.** Publishing is the manual `release` workflow (`workflow_dispatch`); it is never triggered by a push.
- **Gap (owner setting): `main` is not a protected branch** (the branch-protection API answers 404). Required checks and a required review are not enforced by GitHub today; they are enforced only by working practice. Turn on branch protection for `main` with the checks named above as required.

## 2. Staging and beta

- A private candidate is a **draft pre-release** made by the `release` workflow. The workflow now **refuses anything but a full 40-character commit SHA** for `ref` and a tag shaped like `cartogen-ai-v1.20.0-rc11`, checks the checkout is that commit, and reads the inputs from the environment, never from the shell text (audit finding AUD-18, 2026-12-09), so a candidate always points at one fixed commit.
- The workflow runs the full offline suite as a gate (a ref whose offline tests fail is never built), builds the zip with `plugin_upload.py`, checks it has the single top-level folder `cartogen_ai_plugin` and the version in `metadata.txt`, writes `SHA256.txt` and uploads both as the draft's assets and as a workflow artifact. Record the run link, the SHA and the checksum in the ledger below.
- Test environments: (a) headless, real QGIS 4.2.2 on Linux (the CI live job); (b) **QGIS 4.2.3 on Windows with the candidate zip**: the hand sheets in `docs/RELEASE_SMOKE_TEST.md` and the three end-user scenarios in `docs/RELEASE_LIVE_TEST_SCENARIOS.md` (clean-profile install, upgrade, positive and negative checks, evidence folders).
- Critical workflows to prove end to end: a request in chat becomes a visible plan and real layers with an evidence record; a request that needs a web service (HDX, HAPI, USGS, Copernicus EMS) loads a layer with its source, date and licence named; the sensitive-layer gate stops a protected layer leaving the machine; print layouts and exports; the watershed chain (DEM, delineation, stream network, second-surface check) with its warnings shown.
- Clean install, in-place upgrade and rollback are tested on Windows with the candidate zip (below).

## 3. Release candidate

- After beta passes, freeze: no change to the candidate zip. A fix means a new candidate number and a repeat of every affected check.
- **Signing: not applicable.** QGIS plugin zips are not code-signed; users install them from ZIP or from plugins.qgis.org, which has its own review. Integrity is by the SHA-256 in the release notes and the `SHA256.txt` asset. Verify the checksum of the downloaded zip against it before the hand tests, and test that exact file.
- A required check that is failed, pending, not run, or simulation only blocks the release. The headless Linux jobs are real QGIS but **are not a Windows desktop session**: they do not replace the hand sheets. Not-applicable checks are recorded with the reason (signing above).
- Known limitations that ship (disclosed in the release notes, not blockers): hydrology results are screening-grade and the tool says so (tracker R-16); hydraulics validation against an independent model is deferred (R-17); Overpass and Geofabrik could not be tested from the cloud sandbox.

## 4. Production and follow-up

- After the approver signs off, **publish the draft that was tested** (Releases page, Edit, Publish). Do not rebuild: the published asset is the tested zip, with the same checksum. If the zip changes, it is a new candidate.
- Publish: the release notes (they come from `src/cartogen_ai/core/release_notes.py`, which `tests/test_release_docs_in_sync.py` keeps equal to `metadata.txt`, README and CHANGELOG), and upload to plugins.qgis.org only if the owner wants it (tracker M-OWN-12).
- Confirm production health: a clean install of the published zip loads, the Help text shows the new version, one working provider answers a request.
- **Rollback target:** the previous published release, `cartogen-ai-v1.18.5`. Rollback is "disable the plugin, install the previous zip over it, restart QGIS". The expectation is that settings and project data are kept; that is **not yet verified** against 1.20.0 (see the ledger).

## Versioning

- `version=` in `metadata.txt` is `MAJOR.MINOR.PATCH` (patch: fixes; minor: backward-compatible features; major: breaking). A version bump also updates the in-plugin Help, the README "What's new" and counts, and the CHANGELOG (CONTRIBUTING.md section 8; enforced by `tests/test_release_docs_in_sync.py`).
- **Candidates are tagged `cartogen-ai-v<version>-rc<N>`** (for example `cartogen-ai-v1.20.0-rc10`), each a draft pre-release; a number is never reused. This replaces the template's `-dev.N` / `-beta.N` / `-rc.N` forms: a private beta is simply a draft rc shared with testers, and work in progress is the branch. The `metadata.txt` version stays `1.20.0` throughout the rc series.
- No upstream to track. Customisations of upstream software do not apply to this repository.

## GitHub release ledger

Current candidate

| Field | Value |
|---|---|
| Version and stage | 1.20.0 · release candidate (unpublished) |
| Candidate tag | `cartogen-ai-v1.20.0-rc18` (draft, pre-release; built 2026-12-16 from `6cb5a23`; an older rc18 draft built from `37c0dd3` is superseded). The rows below from Source SHA to Artifact checksum still describe rc11 and were not re-recorded for rc18 |
| Source SHA | `8d76b96e3607753cb2b0b7fcab36270f30144484` (`main` after the audit fixes AUD-01, 02, 04, 08, 18; CI green on every job, including the live QGIS 4.2.2 job and Windows) |
| Upstream SHA | none |
| Build link | https://github.com/http-solution/cartogen-ai-qgis-plugin/actions/runs/48306206826 (`release` workflow, succeeded; first run with the AUD-18 input checks) |
| Artifact ID and checksum | `cartogen_ai_v1.20.0.zip`, 2,578,867 bytes, SHA-256 `91892a19a688fb4a67b8ae22d9431325a86168999a39f1903f3a852393591895` (downloaded from the draft and re-hashed: matches GitHub's recorded digest). Live-test pack built from this exact zip: `cartogen_ai_full_smoke_1.20.0.zip`, SHA-256 `1954cb580530c7ebd26c893838d35f7282aae362c20fd555708d62985d75e12e` (87 rows, 263 ledger entries accounted for) |
| Signer | not applicable (QGIS plugin zips are not signed) |
| Approval | not given; blocked by the gates below |
| Rollback target | `cartogen-ai-v1.18.5` |

Gates

| Feature or gate | Required check | Status | Evidence or remaining gap |
|---|---|---|---|
| Offline test suite | Green on Ubuntu 3.10, 3.11 and Windows 3.11, plus ruff, mypy, byte-compile | **Pass** | `tests` workflow green on `3a8fccac` (7,786 tests passing locally at the last change) |
| Live QGIS tests | Real `QgsApplication`, QGIS 4.2.2, humanitarian golden suite, load/unload/reload | **Pass** (Linux, headless) | `tests` workflow, job "QGIS live tests (4.2.2)" |
| Release zip packaging | Single top-level folder, version matches `metadata.txt`, checksum written | **Pass** in CI | "Verify release zip packaging" step and the `release` workflow check; the real rc11 zip is built (see Current candidate) |
| Secret scan | No secret in the tree or history | **Pass** in CI; one alert open | gitleaks passes; tracker M-OWN-13 (close the open secret-scanning alert in repository settings) |
| Branch protection | `main` requires the checks above | **Not set** | owner repository setting (section 1) |
| Stage 1 and Stage 2 hand sheets, round-3 smoke package | Windows QGIS 4.2.3, candidate zip, all rows pass | **Not run** (blocks) | tracker R-05, R-06, R-07 (72 round-3 rows), then R-08 closes the four GitHub issues |
| New data and hydrology tools, live | Smoke rows C31 to C39 (HAPI, US hydrology, WorldCover and SoilGrids, HDX security, Copernicus EMS, IODA, stream burn, second-surface check, national stream network) | **Not run** (blocks) | tracker R-18 to R-25; C39 is also the first real run of the vetted downloader (the cloud sandbox cannot exercise it) |
| Defect fixes | Each fixed defect re-checked by hand | **Fix built, not hand-verified** (blocks) | about 20 `M-DEF-*` rows and M-LR-8 in the tracker |
| Larger feature rows | Hand checks of the features built since 1.18 | **Not run** (blocks) | M-RM-*, M-PR-*, M-HU-*, M-TR-1, M-HT-*, M-AR-4, M-LEAD-*, M-OWN-16, M-LR-19; the user guide read once (R-14) |
| Install / upgrade | Clean-profile install and in-place upgrade of the exact release zip | **Not run** (blocks) | tracker M-OWN-11 |
| Rollback | Install `cartogen-ai-v1.18.5` over 1.20.0: plugin loads, settings and project data intact | **Partly verified** (Linux, headless) | `python3 tools/rollback_check.py` on the rc11 zip and the published 1.18.5 zip: 7 of 7 checks pass (files replaced, plugin starts, a setting, a saved project and a layer's sensitivity tag survive; evidence `docs/validation/rollback_check_2026-12-09.txt`). Not covered: a real Windows install through the Plugin Manager and the old version's user interface; that stays in M-OWN-11 |
| Signing | Signature and timestamp | **Not applicable** | QGIS plugin zips are unsigned; integrity is the SHA-256 |
| Hydrology accuracy limits | Disclosed, not hidden | **Disclosed** (R-16 built, awaiting hand check) | `docs/validation/HYDROLOGY_PORTABILITY_2026-12-04.md`: several basins remain wrong or flagged; R-17 (hydraulics validation) is deferred and does not block |
| Publish | Owner approves; the tested draft is published, not rebuilt | **Not done** | after every blocking row above is Pass |

The gate list above is a summary. If it disagrees with `python tools/release_tracker.py gate`, the tracker is right and this table is stale.
