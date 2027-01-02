"""What the result card says (UI-14; dock UI spec, "Result card"). Pure: no Qt.

Every line comes from a checked receipt (core/agent/receipt.py); a fact with no receipt field is left out, and nothing says "verified",
"saved" or a count on the model's say-so. The variant follows the receipt's outcome: Success, Success with warnings, Partial or Failure.
"""
import re

from ..agent import receipt as rc

_VERB = {rc.ADDED_LAYER: "Added to map", rc.EXPORTED_FILE: "Exported", rc.EDITED_LAYER: "Edited", rc.PRINTED_LAYOUT: "Printed",
         rc.ANALYSIS_RESULT: "Result"}
_FAIL_VERB = {rc.ADDED_LAYER: "add", rc.EXPORTED_FILE: "export", rc.EDITED_LAYER: "edit", rc.PRINTED_LAYOUT: "print",
              rc.ANALYSIS_RESULT: "finish"}
TEMP_LINE = "Stored in a temporary folder. It may be removed when the computer restarts."
PROFILE_LINE = "Stored in the QGIS profile folder until you save the project; saving moves it next to the project."
MEMORY_LINE = "Temporary layer, not saved. It is lost when QGIS closes."
# Haiku run 2026-12-28 (C54A): a buffer written next to a project that had unsaved changes, or outside the project folder, got no line at all,
# so the card did not say whether the layer would still be there tomorrow.
UNSAVED_PROJECT_LINE = "Saved to a file in the project folder. Save the project to keep the layer in it."
EXTERNAL_LINE = "Saved to a file outside the project folder. The project points to it there."
MISMATCH_LINE = "This reply doesn't match the tool result below."


def subject(receipt):
    """The layer (with its qualifier) or the file name the card is about. Pure."""
    name = receipt.get("layer_name") or ""
    if name:
        return f"{name} ({receipt['qualifier']})" if receipt.get("qualifier") else name
    path = receipt.get("output_path") or ""
    return path.replace("\\", "/").rsplit("/", 1)[-1] or str(receipt.get("tool") or "")


def variant(receipt):
    """'failure', 'partial', 'warning' or 'success'. A failed check makes it a failure whatever the tool said. Pure."""
    outcome = receipt.get("outcome")
    if outcome == "failed":
        return "failure"
    if outcome in ("partial", "pending"):
        return "partial"
    if receipt.get("warnings") or receipt.get("storage") in ("temp", "profile_folder", "memory") or scope_line(receipt):
        return "warning"
    return "success"


def title(receipt):
    """'Jordan ADM1 · Added to map', or 'Couldn't add Jordan ADM1'. Pure."""
    if variant(receipt) == "failure":
        return f"Couldn't {_FAIL_VERB.get(receipt.get('action'), 'finish')} {subject(receipt)}"
    return f"{subject(receipt)} · {_VERB.get(receipt.get('action'), 'Done')}"


def big_number(receipt):
    """'12 governorates' with the dataset's unit, else '12 features'; None when the receipt has no count. Pure."""
    count = receipt.get("feature_count")
    if count is None:
        return None
    unit = receipt.get("count_unit") or ("feature" if count == 1 else "features")
    return f"{count:,} {unit}"


def scope_line(receipt):
    """'Counted 40 of 212 features: a filter is active.' when a filter or a selection limited the count. Pure."""
    scope = receipt.get("scope") or {}
    total, count = scope.get("unfiltered_total"), receipt.get("feature_count")
    if scope.get("filter_active"):
        return f"Counted {count} of {total} features: a filter is active." if total is not None and count is not None else "A filter is active."
    if scope.get("selection_only"):
        return f"Counted {count} of {total} features: only the selection." if total is not None and count is not None else "Only the selection."
    return ""


