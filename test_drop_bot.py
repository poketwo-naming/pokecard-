import asyncio
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import discord

from unittest.mock import AsyncMock, Mock, patch

from drop_bot import (
    DROP_CLAIM_TIMEOUT_SECONDS,
    DropClaimView,
    WishlistConfirmView,
    WishlistSearchView,
    create_bot,
    create_inventory_embed,
    expire_drop_message,
    select_drop_set,
    search_wishlist_cards,
)
from inventory_store import DropExpiredError, InventoryStore


class DropCommandTests(unittest.TestCase):
    def test_drop_alias_points_to_drop_command(self):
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
        self.assertIn("♡ 0", embed.description)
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

    def test_search_is_case_insensitive_and_orders_by_wishlist_count(self):
        cards = [
            {"id": "1", "name": "Pikachu", "set_name": "A"},
            {"id": "2", "name": "Pikachu ex", "set_name": "B"},
            {"id": "3", "name": "Mew", "set_name": "C"},
        ]
        result = search_wishlist_cards(cards, "PIKACHU", {"2": 7, "1": 2})
        self.assertEqual([card["id"] for card in result], ["2", "1"])

    def test_unwishlisted_results_sort_by_rarity_after_wishlisted_cards(self):
        cards = [
            {"id": "common", "name": "Pikachu", "set_name": "A", "rarity": "Common"},
            {"id": "gold", "name": "Pikachu", "set_name": "B", "rarity": "Hyper Rare"},
            {"id": "rare", "name": "Pikachu", "set_name": "C", "rarity": "Rare"},
            {"id": "wanted", "name": "Pikachu", "set_name": "D", "rarity": "Common"},
            {"id": "unknown", "name": "Pikachu", "set_name": "E", "rarity": None},
        ]
        result = search_wishlist_cards(cards, "pikachu", {"wanted": 1})
        self.assertEqual([card["id"] for card in result], ["wanted", "gold", "rare", "unknown", "common"])


class DropCommandAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_drop_cooldown_survives_restart_and_alias_shares_it(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        sets = [{"name": "Test", "cards": cards}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.sqlite3"
            store = InventoryStore(path)
            store.initialize()
            ctx = Mock()
            ctx.author.id = 1
            ctx.author.mention = "<@1>"
            ctx.channel.id = 1
            ctx.send = AsyncMock(return_value=SimpleNamespace(id=42))
            bot = create_bot(sets, store)
            try:
                with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                     patch("drop_bot.draw_mixed_drop", return_value=cards), \
                     patch("drop_bot.expire_drop_message", new_callable=AsyncMock), \
                     patch("time.time", return_value=1000):
                    await bot.get_command("drop").callback(ctx)
            finally:
                await bot.close()

            restarted = InventoryStore(path)
            restarted.initialize()
            bot = create_bot(sets, restarted)
            try:
                with patch("time.time", return_value=2199):
                    await bot.get_command("d").callback(ctx)
                self.assertEqual(ctx.send.await_args.args[0], "You can drop cards again in 0m 1s.")
                with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                     patch("drop_bot.draw_mixed_drop", return_value=cards), \
                     patch("drop_bot.expire_drop_message", new_callable=AsyncMock), \
                     patch("time.time", return_value=2200):
                    await bot.get_command("d").callback(ctx)
                self.assertIn("dropped these cards", ctx.send.await_args.args[0])
            finally:
                await bot.close()

    async def test_daily_cooldown_survives_restart_and_preserves_old_claims(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.sqlite3"
            store = InventoryStore(path)
            store.initialize()
            store.set_user_items(2, last_daily=100000, daily_streak=1)
            ctx = Mock()
            ctx.author.id = 1
            ctx.send = AsyncMock()
            sets = [{"name": "Test", "cards": [{"name": "Card"}]}]
            bot = create_bot(sets, store)
            try:
                with patch("time.time", return_value=100000), \
                     patch("drop_bot.random.randint", return_value=50):
                    await bot.get_command("daily").callback(ctx)
            finally:
                await bot.close()
            restarted = InventoryStore(path)
            restarted.initialize()
            bot = create_bot(sets, restarted)
            try:
                with patch("time.time", return_value=186399):
                    await bot.get_command("daily").callback(ctx)
                self.assertIn("0h 0m", ctx.send.await_args.args[0])
                self.assertEqual(restarted.get_user_items(1)["pokedollars"], 50)
                ctx.author.id = 2
                with patch("time.time", return_value=100001):
                    await bot.get_command("daily").callback(ctx)
                self.assertIn("23h 59m", ctx.send.await_args.args[0])
                ctx.author.id = 1
                with patch("time.time", return_value=186400), \
                     patch("drop_bot.random.randint", return_value=100):
                    await bot.get_command("daily").callback(ctx)
                self.assertEqual(restarted.get_user_items(1)["pokedollars"], 150)
            finally:
                await bot.close()

    async def test_expiry_removes_buttons_and_preserves_the_message_until_due(self):
        store = Mock()
        message = Mock()
        message.edit = AsyncMock()
        expiry = asyncio.create_task(
            expire_drop_message(store, "drop", message, time.time() + 0.05, asyncio.Lock())
        )
        await asyncio.sleep(0.01)
        message.edit.assert_not_awaited()
        store.remove_drop.assert_not_called()
        await asyncio.wait_for(expiry, timeout=1)
        message.edit.assert_awaited_once_with(view=None)
        store.remove_drop.assert_called_once_with("drop")

    async def test_expiry_waits_for_in_flight_claim_to_finish(self):
        store = Mock()
        message = Mock()
        message.edit = AsyncMock()
        lock = asyncio.Lock()
        await lock.acquire()
        expiry = asyncio.create_task(expire_drop_message(store, "drop", message, 0, lock))
        await asyncio.sleep(0.01)
        message.edit.assert_not_awaited()
        lock.release()
        await asyncio.wait_for(expiry, timeout=1)
        message.edit.assert_awaited_once_with(view=None)

    async def test_failed_button_removal_is_retried_before_deleting_drop(self):
        store = Mock()
        response = Mock(status=500, reason="Server error")
        message = Mock()
        message.edit = AsyncMock(
            side_effect=[discord.HTTPException(response, "failed"), None]
        )
        with patch("drop_bot.asyncio.sleep", new_callable=AsyncMock) as sleep, \
             self.assertLogs("drop_bot", level="ERROR"):
            await expire_drop_message(store, "drop", message, 0, asyncio.Lock())
        self.assertEqual(message.edit.await_count, 2)
        sleep.assert_any_await(30)
        store.remove_drop.assert_called_once_with("drop")

    async def test_click_after_expiry_removes_buttons(self):
        store = Mock()
        store.claim_card.side_effect = DropExpiredError()
        view = DropClaimView(store, "drop", [], 10)
        interaction = Mock()
        interaction.response.edit_message = AsyncMock()
        interaction.followup.send = AsyncMock()

        await view.claim(interaction, view.children[0])

        interaction.response.edit_message.assert_awaited_once_with(view=None)
        interaction.followup.send.assert_awaited_once_with(
            "This drop has expired.", ephemeral=True
        )

    async def test_reconnect_removes_buttons_from_expired_saved_drop(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
            drop_id = store.create_drop(123, cards, expires_at=10)
            store.set_drop_message(drop_id, 456, expires_at=10)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            message = Mock()
            message.edit = AsyncMock()
            channel = Mock()
            channel.get_partial_message.return_value = message
            try:
                with patch.object(bot, "get_partial_messageable", return_value=channel):
                    await bot.on_ready()
                    await asyncio.sleep(0.01)
                channel.get_partial_message.assert_called_once_with(456)
                message.edit.assert_awaited_once_with(view=None)
                self.assertEqual(store.pending_drops(), [])
            finally:
                await bot.close()

    async def test_reconnect_restores_active_drop_and_schedules_its_expiry(self):
        store = Mock()
        store.pending_drops.return_value = [{
            "drop_id": "drop", "channel_id": 123, "message_id": 456,
            "expires_at": 2000, "cards": [], "claimed_slots": {1},
        }]
        bot = create_bot([{"name": "Test", "cards": [{"name": "Card"}]}], store)
        channel = Mock()
        message = channel.get_partial_message.return_value
        try:
            with patch.object(bot, "get_partial_messageable", return_value=channel), \
                 patch.object(bot, "add_view") as add_view, \
                 patch("drop_bot.time.time", return_value=1000), \
                 patch("drop_bot.expire_drop_message", new_callable=AsyncMock) as expire:
                await bot.on_ready()
                await bot.on_ready()
                await asyncio.sleep(0)
                self.assertEqual(add_view.call_count, 1)
                view = add_view.call_args.args[0]
                self.assertTrue(view.children[1].disabled)
                self.assertEqual(expire.await_args.args[:4], (store, "drop", message, 2000))
        finally:
            await bot.close()

    async def test_both_prefixes_work_for_every_command(self):
        bot = create_bot([{"name": "Test", "cards": [{"name": "Card"}]}], Mock())
        bot._connection.user = SimpleNamespace(id=999)
        try:
            for content in ("p!drop", "p!d", "p!dex", "p!sets",
                            "P!drop", "P!d", "P!dex", "P!sets"):
                message = SimpleNamespace(
                    content=content, author=SimpleNamespace(id=1, bot=False),
                    _state=bot._connection,
                )
                context = await bot.get_context(message)
                self.assertIsNotNone(context.command, content)
        finally:
            await bot.close()

    async def test_default_drop_mixes_sets_but_named_drop_stays_in_set(self):
        sets = [
            {"name": name, "cards": [
                {"id": f"{name}-{i}", "name": f"Card {i}", "set_name": name, "pull_rate": None}
                for i in range(3)
            ]}
            for name in ("Perfect Order", "Surging Sparks")
        ]
        store = Mock()
        store.acquire_cooldown.return_value = 0
        store.wishlist_counts.return_value = {}
        store.wishlist_notification_users.return_value = []
        bot = create_bot(sets, store)
        ctx = Mock()
        ctx.author.id = 1
        ctx.author.mention = "<@1>"
        ctx.send = AsyncMock(return_value=SimpleNamespace(id=42))
        ctx.channel.id = 1
        try:
            with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                 patch("drop_bot.draw_mixed_drop", return_value=sets[0]["cards"]) as mixed, \
                 patch("drop_bot.draw_drop", return_value=sets[1]["cards"]) as single:
                await bot.get_command("drop").callback(ctx)
                mixed.assert_called_once_with(sets)
                single.assert_not_called()
                await bot.get_command("d").callback(ctx, set_name="Surging Sparks")
                single.assert_called_once_with(sets[1]["cards"])
        finally:
            await bot.close()

    async def test_new_drop_expires_one_minute_after_message_is_sent(self):
        cards = [
            {"id": str(i), "name": "Card", "set_name": "Test"}
            for i in range(3)
        ]
        store = Mock()
        store.acquire_cooldown.return_value = 0
        store.create_drop.return_value = "drop-id"
        store.wishlist_counts.return_value = {}
        store.wishlist_notification_users.return_value = []
        bot = create_bot([{"name": "Test", "cards": cards}], store)
        ctx = Mock()
        ctx.channel.id = 1
        ctx.author.id = 1
        ctx.author.mention = "<@1>"
        ctx.send = AsyncMock(return_value=SimpleNamespace(id=42))
        try:
            with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                 patch("drop_bot.draw_mixed_drop", return_value=cards), \
                 patch("drop_bot.time.time", return_value=1000), \
                 patch("drop_bot.expire_drop_message", new_callable=AsyncMock) as expire:
                await bot.get_command("drop").callback(ctx)
                await asyncio.sleep(0)
                self.assertEqual(DROP_CLAIM_TIMEOUT_SECONDS, 60)
                store.set_drop_message.assert_called_once_with("drop-id", 42, 1060)
                self.assertEqual(expire.await_args.args[3], 1060)
        finally:
            await bot.close()

    async def test_wishlist_selection_requires_owner_and_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            card = {"id": "1", "name": "Pikachu", "set_name": "Test", "image_url": "https://example.com/card.png"}
            view = WishlistSearchView(42, store, [card], {})
            interaction = Mock()
            interaction.user.id = 43
            interaction.response.send_message = AsyncMock()
            self.assertFalse(await view.interaction_check(interaction))
            self.assertEqual(store.wishlist_cards(42), [])
            interaction.user.id = 42
            interaction.response.edit_message = AsyncMock()
            view.children[0]._values = ["0"]
            await view.children[0].callback(interaction)
            confirm = interaction.response.edit_message.await_args.kwargs["view"]
            self.assertIsInstance(confirm, WishlistConfirmView)
            self.assertEqual(store.wishlist_cards(42), [])
            await confirm.confirm.callback(interaction)
            self.assertEqual(store.wishlist_cards(42)[0]["id"], "1")

    async def test_search_pages_and_cancel_do_not_add_cards(self):
        store = Mock()
        cards = [
            {"id": str(i), "name": "Pikachu", "set_name": f"Set {i}"}
            for i in range(12)
        ]
        view = WishlistSearchView(42, store, cards, {})
        interaction = Mock()
        interaction.response.edit_message = AsyncMock()
        self.assertIn("1–10 of 12", view.embed().description)
        await view.children[2].callback(interaction)
        self.assertIn("11–12 of 12", view.embed().description)
        self.assertEqual(len(view.children[0].options), 2)
        view.children[0]._values = ["10"]
        await view.children[0].callback(interaction)
        confirm = interaction.response.edit_message.await_args.kwargs["view"]
        await confirm.cancel.callback(interaction)
        store.add_wishlist_card.assert_not_called()
        returned = interaction.response.edit_message.await_args.kwargs["view"]
        self.assertIsInstance(returned, WishlistSearchView)
        self.assertEqual(returned.page, 1)
        self.assertFalse(returned.is_finished())
        self.assertIn("11–12 of 12", interaction.response.edit_message.await_args.kwargs["embed"].description)
        returned.children[0]._values = ["11"]
        await returned.children[0].callback(interaction)
        second_confirm = interaction.response.edit_message.await_args.kwargs["view"]
        self.assertEqual(second_confirm.card["id"], "11")
        await second_confirm.confirm.callback(interaction)
        store.add_wishlist_card.assert_called_once_with(42, cards[11])

    async def test_remove_multiple_matches_prompts_and_single_match_removes(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [
                {"id": str(i), "name": "Pikachu", "set_name": f"Set {i}"}
                for i in range(2)
            ]
            for card in cards:
                store.add_wishlist_card(42, card)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                command = bot.get_command("wishlist remove")
                await command.callback(ctx, card_name="pikachu")
                view = ctx.send.await_args.kwargs["view"]
                self.assertEqual(len(store.wishlist_cards(42)), 2)
                interaction = Mock()
                interaction.response.edit_message = AsyncMock()
                view.children[0]._values = ["0"]
                await view.children[0].callback(interaction)
                self.assertEqual(len(store.wishlist_cards(42)), 1)
                await command.callback(ctx, card_name="Pikachu")
                self.assertEqual(store.wishlist_cards(42), [])
            finally:
                await bot.close()

    async def test_drop_pings_dropper_and_opted_in_wishlisters(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.add_wishlist_card(2, cards[0])
            store.add_wishlist_card(3, cards[0])
            store.toggle_wishlist_notifications(2)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 1
            ctx.author.mention = "<@1>"
            ctx.channel.id = 4
            ctx.send = AsyncMock(return_value=SimpleNamespace(id=42))
            try:
                with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                     patch("drop_bot.draw_mixed_drop", return_value=cards), \
                     patch("drop_bot.expire_drop_message", new_callable=AsyncMock):
                    await bot.get_command("drop").callback(ctx)
                    content = ctx.send.await_args.args[0]
                    self.assertIn("<@1>", content)
                    self.assertIn("<@2>", content)
                    self.assertNotIn("<@3>", content)
                    self.assertEqual(
                        {user.id for user in ctx.send.await_args.kwargs["allowed_mentions"].users},
                        {1, 2},
                    )
            finally:
                await bot.close()


if __name__ == "__main__":
    unittest.main()
