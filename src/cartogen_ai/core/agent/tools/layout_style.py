"""Typography, panels and a legend that matches the map, for create_print_layout (visualization gap analysis, 2026-10-01).

What the layout looked like before (read from create_print_layout, not assumed): every label used QGIS's default font; no
panel had a frame or background; the legend was left in AUTO-UPDATE mode, which lists every layer in the project -- including
the hidden helper layers this plugin now creates (plain reached roads, intersections, scratch outputs) and the basemap --
so a legend could name layers that are not drawn on the map; there was no preparation date and no classification line.

What this applies, per item id (TITLE, LEGEND, SCALEBAR, MAP_INFO, BODY_TEXT, FOOTER, MAP_MAIN, INSET_MAP):
- a typographic scale (masthead title, panel text, small footer) and one palette;
- thin frames and a light background on the panels, a frame on the map;
- a legend with an explicit model: ONLY the layers that are visible on the map, basemap excluded, filtered to what the map
  extent actually shows;
- the preparation date in the info row, and a classification prefix on the footer when any visible layer is tagged
  RESTRICTED or SENSITIVE.
Positions and sizes are NOT touched, with one exception: the FOOTER grows (into the bottom margin first, then upward into free
space) when the sources and disclaimer lines need more room (PLAN-011 phase C). The rest of the geometry carries a documented
history of overlap bugs (BUG-2026-09-11-1) that was live-verified, so this module otherwise only changes how items look. Every item is styled independently and best-effort: a failure
is reported as a warning and the layout is still produced.
"""
import contextlib
import datetime
import os
import re

from ...disclaimer_text import LAYOUT_DISCLAIMER
from ...logger import log_event
from .routing_style import ACCESS_STYLES

try:
    from qgis.core import (
        Qgis, QgsLayoutItemPicture, QgsLayoutMeasurement, QgsLayoutPoint, QgsLayoutSize, QgsProject, QgsTextFormat, QgsUnitTypes,
    )
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QColor, QFont
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

# One palette: the masthead is dark slate with light text; panels are near-white with a thin slate frame.
PALETTE = {
    "masthead_bg": "#1f2d3a", "masthead_fg": "#ffffff", "text": "#1f2d3a", "muted": "#5b6b78",
    "panel_bg": "#f7f8f9", "frame": "#8c99a4",
}
# Sizes in points.
TYPE_SCALE = {"title": 20.0, "panel": 9.0, "info": 8.0, "legend_title": 10.0, "legend_item": 8.0, "footer": 7.0}
FRAME_MM = {"panel": 0.3, "map": 0.5}

_SENSITIVITY_RANK = {"PUBLIC": 0, "INTERNAL": 1, "RESTRICTED": 2, "SENSITIVE": 3}
_PROTECTED = ("RESTRICTED", "SENSITIVE")


# ---------------------------------------------------------------- pure --

def legend_layer_ids(entries):
    """Ids, in tree order, of the layers that belong in the legend. Pure.

    entries: iterable of dicts {id, name, visible, provider}. Excluded: layers not visible on the map, basemaps (a web
    tile service is context, not a thematic layer) and the plugin's own analysis helpers (names containing '_lines_')."""
    keep = []
    for e in entries:
        if not e.get("visible"):
            continue
        if str(e.get("provider") or "").lower() in ("wms", "xyz", "arcgismapserver", "vectortile"):
            continue
        if "_lines_" in str(e.get("name") or ""):
            continue
        keep.append(e["id"])
    return keep


def drop_layers_under_looks(ids, entries):
    """`ids` without the layers that a visible look layer was made from. Pure.

    rc9 Windows run, row C25 (2026-11-29): an epidemic bulletin listed the base layer `smoke_districts_cases` in its legend next to the rate layer made from it, and its own symbol showed through
    the hatch that marks suppressed districts. entries: {id, name, visible, look (the layer carries a cartogen_look), sources (names from its lineage)}. Only a VISIBLE look layer hides its sources,
    and a layer that is itself a look layer is never dropped."""
    hidden = set()
    for e in entries:
        if e.get("visible") and e.get("look"):
            hidden.update(str(n) for n in (e.get("sources") or []))
    names = {e["id"]: e.get("name") for e in entries}
    looks = {e["id"] for e in entries if e.get("look")}
    return [i for i in ids if i in looks or names.get(i) not in hidden]


# --- access-map template: how the layers a service-area / access analysis leaves behind are ordered and explained.
ACCESS_PARTS = (            # (name fragment, rank, plain-language reading-guide line)
    ("_reachable_area", 0, "Shaded area: the reachable area within the chosen travel cost."),
    # calculate_service_area's own reach polygon (`<origin>_service_area_<n>`); rc11 smoke S8 (#129): with only that polygon
    # visible the guide never explained the shaded area. Same sentence, so it is listed once when both are present.
    ("_service_area_", 0, "Shaded area: the reachable area within the chosen travel cost."),
    ("_reachable_by_", 1, "Admin areas: the area reached by the facilities."),
    # Built from routing_style.ACCESS_STYLES so the guide cannot drift from the map again: it said "green" after the
    # styling moved to blue (audit F29, #165).
    ("_access_", 2, "Points: facilities " + ACCESS_STYLES["within"]["label"] + " (" + ACCESS_STYLES["within"]["colour_name"]
     + ") and " + ACCESS_STYLES["beyond"]["label"] + " (" + ACCESS_STYLES["beyond"]["colour_name"] + ")."),
    ("_roads_by_cost_", 3, "Road colour: travel cost from the origin, near (dark) to far (warm)."),
)


SITREP_MAX_FIGURES = 8
SITREP_HANDLING = ("Figures are estimates from the sources listed, not verified counts. Results are shown at area level; do not publish "
                   "exact locations of people or sensitive sites from this map.")

# R3-6: the two report templates reuse the sitrep text panel (the same fitting rules and the same figure check) with their own headings and their own standing note. A report kind is {template: (summary heading,
# figures heading, guide text, note heading, standing note)}; 'sitrep' keeps the words it always had.
FIELD_REPORT_NOTE = ("Index values describe what the satellite saw on the dates stated. They are not a yield forecast, a seed, fertiliser or chemical rate, or an agronomic recommendation: check them in the field.")
CHANGE_REPORT_NOTE = ("Change classes come from two dates of imagery or two land-cover maps. This is a screening of where change may have happened, not a survey: map accuracy and cloud affect it, so check the places that matter on the ground.")
FIELD_REPORT_GUIDE = "Colours show the index classes in the legend, by the value ranges and units given there. Zones, where shown, are labelled with their mean index value."
CHANGE_REPORT_GUIDE = "Orange marks loss, grey marks stable and purple marks gain between the two dates; the legend names every class."
# 2026-11-20 live run, row C20: the page said orange, grey and purple while the map showed the plain grey WorldCover raster, because the change colours had not been applied. The sentence about colours is only
# printed when a visible layer carries the change look (layer property cartogen_look = change_classes, set by apply_land_cover_look).
CHANGE_REPORT_GUIDE_UNCOLOURED = "The legend names every class on the map. The change colours (orange loss, grey stable, purple gain) have not been applied to this map."


def change_report_guide(visible_looks):
    """The reading guide of a change report: the colour sentence when one of the visible layers has the change look, else a sentence that says the colours are not applied. Pure.
    `visible_looks` is the cartogen_look value of each visible layer ('' for none)."""
    return CHANGE_REPORT_GUIDE if "change_classes" in {str(v or "") for v in visible_looks} else CHANGE_REPORT_GUIDE_UNCOLOURED
# R2-5: the epidemic bulletin. Same panel; the standing note is the METHOD box, so a rate on a bulletin never goes out without its limits. Words, not numbers: the figures are the caller's, copied from tool results.
# Kept short on purpose: the live job (2026-11-11, PR 632) showed the first, longer wording left no room in the label box, so the budget dropped the reading guide. Both texts now fit with a summary, a few figures and sources.
EPI_BULLETIN_NOTE = ("Rates are crude (not age or sex adjusted) and describe areas, not individuals. Areas with fewer than 5 cases are not shown. A cluster is not a finding about cause. "
                     "Cases are those reported by the date stated.")
EPI_BULLETIN_GUIDE = "Shades of blue show the rate in the legend; hatched areas are suppressed small numbers; a black and white outline marks a statistical cluster."
REPORT_KINDS = {
    "sitrep": ("SITUATION", "KEY FIGURES", None, "HANDLING", SITREP_HANDLING),
    "field_report": ("FIELD", "INDEX READINGS", FIELD_REPORT_GUIDE, "NOTE", FIELD_REPORT_NOTE),
    "change_report": ("CHANGE", "CHANGE FIGURES", CHANGE_REPORT_GUIDE, "NOTE", CHANGE_REPORT_NOTE),
    "epi_bulletin": ("SUMMARY", "CASES AND RATES", EPI_BULLETIN_GUIDE, "METHOD AND LIMITS", EPI_BULLETIN_NOTE),
}
REPORT_TEMPLATES = tuple(REPORT_KINDS)

