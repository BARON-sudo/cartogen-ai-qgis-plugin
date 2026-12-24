# Worked examples

Real requests typed into Cartogen AI 1.20, what the plugin did, and what came out. Nothing on this page is a mock-up: each picture is either the
real plugin panel, a map drawn by QGIS from the layers the plugin made, or a screenshot of desktop QGIS on Windows. The caption says which.

**How these were made.** `tools/docs_examples.py` opens the real Cartogen AI dock in QGIS 4.2.2 (the official docker image, offscreen Qt), builds
the real agent, types the request into the input box and presses Send. The model is a small local one, **Qwen 2.5 7B on Ollama**, running on
a GitHub Actions CPU runner, with no API key. The script changes one thing in the plugin: the 3-minute wait for an Ollama answer is raised to
60 minutes, because that runner reads a request at about 13 words a second. The workflow `.github/workflows/docs-examples.yml` runs it; the
tool calls below are copied from the transcript it writes.

**What to expect from your own runs.** A larger model (Gemini, a model on OpenRouter) chooses tools and words its replies better than this
small one, and much faster. The tools, the data sources, the layers and the checks are the same whichever model you use. Every reply shows
the tool calls it made (the "1 tool call ... Details" line), so you can always check what really ran.

---

## 1. Admin boundaries with P-codes

> Load the governorate (admin 1) boundaries of Jordan with their P-codes.

| What the plugin did | |
|---|---|
| Tool call | `fetch_hdx_admin_boundaries(iso3="JOR", admin_level="ADM1")` |
| Source | OCHA's Common Operational Dataset on HDX, "Jordan - Subnational Administrative Boundaries" (OCHA FISS), data last changed 2026-12-18, licence CC BY-IGO |
| Result | Layer `JOR_ADM1_boundary_hdx`: 12 governorates, P-codes in `adm1_pcode` (JOR01 to JOR12), labelled by name |
| Checks the tool ran | feature count (12) and geometry validity (12 of 12 valid) |
| Time | about 6 minutes on the CPU runner, almost all of it the model reading the request |

<p align="center">
  <img src="images/example-jordan-admin1-chat.png" alt="The Cartogen AI panel after the request: the typed request, one tool call (Fetch hdx admin boundaries), and the reply naming the layer, 12 features, the HDX source and the CC BY-IGO licence" width="380">
  <img src="images/example-jordan-admin1-map.png" alt="Jordan's 12 governorates drawn by QGIS with their names" width="440"><br>
  <sub>Left: the real panel (QGIS 4.2.2, offscreen). Right: the layer the tool added, drawn by QGIS with the plugin's own style and labels (rendered output, not a screenshot).</sub>
</p>

The licence and source go into the layer's metadata, so a layout or report made later can name them.

## 2. Current disaster alerts

> What GDACS disaster alerts are there right now, worldwide? Put them on the map.

| What the plugin did | |
|---|---|
| Tool call | `fetch_gdacs_disaster_alerts()` with no area, so worldwide, and the tool's defaults (Orange and Red alerts only) |
| Source | GDACS, the UN-coordinated Global Disaster Alert and Coordination System, read on 24 December 2026 |
| Result | Layer `GDACS Disaster Alerts`: 76 alerts (droughts, floods, tropical cyclones, earthquakes), coloured by alert level, each with its event id, type, countries and dates |
| Time | about 20 minutes on the CPU runner |

<p align="center">
  <img src="images/example-gdacs-alerts-map.png" alt="76 GDACS alerts on a world map, orange and red points" width="640"><br>
  <sub>The layer the tool made, drawn by QGIS in the plugin's alert colours (Orange, Red). The grey country outlines are Natural Earth data that ships with QGIS, added for context by the script; they are not part of the plugin's output.</sub>
</p>

<p align="center"><img src="images/example-gdacs-alerts-chat.png" alt="The end of the reply: a list of drought, cyclone, earthquake and flood alerts" width="380"><br>
<sub>The end of the reply in the real panel. "Right now" here means what GDACS still lists: some alerts are from earlier weeks, and the dates are on each point. GDACS's own terms say its automated alerts need confirming before anyone acts on them; the tool passes that on when asked.</sub></p>

## 3. When the model gets it wrong, and how you see it

A small model makes mistakes a larger one usually does not. These two runs are kept here because the panel shows what really ran, so the
mistakes can be caught.

**Wrong area.**

> Show earthquakes of magnitude 4.5 or more from the last 30 days in Turkey and Syria.

