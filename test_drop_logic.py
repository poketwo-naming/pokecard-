import random
import unittest

from drop_logic import choose_rated_card, draw_drop


class DropLogicTests(unittest.TestCase):
    def test_card_rate_is_used_as_probability_per_command(self):
        cards = [
            {"id": "rare", "pull_rate": 4},
            {"id": "uncommon", "pull_rate": 2},
            {"id": "filler", "pull_rate": None},
        ]

        self.assertEqual(choose_rated_card(cards, 0.24)["id"], "rare")
        self.assertEqual(choose_rated_card(cards, 0.25)["id"], "uncommon")
        self.assertIsNone(choose_rated_card(cards, 0.75))

    def test_drop_contains_three_distinct_cards_and_only_rate_hit(self):
        cards = [
            {"id": "rare", "pull_rate": 2},
            {"id": "filler-1", "pull_rate": None},
            {"id": "filler-2", "pull_rate": None},
            {"id": "filler-3", "pull_rate": None},
            {"id": "filler-4", "pull_rate": None},
        ]

        drop = draw_drop(cards, random.Random(1))

        self.assertEqual(len(drop), 3)
        self.assertEqual(len({card["id"] for card in drop}), 3)
        self.assertEqual(sum(card["pull_rate"] is not None for card in drop), 1)

    def test_drop_without_rate_hit_still_has_three_filler_cards(self):
        cards = [
            {"id": "rare", "pull_rate": 2},
            {"id": "filler-1", "pull_rate": None},
            {"id": "filler-2", "pull_rate": None},
            {"id": "filler-3", "pull_rate": None},
            {"id": "filler-4", "pull_rate": None},
        ]

        drop = draw_drop(cards, random.Random(2))

        self.assertEqual(len(drop), 3)
        self.assertTrue(all(card["pull_rate"] is None for card in drop))

    def test_rejects_rates_that_cannot_fit_one_pull(self):
        with self.assertRaises(ValueError):
            choose_rated_card(
                [{"pull_rate": 1}, {"pull_rate": 1}],
                0.5,
            )

    def test_small_sets_still_produce_three_card_slots(self):
        card = {"id": "promo", "pull_rate": None}

        drop = draw_drop([card], random.Random(1))

        self.assertEqual(drop, [card, card, card])


if __name__ == "__main__":
    unittest.main()
