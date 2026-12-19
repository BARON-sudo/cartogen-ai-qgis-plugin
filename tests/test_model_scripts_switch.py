"""A profile can switch off model-written scripts, and a fresh profile warns about protected layers (owner decisions 2026-12-19, external audit of 1.20.0)."""
import sys
import types
import unittest
from unittest.mock import patch

from cartogen_ai.core.agent.tools import system_tools
from cartogen_ai.core.models import egress_gate
from cartogen_ai.infrastructure import settings_keys


def _fake_qgis(value, raises=False):
    class QgsSettings:
        def value(self, key, default=None, *a, **k):
            if raises:
                raise RuntimeError("unreadable")
            return value.get(key, default)
    core = types.ModuleType("qgis.core")
    core.QgsSettings = QgsSettings
    pkg = types.ModuleType("qgis")
    pkg.core = core
    return patch.dict(sys.modules, {"qgis": pkg, "qgis.core": core})


class TestModelScriptsSwitch(unittest.TestCase):
    def test_on_by_default_and_outside_qgis(self):
        self.assertTrue(system_tools.model_scripts_enabled())
        with _fake_qgis({}):
            self.assertTrue(system_tools.model_scripts_enabled())

    def test_off_when_the_profile_says_false_in_any_stored_form(self):
        for stored in (False, "false", "False", "0", 0):
            with _fake_qgis({settings_keys.SETTINGS_MODEL_SCRIPTS_ENABLED: stored}):
                self.assertFalse(system_tools.model_scripts_enabled(), stored)

    def test_an_unreadable_setting_fails_closed(self):
        with _fake_qgis({}, raises=True):
            self.assertFalse(system_tools.model_scripts_enabled())

    def test_the_tool_refuses_without_running_anything_when_switched_off(self):
        with patch.object(system_tools, "model_scripts_enabled", return_value=False):
            result = system_tools.execute_pyqgis_script("def run():\n    return 1\n")
        self.assertIn("switched off", result["error"])

    def test_the_tool_still_runs_when_on(self):
        result = system_tools.execute_pyqgis_script("def run():\n    return 41 + 1\n")
        self.assertNotIn("switched off", str(result))


class TestFreshProfileWarns(unittest.TestCase):
    def test_unset_inside_qgis_is_warn_and_a_saved_off_is_kept(self):
        with _fake_qgis({}):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_WARN)
        with _fake_qgis({settings_keys.SETTINGS_EGRESS_GATE_MODE: "off"}):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_OFF)
        with _fake_qgis({settings_keys.SETTINGS_EGRESS_GATE_MODE: "enforce"}):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_ENFORCE)

    def test_outside_qgis_it_stays_off(self):
        self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_OFF)

    def test_unreadable_still_blocks(self):
        with _fake_qgis({}, raises=True):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_ENFORCE)


if __name__ == "__main__":
    unittest.main()
