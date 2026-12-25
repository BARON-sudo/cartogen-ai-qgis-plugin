"""R02 of the 1.20.0 merged findings register (Baron's QGIS audit A02, code audit B1), fixed for 1.20.1: the printed map shows all of its area.

The extent was set while the map was a 20 x 20 mm placeholder, the frame was then resized and shortened without re-zooming, and nothing compared
the map's extent with the data, so Jordan ADM1 printed latitudes 29.56-33.00 of the real 29.19-33.37 and the tool reported success. Offline,
these tests check the containment rule and _fit_main_map's order of work with stand-in items; tests/test_layout_extent_fit_live.py builds real
layouts (A4 and A3, portrait and landscape) in QGIS and reads the extents back."""
import unittest
from unittest import mock

from cartogen_ai.core.agent.tools import layout_tools as lt

JORDAN = (34.95, 29.19, 39.30, 33.37)          # the real ADM1 bounds from the audit
CLIPPED = (34.95, 29.56, 39.30, 33.00)         # what 1.20.0 printed


class _Rect:
    def __init__(self, x0, y0, x1, y1):
        self.b = (x0, y0, x1, y1)

    def xMinimum(self):
        return self.b[0]

    def yMinimum(self):
        return self.b[1]

    def xMaximum(self):
        return self.b[2]

    def yMaximum(self):
        return self.b[3]

    def isNull(self):
        return False

    def width(self):
        return self.b[2] - self.b[0]

    def height(self):
        return self.b[3] - self.b[1]


class _Map:
    """A map item whose zoomToExtent shows `after_zoom` (the target grown to the frame's shape, or a clipped extent to simulate a failure)."""

    def __init__(self, after_zoom):
        self.after_zoom = after_zoom
        self.shown = _Rect(*CLIPPED)
        self.calls = []

    def zoomToExtent(self, rect):
        self.calls.append(("zoom", rect.b))
        self.shown = _Rect(*self.after_zoom)

    def extent(self):
        return self.shown

    def mapRotation(self):
        return 0.0

    def scale(self):
        return 2_500_000.0

    def crs(self):
        return None

    def refresh(self):
        self.calls.append(("refresh",))


class TestContainmentRule(unittest.TestCase):
    def test_the_1_20_0_print_does_not_count_as_showing_jordan(self):
        self.assertFalse(lt.extent_fully_shown(CLIPPED, JORDAN))

    def test_a_wider_frame_shows_it(self):
        self.assertTrue(lt.extent_fully_shown((34.0, 29.19, 40.25, 33.37), JORDAN))

    def test_rounding_at_the_edge_is_not_a_clip_but_a_real_cut_is(self):
        self.assertTrue(lt.extent_fully_shown((34.95 + 1e-9, 29.19, 39.30, 33.37), JORDAN))
        self.assertFalse(lt.extent_fully_shown((34.95 + 0.01, 29.19, 39.30, 33.37), JORDAN))

    def test_missing_or_non_finite_bounds_never_pass(self):
        self.assertFalse(lt.extent_fully_shown(None, JORDAN))
        self.assertFalse(lt.extent_fully_shown((float("nan"), 0, 1, 1), (0, 0, 1, 1)))


class TestFitMainMap(unittest.TestCase):
    def _layout(self):
        scalebar, info = mock.MagicMock(), mock.MagicMock()
        info.text.return_value = "EPSG:4326 (WGS 84)   |   Scale 1:1,748,289   |   Prepared 2026-12-25"
        layout = mock.MagicMock()
        layout.itemById.side_effect = {"SCALEBAR": scalebar, "MAP_INFO": info}.get
        return layout, scalebar, info

    def test_it_zooms_to_the_target_then_replans_the_scale_bar_and_rewrites_the_scale_line(self):
        layout, scalebar, info = self._layout()
        map_item = _Map(after_zoom=(34.0, 29.19, 40.25, 33.37))
        with mock.patch.object(lt, "_fit_scalebar_labels") as fit:
            error = lt._fit_main_map(layout, map_item, _Rect(*JORDAN), 109.5)
        self.assertIsNone(error)
        self.assertEqual(map_item.calls[0], ("zoom", JORDAN))
        fit.assert_called_once_with(scalebar, map_item, 109.5)
        info.setText.assert_called_once()
        self.assertEqual(info.setText.call_args[0][0], "EPSG:4326 (WGS 84)   |   Scale 1:2,500,000   |   Prepared 2026-12-25")

    def test_a_map_that_still_cuts_the_data_is_an_error_not_a_success(self):
        layout, _scalebar, info = self._layout()
        map_item = _Map(after_zoom=CLIPPED)
        with mock.patch.object(lt, "_fit_scalebar_labels"):
            error = lt._fit_main_map(layout, map_item, _Rect(*JORDAN), 90)
        self.assertIn("leave out part of the area", error)
        info.setText.assert_not_called()

    def test_with_no_known_target_nothing_is_zoomed_or_claimed(self):
        layout, _s, _i = self._layout()
        map_item = _Map(after_zoom=JORDAN)
        self.assertIsNone(lt._fit_main_map(layout, map_item, None, 90))
        self.assertEqual(map_item.calls, [])


class TestWithScale(unittest.TestCase):
    def test_only_the_scale_part_changes(self):
        self.assertEqual(lt.with_scale("EPSG:4326 (WGS 84)   |   Scale 1:64,130   |   Prepared 2026-12-25", 1236290.4),
                         "EPSG:4326 (WGS 84)   |   Scale 1:1,236,290   |   Prepared 2026-12-25")
        self.assertEqual(lt.with_scale("CRS unknown   |   Scale unavailable", 5000), "CRS unknown   |   Scale 1:5,000")
        self.assertEqual(lt.with_scale("no scale here", 5000), "no scale here")


class TestCreatePrintLayoutCallsTheFit(unittest.TestCase):
    def test_the_fit_runs_after_page_scaling(self):
        # Order matters: the fit must come after scale_layout (the last step that changes the frame) and before the export.
        import inspect
        source = inspect.getsource(lt.create_print_layout)
        self.assertLess(source.index("scale_layout(layout"), source.index("_fit_main_map("))
        self.assertLess(source.index("_fit_main_map("), source.index("_export_layout(layout"))


if __name__ == "__main__":
    unittest.main()
