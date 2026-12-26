"""Left-to-right runs inside right-to-left text (UI-19; dock UI spec, "Right-to-left and Arabic", Mixed text). Pure: no Qt.

In an Arabic sentence the bidi algorithm can reorder the parts of "Jordan_ADM1.gpkg", "EPSG:4326" or "12.5 km" (the dot, colon and
number move to the other side). Wrapping each such run in a left-to-right isolate (U+2066 ... U+2069) keeps it in its own order. Only used
for right-to-left text, so English text and anything copied from it carry no invisible characters.
"""
import re

LRI, PDI = "\u2066", "\u2069"
_EXTENSIONS = ("gpkg", "shp", "geojson", "json", "csv", "tif", "tiff", "vrt", "pdf", "png", "jpg", "svg", "html", "qgz", "qgs", "xlsx",
               "xls", "kml", "kmz", "gml", "zip", "parquet", "fgb", "txt", "py", "md", "docx")
_LTR_RUN = re.compile(
    r"[A-Za-z0-9_\-.()]+\.(?:" + "|".join(_EXTENSIONS) + r")\b"          # a file name
    r"|\b(?:EPSG|ESRI|IGNF|OGC|CRS|WKT):[A-Za-z0-9.]+"                    # a CRS code
    r"|\b\d[\d,.]*\s?(?:km²|km2|km|m²|m2|m|ha|mm|cm|px|pt|KB|MB|GB|%|°)(?![A-Za-z])"   # a number with a unit
    r"|https?://\S+",                                                     # an address
    re.IGNORECASE)


def isolate_ltr(text):
    """`text` with each file name, CRS code, number with a unit and web address wrapped in a left-to-right isolate. Runs already wrapped
    are left as they are. Pure."""
    text = str(text or "")
    if LRI in text:
        return text
    return _LTR_RUN.sub(lambda m: LRI + m.group(0) + PDI, text)


def strip_isolates(text):
    """The text without isolates (for a copy to the clipboard). Pure."""
    return str(text or "").replace(LRI, "").replace(PDI, "")


def leading_side(right_to_left):
    """'right' in right-to-left chrome, else 'left': the side a card's coloured edge sits on (Qt style sheets do not mirror)."""
    return "right" if right_to_left else "left"
