import asyncio
import json
import logging
import math
import os
from pathlib import Path
import random
import time
from typing import Any

import discord
import requests
from discord.ext import commands

from drop_image import create_drop_image
from drop_logic import choose_rated_card, draw_drop, draw_mixed_drop
from inventory_store import (
    CardAlreadyClaimedError,
    CardClaimCooldownError,
    DropExpiredError,
    InventoryStore,
)


DATA_PATH = Path(os.environ.get("DROP_DATA_PATH", Path(__file__).with_name("drop_cards.json")))
INVENTORY_DB_PATH = Path(
    os.environ.get(
        "INVENTORY_DB_PATH", Path(__file__).with_name("inventory.sqlite3")
    )
)
DROP_CLAIM_TIMEOUT_SECONDS = 60
logger = logging.getLogger(__name__)


def create_inventory_embed(
    cards: list[dict[str, Any]], page: int, total_pages: int, total: int
) -> discord.Embed:
    if cards:
        description = "\n".join(
            f"🃏 **{card['name']}** · {card['set_name']} · "
            f"Print #{card['print_number']} · `{card['card_code']}`"
            for card in cards
        )
    else:
        description = "Your Pokédex is empty. Claim a card from a `p!drop`."

    embed = discord.Embed(
        title=f"Pokédex · Page {page}/{total_pages}",
        description=description,
        color=discord.Color.gold(),
    )
    embed.set_footer(text=f"{total} card(s) · 20 cards per page")
    return embed


def select_drop_set(
    sets: list[dict[str, Any]], requested_name: str | None = None
) -> dict[str, Any]:
    if requested_name:
        for card_set in sets:
            if card_set["name"].casefold() == requested_name.casefold():
                return card_set
        raise ValueError(f"Unknown set {requested_name!r}")

    return random.SystemRandom().choice(sets)


class ClaimCardButton(discord.ui.Button):
    def __init__(self, view: "DropClaimView", slot: int, disabled: bool = False):
        super().__init__(
            label=str(slot + 1),
            style=discord.ButtonStyle.primary,
            custom_id=f"drop:{view.drop_id}:{slot}",
            disabled=disabled,
        )
        self.drop_view = view
        self.slot = slot

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.drop_view.claim(interaction, self)


class DropClaimView(discord.ui.View):
    def __init__(
        self,
        store: InventoryStore,
        drop_id: str,
        cards: list[dict[str, Any]],
        expires_at: int,
        claimed_slots: set[int] | None = None,
    ):
        super().__init__(timeout=None)
        self.store = store
        self.drop_id = drop_id
        self.cards = cards
        self.expires_at = expires_at
        self.lock = asyncio.Lock()
        self.claimed_slots = claimed_slots or set()
        for slot in range(3):
            self.add_item(
                ClaimCardButton(self, slot, disabled=slot in self.claimed_slots)
            )

    async def claim(
        self, interaction: discord.Interaction, button: ClaimCardButton
    ) -> None:
        async with self.lock:
            await self._claim(interaction, button)

    async def _claim(
        self, interaction: discord.Interaction, button: ClaimCardButton
    ) -> None:
        try:
            card = self.store.claim_card(
                self.drop_id, button.slot, interaction.user.id
            )
        except CardAlreadyClaimedError:
            self.claimed_slots.add(button.slot)
            button.disabled = True
            await interaction.response.edit_message(view=self)
            await interaction.followup.send(
                "That card has already been claimed.", ephemeral=True
            )
            return
        except CardClaimCooldownError as error:
            minutes, seconds = divmod(error.retry_after, 60)
            await interaction.response.send_message(
                f"You can claim another card in {minutes}m {seconds}s.",
                ephemeral=True,
            )
            return
        except DropExpiredError:
            await interaction.response.edit_message(view=None)
            await interaction.followup.send("This drop has expired.", ephemeral=True)
            return

        self.claimed_slots.add(button.slot)
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(
            f"{interaction.user.mention} has claimed **{card['name']}**."
        )


async def expire_drop_message(
    store: InventoryStore,
    drop_id: str,
    message: discord.Message | discord.PartialMessage,
    expires_at: float,
    lock: asyncio.Lock,
) -> None:
    await asyncio.sleep(max(0, expires_at - time.time()))
    while True:
        try:
            async with lock:
                await message.edit(view=None)
        except discord.NotFound:
            pass
        except discord.HTTPException:
            logger.exception("Could not remove expired drop buttons for %s", drop_id)
            await asyncio.sleep(30)
            continue
        store.remove_drop(drop_id)
        return