The model called `fetch_usgs_earthquakes(days=30, bbox=[-67.448, 30.02, 46.404, 42.833])`. That box starts in the Atlantic, so the layer holds
13 real USGS earthquakes from the Azores to eastern Turkey, and the reply listed quakes in Spain, Portugal, Italy and Greece under "Turkey and
Syria". It also offered to put them on the map, though the tool already had. The bounding box is in the tool call's Details, and the layer on the
map shows the problem at once:

<p align="center"><img src="images/example-earthquakes-wrong-area-map.png" alt="Earthquake points from the Azores to eastern Turkey, showing the bounding box was far too wide" width="560"><br>
<sub>The layer the tool made from the model's bounding box, drawn by QGIS (country outlines: Natural Earth, added by the script). The magnitudes, times and links on each point are USGS's own.</sub></p>

**An answer with no tool behind it.** In a three-turn Yemen run (boundaries, then health facilities counted per governorate), the boundaries
loaded correctly (22 governorates from OCHA's dataset on HDX). The OpenStreetMap download then failed because the public Overpass server
answered with an error, and the plugin said so plainly. In the third turn the person said "Yes, load that HDX file and count the facilities in
each governorate". The model called no tool at all, and its reply said a facilities layer had been loaded and listed counts for 21
"governorates", with names that are not Yemeni governorates, two of them Saudi regions. The panel showed no tool line for that reply, and no new layer appeared. Nothing in the
plugin flagged that reply; it is recorded as **BUG-2026-12-24-2** in [BUG_TRACKER.md](BUG_TRACKER.md). With a stronger model the same request
runs `load_hdx_resource` and a count by polygon, as in the [Yemen walkthrough](HUMANITARIAN_WALKTHROUGH.md).

The rule for any model: a figure in a reply counts only if a tool line above it produced it. Open **Details** to see the arguments and the
result.


## On Windows desktop QGIS

These are real screenshots of QGIS 4.2.3 on Windows, taken on 22 December 2026 during a test run of release candidate 23, in which a test
agent typed crisis requests into the plugin. They are cropped to the map and the layer list; the test tool's own panel, which covered the right
side of the screen, is cut off.

<p align="center">
  <img src="images/windows-rc23-yemen-health-rainfall.png" alt="Desktop QGIS on Windows: Yemen governorates, OpenStreetMap health facilities as points, and rainfall classes in the layer list" width="640"><br>
  <sub>Yemen: governorate boundaries from HDX, the OpenStreetMap health facilities (HOT export on HDX) and a rainfall layer by governorate, each with the class breaks the plugin chose.</sub>
</p>

<p align="center">
  <img src="images/windows-rc23-lebanon-food-insecurity.png" alt="Desktop QGIS on Windows: Lebanon's governorates coloured by food insecurity, with class breaks in the layer list" width="640"><br>
  <sub>Lebanon: governorates coloured by a food-insecurity figure per governorate, in classes the plugin chose, with a second layer of health facilities per governorate below it in the layer list.</sub>
</p>

## Print layouts and dashboards

The layouts in [OUTPUTS_AND_LAYOUTS.md](OUTPUTS_AND_LAYOUTS.md) and the
[Yemen walkthrough](HUMANITARIAN_WALKTHROUGH.md) (a situation report, an epidemic bulletin, an A3 poster and an HTML dashboard) were made by
calling the plugin's layout tools directly on public data, not through a model.

A layout requested through the chat in these runs ("Make an A4 print layout of the Jordan governorates with a title, legend, scale bar and
the data source, and export it as a PNG") was built and exported by `create_print_layout`, with title, graticule, scale bar, north arrow and
sources footer, but its map frame and legend came out empty. The cause is a bug in 1.20, not in the layout tool: the downloaded boundary file is
deleted while the layer still reads from it, which shows on Linux. It is recorded as **BUG-2026-12-24-1** in [BUG_TRACKER.md](BUG_TRACKER.md),
so that layout is not shown here.

## Run them yourself

```bash
# In QGIS's own Python (QT_QPA_PLATFORM=offscreen), with an Ollama server you can reach:
python3 tools/docs_examples.py --out /tmp/docs_examples --ollama http://localhost:11434 --model qwen2.5:7b --only E1
```

Each example writes `chat.png` (the panel), `map.png` (the layers drawn by QGIS), `transcript.json` (the request, every tool call with its
arguments and result, the reply, and anything the script answered for the person) and any file a tool exported. On GitHub, run the
**docs-examples** workflow from the Actions tab.
