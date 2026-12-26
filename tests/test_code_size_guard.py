"""Owner decision 2026-12-26 (register R38/R39): the large modules and the broad error handlers are not rewritten before the release; this keeps
them from getting worse. See tools/code_size_baseline.py for how to update the numbers. Offline; changes no plugin code."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
try:
    import code_size_baseline as baseline_tool
finally:
    sys.path.pop(0)


class TestCodeDoesNotGetWorse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(baseline_tool.BASELINE, encoding="utf-8") as handle:
            cls.baseline = json.load(handle)
        cls.now = baseline_tool.measure()

    def test_no_module_grew_past_its_recorded_size(self):
        grown = {path: (self.baseline["modules"][path], lines) for path, lines in self.now["modules"].items()
                 if path in self.baseline["modules"] and lines > self.baseline["modules"][path]
                 and lines > baseline_tool.NEW_MODULE_MAX_LINES}
        self.assertEqual(grown, {}, "these modules grew (recorded, now); move the new code to a smaller module, or record the new size with "
                                    "python3 tools/code_size_baseline.py --write when that is agreed")

    def test_a_new_module_stays_small(self):
        too_big = {path: lines for path, lines in self.now["modules"].items()
                   if path not in self.baseline["modules"] and lines > baseline_tool.NEW_MODULE_MAX_LINES}
        self.assertEqual(too_big, {})

    def test_broad_exception_handlers_do_not_increase(self):
        self.assertLessEqual(self.now["broad_handlers"], self.baseline["broad_handlers"],
                             "catch the specific exceptions instead of Exception, or remove one elsewhere")

    def test_the_counter_sees_every_kind_of_broad_handler(self):
        code = ("try:\n    a()\nexcept Exception:\n    pass\ntry:\n    a()\nexcept:\n    pass\n"
                "try:\n    a()\nexcept (ValueError, BaseException):\n    pass\ntry:\n    a()\nexcept ValueError:\n    pass\n"
                "# except Exception: in a comment does not count\n")
        self.assertEqual(baseline_tool._broad_count(code), 3)


if __name__ == "__main__":
    unittest.main()