# R4-5: the engineering sheet. A title block that states what a drawing must state (project, datum, units, revision, who drew it, sheet number) and a standing note that this is a screening
# product from a DEM. A field the caller did not give is printed as 'not stated' and named in the reply: a datum or a unit is never guessed.
ENGINEERING_FIELDS = (("project", "PROJECT"), ("datum", "DATUM"), ("units", "UNITS"), ("revision", "REVISION"), ("drawn_by", "DRAWN BY"), ("sheet", "SHEET"))
ENGINEERING_NOTE = ("Screening product derived from a DEM: not survey-grade and not for construction. Check levels, areas and volumes against the engineer's own survey before any design use.")
ENGINEERING_VALUE_MAX = 60


def engineering_block(title_block):
    """(text, missing): the engineering title block text and the names of the fields that were not given. Each value is cut to ENGINEERING_VALUE_MAX characters so the block always fits
    its panel; a missing or empty field reads 'not stated'. The standing note is always last. Pure."""
    title_block = title_block if isinstance(title_block, dict) else {}
    lines, missing = [], []
    for key, label in ENGINEERING_FIELDS:
        value = " ".join(str(title_block.get(key) or "").split())
        if not value:
            missing.append(key)
            value = "not stated"
        lines.append(f"{label}: {value[:ENGINEERING_VALUE_MAX]}")
    lines.append("")
    lines.append("NOTE: " + ENGINEERING_NOTE)
    return "\n".join(lines), missing



def normalise_key_figures(key_figures):
    """[(label, value, source-or-'')] from a list of {label, value, source?} dicts, in order, dropping anything without both a label and a
    value and keeping at most SITREP_MAX_FIGURES. Pure. The values are whatever the caller supplies: this layer never computes or
    invents a figure, so a figure on a sitrep is only as good as the tool result it was copied from."""
    out = []
    for item in key_figures or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        value = item.get("value")
        value = "" if value is None else str(value).strip()
        if label and value:
            out.append((label, value, str(item.get("source") or "").strip()))
        if len(out) >= SITREP_MAX_FIGURES:
            break
    return out


UNVERIFIED_FIGURE_MARK = "[not found in the project data]"
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
MAX_POOL_VALUES = 200000


def parse_figure_number(text):
    """(value, decimals) for the first number in a figure such as '94,000', '83.15 percent' or '1.2 million USD', else None. Pure. A unit word
    after the number is ignored here on purpose: the check below only asks whether the NUMBER exists in the data."""
    match = _NUMBER.search(str(text or ""))
    if not match:
        return None
    raw = match.group(0).replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    return value, (len(raw.split(".")[1]) if "." in raw else 0)


_IDENTIFIER_FIELD = re.compile(r"^(?:fid|ogc_fid|gid|oid|objectid|id|cat|rowid|row_id|index|idx|src_id)$|(?:_id|_fid|_gid)$|^id_", re.IGNORECASE)


def is_identifier_field(name):
    """True for a field that numbers features rather than measuring anything (fid, id, gid, objectid, src_id, district_id ...). Pure.

    Why: row C25 of the 2026-11-20 live run printed a top-3 of 20 and 18 cases when the data's maximum was 15. The figure check accepted any
    value of any numeric column, and a layer of 100 districts has an id column holding every whole number from 1 to 100, so almost any small
    typed figure was 'found in the project data'."""
    return bool(_IDENTIFIER_FIELD.search(str(name or "").strip()))


def drop_figures(key_figures, labels):
    """`key_figures` without the entries whose label is in `labels` (the epidemic bulletin leaves out a figure it cannot find in the data instead
    of printing it with a mark). Pure; keeps the order and any entry that is not a dict as it was."""
    gone = {str(label) for label in labels}
    return [item for item in (key_figures or []) if not (isinstance(item, dict) and str(item.get("label") or "").strip() in gone)]


ADMIN_UNIT_WORDS = ("District", "Districts", "Subdistrict", "Sub-district", "Governorate", "Province", "Region", "County", "Zone", "Camp", "Municipality",
                    "Neighbourhood", "Neighborhood", "Ward", "Division", "Prefecture", "Department", "Canton", "Commune", "Village", "Parish")
# Words that can sit in front of an administrative-unit word without naming a place ("Each District", "The District", "Affected Districts").
_NOT_PLACE_WORDS = frozenset({"the", "a", "an", "each", "every", "any", "all", "some", "this", "that", "these", "those", "other", "affected", "reported",
                              "neighbouring", "neighboring", "same", "whole", "entire", "in", "of", "for", "from", "to", "across", "within", "per", "and",
                              "or", "by", "at", "on", "with", "which", "high", "low", "highest", "lowest", "top", "new", "total"})
_PLACE_PHRASE = re.compile(r"\b((?:[A-Z][\w'\u2019-]*\s+){1,3})(" + "|".join(re.escape(w) for w in ADMIN_UNIT_WORDS) + r")\b")


def place_name_phrases(text):
    """[(phrase as typed, the words that must come from the data)] for each 'Capitalised Words District/Governorate/Camp ...' in `text`. Leading
    filler ('The', 'Each', 'Affected') is not part of the name; a phrase with nothing left names no place and is skipped. Pure."""
    found = []
    for match in _PLACE_PHRASE.finditer(str(text or "")):
        words = [w for w in match.group(1).split() if w.lower() not in _NOT_PLACE_WORDS]
        if words:
            found.append((" ".join(words) + " " + match.group(2), words))
    return found


def ungrounded_place_names(texts, data_words):
    """The place names typed in `texts` whose name words are not all among `data_words` (lower-case words from the project's text fields and layer
    names). Each name once, in the order found. Pure.

    Why: row C25 of the 2026-11-20 live run printed a 'Surveillance District' name the model supplied from general knowledge; no layer held it.
    The epidemic bulletin refuses a place name the data does not hold, the same rule as for a figure (a public-health bulletin must not carry what is
    not in the data)."""
    known = {str(w).lower() for w in data_words}
    bad = []
    for text in texts:
        for phrase, words in place_name_phrases(text):
            if phrase not in bad and not all(re.sub(r"[^\w-]", "", w.lower()) in known for w in words):
                bad.append(phrase)
    return bad


def words_of(text):
    """The lower-case words of a text value (letters, digits, hyphen). Pure."""
    return set(re.findall(r"[\w-]+", str(text or "").lower()))


def build_number_pool(columns):
    """The numbers a figure may legitimately be copied from: every value of every numeric attribute column, plus each column's count, sum,
    minimum, maximum and mean (headline figures are usually totals). `columns` is an iterable of lists of numbers. Pure; capped at
    MAX_POOL_VALUES distinct values so a huge layer cannot stall a layout."""
    pool = set()
    for values in columns:
        numbers = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v]
        if not numbers:
            continue
        pool.update(numbers[:MAX_POOL_VALUES])
        pool.update((float(len(numbers)), sum(numbers), min(numbers), max(numbers), sum(numbers) / len(numbers)))
    return pool


def figure_is_grounded(value_text, pool):
    """True when the number in `value_text` equals a number in `pool` at the precision it was written with ('94,000' needs 94000, '83.15'
    needs 83.15 to two places). Text with no number cannot be checked and counts as grounded. Pure."""
    parsed = parse_figure_number(value_text)
    if parsed is None:
        return True
    value, decimals = parsed
    return any(abs(round(candidate, decimals) - value) < 1e-9 for candidate in pool)


def unverified_figure_labels(key_figures, pool):
    """Labels of the typed key figures whose number is not in `pool`. Pure."""
    return [label for label, value, _source in normalise_key_figures(key_figures) if not figure_is_grounded(value, pool)]


def figures_from_rows(rows, top_n=3, order="highest"):
    """Key figures taken straight from data. `rows` is [(label, number)]; returns up to `top_n` {label, value} dicts, largest first (or smallest
    first when order is 'lowest'), values formatted with thousands separators and two decimals only when the number has a fraction. Pure.
    The number is never typed by a model, so it cannot drift from the layer."""
    clean = [(str(label), float(v)) for label, v in rows if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v]
    clean.sort(key=lambda r: r[1], reverse=str(order).lower() != "lowest")
    out = []
    for label, number in clean[:max(1, min(int(top_n or 3), SITREP_MAX_FIGURES))]:
        text = f"{number:,.0f}" if number == int(number) else f"{number:,.2f}"
        out.append({"label": label, "value": text})
    return out


