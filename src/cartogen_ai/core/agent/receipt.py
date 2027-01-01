"""The receipt contract (UI-13; dock UI spec, "Receipt contract").

A receipt is the structured record of what a tool did, built from what the tool code itself returned (agent._turn_calls holds each call's
real result) and then checked by code against the project: the layer is found by its ID, read again for its feature count, its source file
is looked for on disk, and the project is asked whether it is saved. It is never built from the model's text or from compacted history
(R17, R18), so a card rendered from it cannot say "verified", "saved" or a count on the model's say-so.

build_receipt and verify_receipt are pure (the project facts come from a lookup function); qgis_lookup is the QGIS implementation.
"""
import os
import tempfile

from . import tool_result

ADDED_LAYER, EXPORTED_FILE, EDITED_LAYER, PRINTED_LAYOUT, ANALYSIS_RESULT = (
    "added_layer", "exported_file", "edited_layer", "printed_layout", "analysis_result")
_READ_PREFIXES = ("get_", "list_", "describe_", "inspect_", "count_", "summarize_", "summarise_", "check_", "find_", "search_",
                  "explain_", "preview_", "estimate_", "set_layer_sensitivity", "zoom_", "identify_", "show_", "query_", "read_")
_EDIT_TOOLS = ("field_calculator", "delete_features", "update_features", "add_field", "rename_field", "delete_field", "edit_",
               "move_vertex", "split_", "merge_features", "copy_features", "set_attribute")
_CREATE_PREFIXES = ("load_", "add_", "create_", "download_", "fetch_", "import_", "open_")
_FILE_KEYS = ("output_path", "output_file", "export_path", "file_path", "path")
STORAGE_KINDS = ("project_folder", "profile_folder", "temp", "memory", "external")


def _first(mapping, keys):
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def action_of(tool_name, arguments, result):
    """What kind of thing the call made, or None for a read-only call that needs no card. Pure."""
    name = str(tool_name or "").lower()
    if not isinstance(result, dict) or name.startswith(_READ_PREFIXES):
        return None
    path = _first(result, _FILE_KEYS)
    if ("layout" in name or "print" in name or "map_pdf" in name) and path:
        return PRINTED_LAYOUT
    if any(name.startswith(t) or name == t for t in _EDIT_TOOLS):
        return EDITED_LAYER
    if ("export" in name or "save_layer" in name or "write_" in name or "report" in name) and path:
        return EXPORTED_FILE
    if result.get("layer_added") or (result.get("layer_name") and ("feature_count" in result or "layer_id" in result)):
        return ADDED_LAYER
    if path:
        return EXPORTED_FILE
    if tool_result.outcome_of(result) == tool_result.FAILED and name.startswith(_CREATE_PREFIXES) and (
            arguments or {}).get("layer_name"):
        return ADDED_LAYER                  # a load or download that failed before it made a layer still gets a Failure card
    return None


def names_a_new_layer(tool_name, result):
    """True for a successful call that reports a layer by name and nothing else a card could show, such as add_layer_from_path and
    buffer_analysis ({"success": True, "layer_name": ...}). 1.20.1 test run (2026-12-26, row C54 steps 1 and 5): those calls got no result card,
    because action_of needs a feature count or a layer ID. Whether the layer is new is left to verify_receipt, which drops a layer that was in
    the project before the turn, so this is only used where that snapshot exists (turn_receipts with existing_ids). Pure."""
    name = str(tool_name or "").lower()
    if not isinstance(result, dict) or name.startswith(_READ_PREFIXES) or any(name.startswith(t) or name == t for t in _EDIT_TOOLS):
        return False
    return tool_result.outcome_of(result) == tool_result.SUCCEEDED and isinstance(result.get("layer_name"), str) and bool(result["layer_name"].strip())


