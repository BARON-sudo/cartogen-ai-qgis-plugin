# Walkthrough: a health-facility situation report for Yemen

An end-to-end humanitarian example with real, public data. Every picture here came from the plugin's own tools running headless in QGIS 4.2.3 on these files: governorate boundaries from [geoBoundaries](https://www.geoboundaries.org) (gbOpen, ODbL) and OpenStreetMap health facilities from HDX (HOT export, ODbL). Where a step is described as a request, it is the wording you would type; the pictures were made by calling the tools directly, not by asking a language model, so the exact tool choice a model makes for your wording can differ (check the tool lines in the chat).

**Goal:** where are mapped health facilities concentrated and where is coverage thin, as a one-page product for an access-planning meeting.

## 1. Get the base data
> "Download the admin 1 boundaries for Yemen and the health facilities from HDX."

Tools: `fetch_geoboundaries` (or `fetch_hdx_admin_boundaries`, which also gives P-codes), `search_hdx_datasets`, then one HDX file loaded with its licence kept. Large downloads wait for your Apply (Settings > Ask before downloads larger than). Result: 22 governorates and 4,199 facility points.

<p align="center"><img src="images/layer-context-picker.png" alt="The two layers in the project, as the layer picker shows them" width="420"></p>

## 2. Count facilities per governorate
> "Count the health facilities in each governorate."

The assistant runs the QGIS Processing algorithm `native:countpointsinpolygon` (found with `find_processing_algorithm`) and writes a `facilities` field. Sana'a holds 1,078 of them; the smallest governorates hold 6.

## 3. Draw it in the humanitarian style
> "Colour the governorates by the number of facilities in the humanitarian style."

Tool: `apply_humanitarian_look` with look `measure` and field `facilities`: five blue classes (6 to under 88, up to 1,078), units without a value left visible, legend refreshed.

## 4. Make the situation report
> "Make an A4 situation report of health facilities per governorate with the top three as key figures and the sources."

Tool: `create_print_layout` with template `sitrep`, `key_figures_from` the facilities field (top 3), and `sources`. The key figures are read from the layer, so they cannot be mistyped, and the handling note warns against publishing exact locations of people or sensitive sites.

<p align="center"><img src="images/layout-sitrep-yemen-health.png" alt="The finished situation report layout" width="680"></p>

## 5. Other products from the same data
An epidemic-style bulletin with a method-and-limits box (`template="epi_bulletin"`), an A3 poster, and an interactive web map for people who will not open QGIS:

<p align="center"><img src="images/layout-epi-bulletin-yemen.png" alt="The bulletin layout" width="420"> <img src="images/dashboard-yemen-health.png" alt="The HTML dashboard" width="420"></p>

## 6. Check before it leaves your hands
- Counts come from OpenStreetMap: a low count can mean thin mapping, not thin services. Say so in the text.
- The footer carries the sources and the "AI-generated -- verify" line; `generate_map_product_qa_checklist` lists what to confirm before release.
- Nothing here is tagged sensitive. If a layer holds beneficiary or incident points, tag it RESTRICTED or SENSITIVE and set Cloud data protection to Block first ([SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md)); `obfuscate_sensitive_points` can snap points to an admin centroid or jitter them for sharing.

## Next
Other humanitarian workflows, tool by tool: [HUMANITARIAN_TOOLS_CATALOGUE.md](HUMANITARIAN_TOOLS_CATALOGUE.md) (crisis mapping, assessments, logistics and access, JIAF-style severity, allocation, anticipatory action and monitoring) and the task register in [HUMANITARIAN_MAPPING_TASK_REFERENCE.md](HUMANITARIAN_MAPPING_TASK_REFERENCE.md).
