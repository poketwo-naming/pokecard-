import tempfile
import unittest
from pathlib import Path

from discord.ext import commands

from unittest.mock import patch

from drop_bot import create_bot, create_inventory_embed, select_drop_set
from inventory_store import InventoryStore


class DropCommandTests(unittest.TestCase):
    def test_drop_alias_uses_a_twenty_minute_user_cooldown(self):
        cards = [
            {"id": str(index), "name": f"Card {index}", "image_url": "https://cards.example/card.png"}
            for index in range(3)
        ]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            bot = create_bot([{"name": "Test set", "cards": cards}], store)

        drop = bot.get_command("drop")
        self.assertIs(bot.get_command("d"), drop)
        self.assertEqual(drop._buckets._cooldown.rate, 1)
        self.assertEqual(drop._buckets._cooldown.per, 20 * 60)
        self.assertIs(drop._buckets.type, commands.BucketType.user)

    def test_inventory_is_an_embed_with_card_details(self):
        embed = create_inventory_embed(
            [
                {
                    "name": "Pikachu",
                    "set_name": "Perfect Order",
                    "print_number": 41,
                    "card_code": "ABC123",
                }
            ],
            page=1,
            total_pages=2,
            total=21,
        )

        self.assertIn("Pikachu", embed.description)
        self.assertIn("Perfect Order", embed.description)
        self.assertIn("Print #41", embed.description)
        self.assertIn("ABC123", embed.description)
        self.assertFalse(embed.image.url)

    def test_drop_set_is_random_unless_a_set_is_requested(self):
        sets = [{"name": "Perfect Order"}, {"name": "Phantasmal Flames"}]
        with patch("drop_bot.random.SystemRandom") as system_random:
            system_random.return_value.choice.return_value = sets[1]
            self.assertIs(select_drop_set(sets), sets[1])

        self.assertIs(select_drop_set(sets, "perfect order"), sets[0])

    def test_unknown_requested_set_is_rejected(self):
        with self.assertRaises(ValueError):
            select_drop_set([{"name": "Perfect Order"}], "Unknown Set")


if __name__ == "__main__":
    unittest.main()
