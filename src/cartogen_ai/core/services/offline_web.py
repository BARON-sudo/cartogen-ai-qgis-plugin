"""R36 (owner decision 2026-12-26): an HTML dashboard carries its own web libraries, so it opens with no internet connection apart from the map
tiles. Before, every dashboard loaded Leaflet, jQuery, Bootstrap, Font Awesome, the marker plugins, d3 and Chart.js from public CDNs: on an
offline or filtered field laptop the page was blank, and each open told those CDNs which page was being viewed.

`inline_libraries(html)` replaces each `<script src>` and stylesheet `<link>` whose address is in core/web_libraries/manifest.json with the
file's own text, under a comment naming the package, version, licence and the address it replaces. An address that is not in the manifest is
left as it was and returned, so a newer folium that names another file still works online and the caller can say so. Pure apart from reading the
bundled files (cached)."""
import functools
import json
import pathlib
import re

from ..logger import log_event

LIBRARY_DIR = pathlib.Path(__file__).resolve().parent.parent / "web_libraries"
_SCRIPT = re.compile(r'<script\s+src="(https?://[^"]+)"\s*>\s*</script>', re.IGNORECASE)
_LINK = re.compile(r'<link\s+[^>]*href="(https?://[^"]+\.css)"[^>]*/?>', re.IGNORECASE)


@functools.lru_cache(maxsize=1)
def manifest():
    """{cdn address: entry}; {} when the folder is missing or unreadable (the dashboard then loads from the CDNs, as before)."""
    try:
        return json.loads((LIBRARY_DIR / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log_event("web_libraries_unreadable", tag="Tools", error_class=type(exc).__name__, error=True)
        return {}


@functools.lru_cache(maxsize=32)
def _text(file_name):
    return (LIBRARY_DIR / file_name).read_text(encoding="utf-8")


def _header(url, entry):
    # The address is kept in the comment so a reader can see what each block replaces; "*/" cannot appear in an address from the manifest.
    return f"/* {entry['package']} {entry['version']} ({entry['licence']}), bundled by Cartogen AI in place of {url} */\n"


def inline_libraries(html):
    """(html with every known library inlined, sorted list of addresses still loaded from the network)."""
    known = manifest()
    left = set()

    def script(match):
        url = match.group(1)
        entry = known.get(url)
        if entry is None or not entry.get("file", "").endswith(".js"):
            left.add(url)
            return match.group(0)
        body = _text(entry["file"]).replace("</script", "<\\/script")
        return f"<script>{_header(url, entry)}{body}\n</script>"

    def link(match):
        url = match.group(1)
        entry = known.get(url)
        if entry is None or not entry.get("file", "").endswith(".css"):
            left.add(url)
            return match.group(0)
        body = _text(entry["file"]).replace("</style", "<\\/style")
        return f"<style>{_header(url, entry)}{body}\n</style>"

    html = _LINK.sub(link, _SCRIPT.sub(script, html or ""))
    if left:
        log_event("web_libraries_not_bundled", tag="Tools", count=len(left))
    return html, sorted(left)


_BUNDLED_BLOCK = re.compile(r"<(script|style)>/\* [^\n]*bundled by Cartogen AI in place of [^\n]*\*/\n.*?</\1>", re.DOTALL)


def without_bundled(html):
    """The page with the bundled library blocks taken out: the page's own code, for a check that counts what the page itself calls. Pure."""
    return _BUNDLED_BLOCK.sub("", html or "")
