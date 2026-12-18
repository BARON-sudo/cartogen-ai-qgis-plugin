"""Every runtime JSON file under the package tree is declared as package data, so a wheel carries what the QGIS ZIP carries.

External audit of 1.20.0 (2026-12-18, P2): the wheel held 3 of 25 JSON files; routing dictionaries, personas, algorithm indexes and data-source
metadata were missing, and their readers fall back to an empty result, so tests run from the source tree could not see it. setuptools' own
build_py step is asked which data files it would copy, without building anything or touching the network."""
import pathlib
import unittest
import warnings

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / "src" / "cartogen_ai"

try:
    from setuptools import Distribution
    from setuptools.config.pyprojecttoml import apply_configuration
except ImportError:      # pragma: no cover -- setuptools ships with every CI Python this repository uses
    Distribution = None


def _declared_data_files():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        dist = Distribution()
        apply_configuration(dist, str(ROOT / "pyproject.toml"))
        dist.script_name = "setup.py"
        build_py = dist.get_command_obj("build_py")
        build_py.ensure_finalized()
        return {pathlib.Path(src_dir, name).resolve() for _pkg, src_dir, _build, names in build_py.data_files for name in names}


@unittest.skipIf(Distribution is None, "setuptools is not installed")
class TestWheelCarriesRuntimeJson(unittest.TestCase):
    def test_every_json_file_under_the_packages_is_packaged(self):
        shipped_dirs = ("core", "processing", "infrastructure")      # the packages pyproject.toml includes
        on_disk = {p.resolve() for d in shipped_dirs for p in (PACKAGE_ROOT / d).rglob("*.json")}
        self.assertGreaterEqual(len(on_disk), 25, "the tree should hold the routing, persona, algorithm and contract JSON files")
        missing = sorted(str(p.relative_to(PACKAGE_ROOT)) for p in on_disk - _declared_data_files())
        self.assertEqual(missing, [], f"JSON files that a wheel install would lose: {missing}")


if __name__ == "__main__":
    unittest.main()
