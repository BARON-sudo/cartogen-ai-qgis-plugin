"""Owner decision 2026-12-26 (register R38/R39): no rewrite of the large modules or the broad error handlers before the release, "unless you find
a way to guarantee the functionality". What is guarded instead is that neither gets worse: tests/test_code_size_guard.py fails when a module
already over NEW_MODULE_MAX_LINES grows past the line count recorded here, when any other module passes NEW_MODULE_MAX_LINES, or when src/ has
more broad exception handlers
(`except Exception`, `except BaseException` or a bare `except:`) than recorded. Neither check changes any plugin code.

    python3 tools/code_size_baseline.py           # prints the current numbers
    python3 tools/code_size_baseline.py --write   # records them (after a module was made smaller, or with the owner's OK to grow one)"""
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "cartogen_ai"
BASELINE = ROOT / "tests" / "fixtures" / "code_size_baseline.json"
NEW_MODULE_MAX_LINES = 800
_BROAD_NAMES = {"Exception", "BaseException"}


def _broad_count(text):
    """Handlers that catch everything: a bare `except:`, `except Exception` or `except BaseException`, alone or in a tuple. Pure."""
    count = 0
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ExceptHandler):
            kinds = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            if node.type is None or any(isinstance(k, ast.Name) and k.id in _BROAD_NAMES for k in kinds):
                count += 1
    return count


def measure():
    """{"modules": {relative path: line count}, "broad_handlers": total}. Pure apart from reading src/."""
    modules, broad = {}, 0
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        modules[str(path.relative_to(ROOT)).replace("\\", "/")] = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
        broad += _broad_count(text)
    return {"modules": modules, "broad_handlers": broad}


if __name__ == "__main__":
    now = measure()
    if "--write" in sys.argv:
        BASELINE.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    big = sorted(now["modules"].items(), key=lambda kv: -kv[1])[:5]
    print(f"{len(now['modules'])} modules, {now['broad_handlers']} broad handlers; largest: {big}")
