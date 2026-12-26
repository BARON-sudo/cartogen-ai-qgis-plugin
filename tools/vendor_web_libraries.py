"""R36 (owner decision 2026-12-26, "yes"): builds src/cartogen_ai/core/web_libraries/, the copies of the web libraries an HTML dashboard loads, so a
dashboard opens with no internet connection apart from its map tiles.

    python3 tools/vendor_web_libraries.py          # downloads from the npm registry (and one GitHub tag) and rewrites the folder

Each library is the exact version folium (and the plugin's own pages) name on a CDN. CSS images and fonts are turned into data: URLs, so each
file stands alone and can be put inside a dashboard (services/offline_web.py). Font Awesome keeps only its woff2 fonts, which every current
browser reads. manifest.json maps each CDN address to its file with the package, version and licence; LICENSES/ holds each licence text. The
SHA-256 of each file goes to tests/fixtures/web_libraries_sha256.json, not into the plugin: plugins.qgis.org's secret scan lists every long hex
string it finds. tests/test_phase6b_owner_choices.py checks the files against both."""
import base64
import hashlib
import io
import json
import pathlib
import re
import sys
import tarfile
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "cartogen_ai" / "core" / "web_libraries"
HASHES = ROOT / "tests" / "fixtures" / "web_libraries_sha256.json"
NPM = "https://registry.npmjs.org/{name}/-/{base}-{version}.tgz"
MIME = {".png": "image/png", ".woff2": "font/woff2"}

# (package, version, licence, tarball url, top folder in the tarball, licence file, [(cdn url, file in tarball, output name)])
LIBRARIES = [
    ("leaflet", "1.9.4", "BSD-2-Clause", None, "package", "LICENSE", [
        ("https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js", "dist/leaflet.js", "leaflet-1.9.4.js"),
        ("https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css", "dist/leaflet.css", "leaflet-1.9.4.css")]),
    # folium 0.18 to 0.20 (what Python 3.10 installs, and what many QGIS installs still have) name Leaflet 1.9.3.
    ("leaflet", "1.9.3", "BSD-2-Clause", None, "package", "LICENSE", [
        ("https://cdn.jsdelivr.net/npm/leaflet@1.9.3/dist/leaflet.js", "dist/leaflet.js", "leaflet-1.9.3.js"),
        ("https://cdn.jsdelivr.net/npm/leaflet@1.9.3/dist/leaflet.css", "dist/leaflet.css", "leaflet-1.9.3.css")]),
    ("jquery", "3.7.1", "MIT", None, "package", "LICENSE.txt", [
        ("https://code.jquery.com/jquery-3.7.1.min.js", "dist/jquery.min.js", "jquery-3.7.1.min.js")]),
    ("bootstrap", "5.2.2", "MIT", None, "package", "LICENSE", [
        ("https://cdn.jsdelivr.net/npm/bootstrap@5.2.2/dist/js/bootstrap.bundle.min.js", "dist/js/bootstrap.bundle.min.js", "bootstrap-5.2.2.bundle.min.js"),
        ("https://cdn.jsdelivr.net/npm/bootstrap@5.2.2/dist/css/bootstrap.min.css", "dist/css/bootstrap.min.css", "bootstrap-5.2.2.min.css")]),
    ("@fortawesome/fontawesome-free", "6.2.0", "CC-BY-4.0 (icons), OFL-1.1 (fonts), MIT (code)", None, "package", "LICENSE.txt", [
        ("https://cdn.jsdelivr.net/npm/@fortawesome/fontawesome-free@6.2.0/css/all.min.css", "css/all.min.css", "fontawesome-free-6.2.0.all.min.css")]),
    ("Leaflet.awesome-markers", "2.0.2", "MIT",
     "https://codeload.github.com/lennardv2/Leaflet.awesome-markers/tar.gz/refs/tags/v2.0.2", "Leaflet.awesome-markers-2.0.2", "LICENSE", [
        ("https://cdnjs.cloudflare.com/ajax/libs/Leaflet.awesome-markers/2.0.2/leaflet.awesome-markers.js", "dist/leaflet.awesome-markers.js",
         "leaflet.awesome-markers-2.0.2.js"),
        ("https://cdnjs.cloudflare.com/ajax/libs/Leaflet.awesome-markers/2.0.2/leaflet.awesome-markers.css", "dist/leaflet.awesome-markers.css",
         "leaflet.awesome-markers-2.0.2.css")]),
    ("leaflet.markercluster", "1.5.3", "MIT", None, "package", "MIT-LICENCE.txt", [
        ("https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/leaflet.markercluster.js", "dist/leaflet.markercluster.js",
         "leaflet.markercluster-1.5.3.js"),
        ("https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/MarkerCluster.css", "dist/MarkerCluster.css", "MarkerCluster-1.5.3.css"),
        ("https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/MarkerCluster.Default.css", "dist/MarkerCluster.Default.css",
         "MarkerCluster.Default-1.5.3.css")]),
    ("d3", "3.5.5", "BSD-3-Clause", None, "package", "LICENSE", [
        ("https://cdnjs.cloudflare.com/ajax/libs/d3/3.5.5/d3.min.js", "d3.min.js", "d3-3.5.5.min.js")]),
    ("chart.js", "4.5.1", "MIT", None, "package", "LICENSE.md", [
        ("https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.5.1/chart.umd.min.js", "dist/chart.umd.min.js", "chart.js-4.5.1.umd.min.js")]),
]
# folium's own small stylesheet, from the installed folium package (MIT); its CDN address points at the folium repository.
# folium 0.18 to 0.20 load netdna's bootstrap-glyphicons.css, a full Bootstrap 3 base stylesheet that leaked onto the page (folium GH-1820);
# folium 1.0 replaced it with its own glyph-only stylesheet. That one is bundled for the old address, with the Bootstrap 3.3.7 woff2 font inside.
GLYPHICONS_URL = "https://netdna.bootstrapcdn.com/bootstrap/3.0.0/css/bootstrap-glyphicons.css"
BOOTSTRAP3 = "https://registry.npmjs.org/bootstrap/-/bootstrap-3.3.7.tgz"
FOLIUM_ROTATE_URL = "https://cdn.jsdelivr.net/gh/python-visualization/folium/folium/templates/leaflet.awesome.rotate.min.css"


