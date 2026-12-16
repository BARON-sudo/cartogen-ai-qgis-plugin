"""PLAN-088: the multi-CLI router. Fake backends only; no real CLI or login is involved."""
import unittest

from cartogen_ai.infrastructure.providers import cli_bridge as cb
from cartogen_ai.infrastructure.providers import router as r


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Fake:
    """A backend client: returns queued results and advances the clock by `cost` per call."""
    def __init__(self, clock, results, cost=1.0):
        self.clock, self.results, self.cost, self.calls = clock, list(results), cost, 0
        self.seen = []

    def complete(self, messages, tools=None, max_tokens=None):
        self.calls += 1
        self.seen.append(messages)
        self.clock.t += self.cost
        res = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(res, Exception):
            raise res
        return dict(res)


OK = {"message": {"role": "assistant", "content": "hi"}}
SIMPLE = [{"role": "user", "content": "list layers"}]
COMPLEX = [{"role": "user", "content": "buffer the roads, then clip them to the district and report the total length for each one"}]


def make(clock, specs, mode="smart"):
    backends = [r.Backend(name, Fake(clock, res, cost), prio) for name, prio, res, cost in specs]
    return r.RouterProvider(backends, mode=mode, clock=clock), backends


class TestClassify(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(r.classify_error("Codex hit its usage limit, try again in 5 hours"), "quota")
        self.assertEqual(r.classify_error("HTTP 429 too many requests"), "quota")
        self.assertEqual(r.classify_error("Is it signed in (`codex login`)?"), "auth")
        self.assertEqual(r.classify_error("The CLI request timed out"), "timeout")
        self.assertEqual(r.classify_error("Claude Code CLI not found. Install it"), "missing")
        self.assertEqual(r.classify_error("The CLI request was cancelled."), "cancelled")
        self.assertEqual(r.classify_error("garbled"), "other")


class TestRouting(unittest.TestCase):
    def test_complex_goes_by_priority_not_speed(self):
        c = Clock()
        p, (a, b) = make(c, [("quality", 1, [OK], 9.0), ("fast", 2, [OK], 1.0)])
        a.latency, b.latency = 9.0, 1.0
        self.assertEqual(p.complete(COMPLEX)["routed_via"], "quality")

    def test_simple_goes_to_clearly_faster_backend(self):
        c = Clock()
        p, (a, b) = make(c, [("quality", 1, [OK], 9.0), ("fast", 2, [OK], 1.0)])
        a.latency, b.latency = 9.0, 1.0
        self.assertEqual(p.complete(SIMPLE)["routed_via"], "fast")

    def test_close_latencies_keep_the_top_priority(self):
        c = Clock()
        p, (a, b) = make(c, [("top", 1, [OK], 1.0), ("other", 2, [OK], 1.0)])
        a.latency, b.latency = 1.0, 0.95
        self.assertEqual(p.complete(SIMPLE)["routed_via"], "top")

    def test_unmeasured_backend_is_sampled_first(self):
        c = Clock()
        p, (a, b) = make(c, [("top", 1, [OK], 1.0), ("new", 2, [OK], 1.0)])
        a.latency = 1.0
        self.assertEqual(p.complete(SIMPLE)["routed_via"], "new")
        self.assertIsNotNone(b.latency)

    def test_same_priority_shares_load_by_in_flight(self):
        c = Clock()
        p, (a, b) = make(c, [("acct1", 1, [OK], 1.0), ("acct2", 1, [OK], 1.0)])
        a.latency = b.latency = 1.0
        a.in_flight = 1
        self.assertEqual(p.complete(COMPLEX)["routed_via"], "acct2")

    def test_priority_mode_ignores_speed(self):
        c = Clock()
        p, (a, b) = make(c, [("top", 1, [OK], 9.0), ("fast", 2, [OK], 1.0)], mode="priority")
        a.latency, b.latency = 9.0, 1.0
        self.assertEqual(p.complete(SIMPLE)["routed_via"], "top")

    def test_tool_loop_sticks_with_the_previous_backend(self):
        c = Clock()
        p, (a, b) = make(c, [("top", 1, [OK], 9.0), ("fast", 2, [OK], 1.0)])
        a.latency, b.latency = 9.0, 1.0
        p._last_used = a
        msgs = [*SIMPLE, {"role": "assistant", "content": None}, {"role": "tool", "content": "3 layers"}]
        self.assertEqual(p.complete(msgs)["routed_via"], "top")


class TestFailover(unittest.TestCase):
    def test_quota_fails_over_with_the_same_history_and_cools_down(self):
        c = Clock()
        p, (a, b) = make(c, [("one", 1, [{"error": "usage limit reached"}], 1.0), ("two", 2, [OK], 1.0)])
        msgs = [{"role": "user", "content": "hello"}]
        self.assertEqual(p.complete(msgs)["routed_via"], "two")
        self.assertEqual(a.client.seen[0], b.client.seen[0], "the failed call is repeated whole, on identical history")
        p.complete(msgs)
        self.assertEqual(a.client.calls, 1, "a backend in cool-down is skipped")
        c.t += r.COOLDOWN_SECONDS["quota"] + 1
        self.assertTrue(a.healthy(c()))

    def test_crash_is_treated_as_failure(self):
        c = Clock()
        p, _ = make(c, [("one", 1, [RuntimeError("boom")], 1.0), ("two", 2, [OK], 1.0)])
        self.assertEqual(p.complete(SIMPLE)["routed_via"], "two")

    def test_cancel_does_not_fail_over_or_penalise(self):
        c = Clock()
        p, (a, b) = make(c, [("one", 1, [{"error": "The CLI request was cancelled."}], 1.0), ("two", 2, [OK], 1.0)])
        self.assertIn("error", p.complete(COMPLEX))
        self.assertEqual(b.client.calls, 0)
        self.assertTrue(a.healthy(c()))

    def test_all_failing_reports_each_and_all_cooling_still_tries(self):
        c = Clock()
        p, (a, _b) = make(c, [("one", 1, [{"error": "429"}], 1.0), ("two", 2, [{"error": "signed in?"}], 1.0)])
        res = p.complete(SIMPLE)
        self.assertIn("one:", res["error"])
        self.assertIn("two:", res["error"])
        p.complete(SIMPLE)
        self.assertEqual(a.client.calls, 2, "with every backend cooling the router still tries rather than refusing")

    def test_success_clears_nothing_it_should_not_and_records_latency(self):
        c = Clock()
        p, (a,) = make(c, [("solo", 1, [OK], 2.0)])
        p.complete(SIMPLE)
        self.assertAlmostEqual(a.latency, 2.0)


class TestSpecAndProfiles(unittest.TestCase):
    def test_parse(self):
        mode, entries = r.parse_backend_spec("mode=priority; claude_cli; claude_cli@/x/b ;codex_cli; bogus")
        self.assertEqual(mode, "priority")
        self.assertEqual(entries, [("claude_cli", None), ("claude_cli", "/x/b"), ("codex_cli", None)])
        self.assertEqual(r.parse_backend_spec("")[1], [])

    def test_build_shares_priority_for_one_cli_and_names_accounts(self):
        built = r.build_router("claude_cli; claude_cli@/x/b; codex_cli", lambda p, d: object())
        self.assertEqual([(b.name, b.priority) for b in built.backends], [("claude_cli", 1), ("claude_cli #2", 1), ("codex_cli", 3)])

    def test_empty_spec_raises_so_the_orchestrator_uses_the_stand_in(self):
        with self.assertRaises(ValueError):
            r.build_router("nothing", lambda p, d: object())
        self.assertIn("no backends", r.EmptyRouterClient().complete([])["error"])

    def test_profile_dir_sets_only_that_clis_variable(self):
        c = cb.ClaudeCliClient(profile_dir="/acct/b")
        self.assertEqual(c._child_env()["CLAUDE_CONFIG_DIR"], "/acct/b")
        x = cb.CodexCliClient(profile_dir="/acct/c")
        self.assertEqual(x._child_env()["CODEX_HOME"], "/acct/c")
        with self.assertRaises(cb.CliBridgeError):
            cb.AgyCliClient(profile_dir="/acct/d")

    def test_api_keys_stay_scrubbed_with_a_profile(self):
        import os
        os.environ["OPENAI_API_KEY"] = "k"  # pragma: allowlist secret
        try:
            self.assertNotIn("OPENAI_API_KEY", cb.CodexCliClient(profile_dir="/a")._child_env())
        finally:
            del os.environ["OPENAI_API_KEY"]


class TestProviderSetting(unittest.TestCase):
    def test_router_is_reachable_only_behind_the_experimental_switch_and_is_not_a_dialog_cli(self):
        from unittest import mock

        from cartogen_ai.infrastructure import settings_keys as sk
        self.assertNotIn("router_cli", sk.CLI_PROVIDERS)
        with mock.patch.object(sk, "cli_providers_enabled", return_value=False):
            self.assertEqual(sk.normalize_provider("router_cli"), sk.DEFAULT_PROVIDER)
        with mock.patch.object(sk, "cli_providers_enabled", return_value=True):
            self.assertEqual(sk.normalize_provider("router_cli"), "router_cli")


if __name__ == "__main__":
    unittest.main()
