import unittest

from cartogen_ai.core.agent.tools import vector_tools


class TestObfuscationMethodWords(unittest.TestCase):
    """Smoke run 2026-12-15 row E2: the card asked for the radius method and the reply named only 'jitter'."""

    def test_every_method_has_a_plain_description_and_jitter_says_radius(self):
        words = vector_tools._OBFUSCATION_METHOD_WORDS
        self.assertEqual(set(words), {"jitter", "grid_snap", "admin_unit_snap"})
        self.assertIn("radius", words["jitter"])


if __name__ == "__main__":
    unittest.main()