def _shorten(text, limit):
    """text cut to at most `limit` characters on a word boundary with an ellipsis; '' when limit is too small to be useful. Pure."""
    if len(text) <= limit:
        return text
    if limit < 12:
        return ""
    return text[:limit - 1].rsplit(" ", 1)[0].rstrip(",;: ") + "\u2026"


def sitrep_body(summary="", key_figures=None, sources=None, reading_guide="", today=None, max_chars=None, unverified_labels=(), kind="sitrep", fits=None):
    """The text panel of the `sitrep` template: SITUATION, KEY FIGURES, HOW TO READ THIS MAP, SOURCES, HANDLING, in that order, leaving out
    any section that has no content. Pure. HANDLING and the preparation date are always present; nothing else is added on the caller's
    behalf.

    With `max_chars` (the label box's budget) the text is made to fit by giving up, in this order: the reading guide, the tail of the
    situation summary, then the last key figures. The sources and the handling note are never cut, because plain truncation would
    remove exactly them (they come last).

    `fits(text) -> bool` is an optional second test, made with the real font (layout_tools._label_fits). Why: rc9 hand rows C20 and C25 (2026-11-29, Windows): the character budget
    ignores the heading and blank lines, so the text needed 1.5 to 1.7 times the height of its box and ran over the footer. A text is accepted only when both the budget and `fits` agree."""
    summary_heading, figures_heading, _guide, note_heading, note = REPORT_KINDS.get(kind, REPORT_KINDS["sitrep"])
    summary = str(summary or "").strip()
    figures = list(normalise_key_figures(key_figures))
    guide = str(reading_guide or "").strip()
    src = [str(x).strip() for x in (sources or []) if str(x).strip()]
    flagged = set(unverified_labels or ())
    handling = note_heading + "\n" + note + " " + prepared_stamp(today) + "."
    sources_part = "SOURCES\n" + "; ".join(src) if src else ""

    def build(summary_text, figs, guide_text):
        parts = []
        if summary_text:
            parts.append(summary_heading + "\n" + summary_text)
        if figs:
            lines = [f"- {label}: {value}" + (f" ({source})" if source else "") + (f" {UNVERIFIED_FIGURE_MARK}" if label in flagged else "")
                     for label, value, source in figs]
            parts.append(figures_heading + "\n" + "\n".join(lines))
        if guide_text:
            parts.append("HOW TO READ THIS MAP\n" + guide_text)
        if sources_part:
            parts.append(sources_part)
        parts.append(handling)
        return "\n\n".join(parts)

    def ok(candidate):
        return (max_chars is None or len(candidate) <= max_chars) and (fits is None or fits(candidate))

    text = build(summary, figures, guide)
    if ok(text):
        return text
    text = build(summary, figures, "")
    if ok(text):
        return text
    if max_chars is None:
        max_chars = len(text)                       # only the real-font test was given: start the summary from what it is now and shorten it until that test agrees
    fixed = len(build("", figures, "")) + len(summary_heading + "\n") + 2
    room = max_chars - fixed
    while summary and room > 0:
        shortened = _shorten(summary, room)
        text = build(shortened, figures, "")
        if ok(text):
            return text
        if len(shortened) <= 12:
            break
        room = int(room * 0.85)
    while figures:
        figures.pop()
        text = build("", figures, "")
        if ok(text):
            if summary and max_chars - len(text) > 24:
                for room in range(max_chars - len(text) - 12, 24, -max(8, (max_chars - len(text)) // 8)):
                    longer = build(_shorten(summary, room), figures, "")
                    if ok(longer):
                        return longer
            return text
    return build("", [], "")


def sitrep_has_content(summary="", key_figures=None, sources=None):
    """True when the caller supplied anything beyond the standing handling note. Pure."""
    return bool(str(summary or "").strip() or normalise_key_figures(key_figures) or any(str(x).strip() for x in (sources or [])))


def resolve_masthead(hex_value):
    """(background, text) colours for the masthead. Pure. An invalid/empty value gives the default palette; a light
    background gets dark text (relative luminance, WCAG weights) so the title stays readable."""
    import re
    text = str(hex_value or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return PALETTE["masthead_bg"], PALETTE["masthead_fg"]
    r, g, b = (int(text[i:i + 2], 16) for i in (1, 3, 5))
    luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    return text.lower(), ("#1f2d3a" if luminance > 0.6 else "#ffffff")


def _luminance(hex_value):
    r, g, b = (int(hex_value[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(hex_a, hex_b):
    """WCAG contrast ratio (1 to 21) of two #rrggbb colours. Pure."""
    la, lb = sorted((_luminance(hex_a), _luminance(hex_b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


MIN_MASTHEAD_CONTRAST = 3.0     # WCAG AA for large text; the title is large bold text


def resolve_masthead_colours(bg_hex, fg_hex=None):
    """(background, text, warning or None). The text colour a profile asks for is used only if it is readable on the background; otherwise
    the automatic dark/light choice stands and the warning says why. Pure."""
    bg, auto_fg = resolve_masthead(bg_hex)
    wanted = str(fg_hex or "").strip().lower()
    if not wanted:
        return bg, auto_fg, None
    if contrast_ratio(bg, wanted) >= MIN_MASTHEAD_CONTRAST:
        return bg, wanted, None
    return bg, auto_fg, f"masthead_text_colour {wanted} is hard to read on {bg} (contrast {contrast_ratio(bg, wanted):.1f}:1); used {auto_fg} instead"


LOGO_PAD_MM = 1.0
LOGO_MAX_ASPECT = 2.0       # logo box is at most this many times wider than tall
LOGO_MAX_SHARE = 0.25       # and at most this share of the masthead width


def masthead_split(x, y, w, h, position="left"):
    """((lx, ly, lw, lh), (tx, ty, tw, th)): the logo box and the narrowed title box inside the masthead rectangle. They never overlap. Pure."""
    lh = max(1.0, h - 2 * LOGO_PAD_MM)
    lw = min(lh * LOGO_MAX_ASPECT, w * LOGO_MAX_SHARE)
    ly = y + (h - lh) / 2
    if str(position).lower() == "right":
        return (x + w - lw - LOGO_PAD_MM, ly, lw, lh), (x, y, w - lw - 2 * LOGO_PAD_MM, h)
    return (x + LOGO_PAD_MM, ly, lw, lh), (x + lw + 2 * LOGO_PAD_MM, y, w - lw - 2 * LOGO_PAD_MM, h)


def access_rank(name):
    """Legend/zoom rank of an access-analysis layer name (lower = more important); 9 for any other layer. Pure."""
    text = str(name or "")
    for fragment, rank, _ in ACCESS_PARTS:
        if fragment in text:
            return rank
    return 9


def arrange_rank(name):
    """Draw-order tie-break inside one geometry kind: an access-analysis layer by its access rank, a road-snapped route
    ('<stops>_road_route') above the plain road network it was built from, everything else last. Pure.

    rc11 smoke test C1: the route line was drawn UNDER 'OSM Roads (Yemen)' because both are lines with no access rank."""
    rank = access_rank(name)
    if rank == 9 and str(name or "").endswith("_road_route"):
        return 4
    return rank


def order_for_access_map(ids, names_by_id):
    """`ids` re-ordered so reach polygons come first, then access points, then roads, then everything else; stable. Pure."""
    return sorted(ids, key=lambda i: access_rank(names_by_id.get(i)))


def access_reading_guide(names):
    """'How to read this map' lines for the access layers actually present, or '' when there are none. Pure."""
    lines = []
    for fragment, _rank, text in ACCESS_PARTS:
        if any(fragment in str(n or "") for n in names) and text not in lines:
            lines.append(text)
    return "\n".join(lines)


def body_text_height_mm(text, width_mm, font_pt, margin_mm=1.5, minimum_mm=8.0):
    """Height a wrapped text panel needs, in mm. Pure estimate (average glyph ~0.5 em, line height 1.35 em).

    rc11 smoke S7 (#129): the body box was as tall as the page for one or two lines of text. Slightly generous on purpose:
    a clipped last line is worse than a little spare room."""
    import math
    usable = max(1.0, float(width_mm) - 2 * 2.0)               # the panel's side margins
    chars_per_line = max(1, int(usable / (font_pt * 0.3528 * 0.5)))
    lines = 0
    for line in str(text or "").split("\n"):
        lines += max(1, math.ceil(len(line) / chars_per_line))
    return max(float(minimum_mm), lines * font_pt * 0.3528 * 1.35 + 2 * margin_mm + 1.0)


def access_zoom_layer_name(names):
    """The layer the map should fit when none was named: the best-ranked access layer, else None. Pure."""
    ranked = [(access_rank(n), n) for n in names if access_rank(n) < 9]
    return min(ranked, key=lambda t: t[0])[1] if ranked else None


def highest_protected_level(levels):
    """The most restrictive of RESTRICTED/SENSITIVE among `levels`, or None. Pure."""
    best = None
    for level in levels or []:
        if level in _PROTECTED and (best is None or _SENSITIVITY_RANK[level] > _SENSITIVITY_RANK[best]):
            best = level
    return best


def classification_prefix(levels):
    level = highest_protected_level(levels)
    return f"CLASSIFICATION: {level} -- " if level else ""


def prepared_stamp(today=None):
    d = today or datetime.date.today()
    return f"Prepared {d.isoformat()}"


def footer_text(base, levels):
    return classification_prefix(levels) + base


# PLAN-011 phase C (owner decision 2026-10-24): a neutral default; the organisation's own wording (for example the standard UN boundary text)
# is supplied through Settings, not written here.
DEFAULT_DISCLAIMER = LAYOUT_DISCLAIMER   # the owner's wording (2026-10-25); replaces the neutral sentence
SOURCES_CHAR_BUDGET = 150
NOT_RECORDED = "source not recorded"


def disclaimer_text(enabled=True, custom=""):
    """The disclaimer line for the footer: '' when switched off, the organisation's wording when set, else the neutral default. Pure."""
    if not enabled:
        return ""
    return (str(custom or "").strip()) or DEFAULT_DISCLAIMER


def source_entry(name, publisher="", date="", identifier=""):
    """One layer's source text. Only what the layer's own metadata says is used; with none of it the entry says 'source not recorded'. Pure."""
    detail = "; ".join(str(x).strip() for x in (publisher, date) if x and str(x).strip())
    if not detail and identifier and str(identifier).strip():
        detail = f"file {identifier}"
    return f"{name} ({detail or NOT_RECORDED})"


def sources_line(entries, budget=SOURCES_CHAR_BUDGET):
    """'Sources: a (...); b (...)' with EVERY entry in full, wrapped onto lines of about `budget` characters at entry boundaries. Pure.

    V8 of the 1.20.0 task list: the line used to be cut to fit one line, so a name ended in '~' or the last sources became '+2 more', and an
    export using OSM, HDX and WorldPop did not name all three. A credit must not be cut, so the footer grows instead (_style_footer), taking
    the height from the map's bottom edge when the strip under the map is full; the map is then re-fitted to its area (R02)."""
    entries = [e for e in entries if e]
    if not entries:
        return ""
    lines, current = [], "Sources: "
    for n, entry in enumerate(entries):
        piece = entry + (";" if n < len(entries) - 1 else "")
        if current.strip() not in ("Sources:",) and len(current) + len(piece) > budget:
            lines.append(current.rstrip())
            current = ""
        current += piece + " "
    lines.append(current.rstrip())
    return "\n".join(lines)


def footer_block(base, levels, sources, disclaimer, credit_text="", extra_lines=()):
    """The footer's full text: classification and AI note, then the sources line, the credits line (PLAN-014), the profile's own lines and
    sign-off (phase 3b), then the disclaimer; empty parts are left out. Pure."""
    return "\n".join(part for part in (footer_text(base, levels), sources, credit_text, *extra_lines, disclaimer) if part)


def profile_footer_lines(branding):
    """The footer lines a profile adds: its footer_lines, then the sign-off line. Pure."""
    from .map_profiles import sign_off_line
    lines = list((branding or {}).get("footer_lines") or [])
    sign_off = sign_off_line((branding or {}).get("sign_off"))
    return lines + ([sign_off] if sign_off else [])


FOOTER_LINE_FACTOR = 1.25      # line pitch / font size for the small footer text; a body panel uses the more generous 1.35
FOOTER_PAD_MM = 0.6            # box padding added to the wrapped lines; 1.0 left a four-line landscape footer (note, sources, credits, disclaimer) 0.4 mm short
FOOTER_RENDER_FACTOR = 1.12    # QGIS's own text renderer sets small italic text about 10 percent looser than Qt's font metrics (measured below); the box is sized for the renderer, not for the metrics
FOOTER_CLEARANCE_MM = 0.5      # gap kept between the grown footer and the item above it
FOOTER_FIT_SLACK_MM = FOOTER_PAD_MM   # a shortfall no bigger than the padding is not a shortfall: the pad is breathing room, not text. The owner's
                                      # 1.18.0 export of an A4 landscape footer showed every line while the layout still warned "may not fit" (PLAN-021 WP-B)


def footer_height_mm(text, width_mm, font_pt):
    """Height the footer text needs, in mm: wrapped lines times the line pitch, plus FOOTER_PAD_MM. Pure.

    CI on QGIS 4.2.2 (PLAN-014 phase 2b run): the shared body-panel estimate, which is generous on purpose, said a three-line footer needed 12 mm
    where about 10 fit, so EVERY landscape layout returned 'footer text may not fit'. The footer is small fixed text, so it gets its own,
    tighter estimate (and the gap above it is 0.5 mm, not 1.5)."""
    import math
    usable = max(1.0, float(width_mm) - 2 * 2.0)
    per_line = max(1, int(usable / (font_pt * 0.3528 * 0.5)))
    lines = sum(max(1, math.ceil(len(line) / per_line)) for line in str(text or "").split("\n"))
    return lines * font_pt * 0.3528 * FOOTER_LINE_FACTOR + FOOTER_PAD_MM


def measured_text_height_mm(text, width_mm, font, point_size, margin_x_mm=0.0, margin_y_mm=0.0):
    """Height in mm that `text` needs when word-wrapped into `width_mm` in the REAL font, from Qt's own font metrics. Needs QGIS (Qt).

    PLAN-016 item 5 (A22 of the first rc50 hand run): the character-count estimate assumes every glyph is half an em wide, which Windows
    desktop fonts exceed, so a footer the estimate called 16 mm needed 18 mm there while CI's Linux fonts never showed it. Measured in units of
    0.1 pt (the pixel size is ten times the point size) so the integer pixel size of the metrics does not round the result."""
    from qgis.PyQt.QtCore import QRectF, Qt
    from qgis.PyQt.QtGui import QFont, QFontMetricsF
    unit = 10.0
    sized = QFont(font)
    sized.setPixelSize(max(1, round(float(point_size) * unit)))
    usable_mm = max(1.0, float(width_mm) - 2 * float(margin_x_mm))
    box = QRectF(0.0, 0.0, usable_mm / 25.4 * 72.0 * unit, 1e7)
    flag = Qt.TextFlag.TextWordWrap
    rect = QFontMetricsF(sized).boundingRect(box, getattr(flag, "value", flag), str(text or ""))
    return rect.height() / unit / 72.0 * 25.4 + 2 * float(margin_y_mm)


def footer_needed_mm(label):
    """The height the footer label's current text needs: measured in the label's own font when QGIS can, else the character estimate. Used by
    the footer growth and by the layout geometry check, so the two always agree. Never raises."""
    width = label.rect().width()
    size = label.textFormat().size() or TYPE_SCALE["footer"]
    try:
        # 2026-12-18, real QGIS 4.2.3 headless, landscape A4 change report (rc21 row C20 "footer clipped"): Qt's metrics said 15.0 mm and the box was 15.0 mm, but the layout exporter drew the
        # five footer lines about 10 percent taller, so the last line ran off the bottom of the page (ink on the last pixel row). The measure is scaled to what is actually drawn.
        return measured_text_height_mm(label.text(), width, label.textFormat().font(), size, label.marginX(), label.marginY()) * FOOTER_RENDER_FACTOR + FOOTER_PAD_MM
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="footer_needed_mm", error_class=type(_exc).__name__, error=True)
        return footer_height_mm(label.text(), width, size)


def plan_footer_growth(needed_mm, height_mm, y_mm, page_height_mm, clearance_above_mm, bottom_gap_mm=0.5, slack_mm=0.0):
    """(new_y, new_height, fits) for a footer that needs `needed_mm`: grow into the page margin below first, then upward into the free space above.
    `slack_mm` is a shortfall that still counts as fitting (see FOOTER_FIT_SLACK_MM). Pure."""
    if needed_mm <= height_mm:
        return y_mm, height_mm, True
    extra = needed_mm - height_mm
    down = max(0.0, page_height_mm - bottom_gap_mm - (y_mm + height_mm))
    take_down = min(extra, down)
    extra -= take_down
    take_up = min(extra, max(0.0, clearance_above_mm))
    extra -= take_up
    return y_mm - take_up, height_mm + take_down + take_up, extra <= slack_mm + 1e-6


# --- legend fit (PLAN-021 WP-B). The legend frame is fixed by the template (35 mm portrait, 88 mm landscape, scaled with the page) and QGIS does not
# resize it, so a project with many layers had its entries cut in the middle in the exported page (owner's 1.18.0 run: seven layers in 49.5 mm).
LEGEND_SCALES = (1.0, 0.85, 0.7)      # the legend's text and symbols are shrunk in these steps before any entry is dropped
LEGEND_FIT_SLACK_MM = 0.5


def pick_legend_scale(heights_by_scale, frame_h_mm, slack_mm=LEGEND_FIT_SLACK_MM):
    """The first scale whose content height fits the frame, or None. `heights_by_scale`: [(scale, content_height_mm), ...] in the order tried. Pure."""
    for scale, height in heights_by_scale:
        if height <= frame_h_mm + slack_mm:
            return scale
    return None


def legend_height_measured(heights_by_scale, frame_h_mm, tolerance_mm=0.01):
    """False when every height tried equals the frame's own height, which means the legend was not measured at all (the item answered with its frame).
    Round-2 live run 2026-11-05, row A1: both exported legends were visibly cut at the frame bottom while the report said content 88.0 mm = frame 88.0 mm
    (A4) and 35.0 mm = 35.0 mm (A3) with 7 layers of 14 classes: the legend has resizeToContents off, so adjustBoxSize() left the frame size in place and
    the check compared the frame with itself. Three scales that give three different heights are a measurement; one number equal to the frame is not. Pure."""
    heights = [height for _scale, height in heights_by_scale]
    return bool(heights) and not all(abs(height - frame_h_mm) <= tolerance_mm for height in heights)


def measure_legend_size(leg, layout):
    """(width, height) in mm that the legend's CONTENT needs, from QGIS's own legend renderer over the item's model and settings (columns included).
    CI probe 2026-11-06 on real QGIS 4.2.2 (DEF-27): adjustBoxSize() does nothing on this item, even after the frame was shrunk to 20 x 10 mm and
    resizeToContents was switched on, so every earlier 'content' number was the frame itself; QgsLegendRenderer.minimumSize() gave the real size
    (1 layer x 3 classes: 43.3 mm high; 7 layers x 14 classes: 860.3 mm). The model is the unfiltered one, so with filter-by-map on this can only
    over-state the need, never under-state it."""
    from qgis.core import QgsLayoutUtils, QgsLegendRenderer
    context = QgsLayoutUtils.createRenderContextForLayout(layout, None)
    size = QgsLegendRenderer(leg.model(), leg.legendSettings()).minimumSize(context)
    return size.width(), size.height()


LEGEND_MAX_COLUMNS = 4       # a legend whose layer is too tall for its frame is split into up to this many columns before any layer is dropped


def legend_needs_dropping(height_mm, frame_h_mm, slack_mm=LEGEND_FIT_SLACK_MM):
    """True when the legend still does not fit and another layer should go. An arrangement that could not be measured (None: wider than the frame) does
    not fit. A self-audit of 2026-11-06 found the loop treating None as 0, which stopped dropping layers as if the legend fitted. Pure."""
    return height_mm is None or height_mm > frame_h_mm + slack_mm


def pick_legend_fit(candidates, frame_h_mm, slack_mm=LEGEND_FIT_SLACK_MM):
    """The first (scale, columns) whose content height fits the frame, or None. `candidates`: [(scale, columns, height_mm), ...] in the order tried
    (one column at every scale first, then two columns at every scale, ...). Pure."""
    for scale, columns, height in candidates:
        if height <= frame_h_mm + slack_mm:
            return scale, columns
    return None


def legend_title_with_note(base, dropped):
    """The legend title, with the number of layers that did not fit named in it, so a shortened legend says so. Pure."""
    return base if dropped <= 0 else f"{base} ({dropped} more layer{'s' if dropped != 1 else ''} not shown)"


def info_text(base, today=None):
    return f"{base}   |   {prepared_stamp(today)}"


# ----------------------------------------------------------- QGIS half --

def _configured_masthead():
    try:
        from qgis.core import QgsSettings
        from ....infrastructure.settings_keys import SETTINGS_LAYOUT_MASTHEAD_COLOR
        return QgsSettings().value(SETTINGS_LAYOUT_MASTHEAD_COLOR, "")
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_configured_masthead", error_class=type(_exc).__name__, error=True)
        return ""


def _points_unit():
    unit = getattr(getattr(Qgis, "RenderUnit", None), "Points", None)
    return unit if unit is not None else getattr(QgsUnitTypes, "RenderPoints", None)


_ACTIVE_FONT = {"family": None}   # set by apply_layout_style for the duration of one styling run (a profile's font_family)


def text_format(size_pt, color_hex, bold=False, italic=False):
    fmt = QgsTextFormat()
    font = QFont(_ACTIVE_FONT["family"]) if _ACTIVE_FONT["family"] else QFont()
    font.setBold(bool(bold))
    font.setItalic(bool(italic))
    fmt.setFont(font)
    fmt.setSize(float(size_pt))
    unit = _points_unit()
    if unit is not None:
        fmt.setSizeUnit(unit)
    fmt.setColor(QColor(color_hex))
    return fmt


def _frame(item, width_mm, layout_mm):
    item.setFrameEnabled(True)
    item.setFrameStrokeColor(QColor(PALETTE["frame"]))
    item.setFrameStrokeWidth(QgsLayoutMeasurement(width_mm, layout_mm))


def _panel(item, layout_mm):
    _frame(item, FRAME_MM["panel"], layout_mm)
    item.setBackgroundEnabled(True)
    item.setBackgroundColor(QColor(PALETTE["panel_bg"]))


def legend_layers_on_map(layers, map_item):
    """The (id, layer) pairs from `layers` whose extent intersects what the map item shows. Needs QGIS.

    Legend "filter by map content" drops vector layers with no visible features but keeps every raster, so a DEM or image that lies
    outside a zoomed-in map was still listed (rc18 hand test R7/N8, 2026-10-06). Here a layer is kept when its extent, transformed into the
    map's CRS, intersects the map's extent. Anything that cannot be tested (no extent, no CRS, an error) is kept: a layer is never dropped on
    a guess."""
    from qgis.core import QgsCoordinateTransform
    extent = map_item.extent()
    map_crs = map_item.crs()
    context = QgsProject.instance().transformContext()
    kept = []
    for layer_id, layer in layers:
        try:
            rect = layer.extent()
            if rect is None or rect.isNull() or rect.isEmpty() or not layer.crs().isValid():
                kept.append((layer_id, layer))
                continue
            if layer.crs() != map_crs:
                rect = QgsCoordinateTransform(layer.crs(), map_crs, context).transformBoundingBox(rect)
            if rect.intersects(extent):
                kept.append((layer_id, layer))
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="legend_layers_on_map", error_class=type(_exc).__name__, error=True)
            kept.append((layer_id, layer))
    return kept


def visible_layer_entries(project=None):
    """[{id, name, visible, provider, layer}] in layer-tree order for the whole project."""
    project = project or QgsProject.instance()
    out = []
    for node in project.layerTreeRoot().findLayers():
        layer = node.layer()
        if layer is None:
            continue
        out.append({"id": layer.id(), "name": layer.name(), "visible": node.isVisible(),
                    "provider": layer.providerType() if hasattr(layer, "providerType") else "", "layer": layer})
    return out


def layer_credit_info(entry):
    """The dict credit_entries() reads, from a visible_layer_entries() item. Never raises."""
    layer = entry["layer"]
    rights = []
    with contextlib.suppress(Exception):
        rights = [str(r) for r in layer.metadata().rights()]
    source = ""
    with contextlib.suppress(Exception):
        source = layer.source()
    return {"name": entry["name"], "provider": entry["provider"], "source": source, "rights": rights, "visible": entry["visible"]}


def layer_source_entry(layer):
    """source_entry() for a real layer, from its own metadata (organisation, publication date) and, failing that, its file name. Never raises."""
    import os
    publisher = date = identifier = ""
    with contextlib.suppress(Exception):
        md = layer.metadata()
        contacts = md.contacts()
        publisher = contacts[0].organization if contacts else ""
        for kind in ("Published", "Revised", "Created"):
            moment = md.dateTime(getattr(Qgis.MetadataDateType, kind))
            if moment.isValid():
                date = moment.toString("yyyy-MM-dd")
                break
    with contextlib.suppress(Exception):
        if str(layer.providerType()).lower() not in ("memory", "wms", "xyz", "arcgismapserver"):
            identifier = os.path.basename(str(layer.source()).split("|")[0])
    return source_entry(layer.name(), publisher, date, identifier)


def _footer_settings():
    """(disclaimer_enabled, custom_text) from the QGIS settings; the neutral default when unreadable. Never raises."""
    try:
        from qgis.core import QgsSettings
        from ....infrastructure.settings_keys import SETTINGS_LAYOUT_DISCLAIMER_ENABLED, SETTINGS_LAYOUT_DISCLAIMER_TEXT
        settings = QgsSettings()
        enabled = settings.value(SETTINGS_LAYOUT_DISCLAIMER_ENABLED, True)
        enabled = enabled not in (False, "false", "False", 0, "0")
        return enabled, str(settings.value(SETTINGS_LAYOUT_DISCLAIMER_TEXT, "") or "")
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_footer_settings", error_class=type(_exc).__name__, error=True)
        return True, ""


def installed_font(family):
    """(family or None, warning or None): the requested font if this machine has it, else None and a warning (never a silent change). """
    if not family:
        return None, None
    try:
        from qgis.PyQt.QtGui import QFontDatabase
        available = {f.lower() for f in QFontDatabase.families()}
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="installed_font", error_class=type(_exc).__name__, error=True)
        return None, f"font '{family}' could not be checked; the default font is used"
    if family.lower() in available:
        return family, None
    return None, f"font '{family}' is not installed on this computer; the default font is used"


def apply_layout_style(layout, layout_mm, project=None, today=None, template="standard", sources=None, branding=None, view_known=True, drop_look_sources=False):
    """Styles the items create_print_layout made. `branding` is a map profile (logo, masthead colours, font). Returns
    {'warnings': [...], 'legend_layers': [names], 'classification': str}."""
    branding = branding or {}
    family, font_warning = installed_font(branding.get("font_family"))
    _ACTIVE_FONT["family"] = family
    try:
        report = _apply_layout_style(layout, layout_mm, project, today, template, sources, branding, view_known, drop_look_sources)
    finally:
        _ACTIVE_FONT["family"] = None
    if font_warning:
        report["warnings"].append(font_warning)
    return report


def footer_source_entries(template, sources, drawn_layers):
    """The entries of the footer's 'Sources:' line. A report template (sitrep, field_report, change_report, epi_bulletin) that was given `sources` prints them
    in full in its own SOURCES section, which is never cut (sitrep_body), so the footer does not repeat them.

    rc24 four-row rerun (2026-12-23, row L1, request t1 of the resumed row): the A4 landscape sitrep footer needed 22.85 mm in a 17.5 mm box (footer_check
    fits false) because it repeated both long source lines of the panel above it, on top of the credits and the disclaimer."""
    if sources and template in REPORT_TEMPLATES:
        return []
    if sources:
        return [str(x) for x in sources]
    return [layer_source_entry(layer) for layer in drawn_layers]


def _apply_layout_style(layout, layout_mm, project, today, template, sources, branding, view_known=True, drop_look_sources=False):
    warnings = []
    if not QGIS_AVAILABLE:
        return {"warnings": ["QGIS not available"], "legend_layers": [], "classification": ""}
    project = project or QgsProject.instance()
    entries = visible_layer_entries(project)
    # A main map limited to chosen layers (create_print_layout `layers`, PLAN-112): the legend, credits, sources and sensitivity follow what it draws.
    with contextlib.suppress(Exception):
        main = layout.itemById("MAP_MAIN")
        if main is not None and main.keepLayerSet() and main.layers():
            keep = {lyr.id() for lyr in main.layers()}
            entries = [e for e in entries if e["id"] in keep]
    ids = legend_layer_ids(entries)
    if drop_look_sources:
        with contextlib.suppress(Exception):          # a legend that keeps the base layer is better than no layout
            from ..lineage import get_layer_lineage
            marked = [{**e, "look": bool(e["layer"].customProperty("cartogen_look", "")),
                       "sources": [n for h in get_layer_lineage(e["layer"]) for n in (h.get("sources") or []) if isinstance(n, str)]} for e in entries]
            ids = drop_layers_under_looks(ids, marked)
    if template == "access_map":
        ids = order_for_access_map(ids, {e["id"]: e["name"] for e in entries})
    by_id = {e["id"]: e["layer"] for e in entries}

    levels = []
    try:
        from ..protection import effective_sensitivity
        pool = list(project.mapLayers().values())
        levels.extend(effective_sensitivity(e["layer"], pool).get("level") for e in entries if e["visible"])    # PLAN-016: a derived layer carries its source's level
    except Exception as exc:
        warnings.append(f"sensitivity lookup failed: {exc}")

    chosen = {"ids": ids}      # the layers the legend really lists (legend() may drop those that lie off the map)
    drawn = [by_id[i] for i in ids if i in by_id]
    source_entries = footer_source_entries(template, sources, drawn)
    footer_warnings = []
    footer_metrics, legend_report = {}, {}
    credit_text = ""
    with contextlib.suppress(Exception):
        from .layout_credits import credit_entries, credits_line
        cod = [branding["cod_credit"]] if branding.get("cod_boundaries") and branding.get("cod_credit") else []   # first, so the budget never cuts it
        credit_text = credits_line(cod + credit_entries([layer_credit_info(e) for e in entries]))

    def step(name, fn):
        try:
            fn()
        except Exception as exc:
            warnings.append(f"{name}: {type(exc).__name__}: {exc}")

    for name, fn in (
            ("title", lambda: _style_title(layout, branding, warnings)),
            ("logo", lambda: _add_logo(layout, layout_mm, branding, warnings)),
            ("title fit", lambda: fit_title_text(layout.itemById("TITLE"))),
            ("map frame", lambda: _style_map_frame(layout, layout_mm)),
            ("info row", lambda: _style_info(layout, today)),
            ("body panel", lambda: _style_body(layout, layout_mm)),
            ("footer", lambda: footer_warnings.extend(_style_footer(layout, layout_mm, levels, source_entries, credit_text, profile_footer_lines(branding), footer_metrics))),
            ("legend", lambda: _style_legend(layout, layout_mm, ids, by_id, template, chosen)),
            ("legend fonts", lambda: _style_legend_fonts(layout)),
            ("legend fit", lambda: warnings.extend(_fit_legend(layout, layout_mm, chosen, legend_report))),
            ("scale bar", lambda: _style_scalebar(layout))):
        step(name, fn)
    warnings.extend(footer_warnings)
    warnings.extend(view_warnings(chosen, view_known))
    return {"warnings": warnings, "legend_layers": [by_id[i].name() for i in chosen["ids"]],
            "classification": classification_prefix(levels).strip(" -"), "footer_check": footer_metrics, "legend_check": legend_report}


def _style_title(layout, branding=None, warnings=None):
    label = layout.itemById("TITLE")
    branding = branding or {}
    bg_hex, fg_hex, colour_warning = resolve_masthead_colours(branding.get("masthead_colour") or _configured_masthead(),
                                                              branding.get("masthead_text_colour"))
    if colour_warning and warnings is not None:
        warnings.append(colour_warning)
    label.setTextFormat(text_format(TYPE_SCALE["title"], fg_hex, bold=True))
    label.setBackgroundEnabled(True)
    label.setBackgroundColor(QColor(bg_hex))
    label.setMarginX(3.0)
    label.setMarginY(1.0)
    label.setVAlign(Qt.AlignmentFlag.AlignVCenter)
    fit_title_text(label)


TITLE_MIN_PT = 10.0


def title_point_size(fits, start=None, minimum=TITLE_MIN_PT, step=1.0):
    """The largest title size, from `start` down to `minimum` in `step` points, for which `fits(size)` is true; the minimum when none is. Pure.
    Found headless 2026-12-17 (docs screenshots): a 40-character title on an A3 portrait layout wrapped to two lines at 20 pt and the second line
    was cut by the 14 mm title bar, because the bar's size was fixed and only the text was not."""
    size = float(TYPE_SCALE["title"] if start is None else start)
    while size > minimum:
        if fits(size):
            return size
        size -= step
    return float(minimum)


def fit_title_text(label):
    """Shrinks the TITLE label's text until the title (wrapped if need be) sits inside its bar, never below TITLE_MIN_PT. A title that already
    fits keeps the full size. Never raises: a measurement that fails leaves the text as it was."""
    try:
        text = label.text()
        fmt = label.textFormat()
        box_h = label.rect().height() - 2 * label.marginY() - 0.5
        width = label.rect().width()

        def fits(size):
            return measured_text_height_mm(text, width, fmt.font(), size, label.marginX(), 0.0) <= box_h

        size = title_point_size(fits)
        if abs(size - fmt.size()) > 1e-6:
            fmt.setSize(size)
            label.setTextFormat(fmt)
    except Exception as exc:
        log_event("layout_title_fit_failed", tag="Tools", error_class=type(exc).__name__, error=True)


def _add_logo(layout, layout_mm, branding, warnings):
    """Adds the organisation's logo (a local PNG/JPG named by the profile) to the masthead and narrows the title so they do not overlap.
    A missing or unreadable file leaves the layout as it was and says so."""
    path = branding.get("logo_path")
    if not path:
        return
    title = layout.itemById("TITLE")
    if title is None:
        return
    from qgis.PyQt.QtGui import QImage
    if not os.path.isfile(path) or QImage(path).isNull():
        warnings.append(f"logo: '{path}' is missing or is not a readable PNG/JPG image; the layout has no logo")
        return
    logo_rect, title_rect = masthead_split(title.x(), title.y(), title.rect().width(), title.rect().height(), branding.get("logo_position", "left"))
    pic = QgsLayoutItemPicture(layout)
    pic.setId("LOGO")
    pic.setPicturePath(path)
    layout.addLayoutItem(pic)
    pic.attemptMove(QgsLayoutPoint(logo_rect[0], logo_rect[1], layout_mm))
    pic.attemptResize(QgsLayoutSize(logo_rect[2], logo_rect[3], layout_mm))
    title.attemptMove(QgsLayoutPoint(title_rect[0], title_rect[1], layout_mm))
    title.attemptResize(QgsLayoutSize(title_rect[2], title_rect[3], layout_mm))


def _style_map_frame(layout, layout_mm):
    _frame(layout.itemById("MAP_MAIN"), FRAME_MM["map"], layout_mm)
    inset = layout.itemById("INSET_MAP")
    if inset is not None:
        _frame(inset, FRAME_MM["panel"], layout_mm)


def _style_info(layout, today):
    label = layout.itemById("MAP_INFO")
    if label is None:
        return
    label.setText(info_text(label.text(), today))
    label.setTextFormat(text_format(TYPE_SCALE["info"], PALETTE["muted"]))


BODY_MARGIN_X_MM, BODY_MARGIN_Y_MM = 2.0, 1.5


def apply_body_format(label):
    """The panel font, colour and margins of the BODY_TEXT label. Called before the text is fitted (so the fit uses the font the page is printed with) and again when the layout is styled."""
    label.setTextFormat(text_format(TYPE_SCALE["panel"], PALETTE["text"]))
    label.setMarginX(BODY_MARGIN_X_MM)
    label.setMarginY(BODY_MARGIN_Y_MM)


def body_label_needed_mm(label, text):
    """Height in mm that `text` needs inside `label`: the label's real font through measured_text_height_mm, wrapped at its width less the side margins, plus its top and bottom margins.
    Why: body_text_height_mm is an estimate (0.5 em per character); on 2026-11-30 a real QGIS showed report texts needing 1.5 to 1.7 times the estimated box (rc9 rows C20, C25). Needs QGIS."""
    fmt = label.textFormat()
    return measured_text_height_mm(text, label.rect().width(), fmt.font(), fmt.size(), label.marginX(), label.marginY())


def _style_body(layout, layout_mm):
    label = layout.itemById("BODY_TEXT")
    if label is None:
        return
    apply_body_format(label)
    _panel(label, layout_mm)
    with contextlib.suppress(Exception):  # size the panel to its text instead of leaving a page-tall empty box (#129)
        size = label.rect()
        needed = max(body_text_height_mm(label.text(), size.width(), TYPE_SCALE["panel"]), body_label_needed_mm(label, label.text()) * 1.03)
        if needed < size.height():
            label.attemptResize(QgsLayoutSize(size.width(), needed, layout_mm))


def _clearance_above(layout, label):
    """Free space (mm) between the footer and the nearest layout item above it that overlaps it horizontally. Never raises."""
    top = label.y()
    left, right = label.x(), label.x() + label.rect().width()
    bottoms = []
    for item in layout.items():
        if item is label or not (hasattr(item, "id") and item.id()):
            continue
        item_right = item.x() + item.rect().width()
        bottom = item.y() + item.rect().height()
        if item.x() < right and item_right > left and bottom <= top + 1.0:
            bottoms.append(bottom)
    return top - max(bottoms) - FOOTER_CLEARANCE_MM if bottoms else top - FOOTER_CLEARANCE_MM


MAP_RECLAIM_SHARE = 0.25   # the main map never gives up more than this share of its height to a longer footer


def _reclaim_from_map(layout, layout_mm, label, deficit_mm):
    """Shortens MAP_MAIN from the bottom by `deficit_mm` (at most MAP_RECLAIM_SHARE of it) and lifts every item that sits between the map and the
    footer (the info row, scale bar, north arrow) by the same amount, so the footer can grow upward. In landscape the footer spans the page under
    the map, so the scale bar and info row, not the map, are what limit it (PLAN-014 3b CI run 2). False, and nothing changed, when there is no
    main map or an inset map would then stick out below it."""
    if deficit_mm <= 0:
        return False
    main = layout.itemById("MAP_MAIN")
    if main is None:
        return False
    amount = min(deficit_mm + 0.2, main.rect().height() * MAP_RECLAIM_SHARE)
    map_bottom = main.y() + main.rect().height()
    inset = layout.itemById("INSET_MAP")
    if inset is not None and inset.y() + inset.rect().height() > map_bottom - amount:
        return False
    between = [item for item in layout.items()
               if item is not main and item is not label and hasattr(item, "id") and item.id() and map_bottom - 0.5 <= item.y() < label.y()]
    main.attemptResize(QgsLayoutSize(main.rect().width(), main.rect().height() - amount, layout_mm))
    for item in between:
        item.attemptMove(QgsLayoutPoint(item.x(), item.y() - amount, layout_mm))
    return True


def _style_footer(layout, layout_mm, levels, source_entries=(), credit_text="", extra_lines=(), metrics=None):
    """Sets the footer text (classification, AI note, sources, disclaimer) and grows the box to fit. Returns warnings."""
    label = layout.itemById("FOOTER")
    base = label.text()
    enabled, custom = _footer_settings()
    disclaimer = disclaimer_text(enabled, custom)
    label.setTextFormat(text_format(TYPE_SCALE["footer"], PALETTE["muted"], italic=True))
    page_height = layout.pageCollection().page(0).pageSize().height()
    warnings = []
    # V8: the sources are never shortened to make room (they used to be retried at 60 characters, which cut names and counted the rest).
    text = footer_block(base, levels, sources_line(source_entries), disclaimer, credit_text, extra_lines)
    label.setText(text)
    needed = footer_needed_mm(label)          # measured in the real font (PLAN-016 item 5)
    new_y, new_h, fits = plan_footer_growth(needed, label.rect().height(), label.y(), page_height, _clearance_above(layout, label),
                                            slack_mm=FOOTER_FIT_SLACK_MM)
    if not fits:
        # PLAN-014 3b CI: a profile's footer lines plus sign-off make 6 to 8 lines, more than the strip under the map holds (A3: needs 31 mm, box 18).
        # The owner's full disclaimer (about 600 characters, 2026-10-25) does the same for every layout, so the map gives up the missing height from
        # its bottom edge before anything is warned about.
        if _reclaim_from_map(layout, layout_mm, label, needed - new_h):
            new_y, new_h, fits = plan_footer_growth(needed, label.rect().height(), label.y(), page_height, _clearance_above(layout, label),
                                                    slack_mm=FOOTER_FIT_SLACK_MM)
        if not fits:
            warnings.append("footer: the sources and disclaimer text may not fit in the space available; shorten the disclaimer in Settings")
    if new_h != label.rect().height():
        label.attemptMove(QgsLayoutPoint(label.x(), new_y, layout_mm))
        label.attemptResize(QgsLayoutSize(label.rect().width(), new_h, layout_mm))
    if metrics is not None:
        # recorded so a wrong "may not fit" on someone else's fonts can be read from the tool result and the evidence folder, not guessed
        metrics.update({"needed_mm": round(needed, 2), "box_mm": round(label.rect().height(), 2),
                        "bottom_mm": round(label.y() + label.rect().height(), 2), "page_mm": round(page_height, 2), "fits": bool(fits)})
    return warnings


def map_shows_none_warning():
    return ("The map frame shows none of the layers in the legend (the map view is not on the data), so the map looks empty. The legend lists them all anyway. "
            "Zoom the map to the data and make the layout again.")


def view_warnings(chosen, view_known=True):
    """The plain-words warnings about the map view and CRS. `view_known` is False when the layout was made with no map view at all (no QGIS canvas), where the
    map is not framed on anything and 'the view is not on the data' would say nothing. Pure."""
    out = []
    if chosen.get("map_shows_none") and view_known:
        out.append(map_shows_none_warning())
    if chosen.get("map_crs_unknown"):
        out.append(map_crs_unknown_warning())
    return out


def map_crs_unknown_warning():
    return ("The project has no coordinate system set, so the map's scale and CRS read 'unknown' and the legend is not filtered by the map. "
            "Set one in Project Properties (CRS) and make the layout again.")


def _style_legend(layout, layout_mm, ids, by_id, template, chosen):
    leg = layout.itemById("LEGEND")
    # an explicit model, not "every layer in the project". setAutoUpdateModel is deprecated since QGIS 4.0 (the rc11 log
    # showed a DeprecationWarning per layout); setSyncMode(Manual) is its replacement, with the old call as the fallback.
    try:
        from qgis.core import Qgis
        leg.setSyncMode(Qgis.LegendSyncMode.Manual)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="_style_legend", error_class=type(_exc).__name__, error=True)
        leg.setAutoUpdateModel(False)
    root = leg.model().rootGroup()
    root.removeAllChildren()
    legend_ids = ids
    map_item = layout.itemById("MAP_MAIN")
    none_on_map = False
    crs_unknown = map_item is not None and not map_item.crs().isValid()
    if template != "access_map" and map_item is not None:
        on_map = [lid for lid, _layer in legend_layers_on_map([(i, by_id[i]) for i in ids], map_item)]
        if on_map:                      # never an empty legend because every extent test said "elsewhere"
            legend_ids = on_map
        else:
            none_on_map = bool(ids)
    chosen["ids"] = legend_ids
    chosen["map_shows_none"] = none_on_map
    chosen["map_crs_unknown"] = bool(crs_unknown) and template != "access_map"
    for layer_id in legend_ids:
        root.addLayer(by_id[layer_id])
    # Only what the map extent shows -- except for the access-map template: its layers are already limited to the VISIBLE
    # ones, and the extent filter is the one step that can silently drop a visible reach polygon (rc11 smoke S8, #129: the
    # shaded reach area was on the map but not in the legend; the exact cause was not reproduced from code).
    # When no layer is on the map the legend holds every layer (above); QGIS's own filter would then drop them all at render, which is what an A1 page of the
    # 2026-11-04 live run showed: a Legend box with only its heading while the check table said 7 layers were listed. So the filter is off in that case.
    # The same goes for a map with no CRS (the pages said "CRS unknown"): QGIS cannot transform a layer's extent into it, so its filter has nothing to keep.
    leg.setLegendFilterByMapEnabled(template != "access_map" and not none_on_map and not crs_unknown)
    leg.setTitle("Legend")
    _panel(leg, layout_mm)


def _style_legend_fonts(layout, scale=1.0):
    leg = layout.itemById("LEGEND")
    style_cls = _legend_style_class()
    for style_name, size, bold in (("Title", TYPE_SCALE["legend_title"], True), ("Group", TYPE_SCALE["legend_item"] + 1, True),
                                   ("Subgroup", TYPE_SCALE["legend_item"] + 0.5, True),
                                   ("SymbolLabel", TYPE_SCALE["legend_item"], False)):
        member = getattr(getattr(style_cls, "Style", style_cls), style_name, None)
        if member is not None:
            leg.rstyle(member).setTextFormat(text_format(size * scale, PALETTE["text"], bold=bold))


def _fit_legend(layout, layout_mm, chosen, report):
    """Makes the legend fit the frame the template gave it: smaller text and symbols first, then more columns (a layer that is too tall alone is split
    across them), then fewer layers (the last ones in the tree, the ones drawn underneath), with the number left out written into the title. Never leaves
    an entry cut in half when it can be avoided. Fills `report` with the numbers and returns warnings. The frame itself keeps its size and place."""
    leg = layout.itemById("LEGEND")
    if leg is None:
        return []
    width, frame_h = leg.rect().width(), leg.rect().height()
    base_symbol = leg.symbolHeight()

    def apply(scale, columns):
        _style_legend_fonts(layout, scale)
        leg.setSymbolHeight(base_symbol * scale)
        leg.setColumnCount(columns)
        leg.setSplitLayer(columns > 1)

    def measure(columns):
        """Content height in mm, or None when more than one column is wider than the frame (that arrangement cannot be used)."""
        content_w, content_h = measure_legend_size(leg, layout)
        return None if columns > 1 and content_w > width + LEGEND_FIT_SLACK_MM else content_h

    tried, candidates = [], []
    for columns in range(1, LEGEND_MAX_COLUMNS + 1):
        for scale in LEGEND_SCALES:
            apply(scale, columns)
            height = measure(columns)
            if height is not None:
                tried.append((scale, height))
                candidates.append((scale, columns, height))
    picked = pick_legend_fit(candidates, frame_h)
    dropped = 0
    if picked is None:
        # the smallest text, in the widest arrangement that still fits the frame's width (else one column), then fewer layers
        columns = max([c for _s, c, _h in candidates if c > 1] or [1])
        picked = (LEGEND_SCALES[-1], columns)
        apply(*picked)
        root = leg.model().rootGroup()
        while len(root.findLayers()) > 1 and legend_needs_dropping(measure(columns), frame_h):
            last = root.findLayers()[-1]
            chosen["ids"] = [i for i in chosen.get("ids", []) if i != last.layerId()]
            root.removeChildNode(last)
            dropped += 1
    else:
        apply(*picked)
    final = measure(picked[1])
    final = final if final is not None else measure_legend_size(leg, layout)[1]
    measured = legend_height_measured([*tried, (picked[0], final)], frame_h)
    # R13 (merged register A23/B5): the frame kept the template's height whatever the legend held, so a short legend on A4 landscape sat at the
    # top of an 88 mm panel that was mostly empty. A legend that was measured and is shorter than its frame now gets a frame its own height
    # (plus a small margin); the top edge stays where it was.
    leg.attemptResize(QgsLayoutSize(width, legend_panel_height(frame_h, final, measured), layout_mm))
    if dropped:
        leg.setTitle(legend_title_with_note("Legend", dropped))
    report.update({"frame_mm": round(frame_h, 2), "content_mm": round(final, 2), "scale": picked[0], "columns": picked[1], "dropped": dropped,
                   "measured": measured, "fits": measured and final <= frame_h + LEGEND_FIT_SLACK_MM})
    log_event("legend_fit", tag="Layout", scale=picked[0], columns=picked[1], dropped=dropped, measured=measured, fits=report["fits"])    # numbers only
    return [f"legend: {dropped} layer{'s' if dropped != 1 else ''} did not fit the legend frame and {'are' if dropped != 1 else 'is'} not listed (the title says so)"] if dropped else []


LEGEND_PANEL_PAD_MM = 3.0


def legend_panel_height(frame_h, content_h, measured):
    """The legend frame's height once its content is known: the content plus a margin, never taller than the template's frame, and the frame
    unchanged when the content could not be measured. Pure."""
    if not measured or content_h is None or content_h <= 0:
        return frame_h
    return min(frame_h, content_h + LEGEND_PANEL_PAD_MM)


def final_page_checks(layout):
    """R13: the footer and legend checks again, on the page as it will print (after scale_layout and the map fit). The checks made while
    styling measured the A4 draft, so an A3 page reported A4 numbers. Returns (report, warnings); never raises."""
    report, warnings = {}, []
    label = layout.itemById("FOOTER")
    if label is not None:
        try:
            needed, box = footer_needed_mm(label), label.rect().height()
            fits = needed <= box + FOOTER_FIT_SLACK_MM
            report["footer"] = {"needed_mm": round(needed, 2), "box_mm": round(box, 2), "fits": bool(fits)}
            if not fits:
                warnings.append(f"footer: on the final page the text needs {needed:.1f} mm and its box is {box:.1f} mm, so its last line may be cut")
        except Exception as exc:
            log_event("swallowed_exception", tag="Tools", tool="final_page_footer_check", error_class=type(exc).__name__, error=True)
    leg = layout.itemById("LEGEND")
    if leg is not None:
        try:
            content = measure_legend_size(leg, layout)[1]
            frame = leg.rect().height()
            fits = content <= frame + LEGEND_FIT_SLACK_MM
            report["legend"] = {"content_mm": round(content, 2), "frame_mm": round(frame, 2), "fits": bool(fits)}
            if not fits:
                warnings.append(f"legend: on the final page its entries need {content:.1f} mm and the frame is {frame:.1f} mm, so entries may be cut")
        except Exception as exc:
            log_event("swallowed_exception", tag="Tools", tool="final_page_legend_check", error_class=type(exc).__name__, error=True)
    return report, warnings


def _style_scalebar(layout):
    bar = layout.itemById("SCALEBAR")
    bar.setTextFormat(text_format(TYPE_SCALE["info"], PALETTE["text"]))


def _legend_style_class():
    from qgis.core import QgsLegendStyle
    return QgsLegendStyle
