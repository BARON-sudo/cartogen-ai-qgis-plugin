"""requirements.txt, the file the install instructions point at, does not pull in the heavy imagery group; the gateway is pinned.

External audit of 1.20.0 (2026-12-18, P2): `ultralytics` (torch, AGPL-3.0 upstream) was an ordinary line in requirements.txt, so a normal
install of that file included it; CI had to filter it out by hand. The service gateway also installed whatever `litellm[proxy]` was newest."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _requirement_lines(path):
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


class TestRequirementsSplit(unittest.TestCase):
    def test_the_normal_install_file_has_no_imagery_package(self):
        lines = _requirement_lines(ROOT / "requirements.txt")
        self.assertTrue(lines)
        self.assertFalse([ln for ln in lines if re.match(r"(ultralytics|torch)\b", ln, re.I)], lines)

    def test_the_imagery_file_holds_ultralytics_and_says_why_it_is_separate(self):
        path = ROOT / "requirements-imagery.txt"
        self.assertEqual(_requirement_lines(path), ["ultralytics"])
        self.assertIn("AGPL", path.read_text(encoding="utf-8"))

    def test_the_tool_tells_the_user_which_file_to_install(self):
        source = (ROOT / "src" / "cartogen_ai" / "core" / "agent" / "tools" / "imagery_extraction.py").read_text(encoding="utf-8")
        self.assertIn("requirements-imagery.txt", source)

    def test_the_gateway_requirement_is_pinned_to_one_version(self):
        lines = _requirement_lines(ROOT / "service" / "gateway" / "requirements.txt")
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^litellm\[proxy\]==\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
