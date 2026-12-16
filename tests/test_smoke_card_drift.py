"""A smoke-run card must not say something the plugin, the fixtures or the tool list no longer match (about a third of the Partial/Fail rows of the 2026-12-15 run were the card's fault:
a 'Not built yet' line the screen had dropped, a heading that was not there, a file the row never writes). See tools/smoke_card_drift.py for what is checked and how the baseline works."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import smoke_card_drift as drift  # noqa: E402


class TestCardsMatchTheCode(unittest.TestCase):
    def test_no_card_quotes_text_that_is_not_in_the_plugin_or_names_something_that_does_not_exist(self):
        fresh = {k: v for k, v in drift.new_findings().items() if v}
        self.assertFalse(fresh, "A card (or the code it quotes) changed and the two no longer match. Fix the card; if the words are ones the MODEL says or the tester types, "
                                "run `python tools/smoke_card_drift.py --update` and say so in the pull request.\n" + "\n".join(f"  {k}: {x}" for k, v in fresh.items() for x in v))

    def test_the_check_notices_a_made_up_phrase(self):
        card = {"id": "X1", "starts_from": "", "do": "Look for the line 'A heading nobody ever wrote' and the tool `fetch_nothing_at_all`.", "expect": "", "pass_if": ""}
        original = drift.cards
        drift.cards = lambda: [card]
        self.addCleanup(lambda: setattr(drift, "cards", original))
        found = drift.findings()
        self.assertIn("X1|A heading nobody ever wrote", found["quotes"])
        self.assertIn("X1|fetch_nothing_at_all", found["names"])

    def test_the_baseline_only_lists_things_that_still_exist(self):
        import json
        base = json.loads(drift.BASELINE.read_text(encoding="utf-8"))
        current = drift.findings()
        stale = [f"{k}: {x}" for k, v in base.items() for x in v if x not in set(current.get(k, []))]
        self.assertFalse(stale, "these baseline entries no longer apply (the card or the code changed): run `python tools/smoke_card_drift.py --update`\n" + "\n".join(stale[:20]))


if __name__ == "__main__":
    unittest.main()