def _download(url):
    if not url.startswith("https://"):
        raise ValueError(url)
    with urllib.request.urlopen(url, timeout=60) as response:      # noqa: S310  # nosec B310: fixed https addresses above
        return response.read()


def _files(tar_bytes, top):
    out = {}
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tar:
        for member in tar.getmembers():
            if member.isfile() and member.name.startswith(top + "/"):
                data = tar.extractfile(member).read()
                if member.name.endswith((".js", ".css", ".txt", ".md")) or "LICENSE" in member.name or "LICENCE" in member.name:
                    data = data.replace(b"\r\n", b"\n")      # the repository stores text with LF line ends (.gitattributes)
                out[member.name[len(top) + 1:]] = data
    return out


def _inline_urls(css, base, files):
    """CSS with each relative url(...) of an image or a woff2 font replaced by a data: URL; truetype fallbacks are dropped."""
    css = re.sub(r',\s*url\([^)]*\.ttf\)\s*format\(["\']truetype["\']\)', "", css)

    def replace(match):
        target = match.group(1).strip("'\"")
        if target.startswith(("data:", "#")):
            return match.group(0)
        path = str(pathlib.PurePosixPath(base).parent / target)
        parts = []
        for part in path.split("/"):
            if part == "..":
                parts.pop()
            elif part not in ("", "."):
                parts.append(part)
        data = files["/".join(parts)]
        return f"url(data:{MIME[pathlib.PurePosixPath(target).suffix]};base64,{base64.b64encode(data).decode('ascii')})"
    return re.sub(r"url\(([^)]*)\)", replace, css)


