"""What the confirmation and privacy cards say (UI-10, UI-11; dock UI spec, "Confirmation card and privacy card"). Pure: no Qt.

Every fact on a card comes from the pending tool call (task["pending_tool"], task["pending_args"]) and the gate's own rationale, never from the
model's prose. The primary button names the act itself ("Overwrite file", "Delete 14 features"); "Apply edit", "Confirm" and "Review &
apply" are retired because each reads as a step before the act. A row whose value is not in the pending arguments is left out.
"""
import datetime
import re

from .chat_formatting import friendly_tool_name

_DELETE_TOOLS = ("delete", "remove_layer", "remove_features", "drop_")
_SCRIPT_TOOLS = ("execute_pyqgis_script", "run_script", "run_model_script")
_PROJECT_SAVE_TOOLS = ("save_project", "save_project_as")
_PUBLISH_OVERRIDE_KEYS = ("override_checks", "publish_anyway", "skip_checks", "override_qa")
_FILE_KEYS = ("output_path", "output_file", "file_path", "path", "destination", "filename")
_LAYER_KEYS = ("layer_name", "input_layer", "layer", "target_layer")
_COUNT_KEYS = ("feature_count", "count", "n_features", "expected_count")


def _first(args, keys):
    for key in keys:
        value = args.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _count(args):
    value = _first(args, _COUNT_KEYS)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    ids = args.get("feature_ids") or args.get("fids")
    return len(ids) if isinstance(ids, (list, tuple)) else None


def card_kind(task):
    """'privacy' for a decision to let data leave the machine, 'confirm' for everything else. Pure."""
    return "privacy" if task.get("egress_override") else "confirm"


def confirm_label(task):
    """The primary button's label: a verb and its object, from the pending call. Pure."""
    if task.get("egress_override"):
        return "Send to cloud once"
    tool = str(task.get("pending_tool") or "").lower()
    args = task.get("pending_args") or {}
    count = _count(args)
    if any(key in args and args.get(key) for key in _PUBLISH_OVERRIDE_KEYS):
        return "Publish anyway"
    if tool in _SCRIPT_TOOLS or "script" in tool:
        return "Run script"
    if tool in _PROJECT_SAVE_TOOLS:
        return "Replace project file"
    if any(tool.startswith(p) or p in tool for p in _DELETE_TOOLS):
        if "layer" in tool and "feature" not in tool:
            return "Delete layer"
        return f"Delete {count} features" if count is not None else "Delete features"
    if "export" in tool or "save_layer" in tool or (_first(args, _FILE_KEYS) and args.get("overwrite")):
        return "Overwrite file"
    if tool == "field_calculator" or "calculate" in tool or "update" in tool:
        if args.get("new_field") and not args.get("overwrite"):
            return "Add field"
        return f"Update {count} features" if count is not None else "Update features"
    if "add_field" in tool:
        return "Add field"
    if task.get("is_destructive") is False and any(w in tool for w in ("download", "fetch", "load", "import", "stac")):
        return "Download layer"
    return "Apply change"


def confirm_style(task):
    """'warning' (privacy, amber), 'accent' (adds something and changes nothing) or 'danger' (everything that overwrites or removes). Pure."""
    if task.get("egress_override"):
        return "warning"
    label = confirm_label(task)
    if label in ("Add field", "Download layer") or (task.get("is_destructive") is False and label == "Apply change"):
        return "accent"
    return "danger"


def card_rows(task, where=None, qualifier=None):
    """[(label, value)] for the card body, only for values present in the pending call. `where` is the provider's host for a privacy card;
    `qualifier` the duplicate-name qualifier of the layer when the context row knows it. Pure."""
    args = task.get("pending_args") or {}
    rows = [("Action", friendly_tool_name(task.get("pending_tool") or "") or "—")]
    layer = _first(args, _LAYER_KEYS)
    if isinstance(layer, str):
        rows.append(("Layer", f"{layer} ({qualifier})" if qualifier else layer))
    path = _first(args, _FILE_KEYS)
    if isinstance(path, str):
        rows.append(("File", path.replace("\\", "/").rsplit("/", 1)[-1]))
    if args.get("new_field"):
        rows.append(("Field", str(args["new_field"])))
    if args.get("selected_only") or args.get("only_selected"):
        rows.append(("Scope", "Selected features only"))
    elif args.get("expression") or args.get("filter") or args.get("where"):
        rows.append(("Scope", "Features matching the filter"))
    count = _count(args)
    if count is not None and not any(r[0] == "Scope" for r in rows):
        rows.append(("Scope", f"{count} features"))
    if where:
        rows.append(("Where", where))
    return rows


