"""Finds where a smoke-run card says something the code, the fixtures or the tool list no longer (or never) match, so the next hand-test run does not fail on the card itself.

Why (2026-12-15 run, about a third of the Partial and Fail rows): the card told the tester to look for a 'Not built yet' line the screen no longer had (R1), named a heading that was
not there (A2), pointed at a layer the start state lacked (B5, B6) or a file the row never writes (W9: layers.txt). Cards are prose that someone edits by hand; the plugin's text
changes under them. Three mechanical checks, each against the real source of truth:

  quotes  a 'quoted phrase' of 5 or more characters must appear in the plugin source (src/) -- screen text, replies and log events all live there;
  names   a snake_case token must be a registered tool, an identifier in src/, a fixture file, or a layer of the shipped GeoPackages;
  layers  a smoke_* token must be a layer of the shipped GeoPackages or a fixture file name (outputs a row creates are listed in the baseline).

A card quoting words the MODEL will say, or text the tester must type, can never resolve, so those are recorded once in tests/fixtures/smoke_card_drift_baseline.json. The test fails
only for something NEW: a card edit that quotes text that is not in the code, or a code edit that removes text a card still quotes (the baseline cannot hide that: the pair was resolved
when the baseline was made). Refresh with `python tools/smoke_card_drift.py --update` after you have read what is new. Pure apart from reading files."""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
BASELINE = REPO / "tests" / "fixtures" / "smoke_card_drift_baseline.json"
_QUOTE = re.compile(r"'([^'\n]{5,80})'|\"([^\"\n]{5,80})\"")
_TOKEN = re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")
_FIELDS = ("starts_from", "do", "expect", "pass_if")


def _norm(text):
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def source_text():
    """All plugin source, lower-cased and whitespace-collapsed, plus the set of its identifiers. Pure apart from reading files."""
    chunks = [p.read_text(encoding="utf-8", errors="replace") for suffix in ("*.py", "*.json", "*.html", "*.md") for p in (REPO / "src").rglob(suffix)]       # persona labels live in .json
    blob = "\n".join(chunks)
    return _norm(blob), set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", blob))


def fixture_names():
    """Layer names of the shipped GeoPackages and the stems and names of every shipped input file."""
    names = set()
    inputs = REPO / "docs" / "release_smoke_assets" / "inputs"
    for gpkg in inputs.glob("*.gpkg"):
        con = sqlite3.connect(str(gpkg))
        try:
            names.update(r[0] for r in con.execute("select table_name from gpkg_contents"))
        finally:
            con.close()
    for folder in (inputs, REPO / "docs" / "hand_test_v2_inputs"):
        for path in folder.iterdir():
            names.update({path.name, path.stem, path.name.split(".")[0]})
    import make_full_smoke_fixtures as fx
    for name in fx.FILES:
        names.update({name, Path(name).stem})
    return names


def tool_names():
    return set(json.loads((REPO / "tests" / "fixtures" / "tool_schema_snapshot.json").read_text(encoding="utf-8")))


def cards():
    import build_full_smoke as full
    import smoke_cards as sc
    return sc.make_cards(full.all_rows())


def findings():
    """{"quotes": [...], "names": [...], "layers": [...]} of 'row|text' strings that do not resolve. Sorted. Pure apart from reading files."""
    blob, idents = source_text()
    fixtures, tools = fixture_names(), tool_names()
    out = {"quotes": set(), "names": set(), "layers": set()}
    for card in cards():
        body = " ".join(str(card.get(k, "")) for k in _FIELDS)
        for m in _QUOTE.finditer(body):
            phrase = (m.group(1) or m.group(2)).strip()
            if _norm(phrase) not in blob:
                out["quotes"].add(f"{card['id']}|{phrase}")
        for token in set(_TOKEN.findall(body)):
            if token.startswith("smoke_"):
                if token not in fixtures:
                    out["layers"].add(f"{card['id']}|{token}")
            elif token not in tools and token not in idents and token not in fixtures:
                out["names"].add(f"{card['id']}|{token}")
    return {k: sorted(v) for k, v in out.items()}


def new_findings(found=None):
    base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else {}
    found = found or findings()
    return {k: [x for x in v if x not in set(base.get(k, []))] for k, v in found.items()}


def main(argv):
    found = findings()
    if "--update" in argv:
        BASELINE.write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("baseline written:", {k: len(v) for k, v in found.items()})
        return 0
    fresh = new_findings(found)
    for kind, items in fresh.items():
        for item in items:
            print(f"{kind}: {item}")
    return 1 if any(fresh.values()) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
