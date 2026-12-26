"""
Agent Task & Memory Tools for Cartogen AI.
Exposes tool functions allowing the LLM to manage task plans, preview safety checks, and memory.
"""

from .registry import register_tool
from ..coordinates import contains_coordinate_pair

# rc7 smoke test, 2026-09-30 (F23): the model wrote "...service area around 44.036028, 15.970136 ..."
# into project memory unprompted; memory persists with the project and is fed back into later prompts.
_MEMORY_COORDINATE_REFUSAL = (
    "Memory notes must not contain coordinates: they persist with the project and are fed back into "
    "later prompts. Describe what was done without the numbers, or store nothing."
)

# References to active agent instance components will be bound dynamically or via runtime lookup
_BOUND = {"task_manager": None, "memory_manager": None}   # holder rather than globals (ruff PLW0603)


def bind_agent_context(task_manager, memory_manager):
    """Binds active TaskManager and MemoryManager instances to tool handlers."""
    _BOUND["task_manager"] = task_manager
    _BOUND["memory_manager"] = memory_manager


def get_memory_manager():
    """Public accessor for the same SpatialMemoryManager instance
    bind_agent_context bound above -- lets other tool modules (e.g.
    data_export_tools.py, GDPR review findings F7/F8) reuse the one live
    instance with its real in-memory cache, rather than each constructing
    their own SpatialMemoryManager() (which would start with an empty cache
    and only see whatever's on disk, not what this session actually holds
    in memory this turn -- see memory.py's persist-opt-in gating, point F6)."""
    return _BOUND["memory_manager"]


@register_tool("create_plan", "Create a multi-step execution plan for complex spatial tasks.", {"type": "object", "properties": {"title": {"type": "string"}, "task_descriptions": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "task_descriptions"]})
def create_plan(title: str, task_descriptions: list[str]):
    if _BOUND["task_manager"] is None:
        return {"error": "Task manager not initialized."}
    return _BOUND["task_manager"].create_plan(title, task_descriptions)


@register_tool("set_task_preview", "Set a task to PREVIEW_READY state before applying destructive spatial edits.", {"type": "object", "properties": {"task_id": {"type": "string"}, "code_snippet": {"type": "string"}, "rationale": {"type": "string"}, "is_destructive": {"type": "boolean"}}, "required": ["task_id", "code_snippet"]})
def set_task_preview(task_id: str, code_snippet: str, rationale: str = "", is_destructive: bool = True):
    if _BOUND["task_manager"] is None:
        return {"error": "Task manager not initialized."}
    return _BOUND["task_manager"].set_task_preview(task_id, code_snippet, rationale, is_destructive)


@register_tool("update_task", "Update status of a task in current plan (TODO, IN_PROGRESS, PREVIEW_READY, CONFIRMED, DONE, FAILED).", {"type": "object", "properties": {"task_id": {"type": "string"}, "status": {"type": "string"}, "result": {"type": "string"}, "rationale": {"type": "string"}, "code_snippet": {"type": "string"}}, "required": ["task_id", "status"]})
def update_task(task_id: str | None = None, status: str | None = None, result: str = "", rationale: str = "", code_snippet: str = ""):
    # Both default to None so a call that leaves one out reaches the task manager's plain-language answers instead of a Python TypeError (DEF-13).
    if _BOUND["task_manager"] is None:
        return {"error": "Task manager not initialized."}
    return _BOUND["task_manager"].update_task(task_id, status, result, rationale, code_snippet)


@register_tool("store_project_memory", "Store persistent key-value note for current project. Only when the user asked you to remember something; never store coordinates or data values.", {"type": "object", "properties": {"key": {"type": "string"}, "value": {"type": "string"}}, "required": ["key", "value"]})
def store_project_memory(key: str, value: str):
    if _BOUND["memory_manager"] is None:
        return {"error": "Memory manager not initialized."}
    if contains_coordinate_pair(key) or contains_coordinate_pair(value):
        return {"error": _MEMORY_COORDINATE_REFUSAL}
    return _BOUND["memory_manager"].store_project_note(key, value)


# R22 (task list phase 4): a global note reaches the system prompt of EVERY later project, and a "rule:" key is read there as a correction
# rule to follow. The model could write one from anything it had read (a downloaded page included) with no one asked. Those prefixes now
# belong to the app's own learning code (services/learning.py), and every global note waits for the person's Confirm.
RESERVED_GLOBAL_PREFIXES = ("rule:", "pref:", "usage:")
RESERVED_PREFIX_REFUSAL = ("Keys that start with 'rule:', 'pref:' or 'usage:' are kept for the rules and preferences the app learns from "
                           "the person's own corrections, so a model cannot write one. Use a plain key, and say what it is for.")


@register_tool("store_global_memory", "Store a note for ALL projects on this computer. Only when the person asked you to remember something "
               "for every project. The app shows them the note and stores it only after they press Confirm.",
               {"type": "object", "properties": {"key": {"type": "string"}, "value": {"type": "string"}}, "required": ["key", "value"]})
def store_global_memory(key: str, value: str, confirmed: bool = False):
    if _BOUND["memory_manager"] is None:
        return {"error": "Memory manager not initialized."}
    if contains_coordinate_pair(key) or contains_coordinate_pair(value):
        return {"error": _MEMORY_COORDINATE_REFUSAL}
    if str(key or "").strip().lower().startswith(RESERVED_GLOBAL_PREFIXES):
        return {"error": RESERVED_PREFIX_REFUSAL}
    if not confirmed:
        return {"status": "PREVIEW_REQUIRED", "requires_confirmation": True, "is_destructive": False, "tool_name": "store_global_memory",
                "arguments": {"key": key, "value": value, "confirmed": True}, "code_snippet": f"{key} = {value}",
                "rationale": f"Remember for every project on this computer: {key} = {value}",
                "message": "Waiting for the person's Confirm before this note is stored for every project."}
    return _BOUND["memory_manager"].store_global_note(key, value)
