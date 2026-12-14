import random
import unittest

from drop_logic import (
    choose_rated_card,
    draw_drop,
    draw_mixed_drop,
    drop_rarity,
    pokevalues_rarity,
)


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

    def test_wishlist_count_reduces_rated_probability(self):
        cards = [{"id": "rare", "pull_rate": 4}]
        self.assertIsNotNone(choose_rated_card(cards, 0.24))
        self.assertIsNone(choose_rated_card(cards, 0.13, {"rare": 1}))
        self.assertIsNotNone(choose_rated_card(cards, 0.12, {"rare": 1}))

    def test_labeled_shiny_rated_card_is_rarer_than_its_published_rate(self):
        cards = [{"id": "shiny", "name": "Eevee", "rarity": "Rare Shiny", "pull_rate": 4}]
        self.assertIsNotNone(choose_rated_card(cards, 0.0049))
        self.assertIsNone(choose_rated_card(cards, 0.005))
        self.assertIsNone(choose_rated_card(cards, 0.0026, {"shiny": 1}))

    def test_wishlist_count_reduces_filler_and_mixed_card_selection(self):
        cards = [{"id": str(i), "rarity": "Common", "pull_rate": None} for i in range(5)]
        counts = {"0": 9}
        named_rng = random.Random(7)
        mixed_rng = random.Random(7)
        named = sum(
            card["id"] == "0"
            for _ in range(3000)
            for card in draw_drop(cards, named_rng, counts)
        )
        mixed = sum(
            card["id"] == "0"
            for _ in range(3000)
            for card in draw_mixed_drop([{"cards": cards}], mixed_rng, counts)
        )
        self.assertLess(named, 500)
        self.assertLess(mixed, 500)

    def test_wishlist_weight_also_applies_across_rarities(self):
        cards = [{"id": "common", "rarity": "Common"}] + [
            {"id": str(i), "rarity": "Rare"} for i in range(5)
        ]
        def common_count(wishlist_counts):
            rng = random.Random(12)
            return sum(
                card["id"] == "common"
                for _ in range(2000)
                for card in draw_mixed_drop([{"cards": cards}], rng, wishlist_counts)
            )
        self.assertLess(common_count({"common": 99}), common_count({}) / 3)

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

    def test_low_luck_scale_reduces_good_card_rate(self):
        cards = [
            {"id": "common", "rarity": "Common", "pull_rate": 10},
            {"id": "rare", "rarity": "Rare", "pull_rate": 100},
        ]
        normal_hits = 0
        low_luck_hits = 0
        for index in range(1000):
            roll = index / 1000
            normal_hit = choose_rated_card(cards, roll)
            low_luck_hit = choose_rated_card(
                cards, roll, good_card_weight_scale=0.25,
            )
            normal_hits += bool(normal_hit and normal_hit["id"] == "rare")
            low_luck_hits += bool(low_luck_hit and low_luck_hit["id"] == "rare")
        self.assertLess(low_luck_hits, normal_hits)

    def test_guaranteed_good_card_replaces_a_fully_common_drop(self):
        cards = [
            {"id": "common-1", "rarity": "Common"},
            {"id": "common-2", "rarity": "Common"},
            {"id": "common-3", "rarity": "Common"},
            {"id": "rare", "rarity": "Rare"},
        ]

        drop = draw_drop(
            cards, random.Random(1), guarantee_good_card=True
        )

        self.assertTrue(
            any(drop_rarity(card) in {
                "rare", "special", "full_art_special", "rainbow",
                "full_art_rare", "gold", "shiny",
            } for card in drop)
        )

    def test_guaranteed_good_card_raises_when_set_has_no_good_card(self):
        cards = [
            {"id": str(index), "rarity": "Common"} for index in range(3)
        ]

        with self.assertRaisesRegex(ValueError, "rare-or-better"):
            draw_drop(cards, random.Random(1), guarantee_good_card=True)

    def test_mixed_drop_uses_different_sets_when_available(self):
        sets = [
            {"cards": [{"id": f"{set_id}-{i}", "rarity": "Common"} for i in range(3)]}
            for set_id in "abc"
        ]

        for seed in range(100):
            drop = draw_mixed_drop(sets, random.Random(seed))
            self.assertEqual(len(drop), 3)
            self.assertEqual({card["id"][0] for card in drop}, {"a", "b", "c"})

    def test_mixed_drop_can_guarantee_a_good_card_across_sets(self):
        sets = [
            {"cards": [
                {"id": "common-1", "rarity": "Common"},
                {"id": "common-2", "rarity": "Common"},
                {"id": "common-3", "rarity": "Common"},
            ]},
            {"cards": [{"id": "rare", "rarity": "Rare"}]},
        ]

        drop = draw_mixed_drop(
            sets, random.Random(1), guarantee_good_card=True
        )

        self.assertIn("rare", {card["id"] for card in drop})

    def test_mixed_drop_uses_rarity_not_published_pull_rates(self):
        labels = [
            "Common", "Uncommon", "Rare", "Double Rare", "Ultra Rare",
            "Rare Rainbow", "Illustration Rare", "Hyper Rare",
        ]
        sets = [
            {"cards": [
                {
                    "id": f"{index}-{label}",
                    "name": "Charizard-GX" if label == "Ultra Rare" else "Card",
                    "rarity": label,
                    "pull_rate": 1,
                }
                for label in labels
            ]}
            for index in range(3)
        ]
        rng = random.Random(12345)
        counts = {label: 0 for label in labels}
        for _ in range(10000):
            for card in draw_mixed_drop(sets, rng):
                counts[card["rarity"]] += 1

        self.assertEqual(sum(counts.values()), 30000)
        for more_common, less_common in zip(labels, labels[1:]):
            self.assertGreater(counts[more_common], counts[less_common])
        for label, probability in zip(labels, (0.634, 0.2286, 0.1068, 0.0158, 0.0075, 0.0042, 0.0021, 0.001)):
            expected = 30000 * probability
            self.assertLessEqual(abs(counts[label] - expected), max(15, expected * 0.1))

    def test_rarity_labels_and_names_are_classified(self):
        examples = [
            ({"rarity": "Common"}, "common"),
            ({"rarity": "Uncommon"}, "uncommon"),
            ({"rarity": "Rare Holo"}, "rare"),
            ({"rarity": "Rare Holo GX"}, "special"),
            ({"rarity": "Rare", "name": "Charizard ex"}, "special"),
            ({"rarity": "Rare Holo LV.X"}, "special"),
            ({"rarity": "Rare Ultra", "name": "Charizard-GX"}, "full_art_special"),
            ({"rarity": "Ultra Rare", "name": "Erika's Invitation"}, "full_art_rare"),
            ({"rarity": "Full Art GX"}, "full_art_special"),
            ({"rarity": "Rare Rainbow"}, "rainbow"),
            ({"rarity": "Special Illustration Rare"}, "full_art_rare"),
            ({"rarity": "Full Art Rare"}, "full_art_rare"),
            (
                {
                    "id": "swsh10tg-TG16",
                    "number": "TG16",
                    "name": "Galarian Articuno V",
                    "rarity": "Rare Holo V",
                    "set_name": "Astral Radiance Trainer Gallery",
                },
                "full_art_special",
            ),
            (
                {
                    "number": "TG01",
                    "name": "Abomasnow",
                    "rarity": "Trainer Gallery Rare Holo",
                },
                "full_art_rare",
            ),
            (
                {
                    "id": "ja-7",
                    "name": "Incandescent Arcana",
                    "image_url": (
                        "https://cardcodex.com/altaria-swsh11a_ja-74-"
                        "character-rare-from-incandescent-arcana-set.png"
                    ),
                },
                "full_art_rare",
            ),
            ({"rarity": "Mega Hyper Rare"}, "gold"),
            ({"rarity": None}, "rare"),
        ]
        for card, expected in examples:
            with self.subTest(card=card):
                self.assertEqual(drop_rarity(card), expected)

    def test_pokevalues_rarity_names(self):
        examples = [
            ({"rarity": "Common"}, "common"),
            ({"rarity": "Uncommon"}, "uncommon"),
            ({"rarity": "Promo"}, "promo"),
            ({"rarity": "Rare"}, "rare"),
            ({"rarity": "Rare Holo"}, "holo_rare"),
            ({"rarity": "Double Rare"}, "double_rare"),
            ({"rarity": "Rare Ultra"}, "ultra_rare"),
            ({"rarity": "Rare Secret"}, "secret_rare"),
            ({"rarity": "Illustration Rare"}, "illustration_rare"),
            ({"rarity": "Rare Shiny"}, "shiny_rare"),
            ({"rarity": "Special Illustration Rare"}, "special_illustration_rare"),
            ({"rarity": "Hyper Rare"}, "hyper_rare"),
            ({"rarity": "ACE SPEC Rare"}, "ace_spec_rare"),
            ({"rarity": "Rare Rainbow"}, "rainbow_rare"),
            ({"rarity": "Rare Prism Star"}, "prism_rare"),
            ({"rarity": "Radiant Rare"}, "radiant_rare"),
            ({"rarity": "Pikachu Rare"}, "pikachu_rare"),
        ]
        for card, expected in examples:
            with self.subTest(card=card):
                self.assertEqual(pokevalues_rarity(card), expected)

    def test_mixed_drop_reuses_sets_only_when_needed(self):
        sets = [
            {"cards": [{"id": f"{set_id}-{i}"} for i in range(3)]}
            for set_id in "ab"
        ]
        drop = draw_mixed_drop(sets, random.Random(4))
        self.assertEqual({card["id"][0] for card in drop}, {"a", "b"})
        self.assertEqual(len({card["id"] for card in drop}), 3)

    def test_equal_card_records_from_different_sets_are_still_eligible(self):
        card = {"name": "Card", "rarity": "Common"}
        self.assertEqual(
            draw_mixed_drop([{"cards": [card]} for _ in range(3)], random.Random(1)),
            [card] * 3,
        )

    def test_mixed_drop_handles_one_card_and_rejects_empty_sets(self):
        card = {"id": "only", "pull_rate": None}
        self.assertEqual(draw_mixed_drop([{"cards": [card]}], random.Random(1)), [card] * 3)
        with self.assertRaises(ValueError):
            draw_mixed_drop([], random.Random(1))

    def test_mixed_drop_with_only_rated_cards_still_returns_three(self):
        sets = [{"cards": [{"id": "only", "pull_rate": 1}]}]
        self.assertEqual(draw_mixed_drop(sets, random.Random(1)), sets[0]["cards"] * 3)


if __name__ == "__main__":
    unittest.main()
