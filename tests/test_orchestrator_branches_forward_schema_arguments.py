"""PLAN-033 item 2 (LEAD-4), now by behaviour (PLAN-101): every two-phase handler forwards every argument its tool's schema offers.

Why: three arguments were dropped in two days (the GDACS `country` filter, `population_access_gap`'s speed field, `add_layer_from_path`'s
`sublayer`). The registry layer is consistent; the risk is the handlers in core/agent/two_phase_tools.py, which call the tool functions themselves.

How: each handler is run for real with a unique marker string in every schema property, with the tool modules it imports replaced by mocks and the
main-thread bridge run inline. A property passes when its marker reaches a call into a tool module (directly or through the lambdas the handler hands to
the bridge), so a read that is then thrown away still fails. This replaced a test that parsed the orchestrator's source for `filtered_args.get(...)`,
which could not tell a forwarded argument from a read one and broke whenever the code moved.

A property that is deliberately not forwarded goes in DELIBERATELY_NOT_FORWARDED with the reason."""
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from cartogen_ai.core.agent import two_phase_tools
from cartogen_ai.core.agent.agent_orchestrator import TWO_PHASE_TOOLS
from cartogen_ai.core.agent.tools import TOOLS_SCHEMA

HANDLER_SOURCE = Path(two_phase_tools.__file__).read_text(encoding="utf-8")
PKG = "cartogen_ai.core.agent.tools"
PROVIDERS = "cartogen_ai.infrastructure.providers"

# {tool: {schema property: why the handler does not forward it}}. Empty until a drop is shown to be deliberate.
DELIBERATELY_NOT_FORWARDED: dict = {}

# A handler may turn a flag into a bool before the call, so its marker cannot arrive; the bool must.
FLAGS = {"fetch_worldpop_population": {"allow_whole_country"}, "load_hdx_resource": {"elsewhere_only"}}

# A handler that only uses one property when another is absent needs a second run without that other property.
WITHOUT_ALSO = {"fetch_worldpop_population": "bbox"}


def _imported_modules():
    """(dotted module name, parent package, attribute) for every tool module a handler imports lazily."""
    found = {}
    for m in re.finditer(r"from \.tools\.(\w+) import", HANDLER_SOURCE):
        found[f"{PKG}.{m.group(1)}"] = (PKG, m.group(1))
    for m in re.finditer(r"from \.tools import (\w+)(?: as \w+)?", HANDLER_SOURCE):
        found[f"{PKG}.{m.group(1)}"] = (PKG, m.group(1))
    for m in re.finditer(r"from \.\.\.infrastructure\.providers\.(\w+) import", HANDLER_SOURCE):
        found[f"{PROVIDERS}.{m.group(1)}"] = (PROVIDERS, m.group(1))
    return found


def _flatten(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(k, out)
            _flatten(v, out)
    elif isinstance(value, (list, tuple, set)):
        for v in value:
            _flatten(v, out)
    else:
        out.append(value)


def _run_handler(tool, args):
    """Run the handler for `tool` with `args`; return every plain value any tool module was called with."""
    modules = {}
    patches = []
    for dotted, (parent, attr) in _imported_modules().items():
        fake = mock.MagicMock(name=dotted)
        modules[dotted] = fake
        patches.append(mock.patch.dict(sys.modules, {dotted: fake}))
        patches.append(mock.patch.object(sys.modules.setdefault(parent, types.ModuleType(parent)), attr, fake, create=True))
    # Calls the handler makes before its network step read these results; give them the shape the real functions return.
    first_basin = mock.MagicMock(return_value={"lat": 1.0, "lon": 2.0})
    agent = mock.MagicMock()
    agent._run_current_turn_on_main_thread.side_effect = lambda fn, arg: fn(arg)
    for p in patches:
        p.start()
    try:
        sys.modules[f"{PKG}.vector_tools"]._prefetch_url_to_temp.return_value = ("/tmp/marker-download", False)
        with mock.patch.object(two_phase_tools, "second_surface_first_basin", first_basin), \
                mock.patch.object(two_phase_tools, "_remove_quietly"):
            two_phase_tools.run(agent, tool, args)
    finally:
        for p in reversed(patches):
            p.stop()
    values = []
    for fake in [*modules.values(), first_basin]:
        for call in fake.mock_calls:
            for arg in call.args:
                _flatten(arg, values)
            for arg in call.kwargs.values():
                _flatten(arg, values)
    return values


def _schema_props():
    return {t["function"]["name"]: set(t["function"]["parameters"].get("properties", {})) for t in TOOLS_SCHEMA}


class TestEveryTwoPhaseHandlerForwardsItsSchema(unittest.TestCase):
    def test_the_handler_table_is_exactly_the_two_phase_tools(self):
        self.assertEqual(set(two_phase_tools.HANDLERS), set(TWO_PHASE_TOOLS))

    def test_each_handler_passes_every_schema_property_to_a_tool_function(self):
        props = _schema_props()
        problems = []
        for tool in sorted(TWO_PHASE_TOOLS):
            marker = {p: f"<<{tool}.{p}>>" for p in sorted(props[tool])}
            runs = [dict(marker)]
            if tool in WITHOUT_ALSO:
                runs.append({k: v for k, v in marker.items() if k != WITHOUT_ALSO[tool]})
            seen = []
            for args in runs:
                seen += _run_handler(tool, args)
            missing = {p for p, m in marker.items()
                       if m not in seen and not (p in FLAGS.get(tool, ()) and any(v is True for v in seen))}
            missing -= set(DELIBERATELY_NOT_FORWARDED.get(tool, {}))
            if missing:
                problems.append(f"{tool}: schema offers {sorted(missing)} but its handler never passes them on")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_check_catches_a_dropped_argument(self):
        """Mutation check: a handler that forgets `country` is reported (the 1.18.4 GDACS bug)."""
        original = two_phase_tools.HANDLERS["fetch_gdacs_disaster_alerts"]

        def forgets_country(agent, name, filtered_args):
            return original(agent, name, {k: v for k, v in filtered_args.items() if k != "country"})

        with mock.patch.dict(two_phase_tools.HANDLERS, {"fetch_gdacs_disaster_alerts": forgets_country}):
            props = _schema_props()["fetch_gdacs_disaster_alerts"]
            seen = _run_handler("fetch_gdacs_disaster_alerts", {p: f"<<{p}>>" for p in props})
        self.assertNotIn("<<country>>", seen)
        self.assertIn("<<bbox>>", seen)

    def test_an_unknown_tool_is_an_error_result(self):
        self.assertIn("error", two_phase_tools.run(mock.MagicMock(), "no_such_tool", {}))

    def test_the_allow_list_only_names_real_properties_and_gives_a_reason(self):
        props = _schema_props()
        for tool, omitted in DELIBERATELY_NOT_FORWARDED.items():
            for prop, why in omitted.items():
                self.assertIn(prop, props[tool], f"{tool}.{prop} is not a schema property")
                self.assertGreater(len(why), 20, f"{tool}.{prop} needs a reason")


if __name__ == "__main__":
    unittest.main()
