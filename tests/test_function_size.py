"""PLAN-101: no function in the plugin is longer than MAX_LINES, so one never grows back into the 350-line branch ladders the 2026-12-18 audit found.

The ceiling is 220 lines counting docstring and comments. On 2026-12-19 the longest were `_run_impl` (211, the agent loop), `ingest_osm_features_network_phase` (197)
and `_build_page` (193); before the split `_run_two_phase_tool` was 354, `_build_temporal_dashboard_html` 428, `SettingsDialog.init_ui` 396, `create_print_layout` 268
and `build_dock_stylesheet` 226. Lower the ceiling when the longest shrinks; never raise it. A function that must be longer needs a reason in this file and an entry in
ALLOWED, which may only be removed from."""
import ast
import unittest
from pathlib import Path

MAX_LINES = 220
ALLOWED: dict = {}      # "relative/path.py::function": reason

ROOT = Path(__file__).resolve().parents[1]


def _sources():
    yield from (ROOT / "src").rglob("*.py")
    yield ROOT / "plugin_main.py"


class TestNoOversizedFunction(unittest.TestCase):
    def test_every_function_is_within_the_ceiling(self):
        too_long = []
        for path in _sources():
            rel = path.relative_to(ROOT).as_posix()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    length = node.end_lineno - node.lineno + 1
                    if length > MAX_LINES and f"{rel}::{node.name}" not in ALLOWED:
                        too_long.append(f"{rel}::{node.name} is {length} lines (ceiling {MAX_LINES})")
        self.assertEqual(too_long, [], "\n".join(too_long))

    def test_the_allow_list_gives_reasons(self):
        for key, why in ALLOWED.items():
            self.assertGreater(len(why), 20, f"{key} needs a reason")


if __name__ == "__main__":
    unittest.main()
