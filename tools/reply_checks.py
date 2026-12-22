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


def check_density_figures(requests, minimum=3):
    """The density request (counts per admin 1 area) gets figures per area in its reply or in the continuation replies after it."""
    i = _find(requests, "per admin 1 area", "density")
    if i is None:
        return NOT_RUN, "no density request was recorded"
    text = _turn_replies(requests, i)
    rows = len(_TABLE_ROW.findall(text)) + len(_LIST_ROW.findall(text))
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


CHECKS = (("HOT credit", check_hot_credit), ("density figures per area", check_density_figures), ("HAPI join, source and date", check_hapi_join))


def run_row(results, row):
    """[(check name, status, detail)] for a live crisis row (an id starting with L1..L5); [] for others. Pure apart from reads."""
    if not re.match(r"^L[1-5]\b|^L[1-5]-", row):
        return []
    requests = load_requests(results, row)
    if not requests:
        return [(name, NOT_RUN, "the plugin recorded no request for this row") for name, _ in CHECKS]
    return [(name, *check(requests)) for name, check in CHECKS]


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
    rows = sorted(p.name for p in (Path(results) / "outputs").glob("L*") if p.is_dir())
    text = section(results, rows)
    print(text or "no live crisis row found")
    return 1 if "| FAIL |" in text else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