def build_receipt(tool_name, arguments, result, new_layer_ok=False):
    """The receipt of one tool call, from the tool's own result. None for a read-only call. `new_layer_ok`: a call that only names a layer
    counts as adding it (names_a_new_layer); the caller then checks it against the layers there before the turn. Pure."""
    arguments = arguments if isinstance(arguments, dict) else {}
    action = action_of(tool_name, arguments, result)
    if action is None and new_layer_ok and names_a_new_layer(tool_name, result):
        action = ADDED_LAYER
    if action is None:
        return None
    outcome = tool_result.outcome_of(result)
    warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
    for key in ("warning", "storage_note", "scope_note"):
        if isinstance(result.get(key), str) and result[key].strip():
            warnings = [*warnings, result[key].strip()]
    count = result.get("feature_count")
    key_count = result.get("key_count")
    return {
        "tool": tool_name, "outcome": outcome, "action": action,
        "layer_id": result.get("layer_id") or "", "layer_name": result.get("layer_name") or arguments.get("layer_name") or "",
        "qualifier": result.get("qualifier") or "",
        "feature_count": count if isinstance(count, int) and not isinstance(count, bool) else None,
        "count_unit": result.get("count_unit") or "",
        "key_count": key_count if isinstance(key_count, dict) else None,
        "geometry": result.get("geometry_type") or result.get("geometry") or "", "crs": result.get("crs") or "",
        "source": result.get("source") if isinstance(result.get("source"), str) and not os.path.isabs(str(result.get("source"))) else "",
        "license": result.get("license") or "",
        "output_path": _first(result, _FILE_KEYS) or "", "sha256": result.get("sha256") or "", "size_bytes": result.get("size_bytes"),
        "scope": {k: result[k] for k in ("filter_active", "selection_only", "unfiltered_total") if k in result},
        "warnings": [str(w) for w in warnings][:5],
        "error": (tool_result.problem_of(result) or "") if outcome != tool_result.SUCCEEDED else "",
        "done_so_far": [str(d) for d in result.get("done_so_far", [])][:10] if isinstance(result.get("done_so_far"), list) else [],
        "storage": "", "checks": {},
    }


def storage_kind(path, project_home="", profile_folder="", temp_dir=None, provider=""):
    """'memory' for a memory layer, 'temp' under the system temporary folder, 'project_folder' under the saved project's folder,
    'profile_folder' under the plugin's profile data folder, else 'external'. Pure."""
    if provider == "memory" or (path or "").startswith("memory"):
        return "memory"
    if not path:
        return "external"

    def under(child, root):
        if not root:
            return False
        try:
            child_n, root_n = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(root))
            return os.path.commonpath([child_n, root_n]) == root_n
        except ValueError:
            return False
    if under(path, project_home):
        return "project_folder"
    if under(path, profile_folder):
        return "profile_folder"
    if under(path, temp_dir or tempfile.gettempdir()):
        return "temp"
    return "external"


def verify_receipt(receipt, lookup, existing_ids=None):
    """Checks the receipt against the project. `lookup(layer_id, layer_name)` returns None when the layer is not in the project, else
    {"id", "name", "valid", "feature_count", "source_path", "provider", "project_home", "profile_folder", "project_saved"}. The count shown is
    the count read from the layer now, never the tool's or the model's. A check that fails turns the receipt into a failure with the reason.
    Exported files are checked on disk with `exists`. `existing_ids` holds the layer IDs that were in the project before the turn: a layer
    among them was not added by this turn (a style or a rename returns its layer too), so that receipt is dropped (None).
    Pure apart from the lookup and os.path.exists."""
    if receipt is None or receipt["outcome"] != tool_result.SUCCEEDED:
        return receipt
    receipt = dict(receipt)
    if receipt["action"] in (ADDED_LAYER, EDITED_LAYER):
        facts = lookup(receipt.get("layer_id"), receipt.get("layer_name"))
        if facts is None:
            return _fail(receipt, "The layer is not in the project any more.")
        if receipt["action"] == ADDED_LAYER and existing_ids is not None and facts.get("id") in existing_ids:
            return None
        receipt["layer_id"] = facts.get("id") or receipt["layer_id"]
        if isinstance(facts.get("feature_count"), int) and facts["feature_count"] >= 0:
            receipt["feature_count"] = facts["feature_count"]
        # C54A, v5 Haiku run 2027-01-02: a load's card had no geometry line because add_layer_from_path names neither; read both from the layer.
        receipt["geometry"], receipt["crs"] = facts.get("geometry") or receipt["geometry"], facts.get("crs") or receipt["crs"]
        path = facts.get("source_path") or ""
        storage = storage_kind(path, facts.get("project_home", ""), facts.get("profile_folder", ""), provider=facts.get("provider", ""))
        receipt["storage"] = storage
        checks = {"reopened_ok": bool(facts.get("valid")), "project_saved": bool(facts.get("project_saved"))}
        if storage != "memory":
            checks["source_exists"] = bool(path) and os.path.exists(path)
        receipt["checks"] = checks
        if storage != "memory" and not checks["source_exists"]:
            return _fail(receipt, "Source file is missing.")
        if not checks["reopened_ok"]:
            return _fail(receipt, "The layer is not valid: QGIS cannot read its data.")
        if receipt["action"] == ADDED_LAYER and receipt["feature_count"] == 0 and facts.get("is_vector", True):
            return _fail(receipt, "The layer has 0 readable features.", done=["Nothing usable was added: the layer is empty."])
    if receipt["action"] in (EXPORTED_FILE, PRINTED_LAYOUT) and receipt["output_path"]:
        exists = os.path.exists(receipt["output_path"])
        receipt["checks"] = {"output_exists": exists}
        if not exists:
            return _fail(receipt, "The output file is not on disk.")
    return receipt


