# Outputs: layouts, reports, dashboards and exports

Everything below is made by tools the assistant calls from a plain request. The images on this page were rendered headless in QGIS 4.2.3 by calling the plugin's own tools on public data (geoBoundaries governorate boundaries and OpenStreetMap health facilities for Yemen via HDX, both ODbL); no language model was involved in the render.

## Print layouts (`create_print_layout`)
Ask for a printable map ("make an A3 portrait map of the health facility counts with a legend and sources"). The layout gets a title bar, the map with a coordinate graticule, a legend limited to layers that meet the map, a scale bar, a north arrow, a scale/CRS/date line and a footer with the sources and a boundary disclaimer. Options: page size A4, A3, A2 or A1; orientation; export `preset` draft (96 dpi), web (150) or print (300) or an explicit dpi; PDF, PNG or JPG; an optional inset locator map; a saved [map profile](MAP_PROFILES.md) for your team's repeated choices. Exports that would draw a layer tagged sensitive wait for your confirmation. `export_layout` and `export_layout_atlas` re-export or print one page per feature.

<p align="center"><img src="images/layout-standard-a3-yemen.png" alt="A standard A3 portrait layout: title, graticule map, legend, scale bar, north arrow, sources footer" width="420"></p>

### Templates
| Template | Use it for |
|---|---|
| `standard` | A map with legend, scale bar and footer. |
| `sitrep` | A one-page situation report: summary text, up to 8 key figures, sources and a handling note. |
| `epi_bulletin` | An epidemic bulletin: summary, cases and rates, sources, and a method-and-limits box (crude rates, small numbers not shown, a cluster is not a finding about cause). Refuses place names the project data does not hold. |
| `field_report` | Agronomic field readings with a how-to-read guide (built for index layers such as NDVI). |
| `change_report` | Before and after change, with a screening note. |
| `access_map` | The result of a service-area or facility-access analysis: fits the map to the reach layer and explains how to read it. |
| `engineering_sheet` | An engineering drawing sheet with a title block; a missing datum prints as "not stated". |

Key figures can be typed from tool results or taken straight from a layer with `key_figures_from` (for example the top 3 governorates by a field), so the numbers cannot be mistyped.

<p align="center"><img src="images/layout-sitrep-yemen-health.png" alt="A situation report layout for health facilities per governorate in Yemen" width="640"></p>
<p align="center"><img src="images/layout-epi-bulletin-yemen.png" alt="An epidemic bulletin layout with its method and limits box" width="640"></p>

## Humanitarian map looks (`apply_humanitarian_look`)
Draws a result field in a standard humanitarian style: severity, people in need, exposure, allocation, presence gap, rank, JIAF severity and review looks, IPC phase, INFORM risk, UNOSAT damage class, or a generic `measure` (five blue classes). Units with no value stay visible as "not assessed" where the look needs it. The layouts above use `measure` on a facility count per governorate. Standards followed are in [HUMANITARIAN_CARTOGRAPHY_STANDARDS.md](HUMANITARIAN_CARTOGRAPHY_STANDARDS.md).

## Interactive HTML dashboards
`generate_html_dashboard` writes one self-contained web map with a popup per feature, a colour ramp from a numeric field and a layer switcher; `generate_temporal_dashboard` adds a time slider; `generate_situation_dashboard` builds a hazard dashboard from NASA FIRMS, NASA EONET and GDACS with per-layer freshness badges. A dashboard needs internet when it is opened (basemap tiles and libraries); offline it may open blank. See [DASHBOARD.md](DASHBOARD.md).

<p align="center"><img src="images/dashboard-yemen-health.png" alt="An HTML dashboard of health facilities per governorate, coloured by count, over a humanitarian basemap" width="640"></p>

## Reports and charts
`generate_report`, `generate_spatial_report` and `generate_chart` write documents and charts from tool results; `generate_map_product_qa_checklist` checks a map product before release. Data exports: GeoPackage, CSV, Excel, CAD, OGC SLD style files; `write_provenance_sidecar` records where each product's data came from.

## What a product carries
Maps made from sensitive layers say so; AI-generated products carry the footer "AI-generated -- verify before operational, humanitarian, or safety use."; a sitrep's handling note warns against publishing exact locations of people or sensitive sites. The disclaimer wording is a setting ([SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md)).
