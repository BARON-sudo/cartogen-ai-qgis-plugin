"""C47A file guard (owner's Windows test run, 2027-01-02), real QGIS in the CI live job: a successful result that lists a file that is not on disk is a
failure by the time the model sees it."""
import os
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestAToolResultWithAMissingFileFails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def test_the_result_gate_turns_it_into_a_failure(self):
        from cartogen_ai.core.agent import result_gate
        gone = os.path.join(tempfile.mkdtemp(prefix="cartogen_gone_"), "District_1.pdf")
        result = result_gate.attach_checks("export_layout_atlas", {"success": True, "output_files": [gone]}, "PUBLISH")
        self.assertFalse(result["success"])
        self.assertEqual(result["missing_files"], [gone])


if __name__ == "__main__":
    unittest.main()
