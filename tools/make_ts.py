#!/usr/bin/env python3
"""Writes i18n/cartogen_ai.ts, the Qt Linguist source catalogue, from the translatable strings in the code. Standard library only.

    python tools/make_ts.py            rewrite i18n/cartogen_ai.ts
    python tools/make_ts.py --check    exit 1 when the file is out of date (tests/test_i18n.py runs the same check)

A string is translatable when it is the second argument of `QCoreApplication.translate("Context", "text")` or the argument of `self.tr("text")`
(context: the enclosing class; `CartogenAi` in plugin_main.py keeps its own). Existing translations in the file are kept when their source text is
unchanged. Translators open the .ts in Qt Linguist, and `lrelease i18n/cartogen_ai.ts` produces the .qm the plugin loads (see i18n/README.md)."""
import ast
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
TS = ROOT / "i18n" / "cartogen_ai.ts"
SOURCES = [ROOT / "plugin_main.py", *sorted((ROOT / "src" / "cartogen_ai").rglob("*.py"))]


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def collect():
    """{context: {source text: first 'file:line'}}, in file order."""
    found = {}
    for path in SOURCES:
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for cls in [*reversed([n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]), tree]:
            owner = cls if isinstance(cls, ast.ClassDef) else None
            for node in ast.walk(cls):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                context = source = None
                if node.func.attr == "translate" and len(node.args) >= 2 and _text(node.args[0]) and _text(node.args[1]):
                    context, source = _text(node.args[0]), _text(node.args[1])
                elif node.func.attr == "tr" and isinstance(node.func.value, ast.Name) and node.func.value.id == "self" and node.args and _text(node.args[0]):
                    context, source = (owner.name if owner else None), _text(node.args[0])
                if context and source:
                    found.setdefault(context, {}).setdefault(source, f"{rel}:{node.lineno}")
    return found


def render(found, translations=None):
    translations = translations or {}
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<!DOCTYPE TS>", '<TS version="2.1" language="en" sourcelanguage="en">']
    for context in sorted(found):
        out += ["<context>", f"    <name>{escape(context)}</name>"]
        for source in sorted(found[context]):
            filename, line = found[context][source].rsplit(":", 1)
            kept = translations.get((context, source), "")
            state = "" if kept else ' type="unfinished"'
            out += ["    <message>", f'        <location filename="../{filename}" line="{line}"/>', f"        <source>{escape(source)}</source>",
                    f"        <translation{state}>{escape(kept)}</translation>", "    </message>"]
        out.append("</context>")
    out.append("</TS>")
    return "\n".join(out) + "\n"


def existing_translations():
    """{(context, source): translation} already written in the file, so a rerun never loses a translator's work."""
    if not TS.exists():
        return {}
    from xml.etree import ElementTree
    kept = {}
    root = ElementTree.parse(TS).getroot()  # noqa: S314 -- the catalogue in this repository, written by this script
    for ctx in root.findall("context"):
        for msg in ctx.findall("message"):
            tr = msg.find("translation")
            if tr is not None and tr.text and tr.get("type") != "unfinished":
                kept[(ctx.findtext("name"), msg.findtext("source"))] = tr.text
    return kept


def main(argv):
    text = render(collect(), existing_translations())
    if "--check" in argv:
        if not TS.exists() or TS.read_text(encoding="utf-8") != text:
            print("i18n/cartogen_ai.ts is out of date: run python tools/make_ts.py", file=sys.stderr)
            return 1
        return 0
    TS.parent.mkdir(exist_ok=True)
    TS.write_text(text, encoding="utf-8")
    print(f"wrote {TS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
