"""Phase 6b of the 1.20.1 task list (PLAN-123): the owner's answers of 2026-12-26. Offline.

R29, the owner's words: "warn the user and ask the confirmation of the user". Before an untagged layer's data first goes to a cloud AI provider
in a conversation, a confirm card asks; once confirmed, that layer is not asked about again until a new chat. A tagged layer that went to the
cloud in Warn mode is now named in the reply too (Warn used to tell only the model)."""
import os
import re
import types
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.models import egress_gate as gate
from cartogen_ai.core.services import response_guard

LEVELS = {"roads": None, "camps": "SENSITIVE", "towns": "PUBLIC", "buffer_of_camps": None, "plain": None}
SOURCES = {"buffer_of_camps": ["camps"]}


def _untagged(tool, args, mode=gate.MODE_WARN, local=False, strict=False, names=tuple(LEVELS)):
    return gate.untagged_layer_names(mode=mode, provider_is_local=local, strict=strict, tool_name=tool, arguments=args,
                                     project_layer_names=list(names), get_level=LEVELS.get, get_sources=lambda n: SOURCES.get(n, []))


class TestUntaggedLayerNames(unittest.TestCase):
    def test_an_untagged_layer_sent_to_a_cloud_provider_is_named(self):
        self.assertEqual(_untagged("buffer_analysis", {"layer_name": "roads"}), ["roads"])

    def test_tagged_declared_and_protected_lineage_layers_are_not(self):
        self.assertEqual(_untagged("buffer_analysis", {"layer_name": "camps"}), [])
        self.assertEqual(_untagged("buffer_analysis", {"layer_name": "towns"}), [])
        self.assertEqual(_untagged("buffer_analysis", {"layer_name": "buffer_of_camps"}), [])

    def test_off_local_strict_and_exempt_tools_name_nothing(self):
        args = {"layer_name": "roads"}
        self.assertEqual(_untagged("buffer_analysis", args, mode=gate.MODE_OFF), [])
        self.assertEqual(_untagged("buffer_analysis", args, local=True), [])
        self.assertEqual(_untagged("buffer_analysis", args, strict=True), [])
        self.assertEqual(_untagged("set_layer_sensitivity", args), [])

    def test_enforce_mode_still_names_untagged_layers_it_lets_through(self):
        self.assertEqual(_untagged("buffer_analysis", {"layer_name": "roads"}, mode=gate.MODE_ENFORCE), ["roads"])

    def test_a_whole_project_tool_names_every_untagged_layer(self):
        self.assertEqual(_untagged("execute_pyqgis_script", {"script": "x"}), ["plain", "roads"])

    def test_the_evaluate_decision_is_unchanged(self):
        decision = gate.evaluate(mode=gate.MODE_WARN, provider_is_local=False, tool_name="buffer_analysis", arguments={"layer_name": "roads"},
                                 project_layer_names=list(LEVELS), get_level=LEVELS.get, get_sources=lambda n: SOURCES.get(n, []), strict=False)
        self.assertIsNone(decision)


class TestTheConfirmCard(unittest.TestCase):
    def test_the_card_names_the_untagged_layers_and_only_the_button_approves(self):
        card = gate.preview_required("buffer_analysis", {"layer_name": "roads"}, gate.untagged_decision("buffer_analysis", ["roads"]))
        self.assertEqual(card["status"], "PREVIEW_REQUIRED")
        self.assertTrue(card["egress_override"])
        self.assertIn("'roads'", card["rationale"])
        self.assertIn("no sensitivity tag", card["rationale"])
        self.assertIn("won't be asked again", card["rationale"])

    def test_the_protected_card_wording_is_unchanged(self):
        card = gate.preview_required("buffer_analysis", {}, {"action": "block", "layers": {"camps": "tagged SENSITIVE"}})
        self.assertIn("would send protected data", card["rationale"])


class TestCloudDataNote(unittest.TestCase):
    def test_protected_warnings_are_shown_to_the_person(self):
        text = response_guard.apply_cloud_data_note("Done.", ["'buffer' involved protected data ('camps' (tagged SENSITIVE))"] * 2)
        self.assertTrue(text.startswith("Done.\n\n**Note:** Protected data: 'buffer' involved protected data"))
        self.assertEqual(text.count("Protected data:"), 1)

    def test_nothing_to_say_leaves_the_reply_alone(self):
        self.assertEqual(response_guard.apply_cloud_data_note("Done.", []), "Done.")


def _fake_qgis(layer_names):
    layers = {f"id{i}": MagicMock(**{"name.return_value": n}) for i, n in enumerate(layer_names)}
    project = MagicMock(**{"mapLayers.return_value": layers})
    core = types.ModuleType("qgis.core")
    core.QgsProject = MagicMock(**{"instance.return_value": project})
    pkg = types.ModuleType("qgis")
    pkg.core = core
    return patch.dict("sys.modules", {"qgis": pkg, "qgis.core": core})


