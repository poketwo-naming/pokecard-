import tempfile
import unittest
from pathlib import Path

from discord.ext import commands

from drop_bot import create_bot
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


if __name__ == "__main__":
    unittest.main()
