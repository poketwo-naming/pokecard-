import asyncio
import json
import math
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import discord

from unittest.mock import AsyncMock, Mock, patch

from drop_bot import (
    CommandsPaginationView,
    DROP_CLAIM_TIMEOUT_SECONDS,
    DropClaimView,
    WishlistConfirmView,
    WishlistSearchView,
    create_bot,
    create_commands_embed,
    create_inventory_embed,
    expire_drop_message,
    grade_star_requirement,
    grading_range,
    load_drop_data,
    parse_market_price,
    select_drop_set,
    search_wishlist_cards,
)
from inventory_store import DropExpiredError, InventoryStore


class DropCommandTests(unittest.TestCase):
    def test_commands_embed_has_fifteen_commands_per_page(self):
        entries = [
            (f"command {index}", f"Description {index}")
            for index in range(16)
        ]

        first = create_commands_embed(entries, 1, 2)
        second = create_commands_embed(entries, 2, 2)

        self.assertEqual(first.description.count("\n") + 1, 15)
        self.assertIn("command 15", second.description)
        self.assertIn("15 per page", first.footer.text)

    def test_market_price_supports_pd_and_golden_bottle_caps(self):
        self.assertEqual(parse_market_price(["500pd"]), ("pd", 500))
        self.assertEqual(
            parse_market_price(["2", "Golden", "Bottle", "Caps"]),
            ("gbc", 2),
        )

    def test_grading_ranges_are_based_on_freshness_stars(self):
        self.assertEqual(grading_range(0), (0, 1))
        self.assertEqual(grading_range(1), (1, 3))
        self.assertEqual(grading_range(2), (2, 5))
        self.assertEqual(grading_range(3), (4, 7))
        self.assertEqual(grading_range(4), (6, 9))
        self.assertEqual(grading_range(5), (8, 10))

    def test_grade_star_requirement_uses_minimum_tier(self):
        self.assertEqual(grade_star_requirement(6), 3)
        self.assertEqual(grade_star_requirement(10), 5)

    def test_load_drop_data_excludes_logo_entries(self):
        data = {
            "sets": [
                {
                    "name": "Test",
                    "cards": [
                        {
                            "id": "1",
                            "name": "Pikachu",
                            "image_url": "https://cards/1.png",
                        },
                        {
                            "id": "logo",
                            "name": "Set Logo",
                            "image_url": "https://cards/logo.png",
                        },
                    ],
                }
            ]
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as file:
            json.dump(data, file)
            file.flush()
            sets = load_drop_data(Path(file.name))

        self.assertEqual([card["name"] for card in sets[0]["cards"]], ["Pikachu"])

    def test_load_drop_data_keeps_one_copy_of_duplicate_card_artwork(self):
        original = {
            "id": "sv1-1",
            "name": "Pikachu",
            "number": "1",
            "image_url": "https://images.pokemontcg.io/sv1/1_hires.png",
        }
        csv_duplicate = {
            **original,
            "id": "csv-scarlet & violet-1/198",
            "number": "1/198",
        }
        data = {
            "sets": [
                {
                    "name": "Scarlet & Violet",
                    "cards": [csv_duplicate, original],
                }
            ]
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as file:
            json.dump(data, file)
            file.flush()
            sets = load_drop_data(Path(file.name))

        self.assertEqual(len(sets[0]["cards"]), 1)
        self.assertTrue(sets[0]["cards"][0]["id"].startswith("card-"))
        self.assertEqual(sets[0]["cards"][0]["legacy_id"], "sv1-1")

    def test_load_drop_data_disambiguates_reused_source_ids(self):
        data = {
            "sets": [
                {
                    "name": "Set A",
                    "cards": [{
                        "id": "csv-shared-1/100",
                        "name": "Bulbasaur",
                        "number": "1/100",
                        "image_url": "https://cards.example/bulbasaur.png",
                    }],
                },
                {
                    "name": "Set B",
                    "cards": [{
                        "id": "csv-shared-1/100",
                        "name": "Sprigatito",
                        "number": "1/100",
                        "image_url": "https://cards.example/sprigatito.png",
                    }],
                },
            ]
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as file:
            json.dump(data, file)
            file.flush()
            sets = load_drop_data(Path(file.name))

        first = sets[0]["cards"][0]
        second = sets[1]["cards"][0]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["legacy_id"], "csv-shared-1/100")
        self.assertEqual(second["legacy_id"], "csv-shared-1/100")
        self.assertEqual(first["set_name"], "Set A")
        self.assertEqual(second["set_name"], "Set B")

    def test_load_drop_data_gives_same_named_card_variants_distinct_ids(self):
        data = {
            "sets": [{
                "name": "Test Set",
                "cards": [
                    {
                        "id": "official-1",
                        "name": "Moltres",
                        "number": "12",
                        "image_url": "https://cards.example/moltres-12.png",
                    },
                    {
                        "id": "official-2",
                        "name": "Moltres",
                        "number": "27",
                        "image_url": "https://cards.example/moltres-27.png",
                    },
                ],
            }]
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as file:
            json.dump(data, file)
            file.flush()
            loaded = load_drop_data(Path(file.name))[0]["cards"]

        self.assertNotEqual(loaded[0]["id"], loaded[1]["id"])
        self.assertEqual(
            [card["number"] for card in loaded],
            ["12", "27"],
        )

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

    def test_search_command_and_alias_are_registered(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            bot = create_bot([{"name": "Test set", "cards": []}], store)

        search = bot.get_command("search")
        self.assertIsNotNone(search)
        self.assertIs(bot.get_command("s"), search)

    def test_inventory_is_an_embed_with_card_details(self):
        embed = create_inventory_embed(
            [
                {
                    "name": "Pikachu",
                    "set_name": "Perfect Order",
                    "number": "104/495",
                    "rarity": "Rare Holo",
                    "print_number": 41,
                    "card_code": "ABC123",
                }
            ],
            page=1,
            total_pages=2,
            total=21,
        )

        self.assertIn("Pikachu", embed.description)
        self.assertIn("#104/495", embed.description)
        self.assertIn("Perfect Order", embed.description)
        self.assertIn("Rare", embed.description)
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

    def test_search_supports_card_numbers_including_bare_catalog_numbers(self):
        cards = [
            {"id": "1", "name": "Cubone", "set_name": "151", "number": "104"},
            {"id": "2", "name": "Cubone", "set_name": "Paldea Evolved", "number": "135/193"},
            {"id": "3", "name": "Other", "set_name": "151", "number": "104"},
        ]

        self.assertEqual(
            [card["id"] for card in search_wishlist_cards(cards, "cubone 104/495", {})],
            ["1"],
        )
        self.assertEqual(
            [card["id"] for card in search_wishlist_cards(cards, "cubone 135/193", {})],
            ["2"],
        )


class DropCommandAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_players_can_add_items_after_trade_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.set_user_items(123, pokedollars=100)
            store.set_user_items(456, pokedollars=100)
            trade_id = store.create_trade(123, 456)
            store.accept_trade(trade_id, 456)
            bot = create_bot(
                [{"name": "Test", "cards": [{"id": "1", "name": "Card"}]}],
                store,
            )
            bot.fetch_user = AsyncMock(
                side_effect=lambda user_id: SimpleNamespace(
                    id=user_id, name=f"User {user_id}"
                )
            )

            try:
                for user_id, amount in ((123, "10pd"), (456, "20pd")):
                    ctx = Mock()
                    ctx.author.id = user_id
                    ctx.send = AsyncMock()
                    await bot.get_command("ta").callback(ctx, amount)

                trade = store.get_trade(trade_id)
                self.assertEqual(trade["initiator_pokedollars"], 10)
                self.assertEqual(trade["responder_pokedollars"], 20)
                self.assertFalse(trade["initiator_confirmed"])
                self.assertFalse(trade["responder_confirmed"])
            finally:
                await bot.close()

    async def test_commands_lists_visible_subcommands_with_pagination(self):
        bot = create_bot([{"name": "Test", "cards": [{"name": "Card"}]}], Mock())
        ctx = Mock()
        ctx.author.id = 42
        ctx.send = AsyncMock()
        try:
            await bot.get_command("commands").callback(ctx)
            embed = ctx.send.await_args.kwargs["embed"]
            view = ctx.send.await_args.kwargs["view"]
            usages = {usage for usage, _ in view.entries}

            self.assertIn("wishlist add <card_name>", usages)
            self.assertIsInstance(view, CommandsPaginationView)
            self.assertLessEqual(len(embed.description.splitlines()), 15)
        finally:
            await bot.close()

    async def test_market_buy_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            catalog = cards = [
                {
                    "id": "1",
                    "name": "Pikachu",
                    "set_name": "Test",
                    "image_url": "https://cards/1.png",
                    "rarity": "Rare",
                }
            ] * 3
            drop_id = store.create_drop(
                1, cards, expires_at=100, dropper_id=999
            )
            card = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            store.add_market_listing(42, card["card_code"], "pd", 100, now=20)
            store.set_user_items(43, pokedollars=100)
            bot = create_bot([{"name": "Test", "cards": catalog}], store)
            ctx = Mock()
            ctx.author.id = 43
            ctx.send = AsyncMock()
            try:
                await bot.get_command("market buy").callback(
                    ctx, card_code=card["card_code"]
                )
                view = ctx.send.await_args.kwargs["view"]
                interaction = Mock()
                interaction.user.id = 43
                interaction.response.edit_message = AsyncMock()
                await view.confirm.callback(interaction)
                self.assertEqual(
                    store.card_detail(card["card_code"])["owner_id"], 43
                )
            finally:
                await bot.close()

    async def test_add_market_lists_owned_card_for_pd(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            catalog = [
                {
                    "id": str(index),
                    "name": "Pikachu",
                    "set_name": "Test",
                    "rarity": "Rare",
                }
                for index in range(3)
            ]
            drop_id = store.create_drop(
                1, catalog, expires_at=100, dropper_id=999
            )
            card = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            bot = create_bot([{"name": "Test", "cards": catalog}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                await bot.get_command("add").callback(
                    ctx, "market", card["card_code"], "250", "pd"
                )
                listing = store.market_listing(card["card_code"])
                self.assertEqual(
                    (listing["currency"], listing["price"], listing["seller_id"]),
                    ("pd", 250, 42),
                )
                self.assertEqual(store.inventory_page(42, 1)[0], 0)
            finally:
                await bot.close()

    async def test_release_alias_supports_one_card_and_all(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [
                {
                    "id": str(index),
                    "name": f"Card {index}",
                    "set_name": "Test",
                    "rarity": "Common",
                }
                for index in range(3)
            ]
            drop_id = store.create_drop(1, cards, expires_at=100, dropper_id=1)
            for slot in range(3):
                store.claim_card(
                    drop_id, slot, owner_id=42, now=10, cooldown_seconds=0
                )
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                with patch("drop_bot.time.time", return_value=10):
                    await bot.get_command("r").callback(ctx, "ABCDEF")
                    self.assertIn("not found", ctx.send.await_args.args[0].lower())

                    owned = store.get_all_user_cards(42)
                    await bot.get_command("release").callback(
                        ctx, owned[0]["card_code"]
                    )
                    prompt = ctx.send.await_args.kwargs
                    self.assertIn("Confirm Release", prompt["embed"].title)
                    self.assertEqual(store.inventory_page(42, 1)[0], 3)
                    interaction = Mock()
                    interaction.user.id = 42
                    interaction.response.edit_message = AsyncMock()
                    await prompt["view"].confirm.callback(interaction)
                    self.assertIn(
                        "10 PD",
                        interaction.response.edit_message.await_args.kwargs["embed"].description,
                    )
                    await bot.get_command("r").callback(ctx, "all")
                    all_prompt = ctx.send.await_args.kwargs
                    self.assertIn("all 2 cards", all_prompt["embed"].description)
                    self.assertEqual(store.inventory_page(42, 1)[0], 2)
                    interaction.response.edit_message.reset_mock()
                    await all_prompt["view"].confirm.callback(interaction)
                    self.assertIn(
                        "2 cards",
                        interaction.response.edit_message.await_args.kwargs["embed"].description,
                    )
                self.assertEqual(store.inventory_page(42, 1)[0], 0)
                self.assertEqual(store.get_user_items(42)["pokedollars"], 30)
            finally:
                await bot.close()

    async def test_release_requires_owner_confirmation_and_cancel_changes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [
                {
                    "id": str(index),
                    "name": f"Card {index}",
                    "set_name": "Test",
                    "rarity": "Common",
                }
                for index in range(3)
            ]
            drop_id = store.create_drop(1, cards, expires_at=100, dropper_id=1)
            claimed = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                with patch("drop_bot.time.time", return_value=10):
                    await bot.get_command("r").callback(ctx, claimed["card_code"])
                view = ctx.send.await_args.kwargs["view"]
                other = Mock()
                other.user.id = 43
                other.response.send_message = AsyncMock()
                self.assertFalse(await view.interaction_check(other))
                owner = Mock()
                owner.user.id = 42
                owner.response.edit_message = AsyncMock()
                await view.cancel.callback(owner)
                self.assertEqual(store.inventory_page(42, 1)[0], 1)
                self.assertEqual(store.get_user_items(42)["pokedollars"], 0)
                self.assertIn(
                    "cancelled",
                    owner.response.edit_message.await_args.kwargs["content"],
                )
            finally:
                await bot.close()

    async def test_activity_drop_counts_human_messages_and_reuses_claim_flow(self):
        cards = [
            {"id": str(i), "name": "Card", "set_name": "Test"}
            for i in range(3)
        ]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.set_activity_drop_channel(1, 123)
            store.set_activity_drop_role(1, 777)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            channel = Mock(spec=discord.TextChannel)
            channel.id = 123
            channel.send = AsyncMock(return_value=SimpleNamespace(id=42))
            guild = SimpleNamespace(id=1, get_channel=Mock(return_value=channel))
            try:
                with patch.object(bot, "process_commands", new_callable=AsyncMock) as process, \
                     patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                     patch("drop_bot.draw_mixed_drop", return_value=cards), \
                     patch("drop_bot.time.time", return_value=1000) as clock, \
                     patch("drop_bot.expire_drop_message", new_callable=AsyncMock):
                    for content, user_id, is_bot in [("p!drop", 90, False), ("", 91, False), ("hello", 92, True)]:
                        await bot.on_message(SimpleNamespace(
                            content=content, author=SimpleNamespace(id=user_id, bot=is_bot), guild=guild,
                        ))
                    for user_id in range(1, 31):
                        await bot.on_message(SimpleNamespace(
                            content="hello", author=SimpleNamespace(id=user_id, bot=False), guild=guild,
                        ))
                    channel.send.assert_awaited_once()
                    self.assertEqual(
                        channel.send.await_args.args[0], "<@&777> Activity drop!"
                    )
                    mentions = channel.send.await_args.kwargs["allowed_mentions"]
                    self.assertEqual([role.id for role in mentions.roles], [777])
                    self.assertIsInstance(channel.send.await_args.kwargs["view"], DropClaimView)
                    drop = store.pending_drops(now=1000)[0]
                    self.assertEqual((drop["channel_id"], drop["dropper_id"]), (123, 0))
                    self.assertEqual(process.await_count, 32)
                    clock.return_value = 1179
                    for user_id in range(101, 131):
                        await bot.on_message(SimpleNamespace(
                            content="hello", author=SimpleNamespace(id=user_id, bot=False), guild=guild,
                        ))
                    self.assertEqual(channel.send.await_count, 1)
                    clock.return_value = 1180
                    await bot.on_message(SimpleNamespace(
                        content="hello", author=SimpleNamespace(id=131, bot=False), guild=guild,
                    ))
                    self.assertEqual(channel.send.await_count, 2)
            finally:
                await bot.close()

    async def test_activity_drop_configuration_checks_permissions(self):
        store = Mock()
        bot = create_bot([{"name": "Test", "cards": [{"name": "Card"}]}], store)
        ctx = Mock()
        ctx.guild.id = 1
        ctx.send = AsyncMock()
        channel = Mock(spec=discord.TextChannel)
        channel.id = 123
        channel.mention = "<#123>"
        channel.permissions_for.return_value = SimpleNamespace(
            view_channel=True, send_messages=True, attach_files=False,
        )
        try:
            command = bot.get_command("set drop channel")
            await command.callback(ctx, channel)
            store.set_activity_drop_channel.assert_not_called()
            channel.permissions_for.return_value.attach_files = True
            await command.callback(ctx, channel)
            store.set_activity_drop_channel.assert_called_once_with(1, 123)
            self.assertTrue(command.checks)
        finally:
            await bot.close()

    async def test_special_guild_accepts_multiple_drop_channels(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            bot = create_bot(
                [{"name": "Test", "cards": [
                    {"id": str(index), "name": "Card", "set_name": "Test"}
                    for index in range(3)
                ]}],
                store,
            )
            guild_id = 1581692645879840790
            configure = Mock()
            configure.guild.id = guild_id
            configure.guild.me = Mock()
            configure.send = AsyncMock()
            first = Mock(spec=discord.TextChannel)
            first.id = 123
            first.mention = "<#123>"
            first.permissions_for.return_value = SimpleNamespace(
                view_channel=True, send_messages=True, attach_files=True
            )
            second = Mock(spec=discord.TextChannel)
            second.id = 456
            second.mention = "<#456>"
            second.permissions_for.return_value = SimpleNamespace(
                view_channel=True, send_messages=True, attach_files=True
            )
            try:
                command = bot.get_command("set drop channel")
                await command.callback(configure, first)
                await command.callback(configure, second)
                self.assertEqual(store.drop_channels(guild_id), [123, 456])

                ctx = Mock()
                ctx.guild.id = guild_id
                ctx.channel.id = 456
                ctx.author.id = 42
                ctx.author.mention = "<@42>"
                ctx.send = AsyncMock(return_value=SimpleNamespace(id=1))
                with patch(
                    "drop_bot.create_drop_image", return_value=BytesIO(b"image")
                ), patch(
                    "drop_bot.draw_mixed_drop",
                    return_value=[
                        {"id": str(index), "name": "Card", "set_name": "Test"}
                        for index in range(3)
                    ],
                ), patch(
                    "drop_bot.expire_drop_message", new_callable=AsyncMock
                ):
                    await bot.get_command("d").callback(ctx)
                self.assertIn("dropped these cards", ctx.send.await_args.args[0])
            finally:
                await bot.close()

    async def test_timed_drop_uses_one_random_configured_channel(self):
            guild_id = 1581692645879840790
            cards = [
                {"id": str(index), "name": "Card", "set_name": "Test"}
                for index in range(3)
            ]
            with tempfile.TemporaryDirectory() as directory:
                store = InventoryStore(Path(directory) / "inventory.sqlite3")
                store.initialize()
                store.add_drop_channel(guild_id, 123)
                store.add_drop_channel(guild_id, 456)
                store.set_activity_drop_role(guild_id, 777)
                bot = create_bot([{"name": "Test", "cards": cards}], store)
                channel = Mock(spec=discord.TextChannel)
                channel.id = 456
                channel.send = AsyncMock(return_value=SimpleNamespace(id=42))
                guild = SimpleNamespace(
                    id=guild_id,
                    get_channel=Mock(return_value=channel),
                )
                try:
                    sleep_count = 0

                    async def run_once(delay):
                        nonlocal sleep_count
                        self.assertIn(delay, range(180, 301))
                        sleep_count += 1
                        if sleep_count > 1:
                            raise asyncio.CancelledError

                    bot.get_guild = Mock(return_value=guild)
                    with patch("drop_bot.asyncio.sleep", side_effect=run_once), \
                         patch("drop_bot.random.randint", return_value=240), \
                         patch("drop_bot.random.choice", return_value=456), \
                         patch("drop_bot.draw_mixed_drop", return_value=cards), \
                         patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                         patch("drop_bot.expire_drop_message", new_callable=AsyncMock):
                        await bot.on_ready()
                        with self.assertRaises(asyncio.CancelledError):
                            await bot.timed_drop_task
                        channel.send.assert_awaited_once()
                        self.assertEqual(channel.send.await_args.args[0], "<@&777> Timed drop!")
                finally:
                    await bot.close()

    async def test_activity_drop_ping_role_configuration_does_not_use_drop_cooldown(self):
        store = Mock()
        store.set_activity_drop_role.return_value = True
        bot = create_bot([{"name": "Test", "cards": [{"name": "Card"}]}], store)
        ctx = Mock()
        ctx.guild = Mock()
        ctx.guild.id = 1
        ctx.guild.me.guild_permissions.mention_everyone = False
        ctx.author.guild_permissions.manage_guild = True
        ctx.send = AsyncMock()
        role = Mock(spec=discord.Role)
        role.id = 777
        role.mention = "<@&777>"
        role.mentionable = True
        try:
            with patch(
                "drop_bot.commands.RoleConverter.convert",
                new_callable=AsyncMock,
                return_value=role,
            ):
                await bot.get_command("drop").callback(
                    ctx, set_name="ping set @Drops"
                )
            store.set_activity_drop_role.assert_called_once_with(1, 777)
            store.acquire_cooldown.assert_not_called()
        finally:
            await bot.close()

    async def test_manual_drop_requires_the_configured_drop_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            bot = create_bot(
                [{"name": "Test", "cards": [
                    {"id": str(index), "name": "Card", "set_name": "Test"}
                    for index in range(3)
                ]}],
                store,
            )
            ctx = Mock()
            ctx.guild.id = 1
            ctx.author.id = 42
            ctx.channel.id = 456
            ctx.send = AsyncMock()
            try:
                command = bot.get_command("drop")
                await command.callback(ctx)
                self.assertIn("Set a drop channel", ctx.send.await_args.args[0])

                store.set_activity_drop_channel(1, 123)
                await command.callback(ctx)
                self.assertEqual(ctx.send.await_args.args[0], "Use `p!drop` in <#123>.")
                self.assertNotIn("drop", store.get_user_cooldowns(42))
            finally:
                await bot.close()

    async def test_grade_flow_accepts_card_through_add_command(self):
            cards = [
                {
                    "id": str(index),
                    "name": f"Card {index}",
                    "set_name": "Test",
                    "image_url": "https://cards.example/test.png",
                    "rarity": "Rare",
                }
                for index in range(3)
            ]
            with tempfile.TemporaryDirectory() as directory:
                store = InventoryStore(Path(directory) / "inventory.sqlite3")
                store.initialize()
                claimed_at = int(time.time())
                drop_id = store.create_drop(
                    1, cards, expires_at=claimed_at + 100, dropper_id=1
                )
                card = store.claim_card(
                    drop_id, 0, owner_id=42, now=claimed_at, cooldown_seconds=0
                )
                store.set_user_items(42, pokedollars=1000)
                store.add_sleeve(card["card_code"], now=claimed_at)
                bot = create_bot([{"name": "Test", "cards": cards}], store)
                ctx = Mock()
                ctx.author.id = 42
                ctx.author.mention = "<@42>"
                ctx.channel.id = 123
                ctx.send = AsyncMock()
                grader_message = SimpleNamespace(edit=AsyncMock())
                result_message = SimpleNamespace()
                ctx.send.side_effect = [grader_message, result_message]
                try:
                    with patch("drop_bot.asyncio.sleep", new_callable=AsyncMock), \
                         patch(
                             "drop_bot.create_graded_card_image",
                             return_value=BytesIO(b"graded"),
                         ), \
                         patch("drop_bot.random.randint", return_value=10) as randint:
                        await bot.get_command("grade").callback(ctx)
                        payment_view = grader_message.edit.await_args.kwargs["view"]
                        interaction = Mock()
                        interaction.response.edit_message = AsyncMock()
                        interaction.user.id = 42
                        await payment_view.pay_pd.callback(interaction)

                        await bot.get_command("add").callback(
                            ctx, card["card_code"]
                        )

                    randint.assert_called_once_with(8, 10)
                    self.assertEqual(store.get_user_items(42)["pokedollars"], 250)
                    graded = store.card_detail(card["card_code"])
                    self.assertEqual((graded["grade"], graded["grade_label"]), (10, "Gem Mint"))
                    completed_edit = grader_message.edit.await_args_list[-1]
                    self.assertIn("Here is your card", completed_edit.kwargs["content"])
                    self.assertEqual(
                        completed_edit.kwargs["attachments"][0].filename,
                        "grader.png",
                    )
                    final_call = ctx.send.await_args_list[-1]
                    self.assertEqual(
                        final_call.kwargs["embed"].title,
                        "Card 0 · Grade 10",
                    )
                    self.assertIn(
                        "Certification",
                        [field.name for field in final_call.kwargs["embed"].fields],
                    )
                finally:
                    await bot.close()

    async def test_grade_rejects_payment_when_balance_is_insufficient(self):
        cards = [{
                "id": "card-1",
                "name": "Pikachu",
                "set_name": "Test",
                "image_url": "https://cards/pikachu.png",
        }] * 3
        with tempfile.TemporaryDirectory() as directory:
                store = InventoryStore(Path(directory) / "inventory.sqlite3")
                store.initialize()
                bot = create_bot([{"name": "Test", "cards": cards}], store)
                ctx = Mock()
                ctx.author.id = 42
                ctx.author.mention = "<@42>"
                ctx.channel.id = 123
                grader_message = SimpleNamespace(
                    edit=AsyncMock(),
                    delete=AsyncMock(),
                )
                ctx.send = AsyncMock(return_value=grader_message)
                try:
                    with patch("drop_bot.asyncio.sleep", new_callable=AsyncMock) as sleep:
                        await bot.get_command("grade").callback(ctx)
                        payment_view = grader_message.edit.await_args.kwargs["view"]
                        interaction = Mock()
                        interaction.user.id = 42
                        interaction.message = grader_message
                        interaction.response.edit_message = AsyncMock()

                        await payment_view.pay_pd.callback(interaction)

                    self.assertEqual(
                        interaction.response.edit_message.await_args.kwargs["content"],
                        "Hmph, it seems like you don't have enough.",
                    )
                    self.assertEqual(sleep.await_args_list[-1].args, (5,))
                    grader_message.delete.assert_awaited_once()
                    self.assertNotIn(
                        "embeds",
                        interaction.response.edit_message.await_args.kwargs,
                    )
                    self.assertNotIn(
                        "attachments",
                        interaction.response.edit_message.await_args.kwargs,
                    )
                finally:
                    await bot.close()

    async def test_graded_card_submission_offers_bribe_button(self):
        cards = [{
            "id": "card-1",
            "name": "Pikachu",
            "set_name": "Test",
            "image_url": "https://cards/pikachu.png",
        }] * 3
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop_id = store.create_drop(1, cards, expires_at=100, dropper_id=1)
            card = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            store.set_user_items(42, pokedollars=1000)
            store.add_sleeve(card["card_code"], now=10)
            store.grade_card(
                42, card["card_code"], 7, "Near Mint", "CERT123", "pd", now=20
            )
            store.set_user_items(42, pokedollars=1000)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.channel.id = 123
            grader_message = SimpleNamespace(edit=AsyncMock())
            ctx.send = AsyncMock(return_value=grader_message)
            try:
                with patch("drop_bot.asyncio.sleep", new_callable=AsyncMock):
                    await bot.get_command("grade").callback(ctx)

                await bot.get_command("add").callback(
                    ctx, card["card_code"]
                )
                self.assertEqual(
                    grader_message.edit.await_args.kwargs["content"],
                    "What am I supposed to do with this?",
                )
                bribe_view = grader_message.edit.await_args.kwargs["view"]
                self.assertEqual(bribe_view.children[0].label, "Bribe")
                self.assertEqual(len(ctx.send.await_args_list), 1)

                bribe = Mock()
                bribe.response.edit_message = AsyncMock()
                bribe.message = SimpleNamespace(edit=AsyncMock())
                with patch("drop_bot.asyncio.sleep", new_callable=AsyncMock), \
                     patch(
                         "drop_bot.create_graded_card_image",
                         return_value=BytesIO(b"graded"),
                     ):
                    await bribe_view.on_bribe(bribe, 74)

                bribe.response.edit_message.assert_awaited_once()
                self.assertEqual(
                    bribe.response.edit_message.await_args.kwargs["content"],
                    "Hmmm... let me think.",
                )
                self.assertEqual(
                    bribe.response.edit_message.await_args.kwargs[
                        "attachments"
                    ][0].filename,
                    "grader.png",
                )
                self.assertEqual(
                    len(bribe.response.edit_message.await_args.kwargs["embeds"]),
                    2,
                )
                self.assertEqual(
                    store.card_detail(card["card_code"])["grade"], 6
                )
                self.assertEqual(
                    store.get_user_items(42)["pokedollars"], 926
                )
                bribe.message.edit.assert_awaited_once()
                self.assertIn(
                    "dropped to **6/10**",
                    bribe.message.edit.await_args.kwargs["embeds"][2].description,
                )
                self.assertEqual(
                    [
                        file.filename
                        for file in bribe.message.edit.await_args.kwargs[
                            "attachments"
                        ]
                    ],
                    ["grader.png", "graded-card.png"],
                )
            finally:
                await bot.close()

    async def test_owner_pd_command_is_restricted_and_adds_balance(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            bot = create_bot([], store)
            ctx = Mock()
            ctx.send = AsyncMock()
            try:
                command = bot.get_command("a")
                ctx.author.id = 42
                await command.callback(ctx, 500)
                self.assertEqual(store.get_user_items(42)["pokedollars"], 0)
                self.assertIn(
                    "don't have permission", ctx.send.await_args.args[0]
                )

                ctx.author.id = 729509574486523907
                store.set_user_items(ctx.author.id, pokedollars=250)
                await command.callback(ctx, 500)
                self.assertEqual(
                    store.get_user_items(ctx.author.id)["pokedollars"], 750
                )
                self.assertIn("750 PD", ctx.send.await_args.args[0])

                await command.callback(ctx, 0)
                self.assertEqual(
                    store.get_user_items(ctx.author.id)["pokedollars"], 750
                )
                self.assertIn("at least 1", ctx.send.await_args.args[0])
            finally:
                await bot.close()

    async def test_view_graded_card_uses_slab_and_grade_details(self):
        cards = [{
                "id": "card-1",
                "name": "Miraidon",
                "set_name": "Scarlet & Violet",
                "image_url": "https://cards/miraidon.png",
                "rarity": "Rare",
        }] * 3
        with tempfile.TemporaryDirectory() as directory:
                store = InventoryStore(Path(directory) / "inventory.sqlite3")
                store.initialize()
                drop_id = store.create_drop(1, cards, expires_at=100, dropper_id=1)
                card = store.claim_card(
                    drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
                )
                store.set_user_items(42, pokedollars=750)
                store.add_sleeve(card["card_code"], now=10)
                store.grade_card(
                    42, card["card_code"], 10, "Gem Mint", "CERT123", "pd", now=20
                )
                bot = create_bot([{"name": "Test", "cards": cards}], store)
                ctx = Mock()
                ctx.send = AsyncMock()
                try:
                    with patch(
                        "drop_bot.create_graded_card_image",
                        return_value=BytesIO(b"graded"),
                    ):
                        await bot.get_command("v").callback(ctx, card["card_code"])

                    call = ctx.send.await_args
                    self.assertIn("Graded 10/10", call.kwargs["embed"].title)
                    fields = {field.name: field.value for field in call.kwargs["embed"].fields}
                    self.assertIn("Graded · 10/10", fields["Grading"])
                    self.assertEqual(fields["Certification"], "`CERT123`")
                    self.assertEqual(
                        call.kwargs["file"].filename,
                        "graded-card.png",
                    )
                finally:
                    await bot.close()

    async def test_view_graded_card_marks_successful_bribe_with_purple_star(self):
        cards = [{
            "id": "card-1",
            "name": "Miraidon",
            "set_name": "Scarlet & Violet",
            "image_url": "https://cards/miraidon.png",
        }] * 3
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop_id = store.create_drop(1, cards, expires_at=100, dropper_id=1)
            card = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            store.add_sleeve(card["card_code"], now=10 + 86_400)
            store.set_user_items(42, pokedollars=900)
            store.grade_card(
                42, card["card_code"], 9, "Mint", "CERT123", "pd", now=20
            )
            store.set_user_items(42, pokedollars=100)
            store.bribe_grade(
                42, card["card_code"], 100, acceptance_roll=0, now=30
            )
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.send = AsyncMock()
            try:
                with patch(
                    "drop_bot.create_graded_card_image",
                    return_value=BytesIO(b"graded"),
                ):
                    await bot.get_command("v").callback(ctx, card["card_code"])

                fields = {
                    field.name: field.value
                    for field in ctx.send.await_args.kwargs["embed"].fields
                }
                self.assertIn(
                    "<:cosmicamethyststar:1581792801622851715>",
                    fields["Freshness"],
                )
                self.assertEqual(
                    fields["Larry's Bribe"],
                    "<:cosmicamethyststar:1581792801622851715> 1 purple star",
                )
            finally:
                await bot.close()

    async def test_failed_activity_image_retries_without_consuming_progress(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.set_activity_drop_channel(1, 123)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            channel = Mock(spec=discord.TextChannel)
            channel.id = 123
            channel.send = AsyncMock(return_value=SimpleNamespace(id=42))
            message = SimpleNamespace(
                content="hello", author=SimpleNamespace(id=1, bot=False),
                guild=SimpleNamespace(id=1, get_channel=Mock(return_value=channel)),
            )
            try:
                with patch.object(bot, "process_commands", new_callable=AsyncMock), \
                     patch("drop_bot.ACTIVITY_MESSAGE_THRESHOLD", 1), \
                     patch("drop_bot.time.time", return_value=1000), \
                     patch("drop_bot.draw_mixed_drop", return_value=cards), \
                     patch("drop_bot.create_drop_image", side_effect=[OSError("bad image"), BytesIO(b"image")]), \
                     patch("drop_bot.expire_drop_message", new_callable=AsyncMock):
                    await bot.on_message(message)
                    channel.send.assert_not_awaited()
                    message.author.id = 2
                    await bot.on_message(message)
                    self.assertEqual(channel.send.await_args.args[0], "Activity drop!")
                    self.assertEqual(len(store.pending_drops(now=1000)), 1)
            finally:
                await bot.close()

    async def test_failed_user_drop_is_silent_and_refunds_drop_cooldown(self):
        cards = [
            {
                "id": str(index),
                "name": f"Card {index}",
                "set_name": "Test",
                "image_url": f"https://cards/{index}.png",
            }
            for index in range(3)
        ]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.set_activity_drop_channel(1, 123)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.guild.id = 1
            ctx.author.id = 42
            ctx.author.mention = "<@42>"
            ctx.channel.id = 123
            ctx.send = AsyncMock(return_value=SimpleNamespace(id=99))
            try:
                with patch(
                    "drop_bot.create_drop_image",
                    side_effect=[OSError("bad image"), BytesIO(b"image")],
                ), patch(
                    "drop_bot.draw_mixed_drop", return_value=cards
                ), patch(
                    "drop_bot.expire_drop_message", new_callable=AsyncMock
                ), patch(
                    "drop_bot.time.time", return_value=1000
                ):
                    command = bot.get_command("drop")
                    await command.callback(ctx)
                    ctx.send.assert_not_awaited()

                    await command.callback(ctx)
                    self.assertEqual(ctx.send.await_count, 1)
                    self.assertEqual(
                        ctx.send.await_args.args[0],
                        "<@42> dropped these cards!",
                    )
                    self.assertEqual(len(store.pending_drops(now=1000)), 1)
            finally:
                await bot.close()

    async def test_real_contest_window_finishes_after_drop_expiry(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            expires_at = math.ceil(time.time() + 1)
            drop_id = store.create_drop(1, cards, expires_at, dropper_id=1)
            store.set_drop_message(drop_id, 42, expires_at)
            view = DropClaimView(store, drop_id, cards, expires_at, dropper_id=1)
            message = Mock()
            message.edit = AsyncMock()
            message.channel.send = AsyncMock()
            started = time.monotonic()
            for user in (2, 1):
                interaction = Mock()
                interaction.user = SimpleNamespace(id=user, mention=f"<@{user}>")
                interaction.message = message
                interaction.response.send_message = AsyncMock()
                await view.claim(interaction, view.buttons[0])
            expiry = asyncio.create_task(
                expire_drop_message(store, drop_id, message, expires_at, view.lock, view)
            )
            await asyncio.sleep(2.1)
            self.assertFalse(view.buttons[0].disabled)
            self.assertFalse(expiry.done())
            await asyncio.wait_for(expiry, timeout=5)
            self.assertGreaterEqual(time.monotonic() - started, 4.95)
            claim_message = message.channel.send.await_args.args[0]
            self.assertTrue(claim_message.startswith("<@1> got the card over <@2>"))
            self.assertIn("Card Code: `", claim_message)
            self.assertEqual(store.inventory_page(1, 1)[0], 1)
            self.assertEqual(store.pending_drops(), [])

    async def test_restart_resolves_saved_contest_even_after_drop_expiry(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            now = time.time()
            drop_id = store.create_drop(123, cards, expires_at=int(now) - 1, dropper_id=1)
            store.set_drop_message(drop_id, 456, expires_at=int(now) - 1)
            store.join_claim_contest(drop_id, 0, 1, now=now - 10)
            bot = create_bot([{"name": "Test", "cards": cards}], InventoryStore(store.path))
            channel = Mock()
            channel.send = AsyncMock()
            message = channel.get_partial_message.return_value
            message.channel = channel
            message.edit = AsyncMock()
            try:
                with patch.object(bot, "get_partial_messageable", return_value=channel):
                    await bot.on_ready()
                    await asyncio.sleep(0.05)
                claim_message = channel.send.await_args.args[0]
                self.assertTrue(
                    claim_message.startswith("<@1> has claimed **Card**.")
                )
                self.assertIn("Card Code: `", claim_message)
                self.assertEqual(store.inventory_page(1, 1)[0], 1)
                self.assertEqual(store.pending_drops(), [])
            finally:
                await bot.close()

    async def test_contest_claims_after_five_seconds_with_dropper_priority(self):
        cards = [{"id": str(i), "name": f"Card {i}", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop_id = store.create_drop(1, cards, expires_at=1003, dropper_id=3)
            view = DropClaimView(store, drop_id, cards, 1003, dropper_id=3)
            message = Mock()
            message.edit = AsyncMock()
            message.channel.send = AsyncMock()
            interactions = []
            with patch.object(view, "schedule_contest") as schedule, \
                 patch("time.time", return_value=1000):
                for user in (1, 2, 3, 1):
                    interaction = Mock()
                    interaction.user = SimpleNamespace(id=user, mention=f"<@{user}>")
                    interaction.message = message
                    interaction.response.send_message = AsyncMock()
                    interactions.append(interaction)
                    await view.claim(interaction, view.buttons[0])
                self.assertFalse(view.buttons[0].disabled)
                self.assertEqual(schedule.call_args.args[1], 1005)
                self.assertEqual(len(store.claim_contestants(drop_id, 0)), 3)
                interactions[-1].response.send_message.assert_awaited_once_with(
                    "You already entered this contest.", ephemeral=True
                )
            with patch("time.time", return_value=1005), \
                 patch("drop_bot.random.SystemRandom") as rng:
                await view.resolve_contest(0, 1005, message)
                rng.return_value.shuffle.assert_called_once()
            self.assertTrue(view.buttons[0].disabled)
            claim_message = message.channel.send.await_args.args[0]
            self.assertTrue(
                claim_message.startswith("<@3> fought 2 and took the card")
            )
            self.assertIn("Card Code: `", claim_message)
            self.assertEqual(store.inventory_page(3, 1)[0], 1)

    async def test_single_and_two_person_contest_messages(self):
        cards = [{"id": str(i), "name": f"Card {i}", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop_id = store.create_drop(1, cards, expires_at=1100, dropper_id=99)
            view = DropClaimView(store, drop_id, cards, 1100, dropper_id=99)
            message = Mock()
            message.edit = AsyncMock()
            message.channel.send = AsyncMock()
            store.join_claim_contest(drop_id, 0, 1, now=1000)
            store.join_claim_contest(drop_id, 1, 2, now=1000)
            store.join_claim_contest(drop_id, 1, 3, now=1000)
            with patch("time.time", return_value=1005), \
                 patch("drop_bot.random.SystemRandom") as rng:
                rng.return_value.shuffle.side_effect = lambda entries: entries.reverse()
                await view.resolve_contest(0, 1005, message)
                await view.resolve_contest(1, 1005, message)
            claim_messages = [
                call.args[0] for call in message.channel.send.await_args_list
            ]
            self.assertTrue(
                claim_messages[0].startswith("<@1> has claimed **Card 0**.")
            )
            self.assertTrue(
                claim_messages[1].startswith("<@3> got the card over <@2>")
            )
            self.assertTrue(
                all("Card Code: `" in message for message in claim_messages)
            )
            self.assertEqual(store.inventory_page(3, 1)[0], 1)

    async def test_claim_cooldown_mentions_user_and_time(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop = store.create_drop(1, cards, expires_at=2000, dropper_id=1)
            store.claim_card(drop, 0, 1, now=1000)
            view = DropClaimView(store, drop, cards, 2000, dropper_id=1)
            interaction = Mock()
            interaction.user = SimpleNamespace(id=1, mention="<@1>")
            interaction.response.send_message = AsyncMock()
            with patch("time.time", return_value=1001):
                await view.claim(interaction, view.buttons[1])
            interaction.response.send_message.assert_awaited_once_with(
                "<@1> is on cooldown 9m 59s."
            )

    async def test_dropper_who_goes_on_cooldown_after_entering_cannot_win(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            drop = store.create_drop(1, cards, expires_at=2000, dropper_id=1)
            store.join_claim_contest(drop, 0, 1, now=1000)
            store.join_claim_contest(drop, 0, 2, now=1000)
            store.claim_card(drop, 1, 1, now=1001)
            view = DropClaimView(store, drop, cards, 2000, dropper_id=1)
            message = Mock()
            message.edit = AsyncMock()
            message.channel.send = AsyncMock()
            with patch("time.time", return_value=1005):
                await view.resolve_contest(0, 1005, message)
            claim_message = message.channel.send.await_args.args[0]
            self.assertTrue(claim_message.startswith("<@2> got the card over <@1>"))
            self.assertIn("Card Code: `", claim_message)
            self.assertEqual(store.inventory_page(2, 1)[0], 1)

    async def test_drop_cooldown_survives_restart_and_alias_shares_it(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        sets = [{"name": "Test", "cards": cards}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.sqlite3"
            store = InventoryStore(path)
            store.initialize()
            store.set_activity_drop_channel(1, 1)
            ctx = Mock()
            ctx.guild.id = 1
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

    async def test_click_after_expiry_reports_expired_drop(self):
        store = Mock()
        store.join_claim_contest.side_effect = DropExpiredError()
        view = DropClaimView(store, "drop", [], 10)
        interaction = Mock()
        interaction.response.send_message = AsyncMock()

        await view.claim(interaction, view.children[0])

        interaction.response.send_message.assert_awaited_once_with(
            "This drop has expired.", ephemeral=True
        )

    async def test_reconnect_removes_buttons_from_expired_saved_drop(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
            drop_id = store.create_drop(123, cards, expires_at=10, dropper_id=1)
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
            "expires_at": 2000, "cards": [], "claimed_slots": {1}, "dropper_id": 1,
        }]
        store.claim_contests.return_value = []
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
            for content in ("p!drop", "p!d", "p!dex", "p!sets", "p!wl",
                            "P!drop", "P!d", "P!dex", "P!sets", "P!wl"):
                message = SimpleNamespace(
                    content=content, author=SimpleNamespace(id=1, bot=False),
                    _state=bot._connection,
                )
                context = await bot.get_context(message)
                self.assertIsNotNone(context.command, content)
            wishlist_add = bot.get_command("wl add")
            self.assertIs(wishlist_add, bot.get_command("wishlist add"))
        finally:
            await bot.close()

    async def test_dex_filters_owned_cards_by_name_set_and_pokemon(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            cards = [
                {"id": "pika-a", "name": "Pikachu ex", "set_name": "Surging Sparks"},
                {"id": "pika-b", "name": "Pikachu", "set_name": "151"},
                {"id": "char", "name": "Charizard ex", "set_name": "Obsidian Flames"},
            ]
            for card in cards:
                drop_id = store.create_drop(
                    1, [card, card, card], expires_at=100, dropper_id=1
                )
                store.claim_card(
                    drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
                )
            bot = create_bot([{"name": "All", "cards": cards}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                command = bot.get_command("dex")
                for arguments, expected_name, expected_count in (
                    ("--n Charizard", "Charizard ex", 1),
                    ("--s surging", "Pikachu ex", 1),
                    ("--p Pikachu", "Pikachu ex", 2),
                ):
                    await command.callback(ctx, arguments=arguments)
                    embed = ctx.send.await_args.kwargs["embed"]
                    self.assertIn(expected_name, embed.description)
                    self.assertIn(f"{expected_count} card(s)", embed.footer.text)
                await command.callback(ctx, arguments="ordered alphabetic")
                self.assertTrue(
                    ctx.send.await_args.kwargs["embed"].description.index("Charizard ex")
                    < ctx.send.await_args.kwargs["embed"].description.index("Pikachu")
                )
            finally:
                await bot.close()

    async def test_deks_alias_filters_sleeved_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            card = {"id": "pika", "name": "Pikachu", "set_name": "151"}
            drop_id = store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=1
            )
            claimed = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            store.add_sleeve(claimed["card_code"], now=10)
            bot = create_bot([{"name": "All", "cards": [card]}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                self.assertIs(bot.get_command("dex"), bot.get_command("deks"))
                for arguments in ("--sl", "--sleeved"):
                    await bot.get_command("deks").callback(ctx, arguments=arguments)
                    embed = ctx.send.await_args.kwargs["embed"]
                    self.assertIn("Pikachu", embed.description)
                    self.assertIn("1 card(s)", embed.footer.text)
                    self.assertIn("🛡️", embed.description)
            finally:
                await bot.close()

    async def test_deks_filters_graded_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            card = {"id": "pika", "name": "Pikachu", "set_name": "151"}
            drop_id = store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=1
            )
            claimed = store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
            store.set_user_items(42, pokedollars=750)
            store.add_sleeve(claimed["card_code"], now=10)
            store.grade_card(
                42, claimed["card_code"], 10, "Gem Mint", "CERT123", "pd", now=20
            )
            bot = create_bot([{"name": "All", "cards": [card]}], store)
            ctx = Mock()
            ctx.author.id = 42
            ctx.send = AsyncMock()
            try:
                await bot.get_command("deks").callback(
                    ctx, arguments="--graded"
                )
                embed = ctx.send.await_args.kwargs["embed"]
                self.assertIn("Pikachu", embed.description)
                self.assertIn("1 card(s)", embed.footer.text)
                self.assertIn("🏷️", embed.description)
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
        store.activity_drop_channel.return_value = 1
        store.wishlist_counts.return_value = {}
        store.wishlist_notification_users.return_value = []
        bot = create_bot(sets, store)
        ctx = Mock()
        ctx.guild.id = 1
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

    async def test_guaranteed_user_gets_good_card_option_in_each_drop_mode(self):
        sets = [
            {"name": name, "cards": [
                {
                    "id": f"{name}-{i}",
                    "name": f"Card {i}",
                    "set_name": name,
                    "rarity": "Rare" if i == 0 else "Common",
                }
                for i in range(3)
            ]}
            for name in ("Perfect Order", "Surging Sparks")
        ]
        store = Mock()
        store.acquire_cooldown.return_value = 0
        store.activity_drop_channel.return_value = 1
        store.wishlist_counts.return_value = {}
        store.wishlist_notification_users.return_value = []
        bot = create_bot(sets, store)
        ctx = Mock()
        ctx.guild.id = 1
        ctx.author.id = 729509574486523907
        ctx.author.mention = "<@729509574486523907>"
        ctx.send = AsyncMock(return_value=SimpleNamespace(id=42))
        ctx.channel.id = 1
        try:
            with patch("drop_bot.create_drop_image", return_value=BytesIO(b"image")), \
                 patch("drop_bot.draw_mixed_drop", return_value=sets[0]["cards"]) as mixed, \
                 patch("drop_bot.draw_drop", return_value=sets[1]["cards"]) as single:
                await bot.get_command("drop").callback(ctx)
                mixed.assert_called_once_with(sets, guarantee_good_card=True)

                await bot.get_command("d").callback(ctx, set_name="Surging Sparks")
                single.assert_called_once_with(
                    sets[1]["cards"], guarantee_good_card=True
                )
        finally:
            await bot.close()

    async def test_new_drop_expires_one_minute_after_message_is_sent(self):
        cards = [
            {"id": str(i), "name": "Card", "set_name": "Test"}
            for i in range(3)
        ]
        store = Mock()
        store.acquire_cooldown.return_value = 0
        store.activity_drop_channel.return_value = 1
        store.create_drop.return_value = "drop-id"
        store.wishlist_counts.return_value = {}
        store.wishlist_notification_users.return_value = []
        bot = create_bot([{"name": "Test", "cards": cards}], store)
        ctx = Mock()
        ctx.guild.id = 1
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

    async def test_drop_pings_dropper_and_wishlisters_who_have_not_opted_out(self):
        cards = [{"id": str(i), "name": "Card", "set_name": "Test"} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory:
            store = InventoryStore(Path(directory) / "inventory.sqlite3")
            store.initialize()
            store.set_activity_drop_channel(1, 4)
            store.add_wishlist_card(2, cards[0])
            store.add_wishlist_card(3, cards[0])
            store.toggle_wishlist_notifications(3)
            bot = create_bot([{"name": "Test", "cards": cards}], store)
            ctx = Mock()
            ctx.guild.id = 1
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