def card_sentence(task):
    """The one sentence under the heading: the gate's own rationale (written by the tool or the egress gate, never the model). Pure."""
    rationale = str(task.get("rationale") or "").strip()
    if rationale:
        return rationale
    if task.get("egress_override"):
        return "This step would send layer data to the cloud model."
    return "This step changes data. Nothing runs until you press the button."


def footer_text(task):
    """The reassurance line under the buttons. Pure."""
    if task.get("egress_override"):
        return "Nothing has been sent. Typing confirm does not approve this; only the button does."
    if task.get("is_destructive") is False:
        return "Nothing has been changed yet. You can also type confirm."
    return "No changes have been made. Nothing is overwritten or removed until you press the button. You can also type confirm."


def _parse(iso):
    try:
        moment = datetime.datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def expires_at(task, max_age_seconds):
    """When the card stops being usable (aware datetime), or None when the task has no time. Pure."""
    moment = _parse(task.get("updated_at"))
    return moment + datetime.timedelta(seconds=max_age_seconds) if moment else None


def expiry_text(task, max_age_seconds, tz=None):
    """'Expires at 14:32' in local time, or '' when unknown. Pure apart from the local time zone when `tz` is not given."""
    when = expires_at(task, max_age_seconds)
    if when is None:
        return ""
    local = when.astimezone(tz) if tz else when.astimezone()
    return f"Expires at {local:%H:%M}"


def is_expired(task, max_age_seconds, now=None):
    """True once the card's time is up. A task with no time never expires here (the typed path still checks). Pure."""
    when = expires_at(task, max_age_seconds)
    if when is None:
        return False
    return (now or datetime.datetime.now(datetime.timezone.utc)) > when


def chosen_line(label, when=None):
    """'You chose Overwrite file at 14:22': what the card shrinks to after a press. Pure."""
    moment = when or datetime.datetime.now()
    return f"You chose {label} at {moment:%H:%M}"


CANCELLED = "Cancelled. Nothing was changed."
CANCELLED_NEW_REQUEST = "Cancelled: you sent a new request."
CANCELLED_REPLACED = "Cancelled: replaced by a newer request."
EXPIRED = "Expired. Ask again to redo this step."
RETIRED_LABELS = ("Confirm", "Apply edit", "Review & apply")


def privacy_note(status_key):
    """The welcome block's privacy note for a data-location status key (dock_status.data_location_key). Pure."""
    if status_key == "local":
        return "Local processing enabled. Your selected context stays on this device. Review provider settings before using cloud models."
    if status_key == "not_connected":
        return "No model provider is set up yet. Choose one in Settings."
    protected = {"cloud_enforce": "blocked", "cloud_warn": "checked with you first", "cloud_off": "not protected"}.get(status_key, "blocked")
    return f"Cloud model selected. Protected layers are {protected}."


def notice_summary(message):
    """The banner's one line from a notice written in Markdown: its first paragraph, bold marks removed. Pure."""
    first = str(message or "").strip().split("\n\n", 1)[0]
    return re.sub(r"\*\*|`", "", first).strip()


def notice_details(message):
    """The full steps for "How to fix", Markdown marks removed. Pure."""
    return re.sub(r"\*\*|`", "", str(message or "")).strip()


def privacy_note_short(status_key):
    """The privacy note in one short line, for a short panel. Pure."""
    return {"local": "Local only: your context stays on this device.", "not_connected": "No provider set up yet.",
            "cloud_enforce": "Cloud model: protected layers blocked.", "cloud_warn": "Cloud model: asks before protected layers.",
            "cloud_off": "Cloud model: no layer protection."}.get(status_key, "Cloud model: protected layers blocked.")
