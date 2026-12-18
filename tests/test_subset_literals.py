import unittest

from cartogen_ai.core.validators.subset_literals import sql_safe_booleans as f


class SqlSafeBooleans(unittest.TestCase):
    def test_bare_words_become_numbers(self):
        self.assertEqual(f('"name" IS NOT NULL AND TRUE'), '"name" IS NOT NULL AND 1')
        self.assertEqual(f("x = false or y = True"), "x = 0 or y = 1")
        self.assertEqual(f("TRUE"), "1")

    def test_quoted_text_and_longer_words_untouched(self):
        self.assertEqual(f("\"TRUE\" = 'TRUE'"), "\"TRUE\" = 'TRUE'")
        self.assertEqual(f("is_true = 1 AND truest > 2"), "is_true = 1 AND truest > 2")
        self.assertEqual(f("name = 'it''s TRUE'"), "name = 'it''s TRUE'")

    def test_empty(self):
        self.assertEqual(f(None), "")


if __name__ == "__main__":
    unittest.main()
