"""Every keyword a log_event call passes must be in logger._SAFE_EVENT_FIELDS, or the field is dropped without a trace.

Audit 2026-12-18: 33 field names used at 22 call sites were missing from the allowlist, so lines such as `egress_blocked`, `router_call`,
`net_redirect_hop_via_qgis` and `legend_fit` were logged without the counts they were written to carry (the same fault was fixed by hand
for two other events in rc33). A field that is not safe to log must not be passed; a safe one must be listed."""
import ast
import pathlib
import unittest

from cartogen_ai.core.logger import _SAFE_EVENT_FIELDS

ROOT = pathlib.Path(__file__).resolve().parents[1]
CALL_ARGS = {"tag", "error"}   # parameters of log_event itself, not log fields


class TestLogEventFields(unittest.TestCase):
    def test_no_call_site_passes_a_field_the_logger_would_drop(self):
        dropped = []
        for path in [*(ROOT / "src").rglob("*.py"), ROOT / "plugin_main.py"]:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "log_event":
                    dropped.extend(f"{path.relative_to(ROOT)}:{node.lineno} {keyword.arg}" for keyword in node.keywords
                                   if keyword.arg and keyword.arg not in _SAFE_EVENT_FIELDS and keyword.arg not in CALL_ARGS)
        self.assertEqual(dropped, [], "add the field to logger._SAFE_EVENT_FIELDS if it is metadata only, otherwise stop passing it")


if __name__ == "__main__":
    unittest.main()
