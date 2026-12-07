import tempfile
import time
import unittest
from pathlib import Path

from inventory_store import (
    InsufficientItemsError,
    InventoryStore,
    TradeExpiredError,
    TradeNotFoundError,
)


def cards():
    return [
        {
            "id": f"card-{i}",
            "name": f"Card {i}",
            "set_name": "Test Set",
            "image_url": "https://example.com/card.png",
            "rarity": "Rare",
        }
        for i in range(3)
    ]


class TradeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"
        self.store = InventoryStore(self.db_path)
        self.store.initialize()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_create_trade(self):
        """Test creating a trade request."""
        trade_id = self.store.create_trade(123, 456)
        self.assertIsNotNone(trade_id)
        
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["initiator_id"], 123)
        self.assertEqual(trade["responder_id"], 456)
        self.assertEqual(trade["status"], "pending")

    def test_add_to_trade_with_pd(self):
        """Test adding PD to a trade."""
        trade_id = self.store.create_trade(123, 456)
        
        # Give user some PD
        self.store.set_user_items(123, pokedollars=1000)
        
        # Add PD to trade
        self.store.add_to_trade(trade_id, 123, pokedollars=500)
        
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["initiator_pokedollars"], 500)

    def test_add_to_trade_with_sleeves(self):
        """Test adding sleeves to a trade."""
        trade_id = self.store.create_trade(123, 456)
        
        # Give user some sleeves
        self.store.set_user_items(123, sleeves=5)
        
        # Add sleeves to trade
        self.store.add_to_trade(trade_id, 123, sleeves=2)
        
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["initiator_sleeves"], 2)

    def test_add_to_trade_with_cards(self):
        """Test adding cards to a trade."""
        # Create drop and claim card
        drop_id = self.store.create_drop(999, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=123, now=10)
        card_code = claimed["card_code"]
        
        trade_id = self.store.create_trade(123, 456)
        
        # Add card to trade
        self.store.add_to_trade(trade_id, 123, card_codes=[card_code])
        
        trade = self.store.get_trade(trade_id)
        self.assertIn(card_code, trade["initiator_cards_json"])

    def test_insufficient_pd_raises_error(self):
        """Test that insufficient PD raises an error."""
        trade_id = self.store.create_trade(123, 456)
        
        # User has no PD
        self.store.set_user_items(123, pokedollars=100)
        
        # Try to add more PD than user has
        with self.assertRaises(InsufficientItemsError):
            self.store.add_to_trade(trade_id, 123, pokedollars=500)

    def test_accept_trade(self):
        """Test accepting a trade."""
        trade_id = self.store.create_trade(123, 456)
        
        self.store.accept_trade(trade_id, 456)
        
        trade = self.store.get_trade(trade_id)
        self.assertTrue(trade["responder_accepted"])

    def test_decline_trade(self):
        """Test declining a trade."""
        trade_id = self.store.create_trade(123, 456)
        
        self.store.decline_trade(trade_id, 456)
        
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["status"], "declined")

    def test_complete_trade(self):
        """Test completing a trade."""
        # Create drop and claim cards
        drop_id = self.store.create_drop(999, cards(), expires_at=100, dropper_id=999)
        claimed1 = self.store.claim_card(drop_id, 0, owner_id=123, now=10)
        claimed2 = self.store.claim_card(drop_id, 1, owner_id=456, now=10)
        card_code_1 = claimed1["card_code"]
        card_code_2 = claimed2["card_code"]
        
        # Set up users with items
        self.store.set_user_items(123, pokedollars=1000, sleeves=5)
        self.store.set_user_items(456, pokedollars=500, sleeves=3)
        
        # Create trade
        trade_id = self.store.create_trade(123, 456)
        
        # Add items to trade
        self.store.add_to_trade(trade_id, 123, card_codes=[card_code_1], pokedollars=200, sleeves=1)
        self.store.add_to_trade(trade_id, 456, card_codes=[card_code_2], pokedollars=100, sleeves=2)
        
        # Accept and confirm
        self.store.accept_trade(trade_id, 456)
        self.store.confirm_trade(trade_id, 123)  # First player confirms
        
        # Check trade is not yet completed
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["status"], "pending")
        
        # Second player confirms to complete
        self.store.confirm_trade(trade_id, 456)
        
        # Check trade is now completed
        trade = self.store.get_trade(trade_id)
        self.assertEqual(trade["status"], "completed")
        
        # Check items were transferred
        card1_detail = self.store.card_detail(card_code_1)
        card2_detail = self.store.card_detail(card_code_2)
        self.assertEqual(card1_detail["owner_id"], 456)  # Transferred to responder
        self.assertEqual(card2_detail["owner_id"], 123)  # Transferred to initiator
        
        # Check PD was transferred
        user1_items = self.store.get_user_items(123)
        user2_items = self.store.get_user_items(456)
        self.assertEqual(user1_items["pokedollars"], 1000 - 200 + 100)  # 900
        self.assertEqual(user2_items["pokedollars"], 500 - 100 + 200)   # 600
        
        # Check sleeves were transferred
        self.assertEqual(user1_items["sleeves"], 5 - 1 + 2)  # 6
        self.assertEqual(user2_items["sleeves"], 3 - 2 + 1)  # 2

    def test_expired_trade_cannot_be_modified(self):
        """Test that expired trades cannot be modified."""
        trade_id = self.store.create_trade(123, 456, now=0)
        
        # Set current time beyond expiry
        with self.assertRaises(TradeExpiredError):
            self.store.add_to_trade(trade_id, 123, pokedollars=100, now=4000)

    def test_get_active_trades(self):
        """Test getting active trades for a user."""
        trade_id_1 = self.store.create_trade(123, 456)
        trade_id_2 = self.store.create_trade(123, 789)
        trade_id_3 = self.store.create_trade(999, 123)
        
        # Complete one trade
        self.store.accept_trade(trade_id_1, 456)
        self.store.set_user_items(123, pokedollars=100)
        self.store.set_user_items(456, pokedollars=100)
        self.store.confirm_trade(trade_id_1, 123)
        self.store.confirm_trade(trade_id_1, 456)  # Both must confirm to complete
        
        # Get active trades
        active_trades = self.store.get_active_trades(123)
        
        # Should have 2 active trades (one initiated, one received)
        self.assertEqual(len(active_trades), 2)
        trade_ids = {trade["trade_id"] for trade in active_trades}
        self.assertIn(trade_id_2, trade_ids)
        self.assertIn(trade_id_3, trade_ids)
        self.assertNotIn(trade_id_1, trade_ids)

    def test_active_trade_is_recoverable_after_an_in_memory_state_reset(self):
        trade_id = self.store.create_trade(123, 456)

        restarted = InventoryStore(self.db_path)
        restarted.initialize()

        self.assertEqual(
            [trade["trade_id"] for trade in restarted.get_active_trades(123)],
            [trade_id],
        )
        self.assertEqual(
            [trade["trade_id"] for trade in restarted.get_active_trades(456)],
            [trade_id],
        )


if __name__ == "__main__":
    unittest.main()
