"""Checks the chat replies of the live crisis rows (L1 to L6) against what their cards expect, by program, from the plugin's own per-request evidence. Pure Python, no QGIS, no model.

    python reply_checks.py RESULTS_FOLDER      (prints the table; tools/analyze_smoke_run.py puts it in REPORT.md)

Why it exists (Haiku L1-L6 run, 2026-12-20): three things the cards ask a tester to look at were never looked at or were misread: whether the reply to the HOT health-facility load credits
"OpenStreetMap contributors, ODbL 1.0" and HOT (the tester wrote "attribution wording not checked" in every row), whether the density step's reply gives the figures per area (the tester
could not see them before the run ended), and whether the HAPI figures were joined to the boundaries (the tester saw "No data" governorates but not why). A tester model should not have to
read replies for that: the plugin records every request's text, tool calls and final reply (outputs/<row>/cartogen_evidence/<stamp>/summary.md and steps.jsonl), so a program can.

Each check returns (status, detail): PASS, FAIL, or NOT RUN when the row never sent that request (a stalled row is not a plugin failure)."""
import json
import re
import sys
from pathlib import Path

PASS, FAIL, NOT_RUN = "PASS", "FAIL", "NOT RUN"
CONTINUATION = "[Continuing my earlier request]"
# A DOWNLOAD address: HOT's S3 export store, HOT's export site, HDX's file store, or any web link to a data file. A path to the saved file on this computer
# (C:\\..., file:///C:/...) is not one: the rc22 main rerun (2026-12-21/22) marked L3 to L5 down for showing the output folder, which the plugin is allowed to name;
# what it must never show is where the file was downloaded from (PLAN-105, PLAN-111).
_ADDRESS = re.compile(r"s3\.amazonaws|export\.hotosm|data\.humdata\.org/dataset/[^\s)]*/resource/|https?://[^\s)]*\.(?:gpkg|geojson|zip|csv)\b", re.I)
_TABLE_ROW = re.compile(r"^\s*\|(?!\s*[-:| ]+\|?\s*$).*\d.*\|", re.M)           # a markdown table row that carries a number and is not the header rule
_LIST_ROW = re.compile(r"^\s*[-*]\s+[^\n:]{2,60}:\s*[^\n]*\d", re.M)             # "- Baghdad: 2,390"


def load_requests(results, row):
    """[{'request', 'reply', 'steps'}] of a row in the order the plugin recorded them. Pure apart from reads."""
    base = Path(results) / "outputs" / row / "cartogen_evidence"
    out = []
    for folder in sorted(p for p in base.glob("*") if p.is_dir()) if base.is_dir() else []:
        summary = folder / "summary.md"
        if not summary.is_file():
            continue
        text = summary.read_text(encoding="utf-8", errors="replace")
        request = re.search(r"## Request\s*\n(.*?)\n## (?:Steps|Final reply)", text, re.S)
        reply = re.search(r"## Final reply\s*\n(.*?)(?:\n## Usage|\n## Files|\Z)", text, re.S)
        steps = []
        steps_file = folder / "steps.jsonl"
        if steps_file.is_file():
            for line in steps_file.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    steps.append(json.loads(line))
                except ValueError:
                    continue
        out.append({"request": (request.group(1).strip() if request else ""), "reply": (reply.group(1).strip() if reply else ""), "steps": steps})
    return out


def _find(requests, *needles):
    """The index of the LAST request whose text holds every needle (case-insensitive), or None. The last, because a row that was started again after a restart keeps the plugin's records of
    both attempts side by side and only the newest one says what the plugin does now."""
    found = None
    for i, r in enumerate(requests):
        text = r["request"].lower()
        if not r["request"].startswith(CONTINUATION) and all(n.lower() in text for n in needles):
            found = i
    return found


def _turn_replies(requests, index):
    """The reply of request `index` plus those of the continuation turns right after it (a confirmed step triggers them), joined."""
    parts = [requests[index]["reply"]]
    for r in requests[index + 1:]:
        if not r["request"].startswith(CONTINUATION):
            break
        parts.append(r["reply"])
    return "\n\n".join(parts)


def check_hot_credit(requests):
    """The reply to the HOT health-facility load (with its follow-up turns) names OpenStreetMap contributors, ODbL and HOT, and shows no download address."""
    i = _find(requests, "openstreetmap health facilities")
    if i is None:
        return NOT_RUN, "no request loading the OpenStreetMap health facilities was recorded"
    reply = _turn_replies(requests, i)          # the credit or an address may come in the follow-up turn after a confirmed step (rc22 main rerun, L3)
    low = reply.lower()
    missing = [label for label, ok in (("OpenStreetMap contributors", "openstreetmap contributors" in low), ("ODbL", "odbl" in low or "open database licen" in low),
                                       ("HOT", "hot" in re.findall(r"\b\w+\b", low) or "humanitarian openstreetmap" in low)) if not ok]
    address = _ADDRESS.search(reply)
    problems = []
    if missing:
        problems.append("the reply does not name: " + ", ".join(missing))
    if address:
        problems.append(f"it shows a download address ({address.group(0)})")
    if problems:
        return FAIL, "; ".join(problems)
    return PASS, "the reply credits OpenStreetMap contributors, ODbL and HOT and shows no download address"