def _fail(receipt, reason, done=None):
    receipt["outcome"] = tool_result.FAILED
    receipt["error"] = reason
    if done:
        receipt["done_so_far"] = done
    return receipt


def qgis_lookup(layer_id, layer_name):
    """The project facts verify_receipt needs, read from the running QGIS project. The layer is found by ID first; by name only when exactly
    one layer has that name (two layers with one name are never guessed between). Needs QGIS; main thread."""
    from qgis.core import QgsApplication, QgsProject, QgsVectorLayer, QgsWkbTypes

    project = QgsProject.instance()
    layer = project.mapLayer(layer_id) if layer_id else None
    if layer is None and layer_name:
        same = project.mapLayersByName(layer_name)
        layer = same[0] if len(same) == 1 else None
    if layer is None:
        return None
    is_vector = isinstance(layer, QgsVectorLayer)
    count, geometry = None, ""
    if is_vector:
        layer.reload()
        count = layer.featureCount()
        geometry = QgsWkbTypes.geometryDisplayString(layer.geometryType()) if layer.isSpatial() else ""
    source = str(layer.source() or "").split("|", 1)[0]
    if source.startswith("/vsizip/"):
        source = source[len("/vsizip/"):].split(".zip", 1)[0] + ".zip"
    profile = os.path.join(QgsApplication.qgisSettingsDirPath(), "cartogen_ai")
    return {"id": layer.id(), "name": layer.name(), "valid": layer.isValid(), "feature_count": count, "source_path": source,
            "provider": layer.providerType(), "project_home": project.homePath() if project.fileName() else "",
            "profile_folder": profile, "project_saved": bool(project.fileName()) and not project.isDirty(), "is_vector": is_vector,
            "geometry": geometry, "crs": layer.crs().authid() if layer.crs().isValid() else ""}


def turn_receipts(turn_calls, lookup, limit=3, existing_ids=None):
    """The checked receipts of a turn's calls (newest last), at most `limit`, one per layer or file (the last call on it wins, so a failed
    load that the model then retried shows only the retry). A step still waiting for the user's confirmation has its own card and gets no
    result card. Pure apart from the lookup."""
    by_key = {}
    for name, arguments, result in turn_calls or []:
        receipt = build_receipt(name, arguments, result, new_layer_ok=existing_ids is not None)
        if receipt is None or receipt["outcome"] == tool_result.PENDING:
            continue
        key = receipt["layer_name"] or receipt["output_path"] or receipt["layer_id"] or name
        by_key.pop(key, None)
        by_key[key] = receipt
    checked = [verify_receipt(r, lookup, existing_ids) for r in by_key.values()]
    return [r for r in checked if r is not None][-limit:]
