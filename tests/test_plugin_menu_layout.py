"""PLAN-116, offline half: the order and grouping of Plugins > Cartogen AI, checked from plugin_main.py's source (initGui needs a real QGIS;
tests/test_plugin_main_live.py checks the same layout on the real actions in CI)."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = (ROOT / "plugin_main.py").read_text(encoding="utf-8")

# The layout the owner asked for on 2026-12-24 ("organize the menu"), top to bottom; "---" is a divider.
EXPECTED = ["Cartogen AI", "---", "Connections...", "Settings...", "---", "Open workflow file...", "MCP server (local)...", "---", "Help"]


def _method(name):
    tree = ast.parse(PLUGIN)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(PLUGIN, node)
    raise AssertionError(f"{name} not found in plugin_main.py")


def menu_layout():
    """The menu entries initGui adds, in order: each addPluginToMenu(self.menu, var) becomes var's tr() label; each separator call is '---'."""
    body = _method("initGui")
    labels = dict(re.findall(r'(\w+) = QAction\([^\n]*?self\.tr\("([^"]+)"\)', body))
    pattern = r"self\.iface\.addPluginToMenu\(self\.menu, (\w+)\)|self\._add_menu_separator\(\)"
    return [labels[m.group(1)] if m.group(1) else "---" for m in re.finditer(pattern, body)]


class TestMenuLayout(unittest.TestCase):
    def test_the_menu_is_grouped_in_the_agreed_order(self):
        self.assertEqual(menu_layout(), EXPECTED)

    def test_every_menu_entry_is_also_kept_for_unload(self):
        body = _method("initGui")
        added = re.findall(r"self\.iface\.addPluginToMenu\(self\.menu, (\w+)\)", body)
        for name in added:
            self.assertIn(f"self.actions.append({name})", body, f"{name} is added to the menu but unload() would never remove it")

    def test_dividers_are_removed_before_the_entries_so_qgis_can_drop_the_empty_submenu(self):
        body = _method("unload")
        self.assertLess(body.index("for separator in self._menu_separators"), body.index("for action in self.actions"))
        self.assertIn("self._menu_separators = []", body)

    def test_the_divider_is_a_separator_action_added_through_qgis(self):
        body = _method("_add_menu_separator")
        self.assertIn("setSeparator(True)", body)
        self.assertIn("self.iface.addPluginToMenu(self.menu, separator)", body)
        self.assertIn("self._menu_separators.append(separator)", body)

    def test_the_mcp_entry_is_ticked_only_while_the_server_runs(self):
        init = _method("initGui")
        self.assertIn("mcp_action.setCheckable(True)", init)
        toggle = _method("toggle_mcp_server")
        self.assertIn("finally:", toggle)
        self.assertIn("self._sync_mcp_action()", toggle)
        sync = _method("_sync_mcp_action")
        self.assertIn("self._mcp_server.running", sync)

    def test_theme_icons_never_break_the_menu(self):
        helper = _method("_theme_icon")
        self.assertIn("QgsApplication.getThemeIcon(name)", helper)
        self.assertIn("return QIcon()", helper)


if __name__ == "__main__":
    unittest.main()