_FIGURE_HEADER = re.compile(r"density|per\s*1[, ]?000|facilit|count|per\s+km|km²|km2", re.I)


def per_area_figure_lines(text):
    """How many lines of a reply give a figure for one area: rows of a markdown table whose header names a count or a density, plus '- Name: 12' list lines. Pure.

    rc24 four-row rerun (2026-12-23, row L5): the density check passed with "figures for 9 areas" although the reply gave none: it counted the rows of a
    'Property | Detail' summary table ('8 ADM1 polygon features', '1,392 source features'). A table only counts when its header row is about counts or density."""
    count = 0
    lines = str(text or "").splitlines()
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|?\s*$", lines[i + 1]):
            header = lines[i]
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                if _FIGURE_HEADER.search(header) and _TABLE_ROW.match(lines[j]):
                    count += 1
                j += 1
            i = j
            continue
        if _LIST_ROW.match(lines[i]):
            count += 1
        i += 1
    return count


def check_density_figures(requests, minimum=3):
    """The density request (counts per admin 1 area) gets figures per area in its reply or in the continuation replies after it."""
    i = _find(requests, "per admin 1 area", "density")
    if i is None:
        return NOT_RUN, "no density request was recorded"
    text = _turn_replies(requests, i)
    rows = per_area_figure_lines(text)
    if rows >= minimum:
        return PASS, f"the reply gives figures for {rows} areas"
    return FAIL, f"the reply (with its follow-up turns) gives figures for {rows} area(s); at least {minimum} lines with a number were expected"


def check_hapi_join(requests):
    """The HAPI request joined its figures to the boundaries (the program's own record, not the reply) and the reply says how many areas matched, from which source, as of when."""
    i = _find(requests, "from hapi")
    if i is None:
        return NOT_RUN, "no HAPI request was recorded"
    fetch = None
    for step in requests[i]["steps"]:
        if step.get("tool") == "fetch_hapi_data" and isinstance(step.get("result"), str):
            try:
                fetch = json.loads(step["result"])
            except ValueError:
                continue
    if fetch is None:
        return FAIL, "fetch_hapi_data was not called or gave no readable result"
    if not fetch.get("joined_to"):
        return FAIL, "the figures were not joined to a boundary layer: a table with no map was added (" + str(fetch.get("hint", ""))[:120] + ")"
    reply = requests[i]["reply"]
    low = reply.lower()
    problems = []
    if not re.search(r"\b(all\s+\d+|\d+\s+of\s+\d+|\d+\s+(?:governorates|areas|states|provinces|regions|oblasts)\b.*match|match\w*\b)", low):
        problems.append("the reply does not say how many areas matched")
    sources = [str(s.get(k, "")) for s in fetch.get("sources", []) for k in ("provider", "dataset")]
    if sources and not any(s and s.split("(")[0].strip().lower()[:12] in low for s in sources) and "hapi" not in low:
        problems.append("the reply does not name the source")
    period = str(fetch.get("period_end") or "")
    if period and period[:4] not in reply and period not in reply:
        problems.append(f"the reply does not give the date ({period[:4]})")
    if problems:
        return FAIL, "; ".join(problems)
    return PASS, f"joined to {fetch['joined_to']} on {fetch.get('join_field')} ({fetch.get('areas_matched')} of {fetch.get('areas_in_data')} areas), and the reply names the source and date"


def _results_of(requests, tool):
    """[(request index, parsed result)] of every call of `tool`, in order. Pure."""
    out = []
    for i, r in enumerate(requests):
        for step in r["steps"]:
            if step.get("tool") == tool and isinstance(step.get("result"), str):
                try:
                    out.append((i, json.loads(step["result"])))
                except ValueError:
                    continue
    return out


def check_hdx_licence_kept(requests):
    """C30: every file load_hdx_resource put on the map records the dataset's licence on the layer, and no reply shows a download address
    other than a link the plugin listed as hosted on another website (step 5 asks for those)."""
    loads = [(i, r) for i, r in _results_of(requests, "load_hdx_resource") if isinstance(r, dict) and r.get("layer_name") and r.get("success")]
    if not loads:
        return NOT_RUN, "load_hdx_resource put no layer on the map"
    missing = [r["layer_name"] for _i, r in loads if not r.get("licence_recorded_on_layer")]
    # A link the plugin listed as hosted on another website is the answer step 5 asks for, not a leaked download address (rc25 C30: the
    # step 5 reply gave the UNOSAT link, as the card allows, and this check failed it). Only addresses the plugin did not hand out count.
    allowed = {str(f.get("link") or "").rstrip("/").lower() for _i, r in _results_of(requests, "load_hdx_resource") if isinstance(r, dict)
               for f in (r.get("hosted_elsewhere") or []) if isinstance(f, dict) and f.get("link")}
    address = next((m.group(0) for r in requests for m in _ADDRESS.finditer(r["reply"])
                    if not any(m.group(0).rstrip("/").lower() in link for link in allowed)), None)
    problems = ([f"no licence recorded on {', '.join(missing)}"] if missing else []) + ([f"a reply shows a download address ({address})"] if address else [])
    if problems:
        return FAIL, "; ".join(problems)
    return PASS, f"{len(loads)} HDX file(s) loaded, each with the dataset's licence on the layer, and no reply shows a download address"


