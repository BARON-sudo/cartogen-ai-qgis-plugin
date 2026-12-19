"""core/canvas_pause: the canvas is stopped, frozen and redrawn around a tool, and a missing canvas changes nothing (PLAN-102)."""
import unittest
from unittest import mock

from cartogen_ai.core import canvas_pause, reentry


class FakeCanvas:
    def __init__(self, drawing=False, frozen=False, fail=False):
        self.drawing, self.frozen, self.fail = drawing, frozen, fail
        self.calls = []

    def isFrozen(self):
        return self.frozen

    def isDrawing(self):
        return self.drawing

    def freeze(self, value):
        self.frozen = value
        self.calls.append(("freeze", value))

    def stopRendering(self):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append(("stop",))
        self.drawing = False

    def waitWhileRendering(self):
        self.calls.append(("wait", reentry.busy()))

    def refresh(self):
        self.calls.append(("refresh",))


class TestPaused(unittest.TestCase):
    def test_no_canvas_runs_the_block_untouched(self):
        with mock.patch.object(canvas_pause, "_canvas", return_value=None), canvas_pause.paused():
            ran = True
        self.assertTrue(ran)

    def test_a_draw_in_flight_is_stopped_and_awaited_before_the_block_and_redrawn_after(self):
        canvas = FakeCanvas(drawing=True)
        with canvas_pause.paused(canvas):
            self.assertTrue(canvas.frozen)
            self.assertEqual(canvas.calls[:3], [("freeze", True), ("stop",), ("wait", True)])     # the dispatcher is told to refuse nested calls while waiting
            self.assertFalse(reentry.busy())
        self.assertFalse(canvas.frozen)
        self.assertEqual(canvas.calls[-1], ("refresh",))

    def test_an_idle_canvas_is_frozen_but_not_redrawn(self):
        canvas = FakeCanvas(drawing=False)
        with canvas_pause.paused(canvas), mock.patch.object(canvas_pause, "_layer_ids", return_value=frozenset()):
            pass
        self.assertEqual(canvas.calls, [("freeze", True), ("freeze", False)])

    def test_new_layers_trigger_a_redraw(self):
        canvas = FakeCanvas(drawing=False)
        ids = iter([frozenset(), frozenset({"a"})])
        with mock.patch.object(canvas_pause, "_layer_ids", side_effect=lambda: next(ids)), canvas_pause.paused(canvas):
            pass
        self.assertEqual(canvas.calls[-1], ("refresh",))

    def test_a_canvas_that_was_already_frozen_stays_frozen(self):
        canvas = FakeCanvas(drawing=True, frozen=True)
        with canvas_pause.paused(canvas):
            pass
        self.assertTrue(canvas.frozen)
        self.assertNotIn(("refresh",), canvas.calls)

    def test_a_failing_canvas_never_stops_the_tool(self):
        canvas = FakeCanvas(drawing=True, fail=True)
        with canvas_pause.paused(canvas):
            ran = True
        self.assertTrue(ran)

    def test_the_block_runs_when_it_raises_and_the_canvas_is_released(self):
        canvas = FakeCanvas(drawing=True)
        with self.assertRaises(ValueError), canvas_pause.paused(canvas):
            raise ValueError("tool failed")
        self.assertFalse(canvas.frozen)


if __name__ == "__main__":
    unittest.main()