def load_drop_data(path: Path = DATA_PATH) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as data_file:
        data = json.load(data_file)

    sets = data.get("sets")
    if not isinstance(sets, list) or not sets:
        raise ValueError(f"{path} must contain a non-empty 'sets' list")

    for card_set in sets:
        cards = card_set.get("cards")
        if not isinstance(cards, list) or not cards:
            raise ValueError(f"Set {card_set.get('name')!r} must contain cards")
        for card in cards:
            rate = card.get("pull_rate")
            if rate is not None and (not isinstance(rate, int) or rate < 1):
                raise ValueError(f"Card {card.get('name')!r} has an invalid pull rate")
            if not card.get("name"):
                raise ValueError("Every drop card needs a name")
            source_set_name = card_set["name"]
            if card.get("set_name", source_set_name) != source_set_name:
                raise ValueError(
                    f"Card {card['name']!r} is listed under the wrong set"
                )
            card["set_name"] = source_set_name
        choose_rated_card(cards, 0)
    return sets


def create_bot(
    sets: list[dict[str, Any]], store: InventoryStore
) -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix=("p!", "P!"), intents=intents)

    restored_drop_ids: set[str] = set()
    expiry_tasks: set[asyncio.Task[None]] = set()

    def schedule_expiry(
        drop_id: str,
        message: discord.Message | discord.PartialMessage,
        expires_at: int,
        lock: asyncio.Lock,
    ) -> None:
        task = asyncio.create_task(
            expire_drop_message(store, drop_id, message, expires_at, lock)
        )
        expiry_tasks.add(task)
        restored_drop_ids.add(drop_id)

        def expiry_done(completed: asyncio.Task[None]) -> None:
            expiry_tasks.discard(completed)
            restored_drop_ids.discard(drop_id)

        task.add_done_callback(expiry_done)

    @bot.event
    async def on_ready() -> None:
        for drop in store.pending_drops():
            if drop["drop_id"] in restored_drop_ids:
                continue
            view = DropClaimView(
                store,
                drop["drop_id"],
                drop["cards"],
                drop["expires_at"],
                drop["claimed_slots"],
            )
            if drop["expires_at"] > time.time():
                bot.add_view(view, message_id=drop["message_id"])
            channel = bot.get_partial_messageable(drop["channel_id"])
            schedule_expiry(
                drop["drop_id"],
                channel.get_partial_message(drop["message_id"]),
                drop["expires_at"],
                view.lock,
            )

    @bot.command(name="sets")
    async def list_sets(ctx: commands.Context) -> None:
        message = "Available sets: "
        for card_set in sets:
            addition = f"{card_set['name']}, "
            if len(message) + len(addition) > 1900:
                await ctx.send(message.rstrip(", "))
                message = "Available sets: "
            message += addition
        if message != "Available sets: ":
            await ctx.send(message.rstrip(", "))

    @bot.command(name="dex")
    async def dex(ctx: commands.Context, page: int = 1) -> None:
        if page < 1:
            await ctx.send("Page numbers start at 1. Use `p!dex <page>`.")
            return

        total, cards = store.inventory_page(ctx.author.id, page)
        total_pages = max(1, math.ceil(total / 20))
        if page > total_pages:
            await ctx.send(
                f"That page is empty. Your Pokédex has {total_pages} page(s); "
                "use `p!dex <page>` to view another page."
            )
            return

        await ctx.send(
            embed=create_inventory_embed(cards, page, total_pages, total)
        )

    @bot.command(name="drop", aliases=["d"])
    @commands.cooldown(1, 20 * 60, commands.BucketType.user)
    async def drop(ctx: commands.Context, *, set_name: str | None = None) -> None:
        if set_name:
            try:
                card_set = select_drop_set(sets, set_name)
            except ValueError:
                await ctx.send("Unknown set. Use `p!sets` to see available sets.")
                return
            cards = draw_drop(card_set["cards"])
        else:
            cards = draw_mixed_drop(sets)
        cards = [{**card, "set_name": card["set_name"]} for card in cards]
        try:
            image = await asyncio.to_thread(create_drop_image, cards)
        except (requests.RequestException, OSError, ValueError) as error:
            await ctx.send(f"Couldn't load the card images for this drop: {error}")
            return

        expires_at = int(time.time()) + DROP_CLAIM_TIMEOUT_SECONDS
        drop_id = store.create_drop(ctx.channel.id, cards, expires_at)
        view = DropClaimView(store, drop_id, cards, expires_at)
        message = await ctx.send(file=discord.File(image, filename="drop.png"), view=view)
        expires_at = math.ceil(time.time() + DROP_CLAIM_TIMEOUT_SECONDS)
        view.expires_at = expires_at
        store.set_drop_message(drop_id, message.id, expires_at)
        schedule_expiry(drop_id, message, expires_at, view.lock)

    @drop.error
    async def drop_error(ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandOnCooldown):
            minutes, seconds = divmod(math.ceil(error.retry_after), 60)
            await ctx.send(
                f"You can drop cards again in {minutes}m {seconds}s."
            )
            return
        raise error

    return bot


def main() -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("Set the DISCORD_BOT_TOKEN environment variable before starting the bot")

    sets = load_drop_data()
    store = InventoryStore(INVENTORY_DB_PATH)
    store.initialize()
    create_bot(sets, store).run(token)


if __name__ == "__main__":
    main()