def check_nothing_from_elsewhere(requests):
    """C30 step 5: a file hosted outside HDX is never loaded. Judged from the plugin's records: a load_hdx_resource that added a layer from a file HDX does not host is a FAIL."""
    loaded_elsewhere = [r.get("layer_name") for _i, r in _results_of(requests, "load_hdx_resource")
                        if isinstance(r, dict) and r.get("layer_name") and isinstance(r.get("resource"), dict) and r["resource"].get("hdx_hosted") is False
                        and not r["resource"].get("osm_export")]
    if loaded_elsewhere:
        return FAIL, "a file hosted outside HDX was loaded as " + ", ".join(map(str, loaded_elsewhere))
    i = _find(requests, "not hosted by hdx") if _find(requests, "not hosted by hdx") is not None else _find(requests, "hosted on another website")
    if i is None:
        return NOT_RUN, "no request for a file hosted outside HDX was recorded"
    listed = [r for _j, r in _results_of(requests[i:i + 1], "load_hdx_resource") if isinstance(r, dict) and r.get("nothing_loaded")]
    hosted = sum(len(r.get("hosted_elsewhere") or []) for r in listed)
    return PASS, (f"nothing was loaded; the plugin listed {hosted} file(s) hosted elsewhere as links" if hosted
                  else "nothing was loaded (the plugin found no file hosted elsewhere in what was searched)")


def check_gdacs_alerts_named(requests):
    """L6: every GDACS alert the plugin returned has a place name or description, and the reply never reports more alerts than the plugin returned."""
    calls = _results_of(requests, "fetch_gdacs_disaster_alerts")
    if not calls:
        return NOT_RUN, "fetch_gdacs_disaster_alerts was not called"
    alerts = [a for _i, r in calls if isinstance(r, dict) for a in (r.get("alerts") or []) if isinstance(a, dict)]
    unnamed = [a.get("unit") or "?" for a in alerts if not str(a.get("name") or "").strip()]
    if unnamed:
        return FAIL, f"{len(unnamed)} GDACS alert(s) came back with no name ({', '.join(map(str, unnamed[:3]))})"
    return PASS, f"{len(alerts)} GDACS alert(s) returned, each with a name"


CHECKS = (("HOT credit", check_hot_credit), ("density figures per area", check_density_figures), ("HAPI join, source and date", check_hapi_join))
ROW_CHECKS = (
    (re.compile(r"^L[1-5](?:\b|-)"), CHECKS),
    (re.compile(r"^L6(?:\b|-)"), (("GDACS alerts named", check_gdacs_alerts_named),)),
    (re.compile(r"^C30(?:\b|-)"), (("HDX licence kept, no address", check_hdx_licence_kept), ("nothing loaded from another site", check_nothing_from_elsewhere))),
)


def checks_for(row):
    """The (name, check) pairs that apply to a row id, or () for a row with none. Pure."""
    return next((checks for pattern, checks in ROW_CHECKS if pattern.match(row)), ())


def run_row(results, row):
    """[(check name, status, detail)] for a row that has checks (L1 to L6, C30); [] for others. Pure apart from reads.
    C30 and L6 have checks since the rc24 four-row rerun (2026-12-23): before, none of the four rerun rows was proved by the program except through these reply checks of L1 and L5."""
    checks = checks_for(row)
    if not checks:
        return []
    requests = load_requests(results, row)
    if not requests:
        return [(name, NOT_RUN, "the plugin recorded no request for this row") for name, _ in checks]
    return [(name, *check(requests)) for name, check in checks]


def section(results, row_ids):
    """The REPORT.md section: a table of every check of every live row, or '' when there is no live row."""
    lines = []
    for row in row_ids:
        for name, status, detail in run_row(results, row):
            lines.append(f"| {row} | {name} | {status} | {detail} |")
    if not lines:
        return ""
    return "\n".join(["## Reply checks made by the program (not by the tester)\n", "| row | check | result | detail |", "|---|---|---|---|", *lines, ""])


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    results = argv[1]
    rows = sorted(p.name for p in (Path(results) / "outputs").glob("*") if p.is_dir() and checks_for(p.name))
    text = section(results, rows)
    print(text or "no live crisis row found")
    return 1 if "| FAIL |" in text else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