def lines(receipt):
    """[(kind, text)] in display order; kind is 'metric', 'plain', 'warning', 'danger' or 'verified'. Only lines whose fields exist. Pure."""
    out = []
    if variant(receipt) == "failure":
        out.append(("danger", str(receipt.get("error") or "It did not finish.")))
        done = receipt.get("done_so_far") or []
        out.extend(("plain", str(d)) for d in done)
        if not done and receipt.get("action") == rc.ADDED_LAYER:
            out.append(("plain", "Nothing was added to your project."))
        return out
    number = big_number(receipt)
    if number:
        out.append(("metric", number))
    key = receipt.get("key_count")
    if isinstance(key, dict) and key.get("count") is not None and key.get("field"):
        out.append(("plain", f"{key['count']} unique {key['field']}"))
    if receipt.get("source"):
        out.append(("plain", "Source: " + receipt["source"] + (f" · {receipt['license']}" if receipt.get("license") else "")))
    if receipt.get("geometry") and receipt.get("crs"):
        out.append(("plain", f"Geometry: {str(receipt['geometry']).lower()} · {receipt['crs']}"))
    checks = receipt.get("checks") or {}
    storage = receipt.get("storage")
    if storage == "project_folder" and checks and all(checks.get(k) for k in ("source_exists", "reopened_ok", "project_saved")):
        out.append(("verified", "Project source: verified & saved"))
    elif storage == "temp":
        out.append(("warning", TEMP_LINE))
    elif storage == "profile_folder":
        out.append(("warning", PROFILE_LINE))
    elif storage == "memory":
        out.append(("warning", MEMORY_LINE))
    elif storage == "project_folder" and checks and not checks.get("project_saved"):
        out.append(("plain", UNSAVED_PROJECT_LINE))
    elif storage == "external" and checks:
        out.append(("plain", EXTERNAL_LINE))
    if receipt.get("output_path") and receipt.get("action") in (rc.EXPORTED_FILE, rc.PRINTED_LAYOUT):
        out.append(("plain", "File: " + receipt["output_path"].replace("\\", "/").rsplit("/", 1)[-1]))
    scope = scope_line(receipt)
    if scope:
        out.append(("warning", scope))
    out.extend(("warning", w) for w in receipt.get("warnings") or [])
    return out


def actions(receipt):
    """The card's buttons, primary first. Zoom and Print never on a failure; exports get Open file and Show in folder. Pure."""
    kind = variant(receipt)
    if kind == "failure":
        return ["Retry", "Details", "Copy error"]
    if kind == "partial":
        return ["Details", "Retry the rest"]
    if receipt.get("action") in (rc.EXPORTED_FILE, rc.PRINTED_LAYOUT):
        return ["Open file", "Show in folder", "Details"]
    return ["Zoom to layer", "Details", "Print map"]


def accessible_name(receipt):
    verb = {"failure": "failed", "partial": "partly done"}.get(variant(receipt), _VERB.get(receipt.get("action"), "done").lower())
    return f"Result: {subject(receipt)} {verb}"


def accessible_description(receipt):
    return ". ".join(text for _kind, text in lines(receipt))


_NUMBER_NOUN = re.compile(r"\b(\d[\d,]*)\s+(features?|rows?|records?|points?|polygons?|lines?|governorates?|districts?|facilities|sites?)\b",
                          re.IGNORECASE)


def reply_contradicts(reply_text, receipt):
    """True when the reply states a feature count that the receipt's checked count contradicts (R17's visible end). Pure."""
    count = receipt.get("feature_count")
    if count is None or not reply_text:
        return False
    stated = {int(m.group(1).replace(",", "")) for m in _NUMBER_NOUN.finditer(reply_text)}
    return bool(stated) and count not in stated


def frozen_html(receipt, tokens):
    """The card as a quiet block in the transcript once a newer message arrives: the title and lines, no buttons (no action from a stale
    card). Pure."""
    from .chat_formatting import escape_plain_text
    kind = variant(receipt)
    edge = {"failure": tokens["danger"], "partial": tokens["warning_edge"], "warning": tokens["warning_edge"]}.get(kind, tokens["teal"])
    colour = {"danger": tokens["danger"], "warning": tokens["warning_text"], "verified": tokens["success"]}
    body = "".join(f'<div style="color:{colour.get(k, tokens["ink"])};{"font-weight:600;" if k == "metric" else ""}">{escape_plain_text(t)}</div>'
                   for k, t in lines(receipt))
    return ('<table border="0" cellspacing="0" cellpadding="0" width="100%" style="margin:8px 0;"><tr>'
            f'<td width="3" style="background-color:{edge};"></td>'
            f'<td style="border:1px solid {tokens["line"]};padding:8px 11px;">'
            f'<div style="font-weight:600;color:{tokens["danger"] if kind == "failure" else tokens["ink"]};">{escape_plain_text(title(receipt))}</div>'
            f'{body}</td></tr></table>')
