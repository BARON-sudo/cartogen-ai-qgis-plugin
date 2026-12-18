"""core/expression_quote.py and the tools that build an expression from a field name (audit 2026-12-18)."""
import unittest

from cartogen_ai.core.expression_quote import quote_column, quote_text
from cartogen_ai.core.agent.tools import export_tools, humanitarian_style


class TestQuoting(unittest.TestCase):
    def test_a_plain_name_is_wrapped(self):
        self.assertEqual(quote_column("pop"), '"pop"')

    def test_a_double_quote_in_a_column_name_is_doubled(self):
        self.assertEqual(quote_column('pop"2020'), '"pop""2020"')

    def test_a_single_quote_in_a_text_value_is_doubled(self):
        self.assertEqual(quote_text("O'Brien"), "'O''Brien'")

    def test_non_text_is_converted(self):
        self.assertEqual(quote_column(5), '"5"')


class TestToolsUseIt(unittest.TestCase):
    def test_temporal_filter_survives_a_quote_in_the_field_name(self):
        expr = export_tools._temporal_subset_expression('st"art', 'en"d', "2024-01-31")
        self.assertEqual(expr, '"st""art" <= \'2024-01-31\' AND ("en""d" IS NULL OR "en""d" >= \'2024-01-31\')')

    def test_temporal_filter_without_end_field_is_unchanged(self):
        self.assertEqual(export_tools._temporal_subset_expression("start", None, "2024-01-31"), "\"start\" <= '2024-01-31'")

    def test_road_rules_quote_the_highway_field(self):
        rules = humanitarian_style.road_rules('high"way')
        self.assertTrue(all(r[1].startswith('"high""way" IN (') for r in rules if "ELSE" not in r[1]))

    def test_default_road_rule_text_is_unchanged(self):
        first = humanitarian_style.road_rules()[0][1]
        self.assertTrue(first.startswith('"highway" IN (\''))


if __name__ == "__main__":
    unittest.main()
