"""Repairs Windows paths whose backslash escapes were eaten before a tool saw them.

Why: in the 1.18.4 smoke run (row D6, 2026-10-27) the model wrote `C:\\...\\fixtures\\before_fixture.asc` with single backslashes. JSON decoding
turned `\\f` into a form feed and `\\b` into a backspace, so `calculate_raster_change_detection` was asked for "C:\\...ixturesefore_fixture.asc" and
reported the layer missing; the reply then told the user to add the rasters by hand. A control character never belongs in a file path, so putting the
backslash and letter back is safe, and only string arguments that look like Windows paths are touched.
"""
import re

_CONTROL_TO_ESCAPE = {"\x07": "\\a", "\x08": "\\b", "\x0c": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\x0b": "\\v"}
_CONTROL = re.compile("[" + "".join(_CONTROL_TO_ESCAPE) + "]")
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def repair_windows_path(value):
    """Returns `value` with eaten backslash escapes restored when it is a Windows drive path, else unchanged."""
    if not isinstance(value, str) or not _WINDOWS_PATH.match(value) or not _CONTROL.search(value):
        return value
    return _CONTROL.sub(lambda m: _CONTROL_TO_ESCAPE[m.group(0)], value)


def repair_path_arguments(args):
    """Returns a copy of a tool's argument dict with every top-level string, and every string inside a top-level list, repaired."""
    fixed = {}
    for key, value in args.items():
        if isinstance(value, list):
            fixed[key] = [repair_windows_path(item) for item in value]
        else:
            fixed[key] = repair_windows_path(value)
    return fixed


# R27 (task list phase 4): the dispatcher drops every argument the tool's schema does not declare (so a model cannot approve its own call by
# sending `confirmed`), but it said nothing. A call with `distance_m` instead of `distance` then ran with the default distance and the model
# reported the distance it had asked for. The note says which arguments were ignored and, for a near-miss, which default was used instead.
def ignored_arguments_note(args, schema_props, func=None):
    """{"ignored_arguments": [...], "ignored_arguments_note": "..."} for the keys of `args` that are not in `schema_props`, or None. Pure
    apart from reading `func`'s signature for defaults."""
    import difflib
    import inspect
    # `confirmed` is left out: on a person's Confirm the card's own arguments carry it, and the dispatcher sets it itself.
    ignored = sorted(k for k in (args or {}) if k not in (schema_props or {}) and k != "confirmed")
    if not ignored:
        return None
    defaults = {}
    try:
        defaults = {n: p.default for n, p in inspect.signature(func).parameters.items() if p.default is not inspect.Parameter.empty}
    except (TypeError, ValueError):
        defaults = {}
    parts = []
    for key in ignored:
        near = [n for n in difflib.get_close_matches(key, list(schema_props or {}), n=1, cutoff=0.6) if n not in (args or {})]
        if near and near[0] in defaults:
            parts.append(f"'{key}' is not an argument of this tool and was ignored; '{near[0]}' was not given, so its default "
                         f"({defaults[near[0]]!r}) was used")
        elif near:
            parts.append(f"'{key}' is not an argument of this tool and was ignored (did you mean '{near[0]}'?)")
        else:
            parts.append(f"'{key}' is not an argument of this tool and was ignored")
    return {"ignored_arguments": ignored,
            "ignored_arguments_note": "; ".join(parts) + ". Do not report the ignored values as used."}
