"""Make a model-written filter safe for a layer's data-source (provider) filter.

Why: `run_query` and `set_layer_filter` hand the text to `QgsVectorLayer.setSubsetString`, which is the DATA SOURCE's own SQL, not a
QGIS expression. A model writes QGIS syntax, and a bare TRUE / FALSE is common in it (`"name" IS NOT NULL AND TRUE`). OGR SQL (GeoJSON,
Shapefile, GeoPackage via OGR) has no boolean literal, so it reads TRUE as a field name and QGIS shows the red bar
`Layer smoke_clinics: OGR[3] error 1: "TRUE" not recognised as an available field.` (rc21 hand run, card C27, 2026-12-18). Rewriting the
bare words to 1 / 0 means the same thing in every SQL dialect used here. Quoted text ('TRUE' as a string value, "TRUE" as a real field
name) is left alone, so a layer that really has a field called TRUE keeps working.

Pure Python, no QGIS."""
import re

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def sql_safe_booleans(text):
    """`text` with each bare TRUE / FALSE (any case, outside quotes) replaced by 1 / 0."""
    s = str(text or "")
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c in ("'", '"'):
            j = i + 1
            while j < n:
                if s[j] == c:
                    if j + 1 < n and s[j + 1] == c:     # doubled quote = escaped quote
                        j += 2
                        continue
                    break
                j += 1
            out.append(s[i:j + 1])
            i = j + 1
        elif c.isalpha() or c == "_":
            m = _WORD.match(s, i)
            word = m.group(0)
            prev = s[i - 1] if i else ""
            low = word.lower()
            out.append(("1" if low == "true" else "0") if low in ("true", "false") and prev != "." else word)
            i = m.end()
        else:
            out.append(c)
            i += 1
    return "".join(out)
