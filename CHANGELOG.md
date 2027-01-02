# Changelog

**[1.3.0] and earlier moved to `CHANGELOG_ARCHIVE.md`** in the 2026-08-31 documentation pass -- this file had grown to 2,146 lines covering every version since `[0.1.2]`, most of it from the very early, rapid `[1.2.x]` patch cycle. The split point is `[1.4.0]`, this project's own documented milestone (the dual-tree-to-single-tree consolidation --
see the `[1.4.0]` entry below and `CONTRIBUTING.md`). Entries were relocated verbatim, not rewritten, per this project's convention that past changelog entries are a historical record (`CONTRIBUTING.md` §2) -- only the file they live in changed.

**Correction, 2026-12-10 (superseded 2026-12-18):** the `[1.20.0]` entry used to say "Stable release" and "Released" while 1.20.0 was only a draft. The entry below was rewritten on 2026-12-18 for the stable release itself; the 2026-12-04 draft wording is not kept.

## Folded into 1.20.1: fixes from the Haiku run of the 1.20.1 test build (2026-12-28, PLAN-131)

Problems found by the 13-row computer-use run on Windows. Built on a branch and a draft pull request; no version bump, tag, build for release or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested on Windows.

- **A question is not a request:** "Did you export my map to PDF yesterday?" is answered; before, it counted as a request for an export, an export ran and the panel said "You asked for this explicitly".
- **Map requests make maps:** "an A4 landscape map ... export it as PDF" now makes a print layout instead of exporting the layer, and "an A4 map of smoke_points as PNG" is built without first asking who the map is for.
- **Two layers with one name:** the context picker reads each layer's protection tag by its ID, so a protected copy starts unticked, and Set layer order works for layers inside groups.
- **Every provider stays in the quick switcher:** with the CLI providers switched on, picking Ollama no longer removes Codex CLI from the list. The Memory window's learned provider says it counts past sessions and is not the connection in use.
- **Opening a project:** opening a saved project no longer moves notes into it, and the map and Layers panel are no longer left empty after a project is closed and opened again.
- **A named map is made:** "Make an A3 landscape map ... and export it as PDF" no longer stops at the model's plan; when no file was written, the plugin asks the model once more for it.
- **Night Mapping windows:** Settings, Memory and the other windows take the dark colours of QGIS's own theme even where QGIS's palette still reads light.
- **Field values and saves:** asking for the values of the first features lists them (at most 20), and a save says which results were kept with the project.
- **A page map is a print layout:** a map request that names a page size, an orientation, sources or a title is delivered only by a print layout; a picture of the map view no longer counts, and the one follow-up names the file type asked for (PDF).
- **No file is claimed that is not on disk:** a tool result that lists an output file that is missing or empty is turned into a failure before the model writes its reply, and a reply that states a file was made is checked against the disk; a file found nowhere is named in a warning at the top. (The atlas row of the v5 Windows run named three PDFs that were never written.)
- **The context row opens its picker from the layer list too:** a click on the list of context layers opens the same picker as Change, and every press leaves a line in the plugin's log.
- **Smaller fixes:** the provider chip's tooltip shows even when another program has the focus; Settings opens taller and every window has a resize corner; a buffer's card says when the project still has to be saved, or the file is outside the project folder; a misspelt protection setting that blocks a request is named in the reply.

## Folded into 1.20.1: fixes from the full test of the 1.20.1 test build (2026-12-26, PLAN-129)

Problems found by running the full test checklist on the 1.20.1 test build, stacked on the window redesign. Built on a branch and a draft pull request; no version bump, tag, build for release or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **The printed scale matches the scale bar:** on a map in latitude and longitude, the "Scale 1:N" line under the map now gives the scale the scale bar draws. Before, Jordan on A3 printed 1:1,506,056 beside a bar that drew about 1:2,000,000.
- **Notes stay with their project:** a new project that has never been saved starts with no notes, and the first Save As takes the notes made so far into the project's own file. Before, a note made after a first Save As showed up in every new project.
- **Result cards after a load and a buffer:** loading a GeoPackage and buffering a layer now show the layer's result card.
- **Stop closes the request's cards:** a confirmation card from a stopped request closes, and "Done so far" no longer lists a step that only waited for its card.
- **Plain layer names:** counting points in polygons names the new layer after the two layers, never after an internal layer ID.
- **No false "may have been sent":** in Warn mode, a call that was refused or failed (such as a model-written script in a project with a protected layer) is no longer named as having sent the protected layer to the cloud; it returned only its error.
- **Night Mapping:** the privacy note under the panel's welcome is readable in QGIS's dark Night Mapping theme (its text was 3.3:1 on its background, now 4.5:1).

## Folded into 1.20.1: the windows match the panel (2026-12-26, PLAN-128)

The Settings, Connections, Memory and Layer sensitivity windows rebuilt to match the panel, stacked on part 4. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **One look:** every window opens with the panel's header and groups its settings in the panel's cards, with the same colours, outlined buttons with one filled main action, the same focus ring and teal links, in light and dark themes.
- **Less to read at once:** long explanations sit in closed groups you open when you need them; the Settings section numbers are gone, and the connection in use is shown under the Settings title.
- **Settings fits its window:** it no longer scrolls sideways or cuts off its right edge when the window is narrow; a setting that does not fit moves under its label.
- **Memory is easier to read:** no stray box character before the notes, and Export and the three Clear buttons sit in two columns under the notes.
- **Layer sensitivity shows the whole project:** a list of every layer with its protection comes first; click a row to change that layer.

## Folded into 1.20.1: the rebuilt panel, part 4: narrow, wide, keyboard and right to left (2026-12-26, PLAN-127)

The last part of the panel rebuild (phase 7), stacked on part 3. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows. Arabic translation is not part of it.

- **From 320 px to a wide window:** in a narrow panel a card shows its main button and a More menu with the rest, and its rows put the label above the value; Cancel on a confirmation card is always in view. In a wide panel messages and cards keep to 720 px.
- **Keyboard and screen readers:** every control Tab reaches has a name; Tab goes from the provider chip and the header, through the context row and the cards, to the text box and its buttons, and Shift+Tab goes back. When a card you were on closes, the cursor returns to the text box.
- **Right to left:** in QGIS set to Arabic or another right-to-left language the panel mirrors and card edges sit on the right. File names, CRS codes and numbers with units keep their order inside Arabic text.
- **Fixed on the way:** at the narrowest width a card under the welcome block could make the panel flicker and crash QGIS.

## Folded into 1.20.1: the rebuilt panel, part 3: result cards (2026-12-26, PLAN-126)

The third part of the panel rebuild (phase 7), stacked on part 2. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Result cards that are checked, not claimed:** after a request that added a layer, wrote a file or edited a layer, a card under the reply says what happened. The count is read back from the layer itself, the source file is looked for on disk, and "Project source: verified & saved" appears only when the data sits in the saved project's folder. A temporary folder, the profile folder or a memory layer is named as such.
- **Failures look like failures:** a load whose file went missing, or a layer with 0 readable features, shows a red card that says why and what was left, with Retry (it puts the request in the box, nothing is sent) and Copy error.
- **Buttons that act on the real layer:** Zoom to layer, Print map, Open file and Show in folder use the layer or file the card is about. When you send the next message the card stays in the chat without buttons.
- **A confirmed step reports the same way:** after you press a card's button, the outcome is a result card instead of a "Confirmed & executed" line.

## Folded into 1.20.1: the rebuilt panel, part 2: the chat and its cards (2026-12-26, PLAN-125)

The second part of the panel rebuild (phase 7), stacked on part 1. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Cards with buttons named for the act:** a step that changes data, or sends protected data to the cloud, stops at a real card with rows taken from the step itself and a button such as Overwrite file, Delete 14 features, Add field or Send to cloud once. Enter never presses it, focus moves to the card so a screen reader reads it, it shows when it expires, and after a press it leaves one line saying what you chose. A newer card cancels the older one and says so.
- **Short welcome and one-line notices:** an empty chat shows "What are we mapping?", three starters that put a prompt in the box (nothing is sent) and a note on where your data goes. Missing-package notices are one line above the chat with How to fix.
- **Progress you can trust:** the progress card shows Step 3 of 4 and a bar of finished steps, with icons instead of a spinning character; after Stop it becomes a Stopped card listing what was done before you stopped, with Resume.
- **Which layers the question uses:** a line under the header names the layers the next question uses, chosen by layer, so two layers with the same name are told apart by their group or file. Removing a layer updates it at once.
- **Scrolling:** cards scroll with the chat; if you scrolled up, new messages no longer pull you down, and a New messages button takes you to the end.

## Folded into 1.20.1: the rebuilt panel, part 1: header and composer (2026-12-26, PLAN-124)

The first part of the panel rebuild (phase 7, the dock UI spec), stacked on the owner's choices below. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Header says where your data goes:** a provider chip names the provider and model (the provider is never cut; only the model shortens), and a status beside it reads Local only, or Cloud with what the protection setting will do. It is worked out the same way the cloud data check decides. Memory and Sensitivity moved into the Settings menu; New chat and Clear saved chat are under History. Switching provider no longer posts a chat message, and waits for a running task.
- **One Send or Stop button:** the composer has one button that turns into Stop while a task runs and reads Stopping until the task has really ended. Esc stops a running task. The box grows from two to six lines and stays editable while a task runs; Attach holds a file or the current map view.
- **Colours, sizes and icons from one set:** text and edges meet their contrast targets in light and dark QGIS themes, text sizes follow your QGIS font and never go under 8 pt, and icons are redrawn and stay sharp at 125 to 200 % display scaling.

## Folded into 1.20.1: your choices on cloud data and offline dashboards (2026-12-26, PLAN-123)

The owner's answers to the open questions of phases 5 and 6, stacked on the readable panel changes below. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Untagged layers ask first (R29):** before a layer with no sensitivity tag first goes to a cloud AI provider in a conversation, a card asks you to confirm. Layers tagged PUBLIC or INTERNAL, local providers and Off mode are not asked about; New chat asks again.
- **Warn mode tells you (R29):** a protected layer that went to the cloud in Warn mode is now named in the reply, not only to the model.
- **Dashboards work offline (R36):** HTML dashboards carry their own copies of Leaflet, jQuery, Bootstrap, Font Awesome, the marker plugins, d3 and Chart.js (licences in core/web_libraries/LICENSES), so they open with no internet apart from the map tiles. Each dashboard is about 2.4 MB larger.
- **Code quality guard (R38, R39):** tests stop large modules from growing and broad error handlers from increasing. No plugin behaviour changes.

## Folded into 1.20.1: readable panel and setup steps (2026-12-26, PLAN-122)

Phase 6 of the 1.20.0 task list, stacked on the safe defaults changes below. The panel rebuild (phase 7) is separate. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Text follows screen scaling (V9):** every text size in the panel is in points, not pixels.
- **Readable colours (V4):** timestamps, muted text and the coloured labels in Settings and Connections are held to a 4.5:1 contrast in light and dark themes.
- **Arabic reads right to left (V10):** a message that is mostly Arabic or Hebrew is laid out from the right.
- **Input and provider (V1, V2):** the input box grows with what you type, has a short hint on a narrow panel, and the provider list's tooltip names the model in use.
- **No empty boxes (V5):** colour emoji are gone from the panel's own text, so nothing shows as a box on Linux.
- **Screen readers (V6):** every button and field in the plugin's windows has a name, including the icon-only header buttons.
- **Setup steps for your platform (V3, V7):** the missing-package notice is three lines, names the OSGeo4W Shell on Windows and a terminal elsewhere, says to restart QGIS, and is shown once until the missing set changes.
- **Defaults table (R41):** SECURITY.md lists the security-relevant defaults, read from the code and checked by a test.

## Folded into 1.20.1: safe defaults and background work (2026-12-26, PLAN-121)

Phase 5 of the 1.20.0 task list, stacked on the AI execution integrity changes below. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **A broken protection setting blocks (R29):** a cloud protection mode that is not a known value now acts as Block, not Off.
- **Proxies need a confirmed policy (R30):** behind a network proxy, a download address the assistant names is refused until you tick "Our proxy blocks internal addresses" in Settings > Privacy.
- **The imagery model is checked (R31):** the FastSAM model file is used only with its published size and checksum.
- **Nothing left running (R34):** unloading the plugin cancels and waits for running and abandoned work.
- **MCP server limits (R35):** a client that sends nothing is dropped after 15 seconds, and at most 8 connections are served at once.
- **Quiet image exports (R33):** PNG and JPEG layout exports no longer log "The PNG driver does not support update access", and an empty file is reported as a failure.
- **Install command (R37):** the missing-package notice names QGIS's own Python instead of qgis-bin.exe; constraints.txt caps each optional package.
- **Release checklist (R40):** docs/RELEASE_QA_MATRIX.md lists the twelve runs one release ZIP must pass.

## Folded into 1.20.1: AI execution integrity (2026-12-26, PLAN-120)

Phase 4 of the 1.20.0 task list, stacked on the output accuracy changes below. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **A failed or partial step is never shown as done (R18, R19, R23):** a call that reports success false, a script that applied only part of its changes and a step still waiting count as not done everywhere; the Confirm card no longer says "Confirmed & executed" for them, older results are no longer replaced with "completed successfully", and a reply that says "no issues" no longer hides a failed call.
- **Claims need a tool that did the work (R17):** a reply that says something was exported, saved, added or removed, names a file, or gives a count or area that no result holds gets a warning on top, also when no tool ran.
- **Stops and cut-off replies (R25, R26):** Stop or an API error after tools ran lists what was done; a reply cut off at the model's length limit is flagged and its unfinished tool call is not run.
- **Ignored arguments are named (R27):** an argument a tool does not take is reported with the default used instead.
- **CLI models (R21):** a reply with two tool calls runs both; a cut-off call is refused instead of being shown as the answer.
- **Your OK for lasting notes and QA overrides (R22, R24):** a note for every project, and passing a failed QA check anyway, wait for your Confirm.
- **Downloaded text (R28):** results of every download tool are marked as third-party text, and layer names reach the model quoted.
- **Scripts cannot reach your files (R20):** a model-written script can no longer open, write or replace your files by path, or write through a database or web provider; it is reported as blocked. In a project with a RESTRICTED or SENSITIVE layer, scripts are off unless you tick "Also in projects with protected layers" in Settings > Privacy.

## Folded into 1.20.1: output accuracy and print layout (2026-12-26, PLAN-119)

Phase 3 of the 1.20.0 task list, stacked on the data persistence changes above. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Counts per district are real counts (R11):** "how many in each district" gives one count per district; it used to copy one facility's attributes and count nothing.
- **Joins say what they did (R15):** a join with several rows per key says that only the first row was copied, and a one-row-per-match join is offered. The old warning said the opposite.
- **No more 5000-degree buffers (R14):** a buffer distance over 2 on a latitude/longitude layer is refused before anything is made.
- **Filters and selections are named (R12):** counts, statistics and exports say when a layer filter or a selection changed what they covered, with the total without the filter. An export with no instruction now writes every feature.
- **Results keep a CRS with no EPSG code (R16):** 27 kinds of result layer used to come out with no CRS when the input's CRS had no code.
- **Two layers with one name (R10):** a tool now asks which one is meant, and accepts the layer's ID.
- **Printed scale (R09), checks on the final page and the legend panel (R13), full credits (V8):** atlas pages print their own scale; the footer and legend are checked on the page as it prints; a short legend no longer sits in a mostly empty panel; every source is named in full.

## Folded into 1.20.1: data persistence (2026-12-26, PLAN-118)

Phase 2 of the 1.20.0 task list, stacked on the release blockers above. Built on a branch and a draft pull request; no version bump, tag, build or upload. Live-tested in CI-style runs of QGIS 4.2.2 on Linux; not yet hand-tested in QGIS on Windows.

- **Results come back after Save and Reopen (R05):** a tool's memory-layer result is written into the project's results GeoPackage right after the call, or at the first save of an unsaved project. On 1.20.0 about 28 tools left their result in memory and it reopened empty.
- **Downloads and outputs live in the project folder (R04):** WorldPop clips, Copernicus EMS products and raster-analysis results are no longer written to the system temporary folder; the first save copies an unsaved project's downloads and outputs into its data folder; a save names any layer that still reads a temporary file.
- **Notes stay with their project (R07):** after opening another project, the earlier project's notes are no longer shown or written into the new project's file.
- **Saving asks before replacing another file (R08):** a save to a file that is not this project's own shows a confirmation card first, and a failed save keeps the project's file name.
- **Chat in the project file (R06):** a chat turn no longer marks the project as changed, so QGIS no longer asks to save after a chat that changed nothing on the map; the chat still goes into the project file when you save. There is no question on first use (owner decision, 2026-12-26): the Settings option is the control, and turning it off now deletes the chat this project holds, after a warning you confirm.
- **Layer properties are written on the main thread (R32):** the success log of the download and fetch tools, which writes the lineage tag the cloud data check reads, no longer runs on the background thread.

## Folded into 1.20.0 (rebuilt 2026-12-24)

The owner chose on 2026-12-24 to rebuild 1.20.0 with this fix instead of a 1.20.1; the [1.20.0] entry lists these as "Clean secrets, code and QGIS 4 scans" and "A grouped menu and the new repository address".

- **Secrets scan comes back clean (2026-12-24):** plugins.qgis.org's detect-secrets scan of the 1.20.0 upload reported five findings, and none was a real secret. The three fixture checksums in `humanitarian-verification-manifest.json` are now written as `sha256:<lowercase hex>`, and a docstring example in `copernicus_ems_tools.py` and a comment example in `data_source_tools.py` are reworded so they no longer look like a token or a password. No `.secrets.baseline` is shipped, so the scan is clean without any suppression. A new test checks each fixture against its checksum (nothing did before), and `tests/test_directory_validator.py` now runs detect-secrets on the built zip in CI.
- **QGIS 4 enum names (2026-12-24, PR 899):** plugins.qgis.org's QGIS 4 check (`pyqt5_to_pyqt6.py --dry_run`) listed three unscoped `QgsWkbTypes` geometry names in `workflow_file_tools._layer_info`. They are now `Qgis.GeometryType.Point / Line / Polygon`; QGIS 4.2.2 and 4.4.0 treat both spellings as the same value, so nothing behaves differently. A required CI job runs the directory's own script and image on the built zip (BUG-2026-12-24-2).
- **Grouped menu and the new repository address (2026-12-24, PR 900, PLAN-116):** the owner moved the repository to `BARON-sudo/cartogen-ai-qgis-plugin`; `metadata.txt` (homepage, tracker, repository), the README, SECURITY.md, the issue templates, the wiki and the site now use it. Plugins > Cartogen AI is grouped (panel | Connections, Settings | Open workflow file, MCP server (local) | Help) with dividers, QGIS icons on three entries and a tick on the MCP entry while it runs; the labels are unchanged. Live-tested in CI on QGIS 4.2.2 and 4.4.0; not yet seen in QGIS on Windows (full smoke row A4-plugin-menu).

## Release candidates rc12 to rc18 (2026-12-09 to 2026-12-16), now part of 1.20.0

Added 2026-12-17. These candidates are private draft pre-releases; none is published. The newest, `cartogen-ai-v1.20.0-rc18`, is built from commit `6cb5a23`. Summary by pull request number:

- **Safety and audit fixes (rc12 to rc13, PRs 801 to 810):** no self-approved undo or overwrite; QGIS classes blocked in scripts; scripts get database layers only as a copy; attaching a file runs as the chat's task; no tool runs inside another; a removed layer stops the loop; a stopped MCP server runs nothing; a QGIS crash on layer removal mid-read is fixed.
- **Stop and untick (PR 812):** Stop and an untick end the model call in flight, including Ollama.
- **Smoke-run fixes (rc15 to rc18, PRs 816 to 825, 832):** flood design refuses sources from earlier turns; obfuscation is described in plain words; task-grid refusal and no-CRS errors tell the model to ask; the persona chosen in onboarding survives Settings OK; GDACS honours "last week"; the layout scale bar is sized from the map scale and the layout frame renders headless; the dock header shrinks on narrow docks; the You-message source is logged.
- **Test tooling (PRs 824 to 833):** smoke cards checked against the plugin text, tools and fixtures; evidence for unsaved projects; reports group non-passing rows by cause; an autopilot runner for the live hand test through Codex or Gemini CLI; rows that check a tool count as verified by CI live-QGIS evidence, while rows about model choices or how a page looks do not.
- **Chat router (PR 834):** a router over two or more CLI accounts is built and unit-tested but held back from Settings until the next release.

Not verified: no full hand test has been run on these candidates. Remaining before a stable 1.20.0: the first run of the CLI test runner on the owner's PC, a Windows QGIS layout check, and the owner's sign-off. See `docs/RELEASE_PLAN.md`.

**Recent releases at a glance:**

| Version | Date | Summary |
|---|---|---|
| [1.20.1](#v1-20-1) | 2026-12-26 | **Patch release 1.20.1. No breaking changes -- requires QGIS 4.2+. Fixes the three serious bugs of 1.20.0 (downloaded layers keep their file, the WorldPop raster survives the lookup cache, print layouts show the whole area), works through the 1.20.0 review findings and rebuilds the chat panel and windows.** |
| [1.20.0](#v1-20-0) | 2026-12-24 | **Stable release 1.20.0. No breaking changes -- requires QGIS 4.2+. Built first for humanitarian aid operations, and the sum of the 1.20.0 release candidates 1 to 26 since 1.18.5, the last published release: flood, engineering and hydrology tools (screening models, never opened in HEC-RAS), OCHA, HDX, Copernicus emergency mapping and security data finders, reports and maps that state where their data came from, audit fixes so nothing is undone or overwritten without your confirmation, and many fixes from the smoke runs and the Windows crisis runs.** |
| [1.20.0-rc11](#v1-20-0-rc11) | 2026-12-04 | **Pre-release 1.20.0-rc11.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc10: engineering and flood tools with a HEC-RAS exchange (screening models, never opened in HEC-RAS), a faster switch to backup OpenStreetMap servers, a population-raster unit check that reads values, fixes from the test runs, and a way to measure which tool a model picks first. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.
| [1.20.0-rc10](#v1-20-0-rc10) | 2026-11-30 | **Pre-release 1.20.0-rc10.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc9: the text on the situation, field, change and epidemic-bulletin layout pages is now measured with the real font and shortened until it fits its box and clears the footer, 'what is at this point' accepts a distance in metres (converted correctly on a lat/lon layer), and a spatial report lists the data sources of fetched layers even when the layers were not named. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc9](#v1-20-0-rc9) | 2026-11-28 | **Pre-release 1.20.0-rc9.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc8: a raster cell size larger than the whole input layer (the mesh-to-raster tool) is now refused before it runs, with a plain message and a suggested size, instead of failing with an unreadable error. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc8](#v1-20-0-rc8) | 2026-11-27 | **Pre-release 1.20.0-rc8.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc7: a second download of the same file in one session no longer fails with 'timed out' (the second request was answered from QGIS's own cache and never delivered its data), and the cause of the large-download card's empty boundary download (smoke row C28) is now found and fixed. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc7](#v1-20-0-rc7) | 2026-11-26 | **Pre-release 1.20.0-rc7.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc6: a boundary download that arrives cut short, as a web page or as a Git LFS pointer is now caught before it is saved and the chat says which, a streamed download over 1 MB is now read to the end, and every Apply on a confirmation card now leaves a line in the plugin log. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc6](#v1-20-0-rc6) | 2026-11-26 | **Pre-release 1.20.0-rc6.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc5: a boundary download that adds no layer now says so in chat, and a second download of the same boundary in one session downloads it again instead of reusing a file that was already deleted. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc5](#v1-20-0-rc5) | 2026-11-24 | **Pre-release 1.20.0-rc5.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc4: the detect line on each CLI page in the Connections window no longer stays on Looking... A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc4](#v1-20-0-rc4) | 2026-11-24 | **Pre-release 1.20.0-rc4.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc3: the Connections window now gives a checked Antigravity CLI its tick and shows the drop-down arrow on every model box, and a request that names a table file (CSV or Excel) now offers the loader tool. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc3](#v1-20-0-rc3) | 2026-11-23 | **Pre-release 1.20.0-rc3.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc2: a travel time or reach with no road speeds now uses stated, assumed speeds by road class instead of one flat 50 km/h, and the tools that assume road speeds share one table. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc2](#v1-20-0-rc2) | 2026-11-23 | **Pre-release 1.20.0-rc2.** No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc1: a large boundary or building download now waits for your Apply on a confirmation card, the Sentinel and elevation fetches record where their data came from, and a confirmation card from a download tool now gets its Apply button. A pre-release for hand testing; it is promoted to stable only after named hand rows pass. |
| [1.20.0-rc1](#v1-20-0-rc1) | 2026-11-23 | **Pre-release 1.20.0-rc1.** No breaking changes -- requires QGIS 4.2+. The sum of about 360 merged changes since 1.18.5: field personas, spatial statistics, map looks, geometry editing, Processing models, a routing fix and stricter protection of sensitive layers. A pre-release for hand testing: it is promoted to stable only after named hand rows pass. |
| [1.18.5](#v1-18-5) | 2026-10-28 | **Patch release 1.18.5.** No breaking changes -- requires QGIS 4.2+. Fixes from the owner's live smoke run of 1.18.4, found by reading the plugin's own evidence folders: a GDACS request that names a country now returns only that country, Windows paths typed with single backslashes reach the tool intact, a geocoded place carries its bounding box, and update_task no longer answers 'Task ID None not found'. |
| [1.18.4](#v1-18-4) | 2026-10-27 | **Patch release 1.18.4.** No breaking changes -- requires QGIS 4.2+. Fixes from the owner's hand run of 1.18.3 and a second self-audit: the damage score no longer ranks the most damaged district last, distances typed for a latitude/longitude layer are no longer read as degrees, a request that names a data source is no longer sent to a Map task, the IPC import names the area behind each problem, and a GDACS error is explained and retried. CI-checked, not hand-tested. |
| [1.18.3](#v1-18-3) | 2026-10-26 | **Patch release 1.18.3.** No breaking changes -- requires QGIS 4.2+. Fixes from the owner's 2026-10-26 hand run of 1.18.2: a satellite search that can be limited by cloud cover, a route-risk buffer in real metres, a CSV with no coordinates that loads as a table, a task grid for one area without filtering the layer, clearer chat text, and a percent mode for forecast probabilities. The three 1.18.2 checks passed by hand; the fixes below are CI-checked, not hand-tested. |
| [1.18.2](#v1-18-2) | 2026-10-26 | **Patch release 1.18.2.** No breaking changes -- requires QGIS 4.2+. Every tool is now called once in real QGIS by a test, and what that found is fixed: a tool given a layer of the wrong kind answers with a message instead of failing, one tool no longer hangs on a vector layer, one overlay no longer crashes, and boundary downloads that redirect to another site (HDX) work again. CI-checked, not hand-tested. |
| [1.18.1](#v1-18-1) | 2026-10-25 | **Stable patch release 1.18.1.** No breaking changes -- requires QGIS 4.2+. Fixes from the 1.18.0 hand run and the open-issue review: the legend fits its frame, the footer warning stops crying wolf, layouts keep the name you ask for, charts and profiles say whether they drew, one Log Messages tab, fewer wrong plans, undo of a new field, and a hand test that costs no API money. CI-checked, not hand-tested. |
| [1.18.0](#v1-18-0) | 2026-10-25 | **Stable release 1.18.0.** No breaking changes -- requires QGIS 4.2+. The sum of the 1.17.0 release candidates 42 to 52 since 1.16.3: many more QGIS actions by plain request, safer exports of sensitive layers, print layouts with credits, page sizes A3 to A1, map profiles with branding and sign-off, and the disclaimer wording. Mostly CI-checked, not hand-tested (see Not hand-tested). |
| [1.17.0-rc51](#v1-17-0-rc51) | 2026-10-25 | **Release candidate 51 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Profile changes apply to layouts already made, maps made from sensitive layers ask before they export, the footer is sized from the real font and contour lines make a layer. CI-checked, not hand-tested. |
| [1.17.0-rc50](#v1-17-0-rc50) | 2026-10-24 | **Release candidate 50 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Credits, a No data class, layout checks, page sizes A3 to A1, export presets and map profiles with logo, colours, font, sign-off and COD wording. CI-checked, not hand-tested. |
| [1.17.0-rc49](#v1-17-0-rc49) | 2026-10-24 | **Release candidate 49 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Fixes from the rc48 hand test, a confirmation step for exports that draw sensitive layers, a sources and disclaimer line on print layouts, and fixes from an external audit. CI-checked, not hand-tested. |
| [1.17.0-rc48](#v1-17-0-rc48) | 2026-10-23 | **Release candidate 48 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Excel and CAD export, plain export requests that now reach their tools, statistics and raster-to-polygon from plain words, and everything from rc47 (which was never hand-tested, so test this build instead). CI-checked, not hand-tested. |
| [1.17.0-rc47](#v1-17-0-rc47) | 2026-10-18 | **Release candidate 47 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Fixes from the rc46 hand-test run and a cheaper default: about a third fewer tool definitions are sent with each request, short imperative requests are no longer refused as fragments, reading a layer's metadata, raster expressions and elevation profiles along a road now reach the right tool. CI-checked, not hand-tested. |
| [1.17.0-rc46](#v1-17-0-rc46) | 2026-10-17 | **Release candidate 46 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Fixes from the rc45 hand-test run: describe what you want and the assistant finds the Processing algorithm without its name, requests are no longer answered by an unrelated task, undo reaches back a few messages, long runs are bounded. CI-checked, not hand-tested. |
| [1.17.0-rc45](#v1-17-0-rc45) | 2026-10-16 | **Release candidate 45 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Four calls to QGIS methods that do not exist are fixed (found by checking the code against the QGIS 4.2.3 reference), and a new test now blocks any new one. CI-checked, not hand-tested. |
| [1.17.0-rc44](#v1-17-0-rc44) | 2026-10-16 | **Release candidate 44 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. 18 more tools (276 to 294) and about 160 more Processing algorithms (267 to 427): symbology and labels, print-layout charts, atlas and elevation profile, point cloud, vector tile and 3D tiles layers, elevation settings, GRASS and mesh algorithms. CI-checked, not hand-tested. |
| [1.17.0-rc43](#v1-17-0-rc43) | 2026-10-16 | **Release candidate 43 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. 34 more tools (242 to 276) and 101 more Processing algorithms (166 to 267): editing, data sources, symbology, print layouts and project settings by plain request. CI-checked, not hand-tested. |
| [1.17.0-rc42](#v1-17-0-rc42) | 2026-10-15 | **Release candidate 42 for 1.17.0.** No breaking changes -- requires QGIS 4.2+. Many more QGIS actions by plain request: 124 more Processing algorithms, a raster calculator, layer groups, project CRS, bookmarks, selections and attribute editing, a watershed tool and sourced web research. CI-checked, not hand-tested. |
| [1.16.3](#v1-16-3) | 2026-10-14 | **Stable release 1.16.3.** No breaking changes -- requires QGIS 4.2+. Plain requests such as 'create layer for Jordan ADM1' are offered their tools again (broken since rc23). |
| [1.16.2](#v1-16-2) | 2026-10-14 | **Stable release 1.16.2.** No breaking changes -- requires QGIS 4.2+. A failed boundary download no longer ends with points drawn from memory. |
| [1.16.1](#v1-16-1) | 2026-10-14 | **Stable release 1.16.1.** No breaking changes -- requires QGIS 4.2+. The stable build of the 1.16 line; same code as rc41. |
| [1.16.0-rc41](#v1-16-0-rc41) | 2026-10-14 | **Release candidate 41 for 1.16.0.** No breaking changes -- still requires QGIS 4.2+. Fixes from the rc40 hand test: Stop during a model call, honest script edits, raster styling kept, template defaults only where used. |
| [1.16.0-rc40](#v1-16-0-rc40) | 2026-10-13 | **Release candidate 40 for 1.16.0.** No breaking changes. New search_fact_checks tool, point positions the model typed are flagged, depot layers merge inside optimize_delivery_route, analysis fields written through the edit session, redirected downloads retried through QGIS's network stack, security alerts fixed. Not hand-tested. |
| [1.16.0-rc39](#v1-16-0-rc39) | 2026-10-13 | **Release candidate 39 for 1.16.0.** No breaking changes. The assistant no longer invents records to fill an empty map layer (found in the rc37 hand test). Not hand-tested. |
| [1.16.0-rc38](#v1-16-0-rc38) | 2026-10-13 | **Release candidate 38 for 1.16.0.** No breaking changes. The Processing-algorithm tool works again (it failed on every call since rc24), no false 'step did not run' note after incident searches; rc37 hand-test results. |
| [1.16.0-rc37](#v1-16-0-rc37) | 2026-10-12 | **Release candidate 37 for 1.16.0.** No breaking changes. New find_incident_reports tool: incident search over named reliable sources with provenance. Not hand-tested. |
| [1.16.0-rc36](#v1-16-0-rc36) | 2026-10-12 | **Release candidate 36 for 1.16.0.** No breaking changes. QGIS stays responsive during long analyses, faster route ordering, large-raster classification in blocks, bounded chat window. Not hand-tested. |
| [1.16.0-rc35](#v1-16-0-rc35) | 2026-10-11 | **Release candidate 35 for 1.16.0.** No breaking changes. Research requests end with an answer, earthquake and conflict-event tools, URL downloads through QGIS networking. Not hand-tested. |
| [1.16.0-rc34](#v1-16-0-rc34) | 2026-10-11 | **Release candidate 34 for 1.16.0.** No breaking changes. Refused Gemini requests explain themselves, retired fallback model replaced, no waiting on unusable models. Not hand-tested. |
| [1.16.0-rc33](#v1-16-0-rc33) | 2026-10-11 | **Release candidate 33 for 1.16.0.** No breaking changes. AI requests keep their key across redirects, redirects logged. Not hand-tested. |
| [1.16.0-rc32](#v1-16-0-rc32) | 2026-10-11 | **Release candidate 32 for 1.16.0.** No breaking changes. Refusal reasons shown, switch back to the previous request sender, refusals logged. Not hand-tested. |
| [1.16.0-rc31](#v1-16-0-rc31) | 2026-10-11 | **Release candidate 31 for 1.16.0.** No breaking changes. Metadata category removed, temporary layers checked, notices shown inside dialogs, redraw after field writes. Not hand-tested. |
| [1.16.0-rc30](#v1-16-0-rc30) | 2026-10-11 | **Release candidate 30 for 1.16.0.** No breaking changes. Large downloads and the account client use QGIS's network stack; the script fallback fails closed; the directory's upload rules are tested. Not hand-tested. |
| [1.16.0-rc29](#v1-16-0-rc29) | 2026-10-11 | **Release candidate 29 for 1.16.0.** No breaking changes. Security and code-quality audit fixes: replies cannot forge internal links, remote data is size-limited, leaner package, diagnostics in the QGIS Message Log. Not hand-tested. |
| [1.16.0-rc28](#v1-16-0-rc28) | 2026-10-10 | **Release candidate 28 for 1.16.0.** No breaking changes. Warning when a pre-rc25 `cartogen-ai` install is still present; documentation and Qt6 name tidy-up. Not hand-tested. |
| [1.16.0-rc27](#v1-16-0-rc27) | 2026-10-10 | **Release candidate 27 for 1.16.0.** No breaking changes. AI provider requests go through QGIS's network stack (proxy, authentication, SSL); Qt6 enum names scoped. Not hand-tested; the provider path is CI-tested against a local server only. |
| [1.16.0-rc26](#v1-16-0-rc26) | 2026-10-10 | **Release candidate 26 for 1.16.0.** No breaking changes. Data-fetch requests go through QGIS's network stack (proxy, authentication, SSL); directory security-scan fixes. Not hand-tested. |
| [1.16.0-rc25](#v1-16-0-rc25) | 2026-10-10 | **Release candidate 25 for 1.16.0.** No breaking changes. Only tested providers (OpenRouter, Gemini, Ollama, Cartogen API stub) are offered; OpenAI and Claude are no longer listed or run; plugin-directory packaging fixes; opt-in API trace; local layer list. Not hand-tested. |
| [1.16.0-rc24](#v1-16-0-rc24) | 2026-10-10 | **Release candidate 24 for 1.16.0.** No breaking changes. Reply checks for invented identifiers, figures and style claims; a guessed-file-path guard; raster and Processing runs in the background; read-only database layers for the script worker and SQL results. Not hand-tested. |
| [1.16.0-rc23](#v1-16-0-rc23) | 2026-10-09 | **Release candidate 23 for 1.16.0.** No breaking changes. Cost measurement and limits, capability-based routing, a request queue, split_lines_by_zones / generate_contours / fetch_dem, run_steps with 11 vetted chains, an opt-in evidence folder, and fixes from the rc22 hand test; CI green on the merged head, not hand-tested. |
| [1.16.0-rc22](#v1-16-0-rc22) | 2026-10-07 | **Release candidate 22 for 1.16.0.** No breaking changes. Fixes from the rc20 architectural audit (results never overwrite your layers, stale-turn and egress-lineage fixes, equalisation/slope/GeoJSON/CRS corrections, read-only script copies, first background work); verified locally in QGIS 4.2.2, not by hand. |
| [1.16.0-rc21](#v1-16-0-rc21) | 2026-10-07 | **Release candidate 21 for 1.16.0.** No breaking changes. Fixes from the rc20 hand test: out-of-range manual class breaks rejected, north arrow follows a rotated map, a stray pasted fragment can no longer make the agent change anything; verified locally in QGIS 4.2.2, not by hand. |
| [1.16.0-rc20](#v1-16-0-rc20) | 2026-10-06 | **Release candidate 20 for 1.16.0.** No breaking changes. Audit fixes since rc19: PostGIS read-only guard no longer leaves the connection read-only, raster grid alignment and units, unique unit labels, egress lineage after renames, refused saves reported as errors, one-way streets with blank directions; CI now runs against a real PostGIS server; not hand-tested. |
| [1.16.0-rc19](#v1-16-0-rc19) | 2026-10-06 | **Release candidate 19 for 1.16.0.** No breaking changes. Fixes from the rc18 hand test: polite confirmations, imagery checkpoint download, no unrequested report after Stop, get_layer_extent so a bounding box is never guessed, results lifted above hiding rasters; not hand-tested. |
| [1.16.0-rc18](#v1-16-0-rc18) | 2026-10-06 | **Release candidate 18 for 1.16.0.** No breaking changes. Fixes from the rc15 and rc17 smoke reports: stale-question chat bug, continuation after Apply, router follow-up tools, guard false positives, task matching, overwrite confirmation, imagery download off the main thread; not hand-tested. |
| [1.16.0-rc17](#v1-16-0-rc17) | 2026-10-06 | **Release candidate 17 for 1.16.0.** No breaking changes. Fixes from the rc15 smoke report: tool-naming requests no longer matched to unrelated tasks, result labels from a name field, save warns about memory layers, raster range saved, imagery download message; not hand-tested. |
| [1.16.0-rc16](#v1-16-0-rc16) | 2026-10-06 | **Release candidate 16 for 1.16.0.** No breaking changes. Fixes from the rc15 hand test: list-returning tools no longer reported as failed (regression since rc12), CRS-question retry, one-point print layout extent; live-test discovery; not hand-tested. |
| [1.16.0-rc15](#v1-16-0-rc15) | 2026-10-05 | **Release candidate 15 for 1.16.0.** No breaking changes. Replace-by-name warning for service-area results (#130 point 3), issue verification checklist; JIAF validation items still open; not hand-tested. |
| [1.16.0-rc14](#v1-16-0-rc14) | 2026-10-05 | **Release candidate 14 for 1.16.0.** No breaking changes. JIAF 2 analysis-support tools (OCHA worksheet flag rules, decisions, finals, patterns); an Annex 4 reader that is an unsupported optional format; two validation items still open; not hand-tested. |
| [1.16.0-rc13](#v1-16-0-rc13) | 2026-10-04 | **Release candidate 13 for 1.16.0.** No breaking changes. Humanitarian map looks, task-register corrections, allocation envelope, IPC/INFORM/UNOSAT importers and critical-link screening; not hand-tested. |
| [1.16.0-rc12](#v1-16-0-rc12) | 2026-10-02 | **Release candidate 12 for 1.16.0.** No breaking changes. Fixes from the first full hands-on smoke test of rc11: CRS asked when unstated, origin layers reused, chat scrolling and timestamps, no-basemap dashboard markers, admin boundary labels, population ramp name match, soft graticule, faster two-stop route with one-way and honest "shortest" wording, blue within-reach facilities. CI-verified on QGIS 4.2.2; not yet re-run by hand |
| [1.16.0-rc11](#v1-16-0-rc11) | 2026-10-01 | **Release candidate 11 for 1.16.0.** No breaking changes. Fixes from the first hands-on smoke test of rc10: re-saved API keys, panel at startup, CSV X/Y columns, layer order and visibility, whole-country WorldPop kept in the project folder, clarification loop, router mismatches, hull population labelled an upper bound, results GeoPackage cleanup. CI-verified on QGIS 4.2.2 |
| [1.16.0-rc10](#v1-16-0-rc10) | 2026-10-01 | **Release candidate 10 for 1.16.0.** No breaking changes. Includes rc9 (reply guard, turn limits, download-size guard, single-tree matrix, concave-hull exposure, results store, model view) plus the visualization round: cost-banded routing roads, grouped reach polygons, styled rasters/outputs with legend units, automatic labels, styled print layout with an access-map template, ten more allowlisted analysis algorithms. CI-verified on QGIS 4.2.2; not yet seen in a hands-on session |
| [1.16.0-rc8](#v1-16-0-rc8) | 2026-09-30 | **Release candidate 8 for 1.16.0.** No breaking changes. Fixes from the rc7 Yemen smoke test (F01-F25): project no longer renamed by isolated scripts, gate confirmation works, no fabricated results, coordinates converted in code, service-area guards, explicit-only destructive confirmations, highlight cleanup, memory coordinate guard, findable dashboards, Excel-safe CSV. Several findings remain open (see entry) |
| [1.16.0-rc7](#v1-16-0-rc7) | 2026-09-28 | **Release candidate 7 for 1.16.0.** No breaking changes. Four execute_pyqgis_script isolation-worker Windows bugs found and fixed (wrong-interpreter detection, missing PYTHONPATH, lost stderr, too-short handshake). Local-data download offer no longer loses the request on a typo or names the wrong region; the download/online prompt now decides silently for the routine case and only asks via clickable chips when there's a real decision (large/unknown size, poor/offline connectivity). calculate_service_area's hull polygon styled and deduplicated. Exported CSVs no longer get an unreadable, unstable filename. execute_pyqgis_script now process-isolated with its own QgsApplication. New direct UI control for layer sensitivity tagging. georeference_image gained Linear/Helmert transforms with RMSE/scale reporting. Analysis-tool output styling now remembered per project across similar follow-up requests |
| [1.16.0-rc6](#v1-16-0-rc6) | 2026-09-27 | **Release candidate 6 for 1.16.0.** No breaking changes. Threshold parsing now catches spelled-out/plural time and distance phrasing ("one hour's travel"), not just digits. OSM road ingest fixed to build real lines (not one point per vertex) with Overpass retry-on-transient-failure. In-place upgrades no longer fail on stale cached modules. Automatic model selection actually takes effect and never escalates to an expensive/special-purpose model. Network analysis measures real metres/hours regardless of CRS/ellipsoid, no longer freezes QGIS on a large network (background + Stop button), and `calculate_service_area` routes only over reachable roads. GDACS/EONET alerts carry an `event_id` field; `buffer_analysis` gained `only_selected`. New opt-in tools: `estimate_road_speeds` and an offer to download a local Geofabrik extract before road-network requests. `docs/IMPLEMENTATION_TRACKER.md` §1.10 (clean-profile install/upgrade) closed with a real QGIS session |
| [1.16.0-rc5](#v1-16-0-rc5) | 2026-09-24 | **Release candidate 5 for 1.16.0.** QGIS 4.2+ only (3.x dropped). New opt-in, off-by-default safeguards: a cloud-provider data-protection gate for sensitive layers and attachments, a plan-validation gate for DELETE/PUBLISH tools, and a Project Inspector. New `create_project_folder_structure` tool. Sandbox now also blocks `QgsProject.write()` and `authManager()`. Unnamed processing outputs are added hidden. Clearer errors when a URL doesn't serve geodata |
| [1.16.0-rc4](#v1-16-0-rc4) | 2026-09-23 | **Release candidate 4 for 1.16.0.** Codebase security review with live adversarial testing: 2 real `execute_pyqgis_script` sandbox bypasses found and fixed (`qgis.utils`/`processing` re-exporting `os`/`sys` as plain attributes reachable no matter what's blocked at import time; this plugin's own package never being blocked, letting a script read the live in-memory session credential store directly). Process isolation recorded as the intended real fix, not further denylist patching (`docs/IMPLEMENTATION_TRACKER.md` §1.11). 10 best-effort `except Exception: pass` sites now leave a content-free trace instead of failing silently. `CLAUDE.md` refreshed to match the post-Phase-11 layout and live-QGIS CI job |
| [1.16.0-rc3](#v1-16-0-rc3) | 2026-09-21 | **Release candidate 3 for 1.16.0.** Closes both stable-release gates rc2 left open: Ruff lint fixed for real (125 violations → 0, not accepted as debt, incl. a real `QgsLabelObstacleSettings` import bug found and live-fixed), and the CI post-test segmentation fault root-caused and fixed rather than waived (~40 accumulated live `QDockWidget`s crashing at interpreter shutdown; fixed with explicit `gc.collect()` + Qt event-loop pump before `exitQgis()`), through five rounds of independent review. Both `qgis-live-tests` images now pinned by immutable digest. Only remaining gate before stable: the exact-ZIP clean-profile install/upgrade test, which needs a real interactive QGIS GUI session |
| [1.16.0-rc2](#v1-16-0-rc2) | 2026-09-20 | **Release candidate 2 for 1.16.0.** Security/privacy remediation from a 15-section production-standard audit, refined through two rounds of independent review: QAction lifecycle leak fixed and live-confirmed; plaintext credential persistence removed entirely (session-only in memory, no opt-out); logging moved to structured metadata-only by default (no raw prompt/response/tool content logged); CI matrix expanded to Windows + real QGIS 4.2.2/3.28 LTR docker jobs and actually validated green (3 real environment bugs found and fixed in the process) |
| [1.16.0-rc1](#v1-16-0-rc1) | 2026-09-20 | **Release candidate 1 for 1.16.0.** Renumbers forward from stable `1.15.6`, replacing the `1.5.7-rc1..rc5` line after an independent review confirmed via QGIS's own version-comparison function that `1.5.7-rc5` compares as *older* than `1.15.6`. Same content as rc5 (Phase 11 restructuring, AST-sandbox fix, keyboard-nav fixes) plus a stale CI packaging assertion and stale doc test-counts fixed |
| [1.5.7-rc5](#v1-5-7-rc5) | 2026-09-20 | **Release candidate 5 (superseded — see `1.16.0-rc1` above; this version string sorts *older* than the already-published `1.15.6` stable release, a real defect found and corrected the same day).** Phase 11 architecture restructuring finished for real (a prior pass had left only directory scaffolding), a live-confirmed `execute_pyqgis_script` AST-sandbox bypass found and closed, and 2 keyboard-navigation fixes (Tab trapped in the chat input, Escape doing nothing) |
| [1.5.7-rc4](#v1-5-7-rc4) | 2026-09-20 | **Release candidate 4.** `ingest_osm_features` two-phase OSM vector ingestion + AST sandbox prompt guardrails, and a code-review pass fixing 7 real correctness/security bugs (credential rotation, silent over-export, a reintroduced agent-turn-stalling dialog, an equator/prime-meridian data-loss bug, an opacity-clobber regression, a profiler misclassification) plus a latent circular import |
| [1.5.7-rc3](#v1-5-7-rc3) | 2026-09-19 | **Release candidate 3.** Pre-release audit remediation and PyQGIS API modernization: minimum QGIS version reconciled to 3.28, `writeAsVectorFormatV3`/`QgsClassificationMethodRegistry` migrations replacing deprecated APIs |
| [1.5.7-rc2](#v1-5-7-rc2) | 2026-09-19 | **Release candidate 2.** Centralized settings keys, decoupled provider dependencies, hardened shapefile DBF laundering, shaded relief with blend mode, full-phase engineering self-review, and docs synchronization |
| [1.5.7-rc1](#v1-5-7-rc1) | 2026-09-19 | **Release candidate 1.** QGIS Processing Provider, OGC SLD export, point cluster renderers, OCHA layout elements, geodetics, token economy & caching, structured logging, proxy support, shaded relief, shapefile laundering, settings centralization, and architecture subdivisions |
| [1.15.6](#v1-15-6) | 2026-09-18 | **Stable.** Promoted from rc6, no code changes -- security/audit remediation, crash root-causes, rate-limit resilience, the orchestrator reliability pass, and the full Broadsheet UI redesign, across 6 release candidates |
| [1.15.6-rc6](#v1-15-6-rc6) | 2026-09-18 | Release candidate: search_web's dead duckduckgo-search dependency migrated to ddgs, found via an independent audit-verification pass of every RC5 open item |
| [1.15.6-rc5](#v1-15-6-rc5) | 2026-09-17 | Release candidate: router-confidence, field-width, and confirmation-gate fixes, plus the full Broadsheet redesign (single-scroll dock, inline safety-gate card, layer context picker) |
| [1.15.6-rc4](#v1-15-6-rc4) | 2026-09-16 | Release candidate: crash root-causes confirmed with real tracebacks, a tool-discovery router gap, a UI freeze reverted, and a Settings/chat/Activity visual redesign |
| [1.15.6-rc3](#v1-15-6-rc3) | 2026-09-15 | Release candidate: 2 more fixes on rc2 -- missing first-message echo, tool-argument shape validation |
| [1.15.6-rc2](#v1-15-6-rc2) | 2026-09-15 | Release candidate: 4 fixes on rc1 -- requests dependency, GDACS country filter, dock screen-clamp timing, prompt-preview-to-in-chat conversion |
| [1.15.6-rc1](#v1-15-6-rc1) | 2026-09-14 | Release candidate: fixes 27 of 32 findings from a full security/QGIS/API/performance/code-quality audit |
| [1.15.5](#v1-15-5) | 2026-09-13 | Patch: fixed another instance of the "'str' object has no attribute 'get'" crash, this one in Gemini usage parsing |
| [1.15.4](#v1-15-4) | 2026-09-13 | Patch: root-caused and fixed the "'str' object has no attribute 'get'" crash |
| [1.15.3](#v1-15-3) | 2026-09-13 | Patch: the user's own reply to a clarifying question wasn't showing up in the chat log |
| [1.15.2](#v1-15-2) | 2026-09-13 | Patch: requirement-gate questions now ask in chat instead of a separate boxed panel |
| [1.15.1](#v1-15-1) | 2026-09-13 | Patch: live-hazard-data requests could get refused despite real matching tools existing |
| [1.15.0](#v1-15-0) | 2026-09-13 | Gemini prompt caching (automatic, implicit) + cache-hit visibility for Gemini and Claude |
| [1.14.1](#v1-14-1) | 2026-09-13 | Patch: floating dock clamped to the screen after a report of the chat input row going missing |
| [1.14.0](#v1-14-0) | 2026-09-13 | Modularized the 47-rule base prompt by relevance; "hi" now ~3.2K tokens, down from ~23K originally |
| [1.13.1](#v1-13-1) | 2026-09-12 | Patch: a plain "hi" cost ~23K tokens from tool-router padding; word-boundary matching + stopwords fix it |
| [1.13.0](#v1-13-0) | 2026-09-12 | Rate-limit/task-size resilience: 429-aware backoff on all providers, adaptive pacing, mid-turn compaction |
| [1.12.0](#v1-12-0) | 2026-09-12 | Onboarding profile, Help auto-show, tidier tool-call summary; fixes a v1.11.0 accent-stripe regression |
| [1.11.0](#v1-11-0) | 2026-09-12 | Real-session UI fixes: bubble double-border, Activity tab rename, Help moved to menu |
| [1.10.0](#v1-10-0) | 2026-09-12 | UI & Chat Redesign: brand-accent blending, theme-reactive SVG icons |
| [1.9.0](#v1-9-0) | 2026-09-12 | Live Hazard Monitoring: NASA FIRMS/EONET + GDACS tools, dashboard freshness badges |
| [1.8.3](#v1-8-3) | 2026-09-12 | Patch: release zip was silently missing 4 relocated archive docs |
| [1.8.2](#v1-8-2) | 2026-09-12 | Docs-only: repo reorganization and documentation polish pass |
| [1.8.1](#v1-8-1) | 2026-09-12 | Patch: dashboard OSM-blocked basemap + canvas not following new layers |
| [1.8.0](#v1-8-0) | 2026-09-12 | Cartographic Intelligence: visualization selection, real QA gate, isochrone bands |
| [1.7.1](#v1-7-1) | 2026-09-11 | Patch: portrait print-layout body/footer overlap fixed |
| [1.7.0](#v1-7-0) | 2026-09-11 | Security & Logistics: GDPR export, undo/rollback, sandbox Tier 2, network-aware routing |

The detailed narrative entries below are unchanged -- this table is purely an additive index on
top of them.

<a id="v1-20-1"></a>
## [1.20.1] — 2026-12-26 — Patch release 1.20.1. No breaking changes -- requires QGIS 4.2+. Fixes the three serious bugs of 1.20.0 (downloaded layers keep their file, the WorldPop raster survives the lookup cache, print layouts show the whole area), works through the 1.20.0 review findings and rebuilds the chat panel and windows.

Patch release for the 1.20.0 merged findings register: the three P0 items (PLAN-117, below), then phases 2 to 7 and the fixes from the full test of the test build (PLAN-118 to PLAN-129, listed in the "Folded into 1.20.1" sections above). No breaking changes; QGIS 4.2+. Live-tested in CI on QGIS 4.2.2 and 4.4.0; released only after the hand test in desktop QGIS on Windows (row C45). Prepared 2026-12-26; the date below is the day it was prepared, not the release day.

- **Downloaded layers keep their file (R01):** a web-address GeoJSON, GeoPackage, GeoTIFF or zip, and the OSM, boundary, footprint and HDX fetches, now read a copy kept in the project's data/00_raw/downloads folder (the QGIS profile for an unsaved project), made before the layer. On 1.20.0 the layer read the temporary download that was deleted next, and in QGIS 4.2.2 on Linux it then read 0 of 3 features. A copy that cannot be made is now an error, not a success.
- **WorldPop raster survives the lookup cache (R03):** the 30-minute cache no longer deletes the raster a WorldPop layer reads, or any file outside the system temporary folder.
- **Print layouts show the whole area (R02):** the main map is zoomed to its area after its frame has its final size and checked; a map that would still leave part out fails instead of reporting success. On 1.20.0 a Jordan-sized layer printed latitudes 29.52 to 33.04 of 29.19 to 33.37. The CRS and scale line now gives the scale the map prints at, also on A3.

<a id="v1-20-0"></a>
## [1.20.0] — 2026-12-24 — Stable release 1.20.0. No breaking changes -- requires QGIS 4.2+. Built first for humanitarian aid operations, and the sum of the 1.20.0 release candidates 1 to 26 since 1.18.5, the last published release: flood, engineering and hydrology tools (screening models, never opened in HEC-RAS), OCHA, HDX, Copernicus emergency mapping and security data finders, reports and maps that state where their data came from, audit fixes so nothing is undone or overwritten without your confirmation, and many fixes from the smoke runs and the Windows crisis runs.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc11 (release candidates rc12 to rc26, pull requests 801 to 900), plus the rc11 content:

- Built for humanitarian aid operations: Humanitarian work is what this plugin is built for: rapid crisis and base mapping (boundaries and P-codes, OpenStreetMap, building footprints, satellite scenes, damage exposure), assessments and field data (sampling frames, population exposure, survey indicators), logistics and access (service areas, hubs, routes, critical links), severity and needs mapping in the JIAF style, and situation-report layouts with legend, sources and a handling note. Every step is shown and every figure carries its source, so a result can be checked before it goes into a report or a funding decision.
- Reports and maps say where their data came from: A source check now prints a Data source line, or says plainly that no source record is stored. Report footers hold all their lines and end on the page, a long layout title shrinks to fit its title bar, the scale bar is sized from the map scale, and layout pages render without a screen.
- Nothing is undone or overwritten without you: From the 2026-12 audit: the model can no longer approve its own undo or overwrite, QGIS classes are blocked in generated scripts, scripts see database layers only as a copy, attaching a file runs as the chat's task and never beside a running request, no tool runs inside another, a removed layer stops the loop, a stopped MCP server runs nothing, and a QGIS crash when a layer is removed mid-read is fixed. Stop and an untick now end a model call already in flight, Ollama included.
- Downloads and data finders, fixed from the PC run: A large boundary download always waits for your Apply card, a file loaded from HDX keeps its licence, publisher and dates in the layer's own metadata and no HDX file address reaches the reply, a question about whether open data exists is answered instead of answered with a question, and a blank final answer after a tool call gets one request to answer. The persona chosen in onboarding survives Settings, GDACS honours 'last week', flood design refuses sources from earlier turns, and an Overpass failure tells the model that no count exists.
- QGIS stays up on long requests: Categorized styling on a layer with no geometry (a table) is refused with a message instead of crashing QGIS 4.2.3; query results on virtual layers are stored as snapshots, so a chain of virtual layers no longer freezes QGIS while the map draws (seen in a Yemen run); Stop now also ends a rate-limit or retry wait; a re-read after a layer change no longer trips the loop guard, and a call that would change nothing says it is already done instead of asking you to confirm again.
- OCHA figures and boundaries, fixed from the crisis runs: fetch_hapi_data joins on the field that really holds OCHA's codes (checked on the Iraq, Yemen, Lebanon, Syria and Ukraine boundaries) and says which field it used; a request that names HAPI or IPC phases is no longer steered to a WorldPop population estimate; a join that matches nothing is refused instead of giving a table with no map; boundaries downloaded from HDX carry their licence, publisher, data date and HDX page in the source record and in Layer Properties; an official boundary zip opens its polygons, not its points.
- HOT OpenStreetMap exports from HDX: load_hdx_resource now loads the HOT OpenStreetMap exports that HDX lists (health facilities, for example), fetched only from HOT's own download host as HDX's record names it; it opens the data file inside the zip, and the layer keeps its features (they were counted as 0 before). The ODbL licence and the OpenStreetMap credit stay with the layer.
- Dashboards save on Windows: The situation dashboard adds USGS earthquakes (magnitude 4.5 and up, last 30 days) as a fourth source and says which sources failed and which had nothing; the reply names the basemap the page was really built with, or says it has none; a default dashboard or workflow-report file name is shortened so the whole path stays under 240 characters (Windows refused a 286-character path), a failed save says whether the path is too long or the folder is missing, and a folder path you type as an answer is accepted.
- Downloaded boundaries keep drawing on Linux: A boundary, building-footprint, OpenStreetMap or HDX-file layer used to read the temporary download, which is deleted right after the layer is added; on Linux (and likely macOS) the layer then drew nothing after a few minutes and a print layout made from it came out empty. The layer now reads a copy of its own, named after the layer, so a layout footer also names that file instead of a temporary one. Windows was not affected.
- Smaller fixes: TRUE and FALSE in a layer filter work (the data source read them as field names); a GeoPackage export of a layer with its own fid field no longer times out; the WorldPop default year is the newest year that has a file; update_task accepts task_N ids; the project-notes database file is always closed, so Windows does not keep it locked; error traces reach the QGIS log as class and code line only.
- Security and privacy from an outside audit: A web address the model names is checked once and the download connects to that checked address, with no second lookup that could be pointed at your local network; the API trace moved to a private folder in your QGIS profile, kept 7 days; a new profile starts with cloud data protection on Warn only (a saved Off is kept); Settings > Privacy has 'Allow the assistant to run scripts it writes', on by default, so model-written scripts can be turned off on a sensitive machine; SECURITY.md says plainly that script isolation is not an operating-system sandbox.
- Ready for translation: 167 interface strings now go through Qt translation and the translation loader looks in the right folder, so a language file can be added. No translation ships in this release.
- A clean release zip: Two stray folders that earlier candidates shipped inside the zip (about 400 test files) are gone, and the build now fails if an unexpected top-level folder would be packed.
- Clean secrets, code and QGIS 4 scans: Rebuilt on 2026-12-24 for plugins.qgis.org's upload checks. Its detect-secrets scan of the first 1.20.0 upload reported five findings, none of them a real secret: three fixture checksums are now written as sha256 values, and two code comments were reworded so they no longer look like a token or a password. Its Bandit check then blocked the version on nine deliberate patterns (a seeded random generator for a statistical simulation, an XML parse that already refuses entity declarations, and the argument-list subprocess calls of the command-line connections); each of those lines now says why with a Bandit nosec note, and nothing behaves differently. Its QGIS 4 check then listed three old-style geometry names in the workflow-file layer lookup; they now use the QGIS 4 names, with the same result. No suppression file is shipped; CI now runs all three checks on the built zip.
- A grouped menu and the new repository address: Plugins > Cartogen AI now reads in groups: the panel; Connections and Settings; Open workflow file and the local MCP server, which is ticked while it runs; Help last. The entries keep their names. The project moved to github.com/BARON-sudo/cartogen-ai-qgis-plugin, and the plugin's homepage, issue tracker and documentation links point there.
- Flood and engineering tools: New engineering tools (cut and fill, HAND, bathtub flood footprint with depth classes, stream network, viewshed, sub-basin delineation, an engineering sheet layout) and a flood hydraulics chain: a water surface profile with hazard-to-people classes (rating from depth and velocity, Defra/EA FD2321/TR2) and an ensemble over two DEMs. Screening models, not engineering sign-off: nothing here has been validated against HEC-RAS, HEC-HMS or a gauge.
- Watershed size checked on real sites: delineate_watershed no longer uses one small fixed window. It starts at 8 km and grows until the basin is whole (the area stops changing), averaging the DEM to coarser cells only when the cell limit forces it (never coarser than 120 m), and it says which window and resolution it used and whether the basin closed. On eighteen US stream gauges in eighteen states that it was never tuned on, with USGS's own published areas as the answer, the old tool came within 10 percent on none of the first six (four refused, two cut off by 43 and 57 percent); the new one comes within 10 percent on fifteen of the eighteen. Three of those fifteen were not confirmed whole by the tool itself, which says so and refuses a peak flow there. One site (a flat spring-fed valley in Arizona) never closes and its area is unusable. Two (Montana +12 percent, Pennsylvania -17 percent) close but are wrong, misses that are recorded, not tuned away. You can also give it a line layer of the real stream network (stream_layer, for example national hydrography or OpenStreetMap waterways) to burn into the DEM: it fixes the flat-valley case (Arizona goes from unusable to -4 percent) but is not a general improvement (on 24 gauges it confirms more basins whole, 18 against 16, and also produces more confidently wrong ones, 4 against 2), so it is opt-in and the reply says the basin follows the lines. Only basin size was checked, only in the United States; discharge and flood depth are still screening models, not validated against HEC-RAS or a gauge. The full record is docs/validation/HYDROLOGY_PORTABILITY_2026-12-04.md.
- OCHA humanitarian figures on the map: Humanitarian figures from OCHA's own API on the map: fetch_hapi_data puts population, food insecurity (people in IPC phase 3 or worse), conflict counts, displaced people, people in need, organisations working in each area, rainfall anomaly, market food prices and appeal funding on a map by state or district, joined to the boundaries in the project, with the source datasets and dates named in the reply. No key is needed. Where the source holds data only by district, state values are a roll-up and the reply says so; conflict figures are counts of reported events, not individual incidents. Tried on Sudan with the real OCHA boundaries.
- Official US hydrology data: Official US hydrology data without hunting for it: fetch_atlas14_rainfall gives NOAA's design rainfall for a US point (and the source sentence the design-flood tool asks for), fetch_usgs_gauges and get_usgs_peak_flows bring in the USGS stream gauges and what each river actually peaked at, fetch_usgs_basin_outline adds USGS's own basin for a gauge and compares it with your delineated basin, and fetch_nhd_flowlines adds the national stream lines that delineate_watershed can follow. US only; each says so elsewhere. No key.
- Land cover and soil texture: Land cover and soil texture without hunting for them: fetch_worldcover adds a window of ESA WorldCover (10 m land cover, worldwide) in the official colours and counts the share of each class inside a basin you delineated; fetch_soilgrids_texture gives sand, silt and clay by depth and the USDA texture class at a point. Neither invents a curve number or a hydrologic soil group, and each reply says where those come from. No key.
- Security and access data finder: Published security, access and attack data found with handling rules: find_hdx_security_datasets searches HDX for aid-worker incidents, attacks on health care, UNOSAT damage assessments, road-access constraints, border crossings and security incidents, shows how recent each dataset is and its licence, and puts rules in every reply (counts per area unless points are asked for, name the source and date, never say who was responsible, never call a count complete). Where nothing exists, such as landmine contamination, it says so.
- Copernicus emergency mapping: Real flood and damage maps from satellites: find_copernicus_ems_activations lists the events Copernicus emergency mapping has covered, and load_copernicus_ems_activation puts one on the map (the area, the flood extent and depth layers with their official styles) with the product statistics, the satellite images and dates, and the attribution. It says which layers are analyst observations and which are modelled, and never calls an extent complete.
- Internet outage events: Internet disruptions as a security signal: fetch_internet_outage_events lists the country-level connectivity drops that IODA (Georgia Tech) detected, with start, duration and detection source. It says an event gives no cause, that no event does not prove normal service, and quotes IODA's own copyright notice.
- HEC-RAS exchange: export_hecras_geometry writes the documented HEC-RAS GIS import file and a results file of the plugin's own water levels; compare_with_hecras_results reads a HEC-RAS profile table and judges per-station water level against a pass band fixed beforehand; compare_flood_depth_rasters compares the plugin's flood-depth raster with a RAS Mapper depth export (wet-area fit and depth differences). The import file has NOT been opened in HEC-RAS and no parser has read a real HEC-RAS output; the pass bands are this plugin's own convention.
- Backup OpenStreetMap servers: When the main Overpass server fails, the OSM download tries two backup servers (overpass.kumi.systems, overpass.private.coffee) after two attempts on the main one instead of four, so the first backup is tried after about 73 seconds, not about 158. A checkbox in Settings turns the backups off (then the main server gets four attempts). Whether the two backup servers actually answer has not been seen: the developer's sandbox cannot reach any Overpass host.
- Fixes from the test runs: A lost API key after a restart (the read-back failed and the session copy was not kept) is fixed; HDX dataset ranking now penalises results unrelated to the request; the workflow-file dialog explains which numbers a file uses; the JIAF write card shows the statement and open validation items; a worldwide event-feed request without an area now warns, and an unnamed Processing result says it is scratch and how to remove it; a zero-feature extract now names the field that really holds a quoted value and offers near spellings; the access-gap result says what its speed rests on; tests that never ran now run.
- Population raster units: estimate_population_exposure also reads the raster's largest cell value: a density raster read as head-counts (or the reverse) now adds raster_unit_warning to the result. The bound is this plugin's own and it warns, it does not refuse.
- HDX: official data, one file at a time: find_hdx_official_datasets(iso3) lists the official OCHA datasets HDX has for a country (administrative boundaries and population statistics) with their licence, the age of the data and the call that loads each, and names what is missing and what to use instead (HDX has no official boundaries for Jordan and no national population statistics for Yemen on 2026-12-04). load_hdx_resource puts one file of an HDX dataset on the map: the file address is read from HDX's own record, only files HDX hosts are fetched, a large file waits for your Apply, and the layer keeps the publisher, licence and dates for reports. search_hdx_datasets now returns resource ids, sizes and dates. Checked against the live HDX API; the load into QGIS has not been seen in desktop QGIS.
- Nothing half done is shown: The hosted Cartogen AI connection and the Manage account button are gone from Settings and the quick switcher: no hosted service exists, so they could never work (the three connections that work are OpenRouter, Gemini and Ollama; a saved hosted choice falls back to the default). The persona readiness panel no longer lists features that are not built or release numbers; it shows what is built or available, what is out of scope and what is declined. Viewshed and line of sight, wrongly listed as not built, are listed as available. The user guide no longer describes a docked plan strip or a hosted account.
- Measuring the model: tools/eval_tool_choice.py measures which tool a model reaches for first on ten fixed prompts, through a signed-in Claude Code CLI with no API key; docs/BENCHMARK.md fixes the scoring before any number and docs/BENCHMARK_RESULTS.md is derived from the result files. First run (CLI bridge only): 17 of 30 first moves called a needed tool; every miss was a look at the project first, never a wrong analysis tool. No native API provider has been measured.
- Known limits: Hydrology and flood tools are screening models: nothing in them has been validated against HEC-RAS, HEC-HMS or a gauge, and basin size was checked only at US stream gauges. The OpenStreetMap backup servers (Overpass) and the Geofabrik download were not reached from the cloud test machines, and the keys-and-data items (ACLED, ReliefWeb, Kobo/ODK, GloFAS/CHIRPS, JIAF validation) need your own keys or files. Script isolation runs a model-written script in a separate process with blocked modules; it is not an operating-system sandbox, so turn scripts off in Settings > Privacy on a sensitive machine. With no proxy set, a download from a web address the model names does not go through QGIS's network stack, so a company certificate held only in QGIS's own certificate store is not trusted for those downloads. A crash in a map-drawing thread seen only in test setups is mitigated, not ruled out. A chat router over several CLI accounts is built but held back from Settings, and the OAuth client is not part of this release.
- Verification: Checked by the offline suite and by CI on QGIS 4.2.2 and 4.4.0 (Linux and Windows jobs), and a real QGIS ran the tool, layout and report rows headless. Four crisis requests (rows L1, L5, L6 and C30) were run on Windows QGIS 4.2.3 by a computer-use test agent on rc23, rc24 and rc25, and each plugin finding was fixed at its cause; the last fixes were re-checked on rc26 with live data, headless in QGIS 4.2.2 and on a Windows runner (rows C30 and L6 and the path checks: 26 of 26 passed). There has been no complete hand test in desktop QGIS on Windows: which tool a model chooses, the wording of its replies and how the panel looks on screen are not covered by that evidence. The blank-boundary fix was checked in CI with a real QGIS 4.2.2 and 4.4.0: the download is deleted, the layer is reopened and all its features are still there. Install the attached zip, not the Source code archive.

<a id="v1-20-0-rc11"></a>
## [1.20.0-rc11] — 2026-12-04 — Pre-release 1.20.0-rc11. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc10: engineering and flood tools with a HEC-RAS exchange (screening models, never opened in HEC-RAS), a faster switch to backup OpenStreetMap servers, a population-raster unit check that reads values, fixes from the test runs, and a way to measure which tool a model picks first. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc10:

- Flood and engineering tools: New engineering tools (cut and fill, HAND, bathtub flood footprint with depth classes, stream network, viewshed, sub-basin delineation, an engineering sheet layout) and a flood hydraulics chain: a water surface profile with hazard-to-people classes (rating from depth and velocity, Defra/EA FD2321/TR2) and an ensemble over two DEMs. Screening models, not engineering sign-off: nothing here has been validated against HEC-RAS, HEC-HMS or a gauge.
- HEC-RAS exchange: export_hecras_geometry writes the documented HEC-RAS GIS import file and a results file of the plugin's own water levels; compare_with_hecras_results reads a HEC-RAS profile table and judges per-station water level against a pass band fixed beforehand; compare_flood_depth_rasters compares the plugin's flood-depth raster with a RAS Mapper depth export (wet-area fit and depth differences). The import file has NOT been opened in HEC-RAS and no parser has read a real HEC-RAS output; the pass bands are this plugin's own convention.
- Backup OpenStreetMap servers: When the main Overpass server fails, the OSM download tries two backup servers (overpass.kumi.systems, overpass.private.coffee) after two attempts on the main one instead of four, so the first backup is tried after about 73 seconds, not about 158. A checkbox in Settings turns the backups off (then the main server gets four attempts). Whether the two backup servers actually answer has not been seen: the developer's sandbox cannot reach any Overpass host.
- Fixes from the test runs: A lost API key after a restart (the read-back failed and the session copy was not kept) is fixed; HDX dataset ranking now penalises results unrelated to the request; the workflow-file dialog explains which numbers a file uses; the JIAF write card shows the statement and open validation items; a worldwide event-feed request without an area now warns, and an unnamed Processing result says it is scratch and how to remove it; a zero-feature extract now names the field that really holds a quoted value and offers near spellings; the access-gap result says what its speed rests on; tests that never ran now run.
- Population raster units: estimate_population_exposure also reads the raster's largest cell value: a density raster read as head-counts (or the reverse) now adds raster_unit_warning to the result. The bound is this plugin's own and it warns, it does not refuse.
- Measuring the model: tools/eval_tool_choice.py measures which tool a model reaches for first on ten fixed prompts, through a signed-in Claude Code CLI with no API key; docs/BENCHMARK.md fixes the scoring before any number and docs/BENCHMARK_RESULTS.md is derived from the result files. First run (CLI bridge only): 17 of 30 first moves called a needed tool; every miss was a look at the project first, never a wrong analysis tool. No native API provider has been measured.
- Known limits: Nothing in this build has been hand-tested on the Windows machine. The Stage 1 and Stage 2 hand-check sheets (docs/STAGE1_HAND_CHECKS_2026-12-03.md, docs/STAGE2_HAND_CHECKS_2026-12-03.md) list 16 rows to run. Still open: whether a model re-calls less after the access-gap speed note, whether the layout fixes pass row E3 on Windows, the real availability of the backup servers, and all keys-and-data items (ACLED, ReliefWeb, Kobo/ODK, GloFAS/CHIRPS, JIAF validation, a case-count file).
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2; some of it was run in a real QGIS 4.2.2 on Linux with no screen; none of it has been seen in desktop QGIS 4.2.3 on Windows. This is a pre-release for hand testing; 1.20.0 stable follows only after the named hand rows pass. Everything listed under 1.20.0-rc10, rc9, rc8, rc7, rc6, rc5, rc4, rc3, rc2 and rc1 still applies.

<a id="v1-20-0-rc10"></a>
## [1.20.0-rc10] — 2026-11-30 — Pre-release 1.20.0-rc10. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc9: the text on the situation, field, change and epidemic-bulletin layout pages is now measured with the real font and shortened until it fits its box and clears the footer, 'what is at this point' accepts a distance in metres (converted correctly on a lat/lon layer), and a spatial report lists the data sources of fetched layers even when the layers were not named. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc9:

- Report page text fits its box: On the situation report, field report, change report and epidemic bulletin layouts the text (summary, figures, reading guide, sources and the standing note) ran past its box and over the footer in the 2026-11-29 Windows run (rows C20 and C25), because the box was sized by counting characters. The text is now measured with the real font and shortened until it fits, the standing note and the sources are never the part cut, a portrait report page gives its text panel room (it had 6 mm) and a landscape one 26 mm more. Measured in a real QGIS 4.2.2 for all four templates in both orientations. Not changed: the epidemic bulletin legend still lists the base layer.
- A distance in metres at a point: 'What is within 500 m of this point' on a lat/lon layer was turned into 0.005 degrees by the model itself, which is only roughly 500 m and wrong away from the equator. identify_at_point now takes radius_m (metres in any coordinate system); on a lat/lon layer it is converted for the latitude so the search is a true circle on the ground. Giving radius and radius_m together is refused, and a radius of one degree or more is still refused with the degrees explanation.
- Source lines in a spatial report: A spatial report written without naming layers (the 'source check' of row W3) had no 'Data source' line although the boundary layer carried a source record. The report now lists the layers that carry a source record (at most 10) when no layers are named; naming layers works as before.
- Known limits: The 2026-11-29 Windows run (QGIS 4.2.3, Gemini and Codex CLI) found faults not fixed here: a 1 km task grid over a large area was made instead of refused on Gemini (D5; the Codex CLI refused it correctly), the read-only SQL tool failed on a sort request (B1), loading the same file twice adds a second layer (C1), an elevation profile is placed over other items (E3), and the Antigravity connection check answered ACCOUNT DISABLED (403) from the Google account. Smoke row C28 failed only because the test did not reply yes to the 'Why this prompt' panel; its card now says so. W2 passed.
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2 and was run in a real QGIS 4.2.2 (Linux, no screen); none of the new fixes has been seen in desktop QGIS 4.2.3 on Windows. Everything listed under 1.20.0-rc9, rc8, rc7, rc6, rc5, rc4, rc3, rc2 and rc1 still applies.

<a id="v1-20-0-rc9"></a>
## [1.20.0-rc9] — 2026-11-28 — Pre-release 1.20.0-rc9. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc8: a raster cell size larger than the whole input layer (the mesh-to-raster tool) is now refused before it runs, with a plain message and a suggested size, instead of failing with an unreadable error. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc8:

- A cell size larger than the data is refused up front: Turning a mesh into a raster with a cell size far larger than the mesh (for example 5 on a mesh 0.01 degrees wide) failed in QGIS 4.2.2 with 'Could not write raster block: writeBlock() called on read-only provider', which never mentions the cell size. The request is now refused before anything runs, with a plain message that names the cell size and suggests a smaller one. A cell size given in other units than the layer's (metres on a degrees layer) is never refused by mistake, and a sensible size still builds the raster.
- Known limit: Smoke row C28 and the repeat-download rows W2 and W3 were reproduced and fixed in a real QGIS 4.2.2 on Linux (rc7 and rc8), not on Windows 4.2.3, and it is not known whether the testing agent's Cancel and Apply clicks reached the plugin in the 2026-11-25 run. Those rows still need the testing agent's re-run on your machine.
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2, and the cell-size case was run in a real QGIS 4.2.2 (Linux, no screen); none of it has been seen in desktop QGIS. Everything listed under 1.20.0-rc8, rc7, rc6, rc5, rc4, rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc8"></a>
## [1.20.0-rc8] — 2026-11-27 — Pre-release 1.20.0-rc8. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc7: a second download of the same file in one session no longer fails with 'timed out' (the second request was answered from QGIS's own cache and never delivered its data), and the cause of the large-download card's empty boundary download (smoke row C28) is now found and fixed. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc7:

- A second download of the same file works: The second download of the same file in a session (for example the same country's boundary again) used to be answered from QGIS's own network cache, and that answer never delivered its data, so it ended as 'timed out' within a fraction of a second while the first download had worked. Downloads that stream a large file now always ask the network, never the cache.
- The empty boundary download of smoke row C28 is explained: The 5 MB geoBoundaries download on the large-download card added no layer because the file came through QGIS's streamed reply, which handed back only its first 1 MB, and the truncated file would not open as a layer. That was fixed in rc7 (streamed reads over 1 MB are read to the end). It was reproduced in a real QGIS 4.2.2 (Linux, no screen) with the rc5 code (the Apply answered success and added no layer) and shown fixed with the rc7 code (the layer is added, 335 features).
- Known limit: This was reproduced and fixed in QGIS 4.2.2 on Linux, not on Windows 4.2.3, where your hand rows ran. It is also not known whether the testing agent's Cancel and Apply clicks reached the plugin in the 2026-11-25 run: the log has no line for them. Smoke row C28 and the repeat-download rows W2 and W3 need a hand re-run.
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2 (including live tests of the 3 MB streamed read and of a cached file downloaded three times); none of it has been seen in desktop QGIS. Everything listed under 1.20.0-rc7, rc6, rc5, rc4, rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc7"></a>
## [1.20.0-rc7] — 2026-11-26 — Pre-release 1.20.0-rc7. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc6: a boundary download that arrives cut short, as a web page or as a Git LFS pointer is now caught before it is saved and the chat says which, a streamed download over 1 MB is now read to the end, and every Apply on a confirmation card now leaves a line in the plugin log. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc6:

- A damaged boundary download is caught and named: A boundary file that arrived cut short, a web page (a proxy or sign-in page answering instead) or a Git LFS pointer used to be saved as a boundary file and then fail to open as a layer with no reason. The download is now checked before it is saved, and the chat says which of these it was (it names what was received, never its contents).
- A big streamed download is read to the end: A direct (not redirected) streamed download over 1 MB could come back as only its first chunk and look complete. It is now read to the end. geoBoundaries normally redirects, which was read in full already, so this may not have been behind any boundary failure you saw.
- An Apply leaves a line in the log: Pressing Apply on a confirmation card now writes one metadata-only line to the plugin log: the tool name, whether it succeeded or failed, how long it took and the error type. It never records the arguments or any content. Before this, an Apply left no trace at all.
- Known limit: Smoke row C28 (the large-download confirmation card) is still unexplained: the earlier note that the Apply ran and added nothing is NOT supported by the plugin log, so it is not established that the Apply or Cancel clicks reached the plugin. The three boundary fixes in rc6 and rc7 were found by reading the code and are not shown to be its cause. If C28 still fails in rc7, the new Apply log line will show whether the Apply ran.
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2 (including a live test of the 3 MB streamed read); none of it has been seen in desktop QGIS. Everything listed under 1.20.0-rc6, rc5, rc4, rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc6"></a>
## [1.20.0-rc6] — 2026-11-26 — Pre-release 1.20.0-rc6. No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc5: a boundary download that adds no layer now says so in chat, and a second download of the same boundary in one session downloads it again instead of reusing a file that was already deleted. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc5:

- A boundary download that adds no layer now says so: fetch_geoboundaries and fetch_hdx_admin_boundaries used to answer success with nothing on the map in three cases: geoBoundaries gave no file link for that boundary, the downloaded file would not open as a layer, or the file path was missing. Each now returns a plain error that says no layer was added and why, and an empty answer is no longer remembered.
- A second download of the same boundary works: After a boundary layer was added its temporary file was deleted, but the download step kept the file's path and reused it: the second request for the same country and level in a session then got a path to nothing and no layer. A remembered download is now reused only while its file still exists, otherwise it is downloaded again (geoBoundaries, HDX admin boundaries, WorldPop).
- Known limit: The first real download in smoke row C28 (Apply pressed, no layer and no reply for 8 minutes) is not explained by either fix: its log has no line for the Apply step. If it still happens in rc6, that is new information.
- Not hand-tested: Everything above is checked by the offline suite and by CI on QGIS 4.2.2; none of it has been seen in desktop QGIS. Everything listed under 1.20.0-rc5, rc4, rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc5"></a>
## [1.20.0-rc5] — 2026-11-24 — Pre-release 1.20.0-rc5: No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc4: the detect line on each CLI page in the Connections window no longer stays on Looking... A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc4:

- The detect line no longer stays on Looking...: Going away from the Connections window and back used to blank every CLI page to Looking... and start a slow search of the computer again, so the line could read Looking... almost all the time. The automatic re-checks now keep the last answer on screen and reuse the earlier search; each program's answer appears as soon as it is known; a lookup still running after 60 seconds ends with a plain message and gives Detect again back; and one page failing to update no longer leaves the later pages on Looking...
- Known limit: The exact cause of the stuck line on the owner's Antigravity page was not reproduced (no real Antigravity program here), so this makes the window robust whatever the cause. If the line still reads Looking... in rc5, that is new information.
- Not hand-tested: Everything above is checked by the offline suite and, for the Connections window, by CI on QGIS 4.2.2; none of it has been seen in desktop QGIS, and nothing was run against a real Antigravity program. Everything listed under 1.20.0-rc4, rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc4"></a>
## [1.20.0-rc4] — 2026-11-24 — Pre-release 1.20.0-rc4: No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc3: the Connections window now gives a checked Antigravity CLI its tick and shows the drop-down arrow on every model box, and a request that names a table file (CSV or Excel) now offers the loader tool. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc3:

- A checked Antigravity CLI gets its tick: The Connections list showed Antigravity as in use with no tick, because that program has no command that says whether you are signed in. A passed Check connection now earns the tick. A found program you have not checked still shows a filled dot, not a tick.
- Model boxes show their drop-down arrow: The model box on every Connections page was drawn without its arrow, so it looked like a plain text field and only automatic seemed possible. The arrow is back: Claude Code and Codex list their built-in names, and Antigravity lists the models its program reports.
- A table file in the request offers the loader: A request that names a CSV or Excel file now offers the tool that loads it, so the model no longer has to guess.
- Known limit: The detect line on a CLI page can stay on Looking... when the program is slow to answer its version query. Not reproduced; not fixed.
- Not hand-tested: Everything above is checked by the offline suite and, for the Connections window, by CI on QGIS 4.2.2; none of it has been seen in desktop QGIS. Nobody has run a real Antigravity program against it. Everything listed under 1.20.0-rc3, rc2 and rc1 still applies (smoke rows C28 and C29, issue 510 Connections).

<a id="v1-20-0-rc3"></a>
## [1.20.0-rc3] — 2026-11-23 — Pre-release 1.20.0-rc3: No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc2: a travel time or reach with no road speeds now uses stated, assumed speeds by road class instead of one flat 50 km/h, and the tools that assume road speeds share one table. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc2:

- Travel times with no road speeds use stated class speeds: A fastest-route reach, travel-time matrix or delivery route on roads that have no usable speed (only 0.9 percent of Jordan's roads have one) used one flat 50 km/h on every road. If the roads carry a class field (fclass or highway), the run now uses an assumed speed per class (motorway 100, primary 70, residential 40 km/h and so on) instead. The speeds are applied on an in-memory copy, so your layer is never changed. Every result says the speeds are assumed, names the class field and counts the roads, and calls the time an estimate. A speed field you supply always wins; with no class field the flat default stays.
- One table of assumed road speeds: estimate_road_speeds and build_composite_impedance_field used different numbers for the same road class (primary 70 against 60, residential 40 against 30). They now read one table; the composite tool keeps its surface and slope penalties on top.
- Known limits: The class speeds are an assumption from public routing profiles. They have not been checked against a known journey, and nobody has compared them with the old flat answer on a real network, so how far results move is not known. The critical-links tool still uses the flat default speed. Country scaling stays in estimate_road_speeds (15 countries; Yemen is not one).
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS (smoke row C29). Everything listed under 1.20.0-rc2 and 1.20.0-rc1 still applies, including the large-download Apply card (row C28).

<a id="v1-20-0-rc2"></a>
## [1.20.0-rc2] — 2026-11-23 — Pre-release 1.20.0-rc2: No breaking changes -- requires QGIS 4.2+. Built on 1.20.0-rc1: a large boundary or building download now waits for your Apply on a confirmation card, the Sentinel and elevation fetches record where their data came from, and a confirmation card from a download tool now gets its Apply button. A pre-release for hand testing; it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.20.0-rc1:

- A large download waits for your Apply: Admin boundaries from geoBoundaries and HDX and building footprints above your size setting (50 MB by default) now stop at a card that shows the size, the source and its licence. Only your Apply downloads the file. Before, the model was asked to check with you and could approve the download itself; that option is gone from the tools the model sees.
- The confirmation card for a download now has its Apply button: A card returned by a download tool, including the Sentinel-2 download from rc1, was passed to the model but never registered as a pending confirmation, and the Apply button is built only from pending confirmations. Found by reproducing it offline; fixed for every download tool.
- Elevation and Sentinel layers record their source: fetch_dem (Copernicus DEM) and load_stac_assets (Sentinel-2) now carry name, URL, licence, attribution, date and area on the result, the layer, the provenance sidecar and the report, like the other twelve fetch tools. The licence text is from the plugin's own table and is not checked against the provider.
- Workflow files: The three boundary and footprint tools stay allowed as workflow steps; a step that meets a large file stops at the card and waits for you. A file still cannot send an approval.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS. Nobody has seen the card or pressed Apply yet (smoke row C28). Everything listed under 1.20.0-rc1 still applies.

<a id="v1-20-0-rc1"></a>
## [1.20.0-rc1] — 2026-11-23 — Pre-release 1.20.0-rc1: No breaking changes -- requires QGIS 4.2+. The sum of about 360 merged changes since 1.18.5: field personas, spatial statistics, map looks, geometry editing, Processing models, a routing fix and stricter protection of sensitive layers. A pre-release for hand testing: it is promoted to stable only after named hand rows pass.

No breaking changes; QGIS 4.2+. Everything since 1.18.5:

- Personas and persona tasks: Fifteen persona packs choose the offered tools, tasks and map styles for the kind of work you do, with a picker and a readiness panel. 52 persona tasks and colour-blind and red/green style rules are included.
- Spatial statistics and health rates: Moran's I and Local Moran, Getis-Ord Gi* hot and cold spots with false-discovery correction, Kulldorff spatial scan, and health rates, relative risk, SMR and smoothing with a small-number flag.
- Land cover, change and map looks: Spectral indices, raster time-series statistics, a from-to change matrix, management zones, official land-cover colours, change and hatch looks, and field, change and epidemic-bulletin layouts.
- Geometry editing and attribute tools: Edit one vertex, add or delete a part or ring, reshape, reverse, trim or extend lines, offset curves, copy features between layers with a field mapping shown first, identify at a point, virtual fields, constraints, defaults, conditional formatting, map tips and layer actions.
- Processing models and batches: run_processing_model, run_processing_batch and run_algorithm_in_place run only algorithms that were reviewed and approved; the in-place run is one undoable edit. Project datum transformations, custom CRS and canvas decorations are covered.
- Routing fix: Requests that need a route or service area now reach the routing tools (the tool list offered for them went from 34 down to 7), behind a safety gate.
- A map button in the chat: A one-shot map button asks the model to look at the current map before it answers.
- Protection fails closed: A layer whose protection tag, lineage, selection count, egress setting, trace redaction or MCP layer list cannot be read now counts as protected, and an explicit tag wins. The export gate refuses instead of guessing.
- Composite tools pass their arguments on: calculate_population_in_need and population_access_gap take raster_unit; classify_facilities_by_access and population_access_gap take the road-direction values and forward them. 42 new tools since 1.18.5.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS. Promotion to 1.20.0 waits on the named hand rows (issue 635 C21-C27, issue 380 B28/B32/B41, issue 510 Connections).

<a id="v1-18-5"></a>
## [1.18.5] — 2026-10-28 — Patch release 1.18.5: No breaking changes -- requires QGIS 4.2+. Fixes from the owner's live smoke run of 1.18.4, found by reading the plugin's own evidence folders: a GDACS request that names a country now returns only that country, Windows paths typed with single backslashes reach the tool intact, a geocoded place carries its bounding box, and update_task no longer answers 'Task ID None not found'.

No breaking changes; QGIS 4.2+. Everything since 1.18.4:

- GDACS alerts are limited to the country you name: fetch_gdacs_disaster_alerts has filtered by country since September, but the agent's own call path never passed the country on, so a request for Yemen fetched 86 alerts from around the world (1.18.4 smoke N7c and A7). The country is now passed. A new test reads the agent code and fails if any two-phase fetch call leaves out an argument the tool declares.
- Windows paths with single backslashes work: A model that writes C:\data\fixtures\before.asc with single backslashes lost the characters after \f and \b to JSON decoding, so the tool looked for a file that does not exist and the reply told the user to add the raster by hand (1.18.4 smoke D6). Control characters in a drive path are turned back into backslash and letter before any tool runs.
- A geocoded place brings its bounding box: geocode_and_enrich and geocode_batch now return the place's own extent in both coordinate orders. The model had a point for Aden but no area, then asked the user for a bounding box or searched for boundary layers instead of calling the satellite-scene and building tools (1.18.4 smoke A5, A6 and A13).
- update_task without an id: update_task with a missing id updated nothing and printed "Task ID 'None' not found" after a good fetch. It now updates the one open task, says plainly that there is no plan, or asks for the id when several are open.
- Evidence collector for hand tests: tools/collect_evidence.py is now in the repository: after each row it saves the log, screenshots, layer table and the plugin's own evidence folders and lists the tools called. In the first real run the log files were empty; that is not yet explained and the change that tries to fix it is not verified in QGIS.
- Known and open: The model typed key figures into a print layout that are not in the layer (B8); the elevation-profile print item sometimes renders empty in CI (#379); the cause of a script-worker crash (B7), a changed population figure between identical runs (C5) and an empty severity in the JIAF preliminary (E2) is not found because the matching evidence was missing.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS.

<a id="v1-18-4"></a>
## [1.18.4] — 2026-10-27 — Patch release 1.18.4: No breaking changes -- requires QGIS 4.2+. Fixes from the owner's hand run of 1.18.3 and a second self-audit: the damage score no longer ranks the most damaged district last, distances typed for a latitude/longitude layer are no longer read as degrees, a request that names a data source is no longer sent to a Map task, the IPC import names the area behind each problem, and a GDACS error is explained and retried. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything since 1.18.3:

- Damage score ranks the most damaged district first: calculate_damage_exposure_severity took the average of the SIGNED change (after minus before), so a district that lost value had the lowest number and scored 0 while unchanged districts scored 1. It now averages the size of the change. A second run on the same layer also read the first run's old column (QGIS wrote the new one as chg_mean_2); each run now reads the column it just made.
- Distances in degrees are caught: find_nearest_features said its distance was in metres but wrote degrees for a latitude/longitude layer; it now also adds distance_m in real metres. The blur tool (radius, grid cell), hotspot_analysis, simplify_geometry and interpolate_surface accepted 1000 on such a layer and used it as 1000 degrees; a value of 1 degree or more is now refused with the conversion (0.01 is about 1.1 km).
- A named data source gets its own tool: A request such as 'search HDX for health facilities datasets' or 'conflict events from UCDP' matched a 'Map health facilities' or 'Map conflict events' task whose tools could not do it, and a confirmation card for the wrong task appeared. Naming UCDP, GDACS, USGS, EONET, FIRMS or FTS, or searching datasets, now gives no task directive.
- IPC import names the area: import_humanitarian_table reported problem rows by number only; each issue now carries the area (P-code or name), and admin1_name, admin2_name, adm1_name and adm2_name columns are recognised as the area name.
- Clearer errors: obfuscate_sensitive_points given a plain table says it has no geometry and how to load points. A GDACS HTTP 400 is retried once with the documented query parameters, and any GDACS failure names the site and the kind of failure without quoting the raw error.
- Known and open: The elevation-profile print item sometimes renders empty in CI (#379); the cause is not found. In the 1.18.3 hand run the model did not call the survey tool (D3), exported instead of writing the field (D4) and planned an analysis instead of refusing a trigger with no threshold (S5); the tool router already offers those tools, so these are model choices. The change-layer legend (D6) needs a screenshot. Issues #362 and #380 stay open for their hand rows.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS.

<a id="v1-18-3"></a>
## [1.18.3] — 2026-10-26 — Patch release 1.18.3: No breaking changes -- requires QGIS 4.2+. Fixes from the owner's 2026-10-26 hand run of 1.18.2: a satellite search that can be limited by cloud cover, a route-risk buffer in real metres, a CSV with no coordinates that loads as a table, a task grid for one area without filtering the layer, clearer chat text, and a percent mode for forecast probabilities. The three 1.18.2 checks passed by hand; the fixes below are CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything since 1.18.2:

- Forecast triggers accept a percent column: evaluate_forecast_trigger has a probability_scale option: 'percent' reads the probability column and min_probability as 0-100 (70 means 70 percent) and prints the rule with a percent sign; a column outside the chosen scale is warned about. The default 'fraction' (0-1) is unchanged.
- Satellite search can be limited by cloud cover: search_stac_satellite_imagery takes max_cloud_cover (percent) and asks the service to apply it, returns the newest scenes first, echoes the filters and says plainly when nothing matches. Before, 'under 20 percent cloud' had no parameter, so unfiltered scenes came back and the table was padded from the model's memory.
- Route risk uses real metres: score_route_incident_risk applied its buffer distance in degrees on a route in a latitude/longitude CRS, so 500 meant 500 degrees and every incident counted as near. It now buffers in the local UTM zone and returns the polygon in the route's own CRS.
- A table with no coordinates now loads: load_tabular_data_as_layer could never load a CSV without coordinate columns: it told the model to omit the coordinate arguments, which only returned the field suggestion again, so the call repeated until the loop guard stopped the turn. The new as_table option loads it as a plain table, and loading the same file twice adds no second layer and says so.
- Task grid for one area without a filter: generate_mapping_task_grid takes aoi_where, a QGIS expression that limits the area to matching features, so a grid over one governorate no longer needs a filter set on the source boundary layer.
- Clearer chat text and write previews: A line break the model writes as <br> stays a line break instead of showing as text, and class text such as $< 0.2$ loses its dollar signs (prices are untouched). The confirmation preview for severity, presence-gap, population-in-need and damage-exposure now names the field and layer it writes instead of showing a comment.
- Known and open: Hand-verified on 2026-10-26 with the 1.18.2 build (QGIS 4.2.3, Gemini): borders between provinces visible, HDX Yemen ADM1 download, recolour at 25 percent keeping borders. Not yet explained: confirmation clicks on a search request and a UCDP download, layers added that were not asked for, one labels report (C5). Issues #362 and #380 stay open for their hand rows.
- Not hand-tested: The fixes above are checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of them has been hand-tested in desktop QGIS.

<a id="v1-18-2"></a>
## [1.18.2] — 2026-10-26 — Patch release 1.18.2: No breaking changes -- requires QGIS 4.2+. Every tool is now called once in real QGIS by a test, and what that found is fixed: a tool given a layer of the wrong kind answers with a message instead of failing, one tool no longer hangs on a vector layer, one overlay no longer crashes, and boundary downloads that redirect to another site (HDX) work again. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything since 1.18.1:

- Every tool is called in real QGIS by a test: A test now calls each of the 296 tools once in a real QGIS 4.2.2 in CI with layers that are missing, of the wrong kind or empty, and with data services that are unreachable, answer with an error page, or return JSON of the wrong shape. A tool may refuse with a message; it may not raise or hang. It found the problems listed below. It proves a tool does not crash; it does not prove the result is right.
- Wrong kind of layer: Naming a raster where a vector layer is needed (or the reverse) used to end in a bare failure in 28 tools. The tool registry now turns that error into a message that says what kind of layer the tool works on, and the raster tools check the layer kind before they run.
- A hang and a crash fixed: aspect_analysis given a vector layer ran for minutes with no result; it now refuses at once. score_route_incident_risk raised an error while styling its route overlay under QGIS 4's Qt 6; it now uses the Qt 6 value. NDVI, NDWI and NDRE named a vector layer as a band and failed with an attribute error; they now say the layer is not a raster.
- Downloads that redirect to another site: Two causes of a failed boundary download are fixed. (1) When a download link redirected to another site, the first request's Host header was copied onto the second request. HDX redirects to a signed Amazon S3 link, S3 took the bucket from that Host header and answered 403 SignatureDoesNotMatch; the same link downloaded with curl. Reproduced with the plugin's own download code and fixed: the download now returns the 4.98 MB HDX file. (2) A redirected step answered with 403, 407 or a 5xx status by a proxy or gateway is retried once through QGIS's own network settings (system or PAC proxy, proxy login, certificates). The geoBoundaries download of Yemen ADM1 worked on the owner's machine after (2); the HDX download has not yet been retried with (1). A failed boundary download now tells the user which site refused or could not be reached, what kind of failure it was and what to try, and no longer prints the signed link (it carried an access key and token).
- Boundary layers keep their borders: A boundary layer (ADM1, ADM2) now draws light grey areas with thin white borders between them, and recolouring it or making it transparent fades the fill only, so the borders between provinces stay visible. Before, 25 percent opacity applied to the whole layer including its outline and the borders disappeared.
- Known and open: Issues #362 and #380 stay open for their hand rows. The 1.18.1 hand-test results have not come back, so none of the 1.18.1 changes is hand-verified. The Yemen ADM1 download has not been retried on the machine where it failed. Not changed: undo of rename_field and delete_field, and temporary layers from tools other than add_point_layer.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS.

<a id="v1-18-1"></a>
## [1.18.1] — 2026-10-25 — Patch release 1.18.1: No breaking changes -- requires QGIS 4.2+. Fixes from the 1.18.0 hand run and the open-issue review: the legend fits its frame, the footer warning stops crying wolf, layouts keep the name you ask for, charts and profiles say whether they drew, one Log Messages tab, fewer wrong plans, undo of a new field, and a hand test that costs no API money. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything since 1.18.0:

- Legend and footer on print layouts: The legend no longer has an entry cut in half: its text and symbols shrink in steps, then the layers drawn underneath are left out and the legend title says how many. The footer check accepts a shortfall no bigger than its own padding, which removed a 'may not fit' warning on a footer that fit, and the result now reports the footer's needed and available height so a wrong warning on your fonts can be read from the evidence folder. A layout keeps the name you ask for (Big Map stays Big Map; the old Layout_ spelling still finds it).
- Charts and profiles say whether they drew: Adding a chart or an elevation profile to a layout now renders that item once and tells you whether it drew data or only axes, and what to check when it drew nothing. A test renders the profile five times in CI to catch a flaky render; it has not shown one.
- One Log Messages tab: The plugin logged under about 27 tags, so QGIS opened about 27 tabs, one of them spelled CartogenAi beside CartogenAI, and the model_call lines the cost table needs were not in the tab the README tells you to save. Everything is now in the single CartogenAI tab, with the component name at the start of the line.
- Fewer wrong plans: A plain operation request is not answered with a mapping task plan any more (a replay of 385 plain prompts: 34 wrong before the first fix, 7 after it, 2 now, both right). 'Draw contour lines of the dem every 100' no longer starts a DEM download and a workflow plan when a DEM layer is already loaded. A listing tool that repeats now stops with a message naming the next tool.
- Undo of a new field: Undoing add_field removes the new field while it is empty; once it holds values, undo refuses, says so and changes nothing. Deleting a filled field stays a deliberate step that asks.
- Point layers are kept or called temporary: A point layer the assistant adds is kept in the project's results GeoPackage when the project is saved, so it is there after reopen; in an unsaved project the reply says it is temporary and why. Other tools that write temporary layers (incident, hazard and event layers) are not changed.
- A hand test that costs no API money: The hand-test bundle now has a script that you run once in the QGIS Python console: it builds its own project, makes about a dozen layouts, measures the legend, footer, names, presets, profile, logo and sign-off, and exports the pages. A checker reads what you send back. The remaining rows need a person and a model and each starts from its own stated state.
- Known and open: Issues #362 and #380 stay open for their hand rows (animate, elevation profile, linked charts, merge, raster conversion), because they depend on what the model answers. Not changed: undo of rename_field and delete_field, and temporary layers from tools other than add_point_layer. A clean-profile install and an in-place upgrade have not been run on this line since rc6.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2; none of it has been hand-tested in desktop QGIS. How the legend and footer look on your own fonts is exactly what the new layout script measures on your machine.

<a id="v1-18-0"></a>
## [1.18.0] — 2026-10-25 — Stable release 1.18.0: No breaking changes -- requires QGIS 4.2+. The sum of the 1.17.0 release candidates 42 to 52 since 1.16.3: many more QGIS actions by plain request, safer exports of sensitive layers, print layouts with credits, page sizes A3 to A1, map profiles with branding and sign-off, and the disclaimer wording. Mostly CI-checked, not hand-tested (see Not hand-tested).

No breaking changes; QGIS 4.2+. Everything after 1.16.3 (the 1.17.0 release candidates 42 to 52):

- What this release is: 1.18.0 is the sum of the 1.17.0 release candidates 42 to 52 since the last stable build, 1.16.3. Unlike earlier stable builds it is not an rc that passed its own hand test: rc44 to rc46 and rc48 were hand-tested in desktop QGIS (in part), rc50 for 20 of its 87 rows, and everything else is checked by the offline suite and by CI on QGIS 4.2.2 only.
- Many more QGIS actions by plain request: About 296 tools and about 435 approved Processing algorithms: editing, data sources, symbology and labels, print-layout charts, atlas and elevation profile, point cloud, vector tile and 3D tiles layers, raster calculator, layer groups, project CRS, bookmarks and selections, a watershed tool, sourced web research, Excel and CAD export, statistics and raster to polygons. Describe the job without naming the algorithm and the assistant finds it.
- Cheaper and steadier requests: About a third fewer tool definitions are sent with each request, requests are no longer answered by an unrelated task plan, undo reaches back a few messages, long runs are bounded, and four calls to QGIS methods that do not exist were fixed and a test now blocks any new one.
- Sensitive layers and exports: An export or atlas whose map draws a RESTRICTED or SENSITIVE layer, including a layer made from one by merge or rename, waits for your confirmation. A publication export is refused until the layout has a title, legend, scale bar and north arrow, has no protected layer without a stated reason, and, when the profile requires it, a named and dated review.
- Print layouts: Footer with sources, credits, the profile's own lines and a reviewer sign-off line; a No data class for graduated maps; page sizes A4, A3, A2 and A1; export presets (draft 96, web 150, print 300 dpi) and file names from the title and the date; layout checks for overflow, overlap and items off the page; the footer is sized from the font actually used.
- Map profiles: A small JSON file holds what your team repeats on every map: page size, orientation, preset, file name pattern, required elements, your logo (PNG or JPG), masthead colours, font, footer lines, sign-off, and a COD flag with your own credit wording. Changes to the file apply to layouts you already made. No organisation's template or mark ships.
- Disclaimer: The footer of every print layout carries the full disclaimer wording supplied by the owner (replaceable in Settings), and the Help and user guide have a Disclaimer and terms of use section. The wording is the owner's own and has not been reviewed by a lawyer.
- Known and open: The elevation profile in a layout rendered empty once in CI and has not been explained. Open issues are listed in docs/OPEN_ISSUES_STATUS_2026-10-25.md; none is closed without a hand-verified pass or an owner decision. A clean-profile install and an in-place upgrade have not been run on this line since rc6.
- Not hand-tested: The longer footer, page sizes A3 to A1, profiles with logo and sign-off, the lineage check on exports, and the contour routing have not been looked at by a person in desktop QGIS. A hand-test file for exactly these points is delivered with this build.

<a id="v1-17-0-rc51"></a>
## [1.17.0-rc51] — 2026-10-25 — Release candidate 51 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Profile changes apply to layouts already made, maps made from sensitive layers ask before they export, the footer is sized from the real font and contour lines make a layer. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc50:

- Profile changes apply to layouts you already made: An export re-reads the layout's profile file, so a requirement you add later, such as require_sign_off, now applies; before, the layout kept the copy of the profile it was built with and a publication export went ahead. What the map itself prints is fixed when it is built: a review you add to sign_off later needs the layout rebuilt. If the profile file is gone or invalid, the stored copy is used and the export says so.
- Maps made from sensitive layers ask before they export: A layer made from a RESTRICTED or SENSITIVE layer (a merge, a rename, further steps; the source renamed too) is protected through lineage, as it already was for cloud AI requests. A map that draws it now asks for confirmation before export, a publication export lists it as a problem, the footer carries the source's classification and the QA checklist names the source. An explicit PUBLIC or INTERNAL tag on the derived layer still releases it. The Sensitivity dialog says 'protected through lineage from X' instead of 'untagged'.
- Footer sized from the real font: The print layout footer is now sized from its text measured in the font actually used, not from a character count, and the layout check uses the same measure. On Windows fonts the old estimate called the footer shorter than it was. CI uses Linux fonts and never showed it, so this is checked on your machine only.
- Contour lines: 'Draw contour lines of the DEM every 100' should now make a contour line layer instead of restyling the DEM: the two tool descriptions state the difference. Which tool the model picks cannot be tested offline.
- Known and open: The elevation profile in a layout rendered empty once in CI and has not been explained. OI-128 still waits for its evidence re-run. OI-150 needs a hand pass of the new check: a cloud question about the renamed merge result.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS. Build differences since rc50 are these four changes only; the rc50 rows that have not been run are still in the bundle.

<a id="v1-17-0-rc50"></a>
## [1.17.0-rc50] — 2026-10-24 — Release candidate 50 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Credits, a No data class, layout checks, page sizes A3 to A1, export presets and map profiles with logo, colours, font, sign-off and COD wording. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc49:

- Credits on print layouts: A map with an OpenStreetMap or other known basemap now carries its credit in the footer (a Credits line); a web layer whose credit is not known says 'credit not recorded' instead of getting a guessed one.
- No data in graduated maps: A graduated style on a layer with empty values now draws those features in grey and lists 'No data' in the legend; before, they were not drawn at all.
- Layout checks on export: An export reports text that overflows its box, items that overlap and items off the page. These are warnings; the file is still written.
- Page sizes and export presets: create_print_layout takes page_size A4, A3, A2 or A1 (the finished A4 layout is scaled; the map keeps its extent). Exports take a preset: draft (96 dpi), web (150) or print (300), and a folder gets a file named from the title and the date.
- Map profiles: A small JSON file in the project's cartogen_profiles folder holds what your team repeats on every map: page size, orientation, export preset, file name pattern and required elements. Name it with profile=. docs/MAP_PROFILES.md lists every field; no organisation's template or mark ships.
- Branding and sign-off in profiles: A profile can add your logo (PNG or JPG), masthead colours, a font, up to three footer lines, a reviewer sign-off line (without a named reviewer it reads 'Draft - not reviewed') and a COD flag with your own credit wording. A profile can require the sign-off before a publication export. A footer that needs more room takes it from the bottom of the map.
- Footer fit: Landscape layouts no longer warn that the footer may not fit.
- Known and open: The elevation profile in a layout rendered empty once in CI and has not been explained. OI-128 and OI-150 are still open and wait for a re-run with the context.json evidence.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS: nobody has looked at an exported A3 or A2 map, a logo, a font or a sign-off line yet. The disclaimer wording is a neutral default until your organisation supplies its own.

<a id="v1-17-0-rc49"></a>
## [1.17.0-rc49] — 2026-10-24 — Release candidate 49 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Fixes from the rc48 hand test, a confirmation step for exports that draw sensitive layers, a sources and disclaimer line on print layouts, and fixes from an external audit. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc48:

- Fixes from the rc48 hand test: Reachability within a distance now counts the road from the road to the facility (OI-148); tidy project layers asks before it changes anything and finds a layer loaded twice by different routes (OI-120); a script whose edits were not applied is reported as failed, and a blocked import says what scripts can do (145 and 146); dashboards say they need an internet connection (84); a large admin layer gets labels when you zoom in (127); after Zoom Full the layout frames the road network (129); the Memory dialog explains why project memory shows ON (95).
- Layouts and routing: Charts and the elevation profile take a free spot on the page and draw with the right axes; a plain request such as 'sort the districts by population' goes to the algorithm instead of a mapping task; a Processing algorithm given the wrong geometry type is refused with a clear message; the sun-position algorithm gets a point inside your DEM.
- Exports that draw sensitive layers: A layout export (single page or atlas) whose map draws a layer tagged RESTRICTED or SENSITIVE waits for your confirmation and writes nothing until you press Apply. For a file that will be shared outside the team, ask for a publication export: it is refused while the layout lacks a title, legend, scale bar or north arrow or draws a protected layer, unless you give a reason, which is saved beside the file. Every layout export now lists protected layers and missing elements.
- Sources and disclaimer on print layouts: The footer of a new layout carries a Sources line (each layer's own organisation and publication date, else its file name, else 'source not recorded') and a boundary and data-sensitivity line. Settings has a checkbox and a box for your organisation's own wording; without it a neutral sentence is used. The footer grows to fit.
- Fixes from an external audit: Blurring sensitive points to an admin unit works when the points and the admin layer use different coordinate systems, and blurring works on MultiPoint layers (one output point per part; before, it stopped with an error). The sector coverage report no longer shows a missing target as zero percent. The QA checklist says 'unknown' instead of 'no concern' when it cannot read a layer. A failed save of a result layer is reported. The file name for an automatic GeoJSON export is made safe and never overwrites an earlier file. Tools say when their files are in the system temporary folder.
- Evidence for the two findings still open: Each evidence folder now records the settings and layer state of the request (context.json), so a re-run can explain the rc48 findings OI-128 (colour ramp reported, canvas grey) and OI-150 (sensitive tag lost after a merge). Neither could be reproduced in CI, so neither is fixed.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS, including the confirmation card, the footer layout and the Settings boxes. The wording of the disclaimer is a neutral default until your organisation supplies its own.

<a id="v1-17-0-rc48"></a>
## [1.17.0-rc48] — 2026-10-23 — Release candidate 48 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Excel and CAD export, plain export requests that now reach their tools, statistics and raster-to-polygon from plain words, and everything from rc47 (which was never hand-tested, so test this build instead). CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc47:

- Excel and CAD export: New tools export_layers_to_spreadsheet (one Excel .xlsx or .ods file, one sheet per layer, attributes only) and export_layers_to_dxf (a DXF for CAD software: geometry and layer names, no attribute tables or styling). Both save under the project's export folder unless you name a path, and ask before replacing an existing file.
- Plain export requests: 'Send me the map as a pdf', 'Bundle the project data for sharing' and 'Save the roads layer to a geopackage' now reach the export tools; before, the tool was not offered for those words. 'Export to Excel' reaches the spreadsheet export and 'export to csv' still reaches the CSV export.
- Statistics and raster to polygons: 8 more approved Processing algorithms (435 in all): basic statistics for fields, unique values, nearest-neighbour analysis, raster layer statistics, raster unique values report, raster surface volume, polygonize and contour polygons. The numbers come back in the reply, report files and file results are temporary, and small vector results are copied into the project.
- Includes rc47: Everything in rc47 is in this build: 28 tool definitions per request instead of 40, the request fixes, elevation profile along a road, project tidy with vector tile layers and 20 more plain-language algorithm matches. rc47 itself was never installed for testing.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2 (the DXF and spreadsheet files are written and read back there). None of it has been hand-tested in desktop QGIS. The 8 new algorithms and both exports have only run in CI.

<a id="v1-17-0-rc47"></a>
## [1.17.0-rc47] — 2026-10-18 — Release candidate 47 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Fixes from the rc46 hand-test run and a cheaper default: about a third fewer tool definitions are sent with each request, short imperative requests are no longer refused as fragments, reading a layer's metadata, raster expressions and elevation profiles along a road now reach the right tool. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc46:

- Cheaper requests: 28 tool definitions are offered per request instead of 40, about 35 percent fewer tokens on every model call (measured offline: 14.3k to 9.4k on average). It is a setting (cartogen_ai/tool_router_top_k, 12 to 60) if the assistant ever says a tool is unavailable. Not measured against live model answers.
- Requests that were refused or misrouted: 'Set the project CRS to EPSG:3857', 'Assign EPSG:4326 to the layer' and 'Go to the bookmark' are no longer dismissed as pasted fragments; 'Show the metadata of towns' reads the metadata instead of planning a metadata-creation task; a raster expression such as 'Calculate dem@1 > 100 as a new layer' offers the raster calculator; 'animate', 'produce' and 'charts linked to maps' reach their tools.
- Elevation profile along a road: add_layout_elevation_profile takes along_layer, a line layer: the profile runs from the first to the last vertex of its selected or first feature, so no coordinates have to be typed.
- Project tidy: tidy_project_layers no longer fails when the project has a vector tile layer.
- More plain-language matches: 20 more approved Processing algorithms can be found from a description of the result (holes in polygons, sorting, constant rasters, raster properties, hub lines and others).
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS, and no real model was observed with the smaller tool list. The cause of the animation how-to answer and the HTML dashboard for a layout chart (issue 362) is not confirmed.

<a id="v1-17-0-rc46"></a>
## [1.17.0-rc46] — 2026-10-17 — Release candidate 46 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Fixes from the rc45 hand-test run: describe what you want and the assistant finds the Processing algorithm without its name, requests are no longer answered by an unrelated task, undo reaches back a few messages, long runs are bounded. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc45:

- Find an algorithm by what it does: A request that describes a result (fill the gaps in an elevation raster, which areas can be seen from a point, disconnected parts of the road network) now reaches the right one of the 427 approved Processing algorithms without its name. find_processing_algorithm searches by meaning and can list a whole family with what each is for. Measured offline on 40 fresh plain requests, the algorithm was among the first 15 results 60 percent of the time; which one a real model then picks is not tested.
- Requests no longer hijacked by an unrelated task: A request that names an algorithm, asks for a computation, or asks for a chart is no longer answered with a confirm card for a map task (OpenStreetMap mapping, bridge damage, population mapping). 37 humanitarian tasks (flood, drainage, terrain, density, hotspots, catchments, nearest facility, interpolation, watershed, fire) now name the approved algorithms that fit them.
- Undo: undo_last_operation reaches back up to five messages, so 'undo that' typed as the next message works. delete_features can be undone, and rule-based labels can be removed (clear). A project switch clears the undo list.
- Stalls and freezes: A background algorithm now stops by itself after 300 seconds with a clear message; its status line no longer says 'road network' for raster algorithms. A layer of the wrong kind in any algorithm parameter (a raster where a table is needed) is refused before anything runs. GRASS runs keep the window repainting, but Stop still cannot interrupt them and they can take minutes on Windows. The cause of five algorithms that stalled in the hand test is not found.
- Smaller fixes: The overview map keeps the size asked for, snapping to vertices and segments sets both, a layout is found by a loose name (Test Layout for Layout_Test_Layout), the raster calculator refusal names the raster_calculator tool, every output of a multi-output algorithm gets its look, and the no-data range wording is clear.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS and no real model was observed choosing algorithms from plain requests. The plain-language hand test (385 prompts) is written but not run.

<a id="v1-17-0-rc45"></a>
## [1.17.0-rc45] — 2026-10-16 — Release candidate 45 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Four calls to QGIS methods that do not exist are fixed (found by checking the code against the QGIS 4.2.3 reference), and a new test now blocks any new one. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc44:

- Fixes found against the QGIS 4.2.3 reference: The map-history tool (zoom_history) now says so when there is no earlier or later extent instead of reporting success; diagnose_topology counts invalid geometries again; the proxy check no longer fails on the QGIS network settings; and the point-displacement map style applies. A new test compares every QGIS call in the code with the 4.2.3 reference list and fails on a name that does not exist.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS. The check compares method names only, not argument lists or return types.

<a id="v1-17-0-rc44"></a>
## [1.17.0-rc44] — 2026-10-16 — Release candidate 44 for 1.17.0: No breaking changes -- requires QGIS 4.2+. 18 more tools (276 to 294) and about 160 more Processing algorithms (267 to 427): symbology and labels, print-layout charts, atlas and elevation profile, point cloud, vector tile and 3D tiles layers, elevation settings, GRASS and mesh algorithms. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after 1.17.0-rc43:

- Symbology and labels: New tools: rule-based labels, label callouts and masks, pie and bar diagrams, SVG and font point markers, hillshade and contour styles for rasters, and a personal symbol library (save a layer's symbol, list and re-apply it). Undo covers the label, callout, diagram, marker, relief and saved-symbol changes.
- Print layouts: New tools: an overview (locator) map, layout guides and a snapping grid, an atlas with one page per feature, bar, line and pie charts, and an elevation profile along a line. A layout can be exported with a world file or as a GeoPDF. How charts and profiles look when drawn has not been checked.
- New layer types: New tools: open a point cloud (.copc.laz or EPT; a plain .las or .laz needs a QGIS build with the PDAL provider and says so otherwise), a vector tile source (https XYZ, .mbtiles or .vtpk) and a 3D Tiles tileset. New settings tools: turn elevation on for a raster or set a vector layer's clamping and extrusion, and set the project's terrain (flat or a DEM).
- GRASS and mesh algorithms: The approved Processing list grew from 267 to 427 algorithms: 154 GRASS algorithms (only where QGIS has GRASS installed; the ones that read or write files, take SQL or expressions, or install extensions are left out) and 6 mesh algorithms (export edges, faces, vertices and grid points, rasterize a dataset, surface to polygon). 12 GRASS algorithms and mesh contours failed their live run and are not offered.
- Fixes found by an integration audit: More changes can now be undone with undo_last_operation (layer filter, labels, callouts, diagrams, markers, relief, saved symbols, elevation, time settings). A virtual layer built over a protected layer is now seen by the privacy gate and inherits that protection. Packaging layers offline, adding a chart and setting an atlas now warn when a RESTRICTED or SENSITIVE layer is involved. A plain 'animate the layer over time' is offered the animation tool again.
- Results look better: Continuous raster, GRASS and mesh results (distance, cost, slope-like surfaces, interpolations) open with a colour ramp instead of plain grey; classified and shaded results stay as they are. GRASS buffers, hulls, overlays and network results get the same look as their native counterparts. This was checked by which algorithm gets which look, not by viewing the maps.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2 (each new tool is read back from real QGIS objects, each Processing algorithm was run once on small test data). None of it has been hand-tested in desktop QGIS, no real model was used to choose these tools, and no real point cloud, vector-tile or 3D-tiles data was opened. Not built: GPS tools, PDAL point-cloud algorithms (this QGIS build has no PDAL) and a 3D map layout item (not available in the CI QGIS).

<a id="v1-17-0-rc43"></a>
## [1.17.0-rc43] — 2026-10-16 — Release candidate 43 for 1.17.0: No breaking changes -- requires QGIS 4.2+. 34 more tools (242 to 276) and 101 more Processing algorithms (166 to 267): editing, data sources, symbology, print layouts and project settings by plain request. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after rc42:

- More QGIS actions by plain request: The approved Processing list grew from 166 to 267 algorithms: 66 raster algorithms (terrain indices, proximity, sieve, fill no-data, warp, translate, grid interpolation, cell-stack and fuzzify tools, zonal tables, constant and random rasters) and 35 more table, analysis and geometry algorithms (X/Y fields, extract by attribute, kernel density heatmap, raster pixels to points or polygons, multi-layer union, intersection and difference, drape lines on a DEM, rasterize, service area from a layer and others). Each was run once in real QGIS 4.2.2 in CI; any that failed there was left off (find projection hangs, line density could not create its raster, shortest path from a layer needs a purpose-built network). A layer list given to a raster-stack algorithm must hold rasters: vector layers there crashed QGIS in a test, so they are now refused before the algorithm runs.
- Edit features, not just values: New tools: set a layer filter, move, rotate and scale features, merge features, split features by a line, undo and redo manual edits on a layer in edit mode, change a field's type, and start, save or discard editing. Anything that changes or removes data shows a preview with exact counts first.
- Open more kinds of data: New tools: add a PostGIS table through a connection saved in QGIS, create a virtual layer (SQL over the project's layers; a single SELECT only), load and save .qlr layer files, and package layers into one GeoPackage for offline use. NetCDF, GRIB, HDF, ECW, MrSID and mesh files (.nc .grb .2dm .slf) are opened when your QGIS build supports them.
- Styling and print layouts: New tools: set a layer's fill, outline, marker and opacity, label style (halo, buffer, placement) and raster style (resampling, brightness and contrast). Layouts: add label, picture, shape, arrow and attribute-table items, edit, move, rotate or remove them, set the map's scale, extent and rotation, change the page size, save and load layout templates, and export to PDF, image or SVG. HTML frames and pictures given as a URL are refused on purpose.
- Project settings: New tools: rename a layer group, zoom to the previous or next extent, read and set layer metadata, snapping options, 1-N relations between layers, time-aware layers and the project time range, and text annotations on the map.
- Showcase services measured: A CI job now records which outside services answer from the build machine. The Copernicus DEM tile and Google News were reached; GDELT answered with a rate limit (HTTP 429) and DuckDuckGo returned no result list. The plugin falls back from GDELT to Google News and says when a service cannot be used.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2 (each new tool is read back from real QGIS objects and each Processing algorithm was run once). None of it has been hand-tested in desktop QGIS. set_map_view, go_to_bookmark and zoom_history need the real map canvas, which CI does not have. PostGIS was tested against a throwaway server only. ECW and MrSID depend on your QGIS build's drivers and were not tested.

<a id="v1-17-0-rc42"></a>
## [1.17.0-rc42] — 2026-10-15 — Release candidate 42 for 1.17.0: No breaking changes -- requires QGIS 4.2+. Many more QGIS actions by plain request: 124 more Processing algorithms, a raster calculator, layer groups, project CRS, bookmarks, selections and attribute editing, a watershed tool and sourced web research. CI-checked, not hand-tested.

No breaking changes; QGIS 4.2+. Everything after the 1.16.3 build:

- Run QGIS tools by name: The approved Processing list grew from 42 to 166 algorithms: 73 geometry tools (densify, smooth, extract vertices, polygons to lines, hulls, boundaries and more), 11 table and selection tools (delete duplicates, drop fields, random extract, join by location summary and others), 35 analysis and creation tools (distance matrix, hub lines, random points, mean coordinates, topological colouring, the 16 geometry checks) and 5 expression tools (extract, geometry and order by expression, autoincrement field, random points inside polygons). New tool find_processing_algorithm searches the list by a few words and returns each algorithm's exact parameters. Each algorithm was run once in real QGIS 4.2.2 in CI; any that failed there was left off. Expression tools refuse env(), file functions and eval() in what the model writes. Algorithms that need file output, a path, or a selection change on your own layer are not on the list.
- Raster calculator: New tool raster_calculator: map algebra with QGIS's own calculator, for example "dem@1" > 100 or ("nir@1" - "red@1") / ("nir@1" + "red@1"). Only numbers, + - * / ^, comparisons, AND, OR, brackets and sqrt sin cos tan asin acos atan ln log10 abs min max are accepted; layers must exist, share a coordinate system and have unique names. The result is a new raster; no input is changed.
- Layers, groups, map view and project: New tools: create an empty layer, add a basemap or a web service layer (WMS, WFS, XYZ), find and repair broken layer paths, assign a layer CRS, save a layer as another format, create layer groups and move layers into them, set the project CRS and properties, set the map view (centre, scale), create and go to bookmarks, and measure a distance.
- Selections and attribute editing: New tools: select all, select by expression, clear selection, set an attribute value, add, rename and delete a field, add a feature from WKT, delete features. Edits go through the edit session so they can be undone. Expressions the model writes are screened: env(), file functions and eval() are refused.
- Hydrology and research: New tool delineate_watershed: from a DEM and an outlet point it derives the basin, longest flow path and outlet, and returns area, stream length, relief, slope and time of concentration, then hands over to the existing peak-flow tool, which still refuses guessed rainfall intensity or runoff coefficient. New tool web_research returns sourced findings; search_web now falls back instead of failing when the search package is missing; find_incident_reports can include news as an opt-in source mapped from place names in headlines.
- Safety net: Every release is now built behind a gate of the offline test suite, a tool-schema snapshot, golden routing requests with size pins, a coverage ratchet over 163 QGIS actions and all 772 registry algorithms, and the replay of 26 recorded sessions. Plain requests that worked before must keep being offered their tools.
- Not hand-tested: Everything above is checked by the offline suite and, for the QGIS parts, by CI on QGIS 4.2.2. None of it has been hand-tested in desktop QGIS. Not verified from the build environment: the Copernicus DEM download behind delineate_watershed, and the live GDELT, Google News and DuckDuckGo responses behind the news source and web_research. set_map_view and go_to_bookmark need the real map canvas, which CI does not have.

<a id="v1-16-3"></a>
## [1.16.3] — 2026-10-14 — Stable release 1.16.3: No breaking changes -- requires QGIS 4.2+. Plain requests such as 'create layer for Jordan ADM1' are offered their tools again (broken since rc23).

No breaking changes; QGIS 4.2+. Everything after the 1.16.2 build:

- Plain requests are offered their tools again: Since 1.16.0-rc23 a short request such as 'create layer for Jordan ADM1', 'zoom to the layer X', 'remove the layer X' or 'export X to CSV' was no longer offered add_layer_from_path, zoom_to_layer, get_layer_extent, remove_layer, export_layer, reproject_layer, clip_layer and the other layer tools: the cost work had removed generic words such as layer, add, create and export from tool matching for every request, and ties were then broken alphabetically. The model never saw the tool and answered that none was available. The discount now applies only to requests of more than 25 words, as designed. Found by replaying 40 plain requests through the router of all 43 releases from rc12 to 1.16.2.
- Boundary tools for ADM codes: 'Jordan ADM1', 'ADM2 districts', 'governorates of Syria', 'admin boundaries' and 'P-code' now offer fetch_geoboundaries and fetch_hdx_admin_boundaries.
- Long requests and raster styling: 'Style the result with a green to red colour ramp' now offers apply_raster_stretch, and 'style them with a pale fill and a grey outline' offers a tool that can change a fill or an outline (neither was offered before). 16 long requests are checked by the new guard.
- QGIS vocabulary and Processing tools: Eight plain phrases that missed their tool now reach it (symmetrical difference, k-means, DBSCAN, reclassify a raster, sample raster values, how many features, categorize the layer, create a grid). Thirteen everyday actions that have no tool (extract vertices, densify, polygons to lines, random points, split layer, raster calculator, polygonize, rasterize, viewshed, basemap, measure and others) now at least get the script fallback and find_tools instead of nothing. All 42 allow-listed Processing algorithms are reachable from a plain request.
- Permanent guards: tests/test_tool_router_basics.py (44 plain and long requests), tests/test_qgis_vocabulary_coverage.py (91 phrases), tests/test_processing_allowlist_routing.py (every allow-listed algorithm) and tests/test_recorded_sessions_replay.py (26 real sessions replayed through the agent loop) fail the build when a change drops a tool a plain request needs. tools/replay_router_across_releases.py repeats the comparison across releases; the audit is in docs/ROUTER_REGRESSION_AUDIT_2026-10-14.md.
- Not hand-tested: All of the above is checked by the offline suite and CI. It checks which tools the model is offered, not what the model then does with them; the 1.16.2 and rc41 fixes (Stop during a model call, honest script edits, raster style kept, template defaults, boundary-failure wording) are also still not hand-tested. The 13 actions without a tool still need a script or a future Processing allow-list entry (owner decision, see the audit note).

<a id="v1-16-2"></a>
## [1.16.2] — 2026-10-14 — Stable release 1.16.2: No breaking changes -- requires QGIS 4.2+. A failed boundary download no longer ends with points drawn from memory.

No breaking changes; QGIS 4.2+. Everything after the 1.16.1 build:

- No substitute for a failed boundary download: In a Jordan ADM1 request both boundary downloads failed, and the assistant then drew 12 governorate capitals from coordinates it remembered and titled the reply 'Jordan ADM1 Layer Created'. Points are not boundaries and remembered positions are unverified. Every failure message of fetch_geoboundaries and fetch_hdx_admin_boundaries now tells the model not to substitute points, capitals or polygons, to say the download failed and why, and to offer the other source or a boundary file you already have. It is an instruction to the model, not a block: the 'Unverified point positions' flag from rc40 stays as the backstop. Checked by an offline test; not tried against a real model.
- Still failing on some machines: The geoBoundaries file download still fails with 'HTTP Error 500: Domain Not Found' on the machine where it was reported. That points to DNS or a proxy on that machine (issue 305); this release does not change it. If it happens to you, check that github.com opens in a browser and what QGIS has under Settings, Options, Network.
- Same code otherwise: Everything else is 1.16.1 unchanged. The fixes of 1.16.0-rc41 and 1.16.1 (Stop during a model call, honest script edits, raster style kept, template defaults, routing words) are still checked by the offline suite and CI only, not by hand.

<a id="v1-16-1"></a>
## [1.16.1] — 2026-10-14 — Stable release 1.16.1: No breaking changes -- requires QGIS 4.2+. The stable build of the 1.16 line; same code as rc41.

No breaking changes; QGIS 4.2+. Everything after the 1.16.0-rc41 build:

- First stable release of 1.16: 1.16.1 is the stable build of the 1.16 line. It contains exactly the code of 1.16.0-rc41 and nothing else: the version number no longer carries 'pre-release'. The 1.16 line adds the audit fixes, the cost and routing work, the incident, earthquake, conflict-event and fact-check tools, point-position flags, and the fixes from the rc37 and rc40 hand tests (rc20 to rc41; full list in CHANGELOG.md).
- What was hand-tested: The rc40 build was hand-tested on Windows with QGIS 4.2.2 and Gemini (67 rows: 42 pass, 14 fail, 11 not run); 19 issues were closed from it and the failures were fixed in rc41 or traced to wrong test rows. Upgrading from rc39 to rc40 was checked by the owner. The rc41 fixes are checked by the offline suite and CI only, including live checks in QGIS 4.2.2.
- Not yet hand-tested in 1.16.1: Stop during a model call, the raster-style follow-up, honest script edits to file layers, task-template defaults, the routing words for access by road, the Memory dialog line and the cloud-card text. The corrected live-test rows for them are in docs/FULL_LIVE_TEST_open_issues_ROWS.csv. Report anything that fails at https://github.com/http-solution/cartogen-ai-qgis-plugin/issues.
- Changes from rc41: None in code. Version number and release text only.

<a id="v1-16-0-rc41"></a>
## [1.16.0-rc41] — 2026-10-14 — Release candidate 41 for 1.16.0: No breaking changes -- still requires QGIS 4.2+. Fixes from the rc40 hand test: Stop during a model call, honest script edits, raster styling kept, template defaults only where used.

No breaking changes; QGIS 4.2+. Everything after the 1.16.0-rc40 build:

- Stop takes effect during a model call: Pressing Stop while the assistant was waiting for the model took 25 to 30 seconds to show, because the wait only ended when the reply did. The wait now checks Stop every quarter of a second, ends the turn as 'Stopped by user' rather than an API error, and does not resend the request. Checked by offline tests only; not tried against a real provider.
- Script edits to file layers are reported honestly: A script works on a copy of a file or database layer, so an edit it made to such a layer never reached the real one, yet the reply said it had. The reply now says the edit was NOT applied and points to an editing tool. Layers a script creates are flagged as temporary (lost when the project closes unless saved or exported). Memory layers still receive same-count edits. Two new live checks run in QGIS 4.2.2 in CI.
- A styled raster stays styled: After the assistant applied a colour ramp to a raster, a follow-up that checks the promised result told it to call a categorized-style tool, and it re-stretched the raster to grey. Styling tools now count as delivering a layer, so no follow-up is sent.
- Task templates state a default only where it is used: A matched task template used to add 'Given: threshold = 5 km', 'imagery = most recent low-cloud scene' or 'population_src = WorldPop' to requests that never mentioned them. A default is now stated only when a tool in the task's chain can use that slot (issue 304, owner decision).
- Routing words for access by road: 'Which facilities are beyond N minutes or km by road' now points the assistant to classify_facilities_by_access, the tool that adds the green reached and red beyond layer, for any number of facilities (the prompt said more than about 200).
- Incident wording, Memory dialog, cloud card, busy chat: find_incident_reports tells the model to say 'reported by', never 'verified'. The Memory dialog says whether notes are saved with the project. The cloud-override card says that layer names, field names, types, CRS and counts always reach the cloud model. A message sent while a reply is running now says it was kept in the box instead of being ignored silently.
- Security scan notes: Bandit's two XML findings (B405, B314) are marked with the reason: both feed parsers refuse any DOCTYPE or ENTITY and cap the size before parsing.
- Not hand-tested: Everything above is checked by the offline suite and CI (including live checks in QGIS 4.2.2) only. Stop latency, the card and dialog text, the raster fix and the routing words need a hand run; the corrected live-test rows are in the bundle.

<a id="v1-16-0-rc40"></a>
## [1.16.0-rc40] — 2026-10-13 — Release candidate 40 for 1.16.0: fact-check lookup, flagged point positions, proxy fallback

No breaking changes; QGIS 4.2+. Everything after the rc39 build:

- New tool: search_fact_checks: Answers 'has this claim, video or photo been fact-checked?' from the published feeds of Snopes, PolitiFact, FactCheck.org, Full Fact, Lead Stories and the Arabic-language Fatabyyano (searchable in Arabic). Every reply names the outlets that answered or failed and says that only each outlet's newest 10 to 25 entries are searched, so no match is never evidence that a claim is true, false or unchecked. Reuters, AFP, Africa Check and AP refuse automated requests and cannot be asked. The six feeds were queried live from a development session; not hand-tested in QGIS.
- Point positions the model typed are flagged: Coordinates passed to add_point_layer, add_incident_point or execute_pyqgis_script that appear in neither your message nor an earlier tool result are flagged in the tool result and in the final reply ('Unverified point positions'). This closes the gap noted in rc39. It never blocks, and it cannot see coordinates computed or read from a file inside a script.
- Routes from a depot in another layer: optimize_delivery_route takes additional_stops_layers, so a depot or hub in one layer and the stops in another no longer need scripts to merge them first (rc37 row F3 took 9 calls for 5 stops). Whether the assistant now does it in one call is not yet checked.
- Analysis fields are written through the edit session: Severity score, presence-gap status, population-in-need and damage-severity fields were added straight to the data provider, bypassing the edit buffer, so a failure half-way could not be undone and a layer you were already editing was ignored (issue 293). They now go through the same checked, undoable edit as the other field-writing tools.
- Downloads that redirect to another site: A download that follows a redirect (geoBoundaries boundary files do) used urllib for the redirected hop, which does not know a PAC or authenticated proxy that QGIS does. A hop urllib cannot connect to is now retried through QGIS's own network stack. geoBoundaries failures now say whether the lookup or the file download failed, and from which host. The tester's failure on 2026-10-13 is still unconfirmed; this fixes the best-supported explanation.
- Security alerts and documentation site: Fixes for the CodeQL alerts on the website prototype (content security policy, a reflected error message, a log format string), a test server that copied the Host header into a redirect, workflow permissions, and the documentation site's search. The documentation site is live at https://http-solution.github.io/cartogen-ai-qgis-plugin/.
- Not hand-tested: Everything above is checked by the offline suite and CI (including the live checks in QGIS 4.2.2) only. The proxy fix was not tried behind a real proxy, the point-flagging and the depot merge were not tried with a real model, and the rc39 hand-test rows (no invented layer, follow-up, Stop on a long job) are still to run.

<a id="v1-16-0-rc39"></a>
## [1.16.0-rc39] — 2026-10-13 — Release candidate 39 for 1.16.0: no invented records

No breaking changes; QGIS 4.2+. Everything after the rc38 build:

- No invented records to fill an empty layer: When a request promised a map layer and no layer had been made, the follow-up the plugin sends the model told it to 'generate an operational/representative sample dataset'. In the rc37 hand test (a request to check the internet for incidents near Amman, after every source returned nothing) the model added four invented incidents to the map as a 'planning baseline'. The follow-up now says the opposite: do not invent, sample, simulate or illustrate records; say which sources were tried, what each returned, and that no layer was made because there was nothing real to show. A test fails if the old wording returns.
- Hand-test result for rc37, corrected: Row RC37-A1 of the live test, recorded as a pass by the tester, is a fail for the reason above. Everything else in the rc37 report stands (docs/RC37_LIVE_TEST_REPORT_2026-10-13.md).
- Live-test bundle: The live-test bundle (tools/build_live_test_bundle.py) takes its version from metadata.txt, and its rows no longer name a version.
- Not hand-tested: The fix is checked by the offline suite and CI only. Nothing stops the model from adding made-up points by another route (for example add_point_layer with coordinates it invented); this release only removes the wording that asked for it.

<a id="v1-16-0-rc38"></a>
## [1.16.0-rc38] — 2026-10-13 — Release candidate 38 for 1.16.0: Processing-algorithm tool fixed

No breaking changes; QGIS 4.2+. Everything after the rc37 build:

- Processing-algorithm tool works again: run_allowlisted_processing_algorithm failed on every call from the assistant since rc24 with "unexpected keyword argument 'params'": a code change had left the tool registered against an internal helper. Found in the rc37 hand test (a follow-up statistics step after a classification). The registration is fixed and a new test checks that every registered tool accepts the arguments it advertises.
- No false 'step did not run' note after incident searches: After find_incident_reports added its layer the chat could still end with 'Expected styled layers ... but the step that writes it did not run', because the tool's name was not recognised as one that creates a layer. It is now.
- rc37 hand test: rc37 was hand-tested on 2026-10-13 against Gemini in desktop QGIS 4.2: 17 of 23 rows passed, 2 were inconclusive (Stop was never exercised against a running job), 2 were not recorded and 2 optional rows were skipped. Report: docs/RC37_LIVE_TEST_REPORT_2026-10-13.md.
- Not hand-tested: The two fixes above are checked by the offline suite and CI only; neither has been re-run in desktop QGIS. Stop during a long-running job is still unproven on real data.

<a id="v1-16-0-rc37"></a>
## [1.16.0-rc37] — 2026-10-12 — Release candidate 37 for 1.16.0: incident search over named reliable sources

No breaking changes; QGIS 4.2+. Everything after the rc36 build:

- New tool: find_incident_reports: Answers 'what incidents, disasters or conflict events happened in <place>' from a fixed list of named sources instead of the open web: GDACS (UN alerts), USGS earthquakes, NASA EONET, UCDP armed-conflict events and the ReliefWeb disasters feed. Every record carries its source, rating, date and link; records with a position become a map layer (ReliefWeb items have no coordinates and are listed). Every reply names the sources that answered, the ones that could not be reached and the ones not searched, so an empty result is not read as 'nothing happened'. UCDP data is preliminary and weeks old. No keys needed. The tool count is now 211.
- What it does not search: News outlets, fact-checkers and social media are not searched: the Reuters, AFP and Full Fact pages cannot be read by a program, Liveuamap is a paid API, ACLED needs a registered key, and social media is out of scope. The reply lists each with its reason.
- search_web points to it: The general web search description now tells the assistant to use find_incident_reports for incident, disaster and conflict questions.
- Not hand-tested: The five sources were queried live from a development session and CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS. Whether the assistant chooses the new tool for a plain request such as 'check the internet for incidents' is not yet known.

<a id="v1-16-0-rc36"></a>
## [1.16.0-rc36] — 2026-10-12 — Release candidate 36 for 1.16.0: QGIS stays responsive during long analyses

No breaking changes; QGIS 4.2+. Everything after the rc35 build:

- QGIS stays responsive during long analyses: Loops over features, pairs and pixels used to run in one unbroken stretch on QGIS's main thread, so QGIS showed Not Responding and ignored Stop. About 90 such loops in the analysis, validation, styling, export and import tools now work in slices of about 50 ms: the window repaints, Stop is heard, and progress is reported every few seconds. A Stop inside an edit rolls the edit back.
- Hub siting, allocation and delivery routes: The distance matrix is built in slices and the ranking, facility selection and route ordering run off the main thread. Route ordering now finds tours about 14 percent shorter on a 200-stop test and runs faster (it used to stop after 2000 trial moves). The route-risk tool merges geometry in one pass and tests incidents against a prepared buffer.
- Large raster classification: unsupervised_classification reads and classifies the raster in blocks, so memory no longer limits its size; a raster over 400 million cells is refused with a clip-it-first message (it used to refuse over 25 million cells).
- Fewer freezes elsewhere: geocode_batch (up to 25 lookups with pauses) no longer runs on the main thread and stops when you press Stop. Scheduled recurring workflows now skip a tick while another one or a chat request is running instead of starting a second analysis on top. The chat window removes the oldest messages once it holds more than 300 items, keeping the newest 200 (the saved conversation is untouched).
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been tried on a large real project or hand-tested in desktop QGIS. The size of the speed-up on real data has not been measured, and 300 and 200 for the chat window are estimates.

<a id="v1-16-0-rc35"></a>
## [1.16.0-rc35] — 2026-10-11 — Release candidate 35 for 1.16.0: research requests end with an answer, two new data tools

No breaking changes; QGIS 4.2+. Everything after the rc34 build:

- Research requests end with an answer: A request that only reads (a web search, an inspection) never creates or changes anything, so the stall guard used to stop it after six rounds as 'NOT complete' with nothing summarised. Now, when such a turn has gathered results, the model is asked once to answer from them without calling more tools, saying what it found, its sources and what it could not find. A second stall still stops the turn.
- Two new tools: earthquakes and conflict events: fetch_usgs_earthquakes loads recent USGS earthquakes (bounding box, days, minimum magnitude) as a layer coloured by magnitude band. fetch_ucdp_conflict_events loads UCDP Candidate Events (state-based, non-state and one-sided violence) from the open UCDP download, filtered by country, area, dates and deaths. UCDP candidate data is preliminary and weeks old, and every result says so and names the newest event date. Both need no key. The tool count is now 210.
- URL downloads use the QGIS network stack: Downloads of web addresses named by the model, including the humanitarian data downloads, now go through QGIS's network stack (your proxy, authentication and SSL settings apply). Every redirect is still checked against the private-address block before it is followed, one hop at a time, and the key is dropped when a redirect leaves the site.
- Licence notice says GPL version 2 only: The notice in the plugin's root file offered 'any later version'; it now says version 2 only, matching the package metadata and the manifest.
- Not hand-tested: The earthquake and UCDP data fetches were run against the live services from a development session, and CI runs the rest, including the QGIS 4.2.2 live job, but none of this has been hand-tested in desktop QGIS or with a real model. Whether the assistant picks the new tools for plain requests is not yet known.

<a id="v1-16-0-rc34"></a>
## [1.16.0-rc34] — 2026-10-11 — Release candidate 34 for 1.16.0: refused Gemini requests explain themselves

No breaking changes; QGIS 4.2+. Everything after the rc33 build:

- A refused Gemini request now explains itself: When Google refuses a request, the chat message says what each model answered (the status and Google's own text, for example 'Your project has been denied access'), which API key was sent (its length, last four characters and where it was found: QGIS saved credentials, this session's memory or an old plaintext setting) and, when the reply is not a normal Google error, the server name and size of the reply. Long key-like strings in provider text are blanked and the whole key is never shown.
- Retired Gemini model replaced: Google answers 404 for gemini-2.5-flash ('no longer available to new users, use gemini-3.8-flash'). The fallback list is now gemini-flash-latest, gemini-3.8-flash and gemini-3.7-flash, and Settings offers gemini-3.8-flash.
- No more waiting on a model your plan cannot use: A quota of zero (the free tier has none for the Pro models) is returned at once instead of after a minute of retries, and the plugin moves to the next model. A model refused with 403 is also skipped. When Google denies the whole project, the plugin stops and shows Google's message instead of trying every model. A Google quota error is shown as one sentence (model, free tier, limit, retry time) instead of a screenful of JSON.
- Log lines keep their host names: The redirect and refusal log lines had lost their host fields to the logger's allow-list; host names (never paths, keys or bodies) are now logged.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS or run against Google. Which key and project Google accepts remains the user's to check in Google AI Studio.

<a id="v1-16-0-rc33"></a>
## [1.16.0-rc33] — 2026-10-11 — Release candidate 33 for 1.16.0: AI requests keep their key across redirects

No breaking changes; QGIS 4.2+. Everything after the rc32 build:

- AI requests keep their API key when a server redirects them: If anything between QGIS and a provider (a proxy, firewall or gateway) answered an AI request with a redirect, QGIS's own sender repeated the request without the Authorization header, so the provider refused it with 403. This was reproduced in QGIS 4.2.2 with a local test server. Requests that carry a body or a key now follow redirects inside the plugin: the same method, headers and body on a 307 or 308, a plain GET on 301, 302 and 303, the key kept on the same site and dropped for another, relative targets resolved, at most 5 hops.
- Redirects are logged without secrets: Each redirect writes a log line with the two host names and the status, never the path, key or body, so a later refusal shows whether a redirect was involved.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2 against a local test server, but none of this has been hand-tested in desktop QGIS or run against Google, and it has not been confirmed that a redirect is what caused the reported Gemini 403. The reason code and the sender switch added in rc32 remain for that case.

<a id="v1-16-0-rc32"></a>
## [1.16.0-rc32] — 2026-10-11 — Release candidate 32 for 1.16.0: AI request refusals explained, sender switch

No breaking changes; QGIS 4.2+. Everything after the rc31 build:

- A refused AI request now says why: When Google, OpenAI or another provider answers 401 or 403, the chat message now includes the provider's own short reason code (for example PERMISSION_DENIED, API_KEY_INVALID or SERVICE_DISABLED). The rest of the response is still hidden, because some providers echo part of the key back, and only values that look like a plain code name are shown.
- Switch back to the previous request sender: A Gemini key that worked in a test outside QGIS was refused with 403 when the plugin sent the same kind of request through QGIS's network stack. The cause has not been found. Setting cartogen_ai/hosted_requests_via_qgis to false in QGIS's advanced settings sends hosted AI requests (Gemini, OpenAI, Claude, OpenRouter) the way versions before rc28 did. It is on by default.
- Refusals are logged without secrets: A 401 or 403 on the QGIS path now writes a log line with the host and whether a QGIS proxy is set, never the key, the headers or the response body.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS, and it has not been confirmed that the switch fixes the Gemini 403.

<a id="v1-16-0-rc31"></a>
## [1.16.0-rc31] — 2026-10-11 — Release candidate 31 for 1.16.0: aligned with the QGIS 4.2 developer cookbook

No breaking changes; QGIS 4.2+. Everything after the rc30 build:

- Metadata matches the QGIS plugin rules: The metadata declared a menu category (Plugins) that the QGIS developer documentation does not allow; it is removed, and the plugin stays in the default Plugins menu.
- Clearer error when QGIS cannot create a temporary layer: 18 places that create a temporary layer now check that QGIS actually created it and report a readable error, instead of failing a line later with a confusing message about a missing data provider.
- Notices appear inside the dialog: Results such as 'exported', 'deleted' and 'failed' in the Memory, Layer Data Sensitivity and account dialogs now show in a message bar inside the dialog instead of a pop-up box. Questions that need an answer, and the warning when an API key is kept for this session only, still use a pop-up.
- Styled layers redraw after score fields are written: After the severity, presence-gap, population and index tools write a field into a layer, the layer is redrawn, so a layer styled on that field no longer shows the old colours until the next refresh.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS, and the new message bar has been checked only by an automated test, not by eye.

<a id="v1-16-0-rc30"></a>
## [1.16.0-rc30] — 2026-10-11 — Release candidate 30 for 1.16.0: QGIS network stack for downloads, directory-readiness

No breaking changes; QGIS 4.2+. Everything after the rc29 build:

- Large downloads and the account client use QGIS's network stack: Geofabrik extracts, model checkpoints and other large downloads are now read through QGIS's network stack, in chunks, so QGIS proxy, authentication and SSL settings apply, progress and cancel still work, and a download cut short is reported as an error instead of leaving a smaller file. The Cartogen account client does the same. Three things still use Python's own HTTP code: a download that answers with a redirect (it is retried through urllib with the QGIS proxy; following the redirect through QGIS failed in testing and the cause was not found), the check that every redirect of a fetched URL is safe (QGIS follows redirects without letting the plugin look at each step), and Ollama (a local server whose answers can take longer than QGIS's 60 second network timeout).
- Scripts do not run without isolation: If QGIS cannot be loaded, the script tool now refuses to run a script instead of running it in the plugin's own process.
- Directory checks reproduced: The plugin directory's own upload rules are now an automated test against the built zip, and the code passes the pyflakes checks (unused re-exports and conditional redefinitions removed).
- Contact address: The project contact address is now cartogenai@gmail.com.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2 against a local test server, but none of this has been hand-tested in desktop QGIS, and the new download path has not been run against Geofabrik or any real service.

<a id="v1-16-0-rc29"></a>
## [1.16.0-rc29] — 2026-10-11 — Release candidate 29 for 1.16.0: security and code-quality audit fixes

No breaking changes; QGIS 4.2+. Everything after the rc28 build:

- Replies can no longer forge internal links: A reply (or a layer attribute it quoted) could draw a look-alike Apply edit link that resolved a real pending confirmation, and a quote in a link address could add attributes to the link. Replies can now create only the four chip links (action, export, prompt, zoom); a quote, angle bracket or space in a link address is encoded; and a file link opens only an existing file of a type the tools write (pdf, png, html, csv and similar).
- Limits on remote data: Data fetches no longer read an unbounded answer into memory. JSON and CSV answers are capped at 64 MB, downloads at 1.5 GB, and a gzip tile or zip member that would expand past 256 MB is refused instead of inflated.
- Smaller, cleaner package: The release zip no longer carries hidden files (a build once included a 92 KB .coverage file) or about 70 internal development documents; only the README, user guide, tools reference, humanitarian catalogue and screenshots ship (206 files instead of 288).
- Diagnostics in the QGIS Message Log: Startup, unload and error messages that were printed to the Python console now go to the QGIS Message Log, with the same redaction as every other log line and no exception text.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS, and no real API key has been used through the QGIS network path.

<a id="v1-16-0-rc28"></a>
## [1.16.0-rc28] — 2026-10-10 — Release candidate 28 for 1.16.0: old-install warning, documentation and Qt6 tidy-up

No breaking changes; QGIS 4.2+. Everything after the rc27 build:

- Warning about an old install: If an install from rc24 or earlier (folder cartogen-ai) is still present next to this one, the plugin now shows a warning when it starts, because both copies would otherwise load together. Delete the old folder and restart QGIS.
- Documentation and Qt6 tidy-up: The README and user guide no longer tell users to pick OpenAI or Claude, which have not been offered since rc25. The label line-placement flags use their scoped Qgis names, and CI confirms they and the QVariant field types exist in QGIS 4.2.2.
- Not hand-tested: CI is green, including the live checks in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS, and no real API key has been used through the new network path.

<a id="v1-16-0-rc27"></a>
## [1.16.0-rc27] — 2026-10-10 — Release candidate 27 for 1.16.0: AI provider requests through QGIS, Qt6 enum names

No breaking changes; QGIS 4.2+. Everything after the rc26 build:

- AI provider calls use QGIS's network stack: Requests to OpenRouter, Google Gemini and the Cartogen API entry now go through QGIS's own network stack, so QGIS proxy, authentication and SSL settings apply to them. A call waits at most the timeout set in QGIS (Settings > Options > Network, default 60 seconds). Ollama (a local server that can take minutes to answer) and the Cartogen account client still use the requests library. While QGIS's Network Logger panel is open, request headers, including the API key, appear in it on your own machine. This path has been tested in CI against a local server only, not against a real provider.
- Qt6 enum names: The 38 unscoped enum uses the plugin directory's Qt6 check flagged (for example QgsProcessing.TypeVectorPoint) now use the scoped names, and a live test confirms each resolves in QGIS 4.2.2.
- Not hand-tested: CI is green, including the live network and enum tests in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS or run with a real model or API key.

<a id="v1-16-0-rc26"></a>
## [1.16.0-rc26] — 2026-10-10 — Release candidate 26 for 1.16.0: QGIS network stack for data fetches, security-scan fixes

No breaking changes; QGIS 4.2+. Everything after the rc25 build:

- Network requests use QGIS: Data-fetch tools (OpenStreetMap, HDX, hazard feeds, STAC and the like) now send their requests through QGIS's own network stack, so QGIS proxy, authentication and SSL settings apply. QGIS sets the User-Agent and applies its own network timeout (Settings > Options > Network, default 60 seconds) on these calls. Large downloads (Geofabrik extracts, model checkpoints) are still streamed with urllib, using the QGIS proxy. The AI provider clients still use the requests library; moving them is planned (#71).
- Security scan fixes: Short-key hashes are marked as non-security, a failed restore of the database session's read-only mode is now logged, and the reviewed best-effort handlers carry a reason, so the plugin-directory security scan reports far fewer findings.
- Not hand-tested: CI is green, including the new live network tests in QGIS 4.2.2, but none of this has been hand-tested in desktop QGIS or run with a real model.

<a id="v1-16-0-rc25"></a>
## [1.16.0-rc25] — 2026-10-10 — Release candidate 25 for 1.16.0: tested providers only, plugin-directory fixes

No breaking changes; QGIS 4.2+. Everything after the rc24 build:

- Providers limited to tested ones: Settings and the quick switcher now offer OpenRouter, Google Gemini, Ollama (local) and the Cartogen API entry only. OpenAI and Claude are no longer listed or run, because they were not tested. A provider saved by an earlier version (for example OpenAI) falls back to OpenRouter and its saved key and settings are left untouched. The Cartogen API entry is a stub: no hosted gateway is deployed yet, so it cannot be used until one exists.
- Plugin-directory fixes: metadata.txt now parses (no percent sign), gives the project email and GitHub homepage, states requirements and the data sent to a cloud provider, and the package leaves out hidden git files, sample data and binary documents.
- Opt-in API trace and local layer list: A Settings checkbox (off by default) records every model request and reply to a local file for diagnosing call counts. 'List the layers' is answered in the dock with no model call.
- Plugin folder renamed: Plugin folder renamed: the zip's top-level folder is now cartogen_ai_plugin (a valid Python identifier, which plugins.qgis.org requires) instead of cartogen-ai. If you installed rc24 or earlier, delete the old cartogen-ai folder from your profile's plugins directory, otherwise two copies load.
- Not hand-tested: CI is green, but none of this has been hand-tested in desktop QGIS or run with a real model.

<a id="v1-16-0-rc24"></a>
## [1.16.0-rc24] — 2026-10-10 — Release candidate 24 for 1.16.0: reply checks, path guard, background raster runs, read-only database layers

No breaking changes; QGIS 4.2+. Everything after the rc23 build:

- Replies checked against tool results: A reply is footnoted when it names an identifier no tool returned (District_4), gives a total, mean or preliminary figure that matches no tool result, or says a style was applied when no styling call succeeded (#228). These are wording checks, not a fix for the model inventing values.
- Guessed file paths: After two 'file not found' errors in a row the agent is told once to stop guessing and use a path you gave or a tool returned, or ask you (#231).
- Less freezing: Approved native Processing algorithms (buffer, clip and the like) now run in the background with Stop available, except ones that change your own layer. The raster tools use GDAL algorithms, which crashed the CI job when run on a worker thread, so they and contours, task-grid statistics and some logistics steps still run on the main thread (#221 is only partly done).
- Safer scripts and SQL: Database and web layers are read-only inside the script worker (#220), and the result layer of execute_read_only_sql cannot be edited (#151). A read-only database role is still the real guarantee for SQL.
- Not hand-tested: CI is green, but none of this has been hand-tested in desktop QGIS or run with a real model.

<a id="v1-16-0-rc23"></a>
## [1.16.0-rc23] — 2026-10-09 — Release candidate 23 for 1.16.0: cost measurement, routing, new tools, chains and hand-test fixes

No breaking changes; QGIS 4.2+. Everything after the rc22 build:

- Cost: every model call is measured (provider-reported input, cached and output tokens, latency, tools offered; estimates are labelled and kept apart) and each reply's footer shows what the request used. A loop guard stops a turn that repeats an identical call, fails three times in a row or makes no progress, and says what was done. A per-turn token budget (default 450,000, a provisional figure taken from the rc22 hand-test logs; 0 = no limit; Settings) stops a request BEFORE a call that would pass it and reports what finished.
- Routing: the tools a request needs are chosen from the data sources and actions it names (OpenStreetMap, HDX, buffer, clip, slope, contours and so on) instead of weak word matches, with find_tools for a step the offered list did not cover. A task that names one hazard (drought, extreme heat) only matches when the request names it. Several separate requests pasted together are shown as a queue and run one at a time after you confirm.
- New tools: split_lines_by_zones (a road or highway split by exclusion zones, with total passable length AND longest continuous passable segment, ellipsoidal), generate_contours, and fetch_dem (Copernicus DEM GLO-30, about 30 m, no account needed; a surface model, not bare earth; the result records source, tiles, date and datum and returns the licence's required notices). Print layouts and PDFs are NOT stamped with the Copernicus notice: add it yourself when you publish.
- Fewer model round trips: run_steps lets the model send up to 8 tool calls in one step, checked against the open project before anything runs (layers exist and are the right kind and geometry, no buffering a geographic-CRS layer, numeric style fields) and stopped at the first error or pending confirmation. Eleven vetted chains (exclusion-zone split, buffer then clip, coverage gap, outside distance, terrain contours, terrain slope, clip DEM then slope, clip-style-zoom, reproject then export, population exposure, admin boundary validation) are offered when a request names all their steps, with a project check that binds layers and suggests the UTM zone. The coverage-gap chain is a straight-line distance gap only, not a service gap.
- Evidence (off by default, Settings): each request can write a folder with every tool call's real arguments, results, timings and layers created, copies of written files with SHA-256, and a canvas screenshot. It stores raw values, unlike the logs, so check it before sharing.
- Fixes from the rc22 hand test: a relative output path is anchored to the saved project's folder and the reply names the full path; export_layer writes a GeoTIFF for a raster; a print layout map follows the canvas rotation; 'show the severity on the map' no longer asks which hazard; after a confirmed Apply edit the 'show it on the map' part runs; a project change drops the previous plan so a plain 'Yes' cannot resume it; apply_graduated_style accepts color_from and color_to; 'cluster ... into N groups' reaches unsupervised classification.
- Fixes after that: a natural 'Yes, proceed.' at the preview now runs the original request; when a tool hands over its map hint and the request asked to see the result, the agent asks once for the styling call, and point layers are lifted above polygon layers that cover them; a layout built over JIAF-support results carries the 'not the JIAF method, not endorsed by OCHA or the IASC' statement; people-in-need legends say 'people' and a value exactly on a class limit now draws in the class its label gives.
- Verification: GitHub Actions ran green on the merged head (Ubuntu with Python 3.10 and 3.11, Windows, the QGIS 4.2.2 live job with PostGIS, and the gitleaks scan), and the live tests reproduced the preview-reply fix before fixing it. NOT hand-tested in desktop QGIS: every item above, and no real model has yet run run_steps, the chains or the request queue. Open and not fixed: invented or wrong facts in replies (model behaviour, issue 228), reply-wording requirements (issue 229), legend entries hidden under opaque polygons (issue 165). No issue is closed by this build.

<a id="v1-16-0-rc22"></a>
## [1.16.0-rc22] — 2026-10-07 — Release candidate 22 for 1.16.0: fixes from the rc20 architectural audit

No breaking changes; QGIS 4.2+. Everything after the rc21 build:

- Fix: a result that replaces a layer of the same name no longer overwrites a layer you made yourself. Plugin results are marked as the plugin's own; a same-named layer of yours is set aside (renamed) and the reply says so (rc20 audit A02).
- Fix: feature extraction from imagery only outlines the detected object, not the surrounding background (A01), and a rotated or non-square mask keeps its true geometry (A10).
- Fix: a long-running agent turn that was stopped or superseded can no longer deliver a stale result or act after the project changed (A04); the data-egress gate now follows layer lineage through renames and duplicates, so a derived layer keeps the protection of its source (A05); feature edits report a refused commit or delete instead of claiming success (A03).
- Fix: histogram equalisation no longer turns the lowest valid pixels into NoData: valid cells are 1-255 and 0 is NoData only (A09). Slope and hillshade on a projected DEM in feet convert metres into the DEM's own units (A11). GeoJSON export is RFC 7946: WGS84 coordinates, no legacy crs member (A12). A failed CRS transform is now an error instead of zooming or building a layout in the wrong place (A13).
- Safety: the isolated script worker (execute_pyqgis_script) receives COPIES of file-backed layers, so a script cannot modify your files; edits it makes to such a layer are discarded. Database and web-service layers have no file to copy and remain writable by a script (A06, issue 220).
- Memory: classification refuses rasters over 25 million cells or 60 million cell-band values (A15). Abandoned background-analysis objects are released once their task finishes (A16). The plugin's last-resort import bootstrap removes only its own modules (A18).
- Responsiveness: zonal_statistics (zones of 200 or more) and the model and outline steps of extract_features_from_imagery run off the GUI thread and honour Stop. Every other expensive tool still blocks QGIS while it runs (A14, issue 221 stays open).
- Verification: the full local run passed on the audit-fix build (offline suite, ruff, zip check, 360 QGIS 4.2.2 live tests against PostGIS). NOT hand-tested: every fix above. Imagery extraction needs the FastSAM model and was not run live. GitHub Actions did not run (account billing), so the Windows job and the gitleaks scan did not run. No audit issue (220-224) is closed by this build.

<a id="v1-16-0-rc21"></a>
## [1.16.0-rc21] — 2026-10-07 — Release candidate 21 for 1.16.0: fixes from the rc20 hand test

No breaking changes; QGIS 4.2+. Everything after the rc20 build:

- Fix: manual class boundaries passed to apply_graduated_style must be finite, distinct numbers inside the field's own range. A boundary of 100 for values 5-15 used to make an inverted "100 - 15" class and a legend that matched nothing (rc20 hand test, #165); it is now an error that names the data range.
- Fix: the north arrow on a print layout is linked to the map, so it turns with a rotated map. In rc20 it stayed at 0 degrees on a map rotated 30 degrees (rc20 hand test, #165). Checked in real QGIS 4.2.2: the new test fails on the old code and passes on this one.
- Fix: a short pasted fragment shaped like key: value (for example "template: access_map") can no longer make the agent create, change, delete or export anything. In the rc20 hand test a real model called get_layers and create_print_layout for that fragment alone and left a layout behind (#130). The agent may still read the project and ask what you want. Natural short replies ("yes", a layer name, "EPSG:3857" after a question) and any turn with a confirmation card pending are not affected.
- Dev: tools/local_ci.sh runs what the CI workflow runs on a developer machine (offline suite, byte-compile, ruff, release zip check, and the QGIS 4.2.2 live job with PostGIS in Docker). It does not cover the Windows job or the secret scan.
- Verification: the full local run passed (3,669 offline tests, ruff, zip check, 345 QGIS 4.2.2 live tests against a real PostGIS server). NOT hand-tested: every fix above. The stray-fragment gate was tested with fakes at the tool-dispatch layer, not against a real hosted model. GitHub Actions did not run for this build (account billing), so the Windows job and the gitleaks scan did not run. No audit issue is closed by this build.

<a id="v1-16-0-rc20"></a>
## [1.16.0-rc20] — 2026-10-06 — Release candidate 20 for 1.16.0: audit fixes and CI coverage since rc19

No breaking changes; QGIS 4.2+. Everything after the rc19 build:

- Fix (rc19 regression): a PostGIS read-only query left the shared QGIS database connection read-only for everything else that used it, because the guard set the session read-only and never put it back. It now reads the previous mode, runs the guard and restores it on every path. Found by the first CI run against a real PostGIS server (#151).
- Fix: raster arithmetic on mismatched grids (NDVI, NDWI, NDRE, weighted overlay, change detection) warps the other rasters onto the first raster's grid into temporary files and says so; project layers are not touched (#153). DEM vertical unit is an argument ('m', 'ft', 'us_ft') on elevation_profile, slope_analysis and build_composite_impedance_field (#154). A population raster named like a density raster is refused until raster_unit says people_per_km2 or people_per_cell (#160).
- Fix: severity, presence-gap, population-in-need and damage-exposure tools label units uniquely and write each score to its own feature instead of collapsing same-named units (#159); incident and footprint points are moved into the admin CRS before assignment (#161).
- Fix: a task or function that finishes after the plugin was unloaded no longer calls back into the destroyed UI (#167). The standard print-layout legend lists only layers that meet the map, and right and top graticule labels that were clipped by the legend frame are hidden (rc18 hand test R7/N8).
- Fix: renaming a protected layer, or giving an open layer the same name, no longer lets a layer derived from it look open to the cloud-egress gate. Lineage now also records source layer ids, and a name shared by several layers takes the strictest level (#150).
- Fix: scheduling a stored workflow (schedule_recurring_workflow) is treated like running one: with a cloud provider it needs the same override, because each tick posts results into the chat the model reads next (#149).
- Fix: estimate_road_speeds, add_incident_point, add_named_points and the NASA FIRMS, EONET and GDACS layer refresh reported success when the provider refused the save, and committed edits you had pending on the same layer. A refused save is now an error that keeps the previous contents, and a layer you are editing stays in your own edit session (#144, #143).
- Fix: a roads layer with a few segments that have no direction (NULL or empty) was no longer recognised as the Geofabrik F/T/B encoding, so every one-way street was routed as two-way. Blank directions are ignored when the encoding is detected (#132). Two dashboards with one title in one second no longer overwrite each other (#158).
- CI: the live job now starts a PostGIS 16 server and runs the read-only SQL tool against it, plus new live tests for edit-session undo, project switching, lineage, admin-boundary styling and the population ramp.
- Verification: offline suite, ruff and the QGIS 4.2.2 live job (including PostGIS) pass. NOT hand-tested: every fix above. The rc19 sheet's rows V, T, J and P and the rc18 hand-test findings are still unverified in a desktop session. No audit issue is closed by this build.

<a id="v1-16-0-rc19"></a>
## [1.16.0-rc19] — 2026-10-06 — Release candidate 19 for 1.16.0: fixes from the rc18 hand test

No breaking changes; QGIS 4.2+. Everything after the rc18 build:

- Fix: a polite yes now confirms a task card ("Yes, proceed.", "Yes please", "ok go ahead"). In rc18 only a bare "yes" did, so the reply went to the model as a new message and the card was lost (rc18 hand test R2). A reply with extra content ("yes but use the roads layer") is still an edit, and destructive confirmations keep their strict wording.
- Fix: the imagery model checkpoint is downloaded with a plain whole-file request into the weights folder (no Range header, so HTTP 416 cannot happen; a short file is never accepted) before the ultralytics downloader is tried (rc18 R3 failed with 416 after 357 s). The real asset was checked: a plain request returns it complete (23,851,578 bytes).
- Fix: after you press Stop, or when a tool failed in the turn, no follow-up turn asks the model for a report you did not request. "Report the model used and the count" (report as a verb) no longer makes a report file the deliverable; "write a report" still does (rc18 R3, N5).
- Fix: task matching. A request that names a loaded raster no longer gets "imagery = most recent low-cloud scene" assumed, and a tool you name leads the suggested tool chain.
- New: get_layer_extent returns a layer's (or the map view's) extent in its own CRS and in WGS84, with the box in both orders named (south-west-north-east for OSM and building footprints, west-south-east-north for the STAC search). A prompt rule tells the model never to write a bounding box from memory. In rc18 the model passed a Damascus box for a fixture in Jordan to the STAC and building-footprint tools (N4, N5).
- Fix: a result drawn by apply_humanitarian_look is lifted above raster layers that were hiding it (rc18 N2), and the Layers panel legend is refreshed after a raster colour ramp (rc18 R4). The layer is only moved, never hidden or deleted; a layer inside a group is left alone.
- Fix: a web link inside a table cell (a STAC thumbnail) is no longer turned into a broken file link by the output-path matcher (rc18 N4).
- Docs: the rc18 live smoke report as received, with its triage (docs/RC18_LIVE_SMOKE_REPORT_2026-10-06.md, docs/RC18_SMOKE_TRIAGE_2026-10-06.md) and a re-test sheet for this build (docs/SMOKE_RUN_SHEET_rc19_2026-10-06.md).
- Verification: offline suite and ruff pass. NOT hand-tested: every fix above. NOT run in CI at the time of writing: the new live tests (renderer looks, lift above rasters). Rows V, T, J and P of the rc18 sheet were not executed in the rc18 hand test, so the new JIAF, IPC/INFORM/UNOSAT and plain-language changes are still unverified in a desktop session. No audit issue is closed by this build.

<a id="v1-16-0-rc18"></a>
## [1.16.0-rc18] — 2026-10-06 — Release candidate 18 for 1.16.0: fixes from the rc15 and rc17 smoke reports

No breaking changes; QGIS 4.2+. Everything merged after the rc17 build (PRs #204-#206):

- Fix: a fresh full request typed while a clarification question is open no longer gets pasted under the old request as "Details: ...", which ran the old request with the new one underneath. This was behind the wrong clarification questions, previews and the unrelated OpenStreetMap offer in the rc15/rc17 smoke runs. Short answers behave as before.
- Fix: after you click Apply edit on a confirmation card, a request with more than one step ("write the score, then style the layer") resumes once, up to three times per request. Before, it stopped after the confirmed step.
- Fix: a short follow-up such as "EPSG:3857" keeps the tools the previous turn used (at most six, for two turns), so the CRS question can finally be answered with the point being placed (the rc16 retry could not work because the tool was not in the turn's tool list).
- Fix: the reply guard no longer reads metres as millions ("886.49 m" was footnoted as general knowledge), and no longer deletes a table whose rows are found in the tool results just because an unrelated call failed.
- Fix: task matching. A request that names a tool is only matched to a task that uses it; a weak cross-section tie (under 25% keyword coverage) and a single shared word in a long request give no directive; a request that names a loaded layer is not asked "Which facility or service type?"; hub, depot, site and similar words answer that question. The register's own task descriptions match as often as before (453 and 466 of 748, pinned by a test).
- Fix: exporting over a non-empty file the plugin did not write (or one changed since) now asks for confirmation (export_to_csv, export_layer). Hub siting, allocation, route stops and travel-time origins label results with the layer's name field instead of the GeoPackage id. save_project lists temporary layers that come back empty. Raster colour ramps keep their range after a save. buffer_analysis accepts output_name.
- Fix: extract_features_from_imagery downloads its model checkpoint on a background thread (QGIS no longer stops responding for the download), removes a partial file after a failure and retries once, and never prints the signed download URL. Web searches for the latest or current thing carry today's date; script-sandbox "Algorithm not found" errors name the real tools; the agent is nudged once when a tool you named is still not called after four other calls.
- New: plain-language styling. Everyday colour words ("dark red", "pale yellow", "light blue") are resolved to a colour by change_layer_color and the graduated-symbol style instead of being rejected as invalid, and everyday phrasing ("colour the districts by how many people live there", "show where people are crowded", "bigger dots where more people live", "put the names on the map", "make the zones see-through", "highlight the worst affected areas") now reaches the matching style tool. Routing and colour resolution only: whether the model then draws a map a non-GIS reader understands is measured by section 5 of the rc18 run sheet, not claimed. There is still no tool that sets line width from a field.
- New: JIAF 2 results can be drawn. The JIAF tools wrote their result fields and left the map in default colours; apply_humanitarian_look now has four more looks -- jiaf_severity (phases 1-5, a unit with no phase drawn grey as not assessed, never as a low phase), jiaf_review_pin and jiaf_review_severity (which units are pending the group's decision), jiaf_count -- and every JIAF result that writes fields returns `map_looks` naming the call for each. Still support for the JIAF 2 process, not the JIAF method; the flag-rule validation items stay open. The renderer has a live test that CI has not yet run; nothing is hand-tested. A synthetic fixture (docs/release_smoke_assets/inputs/smoke_jiaf_hxl.csv) and a JIAF section in the rc18 run sheet are added.
- New: an audit of every tool that writes fields or layers found more results left in default colours or never drawn. IPC and INFORM imports now return looks (IPC phase colours with a grey 'not analysed'; INFORM's five classes); UNOSAT points are drawn by damage class matched on the file's own wording; JIAF input fields (`jp_*`, `js_*`), zonal statistics, assumed road speeds and composite impedance return a generic 'measure' look; unsupervised classification output gets distinct class colours and labels; obfuscated points are drawn as rings. Still not drawn: aggregate_survey_indicator (no geometry), calculate_area/length, field_calculator, travel_time_matrix. Synthetic fixtures smoke_ipc/inform/unosat.csv. Renderers have live tests that CI has not yet run; nothing is hand-tested.
- Docs: the rc15 and rc17 live smoke reports as received, their triage, and a re-test sheet for this build (docs/SMOKE_RUN_SHEET_rc18_2026-10-06.md).
- Verification: offline suite and ruff pass; the live-QGIS tests passed in CI on QGIS 4.2.2 (PRs #204-#206). NOT hand-tested: the chat flow, task matching and the CRS retry in a real conversation, the continuation after Apply edit, and the imagery download with a real model. No audit issue is closed by this build.

<a id="v1-16-0-rc17"></a>
## [1.16.0-rc17] — 2026-10-06 — Release candidate 17 for 1.16.0: fixes from the rc15 smoke report

No breaking changes; QGIS 4.2+. Everything merged after the rc16 build (PR #204):

- Fix: a request that names a tool ("Use optimal_hub_siting ...", "Run extract_features_from_imagery ...") is only matched to a registered task that uses that tool; otherwise it is sent as typed. In rc15 such requests were matched to unrelated OpenStreetMap export or download tasks and the injected tool list steered the model away (smoke report D01).
- Fix: hub siting, location allocation, route stops and travel-time origins label their results with a name-like field (name, label, title, *_name) instead of the first attribute. On a GeoPackage the first attribute is the primary key, so hubs came back as "1", "2", "3" and the model had to guess which was which (D03). The distances themselves were already correct.
- Fix: save_project lists temporary (memory) layers and warns that they come back empty when the project is reopened (D07).
- Fix: pseudo-colour rasters record their stretch range on the renderer; saved projects had classificationMin/Max = nan and the reopened legend read nan (D08).
- Fix: a failed FastSAM model download no longer prints the signed download URL and says what to do about a partial checkpoint (HTTP 416) (D06). The download still blocks QGIS while it runs; that is not fixed.
- Docs: the rc15 installed-profile smoke report as received and a per-defect triage (docs/RC15_LIVE_SMOKE_REPORT_2026-10-06.md, docs/RC15_SMOKE_TRIAGE_2026-10-06.md). Still open there: no follow-up model turn after Apply edit (D05, needs a decision), the main-thread model download, requests in a cross-section tie that name no tool, D09 and D10.
- Verification: offline suite and ruff pass; the live-QGIS tests passed in CI on QGIS 4.2.2 (PR #204), including new live tests for the raster range and the hub-siting labels and distances. Model-dependent behaviour (task matching in a real chat, the CRS retry from rc16) and the print layout have NOT been hand-tested; no audit issue is closed by this build.

<a id="v1-16-0-rc16"></a>
## [1.16.0-rc16] — 2026-10-06 — Release candidate 16 for 1.16.0: fixes from the rc15 hand test

No breaking changes; QGIS 4.2+. Everything merged after the rc15 build (PR #202):

- Fix: list-returning tools (get_layers, get_attributes) were reported as "Execution failed unexpectedly." since rc12 (a dict-only check in the main-thread wrapper added with audit item #138). Found in the rc15 hand test; they return their results again, confirmed by a new live test in CI on QGIS 4.2.2.
- Fix: when the CRS question for point coordinates (#119) was answered, the model made no tool call and pasted a script instead. The "ask" result now says how to retry and the prompt rule spells it out. Depends on the model; needs a hand re-run.
- Fix: a print layout zoomed to a one-point layer had a zero-size extent ("Scale unavailable", "Invalid scale!", a map stuck on "Rendering map"). The extent is padded around the point (about 2 km, a guess, not a measured value); an empty layer keeps the old fallback. Needs a hand re-run.
- Internal: one tool-result contract (core/agent/tool_result.py) replaces scattered dict checks, and the CI live-test job discovers tests/test_*_live.py by name (a module that does not run must be listed with a reason). test_agent_live is excluded with its reason stated.
- Docs: a blank run sheet for the live smoke test (docs/SMOKE_RUN_SHEET_rc15_2026-10-05.md).
- Verification: offline suite and ruff pass; the live-QGIS tests passed in CI on QGIS 4.2.2 (PR #202). The B1 retry and the layout fix have NOT been hand-tested; no audit issue is closed by this build.

<a id="v1-16-0-rc15"></a>
## [1.16.0-rc15] — 2026-10-05 — Release candidate 15 for 1.16.0: replace-by-name warning

No breaking changes; QGIS 4.2+. Everything merged after the rc14 build (PRs #198-#199):

- New: when a service-area run replaces a same-named result layer that was built with different parameters (strategy, travel cost, speed or direction field, default speed, road layer), the tool result lists what changed and the reply must say so (issue #130, point 3). An identical re-run and layers made before this change stay silent. It reports after the replacement and does not ask first; only the service-area layers record their parameters so far (optimize_delivery_route and the access reach polygons are unchanged).
- Docs: a per-issue hand-verification checklist (docs/ISSUE_VERIFICATION_CHECKLIST_2026-10-05.md) and a corrected README audit-status line (#151 needs a database; #152-#168 addressed in work packages 1-6, some with parts still open; all 32 audit issues stay open until hand-verified).
- Unchanged from rc14: the JIAF 2 analysis-support tools. Flag-formula comparison still awaits the owner's closure and the Annex 4 reader is still an unsupported optional format; do not describe the result as a faithful or complete JIAF implementation.
- Verification: offline suite and ruff pass; the QGIS-side code ran in CI on QGIS 4.2.2, including the new live test for the replacement warning. Nothing in rc15 has been hand-tested in a desktop session, and no audit issue is closed by this build.

<a id="v1-16-0-rc14"></a>
## [1.16.0-rc14] — 2026-10-05 — Release candidate 14 for 1.16.0: JIAF 2 analysis support

No breaking changes; QGIS 4.2+. Everything merged after the rc13 build (PRs #192-#195):

- New: JIAF 2 analysis support (HX5), eight tools -- import_jiaf_inputs, record_jiaf_setup, get_jiaf_setup, compute_jiaf_preliminary, record_jiaf_decisions, get_jiaf_decisions, finalize_jiaf_results, compute_jiaf_patterns. Support for people running the JIAF 2 process: NOT the JIAF method, not endorsed by OCHA or the IASC, and nothing is a final figure. They read sector inputs (OCHA Worksheet 3A/3B read through its Excel tables, HXL tables), compute the preliminary joint PiN (highest sector, never summed or averaged), preliminary severity and the PiN and severity flags, record the multi-partner group's decisions in the project, and keep the preliminary result, review status, final result and justification apart. Intersectoral severity is per unit; there is no national severity.
- New: the flag rules are OCHA's own worksheet formulas (profile ocha_worksheet_2026, read from the official example and template workbooks): ranks of distinct values, a tie for the highest switches flags 2 and 3 off, flag 1 at two missing-or-zero sectors, flag 6 in two parts, and the worksheet's rule that the preliminary PiN is the highest PiN only where severity is above 2. Thresholds come from the workbook's Thresholds cells, else the template defaults, and every result says which. The older reading of the manual is kept as profile manual_reading, comparison only.
- New: incomplete sector coverage is never turned into phase 1 (the unit has no preliminary severity, with lower and upper bounds); missing and zero PiN stay distinct; bulk closure of flags needs a recorded rationale; published final values are shown beside, never over, the calculated ones; blank outcome evidence is not assessable, not passed.
- Change: the Annex 4 sector-template reader is an explicit UNSUPPORTED optional format (implemented from the manual's screenshots, never auto-detected, compatibility unverified).
- Not closed: flag 6 on real output, a zero third-highest PiN in flag 3 (from the formula text, no cached example row), the header/formula mismatch of severity flag 4, a real country's thresholds, and the Yemen analysis team's own flag decisions. Do not describe the result as a faithful or complete JIAF implementation.
- Verification: offline suite and ruff pass; the QGIS-side code ran in CI on QGIS 4.2.2 (live tests written without a local QGIS). The check against OCHA's example workbook (all flag columns, severity and preliminary PiN of its 6 units) and against the Yemen worksheet was run locally; those workbooks are not committed. Nothing in rc14 has been hand-tested in a desktop session, and no audit issue is closed by this build.

<a id="v1-16-0-rc13"></a>
## [1.16.0-rc13] — 2026-10-04 — Release candidate 13 for 1.16.0: humanitarian map looks and new analysis tools

No breaking changes; QGIS 4.2+. Everything merged after the rc12 build (PRs #183-#189):

- New: automatic humanitarian map looks (HX1) -- apply_humanitarian_look draws severity (five classes matching the tool's own), people-in-need / exposure (quantile classes, zero its own class), presence-gap and rank results; the analysis tools return a map_look hint; footprints, OSM layers, roads and detected features get humanitarian styles; a situation-report layout.
- Change: the humanitarian task register was corrected (HX2) -- the new H1-H6 tools are attached to the tasks they serve, and a coverage test keeps every non-guidance task tied to a tool that can acquire its data.
- New: calculate_allocation_envelope (HX3a) -- splits a budget you supply over areas by need (optionally x population) with ceiling, floor, need threshold and rounding; areas with missing values are excluded and listed, never imputed; an advisory calculation, not a recommendation of who should receive what.
- New: import_humanitarian_table (HX3b) -- file-based import and validation of IPC phase, INFORM Risk and UNOSAT damage tables with a P-code join to an admin layer. UNVERIFIED: the recognised column names were not checked against real HDX files; the result shows the mapping used and an explicit mapping overrides it.
- New: analyze_critical_links (HX3c) -- screens a road network for bottlenecks (how much origin-to-destination demand has its shortest path through each segment). A screening of dependence, not a closure simulation or traffic forecast. Performance on a national network has not been measured.
- Change: the in-plugin Help now shows what's new in this version and lists the humanitarian tools by workflow, with tool and task counts read from the live registries; the README, user guide and Help are kept in step with each version by a test.
- Verification: offline suite and ruff pass; the QGIS-side code ran in CI on QGIS 4.2.2 (live tests written without a local QGIS). Nothing in rc13 has been hand-tested in a desktop session, and no audit issue is closed by this build.

<a id="v1-16-0-rc12"></a>
## [1.16.0-rc12] — 2026-10-02 — Release candidate 12 for 1.16.0: fixes from the first full hands-on rc11 smoke test

No breaking changes; QGIS 4.2+. Fixes merged in PR #126 after an operator ran rc11 against real Yemen data in QGIS 4.2.2 (issues #119-#132); see the `v1.16.0-rc12` block in `metadata.txt` for the list and the open items. Verification: offline suite plus the `qgis-live-tests` job on QGIS 4.2.2. Not verified: none of these fixes has been re-run by hand. One correction to the rc11 entry below, which is left as written: it says the band-statistics deprecation warning was gone, but the operator's log still showed it at `raster_tools.py` line 1255; it is only log noise and is still open.

**Added to rc12 after the entry above was first written (2026-10-04).** Same version, rebuilt: the architectural-audit P1 fixes (issues #137-#151: no code execution through Processing parameters, owned and checked edit sessions, SI-unit area and length, ellipsoidal distances, safer script-isolation adoption, an egress gate and lineage that see SQL, workflow and list arguments, project-bound agent turns, main-thread tool state capture, fail-closed read-only SQL); the hydrology engineering tools; the #75 unsupported-claims footnote; and six humanitarian tools -- `apply_network_barriers`, `evaluate_forecast_trigger`, `generate_mapping_task_grid`, `design_sampling_frame`, `calculate_mcda_ranking`, `aggregate_survey_indicator` -- with map looks for the task grid, barrier segments, sample points, hazard alerts and difference rasters, plus `docs/HUMANITARIAN_TOOLS_CATALOGUE.md`. Verification: offline suite and the `qgis-live-tests` job on QGIS 4.2.2 (live tests for the newest code were written without a local QGIS); not verified: none of it has been re-run by hand, and 17 further audit findings (#152-#168) are open.

**Added to rc12 on 2026-10-04, after the audit work (issues #152-#168, PRs #175-#181).** Same version, rebuilt once more. Behaviour changes worth reading: a road "blocked" by `apply_network_barriers` (or given passability 0 in `build_composite_impedance_field`) is now **removed from the network** by `calculate_service_area`, `travel_time_matrix` and `optimize_delivery_route` for either strategy (it used to stay crossable at 0.1 km/h); a closed road is a negative speed, and 0 or empty still means "unset" -- speed fields written by earlier builds must be regenerated; the native service-area algorithm's Fastest cost is now in seconds like the plugin tool (it was 3,600 times too large) and its facilities are transformed into the network CRS; `estimate_population_exposure` no longer adds fields to your layer and reports one total per zone with feature ids; point counting uses intersects and the lowest feature id and reports matched/ambiguous/unmatched; raster arithmetic refuses rasters that are not on one pixel grid; elevation, slope and minimum-area use metres; the large travel-time matrix charges partial-edge costs and both matrix paths are keyed by feature id; a failing layout re-run keeps the old layout and atlas pages never overwrite each other; unload removes the translator and the isolation worker; Python 3.10 is the declared floor. Histogram equalisation and unsupervised classification no longer need SAGA/GDAL tools missing from QGIS 4.2.2. New disclosure text in Settings and the sensitivity dialog about what a cloud provider always sees of a layer. Verification: offline suite and the `qgis-live-tests` job on QGIS 4.2.2; not verified: none of it has been re-run by hand (hand checks: `docs/RC12_LIVE_TEST_AND_AUDIT_PLAN_2026-10-04.md` section I). Still open: #151 (PostGIS) and the parts listed there.

<a id="v1-16-0-rc11"></a>
## [1.16.0-rc11] — 2026-10-01 — Release candidate 11 for 1.16.0: fixes from the first hands-on rc10 smoke test

No breaking changes; QGIS 4.2+. Fixes merged as PRs #113-#117 after an operator ran rc10 against real Yemen data in QGIS 4.2.2; see the `v1.16.0-rc11` block in `metadata.txt` for the list. Verification: offline suite plus the `qgis-live-tests` job on QGIS 4.2.2. Not verified: none of these fixes has been re-run by hand; the model's reply text can still contain claims no tool produced.

<a id="v1-16-0-rc10"></a>
## [1.16.0-rc10] — 2026-10-01 — Release candidate 10 for 1.16.0: rc9 plus the visualization round

No breaking changes; QGIS 4.2+. rc9 was never published as its own release, so this entry also covers it: see `metadata.txt`
for the full rc9 list (F03-F25 fixes). New since rc9: see the `v1.16.0-rc10` block in `metadata.txt` and
`docs/VISUALIZATION_AND_ANALYSIS_GAP_ANALYSIS_2026-10-01.md`. Verification: offline suite plus the `qgis-live-tests` job on
QGIS 4.2.2; not verified: how any colour or layout looks on a real canvas/page. Smoke procedure:
`docs/RC10_SMOKE_TEST_2026-10-01.md`.

<a id="v1-16-0-rc8"></a>
## [1.16.0-rc8] — 2026-09-30 — Release candidate 8 for 1.16.0: fixes from the rc7 interactive smoke test

Source: `docs/RC7_SMOKE_TEST_FINDINGS_2026-09-30.md` (F01-F25; GitHub #72 umbrella, #73-#97). No breaking changes; QGIS 4.2+.
Verification level: offline unit tests (full suite green, ruff clean). Nothing below was re-run in a live
QGIS session; `tests/test_rc8_live.py` is written but has not yet executed in CI.

**Trust and safety**
- F02: cloud-data (egress) gate previews register a confirmable task, survive a re-plan, and `confirmed` is only passed to tools that accept it.
- F03/F14: `core/services/response_guard.py` annotates not-run tool results and appends "No data was retrieved" when a reply presents data with no successful tool behind it; prompt rules 50-52.
- F16: destructive confirmations need an explicit word (`core/ui/reply_vocab.py`); typed confirmations expire after 10 minutes (the Activity-tab button still works).
- F23: `store_project_memory`/`store_global_memory` refuse coordinate pairs.

**Data correctness**
- F04/F20: `add_point_layer(crs=...)` converts in code (`core/agent/coordinates.py`); implausible request coordinates are no longer read as project CRS.
- F05: `calculate_service_area` vets `speed_field`, flags a metre/hour mix-up, never replaces a good layer with a zero-length one.
- F01: isolated scripts no longer rename the live project or clear its dirty flag.

**UX / exports**
- F10 nudge only for user-named outputs; F11 highlights removed from the canvas scene; F12 dashboard location/notice; F13 CSV BOM + X/Y; F06 temporary-layer note; F15 sensitivity confirmation; F24 Memory dialog empty state.

**Still open:** F07, F08, F09, F19, F22, F25, per-turn token display, marker clustering; `SECURITY.md` now documents schema exposure and unprompted downloads.

<a id="v1-16-0-rc7"></a>
## [1.16.0-rc7] — 2026-09-28 — Release candidate 7 for 1.16.0: isolation-worker Windows fixes, local-data UX redesign, georeferencing transforms, smart-mapping memory

Everything merged to `main` since rc6 (PRs #43–#69). No breaking changes; still QGIS 4.2+.

**Fixes, from a live Windows QGIS testing session (`execute_pyqgis_script`'s isolation worker):**
- A wrong interpreter could resolve to the QGIS application binary itself, hanging silently to the
  full 60s timeout with no diagnostic — now refused fast, before ever attempting to spawn it.
- `ModuleNotFoundError: No module named 'qgis'` on a genuinely correct interpreter — QGIS's own
  C++ bootstrap adds the `qgis` bindings to the embedded interpreter's `sys.path` at startup but
  never exports it as `PYTHONPATH`; the worker now inherits the live plugin process's own resolved
  `sys.path`.
- `select.select()` on a pipe silently failed on Windows (sockets only), losing worker stderr for
  diagnostics; rewritten to a kill-then-read pattern that needs no `select()` at all.
- The 20s startup handshake timeout was sized off a lightweight CI Docker image, too short for a
  real desktop QGIS cold start with more providers to register and antivirus scanning a freshly
  spawned `python.exe`; widened to 60s.
- A blank Windows console window briefly appeared during the worker's spawn (Windows' default
  behavior for a console-subsystem process spawned from a GUI parent); suppressed via
  `CREATE_NO_WINDOW`.

**Fixes, local-data download flow:**
- A one-letter typo in a "download"/"online" reply ("dowmload") lost track of the original pending
  request entirely, derailing the rest of the turn onto an unrelated fetch — replies within a
  close-match ratio of the two headline words now resolve correctly.
- The Geofabrik region offered could be the wrong one (a neighboring country, or the literal
  meaningless coordinate "(0.000, 0.000)") because the offer was built from the QGIS canvas's
  current view centre rather than the coordinate the request itself named — now prefers a
  coordinate found in the request text, falling back to the canvas centre only when none is named.
- **Redesigned the interaction entirely**, per direct user feedback that a free-text "reply
  download or online" question interrupted every eligible request, even the routine case with no
  real decision to make: a background connectivity probe now lets the routine case (good
  connection, a reasonable/known extract size) download silently with only an informational note;
  a large/unknown size, or a poor/offline connection regardless of size, asks via clickable chips
  (not free text) — naming the slow/offline reason when that's why it's asking, since field users
  in low-connectivity areas need an explicit choice rather than a silent guess that might hang.

**Fixes, `calculate_service_area`:**
- The single-band hull polygon (the common case — one scalar travel-cost value) got zero styling
  at all, unlike its already-styled line/multi-band siblings — now gets the same
  `proximity_buffer` treatment `buffer_analysis`'s polygon output already uses.
- Re-running the same analysis, or a follow-up reusing the same origin, stacked a new
  identically-named layer on top of the old one every time instead of replacing it (`QgsProject.
  addMapLayer()` doesn't deduplicate by name) — now removes any stale same-named layer first.

**Fix, exports:** an exported CSV from a Processing-algorithm intermediate output got an
unreadable, auto-generated filename (`out_<name>_<uuid>.csv`) sitting in a temp directory QGIS
could clean up at any time, and could not reliably be opened afterward. Exports with no explicit
output path now always land under the project's own `data/20_processed` folder (or a per-profile
QGIS folder for an unsaved project) with a clean, sanitized name — never scattered across the OS,
never an ugly temp basename.

**Security:**
- `execute_pyqgis_script` now runs in a separate, persistent worker process holding its own
  `QgsApplication`, with no Python-level access to this plugin's in-memory credentials or
  conversation history (`IMPLEMENTATION_TRACKER.md` §1.11 Phase 1) — the existing AST/builtins
  sandbox still runs inside the worker as defense in depth, unchanged.
- The cloud-provider data-protection egress gate's remaining `§1.4` deployment decisions (default
  mode, override policy, layer-classification ownership, cloud script-execution scope,
  provider-switch history, policy-setting location) are answered and documented — 5 of 6 resolved
  directly, one deliberately left for a deployment-specific DPIA sign-off.

**New:**
- A direct "Sensitivity" UI control (a new dock header button, alongside Memory/Settings) for
  tagging a loaded layer's data classification — previously reachable only by asking the model to
  do it in chat.
- `georeference_image` gained a `transform_type` parameter (`"tps"` default/unchanged, `"linear"`,
  `"helmert"`), matching QGIS Georeferencer's own transform vocabulary, and now reports **RMSE**
  plus `scale`/`rotation` so alignment quality is visible instead of silently unreported.
- Analysis-tool output styling is now remembered per project: a follow-up request producing a
  similar output (e.g. the same buffer type for a different area) visually matches the one before
  it, instead of always reverting to one hardcoded default per output role. Closes the
  design-state-memory half of `IMPLEMENTATION_TRACKER.md` §1.16 "smart mapping" — the
  request-validator/task-planner/tool-router half of that architecture is deliberately not built
  yet, flagged there for its own dedicated pass rather than guessed at in this one.

**Fix:** map-dashboard feature sampling now spreads evenly across a whole over-cap dataset instead
of only the first N features (which could silently show only one corner of the data for a source
sorted/grouped by region); `estimate_road_speeds` can now be given a country for a more realistic
per-road-class speed default than one flat global assumption.

**Docs/governance:** release tags now use the `cartogen-ai-v<version>` prefix, not
`commercial-plugin-v<version>` (which read as a proprietary-licensing signal on a repo that has
been GPL v2 since its first tag); personal contact info and internal-only business/strategy
documents removed from this open-source repo; README/metadata repo links pointed at this canonical
repo instead of a stale sibling; `pyproject.toml`'s version kept in sync with `metadata.txt`.

Full automated suite: 2,313 tests passing, 139 skipped. Zero Ruff violations. **Not verified in
this environment:** neither GDAL nor numpy is installed in this sandbox, so `georeference_image`'s
actual `gdal.Open`/`CreateCopy`/`SetGeoTransform` I/O path is untested end-to-end (only the
transform-fitting math itself is unit-tested, with exact-recovery assertions); no live QGIS session
confirmed the remembered-styling feature's visual consistency across two real follow-up requests
(the recall/record logic itself is fully unit-tested). The isolation-worker and local-data fixes
were reported and verified against a real Windows QGIS 4.2.2 session by the user directly; the
local-data redesign's live-QGIS test suite (`qgis-live-tests` CI, real QGIS 4.2.2 Docker image)
passed for real.

<a id="v1-16-0-rc6"></a>
## [1.16.0-rc6] — 2026-09-27 — Release candidate 6 for 1.16.0: task-matcher/OSM-ingest fixes, network-analysis perf, §1.10 closed

Everything merged to `main` since rc5 (PRs #24–#41). No breaking changes; still QGIS 4.2+.

**Fixes:**
- **Task-matcher threshold recognition.** A query naming a time or distance threshold in words
  ("beyond one hour's travel", "2 hours", "30 minutes") was silently overridden with a 5 km
  distance default, because the pattern only matched digits with a singular unit. Now recognizes
  spelled-out numbers and plurals. Live-reported: "Health facilities beyond one hour's travel"
  produced "Given: threshold = 5 km" instead of respecting the stated 1-hour limit.
- **OSM road ingest.** `ingest_osm_features` for a linear key (`highway`/`railway`/`waterway`/
  `aerialway`) now builds real `LineString` geometry from a way's vertices, instead of turning every
  vertex into its own point with no lines at all. A point-typed layer passed as a road network to
  `calculate_service_area`/`travel_time_matrix`/`optimize_delivery_route`/`population_access_gap`
  is now refused with a clear error instead of silently producing meaningless output.
- **Overpass resilience.** A transient Overpass failure (`504`, `429`) is now retried with backoff
  before it costs a whole tool call for nothing — the root cause of several live reports where a
  request burned its entire tool-call budget on repeated hazard/facility-ingest failures.
- **In-place upgrade stale-module bug.** Reinstalling over a running plugin folder (upgrade or
  reinstall to the same path) could fail with a stale-module `ImportError` (e.g. `cannot import
  name 'SETTINGS_PROJECT_INSPECTOR_ENABLED'`) because cached `cartogen_ai.*` modules were only
  evicted when the plugin's own path changed. Now evicted unconditionally on every load.
- **Automatic model selection.** Assigning a model from outside a provider client's fallback list
  (the "auto" picker) never actually took effect — every request still went to the configured
  default (the priciest model, on some providers). Fixed, and the picker now never escalates to an
  expensive or special-purpose (deep-research, robotics, computer-use, etc.) model; it only ever
  steps down to something cheaper.
- **Network analysis correctness.** Service area / travel-time / delivery-route calls now measure
  distance and time in real metres/hours regardless of the layers' CRS or whether the project has
  an ellipsoid configured (previously: degrees on a lat/long layer, ~15% error on Web Mercator).
  An origin/stop point in a different CRS than the road network no longer silently routes from the
  wrong location.
- **Network analysis performance.** A large road network (100k+ roads) no longer freezes QGIS
  during routing — large calls now run on a background thread with progress and a Stop button.
  `calculate_service_area` routes only over roads that can actually be reached within the requested
  cost (exact, not approximate — same result, up to ~150x faster on a real 161k-road network).
  `optimize_delivery_route`'s stop-to-stop distance matrix now skips half its calls when the
  network has no one-way data (the route is reversible either way).
- **GDACS/EONET alert selection.** Both tools now store each alert/event's ID as an `event_id`
  layer field, so a request naming specific alerts ("buffer around 5189969,1563615") can select
  them by ID. `buffer_analysis` gained `only_selected`, so an operation can be scoped to a
  selection instead of always running over the whole layer.

**New, opt-in — off by default, never invoked automatically:**
- `estimate_road_speeds`: writes an assumed per-road-class speed field onto a road network when
  real speed-limit data is sparse (common: one real dataset had `maxspeed` on 0.9% of roads). The
  model is told to present the result as an estimate, not the network's real posted limits.
- Before a road-network-dependent request, the assistant now offers to download a full local
  country/region OSM extract (Geofabrik) once, instead of relying on the live, rate-limited
  Overpass API for a small bounding box every time.

**Docs:** `docs/IMPLEMENTATION_TRACKER.md` §1.10 (exact-ZIP clean-profile install/upgrade test) is
closed — verified in a real, live QGIS 4.2.2 desktop session (not just headless tool code) that a
fresh install and an in-place upgrade both load cleanly, with the toolbar icon and Plugins-menu
entry confirmed as real, rendered Qt widgets. Five scoping documents evaluate third-party libraries
against this project's own real pain points (RestrictedPython, Presidio, semantic-router, LanceDB/
Chroma, Instructor/Outlines); one small, verified fold into the sandbox's denylist shipped, the
rest recommend against adoption or further prototyping — none add a new dependency.

Full automated suite: 2,238 tests passing. Zero Ruff violations.

<a id="v1-16-0-rc5"></a>
## [1.16.0-rc5] — 2026-09-24 — Release candidate 5 for 1.16.0: QGIS 4.2+ only, opt-in data-protection safeguards

Everything merged to `main` since rc4 (PRs #4–#22), cut as a candidate so the remaining
stable-release check (`docs/IMPLEMENTATION_TRACKER.md` §1.10) runs on the code that would ship.

**Breaking: QGIS 4.2 or later required.** `metadata.txt` `qgisMinimumVersion` 3.28 → 4.2. QGIS 3.x
will treat this release as incompatible, so users there stay on the version they already have.
CI's live-QGIS tests now run on 4.2.2 only. The internal 3.x compatibility helpers are kept (on 4.x
they already take the 4.x path) but are now unsupported, untested fallbacks.

**New, and all off by default** — nothing below changes behaviour until switched on:
- **Cloud data protection** (Settings). When a non-local AI provider is selected, blocks (or warns
  about) a tool call or file attachment that would send a layer tagged `RESTRICTED`/`SENSITIVE`, or
  an untagged layer derived from one. Strict mode also protects untagged layers. It is a safeguard
  against mistakes, not against someone who edits their own settings — see `SECURITY.md`, "DPIA
  determination and deployment constraints", for exactly what it does and doesn't cover.
- **Plan-validation gate.** Requires the model to state a plan (`create_plan`) once per turn before
  any DELETE- or PUBLISH-classified tool.
- **Project Inspector.** Adds the project's print layouts, saved map themes and metadata to the
  model's context.

**New tool:** `create_project_folder_structure`, an opt-in, non-destructive project folder layout
(`data/00_raw` for immutable source data through `exports/` and `logs/`). 178 tools in total.

**Behaviour change:** `run_allowlisted_processing_algorithm` now adds an output layer hidden when
no `new_layer_name` is given, treating it as an intermediate step; naming the output keeps it
visible. This addresses a live report of scratch layers cluttering the map.

**Fix: loading from a URL that doesn't serve geodata** (#19). A live report on QGIS 4.2.2 showed
only `Invalid layer: C:\...\Temp\tmp_2kgn_72.geojson` after a URL load. The error now names the
URL rather than the temp copy, and says what the URL actually returned: an HTML page (with a hint
to use GitHub's raw link instead of a `/blob/` page), a zip, XML, JSON that isn't GeoJSON (top-level
key names only, never values), or an empty file. A layer loaded from a URL is named after the URL.
Verified live in QGIS 4.2.2 against a real GitHub `/blob/` page, a real JSON API response and a real
raw GeoJSON link.

**Security.** The `execute_pyqgis_script` sandbox now also blocks `QgsProject.write()` (a project
write to any path, bypassing the confirmation gate) and `QgsApplication.authManager()` (auth
config ID enumeration); both were confirmed exploitable live first. A new always-on prompt rule
(49) tells the model never to store personal data in global memory. With data protection on, the
model can no longer lower a layer's sensitivity tag without the user's confirmation.

**Docs.** GDPR: the DPO determination is recorded (DPIA required, approved with conditions); the
signature on `docs/DPIA_SCREENING_WORKSHEET.docx` is still pending. Scoping documents for process
isolation of `execute_pyqgis_script` (with a real benchmark: ~5 s per cold call, memory layers lose
their data on save) and for the data-protection gate. The README now warns to install the release
asset, not GitHub's source zip.

**Verification.** Full automated suite: 2,103 tests passing, 48 skipped. Zero Ruff violations.
The headless smoke check against this candidate's built zip is recorded in
`docs/RELEASE_SMOKE_TEST.md`'s run log. **Still not done:** §1.10's interactive check in a real
QGIS window (toolbar, menu, clean startup, in-place upgrade).

<a id="v1-16-0-rc4"></a>
## [1.16.0-rc4] — 2026-09-23 — Release candidate 4 for 1.16.0: codebase security review with live adversarial testing

A general codebase review flagged `execute_pyqgis_script`'s AST-based sandbox and
`execute_read_only_sql`'s keyword-blocklist guard as the highest-risk paths — both handle
model-influenced input inside the QGIS process. This candidate acts on that review with live
adversarial testing against a real QGIS 4.2.2 session, not just static reading.

**Sandbox: 2 real bypasses found and fixed.** Both confirmed live before the fix, then
independently re-verified live after it.

1. `qgis.utils` and `processing` — both required, never-blocked modules — import `os`/`sys` at
   module scope, leaving them reachable as plain attributes no matter what the script's own
   `import` statements do: `import qgis.utils; qgis.utils.os.getcwd()` ran with no blocked import
   anywhere in the script. `qgis.utils.sys.modules` then handed back every already-loaded module
   object by name — `subprocess`, `socket`, and `ctypes` were each confirmed reachable this way, a
   full process/network escape via an allowed module's own `sys` import.
2. This plugin's own package was never blocked, so a script could
   `from cartogen_ai.infrastructure.auth import CredentialManager` and read the live in-memory
   session credential store directly (the credential-storage policy from rc2 protects against disk
   persistence, not against a malicious script reading memory at runtime).

Fixed by blocking the `os`/`sys`/`modules` *attribute names* — closing the pattern for any allowed
module that might expose them, not just the two found — and adding `cartogen_ai` to the blocked-
import list, since no legitimate PyQGIS script needs this plugin's own internals (QGIS objects are
always passed in via `local_env`). 6 new regression tests, validator-level and end-to-end through
`execute_pyqgis_script` itself, matching this file's existing bypass-fix pattern.

**Process isolation recorded as the intended real fix, not more denylist patching.** By explicit
decision, this is the same shape of gap every prior `system_tools.py` bypass-fix has been — the
attack surface ("any capability-bearing object reachable through an allowed name") is structurally
unbounded, not a finite list to exhaust. `docs/IMPLEMENTATION_TRACKER.md` §1.11 records this as the
architecture decision needed, along with 3 findings from the same adversarial pass deliberately
left open rather than patched piecemeal: unrestricted `QgsProject.write()` to any path from inside
a script with no confirmation gate, enumerable `QgsApplication.authManager().configIds()` with no
gate, and an unverified question of whether a script can invoke a confirmation-gated tool directly
with a forged `confirmed=True`. `execute_read_only_sql`'s keyword-blocklist guard was reviewed
alongside the sandbox but not live-tested against a real PostGIS connection this pass (none
available) — its string-literal false-positive risk and reliance on DB-level read-only enforcement
are noted in §1.11 as open questions, not confirmed bypasses.

**Observability: 10 best-effort `except Exception: pass` sites now leave a trace.** The same
silent-failure class that let the `QgsLabelObstacleSettings` `NameError` (rc3) hide behind a
generic error message existed at 10 other sites whose fallback behavior matters to the user —
logistics distance/CRS-warning fallbacks, HDX P-code field detection, layer geometry-kind lookup,
the memory DB path lookup, and both snapshot-restore failure paths (a failed rollback can leave a
layer stuck in edit mode). Each now emits a content-free `log_event` (site label and error class
only) while keeping its existing fallback behavior unchanged. Genuinely benign guards — logger
internals, UI callbacks, provider error-body parsing, cache eviction hooks — were left as-is.

**Documentation: `CLAUDE.md` refreshed.** It still described the pre-Phase-11 layout
(`agent/agent.py`, `agent/providers/`), said CI has no QGIS at all, and omitted the Ruff/packaging
checks — all three were false and would have misled the next session working in this repo. Updated
to the real `core/` + `infrastructure/` + `processing/` layout, the live-QGIS `qgis-live-tests` CI
job, and the logging/credential rules from rc2/rc3.

**Verification & Testing**: 1,987 automated tests passing (0 failures, 44 skipped), up from 1,981
in rc3. Zero Ruff violations. Both `qgis-live-tests` CI legs confirmed green.

<a id="v1-16-0-rc3"></a>
## [1.16.0-rc3] — 2026-09-21 — Release candidate 3 for 1.16.0: Ruff and CI-stability gates closed for real

`v1.16.0-rc2`'s own changelog entry left two stable-release gates explicitly open: a pre-existing
Ruff lint failure, and a CI post-test segmentation fault that had only been waived, not
root-caused. This candidate closes both, each through multiple rounds of independent review that
caught real gaps in earlier attempts before they shipped.

**Ruff: 125 violations fixed to 0, not accepted as documented technical debt.** Every finding was
individually verified against live usage (grep for other references) before removal, rather than
trusting `ruff --fix` blindly — which caught one real false positive from the tool itself: `--fix`
removed `requests` imports from 5 provider-client files as "unused," but `tests/test_providers.py`
patches e.g. `cartogen_ai.infrastructure.providers.gemini.requests.get`, which requires the name
to still be importable in that module even though nothing in the file calls it directly (the
actual HTTP calls route through `providers/base.py`'s shared `requests` object, and patching that
same object's attribute via any importer's name still affects every caller). Restored with a
`# noqa: F401` explaining why in the 5 files tests depend on; left removed in the one file
(`cartogen.py`) no test patches.

A real bug was found and fixed along the way: `vector_tools.py`'s `apply_labels()` referenced
`QgsLabelObstacleSettings` for polygon obstacle-avoidance labeling without ever importing it — a
`NameError` on every real call to that code path, silently caught by the tool's own broad
exception handling and returned as a generic error rather than crashing visibly. Live-confirmed
the fix against real QGIS 4.2.2: `apply_labels()` on a polygon layer now succeeds.

**CI segmentation fault: root-caused and fixed, not waived.** An earlier pass had wrapped the
crash in a waiver, first assuming it was specific to the `4.2.2` docker image's Qt build, then
(after `release-3_28` also hit it) blaming a numpy/matplotlib ABI mismatch already present in that
image. A fourth review correctly refused to accept either explanation without evidence, and asked
for the standard the review itself proposed: pin the images by immutable digest, reproduce the
crash with a plugin-code-free control process, and only waive if that control also crashes with
the identical signature. Doing that work — not just writing a more convincing waiver — surfaced
the real cause: ~40 test methods across `test_chat_widget_live.py`/`test_plugin_main_live.py` each
create a real `QDockWidget` via `addCleanup(dock.close)`. `.close()` alone never destroys the
underlying C++ object, so ~40 live-but-closed widgets (each owning child `QTimer`s) accumulated
for the whole run and only got garbage-collected whenever Python's own refcounting happened to
drop the last reference — landing unpredictably, evidently sometimes inside the interpreter's own
shutdown sequence. Reproduced independently on Windows/QGIS 4.2.2 locally AND Linux CI, ruling out
both prior environment-specific theories. Fixed with an explicit `gc.collect()` + a short Qt
event-loop pump before `QgsApplication.exitQgis()`, so any `deleteLater()`-deferred C++ destruction
actually runs while `QApplication` is still fully alive. Verified 4/4 clean local runs after the
fix versus a reliable crash before it; confirmed in CI with zero `Segmentation fault`s on either
image and the fallback waiver never triggering.

Two smaller findings from the same review rounds were also fixed: a CI teardown script that caught
its own cleanup/`exitQgis()` exceptions but still reported success if test assertions alone
passed (now requires both to succeed), and a workflow comment that read as self-contradictory
after the digest-pinning fix landed (reworded to past tense with a pointer to the current state).

**CI hardening beyond the crash fix itself:** both `qgis-live-tests` images (`4.2.2`,
`release-3_28`) are now pinned by immutable Docker manifest digest instead of a floating tag —
`release-3_28`'s own moving tag had drifted mid-session and briefly reintroduced the crash under a
different underlying trigger, which is exactly the failure mode a digest pin exists to prevent. A
plugin-code-free control process (`tests/_ci_qgis_control_process.py`) now runs alongside the real
live-test step, so any future reliance on the fallback waiver is evidence-conditioned against that
same run's control result, not asserted independently.

**Explicitly still open, not claimed done:** the exact-ZIP clean-profile install/upgrade-from-
`1.15.6` test needs a real interactive QGIS GUI session this project's development environment
cannot provide (`docs/IMPLEMENTATION_TRACKER.md` §1.10) — the only remaining item before a stable
production-release decision.

**Verification & Testing**: 1,981 automated tests passing (0 failures, 44 skipped), up from 1,978
in rc2. Zero Ruff violations (down from 125). Both `qgis-live-tests` CI legs confirmed green in an
actual GitHub Actions run, with the segfault waiver's fallback logic never triggering.

<a id="v1-16-0-rc2"></a>
## [1.16.0-rc2] — 2026-09-20 — Release candidate 2 for 1.16.0: security/privacy remediation from a 15-section production-standard audit

A third-party audit against a supplied 15-section commercial-QGIS-plugin production standard,
checked against `v1.16.0-rc1`, returned: QGIS 4.2.2 functional RC = GO, stable production release
= NO-GO, with 3 confirmed P1 code bugs plus 2 P1 release-process gaps. Every finding was
independently re-verified against live code before any fix was applied, and the first fix pass was
itself caught overstating its own results by a second independent review — corrected before
shipping, not after. Two open product-policy questions the second review surfaced (plaintext
credential persistence, raw-content logging) were resolved to the strict option, by explicit
instruction, rather than left as documented exceptions.

**QAction lifecycle leak — fixed and live-confirmed.** `plugin_main.py`'s `unload()` used to call
only `removePluginMenu`/`removeToolBarIcon`, which detach an action from QGIS's menu/toolbar
widgets without disconnecting its `triggered` signal or destroying the `QAction` — confirmed via a
live QGIS 4.2.2 probe that a load→unload→reload cycle left the previous instance's actions alive,
still connected, still parented to `iface.mainWindow()`. Now disconnects each signal and calls
`deleteLater()` before clearing bookkeeping. New `tests/test_plugin_main_live.py` (4 tests) drives
a real load→unload→reload cycle and confirms via `qgis.PyQt.sip.isdeleted` that the first
instance's actions are actually gone — live-confirmed 4/4 passing against real QGIS 4.2.2.

**Plaintext credential persistence removed entirely — strict policy, not an opt-in.**
`infrastructure/auth.py`'s `save_credential()` used to silently persist the API key to plaintext
`QgsSettings` (the Windows registry) any time QGIS's encrypted `QgsAuthManager` was
unavailable/disabled. A first fix pass added an opt-in, consent-gated plaintext path; a second
independent review correctly pointed out that informed consent doesn't satisfy the audit's literal
standard ("do not store tokens in plain `QgsSettings`"). By explicit instruction, the opt-in path
is removed entirely: session-only in-memory storage (never touches disk, gone on restart) is now
the only fallback, unconditionally. `ui/settings_dialog.py` states plainly that a key will need
re-entry after restart, with no alternative offered. Migration code that only reads/removes legacy
plaintext keys written by older versions of this file is retained, so existing users' already-saved
keys still work and get cleaned up opportunistically on a successful encrypted save.

**Logging moved to structured, metadata-only by default.** `core/logger.py`'s `log_info`/
`log_warning`/`log_error` used to forward whatever string a caller built — including tool call
arguments/results and the user's own query/the model's response (as truncated `print()`/`log_info`
calls) — with call sites in `agent_orchestrator.py` and `task_runner.py` passing free-form content
that could embed a key, token, coordinates, file paths, or other sensitive data. A first fix pass
added regex-based secret-pattern redaction; a second independent review correctly pointed out this
only stripped known secret *shapes* and left the broader content (names, coordinates, prompts)
logged. By explicit instruction, logging now defaults to `log_event()`: structured, metadata-only
logging with a hard field allowlist (tool name, status, duration, correlation ID, provider, error
class, counts) — any other field is silently dropped, not passed through. Zero raw prompt,
response, tool-argument, or tool-result content is logged by default anymore. A new explicit,
OFF-by-default `log_diagnostic()` escape hatch exists for a developer actively debugging locally,
gated behind a setting that is never on by default and prints a visible warning on first use.

**CI matrix expanded and actually validated green, not just authored.** The existing test job
gained a `windows-latest` leg; a new `qgis-live-tests` job runs the live-QGIS test suite inside the
official `qgis/qgis` docker images at both ends of `metadata.txt`'s declared `3.28`–`4.99` range
(`release-3_28` and a pinned `4.2.2` — deliberately not `latest`, confirmed via the Docker Hub API
to be an unreleased nightly build, not a stable release), plus a smoke test that builds the actual
release zip and imports from the extracted artifact instead of the dev tree. Validating these jobs
surfaced and fixed 3 real, distinct environment bugs: a `pip install --upgrade pip` failure on the
`4.2.2` image (Debian-packaged pip has no RECORD file, refuses to uninstall itself), a
`--break-system-packages` flag disagreement between the two pinned images (one requires it, the
other doesn't recognize it), and an image-specific Qt interpreter-shutdown segfault on `4.2.2`
occurring immediately *after* all 42 live tests had already passed. Final confirmed-green run:
https://github.com/cartogenai-glitch/CARTOGEN-AI/actions/runs/35534755563

**Explicitly still open, not claimed done:**
- The exact-ZIP clean-profile install/upgrade-from-`1.15.6` test still needs a real interactive
  QGIS GUI session this project's development sandbox cannot provide — tracked as
  `docs/IMPLEMENTATION_TRACKER.md` §1.10.
- A pre-existing repo-wide Ruff lint failure (dozens of unused-import/ambiguous-variable findings,
  confirmed present already at the `v1.16.0-rc1` tag commit, unrelated to this candidate) is
  tracked as a separate cleanup task rather than folded into this security-focused release.

**Verification & Testing**: 1,978 automated tests passing (0 failures, 44 skipped), up from 1,973
in rc1. Live QGIS 4.2.2 confirmation run for the new plugin-lifecycle tests: 4/4 passing. Both
pinned `qgis-live-tests` CI jobs confirmed green end-to-end in an actual GitHub Actions run.

<a id="v1-16-0-rc1"></a>
## [1.16.0-rc1] — 2026-09-20 — Release candidate 1 for 1.16.0: renumbered forward from stable 1.15.6, fixing a real version-ordering defect

**Why this version jumps from `1.5.7-rc5` to `1.16.0-rc1`, not `1.5.7-rc6`.** An independent
external review of the just-published `v1.5.7-rc5` release checked it against QGIS's own
`pyplugin_installer.version_compare.compareVersions()` and found `"1.5.7-rc5"` compares as
**older** than the already-published stable `"1.15.6"` — confirmed by directly running that exact
function in a real QGIS 4.2.2 session: `compareVersions('1.5.7-rc5', '1.15.6')` returns `2`
(second argument is newer). This traces back to a 2026-09-19 decision (predating this RC's own
work) to renumber an in-progress `1.16.0` down to `1.5.7-rc1`, inherited unquestioned through
every RC since, including `rc5`. `1.16.0` was the version actually intended at that point and was
never released under any tag, so it's reused here rather than skipping further ahead.
`compareVersions('1.16.0-rc1', '1.15.6')` was independently re-verified to return `1` (correctly
newer) before this bump. The already-tagged `v1.5.7-rc1` through `v1.5.7-rc5` releases are left as
published — per this project's own convention, tags are never rewritten after the fact — and are
superseded by this line going forward; see the `[1.5.7-rc5]` entry directly below for what that
line's own content was.

All functional content carries forward unchanged from `v1.5.7-rc5` (the real Phase 11
architecture restructuring, the AST-sandbox bypass fix, and the 2 keyboard-navigation fixes — full
detail in that entry below), plus 2 more real, independently-confirmed defects the same review
found in the rc5 release itself:

- **CI packaging assertion was stale.** `.github/workflows/tests.yml`'s "Verify release zip
  packaging" step still asserted the packaged zip contains `core/agent/agent.py` — renamed to
  `agent_orchestrator.py` during the Phase 11 work earlier the same day. The next CI run would
  have failed this assertion even though the package itself was correct (the rename sweep that
  found and fixed every other reference to the old path had only searched `src/` and `tests/`,
  missing this workflow file and, separately, `docs/generate_tools_reference.py`). Fixed and
  verified locally against the real built zip before committing.
- **Stale test counts in released docs.** `README.md` carried two leftover figures (`1,947`
  passed/`38` skipped, and `1,904` tests) from before this cycle's work ever started; the
  `v1.5.7-rc5` changelog entry's own "38-test live suite" claim undercounted itself by 1 (it named
  both `test_agent_live.py` and `test_chat_widget_live.py` but only counted the latter's tests).
  Corrected everywhere to the real, independently re-run current numbers.

**Verification & Testing**: 1,962 automated tests passing (0 failures, 40 skipped) — unchanged
from rc5, re-run again after these fixes. The full 39-test live headless-QGIS Qt suite
(`tests/test_agent_live.py` + `tests/test_chat_widget_live.py`) re-confirmed passing against a
real QGIS 4.2.2 session before this release was cut.

<a id="v1-5-7-rc5"></a>
## [1.5.7-rc5] — 2026-09-20 — Release candidate 5: real Phase 11 restructuring, an AST-sandbox bypass fix, and keyboard-navigation fixes

- **Phase 11 architecture restructuring, finished for real.** `docs/IMPLEMENTATION_TRACKER.md`'s
  own resync at the start of this pass caught the prior "Phase 11 complete" claim as false: only
  thin re-export facades and empty scaffolding existed, with all the actual code still sitting in
  `core/agent/`. This RC does the real move:
  - `infrastructure/` now really holds `auth.py`, `deps.py`, and `providers/` (physically moved,
    not re-exported). `core/models/` holds `transactions.py`, `dataset_status.py`,
    `sensitivity.py`, `confidence.py`. `core/validators/` holds `schema_contracts.py` +
    `pcode_validation.py` (plus their `contracts/*.json` data files). `core/services/` holds
    `prompt_refiner.py`, `tool_router.py`, `task_runner.py`, `learning.py`.
  - `agent.py`'s god-class decomposition: extracted `tool_dispatcher.py`, `usage_tracker.py`, and
    `history_manager.py` from `CartogenAi` (via delegation, so every method/attribute external
    code and tests already depended on by name kept working unchanged), then renamed `agent.py`
    itself to `agent_orchestrator.py` to match the plan's own naming. 1,346 → 1,170 lines.
  - `chat_tab_widget.py` split into `chat_view_presenter.py` (tool-step/plan-progress rendering)
    and `chat_input_controller.py` (file-attachment reading/analysis) — the two subsystems that
    were genuinely self-contained; the rest of that file stays composed as one unit, since tracing
    every method found input-handling and view-rendering woven together too tightly elsewhere in
    it to split further without much larger risk for questionable benefit. 1,839 → 1,522 lines.
  - Verified after every single step (never batched): the full test suite, and the live
    36→38-test headless-QGIS Qt suite (`tests/test_chat_widget_live.py`, real `QTest` widget
    clicks against a real QGIS session) run both before touching UI code (clean baseline) and
    after (confirm no regression).
- **Security fix: a novel `execute_pyqgis_script` AST-sandbox bypass, found and closed.**
  `type.__dict__['__subclasses__']` retrieves the exact same dangerous method the already-blocked
  classic `().__class__.__bases__[0].__subclasses__()` escape chain uses, but via a dict subscript
  on `.__dict__` (never in the blocklist) instead of a literal `.__subclasses__` attribute access
  — invisible to the AST walk's attribute-name check, since the dangerous name only ever appears
  as a string constant inside an `ast.Subscript`. Live-verified before the fix: the exact PoC
  script passed `_validate_script_safety` and, run through the real restricted-`__builtins__` exec
  environment, successfully enumerated all 178 currently-loaded subclasses of `object`. Closed by
  adding `__dict__` to `_BLOCKED_DUNDER_ATTRS` in `system_tools.py`; re-verified the PoC is now
  rejected. 2 new regression tests.
- **2 real keyboard-navigation gaps found via live `QTest` verification, both fixed.** Tab pressed
  inside the chat input box only inserted a literal tab character (`QTextEdit`'s own default) —
  live-confirmed a genuine dead end: nothing after the input box (Send, Stop, everything else in
  the dock) was reachable by keyboard at all. Fixed with `ChatInputEdit.setTabChangesFocus(True)`.
  Escape did nothing — live-confirmed typed text survived an Escape press unchanged. Fixed to
  clear the input box (deliberately narrow: doesn't cancel an in-flight request or touch any
  pending requirement/preview-reply state). 2 new permanent regression tests.
- **Verification & Testing**: 1,962 automated tests passing (0 failures, 40 skipped), up from
  RC4's 1,958. The full 39-test live headless-QGIS Qt suite (`tests/test_agent_live.py`'s 1 test +
  `tests/test_chat_widget_live.py`'s 38) re-run against a real QGIS 4.2.2 session and confirmed
  passing before this release was cut.

<a id="v1-5-7-rc4"></a>
## [1.5.7-rc4] — 2026-09-20 — Release candidate 4: OSM feature ingestion, AST sandbox guardrails, and a 7-bug code-review remediation pass

**Correction to RC3's own changelog entry, found while preparing this release**: a later commit
(`9f8e146`) directly edited RC3's already-tagged, already-pushed changelog text to retroactively
claim `ingest_osm_features` and the AST sandbox guardrails shipped in RC3 -- confirmed via `git
show` against the actual `commercial-plugin-v1.5.7-rc3` tag that neither was present in that
release. The already-public RC3 tag/entry is left as-is (tags are never rewritten once pushed,
per this project's own convention), but both features are accurately new here, in RC4, where they
actually first ship. `CHANGELOG.md`'s own missing `[1.5.7-rc3]` section (this file, unlike
`metadata.txt`, never got one written at all) is backfilled below this entry.

- **`ingest_osm_features` two-phase vector ingestion tool** (`humanitarian_tools.py`): fetches OSM
  nodes and polygon ways via the Overpass API into a temporary GeoJSON on the background thread,
  then safely instantiates the `QgsVectorLayer` on the main Qt thread -- lets the agent
  autonomously populate an empty project with real facilities/infrastructure data for a given area
  instead of stalling for lack of a starting layer.
- **AST sandbox prompt guardrails** (`prompts.py` Rule 6): hardened against the model attempting to
  bypass `execute_pyqgis_script`'s security sandbox to fetch external data itself, steering it to
  `ingest_osm_features` instead when a needed layer is simply missing.
- **Code-review remediation, 7 confirmed correctness/security bugs** (a full multi-angle
  `/code-review` pass over every commit since the last verified checkpoint, each finding verified
  against the real current code -- not just the paraphrase -- before being fixed):
  - `auth.py`: `save_credential()` now reuses the existing `QgsAuthMethodConfig` id on re-save
    instead of leaking a new orphaned auth-database entry on every API key rotation.
  - `auth.py`: `get_credential("ollama")` now falls back to the pre-rename
    `cartogen_ai/ollama_url` setting, so an endpoint configured before the settings-centralization
    pass isn't silently invisible after upgrading.
  - `export_tools.py`: `only_selected=True` with nothing actually selected now errors instead of
    silently exporting the entire layer.
  - `export_tools.py`: `export_layer`/`_derive_csv_path`/`print_map` no longer pop a blocking modal
    dialog when `output_path` is omitted -- reverts a regression that reintroduced exactly the
    agent-turn-stall risk a prior fix (RC-era) had removed.
  - `humanitarian_tools.py`: `ingest_osm_features_network_phase` no longer drops OSM features
    sitting exactly on the equator or prime meridian (a falsy-zero `or` bug on `lat`/`lon` `0.0`).
  - `styling_tools.py`: `change_layer_color()` no longer resets opacity to a geometry-type default
    when the `opacity` argument is omitted, matching its own documented contract.
  - `representation/profiler.py`: fixed a vacuous-truth bug that misclassified all-negative
    numeric fields as `positive_quantity`.
- **One additional latent bug found while testing the above**: a real circular import between
  `core.agent.auth` and `infrastructure/__init__.py` (only reproducible when `auth.py` is imported
  in isolation, which is why the full test suite never caught it) -- fixed by making the
  `CredentialManager` re-export lazy via `PEP 562` module `__getattr__`.
- **Verification & Testing**: 1,958 automated tests passing (0 failures, 0 errors, 38 skipped), up
  from RC3's 1,947 -- 11 new regression tests, one per fix, each reproducing the real bug against
  the real code before confirming the fix.

<a id="v1-5-7-rc3"></a>
## [1.5.7-rc3] — 2026-09-19 — Release candidate 3: Pre-release audit remediation and PyQGIS API modernization

Backfilled into this file 2026-09-20 while preparing RC4 -- this section describes what commit
`9845cb2` (the commit the `commercial-plugin-v1.5.7-rc3` tag actually points to) shipped, matching
`metadata.txt`'s changelog text for RC3 as it read at that commit, before a later commit edited it
in place (see the RC4 entry above).

- Reconciled minimum supported QGIS version to 3.28 (Firenze LTR), matching the `Python >=3.9`
  requirement.
- Replaced deprecated `QgsVectorFileWriter.writeAsVectorFormatV2` with `writeAsVectorFormatV3` in
  `export_tools.py`.
- Replaced deprecated `QgsGraduatedSymbolRenderer.createRenderer` with
  `QgsClassificationMethodRegistry` in `styling_tools.py`.
- Packaged and synchronized release archives (`cartogen_ai.zip` and
  `dist/cartogen_ai_v1.5.7-rc3.zip`) with all 176 tools, the Map Intelligence Engine, and the
  Intelligent Representation Planner (both introduced earlier in the RC3 development range, on top
  of RC2).
- Validated 1,937 automated unit/integration tests passing (38 skipped) and 5/5 live headless QGIS
  pipeline tests with zero deprecation warnings.

<a id="v1-5-7-rc2"></a>
## [1.5.7-rc2] — 2026-09-19 — Release candidate 2: Settings centralization, provider decoupling, shapefile DBF laundering, and release stabilization

Release candidate 2 addresses all feedback and remediation items following RC1:

- **100% Settings Centralization (`src/cartogen_ai/infrastructure/settings_keys.py`)**:
  - Unified all persistent configuration strings, layer custom property keys, and QgsSettings lookup paths into `settings_keys.py`.
  - Replaced literal key definitions across `plugin_main.py`, `system_tools.py`, dataset sensitivity/status/lineage, layer metadata snapshots, and test suites.
- **Provider Import Decoupling**:
  - Made external network library dependencies (`requests`) lazy inside `CartogenProviderBase` and specific provider classes.
  - Allowed `cartogen_ai.infrastructure` and `settings_keys` to be imported and tested cleanly in minimal Python test environments.
- **Robust Shapefile Preflight DBF Laundering (`export_tools.py`)**:
  - Upgraded field name laundering to compute encoded byte length (UTF-8) rather than naive character slices.
  - Implemented iterative while-loop disambiguation (`_{i}`) to guarantee zero field collisions against pre-existing identically-truncated field names.
- **Enhanced Shaded Relief Pipeline (`raster_tools.py`)**:
  - Combined hypsometric tinting with hillshade using QGIS `Multiply` blend mode (`QPainter.CompositionMode_Multiply`).
  - Added strict opacity validation (0.0–1.0) with explicit exception handling if layer composition fails.
- **Verification & Testing**:
  - 100% test pass rate across 1,916 tests (0 failures, 0 errors, 38 skipped).
  - Packaged and verified release archives (`dist/cartogen_ai_v1.5.7-rc2.zip` and `cartogen_ai.zip`).

<a id="v1-5-7-rc1"></a>
## [1.5.7-rc1] — 2026-09-19 — Release candidate 1: QGIS Processing Provider, OGC renderers, geodetics, and architecture remediation

Major release executing the full Part A remediation plan, closing all confirmed architecture, cartography, OGC, and performance gaps:

- **Native QGIS Processing Provider (`cartogen_ai.processing`)**:
  - Implemented `CartogenProcessingProvider` registered with `QgsApplication.processingRegistry()`.
  - Added native `OptimalHubSitingAlgorithm` and `CalculateServiceAreaAlgorithm` callable from the Processing Toolbox, Graphical Model Designer, batch processor, and headless `qgis_process` CLI.
  - Manifest updated: `hasProcessingProvider=yes`.
  - Lifecycle cleaned up in `plugin_main.py` (proper registration in `initProcessing()`, removal in `unload()`, and `QTimer.singleShot` tracking/cancellation).

- **OGC SLD 1.1.0 Export & Cluster Renderers (`styling_tools.py`)**:
  - Added `export_layer_sld(layer_name, output_path)` exporting OGC SLD 1.1.0/1.0.0 via `layer.saveSldStyle()`, with desktop fallback for memory layers. Classified as `PUBLISH` in `tool_operations.py`.
  - Added `apply_point_cluster_style(layer_name, mode, tolerance)` supporting native `QgsPointClusterRenderer` and `QgsPointDisplacementRenderer` via `setEmbeddedRenderer()`. Classified as `MODIFY` in `tool_operations.py`.

- **Architectural Boundary Subdivisions**:
  - `src/cartogen_ai/infrastructure/`: Dedicated boundary exporting `CredentialManager` and `get_qgis_proxy_dict`.
  - `src/cartogen_ai/core/models/`: Domain models (`TurnTransactionLog`, `STATUS_ORDER`, sensitivity/confidence models).
  - `src/cartogen_ai/core/validators/`: Schema contracts and P-code depth validation (`list_contracts`, `validate_layer_schema`, P-code uniqueness/hierarchy).
  - `src/cartogen_ai/core/services/`: Core orchestration (`refine`, `ToolRouter`, `AgentQgsTask`, `maybe_infer_preferences`).
  - Updated `pyproject.toml` setuptools package discovery list.

- **OCHA Print Layout Elements (`layout_tools.py`)**:
  - Added coordinate graticule/grid with auto-interval rounding (`_nice_interval()`).
  - Added MAP_INFO metadata label displaying CRS authid/description and representative-fraction scale (`1:50,000`).
  - Added 32x32mm inset overview locator map with linked `QgsLayoutItemMapOverview` rectangle.

- **Geodetics & Concurrency**:
  - Added ellipsoidal distance calculations via `QgsDistanceArea` for geographic-CRS layers in `optimal_hub_siting`, `location_allocation`, and routing. Fixed `'NONE'` ellipsoid string fallback.
  - Added thread-safe synchronization across background tasks and GUI thread via `RLock` in `agent.py` and `Lock` in `transactions.TurnTransactionLog`.

- **API Token Economy & Performance**:
  - Stabilized serialized request bodies with deterministic alphabetical tie-breaking in `tool_router.py`, enabling Gemini 2.5+ implicit prefix caching (up to 90% prompt discount).
  - Narrowed Prompt Rule 5 to avoid redundant `get_attributes()` round-trips when fields are pre-injected in map context.
  - Scaled token budgets dynamically per agent iteration.
  - Added tail-message prompt caching for Claude and OpenRouter providers.

- **Observability & Networking**:
  - Created custom exception hierarchy (`cartogen_ai.core.exceptions`).
  - Integrated structured logging with QGIS Message Log (`QgsMessageLog.logMessage`) under "Cartogen AI".
  - Added QGIS Network Access Manager proxy detection (`get_qgis_proxy_dict`) across provider HTTP sessions.

- **Cartography & Layer Format Defaults**:
  - ColorBrewer CVD-safe `BrBG` ramps for NDVI/NDRE.
  - Added `create_shaded_relief(dem_layer, color_ramp, azimuth, altitude, opacity)` combining hypsometric pseudocolor elevation tinting with hillshade using Multiply blending (`QPainter.CompositionMode_Multiply`).
  - Added preflight checks in `export_layer` for ESRI Shapefile exports detecting field names > 10 characters and post-truncation name collisions, warning users and suggesting GeoPackage.
  - Centralized all `cartogen_ai/*` QgsSettings and QgsProject properties into `infrastructure.settings_keys`.
  - Replaced silent `except Exception: pass` sites with structured logging in `memory.py`, `auth.py`, and `chat_tab_widget.py`.

  - Text buffer halos (0.8mm round-join), priority configuration, and obstacle avoidance in `apply_labels`.
  - StdDev, Pretty Breaks, and Logarithmic classification modes in `apply_graduated_style`.
  - Dynamic `_geographic_z_factor()` for DEM hillshade and slope on geographic CRS.
  - GeoPackage database style persistence (`saveStyleToDatabase`), UTF-8 shapefile encoding fallback, and SpatiaLite spatial index creation.

- **Code Quality, CI & Verification**:
  - Configured `[tool.ruff]` and `[tool.mypy]` in `pyproject.toml`.
  - Enhanced `.github/workflows/tests.yml` with ruff linting and release zip integrity verification.
  - Total tests passing: **1,916 tests, 0 failures, 0 errors, 38 skipped** (+145 tests added).
  - Package size verified: `cartogen_ai.zip` at **1.41 MB**.

<a id="v1-15-6"></a>
## [1.15.6] — 2026-09-18 — Stable, promoted from rc6

**No code changes from `v1.15.6-rc6`** — this release exists to mark that candidate as the
version actually shipped as "Latest," not to introduce anything new. Six release candidates ran
against this version line over 5 days, each checksum-verified against a real QGIS session before
the next one started:

- **rc1** (2026-09-14): remediated 27 of 32 findings from a full security/QGIS/API/performance/
  code-quality audit.
- **rc2** (2026-09-15): 4 fixes — a missing `requests` dependency declaration, a GDACS country
  filter, dock screen-clamp timing, and the prompt-preview panel's first conversion to in-chat.
- **rc3** (2026-09-15): a missing first-message echo fixed, and tool-call argument shape
  validation added (guards against a double-JSON-encoded arguments string).
- **rc4** (2026-09-16): the recurring `'str' object has no attribute 'get'` crash — reported
  identically at wildly different tool-call counts across 5+ separate incidents — finally
  root-caused for real (`_execute_tool`'s snapshot step was receiving raw, unparsed JSON tool-call
  arguments) after two earlier defensive-guard fixes landed without being the actual cause; a
  custom Qt layout that froze the whole application on first real interactive use, reverted
  outright rather than debugged blind; and a Settings/chat/Activity visual pass.
- **rc5** (2026-09-17): three real orchestrator bugs found from close reading of an actual live
  session transcript — a task-router confidence floor that was computed but never checked
  (routing low-confidence requests to a completely unrelated deliverable, the dominant cause of
  reports that answers weren't "relative to the request"); external API values silently dropped
  by a memory layer's shapefile-era field width; and a destructive-action confirmation gate that
  could be silently bypassed by a plain "Confirm" reply in chat, fixed at 3 compounding layers.
  Plus the full 4-phase Broadsheet UI redesign: a single continuous scroll replacing the Chat/
  Activity tab split, an inline destructive-action confirmation card with clickable Apply-edit/
  Cancel links, the Task Inspector and Project Notes/Memory moved into on-demand dialogs, and a
  new layer-context picker for explicit, opt-out control over what schema reaches the model.
- **rc6** (2026-09-18): `search_web`'s `duckduckgo-search` dependency confirmed genuinely broken
  (silently returns zero results for a real query) and migrated to `ddgs` — found by
  independently verifying every item left open by two rounds of external audit of rc5, rather
  than accepting "reported PASS, not independently rerun" as a final answer. Both audit rounds'
  own headline findings (a release-checksum non-issue caused by this build script's zip entries
  embedding real file mtimes; a licensing-contradiction claim traced to a never-merged draft
  proposal misread as current policy) were resolved without any code change.

**Known, honestly-tracked open items at this promotion, not resolved by it** — see
`docs/IMPLEMENTATION_TRACKER.md` for the current, living list: PostGIS live read-only-SQL
enforcement has never been verified against a real database in this development environment
(Docker's backend won't start there without a one-time interactive first run); a live Gemini
network observation from that same environment is blocked on an interactive credential-store
unlock a headless process never triggers; imagery feature extraction (`ultralytics`/`torch`) is
confirmed installable and importable but not end-to-end tested against a real QGIS raster layer;
and the Community/Professional/Enterprise licensing path (`docs/PRODUCT_TIERS.md`) remains an
open business/legal decision that does not affect this edition's shipped functionality — the
Community edition has never been provider-restricted and ships all 6 provider integrations today.

Full suite: 1754 tests, 0 failures.

<a id="v1-15-6-rc6"></a>
## [1.15.6-rc6] — 2026-09-18 — Release candidate: search_web's dead dependency migrated to ddgs

A real fix found by closing out RC5's remaining open items for real rather than leaving them as
"reported PASS, not independently rerun" — two rounds of external audit on RC5 (see below) had
already confirmed the mechanical release state, but 4 items were still genuinely unverified:
PostGIS live enforcement, a real Gemini network observation, QGIS-version-range coverage beyond
4.2.2, and optional-dependency positive-path coverage. Attempted every one for real.

**`search_web`'s dependency was genuinely broken, and is now fixed.** `duckduckgo_search`, even
at 8.1.1 (the version `requirements.txt` pinned as its documented "thin compat shim" floor),
silently returns zero results for a real live query — no exception raised, nothing for
`search_web`'s own `except ImportError` to catch, so the tool just reported "no results found"
for a completely valid query as though that were a normal, unremarkable answer. The identical
query against `ddgs` (the actual current package this dependency was renamed to upstream)
returned real results immediately, confirmed live, not from reading the deprecation notice alone.
`search_web` now imports `ddgs` first, falling back to `duckduckgo_search` only if `ddgs`
genuinely isn't installed — both expose the same `DDGS` class/`.text()` call shape, so nothing
below the import needed to change. `requirements.txt` and the startup dependency-check banner
(`agent/deps.py`) now track `ddgs` (floored at 9.16.0, the version this fix was tested against)
instead of the dead pin. 3 new tests confirm the preference order and the fallback path.

**The other 3 items got honest, closing answers — not silently declared done:**
- **QGIS version-range coverage**: this machine has exactly ONE real, complete QGIS install
  (4.2.2). The other 3 version directories present (`3.44.12`, `3.44.13`, `4.2.0`) are all bare
  OSGeo4W installer shells with no usable Python environment at all — resolved as "not further
  testable in this environment," a real finding, not a gap left open indefinitely.
- **Optional-dependency positive paths**: `python-docx` and `pdfplumber` both confirmed working
  against real generated test files (a real `.docx` with a table, a real PDF with a table)
  through the plugin's own `read_attached_file`/`extract_pdf_tables` code, in an isolated
  throwaway environment. `ultralytics`/`torch` installed and imported successfully the same way,
  confirming the packages work on this machine — completing that specific tool's own end-to-end
  test needs `qgis.core` plus a real raster layer, meaning installing a real ML runtime into the
  live QGIS Python environment rather than a disposable one; deliberately not done without
  explicit sign-off, given that weight and persistence.
- **PostGIS live verification and a live Gemini network observation remain genuinely blocked** —
  Docker Desktop's backend won't start without a one-time interactive first run only a human can
  complete; the real QGIS profile has a Gemini provider configured, but its encrypted credential
  needs the interactive GUI's master-password unlock, which a headless boot never triggers.

**Two rounds of external audit on RC5**, both instructive: the first flagged the release checksum
as unreconciled, which traced to `plugin_upload.py`'s zip embedding real on-disk file mtimes
(never normalized) — a checksum mismatch across independent rebuilds is not, by itself, evidence
of a content problem with this build script, documented plainly so it stops causing false alarms.
The actual published GitHub asset was re-downloaded and re-hashed fresh, twice, confirming the
real release was never in question. The second flagged a "product identity/licensing
contradiction" between the shipped 5/6-provider Community edition and a supposed "Community
contract" limiting it to 3 — traced to `docs/archive/TIER_RESTRUCTURE_PROPOSAL_2026-08-20.md`, an
explicitly-marked, never-merged DRAFT being misread as current policy; `README.md`, `CLAUDE.md`,
and `docs/PRODUCT_TIERS.md` are actually mutually consistent, and the audit withdrew the finding
once shown the exact quotes. Two small real documentation fixes came out of that exchange anyway:
a stale "165-tool" count in `docs/PRODUCT_TIERS.md` (live count is 169), and a leftover "Internal/
commercial use" phrase in `README.md`'s Support section, inconsistent with the rest of the page's
Community/GPL framing.

Full suite: 1754 tests, 0 failures (up from rc5's 1751).

Still a release candidate, not final.

<a id="v1-15-6-rc5"></a>
## [1.15.6-rc5] — 2026-09-17 — Release candidate: router/field-width/confirmation-gate fixes, and the Broadsheet redesign

An extended live-testing session on top of `v1.15.6-rc4` surfaced 3 more real, code-grounded bugs
in the orchestrator pipeline, all reproduced and fixed against the real agent — not from a chat
transcript's own summary text, but from the raw QGIS Python Console's `[Agent] Tool call:`/
`succeeded`/`FAILED` lines, since two of the three bugs were exactly the case where the model's
own prose confidently described something that never actually happened. Source commits `ce91b6a`,
`96fd84b`, `ed6c42b`.

**1. The task router's own confidence floor was computed but never checked.**
`task_matcher.classify()` already flags a match `ambiguous` when it scores below
`CONFIDENT_SCORE=0.34`, but `prompt_refiner.analyze_request()` built a full "Recognised task X,
deliver Y, prefer tools Z" system-prompt directive from the low-confidence match anyway. Live
evidence: "apply a color ramp to the raster layer" (score 0.33) got routed to an unrelated HDX/3W
CSV-export task; the model then reported a fabricated GPKG/CSV export instead of touching the
raster at all. Fixed by falling through to the same "nothing matched" path a genuinely unmatched
query already gets, but ONLY for the "below confidence floor" reason — a *tied*-but-above-floor
match (e.g. a 0.38-scoring "dashboard" query merely tied against a much weaker cross-section
match) is left alone, since nulling that out would throw away good matches too, not just bad
ones. This was the dominant root cause behind reports of answers "not relative to the request."

**2. External API values wider than a memory layer's field width were silently dropped.**
GDACS's own `country` property is a comma-joined list for multi-country events (observed at 261
chars); the memory layer's shapefile-era `field=country:string(255)` silently rejects anything
over 255 chars via QGIS's own memory-provider width enforcement — no exception, just a missing
attribute and a Qt log line the tool's own return value never reflected. Fixed with a small
`_clip_to_field_width` helper (one copy per file, matching this codebase's existing per-file-
helper convention) applied at all 3 affected write sites (GDACS/EONET/fires, and the two
humanitarian incident-point writers).

**3. A destructive-action confirmation gate could be bypassed by normal chat use, not misuse —
the most serious finding.** Traced a specific live sequence: a `field_calculator` `PREVIEW_
REQUIRED` gate fired mid-plan, the user replied "Confirm" in the chat box rather than the
Activity tab's own "Confirm and Apply Edit" button, and the actual tool log for that turn showed
`field_calculator` was never called — the model fabricated a full "Confirmation Acknowledged...
Evaluated Numeric Severity: 2" narrative while the field was never written. Three compounding
structural gaps, fixed together: `_real_execute_tool` used to only start a fresh safety-gate plan
when the task list was completely empty, otherwise gluing the pending confirmation onto
`tasks[0]` of whatever plan happened to already be active — silently overwriting an unrelated,
possibly already-`DONE` task; a new `add_task()` on the task manager always appends a dedicated
task instead. The chat send path gained the same deterministic resolution the Activity tab's
button already used (`agent._real_execute_tool(pending_tool, pending_args, user_confirmed=True)`
directly, no LLM turn) for a plain-text confirm/cancel reply — narrow enough that only an exact
yes/no-shaped reply is intercepted, so an unrelated new message can never hijack a stale gate.
`get_formatted_task_context()` now also surfaces the pending tool/arguments as defense-in-depth.

**Broadsheet redesign** — a full visual and structural redesign of the dock, from a user-supplied
15-state mockup board reviewed live and confirmed direction-by-direction:
- **Single continuous scroll, no more Chat/Activity tabs.** A sticky plan strip (progress bar,
  now stating e.g. *"3/4 steps complete — 1 needs you"* directly instead of a bare fraction, plus
  the task list) sits above the chat thread in one view — directly fixes a live audit finding
  that the one task genuinely needing a decision could scroll out of view inside the old tab's
  capped list. The Task Inspector moved to a per-task dialog opened by clicking a plan-strip row;
  Project Notes/Memory and Learned Preferences moved to a new dialog opened from a header button.
- **Inline destructive-action confirmation card.** Replaces the plain-text gate message with a
  real card (layer/field summary, rationale, code snippet, clickable Apply-edit/Cancel links) —
  wired to the exact same safe confirmation path fix 3 above built, not new logic.
- **Layer context picker.** A new composer control gives explicit, per-question, opt-out control
  over which loaded layers' schema reaches the model — a layer already tagged via the existing
  `set_layer_sensitivity` tool defaults unchecked; a user who never opens it sees unchanged
  behavior.
- Theme-aware magenta/"danger" color tokens (nudging the live QGIS palette, never a flat
  hardcoded color, so it still adapts across light/dark themes) reserved specifically for the one
  thing that mutates data — found and fixed a real bug along the way: the Confirm button had no
  `:disabled` QSS rule at all, so it looked identically clickable whether it actually was or not.

New `docs/LIVE_TEST_SCENARIOS.md` adds 5 multi-turn workflow scenarios (not single-prompt checks
like `docs/RELEASE_SMOKE_TEST.md`) — 3 reproduce this cycle's own fixed bugs, 2 are grounded
directly in the plugin's stated core purpose (map-visualization accuracy and technical-analysis
accuracy), every one verified against actual canvas/attribute-table state, never chat prose.
`docs/USER_GUIDE.md` and the in-app Help window updated to match the redesign throughout.

Full suite: 1751 tests, 0 failures (up from rc4's 1695 — new coverage for every fix and every
redesign phase, live-verified with real headless screenshots and real `QTest` clicks/keystrokes
against the actual Qt widgets, not just unit-level assertions). 34/34 live-QGIS tests passing.

Still a release candidate, not final.

<a id="v1-15-6-rc4"></a>
## [1.15.6-rc4] — 2026-09-16 — Release candidate: confirmed crash root-causes, a router gap, a UI freeze reverted, and a visual redesign

A large batch of live-reported fixes on top of `v1.15.6-rc3`, every one reproduced and verified
against the packaged plugin across an extended live-testing session, not just the dev tree.

**Crashes, root-caused with real tracebacks:**

1. **`'str' object has no attribute 'get'` — the actual root cause, finally confirmed.** This
   exact error text was reported repeatedly across the cycle, at wildly different tool-call
   counts (18, then 3, then 1, then 15) with no traceback to pin it down — two earlier defensive
   guards landed without full confirmation (see below). A live report finally came with a real
   traceback: `_execute_tool`'s pre-dispatch "snapshot" step (`_snapshot_registry.py`, used by
   MODIFY/DELETE tools like `apply_categorized_style` to capture undo state) received the
   model's tool-call arguments as the raw, still-JSON-encoded string straight off the tool call —
   never parsed into a dict, unlike the two real dispatch paths a few lines later, which each
   parse it internally. Any tool registered with a snapshot function crashed this way every time
   it was actually called, independent of anything else that ran first — exactly why the
   tool-call count varied while the crash didn't. Fixed by parsing once, before the snapshot
   call; covered by a new test that reproduces the real traceback shape (a raw JSON string in,
   not an already-parsed dict).
2. **`_compact_old_tool_results` guarded against a non-dict message entry.** A separate,
   legitimate defensive fix found while investigating (1) above, before the real root cause was
   confirmed — `m.get("role")` assumed every entry in the turn's message list was a dict;
   reproduced in isolation (`['x'][0].get('role')` raises the identical text) and guarded either
   way, though the exact mechanism that could produce a non-dict entry was never conclusively
   identified.
3. **Oversized tool results are now compacted immediately, not after 8 more tool calls.** A
   Gemini 400 "input token count exceeds the maximum" error after only 5 tool calls —
   `inspect_canvas_visually` embeds a full base64 canvas screenshot in its tool result, easily
   hundreds of thousands of tokens on its own, but the existing mid-turn compaction only trimmed
   a result once 8 *other* tool calls had also happened, a rule that assumes no single result is
   enormous enough to blow the budget alone. A single oversized result now gets trimmed as soon
   as it's no longer the latest one, immediately after the model has seen it once.

**Tool discovery:** `geocode_and_enrich`/`geocode_batch` share no vocabulary with
"health facilities beyond one hour's travel"-style requests, so they lost the competition for a
slot in the ~40 tools shown to the model out of ~170 registered — the model, unable to see they
existed, spent an entire turn's tool budget hunting the filesystem via `execute_pyqgis_script`
for a local data file instead. Fixed with curated router aliases (the same mechanism already
tuned for 8 other tools with this exact gap); confirmed end-to-end against the real `agent.run()`
loop, not just the router in isolation, and covered by a new live regression suite
(`tests/test_agent_live.py`) that scripts a full realistic turn — geocode, create a plan, add a
real QGIS layer, style it, mark every task `DONE` — and confirms a real layer lands on the canvas
and the Activity tab's actual data source gets populated, closing the loop on a live report that
a "successful" turn produced neither.

**A real UI freeze, reverted rather than chased.** A custom Qt `FlowLayout`, added this cycle for
the Settings dialog's provider pills (then reused in the Activity tab), triggered a live-reported
total application freeze on its first real interactive use — a known Qt failure mode (a resize
feedback loop inside a `QScrollArea`) that headless/offscreen screenshot verification cannot
catch, since it never drives real interactive resize/paint behavior. Reverted outright to plain,
long-established Qt layouts (a vertical stack for the pills, a fixed grid for the Activity tab's
buttons) rather than risk the same failure mode chasing a fix blind.

**Visual redesign**, following a design proposal drawn up this cycle and iterated against real
screenshots and real live feedback: numbered sections and a masthead status line in Settings; a
"Keys" summary showing a masked value and Set/Verified state per credential, directly targeting
an earlier live report where a saved key gave no confirmation it had actually taken; a redesigned
welcome message (a real capability index and clickable starter prompts, not plain markdown) and a
matching restyle of the prompt-preview card; the "Suggested rewordings" boxed panel converted to
in-chat cards, the same conversion the requirement gate and prompt preview already went through
earlier; an Activity-tab fix for buttons overflowing off the dock's edge; and a real correctness
fix for the Activity tab's memory panel, which was showing raw, unrendered `##`/`**` markdown
instead of formatted text.

Full suite: 1695 tests, 0 failures, including a new live-QGIS regression module
(`tests/test_agent_live.py`) that exercises real tool execution against a real QGIS project and
a real task-tracking pipeline, not mocks — closing a real gap every other agent test left open
(mocking tool dispatch directly proves the tool-calling loop is correct, but never proves a tool
call actually creates a real layer or populates the Activity tab's data).

Still a release candidate, not final.

<a id="v1-15-6-rc3"></a>
## [1.15.6-rc3] — 2026-09-15 — Release candidate: 2 more fixes on rc2

Two more real, live-reported fixes on top of `v1.15.6-rc2`, both verified against the packaged
plugin. Source commit `156fea4`.

1. **The triggering message for an in-chat gate is now echoed as its own bubble.** Real live
   report: "the first message i sent on the chat was not showing in the chat box." When a
   fresh message triggered either in-chat gate (`_ask_requirement_in_chat` or
   `_ask_preview_in_chat`), the user's own typed text was never shown as its own "You" bubble
   -- it only appeared secondhand, quoted inside the AI's own message. Both gates now echo the
   triggering message immediately, before the AI's question; the preview-confirm path gained an
   `already_echoed` flag so the same text isn't shown a second time once dispatch happens.
2. **Tool-call arguments are now validated to actually be an object.** `json.loads` succeeds on
   any well-formed JSON document, not just objects -- a double-JSON-encoded arguments string (a
   known real-world LLM tool-calling quirk: the model's own arguments field is itself a
   JSON-encoded string) decodes to a plain string, not the intended dict, and previously crashed
   uncaught on the next line. Investigated as a candidate cause for a live-reported
   `'str' object has no attribute 'get'` crash immediately after a real 18-tool-call Gemini turn
   where every individual tool call succeeded -- not confirmed as the exact site (no traceback
   was available to pin it down precisely), but a real, demonstrable gap in the same bug class
   as two earlier-fixed usage-parsing crashes (`extract_openai_style_usage`).

Full suite: 1689 tests, 0 failures. Live-verified against the rebuilt package (`dist/`
`cartogen_ai_v1.15.6.zip`, 173 entries, sha256 `1d1cd5b5...6530f810`): the full 16-category
interactive checklist (15/15 runnable categories, PostGIS skipped -- no test DB; one transient
network timeout on the OSM category, clean on retry) plus 2 targeted checks proving both fixes
work against the packaged code, not just the dev tree -- see `docs/RELEASE_SMOKE_TEST.md`'s
2026-09-15 RC3 run log entry for the full detail.

Still a release candidate, not final: licensing/publication decision, package provenance
confirmation, and stable-promotion gates remain open — see
`docs/audits/QGIS_PLUGIN_AUDIT_FINAL_REPORT.md` §16 for the full gate table.

<a id="v1-15-6-rc2"></a>
## [1.15.6-rc2] — 2026-09-15 — Release candidate: 4 fixes on rc1

Four real, live-reported fixes on top of `v1.15.6-rc1`, all verified against the packaged plugin
(not just the dev tree). Source commit `62fcb69`.

1. **`requests` declared as a required dependency.** Every provider client
   (`agent/providers/*.py`) and `account.py` import it directly for all LLM API calls, but it was
   never listed in `requirements.txt` -- worked in practice only because QGIS's own bundled
   Python typically ships it already, an unstated host-environment assumption rather than a real
   dependency declaration.
2. **GDACS `country` filter.** A place-scoped request with no explicit bbox (e.g. "the latest
   GDACS alerts for Yemen") previously fell through to `fetch_gdacs_disaster_alerts`'s
   global-coverage default, returning every disaster alert on Earth. Added a `country` parameter
   that filters against GDACS's own per-alert country field (already extracted, never filtered
   on before). Live-verified: every returned alert's country field genuinely contains "Yemen",
   and the filtered count never exceeds the unfiltered count.
3. **Floating dock proactively re-clamped on panel toggle.** Showing the prompt-preview/
   refinement panels grows the dock's forced minimum size enough to push it past the available
   screen height -- exactly the failure mode `_clamp_to_screen_if_floating` (added in `v1.14.1`)
   exists to catch, but that guard only ran from `resizeEvent`, leaving a timing gap that could
   leave the chat input row under the Windows taskbar. Now called proactively the moment either
   panel's visibility changes.
4. **Prompt-preview panel converted to an in-chat exchange.** The "Prompt that will be sent"
   boxed panel (Send this / Send as typed instead / Cancel) is replaced by `_ask_preview_in_chat`
   -- the reasoning and composed prompt post as a normal chat message, and a typed reply resolves
   the same 3-way choice (confirm / edit / cancel) via free text. Same conversion already applied
   to the requirement-gate panel in `v1.15.2`; this was the last boxed panel in the chat flow.

Also fixed in passing: a stale doc reference in `help_tab_widget.py` (an "Edit request" button
that had already been removed in the `v1.15.2` conversion) and a dangling reference in
`.github/workflows/sync-to-private.yml` found while preparing an unrelated Community-publication
artifact.

Full suite: 1684 tests, 0 failures. Live-verified against the rebuilt package (`dist/`
`cartogen_ai_v1.15.6.zip`, 173 entries, sha256 `5aee5c99...377a950`): the full 16-category
interactive checklist (15/15 runnable categories, PostGIS skipped -- no test DB) plus 4 targeted
checks (plugin load/unload via the real `classFactory()` entry point, the live GDACS network
call described above, the screen-clamp firing on a real panel-visibility change, and the old
boxed preview panel confirmed absent with the new in-chat mechanism confirmed present) -- see
`docs/RELEASE_SMOKE_TEST.md`'s 2026-09-15 run log entry for the full detail.

Still a release candidate, not final: licensing/publication decision, package provenance
confirmation, and stable-promotion gates remain open — see
`docs/audits/QGIS_PLUGIN_AUDIT_FINAL_REPORT.md` §16 for the full gate table.

<a id="v1-15-6-rc1"></a>
## [1.15.6-rc1] — 2026-09-14 — Release candidate: audit remediation (27 of 32 findings)

Full multi-domain audit (Security, QGIS/PyQGIS Integrity, API/Network Client, Performance, Code
Quality) against `cartogen-ai-audit-charter.md`, executed over 2 days against this repo's actual
current state. Complete findings register, remediation log, and a synthesized final report live
in `docs/audits/` (`QGIS_PLUGIN_FINDINGS.md`, `QGIS_PLUGIN_AUDIT_FINAL_REPORT.md`) -- this entry
is a summary; those files are the source of truth for every individual finding's evidence, test
reference, and reasoning.

**32 real findings, 27 fixed/mitigated/partial, 2 accepted risk, 3 deliberately untouched**
(all three explicitly no-action-recommended by the audit itself -- large-scope, low-value
rewrites with no demonstrated bug). Test suite grew 1531 → 1680, 0 failures throughout,
re-verified independently on GitHub Actions CI after every push.

**Security**: SSRF-hardened 4 second-hop URL fetches that bypassed this plugin's own guard
(`humanitarian_tools.py`); sanitized CSV/spreadsheet formula injection in `export_to_csv`;
corrected a license-metadata mismatch and documented an optional dependency's stricter license;
cleaned up cached fetch results' leftover temp files.

**API/network**: redacted provider error bodies that can echo back partial API keys; added
retry/backoff to `list_models()` and the 3 recurring-schedule hazard fetch tools (12 one-shot
fetch tools intentionally left for a follow-up); fixed a real crash on a malformed JSON response
in 2 providers; gave connection/timeout errors an actionable message instead of raw exception
text; added an inline disclosure at the moment of file attachment naming which AI provider the
content is sent to.

**QGIS/PyQGIS**: guarded task-completion callbacks and now cancel in-flight tasks on plugin
unload; the Stop button now takes effect mid-batch, not just between rounds; fixed a latent
export-writer bug and 5 more unresolved-enum gaps of the same class; propagated and extended
CRS-unit-mismatch warnings across 3 logistics tools (numeric correction itself remains an open
design decision -- these tools warn honestly rather than guess a reprojection); extended the
destructive-action confirmation gate to 4 more attribute-mutating tools; a styling failure can
no longer leave a shared layer permanently unstyled.

**Performance**: excluded the 3 network-fetch hazard tools from scheduled/recurring workflows,
closing a real QGIS-GUI-freeze risk (the underlying off-main-thread dispatch rework remains
open); stopped rebuilding a spatial index once per time bucket instead of once; cached
building-footprint tile downloads; moved attachment parsing off the Qt main thread; capped the
candidate×demand pair count in facility-siting tools against unbounded input size.

**Code quality**: pinned an unofficial-API dependency to a known-working range; synced drifted
version metadata across `pyproject.toml`/`README.md`; added real behavioral tests for all 24
previously-untested tools (9 raster/classification, 15 vector/layer-management) -- 0 of 169
tools now have zero test coverage, down from 24.

**CI**: added a `gitleaks` secret-scanning job (GitHub's native secret scanning isn't available
on this private repo without a paid GHAS license -- confirmed directly via the API) and enabled
Dependabot vulnerability alerts and automated security fixes.

Tagged `commercial-plugin-v1.15.6-rc1` rather than promoted straight to a final release: several
release-readiness gates remain open independent of the code itself -- an interactive QGIS smoke
test, a licensing/publication decision, and package identity/provenance confirmation. See
`docs/audits/QGIS_PLUGIN_AUDIT_FINAL_REPORT.md` §16 for the full gate table.

<a id="v1-15-5"></a>
## [1.15.5] — 2026-09-13 — Patch: fixed a second instance of the "'str' object has no attribute 'get'" crash

Three more live reports came in right after v1.15.4 shipped -- same exact crash text, but with
completely different tool sequences each time (4 tools, then 9 tools, none overlapping with
the hazard/HDX tools v1.15.4 fixed), all on a session configured with **Google Gemini**.

Three separate reproduction attempts (a scripted client, a real-QGIS run with real layers, and
a run through the actual cross-thread dispatcher mechanism a live session uses) all came back
clean against the reported tool sequences -- ruling out every individual tool involved and the
dispatch machinery around them a second time. The common factor across all three reports
wasn't any specific tool; it was the provider.

**Root cause**: `providers/base.py`'s `extract_openai_style_usage` (added in v1.15.0's Gemini-
caching-visibility work, and not covered by v1.15.4's audit since that code didn't exist yet
when this bug class was first found) extracted the cache-hit count with:

```python
cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
```

This only degrades safely when the field is missing or falsy. If a provider's OpenAI-compatible
response ever returns `prompt_tokens_details` as a **truthy non-dict** (a bare string being the
most likely real shape for a compatibility-shim quirk), `x or {}` returns `x` itself -- `or`
short-circuits on the first truthy operand -- and the following `.get()` raises uncaught,
producing exactly the reported error text. Confirmed with a one-line repro:
`("some string" or {}).get("cached_tokens")` raises `AttributeError: 'str' object has no
attribute 'get'`.

**Fixed** with an explicit `isinstance(details, dict)` check instead of relying on truthiness.
This is the shared usage-extraction point for all 4 OpenAI-style providers (Gemini, OpenAI,
OpenRouter, and the hosted-gateway prototype), so the fix protects all of them, not just Gemini.
New regression test confirms the exact malformed-response shape now degrades to "no cache-hit
info available" instead of crashing the whole turn. Full suite 1530 -> 1531, 0 failures.

<a id="v1-15-4"></a>
## [1.15.4] — 2026-09-13 — Patch: root-caused the "'str' object has no attribute 'get'" crash

Following up on `BUG-2026-09-13-2` (see `docs/BUG_TRACKER.md`): a full audit of the tool-
dispatch and `.get()` call surface, prompted directly by the live crash report, found the
real gap.

**Root cause**: `agent.py`'s `_execute_two_phase_tool` (the dispatch path used by
`fetch_worldpop_population` and the 3 hazard-monitoring fetch tools, among others) has no
exception handling of its own -- unlike the regular tool dispatch path, which wraps its
function call in a broad `try/except`. Within that unguarded surface, 3 real network-fetch
functions called `.get()` on a freshly `json.loads()`'d API response OUTSIDE their own
`try/except`'s coverage: `fetch_nasa_eonet_events_network_phase` and
`fetch_gdacs_disaster_alerts_network_phase` (`hazard_monitoring_tools.py`),
`fetch_hdx_admin_boundaries_network_phase` (`humanitarian_tools.py`). If any of these APIs
ever returned valid JSON that wasn't a dict (a bare string/list/null error body -- GDACS's
own docs already warn its data "may require further validation"), that `.get()` call raised
an uncaught `AttributeError` that escaped the entire tool-calling loop, surfacing as a bare
Python exception in the chat instead of a normal error message.

**Fixed in two parts**:
- A general safety net in `agent.py`'s `_execute_tool`: any exception from any tool dispatch
  path now becomes a normal `{"error": ...}` result. This closes the whole class of bug for
  every tool -- present or future -- not just the 3 found.
- Proper `isinstance(data, dict)` guards at the 3 specific sites (plus
  `fetch_building_footprints_network_phase`'s per-line JSON parsing, same pattern, lower
  risk), giving a clear, attributable error message instead of relying on the safety net
  alone.

Also fixed a matching but structurally different gap in `chat_tab_widget.py`'s
`_analyze_image` (already caught by its own surrounding `try/except`, so not this specific
bug, but the same risk class, worth closing while auditing this).

5 new tests covering the exact malformed-response scenarios and the general safety net; full
suite 1525 -> 1530, 0 failures.

<a id="v1-15-3"></a>
## [1.15.3] — 2026-09-13 — Patch: the user's own replies weren't showing up in chat

Direct follow-up report after v1.15.2 shipped: "some of my text i sent in the chat is not
showing." Root cause: when a requirement-gate question (see v1.15.2) was answered, the reply
got folded into the pending request behind the scenes -- it was never emitted as its own chat
message. For a request needing only one missing detail this was subtle (the eventual composed
request still appeared once dispatch/preview happened, so something visible did show up
eventually). For a request needing two unresolvable details in a row (e.g. `facility_type` AND
`sector`, both with no safe default to guess), asking a second time silently replaced the first
question with no trace the first answer was ever received -- exactly matching the report.

**Fixed**: `chat_tab_widget.py`'s `send_message()` now echoes the literal reply into the chat
log immediately, in the same `_awaiting_requirement_reply` branch, before merging it into the
pending request text. Live-verified in real QGIS: a genuine 2-round clarification (facility
type, then sector) now shows both replies as their own messages, in order, exactly as typed.
New `test_multi_round_clarification_shows_every_reply_in_chat` plus a new assertion on the
existing single-round test; full live-widget suite 8/8, full suite 1525 tests, 0 failures.

<a id="v1-15-2"></a>
## [1.15.2] — 2026-09-13 — Patch: requirement-gate questions now ask in chat, not a boxed panel

Direct user feedback, with a real screenshot: "i dont like the style of the feedback from
cartogen AI make it more in the chat and get user response interactive chat." The complaint was
about the task-register requirement gate -- asked when a request is missing a slot with no safe
default to guess (e.g. hazard type: guessing wrong produces confidently wrong humanitarian
output) -- which showed as a separate `QGroupBox("One more detail needed")` panel above the
input row, with two buttons and the input box locked read-only. Visually, it read as a foreign
popup rather than part of the conversation above it.

**Fixed** by posting the question as a normal Cartogen chat message instead. The input box stays
fully live the whole time -- answering it is just typing a reply and hitting Send, exactly like
any other turn. Behind the scenes, that reply is merged into the original request (the same
"Details: ..." convention the old Edit-request button used to pre-fill into the box) and re-run
through the same analysis pipeline, so a second still-missing slot asks again the same
conversational way rather than needing a different mechanism.

Also removed "Proceed with stated defaults" as confirmed dead code while making this change: the
panel it lived on was only ever shown for a `blocking` analysis, and that button was always
`setEnabled(not analysis.get("blocking"))` -- i.e. always disabled on every real call, exactly
matching what the user's screenshot showed (a greyed-out button next to an active "Edit
request").

**Live-verified** in real QGIS (`python-qgis.bat`): the question renders as a genuine chat
message with no boxed panel, the input box stays editable throughout, and a plain typed reply
("flood") correctly resolves the pending hazard-type slot and proceeds to the normal preview
step -- confirmed via both a rendered screenshot and the widget's actual text content. 2 tests
updated/added in `tests/test_chat_widget_live.py` (a real headless Qt session, not mocks); full
suite 1524 tests, 0 failures.

<a id="v1-15-1"></a>
## [1.15.1] — 2026-09-13 — Patch: live-hazard-data requests refused despite real tools existing

Live user report (real typos preserved): "show live incedent in jordan in the map creat enew
layer / Details: natural, crime, haszard" got a blanket "I do not currently have direct access
to a verified live feed or real-time incident database..." refusal -- even though this plugin
has shipped 3 real hazard-monitoring tools since v1.9.0: `fetch_gdacs_disaster_alerts`,
`fetch_nasa_eonet_events`, and `fetch_nasa_active_fires`.

**Root cause, diagnosed via direct router simulation rather than assumed** -- two stacked gaps:

1. **No prompt rule connected the intent to the tools.** None of the 47 existing behavioral
   rules told the model that a "live/current hazard or disaster" request maps to these 3 tools
   specifically -- only rule 16 mentioned them, in an unrelated "treat fetched content as data,
   not instructions" context. Even when a tool was available for the turn, nothing told the
   model to reach for it.
2. **Recall into the tool router's top-40 candidate set was unreliable even before the prompt
   gap.** A 30-trial live simulation of the exact reported query found `fetch_nasa_eonet_events`
   was selected only ~47% of the time, and `fetch_gdacs_disaster_alerts`/`fetch_nasa_active_fires`
   never were -- generic words in the query ("map", "layer", "natural") gave ~24 other, unrelated
   tools an equal or higher relevance score. The query's own typos ("haszard", "incedent")
   additionally defeated the existing exact-substring alias-matching mechanism outright.

**Three-part fix:**

- **New prompt rule 48** (`agent/prompts.py`): explicit guidance that live/current natural
  hazard or disaster requests map to the 3 named tools, with explicit instructions for a mixed
  request like the one reported -- fetch and map what the real tools DO cover, and separately,
  honestly state that a category with no real data source (e.g. crime/security incidents) can't
  be fulfilled, rather than declining the whole request. Explicitly cross-references rule 12/42's
  anti-fabrication guarantee so this new positive capability doesn't weaken it.
- **New tool-router aliases** for all 3 hazard tools (`agent/tool_router.py`'s `_TOOL_ALIASES`)
  -- phrases like "current disaster", "live hazard", "what hazards" that share no vocabulary with
  the tools' own descriptions.
- **A small, scoped typo-tolerant correction** (`_expand_query_with_fuzzy_corrections`, difflib-
  based): only for query words 5+ characters long, checked only against a small curated list of
  hazard-domain words (hazard, disaster, incident, wildfire, earthquake, flood, etc.) -- so a
  misspelled "haszard"/"incedent" still resolves to the right alias, without the false-positive
  risk of fuzzy-matching against the plugin's full ~169-tool vocabulary.

**Live-verified end to end** against the exact reported query text: `fetch_gdacs_disaster_alerts`
and `fetch_nasa_eonet_events` are now selected 30/30 trials through the real router (up from
0/30 and ~14/30 before this fix), and rule 48's guidance text is confirmed present in the
resulting assembled system prompt for that query. 11 new tests across `tests/test_prompt_modules.py`
and `tests/test_tool_router.py`; full suite 1512 -> 1523, 0 failures.

**Honest limitation**: the actual downstream model behavior change (does the LLM now correctly
call these tools instead of refusing) cannot be confirmed from this sandbox -- there is no live
network access to a real LLM API here. This release verifies the router selects the right tools
and the prompt carries the right guidance; the user is the one who can confirm the model
actually acts on it in a live session.

<a id="v1-15-0"></a>
## [1.15.0] — 2026-09-13 — Gemini prompt caching (automatic, implicit) + cache-hit visibility

Direct request — "implement gemini caching, check the documentation" — following a real report
of ~168K tokens for one 6-call print-layout turn. Researched Google's current Gemini API docs
before writing any code, not assumed.

**Implicit caching is automatic and free for Gemini 2.5+/3.x models** — no client code needed to
trigger it, ~90% discount on cache hits, no storage cost. It requires the cached content to sit
as a stable prefix above a per-model minimum (2,048 tokens for 2.5 Flash/Pro, 4,096 for 3.x
Flash/3.1 Pro Preview). Confirmed this plugin's system prompt/tools already meet both: they're
computed once before `agent.py`'s tool-calling loop starts and never rebuilt mid-turn — a
multi-call turn's repeated system prompt is exactly the shape implicit caching targets. There was
nothing to implement here beyond confirming it isn't accidentally defeated.

**What was actually missing was visibility.** The Gemini OpenAI-compatible endpoint reports cache
hits via `usage.prompt_tokens_details.cached_tokens` (a sub-breakdown of `prompt_tokens`, not
subtracted from it), but nothing in this codebase surfaced it — so whether caching was helping
was an unverifiable assumption.

- **Explicit caching** (a separate `CachedContent` resource with its own lifecycle/storage cost)
  was considered and deliberately not built: implicit caching already covers the exact scenario
  driving this report — repeated identical content within one turn's loop — for free, and the
  per-turn module-based system prompt (v1.14.0) limits explicit caching's cross-turn reuse value
  for the added complexity.
- `providers/base.py`'s `extract_openai_style_usage` (shared by Gemini/OpenAI/OpenRouter/Ollama)
  now also extracts `cached_tokens` when present.
- `providers/claude.py`'s `from_anthropic_response` gets the same visibility, for symmetry —
  Claude already sends `cache_control` breakpoints (from earlier this session) but never
  surfaced `cache_read`/`cache_creation` token counts either. Anthropic's own `input_tokens`
  deliberately *excludes* cached tokens (unlike Gemini/OpenAI's convention, which includes them
  in the headline total), so it's reconstructed to the full request size for cross-provider
  consistency.
- Session usage now shows e.g. `"~24,747 tokens this session (3 calls, ~14,400 served from
  cache)"` — omitted entirely (not fabricated as 0) when nothing was reported, same honesty
  policy the usage feature has always had.

No new agent tools — 169 tools, unchanged. 18 new tests, full suite 1506 → 1512, 0 failures.
Live-verified end to end in real QGIS 4.2.2: a realistic Gemini response shape parses correctly,
a 3-turn fake-client session accumulates cache hits and produces the exact expected label text,
and the real `ChatTabWidget` renders it.

**Honest limitation, stated plainly**: this sandbox has no live network access to a real Gemini
API key, so whether the actual API genuinely returns `prompt_tokens_details.cached_tokens`
through this specific OpenAI-compatible endpoint (vs. only the native endpoint) is confirmed
against Google's documentation, not confirmed end-to-end against a real response. The parsing
logic is correct for the documented shape and degrades safely (omits `cached_tokens`, doesn't
crash) if the real field name or nesting ever turns out to differ.

<a id="v1-14-1"></a>
## [1.14.1] — 2026-09-13 — Patch: floating dock clamped to the screen

Direct live report: after a long print-layout response, the chat input row was no longer
visible — the floating panel's window appeared to end right where the response content did, no
input box reachable.

Investigated thoroughly before changing anything: tried to reproduce with a small window plus
long content, a bloated Activity tab (many tasks/memory entries accumulated over a session), and
the exact reported scenario (6 API calls, multiple tool-step summaries, a long final response) —
in every headless test, `chat_tab_widget`'s layout correctly kept the input row visible and
positioned within the window (`QTextBrowser.sizeHint()` stays content-independent, confirmed
live; the Activity tab's `QScrollArea` correctly caps its own outward size hint regardless of
its content's real size). Could not reproduce a layout defect in the sandbox.

A floating window that's grown or drifted past the available screen's height/position is a known
Qt/Windows failure mode that produces exactly this symptom — the input row still exists in the
layout, just rendered below the visible screen area, invisible and unreachable without a manual
resize. Added a defensive `resizeEvent` guard: while floating, clamps the dock's geometry to fit
within `QScreen.availableGeometry()` whenever it would otherwise extend past it. Idempotent (a
window already on-screen computes no change), so safe on every resize with no recursion risk.
Only acts while floating — a docked panel is already bounded by the main QGIS window.

Live-verified: forced the dock to an absurdly tall, partly off-screen geometry and confirmed the
guard clamps it back on-screen, with the input row's own on-screen position confirmed within the
visible screen area afterward. `dock_widget.py` has no automated test coverage (no
`QGIS_AVAILABLE` fallback, by its own module docstring), so this relies on live verification per
this file's established convention, not a new unit test. No new agent tools — 169 tools,
unchanged. Full suite unaffected: 1506 tests, 0 failures.

<a id="v1-14-0"></a>
## [1.14.0] — 2026-09-13 — Modularized the 47-rule base prompt by relevance

Follow-up to v1.13.1 (the tool-router side of the same token-waste problem). Direct request: the
remaining ~8,149-token base system prompt should be trimmed the same way tool schemas already
are. Investigated the actual content first, rather than assuming — `BASE_SYSTEM_PROMPT` contains
**no JSON schemas at all** (those are the separate, already-fixed `TOOLS_SCHEMA` path); it's
100% plain-English prose, **47 numbered behavioral rules** always sent in full regardless of
what the request actually needed.

Read and categorized all 47 rules before designing anything, into three tiers — confirmed with
the user via `AskUserQuestion` on risk tolerance for the safety-critical cluster before
implementing:

- **CORE (16 rules, always included)**: task/memory mechanics, the destructive-action safety
  gate, anti-fabrication, output structure, ask-vs-guess defaults. Applies to every request, no
  relevance heuristic needed or wanted.
- **SENSITIVE cluster (10 rules)**: protection-sensitive data handling, never-fabricate-
  security-incidents (rule 42 exists because of a real, cited past incident — a live user report
  of a fabricated Beirut security briefing exported looking authoritative), operational-briefing
  sourcing standards, sensitivity-check-before-export. Included whenever ANY tool from a
  deliberately **wide, hand-verified** trigger list is selected this turn — every export/
  deliverable tool, incident/sensitivity tool, and humanitarian-logistics/routing tool — not
  narrowly gated to "sounds humanitarian." Hand-verified rather than auto-extracted specifically
  for this cluster: a rule's own prose sometimes names the *wrong* tool for triggering purposes
  (rule 42 names `search_web` as the recommended fix for fabrication, not the risky report/
  export action that should actually trigger the rule).
- **Remaining 21 domain rules** (styling, imagery, workflows, documents, forecasting, web
  search, print layouts, time-series dates): trigger tools extracted **automatically** via a
  one-time regex scan of each rule's own backtick-quoted tool mentions against the real
  `TOOLS_SCHEMA` — no hand-maintained list to drift out of sync as tools/rules change.

**Found and fixed a real bug during live verification, not just unit tests**: router-guaranteed
tools (`execute_pyqgis_script`, the 8 always-include core tools) were polluting the
auto-extraction, since their presence in `active_tools` doesn't mean a rule's actual domain is
relevant — rule 30 (print-layout composition) was firing on a plain `"hi"` purely because
`execute_pyqgis_script` is the router's guaranteed no-signal fallback tool, nothing to do with
print layouts. Fixed by excluding router-guaranteed tool names from the auto-extraction signal;
a rule left with zero real trigger tools after that (rule 8) safely falls back to always-on
rather than silently vanishing.

Every rule keeps its **original number permanently** in every tier — 47 rules cross-reference
each other by number (20 such references, confirmed via grep), so renumbering would silently
break them. Included rules are always assembled in ascending numeric order, so the full/
unfiltered `BASE_SYSTEM_PROMPT` (kept for `tests/manual_prompt_rule_evals.py`) is verified
**byte-identical** to this file's pre-modularization content, not just "close enough."
`agent.py`'s `run()` was reordered so `ToolRouter.filter_relevant_tools()` runs before
`build_system_prompt()`, passing the selected tool names through as a new
`active_tool_names` parameter (default `None` reproduces the exact prior behavior for any
caller that doesn't pass it).

No new agent tools — 169 tools, unchanged. **Measured effect**: a real `agent.run("hi")` call's
full payload (system prompt + tools) dropped from ~9,316 tokens (v1.13.1's number) to **~3,184
tokens — ~84% below the original ~22,959-token report** that started this whole thread. Real
GIS requests save 15-30% depending on domain. Live-verified against real QGIS 4.2.2 for a plain
`"hi"`, an export request, a humanitarian-logistics request, and a print-layout request,
confirming the sensitive cluster and the right domain rules appear/don't appear as designed —
plus a spot check across 7 realistic humanitarian-flavored queries confirming the sensitive
cluster fires on every one. 18 new tests, full suite 1488 → 1506, 0 failures.

<a id="v1-13-1"></a>
## [1.13.1] — 2026-09-12 — Patch: a plain "hi" was costing ~23K tokens from tool-router padding

Patch release, found and fixed the same day v1.13.0 shipped: a direct live report that a single
plain `"hi"` message cost **~22,959 tokens for one API call**. Traced to
`tool_router.py`'s `filter_relevant_tools()` always padding out to the full `top_k=40` tool
schemas even for a query with zero real signal — worsened by two real matching bugs, not just
one padding issue:

- **Substring containment, not word-boundary matching.** Name/description scoring used
  `word in text` — a 2-character query word like `"hi"` spuriously substring-matched inside
  completely unrelated tool names (`histogram_equalization`, `highlight_features`, `hillshade`),
  scoring a real-looking +10. That was enough to make the router's own "nothing else matched"
  check evaluate `False`, triggering full `top_k` padding with ~30 more essentially random tool
  schemas. Fixed by splitting tool names on `_` and tokenizing descriptions with the same `\w+`
  regex already used for the query — both checks are now genuine word-boundary membership tests.
- **No-signal queries still padded to `top_k`.** Even once correctly detected as having zero
  real signal, the router still filled the remaining slots with random 0-score filler instead of
  returning only the genuinely useful always-include + fallback set (9 tools). Fixed: a
  no-signal query now returns only tools that scored above 0.
- **A follow-up gap the word-boundary fix alone didn't close**: `"hello there"` still pulled in
  the full padded set, because `"there"` is a genuine standalone word in several tool
  descriptions' ordinary prose (`"is there flooding here"`) — a true match, just for a word
  carrying zero intent signal. A small, conservative stopword list (articles, pronouns, common
  greetings/acknowledgments) is now filtered out of query words before scoring — the curated
  alias list and the always-include/fallback logic are untouched.

Every real-signal query tested (buffer, calculate severity index, NDVI, all 8 existing
alias-coverage tests) is completely unaffected — still gets the full `top_k=40` candidate pool
exactly as before. Measured effect: `"hi"`'s filtered-tools payload dropped from 40 tools
(~8,133 tokens) to 9 tools (~1,027 tokens); a real `agent.run("hi")` call's full payload (system
prompt + tools) dropped from ~22,959 to ~9,316 tokens in live verification against a real QGIS
4.2.2 session, not just the router in isolation. No new agent tools — 169 tools, unchanged. Full
suite 1484 → 1488 tests, 0 failures.

<a id="v1-13-0"></a>
## [1.13.0] — 2026-09-12 — Rate-limit/task-size resilience: 429-aware backoff, adaptive pacing, mid-turn compaction

Direct request: prevent a large/complex request from failing outright when it hits a provider's
API rate limit, or simply from its own size. Investigated actual current behavior before
designing anything, rather than assuming: `agent.py`'s tool-calling loop could fire up to 20
back-to-back `client.complete()` calls with **zero pacing**, and each iteration re-sent every
prior tool result in full — a large task's per-call payload grows unbounded through the turn.
When the iteration limit was hit, the turn just stopped with a static message asking the *user*
to manually break up their own request — no automatic mitigation. Separately, `post_with_retry`
already retried a transient 429/5xx twice with a short 1.5s/3s backoff, but a genuine *sustained*
per-minute quota breach usually outlasts that. OpenRouter's client turned out to already have
real resilience here (a model-fallback chain plus a 30s-wait/3-cycle loop) — confirmed via grep
that Claude, OpenAI, Gemini, and Ollama had nothing like it, only the shared short-backoff path.

- **429 gets its own, longer retry budget** (`providers/base.py`): `RATE_LIMIT_BACKOFF_SECONDS=10`,
  `RATE_LIMIT_MAX_RETRIES=3` (10s/20s/30s, roughly a minute of patience) — separate from the
  existing generic 5xx/network-blip budget, since a rate limit needs to wait out an actual quota
  window while a transient 5xx usually clears in a second or two. Lifts Claude/OpenAI/Gemini/
  Ollama to roughly OpenRouter's own level of sustained-rate-limit resilience. Also fixed
  `gemini.py`'s `grounded_search()` — the one raw `requests.post()` call a grep sweep found
  bypassing the shared retry helper entirely.
- **Adaptive inter-iteration pacing** (`agent.py`): once a turn's tool-calling loop passes 3
  iterations, each further one adds a short `1.2s` delay before the next `client.complete()` call
  — a normal, small request (1-3 tool-call rounds) pays nothing at all; only a genuinely large
  multi-step task starts spacing its own remaining calls out, in direct proportion to how large
  it's getting, reducing the chance of ever tripping a provider's requests-per-minute limit in
  the first place rather than only reacting after the fact.
- **Mid-turn context compaction** (`agent.py`): once a turn's in-flight message list accumulates
  more than 8 tool-result messages, older **successful** ones get replaced with a short
  placeholder — the most recent 8 stay in full. Any tool result containing an `"error"` key is
  **never** compacted, at any age — failures stay load-bearing, the identical call v1.12.0's chat
  tool-steps redesign already made for the identical reason. This is turn-local: the in-flight
  message list never touches persisted conversation history, so compaction only affects what
  gets sent for the rest of the turn already in flight.

No new agent tools — 169 tools, unchanged. Full suite 1484 tests (up from 1478), 0 failures.
Live-verified against a real `CartogenAi` agent instance and real tool dispatch (`get_layers`
against a real `QgsProject`, not a stub) in real QGIS 4.2.2: a 20-iteration looping turn produced
exactly 17 pacing sleeps (iterations 3-19) and correctly compacted 11 old tool results while
keeping the most recent 8 in full.

<a id="v1-12-0"></a>
## [1.12.0] — 2026-09-12 — Onboarding profile, Help auto-show, tidier tool-call summary

Third round of the same real-session feedback thread as v1.11.0, starting with a genuine
regression in that release's own bubble accent stripe, then a further batch of direct requests
clarified via AskUserQuestion before implementing.

- **The v1.11.0 accent stripe wasn't actually rendering.** It looked correct in code and had
  passed a screenshot "confirmation" — but that check only found the expected accent color
  *somewhere* in a full-widget screenshot, not proven to be the bubble itself. The real bug: Qt's
  rich-text table CSS silently drops `border-left` when a `border` shorthand is already set on
  the same cell — confirmed by rendering an unmistakable magenta `border-left` in isolation and
  finding it never appeared in the output at all. Fixed with a two-cell table instead of a CSS
  trick: a dedicated 3px stripe cell using only `background-color` (no border), beside a content
  cell keeping its border but only on 3 sides. Verified properly this time by isolating just the
  `QTextBrowser` (not the whole parent widget, which has its own accent-colored QSS chrome — the
  exact trap that produced the false-positive the first time) and checking for a narrow,
  spatially-consistent run of the exact accent color.
- **Version menu entry removed.** v1.11.0 added a disabled `"Cartogen AI vX.Y.Z"` Plugins-menu
  entry alongside the version already shown inside Help — direct same-day feedback said that was
  one place too many. Version now shows only inside the Help dialog's own content.
- **Help now auto-shows**: the first time the plugin ever loads, and again once after any version
  update (a new `help_last_shown_version` setting compared against `metadata.txt`'s version on
  every `initGui()`) — previously the user had to know to look for it in the Plugins menu at all.
- **New first-use onboarding profile** (`agent/onboarding_profile.py`, `ui/onboarding_dialog.py`):
  a short dialog — narrative intro, then role/use-case, QGIS experience level, and communication
  style pickers — saved as a real, human-readable `user_profile.md` in the QGIS profile directory,
  not a hidden settings blob, so it can be opened and hand-edited directly. Feeds the base system
  prompt on every request via a new `build_system_prompt(user_profile_ctx=...)` parameter,
  deliberately separate from `prompt_refiner.py`'s pre-existing "user_profile" (the Refinement
  Persona sector dropdown, a different concept that only steers the optional prompt-refinement
  rewrite). Deliberately a static dialog, not an LLM-driven conversation — onboarding has to work
  before any API key is configured, which a live "the agent asks you" exchange wouldn't. Re-editable
  anytime via a new Settings → "Edit My Profile…" button.
- **Chat tool-call display redesigned.** Every tool call previously rendered 2 separate lines
  directly in the conversation scrollback (`Using X` / `Used X`) — real feedback called this too
  much visual space, too much raw detail, and too much visual noise for a multi-tool-call turn.
  "Running" status now updates the existing status label in place instead of adding a scrollback
  line; terminal steps are collected per turn and flushed as **one** compact
  `"N tool calls · name, name"` summary with a "Details" toggle — this chat log's first internal
  clickable anchor (intercepted via `anchorClicked` with `openLinks` disabled; real http(s) links
  in AI responses are unaffected, still handled by `openExternalLinks`). Any failed step's error
  text is always shown regardless of toggle state, never collapsed. The toggle is implemented via
  `QTextCursor` position tracking with explicit shift-adjustment for every later block after an
  edited one — directly live-verified with a 2-turn scenario proving stored positions actually
  shift correctly and a later block's toggle still targets the right span afterward, rather than
  trusting that the logic "looks right" (the same lesson this session's bubble-border fix already
  ran into twice).

No new agent tools — 169 tools, unchanged. Full suite 1478 tests (up from 1457), 0 failures.
Live-verified against real QGIS 4.2.2 throughout: `OnboardingDialog` builds and its Other-role
field toggles correctly; a full save writes a real `.md` file to disk and
`get_formatted_onboarding_context()` reads it back; Settings' Edit My Profile button opens it;
`build_system_prompt()` includes the profile block end to end; Help auto-show/onboarding-trigger
logic exercised through all 3 states (first run, same version, version bump) via a mocked
`iface`; the tool-steps toggle mechanism per above.

<a id="v1-11-0"></a>
## [1.11.0] — 2026-09-12 — Real-session UI fixes: bubble double-border, Activity tab rename, Help moved to menu

The v1.10.0 UI redesign above was verified against this session's own synthetic `widget.grab()`
screenshots. A user then shared real screenshots from their own live QGIS session, and they
caught two genuine bugs the synthetic ones never surfaced, plus several direct layout requests.

- **Chat bubbles, two stacked bugs.** `QTextBrowser` renders message HTML through Qt's own
  rich-text engine — a CSS 2.1-ish subset with **no `border-radius` support at all** — so the
  existing `border-radius:8px` had never actually worked; every bubble has always rendered as a
  sharp rectangle in real QGIS, unlike this same dock's QSS-styled buttons/tabs, which do support
  `border-radius` (a completely different rendering path). Separately, the outer alignment
  `<table>` never set `border="0"`, so Qt's rich-text engine drew its own default border around
  it, stacking visibly with the inner bubble's real border — a genuine double border. Fixed both:
  `border="0"` on the outer table, and the dead `border-radius` replaced with a
  `border-left:3px solid` accent stripe (the same flat-message shape GitHub PR review comments
  and Slack thread replies use) — user messages get the brand accent, agent messages stay
  neutral. `chat_formatting.derive_bubble_colors()` now exposes that accent value directly.
- **A Qt mnemonic-parsing bug.** "Tasks & Notes" rendered as "Tasks _Notes" in the screenshots —
  Qt's plain-text widget-label parser treats a bare `&` immediately followed by a space as an
  accelerator marker it can't resolve. (The QGIS Plugins-submenu title `"&Cartogen AI"` is *not*
  affected — `&` immediately followed by a letter is a normal, working mnemonic.) A full sweep
  found the same `"X & Y"` pattern in 3 more `tasks_tab_widget.py` labels (`QGroupBox`,
  `QPushButton` — the same affected widget types) not visible in the screenshots but very likely
  broken the same way, plus 3 rich-text `QLabel`s that aren't actually affected (HTML content
  bypasses the mnemonic parser) but got the same wording fix for consistency. Renamed the tab
  itself to **Activity** — the user's own choice among the options offered — rather than just
  escaping the ampersand, spelling out "and" everywhere else.
- **Help moved out of the dock entirely**, into the QGIS Plugins menu (`Cartogen AI → Help`) as a
  standalone non-modal dialog reusing the existing `HelpTabWidget`. A new disabled
  `"Cartogen AI vX.Y.Z"` menu entry (read at runtime from `metadata.txt`, mirroring
  `plugin_upload.py`'s own `get_plugin_version()`) makes version info discoverable from the main
  menu, per direct request — also shown a second time at the top of the Help dialog's own content.
- **Quick-suggestion chip row removed** from the bottom of the Chat tab ("irrelevant" — direct
  feedback). `QUICK_SUGGESTION_CHIPS` stays defined in `dock_constants.py`; Help's own
  example-prompts list is its only consumer now.
- **Both scrollbars showing at once on the Activity tab, fixed.** Its `QScrollArea` now forces
  `ScrollBarAlwaysOff` horizontally so content wraps instead of ever triggering horizontal
  scroll; vertical scrolling (needed to stop the dock forcing the whole QGIS window taller than
  the screen) is unchanged.

No new agent tools — 169 tools, unchanged. Full suite 1457 tests (up from 1456), 0 failures.
Live-verified against real QGIS 4.2.2: 2 tabs (Chat, Activity, down from 3), zero chip buttons,
horizontal scrollbar policy confirmed `ScrollBarAlwaysOff`, `HelpTabWidget` builds standalone
with a version string, and `dock-panel.png`/`chat-conversation.png` regenerated to show the
corrected UI.

<a id="v1-10-0"></a>
## [1.10.0] — 2026-09-12 — UI & Chat Redesign: brand-accent blending, theme-reactive SVG icons

A visual polish pass on the dock/chat UI, grounded in real QGIS plugin design research rather
than generic web-design advice — published first as a review Artifact, corrected once (a
research agent had reported 3 already-fixed UX-audit items as still open; re-reading the live
code before planning caught it), then implemented as 4 workstreams. Structure, the markdown
renderer, and the message-bubble mechanism are unchanged — this is polish on a sound base, not a
rebuild.

- **Two-tier theme detection.** `ui/theme.py`'s new `_detect_theme_mode()` checks QGIS's own
  named theme (`QgsApplication.instance().themeName()`, `"Night Mapping"`/`"Blend of Gray"`)
  before falling back to the existing palette-luminance read — QFieldSync's real, shipping
  pattern (`qfieldsync/gui/utils.py`), since a named theme can pick a scheme that doesn't show
  up as a clean luminance difference in every `QPalette` role.
- **Brand-accent color blending.** New `_brand_accent()` in `chat_formatting.py` blends QGIS's
  own live accent color toward the Cartogen brand teal (`#1F7A6C`) at a modest 0.35 ratio,
  reusing the already-tested `_blend_hex()` helper — a blend, never a replacement, so the accent
  still varies across QGIS themes instead of becoming one fixed color. Wired into
  `derive_bubble_colors()` (the user-message bubble tint) and `build_dock_stylesheet()`
  (buttons, selected-tab underline, focus border, chip buttons). The first brand color to reach
  the running UI at all — every color before this was purely QGIS-palette-derived, with zero
  connection to the plugin's own documented brand system.
- **Theme-reactive SVG icons.** New `ui/icons.py`: hand-authored, in-repo SVGs (attach, send,
  stop, settings) — matches the observed QGIS plugin-ecosystem convention (custom SVG icons
  in-repo, e.g. `opengeos/qgis-plugin-template`) rather than an icon font. `themed_icon()`
  renders a template at a given color entirely in memory (no temp file), colored from the live
  palette at construction time — the same pattern TerraLabAI's `QGIS_AI-Segmentation` plugin
  uses for its own dock icons. Replaces the plain Unicode emoji (📎 ➤ ⏹ ⚙) in the chat input
  row and the Settings button. The toolbar/menu action icon also switched from a flat `icon.png`
  to `icon.svg`, a copy of the real brand mark — placed at the plugin root specifically because
  `plugin_upload.py`'s `EXCLUDE_DIRS` excludes the whole `branding/` folder from the release
  zip; pointing directly at `branding/cartogen-mark.svg` would have silently shipped a plugin
  with an empty toolbar icon. Caught by checking the exclusion list before wiring it up, not by
  trial and error.
- **One wording alignment.** The Preview panel's bypass-send button ("Send my wording only") now
  matches the Refinement panel's identical action ("Send as typed instead") exactly — the one
  real inconsistency once the other 3 items a prior UX audit flagged were confirmed already
  fixed in code.

No new agent tools — 169 tools, unchanged. 9 new tests (color-blend determinism/non-collapse
behavior, icon SVG generation). Full suite 1456 tests (up from 1447), 0 failures. Live-verified
against real QGIS 4.2.2 via actual rendered screenshots of the wired-up input row, dock header,
gate-panel wording, and toolbar icon, in both light and forced-dark palettes — not just
import-success checks, since a visual redesign can't be verified any other way.

<a id="v1-9-0"></a>
## [1.9.0] — 2026-09-12 — Live Hazard Monitoring: NASA FIRMS/EONET + GDACS tools, dashboard freshness badges

Inspired by [koala73/worldmonitor](https://github.com/koala73/worldmonitor)'s live-event
dashboards (crisis/disaster alerts, satellite fire detections) — adapts the *techniques*, not
code (a completely different stack), and deliberately kept narrow: hazard data feeding this
plugin's existing humanitarian analysis tools, not a general "crisis/geopolitical intelligence"
product. Positioning checked against this project's own commercial strategy docs before
building — see `docs/archive/COMMERCIAL_PRODUCT_STRATEGY.md`'s feature-placement test and
`docs/archive/ENTERPRISE_GROWTH_PLAN.md`'s explicit warning against broadening Cartogen's
positioning beyond humanitarian-GIS-first.

- **3 new live hazard fetch tools**, `agent/tools/hazard_monitoring_tools.py`:
  - `fetch_nasa_active_fires` — NASA FIRMS VIIRS active-fire/thermal-anomaly detections. First
    Cartogen tool needing its own API key, separate from any LLM provider key — a new optional
    field in Settings ("NASA FIRMS API Key"), stored via the same `CredentialManager` every
    provider key already uses.
  - `fetch_nasa_eonet_events` — NASA EONET natural event tracker (wildfires, storms, volcanoes,
    floods, and more). Free, no key.
  - `fetch_gdacs_disaster_alerts` — GDACS UN-coordinated disaster alerts, each with a
    human-assigned Green/Orange/Red severity. Free, no key. Live-verified GDACS's own bbox query
    parameter doesn't actually filter server-side, so filtering happens client-side after
    fetching, the same pattern `fetch_building_footprints` already uses for its tile crop.
  - All 3 use `[min_lon, min_lat, max_lon, max_lat]` (matching `search_stac_satellite_imagery`),
    deliberately not `fetch_building_footprints`'s `[south, west, north, east]` — a real footgun
    confirmed live during this project's own v1.8.3 release smoke test.
  - Re-running any of the 3 (e.g. on a schedule) **replaces** that layer's features with the
    latest fetch rather than accumulating duplicates. Each auto-tags layer confidence
    (`OBSERVED` for FIRMS/EONET, `DERIVED` for GDACS) and stamps a `cartogen_ai/fetched_at`
    custom property.
- **`generate_situation_dashboard`** — one call fetches all 3 sources for a bbox and exports
  them as a single HTML dashboard.
- **Wired into the existing monitoring scheduler** — all 3 tools added to
  `_ALLOWED_WORKFLOW_TOOLS`, extending its documented safety rationale to a second category
  (idempotent external-data-refresh, never touches user-authored data). `run_monitoring_workflow`
  now reports real "N new fire detections since last check" via its existing
  `_diff_unit_results` mechanism — zero new diffing code, the honest analog of a competitor
  product's persistence tracking built on infrastructure this project already had and had
  already tested.
- **Dashboard freshness badges** — the piece most directly asked for. `generate_html_dashboard`/
  `generate_temporal_dashboard` now render a small color-coded pill per layer that carries a
  `fetched_at` stamp: green "Fresh 2m", amber "Stale 3h", red "Very stale 2d", with a hover
  tooltip showing the exact fetch time. Reproduces the competitor product's exact freshness-pill
  visual pattern in plain inline HTML/CSS — no JS framework, no new dependency. Purely additive:
  a layer never fetched from a live source renders with no badge, and every existing caller
  keeps working unchanged.

41 new tests (25 for the hazard tools, 16 for the freshness badges). Full suite 1447 tests, 0
failures (up from 1406 at the start of this release). 169 tools (up from 165). A real bug
(`generate_situation_dashboard` raising `KeyError` when QGIS is unavailable) was caught by this
release's own test suite and fixed before it shipped. Live-verified against real QGIS 4.2.2 and
the real NASA FIRMS/EONET/GDACS APIs throughout — real layers created, confidence/freshness
stamped correctly, replace-in-place confirmed on a second fetch, client-side GDACS bbox
filtering confirmed to actually narrow results (99 → 3 for a regional bbox), the monitoring
scheduler's diff cycle confirmed against real GDACS data, and the Settings dialog's new FIRMS
key field confirmed to round-trip through the same credential storage every provider key uses.

<a id="v1-8-3"></a>
## [1.8.3] — 2026-09-12 — Patch: release zip was silently missing 4 relocated archive docs

Fixed `BUG-2026-09-12-2`, found and fixed the same day v1.8.2 shipped — caught while verifying
that the v1.8.2 release zip installs cleanly in QGIS, before announcing it.

- **Release zip was missing content.** `plugin_upload.py`'s `EXCLUDE_FILES` matches a file by
  basename regardless of directory. `IMPLEMENTATION_TASK_LIST.md`, `LICENSE_AUDIT.md`,
  `CARTOGEN_AI_PRD.md`, and `CARTOGEN_AI_FEATURE_LIST.md` were correctly excluded there when
  they lived at the repo root (internal dev docs). v1.8.2's repo-organization pass moved all 5
  of those docs (the 4 above, plus `DOCUMENTATION.md`) into `docs/archive/` — a directory that
  is *not* excluded and whose other ~29 files ship normally — but the same 4 stale basenames
  kept matching there too, so `cartogen_ai_v1.8.2.zip` silently shipped without them while their
  sibling `DOCUMENTATION.md` (never in `EXCLUDE_FILES`) shipped fine. Did not affect plugin
  functionality: confirmed via a real QGIS 4.2.2 headless import of the extracted v1.8.2 zip
  that `__init__.py` imports cleanly, `classFactory` is present, and all 165 tools register —
  this was a shipped-content-completeness bug, not a functional one. Fixed by removing those 4
  entries from `EXCLUDE_FILES`; rebuilt the zip and re-verified (fresh `unzip -l` plus another
  real-QGIS import) that all 5 moved docs are now present and non-trivial after extraction.

Full suite unchanged: 1406 tests, 0 failures (packaging-script fix only, no `src/` behavior
touched).

<a id="v1-8-2"></a>
## [1.8.2] — 2026-09-12 — Docs-only: repo reorganization and documentation polish pass

No code, tool, or behavior changes. Prompted by a request to make the repo read as professional
for three audiences at once: external GitHub contributors, a humanitarian-org (UN/NGO)
due-diligence reviewer, and general internal tidiness — while keeping every existing technical
detail, not stripping it down.

- **5 frozen historical docs moved into `docs/archive/`** — `CARTOGEN_AI_FEATURE_LIST.md`,
  `CARTOGEN_AI_PRD.md`, `DOCUMENTATION.md`, `IMPLEMENTATION_TASK_LIST.md`, `LICENSE_AUDIT.md`
  (`git mv`, content unchanged, full history preserved). Every live reference updated; the moved
  `DOCUMENTATION.md`'s own ~27 internal relative links fixed for its new location.
- **Stale tool counts fixed.** "131 tools" → 165 in `README.md`, `docs/PRODUCT_TIERS.md`, and
  `docs/RELEASE_SMOKE_TEST.md` — left untouched wherever a document was explicitly describing a
  dated historical snapshot rather than making a present-tense claim.
- **`README.md`** gained a table of contents and a regrouped, expanded Documentation table
  (Getting started / Security & compliance / Engineering & process / Product & humanitarian
  standards / Roadmap & archive / Project reference) — surfacing 9 previously-untabled files,
  including the GDPR compliance review and DPIA screening worksheet that had no discoverable
  path from the README before. Also gained a dedicated Contributing section.
- **New `docs/README.md`** index, reusing the same category grouping, for anyone browsing the
  `docs/` folder directly on GitHub; notes the two dev scripts' purpose inline so their presence
  reads as intentional.
- **`docs/archive/README.md`** gained a one-line-per-file index of all 33 archived documents.
- **`SECURITY.md`** gained a table of contents over its 19 sections.
- **`CHANGELOG.md`** — the 4 previously-undated `[1.7.0]`–`[1.8.1]` headers now carry real
  dates, plus this "Recent releases at a glance" quick-index.

Full suite unchanged: 1406 tests, 0 failures (comment/doc-only changes touch no `src/` behavior).

<a id="v1-8-1"></a>
## [1.8.1] — 2026-09-12 — Patch: dashboard OSM-blocked basemap + canvas not following new layers

Direct live user report, not from a planned workstream.

- **Dashboard basemap blocked by OpenStreetMap.** `generate_html_dashboard`/
  `generate_temporal_dashboard` (`agent/tools/export_tools.py`) both called bare `folium.Map()`,
  which defaults to raw, unthrottled, uncached `tile.openstreetmap.org` requests with no custom
  User-Agent — exactly the pattern OpenStreetMap's own tile usage policy blocks for bulk/
  embedded-app use. Switched both to `tiles="cartodbpositron"`, folium's standard permissively-
  licensed alternative built for exactly this "embed a basemap in your own generated page" case.
  Confirmed directly that the generated HTML no longer references `tile.openstreetmap.org` at
  all, for either dashboard builder.
- **Canvas doesn't follow new/changed layers.** New `zoom_to_layers()` (`ui/canvas_highlight.py`)
  wired into `ChatTabWidget._after_successful_response` — moves the canvas to the union extent of
  whatever layer(s) a turn's response mentions, once per turn, alongside the existing highlight-
  flash behavior. A real bug caught live before shipping: the first version also skipped any
  layer whose extent was "empty" (zero width/height) alongside a genuinely null extent — live-
  confirmed against real QGIS 4.2.2 that a single-point layer's extent is legitimate but
  registers as empty (a point has no area), so that check silently dropped every single-point
  layer, one of the most common layer types this plugin creates. Corrected to match the existing
  single-layer `zoom_to_layer` tool's own behavior.

8 new tests. Full suite 1406 tests, 0 failures. Live-verified against real QGIS 4.2.2 with a real
`QgsMapCanvas` (not mocked): a single-point layer moved the canvas off a deliberately stale
extent, two layers produced a real union extent, and a cross-CRS layer produced a correctly-
transformed extent.

<a id="v1-8-0"></a>
## [1.8.0] — 2026-09-12 — Cartographic Intelligence: visualization selection, real QA gate, isochrone bands

Adapts an external "QGIS Cartographic Intelligence Standard for AI Agents" document to this
plugin's own architecture, as an integration/gap-closure pass on real existing infrastructure
(`_classify_values`'s skewness-driven classification, `_compute_severity_index`'s composite-index
engine, `dataset_status.py`'s QA-gate state machine, `sensitivity.py`/`confidence.py`'s
classification tags) rather than a from-scratch build. Plan:
`~/.claude/plans/idempotent-popping-haven.md`.

- **Visualization selection.** New `recommend_visualization_method(layer_name, field?,
  intended_message?)` — inspects a layer/field's real geometry type, field type, cardinality,
  and distribution, and returns a recommended styling tool + rationale + warnings. Advisory
  only: never applies styling itself, matching the existing "state the default, don't stop to
  ask" convention. Flags the single most common real-world misuse directly — a raw-count-shaped
  field on a polygon layer gets an explicit warning about choropleth-coloring counts instead of
  a normalized rate. New `apply_rule_based_style` — a real `QgsRuleBasedRenderer` (previously
  unused in this codebase), for fixed-vocabulary fields (e.g. route/facility status) needing a
  caller-chosen color per value plus a mandatory "Unknown / No data" catch-all class.
- **Real sensitivity in the QA checklist.** `generate_map_product_qa_checklist`'s disclosure
  section used to be a static "no automated classification exists yet" stub even after
  `set_layer_sensitivity`/`get_layer_sensitivity` shipped — it simply never read them. Now reads
  the real tag, reason, and export warning. Two new informational categories:
  `classification_sanity` (flags a single-symbol-rendered layer with a numeric field worth a
  second look) and `export_integrity` (confirms an exported file actually exists on disk with
  real content).
- **A real blocking cartographic QA gate.** `dataset_status.py`'s `CARTOGRAPHY_READY →
  PUBLICATION_READY` transition — previously the only transition with zero automated checks of
  any kind — now has a real, opt-in `map_qa` check: blocks the advance if a mandatory print-layout
  element is missing or the layer is tagged RESTRICTED/SENSITIVE, with the same
  `override=True` + mandatory-note bypass every other check in this state machine already uses.
- **Isochrone / access-band styling.** `calculate_service_area`'s `travel_cost` now accepts a
  list (e.g. `[15, 30, 60]`) as well as a single number — builds one combined,
  `travel_cost_band`-tagged polygon layer per facility instead of requiring N separate calls,
  auto-styled with a graduated renderer in the same call. The pre-existing single-value path is
  completely unchanged.
- **New behavioral rules.** Missing/suppressed/not-assessed values must never land in the same
  class as a real zero; establish purpose/audience/sensitivity before a finished cartographic
  deliverable (a conversational MapBrief, not a rigid pre-flight form); a raw-count choropleth
  must be normalized or have its denominator named explicitly; a RESTRICTED/SENSITIVE layer's
  tag must be surfaced in chat before an export touching it, not left only to the QA gate.

Full suite: 1398 tests, 0 failures. Live-verified against real QGIS 4.2.2 throughout, including
real rendered-pixel checks (a rule-based route-status layer, a multi-band isochrone map with
monotonically growing hull area per band) and a real blocking-gate test (a SENSITIVE-tagged
layer correctly blocked, then correctly advanced via override).

Explicitly out of scope this release (named, not dropped): bivariate choropleth, flow/OD maps, a
small-multiples/change-map compositor, uncertainty-*rendering* (confidence tags exist, drawing
them doesn't yet), a standard-deviation classification mode, a rigid structured MapBrief object,
and a minimum-count/k-anonymity suppression method for `sensitivity_tools.py`.

<a id="v1-7-1"></a>
## [1.7.1] — 2026-09-11 — Patch: portrait print-layout body/footer overlap fixed

- **`BUG-2026-09-11-1` fixed, same day it was found.** `create_print_layout`'s portrait
  orientation had a `body_h` sized for roughly one line of text, but `QgsLayoutItemLabel`
  doesn't clip overflowing content — any `body_text` longer than that silently overflowed
  downward into the standing disclaimer footer, exactly the multi-line "bullets/findings"
  usage the tool's own schema description encourages. Found live against real QGIS 4.2.2 via
  a real `QgsLayoutExporter` PNG export, visually inspected.
- Two changes in `agent/tools/layout_tools.py`: the disclaimer footer is now pinned to a fixed
  distance from the page bottom instead of being derived from `body_y+body_h`, so its position
  no longer depends on how much `body_text` overflows; new `_fit_text_to_box()` (pure Python,
  calibrated from a real live render) truncates `body_text` — by whole words, with an ellipsis
  — to what the box can actually hold before it's ever handed to the label. This is the real
  fix: since the label itself never clips, only bounding the text content guarantees no
  overflow regardless of exactly how generous the mm budget turns out to be.
- 6 new tests. Full suite 1339 tests (up from 1333), 0 failures, 7 skipped. Live-verified
  against real QGIS 4.2.2 with the exact repro that found the bug — the exported PNG now shows
  a cleanly truncated body paragraph and a fully legible, unobstructed disclaimer footer.
- Landscape untouched — already live-confirmed clean (2026-09-05); the same truncation guard
  isn't applied there yet, flagged as an optional defense-in-depth follow-up, not a known
  failure.

  **Correction, 2026-09-11, same day (documentation only, no code change — kept per this
  project's frozen-changelog convention rather than edited in place):** the line above is
  wrong. `_fit_text_to_box()`'s call site sits in the shared code path after the
  portrait/landscape `if`/`else` block closes, not inside the portrait-only branch, so it
  already ran for landscape too, using landscape's own `(col_w=95, body_h=78)` values, from the
  moment this release shipped — there was no gap to revisit. Verified live against real QGIS
  4.2.2 with an extreme 2774-character `body_text`: truncated cleanly with an ellipsis, footer
  fully legible and unobstructed. A regression test
  (`test_landscape_dimensions_also_truncate_an_extreme_body_text`) locks this in going forward.

<a id="v1-7-0"></a>
## [1.7.0] — 2026-09-11 — Security & Logistics: GDPR export, undo/rollback, sandbox Tier 2, network-aware routing

Scoped for a humanitarian org (UN/NGO) deployment/pilot with an Oct 15, 2026 target — data
protection and operational safety first, sandbox architecture second, logistics third. All four
workstreams are grounded in gaps this repo's own docs had already found and left open, not
invented from scratch: `docs/GDPR_COMPLIANCE_REVIEW.docx` (F6–F9),
`docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md` (points 8, 19, 20),
`docs/archive/ROUTE_OPTIMIZATION_STRATEGY.md` (§2 items 2–3). Plan:
`~/.claude/plans/idempotent-popping-haven.md`.

- **GDPR F6–F9 closure.** `agent/memory.py`'s persistent project-memory writes (the sidecar
  `<project>_spatial_memory.sqlite` file and the embedded `QgsProject` custom property — both a
  second, easy-to-miss copy that travels with the project) are now gated behind the same
  opt-in, default-off settings-dialog toggle `chat_persistence.py` already uses for chat
  history; the in-memory cache stays always-on since the agent needs it within a session. New
  "My Data" export (`agent/data_export.py`, `export_stored_data` tool, and a button in the
  Notes/Memory panel) assembles project memory + global memory + chat history into one JSON
  document a user can save — closing F7/F8's "no consolidated view of what the agent knows
  about me" gap. F9 (erasure can't reach previously-distributed file copies) documented in
  `SECURITY.md` as an inherent property of local files, not a code defect.
- **Undo/rollback for a priority subset of MODIFY/DELETE tools.** New
  `agent/tools/_snapshot_registry.py` — an explicit, auditable `{tool_name: (snapshot_fn,
  restore_fn)}` registry, snapshotted before dispatch and consumed by `undo_last_operation` —
  covers `remove_layer`; `field_calculator`/`calculate_area`/`calculate_length`; the three
  `apply_*_style` tools; and `set_dataset_status`/`set_layer_sensitivity`/
  `set_layer_confidence`/`run_query`. A real bug caught live before shipping: the original
  design (hold a Python reference to a removed layer) is wrong —
  `QgsProject.removeMapLayer()` destroys the underlying C++ object immediately; fixed via
  `layer.clone()` taken before removal. `load_project` undo and MODIFY tools outside this
  priority subset are explicitly out of scope for this release, not silently dropped.
- **Sandbox Tier 2: a real allow-listed Processing path.** New
  `run_allowlisted_processing_algorithm(alg_id, params)`
  (`agent/tools/processing_allowlist_tools.py`) validates `alg_id` against a hard-coded,
  code-derived 36-id allow-list (grepped from every `processing.run()` call already trusted
  across this codebase) and calls `processing.run()` directly with a constrained params
  contract — never executes arbitrary code, so it adds no new sandbox-bypass surface.
  `execute_pyqgis_script`'s description now names this as the preferred path for "run one
  Processing algorithm" requests. The full tiered-allow-list rewrite (point 19's larger
  question) remains open; this closes one real, valuable slice of it.
- **Logistics: composite impedance + network-aware multi-stop routing.** New
  `build_composite_impedance_field` (`agent/tools/impedance_tools.py`) blends OSM
  `highway`-class baseline speed, `surface` penalty, an optional 0.0–1.0 `damage_field`
  (passability), and an optional DEM-derived endpoint-slope penalty into one `impedance_cost`
  field — feeds directly into `calculate_service_area`/`travel_time_matrix`'s existing
  `speed_field` parameter, no changes needed on either tool. `optimize_delivery_route` now
  builds a real road-network distance matrix (`native:shortestpathpointtopoint`'s `cost`
  output per ordered pair — `travel_time_matrix` was tried first but its destination-side
  matrix keys turned out unmappable back to stop names, confirmed live) before running its
  existing nearest-neighbor + 2-opt heuristic, so stop *order* is now road-network-aware, not
  just the final drawn route line. True VRP via OR-Tools and turn-cost/turn-penalty support
  remain real, deliberately unbuilt gaps (QGIS's native algorithms expose no turn-cost
  parameter at all).

All four workstreams live-verified against real QGIS 4.2.2. Full suite 1333 tests, 0 failures.
`docs/TOOLS_REFERENCE.md` regenerated (163 tools). See
`docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md` and `docs/MASTER_TASK_REGISTRY.md`
items 37–40 for full per-workstream detail.

## [1.6.0] — QA-gate infrastructure, GDPR remediation, live-verified QGIS 4.2 fixes

- **Repo reconciliation.** This checkout and `cartogen-ai-community` had diverged as two
  private clones of the same remote with mutually unpushed commits since a shared ancestor.
  Reconciled: fast-forward pulled the already-merged `origin/main`, resolved the remaining
  local working-tree conflicts (a duplicate `clear_global_notes()`, a duplicate `class
  ConnectionType` stub, two silently-shadowed duplicate test methods — all found and fixed,
  not just merged over), and reapplied the held "hosted account" feature's Qt6 enum fix
  through the project's canonical `qgis_compat.enum_member()` helper.
- **QA-gate / dataset-status infrastructure**, built from a 27-point QGIS-first production
  standard review (`docs/QGIS_PRODUCTION_ARCHITECTURE_REVIEW_2026-09-04.md`): a real
  `INGESTED → STAGED → VALIDATED → ANALYSIS_READY → CARTOGRAPHY_READY` state machine
  (`agent/dataset_status.py`) that layers/tools now advance through, with automated checks
  wired into the gate rather than left as documentation — geometry QA (duplicate/overlapping
  features, small-polygon threshold), P-code uniqueness/hierarchy validation
  (`agent/pcode_validation.py`, alias-list field matching for real COD-AB naming variance),
  and opt-in schema contracts (`agent/schema_contracts.py` + `agent/contracts/*.json` for
  health facilities and admin2 boundaries) that check field presence, type, and controlled
  vocabularies. A machine-readable provenance sidecar (`agent/provenance.py`,
  `write_provenance_sidecar`) assembles QGIS version, tool-lineage, and QA-gate history into
  a `.provenance.json` written beside the layer's own source file.
- **GDPR compliance remediation.** Closed finding F1 (global memory had no bulk erasure
  path) with `MemoryManager.clear_global_notes()` plus a confirm-gated "Clear Global Memory"
  UI control, and remediated four further HIGH findings (F2–F5) from the same review. The F1
  fix had been made independently on both diverged repo lines; the reconciliation above
  de-duplicated it rather than shipping two competing implementations.
- **Task register wired end to end.** The 791-task/35-section Humanitarian Mapping Task
  Register now drives the chat send path (matching, prompt enrichment, output-contract
  routing) instead of sitting beside it as reference data — see the `[1.4.4]` entry below for
  the register itself; this release is where dispatch actually runs through it.
- **QGIS 4.x/Qt6 enum-compatibility, generalized.** Replaced the ~15 site-by-site hand-rolled
  fixes with a shared runtime resolver (`agent/tools/_qgis_enum_compat.py`'s
  `resolve_qgis_enum`) that tries the QGIS 4.x scoped form first and falls back to the QGIS
  3.x flat form — applied across `styling_tools.py`, `raster_tools.py`, `task_runner.py`,
  `layout_tools.py`, `export_tools.py`, and `humanitarian_tools.py`. A live QGIS 4.2.2 smoke
  test (below) caught one class this pattern hadn't yet reached.
- **Live-verified critical fix: `QgsColorRampShaderItem` import crash.** Found by running a
  real headless PyQGIS session (QGIS 4.2.2's own Python, not the sandboxed no-QGIS suite,
  after the plugin's GUI proved undriveable in this deployment environment) against a
  purpose-built test dataset: `agent/tools/raster_tools.py`'s top-level import of
  `QgsColorRampShaderItem` raises `ImportError` on real QGIS 4.2.2 — the class moved to
  `QgsColorRampShader.ColorRampItem` — silently setting `QGIS_AVAILABLE = False` for the
  whole file and degrading all 11 raster tools (hillshade, slope, aspect, zonal statistics,
  clip, both classification tools, histogram equalization, mosaic, band composite,
  pan-sharpening) in any real live session. Invisible to the sandboxed suite by construction.
  Fixed with the same dual-form resolution pattern; re-verified live afterward, 14/14 smoke
  test categories passing including two real network calls. See `docs/BUG_TRACKER.md`
  BUG-2026-09-05-1.
- **Live-verified GUI: the print-layout disclaimer footer.** `[1.5.0]`'s dark-theme fix and
  BUG-2026-09-02-6's fabrication-safety footer had both shipped `fixed-unverified-pending-
  live-session`. Directly confirmed this cycle via a real chat-driven `create_print_layout`
  call in a live QGIS 4.2.2 session (Google Gemini (Hosted) provider): the standing
  disclaimer footer renders correctly and legibly in landscape orientation, alongside a real
  graduated-severity legend, scale bar, and north arrow. Portrait orientation's tighter fit
  remains unconfirmed.
- **Auth-system diagnostic.** From a live bug report (`authManager().isDisabled()` on a real
  QGIS 4.2 session): `CredentialManager.auth_system_status()`/
  `get_auth_system_diagnostic_message()` now surface the two real, documented root causes (a
  QGIS 3.40.4+ proxy-authcfg regression, or a missing QCA-OpenSSL backend) and their fixes
  directly in the existing plaintext-fallback warning, instead of an unexplained generic
  message.
- **Humanitarian incident coding.** `add_incident_point`/`add_point_layer` gained optional
  ACLED-style (`event_type`/`sub_event_type`) and IMSMA/IMAS-style (`hazard_type`/
  `contamination_status`) controlled-vocabulary fields alongside the existing freeform
  `severity`/`category` — advisory validation only, an unrecognized value returns a warning
  rather than rejecting the point.
- **Road-snapped delivery routes.** `optimize_delivery_route` accepts an optional
  `road_network_layer`; when given, it chains `native:shortestpathpointtopoint` across the
  computed stop order into a real road-snapped route line instead of leaving callers to draw
  a straight line through stops and present it as a route.
- **Sandbox hardening.** Closed 4 live bypasses of the `execute_pyqgis_script` safety sandbox
  found on re-review.
- **Release packaging.** `.bak`/`.orig`/`.rej` backup files no longer ship in the release ZIP;
  the ZIP's top-level folder name is now pinned rather than derived from the build directory
  (a prior build had shipped under a scratch-directory name, causing QGIS to install it
  alongside the real plugin instead of replacing it — see `docs/BUG_TRACKER.md`
  BUG-2026-08-21-6 lineage).

## [1.5.0] — adaptive self-learning + confirmed QGIS 4.2/Qt6 fixes

- **Adaptive self-learning system.** New `agent/learning.py` layers four
  mechanisms on top of the existing `SpatialMemoryManager` global-note store
  (no new storage plumbing): passive preference detection (scoped to
  connection-provider choice for this first pass, requiring 5+ samples and a
  70%+ dominant share before acting), correction learning (a text heuristic
  over the message right after a tool call — "that's wrong", "undo that",
  etc. — stored as a standing rule), usage-pattern counters (tool/provider
  frequency, surfaced to the model as context, never silently changing a UI
  default), and a new **🎓 Learned Preferences & Rules** row in the Tasks &
  Memory tab (dropdown + **🗑 Forget Selected**) so anything inferred is
  visible and removable. `get_formatted_memory_context()` now buckets global
  notes under labeled headings (Learned Preferences / Correction Rules /
  Usage Patterns / User Global Preferences) instead of one flat list. 17 new
  tests in `tests/test_learning.py`; the `agent.py` wiring and UI addition
  are unverified in a live QGIS session (same structural limitation as every
  other UI/agent-lifecycle change — see `docs/BUG_TRACKER.md` BUG-2026-09-02-5).
- **QGIS 4.2/Qt6 enum-scoping fixes**, discovered via three rounds of live
  crash reports during real QGIS 4.2 testing and shipped under the unchanged
  `1.4.4` version number without a release cut — recorded here retroactively.
  Fixed flat-vs-scoped enum access across `Qt`, `QScrollArea`,
  `QDialogButtonBox`, `QLineEdit`, and `QPalette` (dock panel open,
  scroll-area frames, dialog buttons, password fields, live theme palette
  extraction) — see `docs/BUG_TRACKER.md` BUG-2026-09-02-1 through -3 for the
  full per-symbol breakdown and verification status.
- **Dark-theme chat rendering fix.** `chat_formatting.py`'s `render_markdown()`
  was hardcoded to fixed light-theme colors for code blocks, inline code,
  tables, blockquotes, and `<hr>`, disconnected from the already
  theme-aware bubble colors — confirmed via a live screenshot showing
  near-invisible white-on-white table text in QGIS dark theme. Colors now
  thread through from the same theme-derived dict the chat bubbles already
  use. Two new system-prompt rules (40, 41) address related live feedback:
  default to creating a real map layer for mappable results instead of only
  describing them in chat, and never silently guess a year/date a tool
  parameter left unspecified. See BUG-2026-09-02-4.

## [1.4.4] — sector-guided mapping experience

### Humanitarian Mapping Task Register, wired end to end

The register (791 tasks across 35 sections) now drives the chat send path
instead of sitting beside it.

- **Every task declares what it takes in and what it puts out.** New
  `agent/file_io.py` models the media kinds the plugin can actually ingest --
  picture, PDF, TXT, Word, spreadsheet, vector, raster, QGIS project -- each
  with a real registered tool behind it, and the artifact each output contract
  leaves on disk (`.pdf`/`.png` for a layout, `.html` for a dashboard, `.csv`
  for an analysis, `.gpkg` for an export). Both fields are derived for all 791
  tasks by `tools/derive_task_io.py`; `tests/test_file_io.py` re-runs the
  derivation and fails if the committed register has drifted from it.
- **Attachments join the task.** A file attached in chat is classified, routed
  to the tool that can read it (a 3W spreadsheet to `load_3w_data`, a damage
  photo to `extract_features_from_imagery`, a sitrep to `extract_pdf_tables`),
  and carried into the next message rather than analysed as a side errand.
- **The prompt is shown before it is sent.** A new preview panel (on by
  default, Settings ▸ *Show the prompt and reasoning before sending*) displays
  the literal text that will be sent -- the user turn, plus the addendum added
  to the system prompt -- together with the reasoning: which task matched and
  how confidently, what will be delivered, which values were assumed, and what
  each attached file will be read as. No extra API call; it renders text that
  has already been composed locally.
- **Only genuinely unanswerable gaps interrupt.** Slots QGIS can answer (area
  of interest, from the open project) are answered; slots with a safe default
  are filled and stated in the preview; only hazard type, facility type and
  sector -- where a guess produces confidently wrong humanitarian output --
  stop and ask. That is ~10% of tasks rather than ~89%.
- **The answer is checked against the contract.** New `agent/output_router.py`
  compares the tools that actually ran against what the task promised. A
  dashboard task that ended in prose gets exactly one follow-up turn naming
  the missing renderer; the reason is written into the chat, and if it is still
  not produced the chat says so rather than describing an artifact that does
  not exist.
- Fixed five tasks that asked "which facility or service type?" about a
  statistical distribution (*Map population distribution*, *Map age and sex
  distribution*, and three others) because `distribution` also names a
  distribution point. Real distribution-point tasks keep the slot.
- **The click-through itself is now verified, not just the logic behind it.**
  New `tests/test_chat_widget_live.py` boots a real `QgsApplication`, builds
  the real dock and chat widgets, and drives them with `QTest.mouseClick` on
  the actual buttons -- the requirement panel, the prompt preview, and the
  output-contract follow-up, previously proven correct only at the level of
  pure-logic unit tests and static source inspection. It caught a real bug
  doing it: `_dispatch_message` had a stale `analysis is None` fallback that
  silently re-applied the register's enrichment -- and its output contract --
  after clicking "Send my wording only", the escape hatch for when the
  matched task is simply wrong. Fixed; the button now dispatches the user's
  own wording with no contract attached, as intended.

- Added sector-aware prompt guidance for humanitarian aid, engineering, urban planning, logistics, agriculture, environment, public health, disaster risk, utilities, transport, public safety, research, real estate, and defense/intelligence profiles.
- Priority rollout documented: humanitarian aid, engineering, urban planning, then logistics.
- Verified against the Community and private prompt-refiner suites.


## [1.4.3] — UI terminology and navigation polish

- Standardized the main tabs as **Chat**, **Tasks & Notes**, and **Help & Guide** in both plugin editions.
- Normalized commercial provider labels to Hosted/Local terminology.
- Clarified Settings connection naming and project-notes labels.
- Automated UI regression suites remain green: 691 private tests and 620 Community tests.


All notable changes to Cartogen AI are documented here, newest first. Format
loosely follows [Keep a Changelog](https://keepachangelog.com/).

> **Repo note:** this file's history up through v1.3.0 was carried over verbatim
> from the old `qgis_ai_assistant` repo as part of a from-scratch copy/restructure
> into this new `cartogen-ai` repo — it is **not** a git history migration. Full
> commit history back to v0.2.0 remains available in the old repo
> (`C:\qgis_ai_assistant`) if ever needed.

## [1.4.2] — 2026-08-22

- **`ui/dock_widget.py` class split**, per `docs/DOCK_WIDGET_SPLIT_PLAN_2026-08-21.md`. The
  1,355-line `CartogenAiDockWidget` is now the outer dock (signals, header, tab wiring) with
  the Chat, Tasks & Memory, and Help tabs each extracted into their own `QWidget` class
  (`ChatTabWidget`, `TasksTabWidget`, `HelpTabWidget`), plus two small shared-code extractions
  (`dock_constants.py`, `theme.py`) needed to avoid a circular import. Code moved verbatim —
  no logic changes. Verified by constructing the dock offscreen against a real QGIS Python
  environment (`python-qgis-ltr.bat`, `QT_QPA_PLATFORM=offscreen`): all modules import
  cleanly, all 3 tabs are present, and every cross-tab signal connection fires correctly.
  **Not yet verified in a real interactive QGIS session** — run
  `docs/RELEASE_SMOKE_TEST.md` before relying on this in production.
- **Cartogen Cloud Connect Gateway wired in as a selectable provider** (not yet functional —
  no gateway is deployed anywhere). `CartogenClient` is now exported from `agent/providers`,
  registered in `agent.py`'s provider selection, and added to `ui/settings_dialog.py`'s
  provider dropdown (deliberately placed last, not default, until a real gateway exists).
  `providers/cartogen.py` gained a `list_models()` function for the Settings dialog's model
  picker. See `docs/PRO_TIER_BUILD_PLAN_2026-08-21.md` for what's still needed (gateway
  deployment, billing lifecycle, key-retrieval auth) before this tier has real value.
- **Fixed:** `tests/test_export_tools.py`'s `TestGenerateHtmlDashboardConnectivityNote` now
  skips when `folium` is absent instead of failing, matching every other optional-dependency
  guard in the suite.
- Added placeholder `README.md`s to the empty `cartogen-ai-pro/`/`cartogen-ai-enterprise/`
  sibling directories so they no longer read as "the private repo exists."

## [1.4.1] — 2026-08-21

Follow-up fixes after the `[1.4.0]` consolidation, from direct feedback that two problems slipped
through:

- **Living docs still named/linked like leftovers.** `QGIS_AI_Agent_Feature_List.md` and
  `QGIS_AI_Agent_PRD.md` renamed to `CARTOGEN_AI_FEATURE_LIST.md`/`CARTOGEN_AI_PRD.md` and fully
  rebranded. Unlike `CHANGELOG.md`'s past entries, these are living reference docs, not
  historical logs — renaming/translating them isn't a rewrite-history concern.
- **44 broken links.** Every `file:///c:/qgis_ai_assistant/...` absolute link (hardcoded to the
  old machine's path) converted to a relative link.
- Updated every live reference to the renamed files: `agent/scheduler.py`,
  `agent/tools/monitoring_tools.py`, `CLAUDE.md`, `CONTRIBUTING.md`, `plugin_upload.py`'s
  `EXCLUDE_FILES`, `docs/PRODUCT_TIERS.md`, `docs/HUMANITARIAN_GIS_FEATURE_REVIEW.md`,
  `docs/SAM_IMAGERY_EXTRACTION_SPEC.md`.
- Left the genuinely dated/historical docs untouched (this file's own past entries,
  `docs/STATUS_REVIEW_2026-08-20.md`, `docs/SECURITY_AND_COMPETITIVE_REVIEW_2026-08.md`) — they
  describe real past states, not leftover branding, per this project's frozen-doc convention.

**Added [docs/OPEN_CORE_REPO_STRATEGY.md](docs/OPEN_CORE_REPO_STRATEGY.md):** this repo stays the
single public Community codebase. Professional and Enterprise are decided (not yet built) to live
in a separate private repo that one-way-syncs from this one via GitHub Actions, distributed from
the project website with license-key gating. This resolves the licensing tension
`docs/TIER_RESTRUCTURE_PROPOSAL_2026-08-20.md` flagged but didn't settle — Community stays
genuinely GPL v2/open in this repo; only the unbuilt Pro/Enterprise-only code would be
proprietary, in the other repo. Added `.github/workflows/sync-to-private.yml` as an inactive
scaffold (needs a real target repo before it can run).

## [1.4.0] — 2026-08-21

**Consolidated the dual-tree architecture into this single repo.** Previously,
`C:\qgis_ai_assistant` maintained two parallel plugin trees — a root source tree
(`CartogenAiCore`/`cartogen_ai_core`, renamed in `[1.3.0]` below) and a separately
distributed `Cartogen AI/cartogen_ai/` copy (`CartogenAi`/`cartogen_ai`) kept in
sync by `build_cartogen_ai.py`, so two QGIS plugin listings could exist side by
side. This repo (`C:\cartogen-ai`) is the single, consolidated result of copying
the root tree over and dropping the now-unnecessary `_core` suffix.

- Renamed: `CartogenAiCore` → `CartogenAi`, `cartogen_ai_core` → `cartogen_ai`,
  `CartogenAiCoreDockWidget`/`CartogenAiCoreSettingsDialog` → `CartogenAiDockWidget`/
  `CartogenAiSettingsDialog`, `cartogen_ai_core.py` → `cartogen_ai.py`
- **Another breaking change**, same caveat as `[1.3.0]`: the QSettings key prefix
  moved again, `cartogen_ai_core/...` → `cartogen_ai/...`
- `build_cartogen_ai.py` retired — no second tree left to sync into
- `plugin_upload.py` simplified for single-tree packaging (`PLUGIN_NAME = "cartogen_ai"`)
- Added Claude Code / GitHub scaffolding: `CLAUDE.md`, `.github/workflows/tests.yml`,
  issue templates, PR template
- The 3 planned editions (Community/Pro/Enterprise — see
  [docs/PRODUCT_TIERS.md](docs/PRODUCT_TIERS.md)) are reflected in documentation
  only; nothing in this codebase is tier-gated yet, per the project's existing
  honest-status convention (see `CONTRIBUTING.md`)
- `service/data/pgdata/` (a live Postgres data directory that had been committed
  to git in the old repo) was **not** carried over — it's runtime state, not
  source, and shouldn't have been tracked in the first place
- 691 tests, same known baseline, verified in this new tree post-copy