def _default_icon_lines(files):
    """Leaflet finds its default marker pictures from the address of leaflet.css; inlined, there is none, and markers showed a broken image."""
    def uri(name):
        return "data:image/png;base64," + base64.b64encode(files["dist/images/" + name]).decode("ascii")
    return ("\n/* Cartogen AI: default marker icons for an inlined page */\nL.Icon.Default.imagePath = \"\";\nL.Icon.Default.mergeOptions({"
            f'iconUrl: "{uri("marker-icon.png")}", iconRetinaUrl: "{uri("marker-icon-2x.png")}", shadowUrl: "{uri("marker-shadow.png")}"}});\n'
            ).encode("ascii")


def build():
    import folium
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "LICENSES").mkdir(exist_ok=True)
    for folder in (OUT, OUT / "LICENSES"):
        for old in folder.iterdir():
            if old.is_file():
                old.unlink()
    manifest = {}
    for name, version, licence, tarball, top, licence_file, entries in LIBRARIES:
        url = tarball or NPM.format(name=name, base=name.split("/")[-1], version=version)
        files = _files(_download(url), top)
        licence_path = OUT / "LICENSES" / (name.replace("/", "_").lstrip("@") + ".txt")
        if not licence_path.exists():          # Leaflet 1.9.4 comes first; its licence text (copyright to 2023) is the one kept
            licence_path.write_bytes(files[licence_file])
        for cdn, source, target in entries:
            data = files[source]
            note = None
            if target.endswith(".css"):
                data = _inline_urls(data.decode("utf-8"), source, files).encode("utf-8")
            if target.startswith("leaflet-1.9.") and target.endswith(".js"):
                data += _default_icon_lines(files)
                note = "default marker icons appended as data: URLs (Leaflet looks for them next to its stylesheet, which an inlined page has not got)"
            (OUT / target).write_bytes(data)
            manifest[cdn] = {"file": target, "package": name, "version": version, "licence": licence, "source": url, **({"note": note} if note else {})}
    rotate = (pathlib.Path(folium.__file__).parent / "templates" / "leaflet.awesome.rotate.css").read_bytes().replace(b"\r\n", b"\n")
    (OUT / "leaflet.awesome.rotate.css").write_bytes(rotate)
    manifest[FOLIUM_ROTATE_URL] = {"file": "leaflet.awesome.rotate.css", "package": "folium", "version": folium.__version__, "licence": "MIT",
                                   "source": "folium/templates/leaflet.awesome.rotate.css"}
    b3 = _files(_download(BOOTSTRAP3), "package")
    (OUT / "LICENSES" / "bootstrap-glyphicons.txt").write_bytes(b3["LICENSE"])
    font = "url(data:font/woff2;base64," + base64.b64encode(b3["fonts/glyphicons-halflings-regular.woff2"]).decode("ascii") + ") format('woff2')"
    glyph = (pathlib.Path(folium.__file__).parent / "templates" / "glyphicons.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    glyph = re.sub(r"@font-face\{font-family:'Glyphicons Halflings';[^}]*\}", "@font-face{font-family:'Glyphicons Halflings';src:" + font + ";}", glyph)
    if "jsdelivr" in glyph:
        raise RuntimeError("glyphicons.css still names a CDN")
    (OUT / "glyphicons-halflings.css").write_text(glyph, encoding="utf-8")
    manifest[GLYPHICONS_URL] = {"file": "glyphicons-halflings.css", "package": "bootstrap-glyphicons", "version": "3.3.7 (font), folium " + folium.__version__ + " (rules)",
                                "licence": "MIT", "source": BOOTSTRAP3 + " and folium/templates/glyphicons.css",
                                "note": "folium's glyph-only replacement (GH-1820) for the full Bootstrap 3 stylesheet at this address"}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    hashes = {entry["file"]: hashlib.sha256((OUT / entry["file"]).read_bytes()).hexdigest() for entry in manifest.values()}
    HASHES.write_text(json.dumps(hashes, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    built = build()
    total = sum((OUT / v["file"]).stat().st_size for v in built.values())
    print(f"{len(built)} files, {total / 1e6:.2f} MB in {OUT.relative_to(ROOT)}")
    sys.exit(0)
