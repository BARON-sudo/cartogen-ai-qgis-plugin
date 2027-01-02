"""The state-check package for the small 1.20.1 (owner's choice, 2027-01-02): the plugin under test, the checks of the three P0 fixes and the C47A
file guard, and a .bat that runs them inside QGIS. Offline."""
import ast
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


class TestTheStateCheckPackage(unittest.TestCase):
    def test_it_holds_the_plugin_the_checks_and_the_runner(self):
        import build_state_checks
        plugin = Path(tempfile.mkdtemp(prefix="cartogen_plugin_"), "cartogen_ai_v1.20.1.zip")
        with zipfile.ZipFile(plugin, "w") as z:
            z.writestr("cartogen_ai_plugin/metadata.txt", "[general]\nversion=1.20.1\n")
        target = build_state_checks.build(str(plugin), tempfile.mkdtemp(prefix="cartogen_out_"), "1.20.1 test build abc")
        names = zipfile.ZipFile(target).namelist()
        base = build_state_checks.NAME
        for need in ("RUN_STATE_CHECKS.bat", "README.txt", "BUILD.txt", "tools/state_checks.py", "tools/state_checks_start.py",
                     "1_plugin/cartogen_ai_v1.20.1.zip", "1_plugin/checksum_sha256.txt"):
            self.assertIn(f"{base}/{need}", names)
        bat = zipfile.ZipFile(target).read(f"{base}/RUN_STATE_CHECKS.bat").decode("utf-8")
        self.assertIn("--code", bat)
        self.assertIn("start \"\" /wait", bat)
        self.assertIn("QGIS is open", bat)
        self.assertIn("\r\n", bat)

    def test_every_check_has_a_row_and_a_scope_and_the_release_rows_are_covered(self):
        tree = ast.parse((ROOT / "tools" / "state_checks.py").read_text(encoding="utf-8"))
        regs = [d for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) for d in n.decorator_list
                if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "check"]
        scopes = {(d.args[1].value, d.args[2].value) for d in regs}
        self.assertTrue(all(s == "1.20.1" for _r, s in scopes))
        ids = {d.args[0].value for d in regs}
        for need in ("R01.download_keeps_its_file", "R02.tall_area_not_clipped", "R03.worldpop_survives_the_cache", "C47A.atlas_writes_its_pages",
                     "C47A.missing_file_is_a_failure", "C47A.reply_naming_missing_files_is_flagged"):
            self.assertIn(need, ids)
        self.assertEqual(len({d.args[0].value for d in regs}), len(regs), "check ids are unique")


if __name__ == "__main__":
    unittest.main()