class TestTheAgentAsksBeforeAnUntaggedLayerGoesToTheCloud(unittest.TestCase):
    def _agent(self):
        from cartogen_ai.core.agent import agent_orchestrator as agent_mod
        from cartogen_ai.core.models.plan_gate import PlanValidationGate
        agent = agent_mod.CartogenAi.__new__(agent_mod.CartogenAi)
        agent.client = types.SimpleNamespace(base_url="https://api.example.org/v1")
        agent._plan_gate = PlanValidationGate()
        agent._is_plan_gate_enabled = lambda: False
        agent.task_manager = MagicMock()
        agent.memory_manager = MagicMock()
        agent._last_tool_call = None
        agent._register_preview_task = MagicMock()
        agent._loaded_layer_ids = set
        return agent, agent_mod

    def _run(self, agent, agent_mod, layer, confirmed=False, decision=None):
        from cartogen_ai.core.agent import protection
        calls = []

        def fake_tool(**kwargs):
            calls.append(kwargs)
            return {"success": True}

        with _fake_qgis(list(LEVELS)), patch.object(gate, "read_mode", return_value=gate.MODE_WARN), \
                patch.object(gate, "read_strict", return_value=False), \
                patch.object(protection, "lookups", return_value=(LEVELS.get, lambda n: SOURCES.get(n, []))), \
                patch.object(gate, "evaluate", side_effect=lambda **kw: decision), \
                patch.object(agent_mod.CartogenAi, "_visible_layer_names", staticmethod(lambda project: [])), \
                patch.dict(agent_mod.TOOL_REGISTRY, {"buffer_analysis": fake_tool}):
            res = agent._real_execute_tool("buffer_analysis", {"layer_name": layer}, user_confirmed=confirmed)
        return res, calls

    def test_an_untagged_layer_waits_for_the_card_then_is_not_asked_again(self):
        agent, agent_mod = self._agent()
        res, calls = self._run(agent, agent_mod, "roads")
        self.assertEqual(res["status"], "PREVIEW_REQUIRED")
        self.assertEqual(calls, [])
        agent._register_preview_task.assert_called_once()
        res, calls = self._run(agent, agent_mod, "roads", confirmed=True)
        self.assertTrue(res["success"])
        self.assertIn("no sensitivity tag", res["egress_override_note"])
        res, calls = self._run(agent, agent_mod, "roads")
        self.assertTrue(res["success"])
        self.assertEqual(agent._register_preview_task.call_count, 1)

    def test_a_new_chat_asks_again(self):
        agent, agent_mod = self._agent()
        self._run(agent, agent_mod, "roads", confirmed=True)
        agent._untagged_approved = set()          # what clear_history does
        res, _calls = self._run(agent, agent_mod, "roads")
        self.assertEqual(res["status"], "PREVIEW_REQUIRED")

    def test_tagged_and_declared_layers_are_not_asked_about(self):
        agent, agent_mod = self._agent()
        for layer in ("towns", "buffer_of_camps"):
            res, _calls = self._run(agent, agent_mod, layer)
            self.assertTrue(res["success"], layer)
        agent._register_preview_task.assert_not_called()

    def test_a_warn_decision_is_kept_for_the_reply(self):
        agent, agent_mod = self._agent()
        agent._turn_cloud_warnings = []
        res, _calls = self._run(agent, agent_mod, "camps",
                                decision={"action": "warn", "layers": {"camps": "tagged SENSITIVE"}, "warning": "careful", "result": None})
        self.assertEqual(res["egress_warning"], "careful")
        self.assertEqual(agent._turn_cloud_warnings, ["careful"])

    def test_a_stubbed_cloud_gate_switches_this_off_too(self):
        # Tests of other features stub _egress_gate_decision to take the cloud-data gate out; the untagged question lives inside it.
        agent, agent_mod = self._agent()
        calls = []
        with _fake_qgis(list(LEVELS)), patch.object(gate, "read_mode", return_value=gate.MODE_WARN), \
                patch.object(agent_mod.CartogenAi, "_egress_gate_decision", lambda self, n, a: None), \
                patch.dict(agent_mod.TOOL_REGISTRY, {"buffer_analysis": lambda **kw: calls.append(kw) or {"success": True}}):
            res = agent._real_execute_tool("buffer_analysis", {"layer_name": "roads"})
        self.assertTrue(res["success"])
        self.assertEqual(len(calls), 1)

    def test_clear_history_forgets_the_confirmations(self):
        from cartogen_ai.core.agent import agent_orchestrator as agent_mod
        with open(agent_mod.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("self._untagged_approved = set()", source[source.find("def clear_history"):source.find("def _accumulate_usage")])


class TestR36BundledWebLibraries(unittest.TestCase):
    """R36, the owner's "yes" of 2026-12-26: a dashboard carries its web libraries, so it opens offline apart from the map tiles."""

    def test_every_bundled_file_matches_its_manifest_entry_and_has_a_licence(self):
        import hashlib
        import json
        from cartogen_ai.core.services import offline_web
        manifest = json.loads((offline_web.LIBRARY_DIR / "manifest.json").read_text(encoding="utf-8"))
        with open(os.path.join(os.path.dirname(__file__), "fixtures", "web_libraries_sha256.json"), encoding="utf-8") as handle:
            hashes = json.load(handle)
        self.assertGreaterEqual(len(manifest), 17)
        licences = {p.name for p in (offline_web.LIBRARY_DIR / "LICENSES").iterdir()}
        for url, entry in manifest.items():
            data = (offline_web.LIBRARY_DIR / entry["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), hashes[entry["file"]], url)
            self.assertTrue(url.startswith("https://"), url)
            if entry["package"] != "folium":
                self.assertIn(entry["package"].replace("/", "_").lstrip("@") + ".txt", licences)

    def test_known_libraries_are_inlined_and_unknown_ones_are_left_and_reported(self):
        from cartogen_ai.core.services.offline_web import inline_libraries, without_bundled
        page = ('<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css"/>'
                '<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>'
                '<script src="https://example.org/other.js"></script><script>var map_1 = L.map("m");</script>')
        html, left = inline_libraries(page)
        self.assertEqual(left, ["https://example.org/other.js"])
        self.assertNotIn('src="https://cdn.jsdelivr.net', html)
        self.assertNotIn('href="https://cdn.jsdelivr.net', html)
        self.assertIn("leaflet 1.9.4 (BSD-2-Clause), bundled by Cartogen AI in place of https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js", html)
        self.assertIn("L.Icon.Default.mergeOptions", html)          # markers show offline too
        self.assertEqual(without_bundled(html), '<script src="https://example.org/other.js"></script><script>var map_1 = L.map("m");</script>')

    def test_css_images_and_fonts_are_inside_the_files(self):
        from cartogen_ai.core.services import offline_web
        for name in ("leaflet-1.9.4.css", "leaflet-1.9.3.css", "leaflet.awesome-markers-2.0.2.css", "fontawesome-free-6.2.0.all.min.css",
                     "glyphicons-halflings.css"):
            text = (offline_web.LIBRARY_DIR / name).read_text(encoding="utf-8")
            for target in re.findall(r"url\(([^)]*)\)", text):
                self.assertTrue(target.strip("'\"").startswith(("data:", "#")), (name, target[:40]))

    def test_every_library_folium_names_is_bundled(self):
        try:
            import folium
            from folium.plugins import MarkerCluster  # noqa: F401
        except ImportError:
            self.skipTest("folium not installed")
        from cartogen_ai.core.agent.tools import export_tools as et
        from cartogen_ai.core.services.offline_web import manifest
        names = [url for _key, url in folium.Map.default_js + folium.Map.default_css]
        names += [url for _key, url in et._pinned_marker_cluster().default_js + et._pinned_marker_cluster().default_css]
        self.assertEqual([url for url in names if url not in manifest()], [])

    def test_the_libraries_older_folium_names_are_bundled_too(self):
        # folium 0.18 to 0.20, which Python 3.10 installs (CI job, PR 907) and many QGIS installs still have.
        from cartogen_ai.core.services.offline_web import manifest
        older = ["https://cdn.jsdelivr.net/npm/leaflet@1.9.3/dist/leaflet.js", "https://cdn.jsdelivr.net/npm/leaflet@1.9.3/dist/leaflet.css",
                 "https://code.jquery.com/jquery-3.7.1.min.js", "https://cdn.jsdelivr.net/npm/bootstrap@5.2.2/dist/js/bootstrap.bundle.min.js",
                 "https://cdnjs.cloudflare.com/ajax/libs/Leaflet.awesome-markers/2.0.2/leaflet.awesome-markers.js",
                 "https://cdn.jsdelivr.net/npm/bootstrap@5.2.2/dist/css/bootstrap.min.css",
                 "https://netdna.bootstrapcdn.com/bootstrap/3.0.0/css/bootstrap-glyphicons.css",
                 "https://cdn.jsdelivr.net/npm/@fortawesome/fontawesome-free@6.2.0/css/all.min.css",
                 "https://cdnjs.cloudflare.com/ajax/libs/Leaflet.awesome-markers/2.0.2/leaflet.awesome-markers.css",
                 "https://cdn.jsdelivr.net/gh/python-visualization/folium/folium/templates/leaflet.awesome.rotate.min.css"]
        self.assertEqual([url for url in older if url not in manifest()], [])

    def test_a_built_dashboard_loads_no_library_from_the_network(self):
        try:
            import folium  # noqa: F401
        except ImportError:
            self.skipTest("folium not installed")
        from cartogen_ai.core.agent.tools import export_tools as et
        points = [{"type": "Feature", "properties": {"n": i}, "geometry": {"type": "Point", "coordinates": [i % 9, i % 7]}} for i in range(150)]
        res = et._build_dashboard_html([{"name": "Sites", "geojson": {"type": "FeatureCollection", "features": points}}])
        self.assertEqual(re.findall(r'<script src="(https?://[^"]+)"', res["html"]), [])
        self.assertEqual(re.findall(r'<link [^>]*href="(https?://[^"]+\.css)"', res["html"]), [])
        self.assertFalse(any("still load from the internet" in w for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
