"""renders_paused: stop, freeze, thaw, refresh in that order; restores an already-frozen canvas; does nothing without a canvas."""
import unittest

from cartogen_ai.core.canvas_pause import renders_paused


class FakeCanvas:
    def __init__(self, frozen=False):
        self.frozen = frozen
        self.calls = []

    def isFrozen(self):
        return self.frozen

    def stopRendering(self):
        self.calls.append("stop")

    def freeze(self, value):
        self.frozen = value
        self.calls.append(f"freeze={value}")

    def refresh(self):
        self.calls.append("refresh")


class TestRendersPaused(unittest.TestCase):
    def test_order_is_stop_freeze_thaw_refresh(self):
        canvas = FakeCanvas()
        with renders_paused(canvas):
            self.assertTrue(canvas.frozen)
        self.assertEqual(canvas.calls, ["stop", "freeze=True", "freeze=False", "refresh"])

    def test_a_tool_error_still_thaws_the_canvas(self):
        canvas = FakeCanvas()
        with self.assertRaises(RuntimeError), renders_paused(canvas):
            raise RuntimeError("tool failed")
        self.assertFalse(canvas.frozen)

    def test_an_already_frozen_canvas_stays_frozen_and_is_not_refreshed(self):
        canvas = FakeCanvas(frozen=True)
        with renders_paused(canvas):
            pass
        self.assertTrue(canvas.frozen)
        self.assertNotIn("refresh", canvas.calls)

    def test_without_a_canvas_it_just_runs(self):
        ran = []
        with renders_paused():
            ran.append(1)
        self.assertEqual(ran, [1])


if __name__ == "__main__":
    unittest.main()
