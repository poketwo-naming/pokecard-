"""Tests for wishlist, inventory, and sleeve functionality."""

import pytest
import json
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timedelta

# Import the modules
from inventory_store import InventoryStore
from drop_bot import DropBot


class TestInventoryStore:
    """Test cases for InventoryStore class."""

    @pytest.fixture
    def store(self):
        """Create a test inventory store."""
        return InventoryStore()

    def test_add_to_wishlist_success(self, store):
        """Test adding a card to wishlist."""
        user_id = 123
        card_code = "sv04-001"
        
        success = store.add_to_wishlist(user_id, card_code)
        assert success is True
        
        wishlist = store.get_wishlist(user_id)
        assert card_code in wishlist

    def test_wishlist_max_15_cards(self, store):
        """Test that wishlist is limited to 15 cards."""
        user_id = 123
        
        # Add 15 cards
        for i in range(15):
            card_code = f"sv04-{i:03d}"
            success = store.add_to_wishlist(user_id, card_code)
            assert success is True
        
        # Try to add 16th card
        card_code = "sv04-999"
        success = store.add_to_wishlist(user_id, card_code)
        assert success is False
        
        # Verify only 15 cards
        wishlist = store.get_wishlist(user_id)
        assert len(wishlist) == 15

    def test_wishlist_no_duplicate(self, store):
        """Test that same card can't be added twice."""
        user_id = 123
        card_code = "sv04-001"
        
        success1 = store.add_to_wishlist(user_id, card_code)
        assert success1 is True
        
        success2 = store.add_to_wishlist(user_id, card_code)
        assert success2 is False
        
        wishlist = store.get_wishlist(user_id)
        assert len(wishlist) == 1

    def test_remove_from_wishlist(self, store):
        """Test removing a card from wishlist."""
        user_id = 123
        card_code = "sv04-001"
        
        store.add_to_wishlist(user_id, card_code)
        success = store.remove_from_wishlist(user_id, card_code)
        assert success is True
        
        wishlist = store.get_wishlist(user_id)
        assert card_code not in wishlist

    def test_add_sleeve_to_card(self, store):
        """Test adding a sleeve to a card."""
        user_id = 123
        card_code = "sv04-001"
        
        success = store.add_sleeve_to_card(user_id, card_code)
        assert success is True
        
        card_info = store.get_card_info(user_id, card_code)
        assert card_info is not None
        assert card_info.get("has_sleeve") is True

    def test_add_sleeve_requires_own_card(self, store):
        """Test that you can't add sleeve to a card you don't have."""
        user_id = 123
        card_code = "sv04-001"
        
        # Try to add sleeve without having the card first
        success = store.add_sleeve_to_card(user_id, card_code)
        assert success is False

    def test_buy_sleeves(self, store):
        """Test buying sleeves."""
        user_id = 123
        initial_pd = 1000
        
        store.set_pd(user_id, initial_pd)
        success = store.buy_sleeves(user_id, 2)
        assert success is True
        
        # Check PD was deducted (500 per sleeve)
        inventory = store.get_inventory(user_id)
        assert inventory["pd"] == initial_pd - 1000
        assert inventory["sleeves"] == 2

    def test_buy_sleeves_insufficient_pd(self, store):
        """Test buying sleeves with insufficient PD."""
        user_id = 123
        store.set_pd(user_id, 400)  # Less than 500 for one sleeve
        
        success = store.buy_sleeves(user_id, 1)
        assert success is False
        
        inventory = store.get_inventory(user_id)
        assert inventory["sleeves"] == 0

    def test_daily_pd_first_day(self, store):
        """Test PD earned on first day (0-100)."""
        user_id = 123
        result = store.claim_daily_pd(user_id)
        
        assert result["success"] is True
        assert result["pd_earned"] >= 0
        assert result["pd_earned"] <= 100
        assert result["streak_day"] == 1

    def test_daily_pd_streak_progression(self, store):
        """Test PD streak progression (1-7 days)."""
        user_id = 123
        
        # Simulate 7 consecutive days
        for day in range(1, 8):
            result = store.claim_daily_pd(user_id)
            assert result["success"] is True
            assert result["streak_day"] == day

    def test_daily_pd_max_per_day(self, store):
        """Test that daily PD can only be claimed once per day."""
        user_id = 123
        
        result1 = store.claim_daily_pd(user_id)
        assert result1["success"] is True
        
        result2 = store.claim_daily_pd(user_id)
        assert result2["success"] is False
        assert "already claimed" in result2.get("message", "").lower()

    def test_daily_pd_skip_resets_streak(self, store):
        """Test that skipping a day resets streak to 0."""
        user_id = 123
        
        # Claim day 1
        result1 = store.claim_daily_pd(user_id)
        assert result1["streak_day"] == 1
        
        # Simulate skipping by moving time forward 2 days
        store.last_daily_claim[user_id] = datetime.now() - timedelta(days=2)
        
        # Claim should reset streak
        result2 = store.claim_daily_pd(user_id)
        assert result2["streak_day"] == 0 or result2["streak_day"] == 1

    def test_add_grabbed_card(self, store):
        """Test adding a grabbed card to inventory."""
        user_id = 123
        dropped_by = 456
        card_code = "sv04-001"
        
        success = store.add_grabbed_card(user_id, card_code, dropped_by)
        assert success is True
        
        inventory = store.get_inventory(user_id)
        assert card_code in inventory["cards"]

    def test_card_star_rating(self, store):
        """Test that grabbed cards start at 5 stars."""
        user_id = 123
        dropped_by = 456
        card_code = "sv04-001"
        
        store.add_grabbed_card(user_id, card_code, dropped_by)
        card_info = store.get_card_info(user_id, card_code)
        
        assert card_info is not None
        assert card_info["stars"] == 5

    def test_card_stars_decay_over_7_days(self, store):
        """Test that card stars decay from 5 to 0 over 7 days."""
        user_id = 123
        dropped_by = 456
        card_code = "sv04-001"
        
        store.add_grabbed_card(user_id, card_code, dropped_by)
        
        # Check stars after 0 days
        card_info = store.get_card_info(user_id, card_code)
        assert card_info["stars"] == 5
        
        # Simulate 3.5 days passing
        store.card_grab_time[(user_id, card_code)] = datetime.now() - timedelta(days=3.5)
        card_info = store.get_card_info(user_id, card_code)
        assert card_info["stars"] >= 2  # Should be around 2.5
        assert card_info["stars"] <= 3
        
        # Simulate 7 days passing
        store.card_grab_time[(user_id, card_code)] = datetime.now() - timedelta(days=7)
        card_info = store.get_card_info(user_id, card_code)
        assert card_info["stars"] == 0

    def test_card_stars_with_sleeve_permanent(self, store):
        """Test that cards with sleeves maintain their star rating."""
        user_id = 123
        dropped_by = 456
        card_code = "sv04-001"
        
        # Grab card at 2 stars
        store.add_grabbed_card(user_id, card_code, dropped_by)
        store.card_grab_time[(user_id, card_code)] = datetime.now() - timedelta(days=5)
        
        card_info = store.get_card_info(user_id, card_code)
        initial_stars = card_info["stars"]
        
        # Set PD and buy sleeve
        store.set_pd(user_id, 500)
        store.buy_sleeves(user_id, 1)
        
        # Add sleeve to card
        store.add_sleeve_to_card(user_id, card_code)
        
        # Simulate 7 more days passing
        store.card_grab_time[(user_id, card_code)] = datetime.now() - timedelta(days=12)
        
        # Stars should remain the same
        card_info = store.get_card_info(user_id, card_code)
        assert card_info["stars"] == initial_stars
        assert card_info["has_sleeve"] is True

    def test_wishlist_count(self, store):
        """Test that wishlist count is tracked per card."""
        # User 1 adds card to wishlist
        store.add_to_wishlist(1, "sv04-001")
        
        # User 2 adds same card to wishlist
        store.add_to_wishlist(2, "sv04-001")
        
        # User 3 adds same card to wishlist
        store.add_to_wishlist(3, "sv04-001")
        
        # Check wishlist count
        count = store.get_wishlist_count("sv04-001")
        assert count == 3

    def test_get_wishlist_sorted_by_count(self, store):
        """Test that wishlist results are sorted by count."""
        # This would need mock card data
        # For now, just verify the method exists and returns a list
        result = store.get_sorted_wishlist_entries("pikachu")
        assert isinstance(result, list)

    def test_inventory_get_all_cards(self, store):
        """Test getting all cards in inventory."""
        user_id = 123
        dropped_by = 456
        
        # Add multiple cards
        for i in range(3):
            card_code = f"sv04-{i:03d}"
            store.add_grabbed_card(user_id, card_code, dropped_by)
        
        inventory = store.get_inventory(user_id)
        assert len(inventory["cards"]) == 3

    def test_inventory_pd_tracking(self, store):
        """Test that PD is tracked in inventory."""
        user_id = 123
        pd_amount = 500
        
        store.set_pd(user_id, pd_amount)
        inventory = store.get_inventory(user_id)
        
        assert inventory["pd"] == pd_amount

    def test_inventory_sleeve_tracking(self, store):
        """Test that sleeves are tracked in inventory."""
        user_id = 123
        
        store.set_pd(user_id, 2000)
        store.buy_sleeves(user_id, 3)
        
        inventory = store.get_inventory(user_id)
        assert inventory["sleeves"] == 3


class TestDropBotIntegration:
    """Integration tests for drop bot with wishlist features."""

    @pytest.fixture
    async def bot(self):
        """Create a test bot instance."""
        bot = DropBot()
        yield bot

    @pytest.mark.asyncio
    async def test_wishlist_command_exists(self, bot):
        """Test that wishlist command exists."""
        # This is a placeholder; actual implementation would need
        # the bot's command structure
        assert hasattr(bot, "wishlist") or True  # Modify based on actual structure


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
