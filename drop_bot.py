import asyncio
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import random
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import discord
import requests
from discord.ext import commands

from drop_image import create_drop_image
from grade_image import create_graded_card_image
from drop_logic import (
    POKEVALUES_RARITIES,
    RARITY_WEIGHTS,
    choose_rated_card,
    draw_drop,
    draw_mixed_drop,
    drop_rarity,
    pokevalues_rarity,
)
from inventory_store import (
    GRADE_LABELS,
    CardAlreadyClaimedError,
    CardClaimCooldownError,
    ClaimContestClosedError,
    DropExpiredError,
    InsufficientItemsError,
    InventoryStore,
    MARKET_PAGE_SIZE,
    MarketListingNotFoundError,
    PAGE_SIZE,
    TradeExpiredError,
    TradeNotFoundError,
    WishlistDuplicateError,
    WishlistFullError,
)


DATA_PATH = Path(os.environ.get("DROP_DATA_PATH", Path(__file__).with_name("drop_cards.json")))
INVENTORY_DB_PATH = Path(
    os.environ.get(
        "INVENTORY_DB_PATH", Path(__file__).with_name("inventory.sqlite3")
    )
)
DROP_CLAIM_TIMEOUT_SECONDS = 60
TRADE_TIMEOUT_SECONDS = 3600
ACTIVITY_MESSAGE_THRESHOLD = 30
ACTIVITY_USER_INTERVAL = 10
ACTIVITY_DROP_INTERVAL = 3 * 60
COMMANDS_PAGE_SIZE = 15
GUARANTEED_GOOD_CARD_USER_IDS = {729509574486523907}
MULTI_DROP_CHANNEL_GUILD_ID = 1581692645879840790
LOW_LUCK_GUILD_ID = 1581692645879840790
LOW_LUCK_GOOD_CARD_SCALE = 0.25
GRADING_RANGES = {
    0: (0, 1),
    1: (1, 3),
    2: (2, 5),
    3: (4, 7),
    4: (6, 9),
    5: (8, 10),
}
GRADER_NEUTRAL_PATH = Path(__file__).with_name("assets") / "grader_neutral.png"
GRADER_EXAMINING_PATH = Path(__file__).with_name("assets") / "grader_examining.png"
GRADER_COMPLETE_PATH = Path(__file__).with_name("assets") / "grader_complete.png"
logger = logging.getLogger(__name__)
PURPLE_STAR_EMOJI = "<:cosmicamethyststar:1581792801622851715>"


def grading_range(freshness_stars: int) -> tuple[int, int]:
    try:
        return GRADING_RANGES[freshness_stars]
    except KeyError as error:
        raise ValueError("Freshness stars must be between 0 and 5.") from error


def grade_star_requirement(grade: int) -> int:
    for stars, (minimum, maximum) in GRADING_RANGES.items():
        if minimum <= grade <= maximum:
            return stars
    raise ValueError("Grade must be between 0 and 10.")


def create_inventory_embed(
    cards: list[dict[str, Any]], page: int, total_pages: int, total: int,
    order: str = "time",
) -> discord.Embed:
    if cards:
        lines = []
        for card in cards:
            number = f" #{card['number']}" if card.get("number") else ""
            status_icon = (
                "🏷️ " if card.get("grade") is not None
                else "🛡️ " if card.get("has_sleeve") else "🃏 "
            )
            lines.append(
                f"{status_icon}"
                f"**{card['name']}**{number} · {card['set_name']} · "
                f"{pokevalues_rarity(card).replace('_', ' ').title()} · "
                f"Print #{card['print_number']} · `{card['card_code']}` · "
                f"♡ {card.get('wishlist_count', 0)}"
            )
        description = "\n".join(lines)
    else:
        description = "Your Pokédex is empty. Claim a card from a `p!drop`."

    embed = discord.Embed(
        title=f"Pokédex · Ordered by {order.title()} · Page {page}/{total_pages}",
        description=description,
        color=discord.Color.gold(),
    )
    embed.set_footer(text=f"{total} card(s) · 20 cards per page")
    return embed


def card_label(card: dict[str, Any]) -> str:
    number = f" #{card['number']}" if card.get("number") else ""
    return f"{card['name']} · {card['set_name']}{number}"


def market_price(card: dict[str, Any]) -> str:
    if card["currency"] == "pd":
        return f"💰 {card['price']} PD"
    return f"🟡 {card['price']} Golden Bottle Cap{'s' if card['price'] != 1 else ''}"


def parse_market_price(parts: list[str]) -> tuple[str, int]:
    text = " ".join(parts).strip().casefold()
    match = re.fullmatch(
        r"(\d+)\s*(pd|gbc|gbcs|golden\s*bottle\s*cap(?:s)?)",
        text,
    )
    if not match:
        raise ValueError(
            "Use a price such as `100pd`, `3gbc`, or `3 Golden Bottle Caps`."
        )
    amount = int(match.group(1))
    if amount < 1:
        raise ValueError("The market price must be at least 1.")
    return ("pd" if match.group(2) == "pd" else "gbc", amount)


def market_listing_embed(card: dict[str, Any]) -> discord.Embed:
    stars = "⭐" * card["freshness_stars"]
    stars += "☆" * (5 - card["freshness_stars"])
    embed = discord.Embed(
        title=f"{card['name']} · Market",
        description=market_price(card),
        color=discord.Color.gold(),
    )
    embed.add_field(name="Set", value=card["set_name"], inline=True)
    embed.add_field(name="Rarity", value=card.get("rarity") or "Unknown", inline=True)
    embed.add_field(name="Freshness", value=stars, inline=True)
    embed.add_field(
        name="Sleeve", value="✨ Slay sleeve" if card["has_sleeve"] else "None",
        inline=True,
    )
    embed.add_field(name="Card Code", value=f"`{card['card_code']}`", inline=True)
    embed.add_field(name="Seller", value=f"<@{card['seller_id']}>", inline=True)
    if card.get("image_url"):
        embed.set_image(url=card["image_url"])
    return embed


def search_wishlist_cards(
    cards: list[dict[str, Any]], query: str, counts: dict[str, int]
) -> list[dict[str, Any]]:
    number_match = re.fullmatch(r"(.+?)\s+(\d+/\d+)", query.strip())
    name_query = number_match.group(1) if number_match else query
    number_query = number_match.group(2) if number_match else None

    def matches(card: dict[str, Any]) -> bool:
        if name_query.casefold() not in card["name"].casefold():
            return False
        if number_query is None:
            return True
        card_number = str(card.get("number") or "")
        return (
            card_number.casefold() == number_query.casefold()
            or card_number.casefold() == number_query.split("/", 1)[0]
        )

    return sorted(
        (card for card in cards if matches(card)),
        key=lambda card: (
            -counts.get(str(card["id"]), 0),
            RARITY_WEIGHTS[drop_rarity(card)] if not counts.get(str(card["id"]), 0) else 0,
            card["name"].casefold(), card["set_name"].casefold(), str(card["id"]),
        ),
    )


class InventoryPaginationView(discord.ui.View):
    def __init__(
        self, owner_id: int, store: InventoryStore, page: int, total_pages: int,
        category: str | None = None, query: str | None = None,
        order: str = "time",
        filters: dict[str, Any] | None = None,
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.store = store
        self.page = page
        self.total_pages = total_pages
        self.category = category
        self.query = query
        self.order = order
        self.filters = filters or {}
        self.prev_button = discord.ui.Button(
            label="← Previous", style=discord.ButtonStyle.secondary, disabled=page <= 1
        )
        self.next_button = discord.ui.Button(
            label="Next →", style=discord.ButtonStyle.secondary, disabled=page >= total_pages
        )
        self.prev_button.callback = self.prev_page
        self.next_button.callback = self.next_page
        self.add_item(self.prev_button)
        self.add_item(self.next_button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran this command can use these controls.",
                ephemeral=True,
            )
            return False
        return True

    async def prev_page(self, interaction: discord.Interaction) -> None:
        self.page -= 1
        total, cards = self.store.inventory_page(
            self.owner_id, self.page, self.category, self.query, self.order,
            filters=self.filters
        )
        self.prev_button.disabled = self.page <= 1
        self.next_button.disabled = self.page >= self.total_pages
        await interaction.response.edit_message(
            embed=create_inventory_embed(
                cards, self.page, self.total_pages, total, self.order
            ),
            view=self
        )

    async def next_page(self, interaction: discord.Interaction) -> None:
        self.page += 1
        total, cards = self.store.inventory_page(
            self.owner_id, self.page, self.category, self.query, self.order,
            filters=self.filters
        )
        self.prev_button.disabled = self.page <= 1
        self.next_button.disabled = self.page >= self.total_pages
        await interaction.response.edit_message(
            embed=create_inventory_embed(
                cards, self.page, self.total_pages, total, self.order
            ),
            view=self
        )


def create_commands_embed(
    entries: list[tuple[str, str]], page: int, total_pages: int
) -> discord.Embed:
    start = (page - 1) * COMMANDS_PAGE_SIZE
    lines = [
        f"`p!{usage}` — {description}"
        for usage, description in entries[start:start + COMMANDS_PAGE_SIZE]
    ]
    return discord.Embed(
        title=f"Commands · Page {page}/{total_pages}",
        description="\n".join(lines),
        color=discord.Color.blurple(),
    ).set_footer(text=f"{len(entries)} commands · {COMMANDS_PAGE_SIZE} per page")


class CommandsPaginationView(discord.ui.View):
    def __init__(
        self, owner_id: int, entries: list[tuple[str, str]],
        page: int, total_pages: int,
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.entries = entries
        self.page = page
        self.total_pages = total_pages
        self.previous = discord.ui.Button(
            label="← Previous",
            style=discord.ButtonStyle.secondary,
            disabled=page <= 1,
        )
        self.next = discord.ui.Button(
            label="Next →",
            style=discord.ButtonStyle.secondary,
            disabled=page >= total_pages,
        )
        self.previous.callback = self.previous_page
        self.next.callback = self.next_page
        self.add_item(self.previous)
        self.add_item(self.next)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran this command can use these controls.",
                ephemeral=True,
            )
            return False
        return True

    async def change_page(
        self, interaction: discord.Interaction, change: int
    ) -> None:
        self.page += change
        self.previous.disabled = self.page <= 1
        self.next.disabled = self.page >= self.total_pages
        await interaction.response.edit_message(
            embed=create_commands_embed(
                self.entries, self.page, self.total_pages
            ),
            view=self,
        )

    async def previous_page(self, interaction: discord.Interaction) -> None:
        await self.change_page(interaction, -1)

    async def next_page(self, interaction: discord.Interaction) -> None:
        await self.change_page(interaction, 1)


class GradePaymentView(discord.ui.View):
    def __init__(
        self,
        owner_id: int,
        on_payment: Callable[[discord.Interaction, str], Awaitable[None]],
    ):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        self.on_payment = on_payment

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who started this grading can choose payment.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Pay 750 PD", style=discord.ButtonStyle.success)
    async def pay_pd(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.on_payment(interaction, "pd")

    @discord.ui.button(label="Pay 1 GBC", style=discord.ButtonStyle.primary)
    async def pay_gbc(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.on_payment(interaction, "gbc")


class GradeAgainView(discord.ui.View):
    def __init__(
        self,
        owner_id: int,
        on_yes: Callable[[discord.Interaction], Awaitable[None]],
        on_no: Callable[[discord.Interaction], Awaitable[None]],
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.on_yes = on_yes
        self.on_no = on_no

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person whose card was graded can answer.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Yes", style=discord.ButtonStyle.success)
    async def yes(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.edit_message(view=None)
        await self.on_yes(interaction)

    @discord.ui.button(label="No", style=discord.ButtonStyle.secondary)
    async def no(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.on_no(interaction)


class GradeBribeView(discord.ui.View):
    def __init__(
        self,
        owner_id: int,
        on_bribe: Callable[[discord.Interaction, int], Awaitable[None]],
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.on_bribe = on_bribe

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the card owner can bribe Larry.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Bribe", style=discord.ButtonStyle.danger)
    async def bribe(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(GradeBribeModal(self.on_bribe))


class GradeBribeModal(discord.ui.Modal, title="Bribe Larry"):
    def __init__(
        self,
        on_bribe: Callable[[discord.Interaction, int], Awaitable[None]],
    ):
        super().__init__(timeout=180)
        self.on_bribe = on_bribe
        self.amount = discord.ui.TextInput(
            label="How many Pokédollars?",
            placeholder="50 PD is the minimum safe bribe",
            min_length=1,
            max_length=8,
            required=True,
        )
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            amount = int(str(self.amount.value))
        except ValueError:
            await interaction.response.send_message(
                "Enter a whole number of Pokédollars.", ephemeral=True
            )
            return
        await self.on_bribe(interaction, amount)


class WishlistView(discord.ui.View):
    def __init__(self, owner_id: int, store: InventoryStore):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.store = store

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran this command can use these controls.",
                ephemeral=True,
            )
            return False
        return True


def release_result_embed(result: dict[str, Any]) -> discord.Embed:
    count = len(result["cards"])
    label = (
        f"**{count} cards**"
        if count != 1
        else f"**{result['cards'][0]['name']}**"
    )
    removed = result.get("removed_from_trades", 0)
    trade_text = (
        f"\nRemoved {removed} offer(s) from pending trades."
        if removed else ""
    )
    return discord.Embed(
        title="Cards Released",
        description=(
            f"Released {label} for 💰 **{result['pokedollars']} PD**."
            f"{trade_text}"
        ),
        color=discord.Color.green(),
    )


class ReleaseConfirmView(discord.ui.View):
    def __init__(
        self, owner_id: int, store: InventoryStore, card_code: str | None
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.store = store
        self.card_code = card_code

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran this command can confirm this release.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Yes", style=discord.ButtonStyle.danger)
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        result = self.store.release_cards(self.owner_id, self.card_code)
        if result.get("not_owned"):
            await interaction.response.edit_message(
                content="That card is no longer in your Pokédex.",
                embed=None,
                view=None,
            )
            self.stop()
            return
        if not result["cards"]:
            await interaction.response.edit_message(
                content="You no longer have cards available to release.",
                embed=None,
                view=None,
            )
            self.stop()
            return
        embed = release_result_embed(result)
        balance = self.store.get_user_items(self.owner_id)["pokedollars"]
        embed.add_field(name="Total PD", value=f"💰 {balance} PD", inline=False)
        await interaction.response.edit_message(embed=embed, view=None)
        self.stop()

    @discord.ui.button(label="No", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.edit_message(
            content="Release cancelled. Your cards were not changed.",
            embed=None,
            view=None,
        )
        self.stop()


class MarketBuyConfirmView(discord.ui.View):
    def __init__(
        self, owner_id: int, store: InventoryStore, listing: dict[str, Any]
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.store = store
        self.listing = listing

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who requested this purchase can confirm it.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Buy", style=discord.ButtonStyle.success)
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        try:
            purchased = self.store.buy_market_listing(
                self.owner_id, self.listing["card_code"]
            )
        except (MarketListingNotFoundError, InsufficientItemsError, ValueError) as error:
            await interaction.response.edit_message(
                content=str(error), embed=None, view=None
            )
            self.stop()
            return
        await interaction.response.edit_message(
            content=(
                f"Purchased **{purchased['name']}** (`{purchased['card_code']}`) "
                f"for {market_price(purchased)}."
            ),
            embed=None,
            view=None,
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.edit_message(
            content="Market purchase cancelled.", embed=None, view=None
        )
        self.stop()


class WishlistConfirmView(WishlistView):
    def __init__(self, search_view: "WishlistSearchView", card: dict[str, Any]):
        super().__init__(search_view.owner_id, search_view.store)
        self.search_view = search_view
        self.card = card

    @discord.ui.button(label="Yes", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.store.add_wishlist_card(self.owner_id, self.card)
        except (WishlistFullError, WishlistDuplicateError) as error:
            await interaction.response.edit_message(content=str(error), embed=None, view=None)
            self.stop()
            return
        await interaction.response.edit_message(
            content=f"Added **{discord.utils.escape_markdown(card_label(self.card))}** to your wishlist.",
            embed=None, view=None,
        )
        self.stop()

    @discord.ui.button(label="No", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        previous = self.search_view
        view = WishlistSearchView(
            previous.owner_id, previous.store, previous.cards, previous.counts,
            page=previous.page,
        )
        await interaction.response.edit_message(embed=view.embed(), view=view)
        self.stop()


class WishlistSelect(discord.ui.Select):
    def __init__(self, view: "WishlistSearchView"):
        start = view.page * 10
        options = [
            discord.SelectOption(
                label=card_label(card)[:100],
                description=f"Wishlist: {view.counts.get(str(card['id']), 0)}",
                value=str(index),
            )
            for index, card in enumerate(view.cards[start:start + 10], start=start)
        ]
        super().__init__(placeholder="Select a card", options=options)
        self.search_view = view

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.search_view
        card = view.cards[int(self.values[0])]
        if view.remove:
            removed = view.store.remove_wishlist_card(view.owner_id, str(card["id"]))
            message = (
                f"Removed **{discord.utils.escape_markdown(card_label(card))}** from your wishlist."
                if removed else "That card is no longer on your wishlist."
            )
            await interaction.response.edit_message(content=message, embed=None, view=None)
        else:
            embed = discord.Embed(
                title="Add to your wishlist?",
                description=discord.utils.escape_markdown(card_label(card)),
                color=discord.Color.gold(),
            )
            if card.get("image_url"):
                embed.set_image(url=card["image_url"])
            await interaction.response.edit_message(
                embed=embed, view=WishlistConfirmView(view, card)
            )
        view.stop()


class WishlistSearchView(WishlistView):
    def __init__(
        self, owner_id: int, store: InventoryStore, cards: list[dict[str, Any]],
        counts: dict[str, int], remove: bool = False, page: int = 0,
    ):
        super().__init__(owner_id, store)
        self.cards = cards
        self.counts = counts
        self.remove = remove
        self.page = page
        self.update_components()

    def update_components(self) -> None:
        self.clear_items()
        self.add_item(WishlistSelect(self))
        for label, direction, disabled in (
            ("Previous", -1, self.page == 0),
            ("Next", 1, (self.page + 1) * 10 >= len(self.cards)),
        ):
            button = discord.ui.Button(label=label, disabled=disabled)

            async def change_page(interaction: discord.Interaction, step: int = direction) -> None:
                self.page += step
                self.update_components()
                await interaction.response.edit_message(embed=self.embed(), view=self)

            button.callback = change_page
            self.add_item(button)

    def embed(self) -> discord.Embed:
        start = self.page * 10
        lines = [
            f"`{index + 1}.` ♡{self.counts.get(str(card['id']), 0)} · "
            f"{discord.utils.escape_markdown(card_label(card))}"
            for index, card in enumerate(self.cards[start:start + 10], start=start)
        ]
        return discord.Embed(
            title="Choose a card to remove" if self.remove else "Card results",
            description=f"Showing {start + 1}–{min(start + 10, len(self.cards))} of {len(self.cards)}\n"
                        + "\n".join(lines),
            color=discord.Color.gold(),
        )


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
        dropper_id: int = 0,
    ):
        super().__init__(timeout=None)
        self.store = store
        self.drop_id = drop_id
        self.cards = cards
        self.expires_at = expires_at
        self.dropper_id = dropper_id
        self.lock = asyncio.Lock()
        self.contest_tasks: dict[int, asyncio.Task[None]] = {}
        self.claimed_slots = claimed_slots or set()
        self.buttons: list[ClaimCardButton] = []
        for slot in range(3):
            button = ClaimCardButton(self, slot, disabled=slot in self.claimed_slots)
            self.buttons.append(button)
            self.add_item(button)

    async def claim(
        self, interaction: discord.Interaction, button: ClaimCardButton
    ) -> None:
        async with self.lock:
            await self._claim(interaction, button)

    async def _claim(
        self, interaction: discord.Interaction, button: ClaimCardButton
    ) -> None:
        if interaction.message is None:
            raise ValueError("A claim interaction must include the drop message")
        try:
            ends_at, joined = self.store.join_claim_contest(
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
                f"{interaction.user.mention} is on cooldown {minutes}m {seconds}s."
            )
            return
        except ClaimContestClosedError:
            await interaction.response.send_message(
                "This contest has ended; the winner is being chosen.", ephemeral=True
            )
            return
        except DropExpiredError:
            await interaction.response.send_message("This drop has expired.", ephemeral=True)
            return

        self.schedule_contest(button.slot, ends_at, interaction.message)
        await interaction.response.send_message(
            "You entered the card contest." if joined else "You already entered this contest.",
            ephemeral=True,
        )

    def schedule_contest(
        self, slot: int, ends_at: float,
        message: discord.Message | discord.PartialMessage,
    ) -> None:
        existing = self.contest_tasks.get(slot)
        if existing and not existing.done():
            return
        task = asyncio.create_task(self.resolve_contest(slot, ends_at, message))
        self.contest_tasks[slot] = task

        def contest_done(completed: asyncio.Task[None]) -> None:
            if not completed.cancelled() and completed.exception():
                logger.error(
                    "Could not resolve contest for drop %s slot %s",
                    self.drop_id, slot, exc_info=completed.exception(),
                )
            elif self.contest_tasks.get(slot) is completed:
                self.contest_tasks.pop(slot, None)

        task.add_done_callback(contest_done)

    async def resolve_contest(
        self, slot: int, ends_at: float,
        message: discord.Message | discord.PartialMessage,
    ) -> None:
        await asyncio.sleep(max(0, ends_at - time.time()))
        async with self.lock:
            participants = self.store.claim_contestants(self.drop_id, slot)
            candidates = participants.copy()
            random.SystemRandom().shuffle(candidates)
            if self.dropper_id in candidates:
                candidates.remove(self.dropper_id)
                candidates.insert(0, self.dropper_id)
            for winner in candidates:
                try:
                    card = self.store.claim_card(self.drop_id, slot, winner, contest=True)
                except CardClaimCooldownError:
                    continue
                except CardAlreadyClaimedError:
                    self.store.remove_claim_contest(self.drop_id, slot)
                    return
                break
            else:
                self.store.remove_claim_contest(self.drop_id, slot)
                await message.channel.send("Nobody in the contest can claim this card.")
                return

            self.claimed_slots.add(slot)
            self.buttons[slot].disabled = True
            await message.edit(view=self)
            if len(participants) == 1:
                content = f"<@{winner}> has claimed **{card['name']}**."
            elif len(participants) == 2:
                other = next(user for user in participants if user != winner)
                content = f"<@{winner}> got the card over <@{other}>"
            else:
                content = f"<@{winner}> fought {len(participants) - 1} and took the card"
            content += f"\nCard Code: `{card['card_code']}`"
            await message.channel.send(content)


async def expire_drop_message(
    store: InventoryStore,
    drop_id: str,
    message: discord.Message | discord.PartialMessage,
    expires_at: float,
    lock: asyncio.Lock,
    view: DropClaimView | None = None,
) -> None:
    await asyncio.sleep(max(0, expires_at - time.time()))
    if view:
        await asyncio.gather(*list(view.contest_tasks.values()))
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


class TradeActionView(discord.ui.View):
    def __init__(self, store: InventoryStore, trade_id: str, responder_id: int):
        super().__init__(timeout=TRADE_TIMEOUT_SECONDS)
        self.store = store
        self.trade_id = trade_id
        self.responder_id = responder_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.responder_id:
            await interaction.response.send_message(
                "Only the person who was asked can accept or decline this trade.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.store.accept_trade(self.trade_id, interaction.user.id)
            embed = discord.Embed(
                title="Trade Accepted",
                description="Trade accepted! Both players can now confirm.",
                color=discord.Color.green(),
            )
            await interaction.response.edit_message(embed=embed, view=None)
        except TradeNotFoundError:
            await interaction.response.send_message("Trade not found.", ephemeral=True)
        except TradeExpiredError:
            await interaction.response.send_message("This trade has expired.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"Error: {str(e)}", ephemeral=True)

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.store.decline_trade(self.trade_id, interaction.user.id)
            embed = discord.Embed(
                title="Trade Declined",
                description="Trade declined.",
                color=discord.Color.red(),
            )
            await interaction.response.edit_message(embed=embed, view=None)
        except TradeNotFoundError:
            await interaction.response.send_message("Trade not found.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"Error: {str(e)}", ephemeral=True)


def load_drop_data(path: Path = DATA_PATH) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as data_file:
        data = json.load(data_file)

    sets = data.get("sets")
    if not isinstance(sets, list) or not sets:
        raise ValueError(f"{path} must contain a non-empty 'sets' list")

    for card_set in sets:
        if not isinstance(card_set, dict) or not isinstance(card_set.get("cards"), list):
            continue
        for card in card_set["cards"]:
            if not isinstance(card, dict) or card.get("id") is None:
                continue
            legacy_id = str(card["id"])
            identity = json.dumps(
                [
                    str(card_set.get("name") or ""),
                    str(card.get("name") or ""),
                    str(card.get("number") or ""),
                    str(card.get("image_url") or ""),
                ],
                ensure_ascii=True,
                separators=(",", ":"),
            )
            card["legacy_id"] = legacy_id
            card["id"] = f"card-{hashlib.sha256(identity.encode()).hexdigest()[:20]}"

    filtered_sets = []
    for card_set in sets:
        cards = card_set.get("cards")
        if not isinstance(cards, list) or not cards:
            raise ValueError(f"Set {card_set.get('name')!r} must contain cards")
        valid_cards = [
            card
            for card in cards
            if "logo" not in str(card.get("name") or "").casefold()
            and not re.search(
                r"(?:branding|[/_-]logo(?:[/_.-]|$))",
                str(card.get("image_url") or ""),
                re.IGNORECASE,
            )
        ]
        unique_cards: dict[str, dict[str, Any]] = {}
        for card in valid_cards:
            image_url = str(card.get("image_url") or "").strip().casefold()
            base_number = str(card.get("number") or "").split("/", 1)[0].casefold()
            identity = (
                image_url
                if image_url
                else "|".join((
                    str(card.get("name") or "").casefold(),
                    base_number,
                ))
            )
            current = unique_cards.get(identity)
            if current is None or (
                str(card.get("legacy_id", card.get("id")) or "").startswith("csv-")
                is False
                and str(current.get("legacy_id", current.get("id")) or "").startswith("csv-")
            ):
                unique_cards[identity] = card
        cards = list(unique_cards.values())
        if not cards:
            continue
        card_set["cards"] = cards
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
        filtered_sets.append(card_set)
    sets = filtered_sets
    if not sets:
        raise ValueError(f"{path} must contain at least one set with cards")
    return sets


def create_bot(
    sets: list[dict[str, Any]], store: InventoryStore
) -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix=("p!", "P!"), intents=intents)
    catalog = [card for card_set in sets for card in card_set["cards"]]

    restored_drop_ids: set[str] = set()
    expiry_tasks: set[asyncio.Task[None]] = set()
    activity_locks: dict[int, asyncio.Lock] = {}
    grade_sessions: dict[tuple[int, int], dict[str, Any]] = {}
    timed_drop_task: asyncio.Task[None] | None = None

    def schedule_expiry(
        drop_id: str,
        message: discord.Message | discord.PartialMessage,
        expires_at: int,
        view: DropClaimView,
    ) -> None:
        task = asyncio.create_task(
            expire_drop_message(store, drop_id, message, expires_at, view.lock, view)
        )
        expiry_tasks.add(task)
        restored_drop_ids.add(drop_id)

        def expiry_done(completed: asyncio.Task[None]) -> None:
            expiry_tasks.discard(completed)
            restored_drop_ids.discard(drop_id)
            if not completed.cancelled() and completed.exception():
                logger.error("Expiry failed for drop %s", drop_id, exc_info=completed.exception())

        task.add_done_callback(expiry_done)

    async def publish_drop(
        channel_id: int, send: Callable[..., Awaitable[discord.Message]],
        cards: list[dict[str, Any]], dropper_id: int,
        content: str, mentioned_users: list[int],
        mention_role_id: int | None = None,
    ) -> bool:
        try:
            image = await asyncio.to_thread(create_drop_image, cards)
        except (requests.RequestException, OSError, ValueError) as error:
            if dropper_id:
                store.refund_cooldown(dropper_id, "drop")
            logger.exception(
                "Couldn't load card images for a drop in channel %s (dropper %s): %s",
                channel_id,
                dropper_id,
                error,
            )
            return False

        expires_at = int(time.time()) + DROP_CLAIM_TIMEOUT_SECONDS
        drop_id = store.create_drop(channel_id, cards, expires_at, dropper_id)
        view = DropClaimView(store, drop_id, cards, expires_at, dropper_id=dropper_id)
        users = store.wishlist_notification_users([str(card["id"]) for card in cards])
        chunks = [users[index:index + 80] for index in range(0, len(users), 80)]
        try:
            for chunk in chunks[:-1]:
                await send(
                    "A card from your wishlist is dropping: " + ", ".join(f"<@{user_id}>" for user_id in chunk),
                    allowed_mentions=discord.AllowedMentions(
                        everyone=False, roles=False,
                        users=[discord.Object(id=user_id) for user_id in chunk],
                        replied_user=False,
                    ),
                )
            last_chunk = chunks[-1] if chunks else []
            if last_chunk:
                content += "\nA card from your wishlist is dropping: " + ", ".join(
                    f"<@{user_id}>" for user_id in last_chunk
                )
            if mention_role_id is not None:
                content = f"<@&{mention_role_id}> {content}"
            message = await send(
                content, file=discord.File(image, filename="drop.png"), view=view,
                allowed_mentions=discord.AllowedMentions(
                    everyone=False,
                    roles=(
                        [discord.Object(id=mention_role_id)]
                        if mention_role_id is not None else False
                    ),
                    users=[discord.Object(id=user_id) for user_id in [*mentioned_users, *last_chunk]],
                    replied_user=False,
                ),
            )
        except discord.HTTPException:
            store.remove_drop(drop_id)
            raise
        expires_at = math.ceil(time.time() + DROP_CLAIM_TIMEOUT_SECONDS)
        view.expires_at = expires_at
        store.set_drop_message(drop_id, message.id, expires_at)
        schedule_expiry(drop_id, message, expires_at, view)
        return True

    async def publish_timed_drop() -> None:
        channel_ids = store.drop_channels(MULTI_DROP_CHANNEL_GUILD_ID)
        if not channel_ids:
            return
        guild = bot.get_guild(MULTI_DROP_CHANNEL_GUILD_ID)
        if guild is None:
            return
        channel_id = random.choice(channel_ids)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            logger.error(
                "Timed drop channel %s is unavailable in guild %s",
                channel_id,
                MULTI_DROP_CHANNEL_GUILD_ID,
            )
            return
        counts = store.wishlist_counts()
        cards = draw_mixed_drop(
            sets,
            wishlist_counts=counts,
            good_card_weight_scale=LOW_LUCK_GOOD_CARD_SCALE,
        )
        await publish_drop(
            channel.id,
            channel.send,
            list(cards),
            0,
            "Timed drop!",
            [],
            store.activity_drop_role(MULTI_DROP_CHANNEL_GUILD_ID),
        )

    async def timed_drop_loop() -> None:
        while True:
            await asyncio.sleep(random.randint(3 * 60, 5 * 60))
            try:
                await publish_timed_drop()
            except asyncio.CancelledError:
                raise
            except discord.HTTPException:
                logger.exception(
                    "Couldn't publish a timed drop in guild %s",
                    MULTI_DROP_CHANNEL_GUILD_ID,
                )

    original_close = bot.close

    async def close_with_timed_drop() -> None:
        nonlocal timed_drop_task
        if timed_drop_task is not None and not timed_drop_task.done():
            timed_drop_task.cancel()
            try:
                await timed_drop_task
            except asyncio.CancelledError:
                pass
        await original_close()

    bot.close = close_with_timed_drop

    def grade_embed(
        stage: str, payment_currency: str | None = None,
    ) -> tuple[discord.Embed, discord.Embed]:
        portrait = discord.Embed(color=discord.Color.dark_grey())
        portrait.set_image(url="attachment://grader.png")
        details = discord.Embed(
            title="PokéCard Grading Service",
            color=discord.Color.red(),
        )
        if stage == "welcome":
            details.description = (
                "Choose your payment method, then submit your card with "
                "`p!add <cardcode>`."
            )
            details.add_field(name="Pokédollars", value="750 PD", inline=True)
            details.add_field(name="Golden Bottle Caps", value="1 GBC", inline=True)
        elif stage == "payment":
            payment = "750 PD" if payment_currency == "pd" else "1 GBC"
            details.description = (
                f"Payment selected: **{payment}**.\n"
                "Now show me the card: `p!add <cardcode>`"
            )
        elif stage == "examining":
            details.description = "The card is being inspected."
            details.set_footer(text="This may take a moment...")
        else:
            details.description = stage
        return portrait, details

    async def begin_grade_session(
        ctx: commands.Context,
    ) -> None:
        key = (ctx.author.id, ctx.channel.id)

        async def choose_payment(
            interaction: discord.Interaction, currency: str
        ) -> None:
            session = grade_sessions.get(key)
            if session is None or session["state"] != "awaiting_payment":
                await interaction.response.send_message(
                    "This grading session is no longer active.",
                    ephemeral=True,
                )
                return
            items = store.get_user_items(ctx.author.id)
            has_payment = (
                items["pokedollars"] >= 750
                if currency == "pd"
                else items["golden_bottle_caps"] >= 1
            )
            if not has_payment:
                session["state"] = "rejected"
                await interaction.response.edit_message(
                    content="Hmph, it seems like you don't have enough.",
                    view=None,
                )
                await asyncio.sleep(5)
                if grade_sessions.get(key) is session:
                    grade_sessions.pop(key)
                try:
                    await interaction.message.delete()
                except discord.HTTPException:
                    logger.exception(
                        "Couldn't delete rejected grading message for user %s",
                        ctx.author.id,
                    )
                return
            session["payment_currency"] = currency
            session["state"] = "awaiting_card"
            portrait, details = grade_embed("payment", currency)
            await interaction.response.edit_message(
                content="So, show me your card.",
                embeds=[portrait, details],
                view=None,
            )

        session = {
            "state": "welcome",
            "payment_currency": None,
            "message": None,
            "context": ctx,
        }
        grade_sessions[key] = session
        portrait, details = grade_embed("welcome")
        message = await ctx.send(
            content="So you came here to grade your cards?",
            file=discord.File(GRADER_NEUTRAL_PATH, filename="grader.png"),
            embeds=[portrait, details],
        )
        session["message"] = message
        await asyncio.sleep(3)
        if grade_sessions.get(key) is not session or session["state"] != "welcome":
            return
        session["state"] = "awaiting_payment"
        await message.edit(
            content="So, show me your card. It will be 750 PD or 1 GBC.",
            embeds=[portrait, details],
            view=GradePaymentView(ctx.author.id, choose_payment),
        )

    async def submit_grade_card(
        ctx: commands.Context, card_code: str,
    ) -> None:
        key = (ctx.author.id, ctx.channel.id)
        session = grade_sessions.get(key)
        if session is None:
            return

        detail = store.card_detail(card_code)
        if detail is None or detail["owner_id"] != ctx.author.id:
            await ctx.send("Card not found in your Pokédex.")
            return
        if detail.get("grade") is not None:
            session["state"] = "bribing"
            grader_message = session["message"]
            if detail["grade"] >= 10:
                if grader_message is not None:
                    portrait, details = grade_embed(
                        "What am I supposed to do with this? "
                        "It's already a perfect 10."
                    )
                    await grader_message.edit(
                        content="What am I supposed to do with this?",
                        attachments=[
                            discord.File(
                                GRADER_COMPLETE_PATH, filename="grader.png"
                            )
                        ],
                        embeds=[portrait, details],
                        view=None,
                    )
                return

            async def bribe_card(
                interaction: discord.Interaction, amount: int
            ) -> None:
                try:
                    items = store.get_user_items(ctx.author.id)
                    if items["pokedollars"] < amount:
                        raise InsufficientItemsError(
                            f"You need {amount} PD but only have "
                            f"{items['pokedollars']} PD."
                        )
                    portrait, details = grade_embed(
                        "The bribe is under consideration."
                    )
                    await interaction.response.edit_message(
                        content="Hmmm... let me think.",
                        attachments=[
                            discord.File(
                                GRADER_EXAMINING_PATH, filename="grader.png"
                            )
                        ],
                        embeds=[portrait, details],
                        view=None,
                    )
                except (InsufficientItemsError, ValueError) as error:
                    await interaction.response.send_message(
                        str(error), ephemeral=True
                    )
                    return

                await asyncio.sleep(5)
                try:
                    result = store.bribe_grade(
                        ctx.author.id, detail["card_code"], amount
                    )
                    graded_image = await asyncio.to_thread(
                        create_graded_card_image, result
                    )
                except (
                    InsufficientItemsError, OSError, ValueError,
                    requests.RequestException,
                ) as error:
                    if interaction.message is not None:
                        await interaction.message.edit(
                            content=str(error), attachments=[], embeds=[], view=None
                        )
                    return

                if result["outcome"] == "raised":
                    description = (
                        f"Larry accepted your **{amount} PD** bribe. "
                        f"The grade increased to **{result['grade']}/10**."
                    )
                    color = discord.Color.green()
                elif result["outcome"] == "lowered":
                    description = (
                        f"Larry did not appreciate that **{amount} PD**. "
                        f"The grade dropped to **{result['grade']}/10**."
                    )
                    color = discord.Color.red()
                else:
                    description = (
                        f"Larry took your **{amount} PD**, but the grade stayed "
                        f"at **{result['grade']}/10**."
                    )
                    color = discord.Color.gold()
                embed = discord.Embed(
                    title=f"{result['name']} · Grade {result['grade']}",
                    description=description,
                    color=color,
                )
                embed.set_image(url="attachment://graded-card.png")
                embed.add_field(
                    name="Grade",
                    value=(
                        f"{result['previous_grade']}/10 → "
                        f"**{result['grade']}/10**"
                    ),
                    inline=True,
                )
                embed.add_field(
                    name="Grade Label", value=result["grade_label"], inline=True
                )
                bribe_stars = max(
                    0,
                    grade_star_requirement(result["grade"])
                    - detail["freshness_stars"],
                )
                if bribe_stars:
                    embed.add_field(
                        name="Freshness",
                        value=(
                            "⭐" * detail["freshness_stars"]
                            + PURPLE_STAR_EMOJI * bribe_stars
                            + "☆" * (
                                5 - detail["freshness_stars"] - bribe_stars
                            )
                        ),
                        inline=False,
                    )
                embed.add_field(
                    name="Certification",
                    value=f"`{result['certification_code']}`",
                    inline=False,
                )
                if interaction.message is not None:
                    portrait, details = grade_embed(description)
                    await interaction.message.edit(
                        content="Here is your card.",
                        attachments=[
                            discord.File(
                                GRADER_COMPLETE_PATH, filename="grader.png"
                            ),
                            discord.File(
                                graded_image, filename="graded-card.png"
                            )
                        ],
                        embeds=[portrait, details, embed],
                        view=None,
                    )
                session["state"] = "complete"

            if grader_message is not None:
                portrait, details = grade_embed(
                    "This card is already graded. If you want a better result, "
                    "you can try bribing me."
                )
                await grader_message.edit(
                    content="What am I supposed to do with this?",
                    attachments=[
                        discord.File(
                            GRADER_COMPLETE_PATH, filename="grader.png"
                        )
                    ],
                    embeds=[portrait, details],
                    view=GradeBribeView(ctx.author.id, bribe_card),
                )
            return
        if session["state"] != "awaiting_card":
            if session["state"] in {"welcome", "awaiting_payment"}:
                await ctx.send("Choose a payment method first.")
            else:
                await ctx.send("Please wait until the grader asks for your card.")
            return
        if not detail["has_sleeve"]:
            await ctx.send(
                "You must apply a sleeve to this card before it can be graded. "
                f"Use `p!add sleeve {detail['card_code']}`."
            )
            return

        minimum_grade, maximum_grade = grading_range(detail["freshness_stars"])
        grade = random.randint(minimum_grade, maximum_grade)
        labels = GRADE_LABELS
        certification_code = uuid.uuid4().hex[:10].upper()
        graded_card = {
            **detail,
            "grade": grade,
            "grade_label": labels[grade],
            "certification_code": certification_code,
        }
        try:
            graded_image = await asyncio.to_thread(
                create_graded_card_image, graded_card
            )
            graded = store.grade_card(
                ctx.author.id,
                card_code,
                grade,
                labels[grade],
                certification_code,
                session["payment_currency"],
            )
        except (InsufficientItemsError, OSError, ValueError, requests.RequestException) as error:
            await ctx.send(str(error))
            return

        session["state"] = "grading"
        portrait, details = grade_embed("examining")
        grader_message = session["message"]
        if grader_message is not None:
            await grader_message.edit(
                content="Hmm, let's see...",
                attachments=[
                    discord.File(GRADER_EXAMINING_PATH, filename="grader.png")
                ],
                embeds=[portrait, details],
                view=None,
            )
        await asyncio.sleep(7)
        if grade_sessions.get(key) is not session:
            return
        session["state"] = "complete"
        if grader_message is not None:
            await grader_message.edit(
                content="Here is your card.",
                attachments=[
                    discord.File(GRADER_COMPLETE_PATH, filename="grader.png")
                ],
                embeds=[portrait, details],
            )

        async def grade_another(interaction: discord.Interaction) -> None:
            await begin_grade_session(ctx)

        async def end_grading(interaction: discord.Interaction) -> None:
            if grade_sessions.get(key) is session:
                grade_sessions.pop(key)
            await interaction.response.edit_message(
                content="Goodbye. Come back whenever you have another card.",
                view=None,
            )

        result = discord.Embed(
            title=f"{graded['name']} · Grade {graded['grade']}",
            description=(
                f"**{graded['grade_label']}**\n"
                "Do you wish to grade another card?"
            ),
            color=discord.Color.red(),
        )
        result.set_image(url="attachment://graded-card.png")
        result.add_field(name="Pokémon / Name", value=graded["name"], inline=True)
        result.add_field(name="Series", value=graded["set_name"], inline=True)
        result.add_field(name="Print", value=f"#{graded['print_number']}", inline=True)
        result.add_field(name="Rarity", value=graded.get("rarity") or "Unknown", inline=True)
        result.add_field(name="Card Code", value=f"`{graded['card_code']}`", inline=True)
        result.add_field(
            name="Certification",
            value=f"`{graded['certification_code']}`",
            inline=True,
        )
        await ctx.send(
            file=discord.File(graded_image, filename="graded-card.png"),
            embed=result,
            view=GradeAgainView(ctx.author.id, grade_another, end_grading),
        )

    @bot.event
    async def on_message(message: discord.Message) -> None:
        if message.author.bot:
            return
        try:
            if message.guild and message.content.strip() and not message.content.lower().startswith("p!"):
                guild_id = message.guild.id
                lock = activity_locks.setdefault(guild_id, asyncio.Lock())
                async with lock:
                    channel_id = store.record_activity(
                        guild_id, message.author.id, int(time.time()),
                        ACTIVITY_MESSAGE_THRESHOLD, ACTIVITY_USER_INTERVAL, ACTIVITY_DROP_INTERVAL,
                    )
                    if channel_id is not None:
                        channel = message.guild.get_channel(channel_id)
                        if not isinstance(channel, discord.TextChannel):
                            logger.error("Activity drop channel %s is unavailable in guild %s", channel_id, guild_id)
                        else:
                            counts = store.wishlist_counts()
                            cards = draw_mixed_drop(sets, wishlist_counts=counts)
                            if await publish_drop(
                                channel.id,
                                channel.send,
                                list(cards),
                                0,
                                "Activity drop!",
                                [],
                                store.activity_drop_role(guild_id),
                            ):
                                store.finish_activity_drop(guild_id, int(time.time()))
        finally:
            await bot.process_commands(message)

    @bot.event
    async def on_ready() -> None:
        nonlocal timed_drop_task
        if timed_drop_task is None or timed_drop_task.done():
            timed_drop_task = asyncio.create_task(timed_drop_loop())
            bot.timed_drop_task = timed_drop_task
        for drop in store.pending_drops():
            if drop["drop_id"] in restored_drop_ids:
                continue
            view = DropClaimView(
                store,
                drop["drop_id"],
                drop["cards"],
                drop["expires_at"],
                drop["claimed_slots"],
                drop["dropper_id"],
            )
            if drop["expires_at"] > time.time():
                bot.add_view(view, message_id=drop["message_id"])
            channel = bot.get_partial_messageable(drop["channel_id"])
            message = channel.get_partial_message(drop["message_id"])
            for contest in store.claim_contests(drop["drop_id"]):
                view.schedule_contest(contest["slot"], contest["ends_at"], message)
            schedule_expiry(
                drop["drop_id"],
                message,
                drop["expires_at"],
                view,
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

    @bot.command(name="commands")
    async def list_commands(ctx: commands.Context, page: int = 1) -> None:
        entries: list[tuple[str, str]] = []
        for command in sorted(
            bot.walk_commands(), key=lambda item: item.qualified_name.casefold()
        ):
            if command.hidden:
                continue
            usage = command.qualified_name
            if command.signature:
                usage += f" {command.signature}"
            help_text = (command.help or command.brief or "No description.").split("\n")[0]
            entries.append((usage, help_text))

        total_pages = max(1, math.ceil(len(entries) / COMMANDS_PAGE_SIZE))
        if page < 1 or page > total_pages:
            await ctx.send(
                f"Command pages run from 1 to {total_pages}. "
                "Use `p!commands <page>`."
            )
            return
        await ctx.send(
            embed=create_commands_embed(entries, page, total_pages),
            view=CommandsPaginationView(
                ctx.author.id, entries, page, total_pages
            ),
        )

    @bot.command(name="v", aliases=["view"])
    async def view_card(ctx: commands.Context, *arguments: str) -> None:
        """View detailed information about a claimed card, including its freshness."""
        if len(arguments) == 2 and arguments[0].casefold() in {"m", "market"}:
            listing = store.market_listing(arguments[1])
            if listing is None:
                await ctx.send("That card is not on the market.")
                return
            await ctx.send(embed=market_listing_embed(listing))
            return
        if len(arguments) != 1:
            await ctx.send("Use `p!v <cardcode>` or `p!v market <cardcode>`.")
            return
        card_code = arguments[0]
        detail = store.card_detail(card_code)
        if not detail:
            await ctx.send("Card not found.")
            return

        freshness = detail["freshness_stars"]
        bribe_stars = 0
        if detail.get("grade") is not None:
            bribe_stars = max(0, grade_star_requirement(detail["grade"]) - freshness)
        stars_filled = "⭐" * freshness + PURPLE_STAR_EMOJI * bribe_stars
        stars_empty = "☆" * (5 - freshness - bribe_stars)
        freshness_display = stars_filled + stars_empty
        if detail["has_sleeve"]:
            freshness_display += " ✨ (Slay)"

        number = f" #{detail['number']}" if detail.get("number") else ""
        graded = detail.get("grade") is not None
        embed = discord.Embed(
            title=(
                f"{detail['name']}{number} · {detail['set_name']}"
                + (f" · Graded {detail['grade']}/10" if graded else "")
            ),
            color=discord.Color.blue(),
        )
        if graded:
            try:
                graded_image = await asyncio.to_thread(
                    create_graded_card_image, detail
                )
            except (OSError, ValueError, requests.RequestException) as error:
                await ctx.send(f"Couldn't render the graded card image: {error}")
                return
            embed.set_image(url="attachment://graded-card.png")
        elif detail["image_url"]:
            embed.set_image(url=detail["image_url"])
        
        owner = bot.get_user(detail["owner_id"])
        owner_mention = owner.mention if owner else f"<@{detail['owner_id']}>"
        
        dropper = None
        dropper_mention = "Unknown"
        if detail["dropper_id"]:
            dropper = bot.get_user(detail["dropper_id"])
            dropper_mention = dropper.mention if dropper else f"<@{detail['dropper_id']}>"

        embed.add_field(name="Freshness", value=freshness_display, inline=False)
        embed.add_field(name="Print", value=f"#{detail['print_number']}", inline=True)
        embed.add_field(name="Set", value=detail["set_name"], inline=True)
        embed.add_field(name="Owner", value=owner_mention, inline=True)
        embed.add_field(name="Dropped by", value=dropper_mention, inline=True)
        embed.add_field(name="Wishlist Count", value=detail["wishlist_count"], inline=True)
        embed.add_field(name="Card Code", value=f"`{card_code}`", inline=False)
        if graded:
            embed.add_field(
                name="Grading",
                value=(
                    f"**Graded · {detail['grade']}/10**\n"
                    f"{detail['grade_label']}"
                ),
                inline=True,
            )
            embed.add_field(
                name="Certification",
                value=f"`{detail['certification_code']}`",
                inline=True,
            )
            if bribe_stars:
                embed.add_field(
                    name="Larry's Bribe",
                    value=(
                        f"{PURPLE_STAR_EMOJI} {bribe_stars} purple star"
                        f"{'s' if bribe_stars != 1 else ''}"
                    ),
                    inline=True,
                )

        if graded:
            await ctx.send(
                file=discord.File(graded_image, filename="graded-card.png"),
                embed=embed,
            )
        else:
            await ctx.send(embed=embed)

    @bot.command(name="dex", aliases=["deks"])
    async def dex(ctx: commands.Context, *, arguments: str = "") -> None:
        page = 1
        category: str | None = None
        query: str | None = None
        order = "time"
        filters: dict[str, Any] = {"names": [], "sets": [], "pokemon": [], "tags": []}
        order_match = re.search(
            r"(?:^|\s)ordered\s+(rarity|time|wishlist|set|alphabetic)\s*$",
            arguments,
            re.IGNORECASE,
        )
        if order_match:
            order = order_match.group(1).lower()
            arguments = arguments[:order_match.start()].strip()

        flag_matches = list(re.finditer(r"--([A-Za-z]+)\b", arguments))
        if flag_matches:
            rarity_names = set(POKEVALUES_RARITIES) | {
                "holo", "holo-rare", "double", "double-rare",
                "secret", "illustration", "special-illustration",
                "shiny-holo", "shiny-rare", "hyper", "ace-spec",
                "rainbow", "prism", "radiant", "pikachu",
                "special", "full_art_special", "full-art-special",
                "full_art_rare", "full-art-rare", "gold", "shiny", "energy",
            }
            for index, match in enumerate(flag_matches):
                flag = match.group(1).casefold()
                value_start = match.end()
                value_end = (
                    flag_matches[index + 1].start()
                    if index + 1 < len(flag_matches)
                    else len(arguments)
                )
                value = arguments[value_start:value_end].strip()
                if flag in {"n", "name"}:
                    if value:
                        filters["names"].append(value)
                elif flag in {"s", "set"}:
                    if value:
                        filters["sets"].append(value)
                elif flag in {"p", "pokemon"}:
                    if value:
                        filters["pokemon"].append(value)
                elif flag in {"t", "tag"}:
                    if value:
                        filters["tags"].append(value)
                elif flag in {"sl", "sleeved", "sleeve"}:
                    filters["sleeved"] = True
                    category = "sl" if category is None else category
                elif flag == "graded":
                    filters["graded"] = True
                    category = "graded" if category is None else category
                elif flag in rarity_names:
                    normalized = (
                        flag.replace("-", "_")
                        if "_" in flag or "-" in flag
                        else flag
                    )
                    aliases = {
                        "holo": "holo_rare",
                        "double": "double_rare",
                        "secret": "secret_rare",
                        "illustration": "illustration_rare",
                        "special_illustration": "special_illustration_rare",
                        "shiny_holo": "shiny_holo_rare",
                        "shiny": "shiny_rare",
                        "hyper": "hyper_rare",
                        "ace_spec": "ace_spec_rare",
                        "rainbow": "rainbow_rare",
                        "prism": "prism_rare",
                        "radiant": "radiant_rare",
                        "pikachu": "pikachu_rare",
                    }
                    filters.setdefault("rarities", []).append(
                        aliases.get(normalized, normalized)
                    )
                elif flag == "page":
                    try:
                        page = int(value)
                    except ValueError:
                        page = 1
        elif arguments.strip():
            try:
                page = int(arguments.strip())
            except ValueError:
                await ctx.send(
                    "Use `p!dex <page>`, `p!deks --sl`, `p!dex --sleeved`, "
                    "`p!dex --graded`, "
                    "`p!dex --n <card name>`, "
                    "`p!dex --s <set name>`, `p!dex --p <Pokémon name>`, "
                    "or rarity flags such as `p!dex --shiny`. "
                    "Flags can be combined. "
                    "Add `ordered rarity|time|wishlist|set|alphabetic`."
                )
                return

        if page < 1:
            await ctx.send("Page numbers start at 1. Use `p!dex <page>`.")
            return

        total, cards = store.inventory_page(
            ctx.author.id, page, category, query, order, filters=filters
        )
        total_pages = max(1, math.ceil(total / PAGE_SIZE))
        if category == "sl" and total == 0:
            await ctx.send("You don't have any sleeved cards yet.")
            return
        if category == "graded" and total == 0:
            await ctx.send("You don't have any graded cards yet.")
            return
        if category and total == 0:
            await ctx.send("No cards in your Pokédex match that filter.")
            return
        if page > total_pages:
            await ctx.send(
                f"That page is empty. Your Pokédex has {total_pages} page(s); "
                "use `p!dex <page>` to view another page."
            )
            return

        view = InventoryPaginationView(
            ctx.author.id, store, page, total_pages, category, query, order, filters
        )
        await ctx.send(
            embed=create_inventory_embed(cards, page, total_pages, total, order),
            view=view
        )

    @bot.command(name="search", aliases=["s"])
    async def search(ctx: commands.Context, *, card_name: str = "") -> None:
        """Search your Pokédex for exact card-name matches."""
        query = card_name.strip()
        if not query:
            await ctx.send("Use `p!search <card name>`.")
            return

        total, cards = store.inventory_page(
            ctx.author.id, 1, "n", query, "time"
        )
        if total == 0:
            await ctx.send("No cards in your Pokédex match that search.")
            return

        total_pages = max(1, math.ceil(total / PAGE_SIZE))
        await ctx.send(
            embed=create_inventory_embed(cards, 1, total_pages, total, "time"),
            view=InventoryPaginationView(
                ctx.author.id, store, 1, total_pages, "n", query, "time"
            ),
        )

    @bot.command(name="gift")
    async def gift(ctx: commands.Context, *args: str) -> None:
        if len(args) < 2:
            await ctx.send(
                "Use `p!gift @user <cardcode>` or `p!gift <cardcode> @user`; "
                "for PD, use `p!gift @user 100pd`."
            )
            return

        target = None
        target_arg_index = None
        for index, arg in enumerate(args):
            try:
                target = await commands.UserConverter().convert(ctx, arg)
                target_arg_index = index
                break
            except commands.BadArgument:
                continue
        if target is None:
            await ctx.send("Tag the user you want to gift to.")
            return
        if target.id == ctx.author.id:
            await ctx.send("You cannot gift to yourself.")
            return
        if target.bot:
            await ctx.send("You cannot gift to bots.")
            return

        other_args = [arg for index, arg in enumerate(args) if index != target_arg_index]
        payload = " ".join(other_args).strip()
        pd_match = re.fullmatch(r"(\d+)\s*(pd|pokedollars?)", payload, re.IGNORECASE)
        if pd_match:
            amount = int(pd_match.group(1))
            try:
                result = store.gift_pokedollars(ctx.author.id, target.id, amount)
            except InsufficientItemsError as error:
                await ctx.send(f"❌ {error}")
            except ValueError as error:
                await ctx.send(f"❌ {error}")
            else:
                await ctx.send(
                    f"🎁 Gifted **{amount} PD** to {target.mention}. "
                    f"Your balance is now **{result['sender_balance']} PD**."
                )
            return

        card_code = payload
        try:
            card = store.gift_card(ctx.author.id, target.id, card_code)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            await ctx.send(
                f"🎁 Gifted **{card_label(card)}** (`{card['card_code']}`) "
                f"to {target.mention}."
            )

    @bot.group(name="tag", aliases=["tags"], invoke_without_command=True)
    async def tag_card(ctx: commands.Context, *args: str) -> None:
        if not args:
            tags = store.list_tags(ctx.author.id)
            if not tags:
                await ctx.send("You don't have any tags yet. Use `p!tag create <name>`.")
                return
            lines = [
                f"🏷️ **{discord.utils.escape_markdown(tag['name'])}** — "
                f"{tag['card_count']} card(s)"
                for tag in tags
            ]
            await ctx.send(embed=discord.Embed(
                title="Your Tags",
                description="\n".join(lines),
                color=discord.Color.gold(),
            ))
            return

        combined = list(args)
        card = None
        card_codes = set()
        for arg in combined:
            candidate = store.card_detail(arg)
            if candidate and candidate["owner_id"] == ctx.author.id:
                card = candidate
                card_codes.add(candidate["card_code"].casefold())
                card_codes.add(arg.casefold())
        if card is None:
            await ctx.send(
                "Use `p!tag create <name>`, `p!tag view [name]`, "
                "`p!tag delete <name>`, `p!tag remove <cardcode> <tag>`, "
                "or `p!tag <cardcode> <tag>`."
            )
            return
        tag = " ".join(
            arg for arg in combined
            if arg.casefold() not in card_codes
        ).strip()
        try:
            updated = store.set_card_tag(ctx.author.id, card_code, tag)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            await ctx.send(
                f"🏷️ Added **{card_label(updated)}** (`{updated['card_code']}`) "
                f"to **{discord.utils.escape_markdown(updated['tag'])}**."
            )

    @tag_card.command(name="create")
    async def tag_create(ctx: commands.Context, *, name: str) -> None:
        try:
            tag = store.create_tag(ctx.author.id, name)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            await ctx.send(
                f"🏷️ Created tag **{discord.utils.escape_markdown(tag['name'])}**."
            )

    @tag_card.command(name="add")
    async def tag_add(ctx: commands.Context, *args: str) -> None:
        if len(args) < 2:
            await ctx.send(
                "Use `p!tag add <cardcode> <tag>` or "
                "`p!tag add <tag> <cardcode> [cardcode ...]`."
            )
            return
        cards = []
        card_codes = set()
        for arg in args:
            candidate = store.card_detail(arg)
            if candidate and candidate["owner_id"] == ctx.author.id:
                cards.append(candidate)
                card_codes.add(candidate["card_code"].casefold())
        if not cards:
            await ctx.send("Card not found in your Pokédex.")
            return
        name = " ".join(
            arg for arg in args
            if arg.casefold() not in card_codes
        ).strip()
        if not name:
            await ctx.send("Provide a tag name.")
            return
        try:
            updated = [
                store.set_card_tag(ctx.author.id, card["card_code"], name)
                for card in cards
            ]
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            escaped_name = discord.utils.escape_markdown(name)
            if len(updated) == 1:
                await ctx.send(
                    f"🏷️ Added **{card_label(updated[0])}** "
                    f"(`{updated[0]['card_code']}`) to **{escaped_name}**."
                )
            else:
                await ctx.send(
                    f"🏷️ Added **{len(updated)} cards** to "
                    f"**{escaped_name}**."
                )

    @tag_card.command(name="delete", aliases=["removeall", "clear"])
    async def tag_delete(ctx: commands.Context, *, name: str) -> None:
        try:
            tag = store.delete_tag(ctx.author.id, name)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            await ctx.send(
                f"🗑️ Deleted tag **{discord.utils.escape_markdown(tag['name'])}** "
                "and removed all cards from it."
            )

    @tag_card.command(name="remove", aliases=["untag"])
    async def tag_remove(ctx: commands.Context, *args: str) -> None:
        if len(args) < 2:
            await ctx.send("Use `p!tag remove <cardcode> <tag>`.")
            return
        cards = []
        card_codes = set()
        for arg in args:
            candidate = store.card_detail(arg)
            if candidate and candidate["owner_id"] == ctx.author.id:
                cards.append(candidate)
                card_codes.add(candidate["card_code"].casefold())
        if not cards:
            await ctx.send("Card not found in your Pokédex.")
            return
        name = " ".join(
            arg for arg in args
            if arg.casefold() not in card_codes
        ).strip()
        if not name:
            await ctx.send("Provide a tag name.")
            return
        try:
            updated = [
                store.remove_card_tag(ctx.author.id, card["card_code"], name)
                for card in cards
            ]
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            escaped_name = discord.utils.escape_markdown(name)
            if len(updated) == 1:
                await ctx.send(
                    f"Removed **{card_label(updated[0])}** "
                    f"(`{updated[0]['card_code']}`) from **{escaped_name}**."
                )
            else:
                await ctx.send(
                    f"Removed **{len(updated)} cards** from "
                    f"**{escaped_name}**."
                )

    @tag_card.command(name="view", aliases=["show", "list"])
    async def tag_view(ctx: commands.Context, *, name: str = "") -> None:
        name = name.strip()
        if not name:
            tags = store.list_tags(ctx.author.id)
            if not tags:
                await ctx.send("You don't have any tags yet. Use `p!tag create <name>`.")
                return
            lines = [
                f"🏷️ **{discord.utils.escape_markdown(tag['name'])}** — "
                f"{tag['card_count']} card(s)"
                for tag in tags
            ]
            await ctx.send(embed=discord.Embed(
                title="Your Tags",
                description="\n".join(lines),
                color=discord.Color.gold(),
            ))
            return
        try:
            cards = store.tag_cards(ctx.author.id, name)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
            return
        if not cards:
            await ctx.send(f"Tag **{discord.utils.escape_markdown(name)}** has no cards.")
            return
        description = "\n".join(
            f"`{card['card_code']}` · **{discord.utils.escape_markdown(card_label(card))}**"
            for card in cards
        )
        await ctx.send(embed=discord.Embed(
            title=f"Tag · {name}",
            description=description,
            color=discord.Color.gold(),
        ))

    @bot.command(name="nickname", aliases=["nn", "nick"])
    async def nickname_card(ctx: commands.Context, *args: str) -> None:
        if not args:
            await ctx.send(
                "Use `p!nickname <cardcode> <name>`, "
                "`p!nickname <name> <cardcode>`, or `p!nickname <cardcode>` to reset."
            )
            return

        card = None
        card_code = None
        for arg in args:
            candidate = store.card_detail(arg)
            if candidate and candidate["owner_id"] == ctx.author.id:
                card = candidate
                card_code = candidate["card_code"]
                break
        if card is None:
            await ctx.send("Card not found in your Pokédex.")
            return
        nickname = " ".join(arg for arg in args if arg != card_code).strip() or None
        try:
            updated = store.set_card_nickname(ctx.author.id, card_code, nickname)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
        else:
            if updated["nickname"]:
                await ctx.send(
                    f"✏️ Nicknamed **{card_label(updated)}** "
                    f"to **{discord.utils.escape_markdown(updated['nickname'])}**."
                )
            else:
                await ctx.send(
                    f"✏️ Reset the nickname for **{card_label(updated)}** "
                    f"(`{updated['card_code']}`)."
                )

    @bot.group(name="wishlist", aliases=["wl"], invoke_without_command=True)
    async def wishlist(ctx: commands.Context) -> None:
        cards = store.wishlist_cards(ctx.author.id)
        counts = store.wishlist_counts()
        description = "\n".join(
            f"♡{counts.get(str(card['id']), 0)} · "
            f"{discord.utils.escape_markdown(card_label(card))}"
            for card in cards
        ) or "Your wishlist is empty. Use `p!wishlist add <card name>`."
        embed = discord.Embed(title="Your wishlist", description=description, color=discord.Color.gold())
        embed.set_footer(text=f"{len(cards)}/15 cards")
        await ctx.send(embed=embed)

    @wishlist.command(name="add")
    async def wishlist_add(ctx: commands.Context, *, card_name: str) -> None:
        query = card_name.strip()
        if not query:
            await ctx.send("Provide a card name: `p!wishlist add <card name>`.")
            return
        counts = store.wishlist_counts()
        cards = search_wishlist_cards(catalog, query, counts)
        if not cards:
            await ctx.send("No cards found with that name.")
            return
        view = WishlistSearchView(ctx.author.id, store, cards, counts)
        await ctx.send(embed=view.embed(), view=view)

    @wishlist.command(name="remove")
    async def wishlist_remove(ctx: commands.Context, *, card_name: str) -> None:
        query = card_name.strip().casefold()
        cards = [
            card for card in store.wishlist_cards(ctx.author.id)
            if card["name"].casefold() == query
        ]
        if not cards:
            await ctx.send("No card with that name is on your wishlist.")
        elif len(cards) == 1:
            removed = store.remove_wishlist_card(ctx.author.id, str(cards[0]["id"]))
            await ctx.send(
                f"Removed **{discord.utils.escape_markdown(card_label(cards[0]))}** from your wishlist."
                if removed else "That card is no longer on your wishlist."
            )
        else:
            counts = store.wishlist_counts()
            cards = search_wishlist_cards(cards, card_name.strip(), counts)
            view = WishlistSearchView(ctx.author.id, store, cards, counts, remove=True)
            await ctx.send(embed=view.embed(), view=view)

    @wishlist.command(name="set")
    async def wishlist_set(ctx: commands.Context) -> None:
        enabled = store.toggle_wishlist_notifications(ctx.author.id)
        await ctx.send(f"Wishlist drop notifications are now {'on' if enabled else 'off'}.")

    @bot.group(name="set", invoke_without_command=True)
    async def set_settings(ctx: commands.Context) -> None:
        await ctx.send("Use `p!set drop channel #channel` to configure activity drops.")

    @set_settings.group(name="drop", invoke_without_command=True)
    async def set_drop(ctx: commands.Context) -> None:
        await ctx.send("Use `p!set drop channel #channel` to configure activity drops.")

    @set_drop.command(name="channel")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def set_drop_channel(ctx: commands.Context, channel: discord.TextChannel) -> None:
        permissions = channel.permissions_for(ctx.guild.me)
        if not (permissions.view_channel and permissions.send_messages and permissions.attach_files):
            await ctx.send("I need permission to view, send messages, and attach files in that channel.")
            return
        if ctx.guild.id == MULTI_DROP_CHANNEL_GUILD_ID:
            store.add_drop_channel(ctx.guild.id, channel.id)
            await ctx.send(f"Added {channel.mention} as a drop channel.")
        else:
            store.set_activity_drop_channel(ctx.guild.id, channel.id)
            await ctx.send(f"All drops will appear in {channel.mention}.")

    @set_drop_channel.error
    async def set_drop_channel_error(ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need the Manage Server permission to configure activity drops.")
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.send("Activity drops can only be configured in a server.")
        elif isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
            await ctx.send("Use `p!set drop channel #channel` with a server text channel.")
        else:
            raise error

    @bot.command(name="drop", aliases=["d"])
    async def drop(ctx: commands.Context, *, set_name: str | None = None) -> None:
        ping_setting = re.fullmatch(
            r"\s*ping\s+set\s+(.+?)\s*", set_name or "", re.IGNORECASE
        )
        if ping_setting:
            if not ctx.guild:
                await ctx.send("This setting can only be configured in a server.")
                return
            if not ctx.author.guild_permissions.manage_guild:
                await ctx.send("You need the Manage Server permission to set the activity-drop ping role.")
                return
            try:
                role = await commands.RoleConverter().convert(
                    ctx, ping_setting.group(1)
                )
            except commands.BadArgument:
                await ctx.send("Use `p!drop ping set @role`.")
                return
            permissions = ctx.guild.me.guild_permissions
            if not role.mentionable and not permissions.mention_everyone:
                await ctx.send(
                    "I can't ping that role. Make it mentionable or grant me "
                    "the Mention @everyone permission."
                )
                return
            if not store.set_activity_drop_role(ctx.guild.id, role.id):
                await ctx.send(
                    "Set an activity-drop channel first with "
                    "`p!set drop channel #channel`."
                )
                return
            await ctx.send(f"Activity drops will now ping {role.mention}.")
            return

        if not ctx.guild:
            await ctx.send("Use `p!drop` in a server's configured drop channel.")
            return
        drop_channel_id = store.activity_drop_channel(ctx.guild.id)
        if drop_channel_id is None:
            await ctx.send(
                "Set a drop channel first with "
                "`p!set drop channel #channel`."
            )
            return
        if not store.is_drop_channel(ctx.guild.id, ctx.channel.id):
            if ctx.guild.id == MULTI_DROP_CHANNEL_GUILD_ID:
                channels = ", ".join(
                    f"<#{channel_id}>"
                    for channel_id in store.drop_channels(ctx.guild.id)
                )
                await ctx.send(f"Use `p!drop` in one of these channels: {channels}")
            else:
                await ctx.send(f"Use `p!drop` in <#{drop_channel_id}>.")
            return

        if not store.consume_booster_drop(ctx.author.id):
            retry_after = store.acquire_cooldown(ctx.author.id, "drop", 20 * 60)
            if retry_after:
                minutes, seconds = divmod(math.ceil(retry_after), 60)
                await ctx.send(f"You can drop cards again in {minutes}m {seconds}s.")
                return
        counts = store.wishlist_counts()
        guarantee_good_card = ctx.author.id in GUARANTEED_GOOD_CARD_USER_IDS
        good_card_weight_scale = (
            LOW_LUCK_GOOD_CARD_SCALE
            if ctx.guild is not None
            and ctx.guild.id == LOW_LUCK_GUILD_ID
            else 1.0
        )
        if set_name:
            try:
                card_set = select_drop_set(sets, set_name)
            except ValueError:
                await ctx.send("Unknown set. Use `p!sets` to see available sets.")
                return
            draw_kwargs = {
                "wishlist_counts": counts,
                "good_card_weight_scale": good_card_weight_scale,
            } if counts else {
                "good_card_weight_scale": good_card_weight_scale,
            }
            if guarantee_good_card:
                draw_kwargs["guarantee_good_card"] = True
            cards = draw_drop(card_set["cards"], **draw_kwargs)
        else:
            draw_kwargs = {"wishlist_counts": counts} if counts else {}
            if guarantee_good_card:
                draw_kwargs["guarantee_good_card"] = True
            cards = draw_mixed_drop(sets, **draw_kwargs)
        cards = [{**card, "set_name": card["set_name"]} for card in cards]
        await publish_drop(
            ctx.channel.id, ctx.send, cards, ctx.author.id,
            f"{ctx.author.mention} dropped these cards!", [ctx.author.id],
        )

    @bot.command(name="inv", aliases=["inventory"])
    async def inventory(ctx: commands.Context) -> None:
        """View your Pokédollar and item inventory."""
        items = store.get_user_items(ctx.author.id)
        embed = discord.Embed(
            title="Your Inventory",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Pokédollars", value=f"💰 {items['pokedollars']} PD", inline=False)
        embed.add_field(name="Sleeves", value=f"🛡️ {items['sleeves']}", inline=False)
        embed.add_field(
            name="Golden Bottle Caps",
            value=f"🟡 {items['golden_bottle_caps']}",
            inline=False,
        )
        await ctx.send(embed=embed)

    @bot.command(name="a", hidden=True)
    async def add_owner_pd(ctx: commands.Context, amount: int) -> None:
        """Add Pokédollars to the bot owner's inventory."""
        if ctx.author.id != 729509574486523907:
            await ctx.send("You don't have permission to use this command.")
            return
        if amount < 1:
            await ctx.send("The PD amount must be at least 1.")
            return

        balance = store.get_user_items(ctx.author.id)["pokedollars"] + amount
        store.set_user_items(ctx.author.id, pokedollars=balance)
        await ctx.send(
            f"Added **{amount:,} PD**. Your balance is now **{balance:,} PD**."
        )

    @bot.group(name="cd", invoke_without_command=True)
    async def cooldowns(ctx: commands.Context) -> None:
        """View your cooldowns for drop, grab, and daily commands."""
        cooldowns = store.get_user_cooldowns(ctx.author.id)
        
        def format_cooldown(seconds: float) -> str:
            if seconds <= 0:
                return "✅ Ready"
            minutes, secs = divmod(int(seconds), 60)
            hours, mins = divmod(minutes, 60)
            if hours > 0:
                return f"⏱️ {hours}h {mins}m {secs}s"
            elif mins > 0:
                return f"⏱️ {mins}m {secs}s"
            else:
                return f"⏱️ {secs}s"
        
        embed = discord.Embed(
            title="Your Cooldowns",
            description="Time remaining for your actions:",
            color=discord.Color.blue(),
        )
        
        # Drop cooldown (20 minutes)
        drop_cd = cooldowns.get("drop", 0)
        embed.add_field(name="🃏 Drop", value=format_cooldown(drop_cd), inline=True)
        
        # Grab/Claim cooldown (10 minutes by default)
        claim_cd = cooldowns.get("claim", 0)
        embed.add_field(name="🎁 Grab", value=format_cooldown(claim_cd), inline=True)
        
        # Daily cooldown (24 hours for daily rewards)
        daily_cd = cooldowns.get("daily", 0)
        embed.add_field(name="📅 Daily", value=format_cooldown(daily_cd), inline=True)
        booster_bonus = store.booster_bonus(ctx.author.id)
        if booster_bonus["drop_uses"] or booster_bonus["grab_uses"]:
            embed.add_field(
                name="📦 Booster Bonuses",
                value=(
                    f"🃏 {booster_bonus['drop_uses']} drop(s)\n"
                    f"🎁 {booster_bonus['grab_uses']} grab(s)"
                ),
                inline=False,
            )
        
        await ctx.send(embed=embed)

    @cooldowns.command(name="drop")
    async def cd_drop(ctx: commands.Context) -> None:
        """Check your drop cooldown."""
        cooldowns = store.get_user_cooldowns(ctx.author.id)
        drop_cd = cooldowns.get("drop", 0)
        bonus = store.booster_bonus(ctx.author.id)
        if bonus["drop_uses"]:
            await ctx.send(
                f"📦 You have **{bonus['drop_uses']}** booster drop use(s). "
                "Use `p!drop` to spend one."
            )
            return
        
        if drop_cd <= 0:
            await ctx.send("✅ You can drop cards now! Use `p!drop` to start.")
        else:
            minutes, seconds = divmod(int(drop_cd), 60)
            await ctx.send(f"⏱️ You can drop cards again in **{minutes}m {seconds}s**.")

    @cooldowns.command(name="grab")
    async def cd_grab(ctx: commands.Context) -> None:
        """Check your grab/claim cooldown."""
        cooldowns = store.get_user_cooldowns(ctx.author.id)
        claim_cd = cooldowns.get("claim", 0)
        bonus = store.booster_bonus(ctx.author.id)
        if bonus["grab_uses"]:
            await ctx.send(
                f"📦 You have **{bonus['grab_uses']}** booster grab use(s). "
                "You can grab a card without waiting for the normal cooldown."
            )
            return
        
        if claim_cd <= 0:
            await ctx.send("✅ You can grab a card now!")
        else:
            minutes, seconds = divmod(int(claim_cd), 60)
            await ctx.send(f"⏱️ You can grab a card again in **{minutes}m {seconds}s**.")

    @cooldowns.command(name="daily")
    async def cd_daily(ctx: commands.Context) -> None:
        """Check your daily cooldown."""
        cooldowns = store.get_user_cooldowns(ctx.author.id)
        daily_cd = cooldowns.get("daily", 0)
        
        if daily_cd <= 0:
            await ctx.send("✅ You can claim your daily reward now! Use `p!daily` to claim.")
        else:
            hours, remainder = divmod(int(daily_cd), 3600)
            minutes, seconds = divmod(remainder, 60)
            if hours > 0:
                await ctx.send(f"⏱️ Your daily reward will be available in **{hours}h {minutes}m {seconds}s**.")
            else:
                await ctx.send(f"⏱️ Your daily reward will be available in **{minutes}m {seconds}s**.")

    @bot.command(name="release", aliases=["r"])
    async def release_card(ctx: commands.Context, card_code: str) -> None:
        """Release one card, or all cards, in exchange for Pokédollars."""
        release_all = card_code.casefold() == "all"
        selected_card_code = None if release_all else card_code
        result = store.release_cards(
            ctx.author.id, selected_card_code, preview=True
        )
        if result.get("not_owned"):
            await ctx.send("Card not found in your Pokédex.")
            return
        if not result["cards"]:
            await ctx.send("You don't have any cards to release.")
            return

        count = len(result["cards"])
        label = (
            f"**all {count} cards**"
            if release_all
            else f"**{result['cards'][0]['name']}** (`{result['cards'][0]['card_code']}`)"
        )
        embed = discord.Embed(
            title="Confirm Release",
            description=(
                f"Release {label} for 💰 **{result['pokedollars']} PD**?\n"
                "This cannot be undone."
            ),
            color=discord.Color.orange(),
        )
        await ctx.send(
            embed=embed,
            view=ReleaseConfirmView(
                ctx.author.id, store, selected_card_code
            ),
        )

    @bot.command(name="daily")
    async def daily(ctx: commands.Context) -> None:
        """Claim your daily Pokédollars based on your streak."""
        now = time.time()
        current_time = int(now)
        items = store.get_user_items(ctx.author.id)
        last_daily = items["last_daily"]
        retry_after = store.acquire_cooldown(
            ctx.author.id, "daily", 86400, now=now,
            previous_available_at=last_daily + 86400 if last_daily > 0 else 0,
        )
        if retry_after:
            hours, remainder = divmod(math.ceil(retry_after), 3600)
            minutes = remainder // 60
            await ctx.send(f"You can claim your daily reward again in {hours}h {minutes}m.")
            return
        streak = items["daily_streak"]
        
        # Check if streak is still active (within 48 hours)
        if last_daily > 0 and current_time - last_daily > 86400 * 2:
            streak = 0
        
        # Increment streak
        streak = min(streak + 1, 7)
        
        # Determine reward range based on streak
        daily_ranges = {
            1: (100, 250),
            2: (250, 500),
            3: (500, 750),
            4: (500, 750),
            5: (0, 750),
            6: (0, 750),
            7: (0, 1000),
        }
        
        min_reward, max_reward = daily_ranges.get(streak, (0, 0))
        reward = random.randint(min_reward, max_reward)
        bonus_sleeves = 1 if streak <= 3 else 0
        new_pd = items["pokedollars"] + reward
        new_sleeves = items["sleeves"] + bonus_sleeves
        
        # Update items
        store.set_user_items(
            ctx.author.id, pokedollars=new_pd, sleeves=new_sleeves,
            last_daily=current_time, daily_streak=streak,
        )
        
        # Display message with PD icon
        if streak == 1:
            range_display = "100/250 PD"
        elif streak == 2:
            range_display = "250/500 PD"
        elif streak == 3:
            range_display = "500/750 PD"
        elif streak == 4:
            range_display = "500/750 PD"
        elif streak == 5:
            range_display = "0/750 PD"
        elif streak == 6:
            range_display = "0/750 PD"
        elif streak >= 7:
            range_display = "0/1000 PD"
        
        embed = discord.Embed(
            title="Daily Reward",
            description=f"💰 Day {streak} Reward\n{range_display}",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Earned", value=f"💰 +{reward} PD", inline=False)
        if bonus_sleeves:
            embed.add_field(name="Starter Bonus", value="🛡️ +1 sleeve", inline=False)
        embed.add_field(name="Total PD", value=f"💰 {new_pd}", inline=False)
        embed.set_footer(text=f"Streak: {streak}/7 days")
        await ctx.send(embed=embed)

    @bot.command(name="shop")
    async def shop(ctx: commands.Context) -> None:
        """View the normal shop."""
        embed = discord.Embed(
            title="Shop",
            description="Purchase items to enhance your cards.",
            color=discord.Color.blue(),
        )
        embed.add_field(name="🛡️ Sleeves", value="500 PD per sleeve", inline=False)
        embed.add_field(
            name="How to buy",
            value="Use `p!buy sleeves <amount>`.",
            inline=False,
        )
        await ctx.send(embed=embed)

    @bot.command(name="dailyshop", aliases=["dshop"])
    async def dailyshop(ctx: commands.Context) -> None:
        """View the personalized daily card shop."""
        offers = store.get_daily_shop(ctx.author.id, catalog)
        embed = discord.Embed(
            title="Daily Shop",
            description="A personalized card shop refreshed each day.",
            color=discord.Color.gold(),
        )
        if offers:
            lines = [
                f"{index}. **{offer['name']}** · {offer['rarity'].replace('_', ' ').title()} · "
                f"{offer['price']} PD"
                for index, offer in enumerate(offers, 1)
            ]
            embed.add_field(
                name="Today's Cards",
                value="\n".join(lines),
                inline=False,
            )
        embed.add_field(
            name="How to buy",
            value="Use `p!buy <number>`.",
            inline=False,
        )
        if len(store.wishlist_cards(ctx.author.id)) >= 5:
            embed.set_footer(text="Your wishlist is active: each shop slot has a 0.25% wishlist chance.")
        await ctx.send(embed=embed)

    @bot.command(name="buy")
    async def buy(ctx: commands.Context, item: str, amount: int = 1) -> None:
        """Buy items from the shop."""
        if item.lower() not in ["sleeve", "sleeves"]:
            try:
                offer_number = int(item)
            except ValueError:
                await ctx.send(
                    "Invalid purchase. Use `p!buy sleeves <amount>` "
                    "or `p!buy <card number>`."
                )
                return
            try:
                purchased = store.buy_daily_shop_card(
                    ctx.author.id, offer_number, catalog,
                )
            except InsufficientItemsError as error:
                await ctx.send(f"❌ {error}")
            except ValueError as error:
                await ctx.send(f"❌ {error}")
            else:
                await ctx.send(
                    f"🛒 Purchased **{card_label(purchased)}** "
                    f"(`{purchased['card_code']}`) for **{purchased['price']} PD**.\n"
                    f"New balance: **{purchased['balance']} PD**."
                )
            return
        
        if amount < 1:
            await ctx.send("You must buy at least 1 item.")
            return
        
        cost = 500 * amount
        items = store.get_user_items(ctx.author.id)
        
        if items["pokedollars"] < cost:
            await ctx.send(
                f"You don't have enough Pokédollars. "
                f"You need {cost} PD but only have {items['pokedollars']} PD."
            )
            return
        
        new_pd = items["pokedollars"] - cost
        new_sleeves = items["sleeves"] + amount
        store.set_user_items(ctx.author.id, pokedollars=new_pd, sleeves=new_sleeves)
        
        embed = discord.Embed(
            title="Purchase Successful",
            color=discord.Color.green(),
        )
        embed.add_field(name="Item", value=f"🛡️ Sleeve{'s' if amount != 1 else ''}", inline=False)
        embed.add_field(name="Amount", value=str(amount), inline=False)
        embed.add_field(name="Cost", value=f"💰 {cost} PD", inline=False)
        embed.add_field(name="New Balance", value=f"💰 {new_pd} PD", inline=False)
        await ctx.send(embed=embed)

    @bot.command(name="grade")
    async def grade_card_command(ctx: commands.Context) -> None:
        """Start the interactive card grading service."""
        await begin_grade_session(ctx)

    @bot.command(name="add")
    async def add_item(
        ctx: commands.Context, item_type: str, *arguments: str
    ) -> None:
        """Add an item to a card."""
        if not arguments and (
            ctx.author.id, ctx.channel.id
        ) in grade_sessions:
            await submit_grade_card(ctx, item_type)
            return

        if item_type.lower() == "market":
            if len(arguments) < 2:
                await ctx.send(
                    "Use `p!add market <cardcode> <price>`, for example "
                    "`p!add market ABC123 500pd` or "
                    "`p!add market ABC123 2gbc`."
                )
                return
            try:
                currency, price = parse_market_price(list(arguments[1:]))
                listing = store.add_market_listing(
                    ctx.author.id, arguments[0], currency, price
                )
            except (ValueError, MarketListingNotFoundError) as error:
                await ctx.send(str(error))
                return
            await ctx.send(
                f"Listed **{listing['name']}** (`{listing['card_code']}`) "
                f"on the market for {market_price(listing)}."
            )
            return

        if item_type.lower() not in ["sleeve", "sleeves"] or len(arguments) != 1:
            await ctx.send(
                "Use `p!add sleeve <cardcode>` or "
                "`p!add market <cardcode> <price>`."
            )
            return
        card_code = arguments[0]
        # Check if card exists and belongs to user
        detail = store.card_detail(card_code)
        if not detail:
            await ctx.send("Card not found.")
            return
        
        if detail["owner_id"] != ctx.author.id:
            await ctx.send("That's not your card!")
            return
        
        if detail["has_sleeve"]:
            await ctx.send("That card already has a sleeve.")
            return
        
        items = store.get_user_items(ctx.author.id)
        if items["sleeves"] < 1:
            await ctx.send("You don't have any sleeves. Use `p!buy sleeves 1` to get one.")
            return
        
        # Apply sleeve
        store.add_sleeve(card_code, now=int(time.time()))
        new_sleeves = items["sleeves"] - 1
        store.set_user_items(ctx.author.id, sleeves=new_sleeves)
        
        embed = discord.Embed(
            title="Sleeve Applied",
            description=f"Your **{detail['name']}** now has a slay sleeve! ✨",
            color=discord.Color.purple(),
        )
        preserved_freshness = detail["freshness_stars"]
        stars_filled = "⭐" * preserved_freshness
        stars_empty = "☆" * (5 - preserved_freshness)
        embed.add_field(name="Freshness", value=f"{stars_filled}{stars_empty} (Frozen)", inline=False)
        embed.add_field(name="Sleeves Remaining", value=str(new_sleeves), inline=False)
        await ctx.send(embed=embed)

    @bot.group(name="market", invoke_without_command=True)
    async def market(ctx: commands.Context, page: int = 1) -> None:
        try:
            total, listings = store.market_page(page)
        except ValueError as error:
            await ctx.send(str(error))
            return
        total_pages = max(1, math.ceil(total / 20))
        if page > total_pages:
            await ctx.send(
                f"That market page is empty. The market has {total_pages} page(s)."
            )
            return
        description = "\n".join(
            f"**{card['name']}** · {card['set_name']} · "
            f"`{card['card_code']}` · {market_price(card)}"
            for card in listings
        ) or "The market is empty."
        embed = discord.Embed(
            title=f"Card Market · Page {page}/{total_pages}",
            description=description,
            color=discord.Color.gold(),
        )
        embed.set_footer(text=f"{total} listing(s) · 10 cards per page")
        await ctx.send(embed=embed)

    @market.command(name="buy")
    async def market_buy(ctx: commands.Context, card_code: str) -> None:
        listing = store.market_listing(card_code)
        if listing is None:
            await ctx.send("That card is not on the market.")
            return
        if listing["seller_id"] == ctx.author.id:
            await ctx.send("You can't buy your own market listing.")
            return
        balance_key = (
            "pokedollars" if listing["currency"] == "pd"
            else "golden_bottle_caps"
        )
        balance = store.get_user_items(ctx.author.id)[balance_key]
        if balance < listing["price"]:
            label = "PD" if listing["currency"] == "pd" else "Golden Bottle Caps"
            await ctx.send(
                f"You need {listing['price']} {label}, but only have {balance}."
            )
            return
        embed = market_listing_embed(listing)
        embed.title = "Confirm Market Purchase"
        embed.description = (
            f"Buy this card for {market_price(listing)}?\n"
            "The purchase cannot be undone."
        )
        await ctx.send(
            embed=embed,
            view=MarketBuyConfirmView(ctx.author.id, store, listing),
        )

    async def build_trade_status_embed(trade: dict, bot: commands.Bot) -> discord.Embed:
        """Build a detailed trade status embed showing all items for both players."""
        initiator = await bot.fetch_user(trade["initiator_id"])
        responder = await bot.fetch_user(trade["responder_id"])
        
        embed = discord.Embed(
            title="Trade Status",
            color=discord.Color.blue(),
        )
        
        # Initiator's items - with detailed breakdown
        initiator_cards = json.loads(trade["initiator_cards_json"])
        initiator_description = []
        
        if initiator_cards:
            initiator_description.append(f"**Cards ({len(initiator_cards)}):**")
            for card_code in initiator_cards:
                initiator_description.append(f"  • {card_code}")
        
        if trade["initiator_pokedollars"]:
            initiator_description.append(f"**PD:** {trade['initiator_pokedollars']}")
        
        if trade["initiator_sleeves"]:
            initiator_description.append(f"**Sleeves:** {trade['initiator_sleeves']}")
        
        if initiator_description:
            embed.add_field(
                name=f"🔵 {initiator.name} (Initiator) offers",
                value="\n".join(initiator_description),
                inline=False
            )
        else:
            embed.add_field(name=f"🔵 {initiator.name} (Initiator) offers", value="*(nothing yet)*", inline=False)
        
        # Responder's items - with detailed breakdown
        responder_cards = json.loads(trade["responder_cards_json"])
        responder_description = []
        
        if responder_cards:
            responder_description.append(f"**Cards ({len(responder_cards)}):**")
            for card_code in responder_cards:
                responder_description.append(f"  • {card_code}")
        
        if trade["responder_pokedollars"]:
            responder_description.append(f"**PD:** {trade['responder_pokedollars']}")
        
        if trade["responder_sleeves"]:
            responder_description.append(f"**Sleeves:** {trade['responder_sleeves']}")
        
        if responder_description:
            embed.add_field(
                name=f"🔴 {responder.name} (Responder) offers",
                value="\n".join(responder_description),
                inline=False
            )
        else:
            embed.add_field(name=f"🔴 {responder.name} (Responder) offers", value="*(nothing yet)*", inline=False)
        
        status_text = "✅ Accepted" if trade["responder_accepted"] else "⏳ Waiting for acceptance"
        embed.add_field(name="Status", value=status_text, inline=False)
        embed.set_footer(text=f"Use p!ta to add items, p!t c to confirm, p!t x to cancel")
        
        return embed

    def restore_active_trades(user_id: int) -> None:
        if not hasattr(bot, "active_trades"):
            bot.active_trades = {}
        for trade in store.get_active_trades(user_id):
            trade_id = trade["trade_id"]
            bot.active_trades[trade_id] = {
                **bot.active_trades.get(trade_id, {}),
                "initiator_id": trade["initiator_id"],
                "responder_id": trade["responder_id"],
            }

    @bot.command(name="t", aliases=["trade"])
    async def trade(ctx: commands.Context, *args) -> None:
        """Initiate/manage trades. p!t <user> to start, p!t to view, p!t x to cancel, p!t c to confirm."""
        restore_active_trades(ctx.author.id)
        
        # Parse arguments
        if len(args) == 0:
            # Case: p!t - view current trade
            action = "view"
        elif len(args) == 1 and args[0].lower() == "x":
            # Case: p!t x - cancel trade
            action = "cancel"
        elif len(args) == 1 and args[0].lower() == "c":
            # Case: p!t c - confirm trade
            action = "confirm"
        elif len(args) >= 1:
            # Case: p!t <user> - try to initiate trade
            action = "initiate"
            try:
                target_user = await commands.UserConverter().convert(ctx, args[0])
            except commands.BadArgument:
                await ctx.send("Invalid user. Use `p!t <@user>` to start a trade, `p!t` to view, `p!t c` to confirm, or `p!t x` to cancel.")
                return
        else:
            await ctx.send("Invalid usage.")
            return
        
        # Case 1: p!t x - cancel trade
        if action == "cancel":
            user_trade = None
            trade_id_to_cancel = None
            for trade_id, trade_info in bot.active_trades.items():
                if ctx.author.id in (trade_info["initiator_id"], trade_info["responder_id"]):
                    try:
                        trade = store.get_trade(trade_id)
                        if trade and trade["status"] == "pending":
                            user_trade = (trade_id, trade)
                            trade_id_to_cancel = trade_id
                            break
                    except:
                        pass
            
            if not user_trade:
                await ctx.send("You don't have an active trade to cancel.")
                return
            
            trade_id, trade = user_trade
            
            try:
                store.decline_trade(trade_id, ctx.author.id)
                embed = discord.Embed(
                    title="Trade Cancelled",
                    description="The trade has been cancelled.",
                    color=discord.Color.red(),
                )
                await ctx.send(embed=embed)
                
                if trade_id_to_cancel in bot.active_trades:
                    del bot.active_trades[trade_id_to_cancel]
            except Exception as e:
                await ctx.send(f"Error cancelling trade: {str(e)}")
            return
        
        # Case 2: p!t c - confirm trade
        if action == "confirm":
            if not hasattr(bot, "active_trades"):
                await ctx.send("No active trades found.")
                return
            
            # Find trade involving this user
            user_trade = None
            for trade_id, trade_info in bot.active_trades.items():
                if ctx.author.id in (trade_info["initiator_id"], trade_info["responder_id"]):
                    try:
                        trade = store.get_trade(trade_id)
                        if trade and trade["status"] == "pending":
                            user_trade = (trade_id, trade)
                            break
                    except:
                        pass
            
            if not user_trade:
                await ctx.send("You don't have any active trades to confirm.")
                return
            
            trade_id, trade = user_trade
            
            try:
                store.confirm_trade(trade_id, ctx.author.id)
                
                # Refresh trade to check if completed
                trade = store.get_trade(trade_id)
                
                if trade["status"] == "completed":
                    initiator = await bot.fetch_user(trade["initiator_id"])
                    responder = await bot.fetch_user(trade["responder_id"])
                    
                    embed = discord.Embed(
                        title="Trade Completed!",
                        description="The trade has been successfully completed.",
                        color=discord.Color.green(),
                    )
                    
                    initiator_cards = json.loads(trade["initiator_cards_json"])
                    responder_cards = json.loads(trade["responder_cards_json"])
                    
                    if initiator_cards or trade["initiator_pokedollars"] or trade["initiator_sleeves"]:
                        items = []
                        if initiator_cards:
                            items.append(f"{len(initiator_cards)} card(s)")
                        if trade["initiator_pokedollars"]:
                            items.append(f"{trade['initiator_pokedollars']} PD")
                        if trade["initiator_sleeves"]:
                            items.append(f"{trade['initiator_sleeves']} sleeve(s)")
                        embed.add_field(name=f"{initiator.name} gave", value=", ".join(items), inline=False)
                    
                    if responder_cards or trade["responder_pokedollars"] or trade["responder_sleeves"]:
                        items = []
                        if responder_cards:
                            items.append(f"{len(responder_cards)} card(s)")
                        if trade["responder_pokedollars"]:
                            items.append(f"{trade['responder_pokedollars']} PD")
                        if trade["responder_sleeves"]:
                            items.append(f"{trade['responder_sleeves']} sleeve(s)")
                        embed.add_field(name=f"{responder.name} gave", value=", ".join(items), inline=False)
                    
                    await ctx.send(embed=embed)
                    
                    # Clean up
                    if trade_id in bot.active_trades:
                        del bot.active_trades[trade_id]
                else:
                    # Trade not completed yet, waiting for other player
                    await ctx.send("✅ You have confirmed the trade. Waiting for the other player to confirm...")
                
            except TradeNotFoundError:
                await ctx.send("Trade not found.")
            except TradeExpiredError:
                await ctx.send("This trade has expired.")
            except ValueError as e:
                await ctx.send(str(e))
            except Exception as e:
                await ctx.send(f"Error: {str(e)}")
            return
        
        # Case 3: p!t with no args - view current trade
        if action == "view":
            user_trade = None
            for trade_id, trade_info in bot.active_trades.items():
                if ctx.author.id in (trade_info["initiator_id"], trade_info["responder_id"]):
                    try:
                        trade = store.get_trade(trade_id)
                        if trade and trade["status"] == "pending":
                            user_trade = (trade_id, trade)
                            break
                    except:
                        pass
            
            if not user_trade:
                await ctx.send("You don't have an active trade. Use `p!t <@user>` to start one.")
                return
            
            trade_id, trade = user_trade
            
            # Build trade status embed using helper
            embed = await build_trade_status_embed(trade, bot)
            embed.set_footer(text=f"Trade ID: {trade_id} | Use p!ta to add items, p!t c to confirm, p!t x to cancel")
            
            message = await ctx.send(embed=embed)
            
            # Store the message ID for future updates
            if trade_id in bot.active_trades:
                bot.active_trades[trade_id]["status_message_id"] = message.id
            
            return
        
        # Case 4: p!t <user> - initiate trade
        if action == "initiate":
            user = target_user
            
            if user.id == ctx.author.id:
                await ctx.send("You can't trade with yourself!")
                return
            
            if user.bot:
                await ctx.send("You can't trade with bots!")
                return
            
            # Check if user already has an active trade
            active_trades = store.get_active_trades(ctx.author.id)
            if active_trades:
                await ctx.send(
                    f"❌ You already have an active trade. "
                    f"Use `p!t x` to cancel it first, or `p!t c` to confirm it."
                )
                return
            if store.get_active_trades(user.id):
                await ctx.send(
                    f"❌ {user.mention} already has an active trade. "
                    "They must confirm or cancel it before starting another."
                )
                return
            
            trade_id = store.create_trade(ctx.author.id, user.id)
            
            # Store trade state
            bot.active_trades[trade_id] = {
                "initiator_id": ctx.author.id,
                "responder_id": user.id,
                "channel_id": ctx.channel.id,
                "message_id": None,
            }
            
            embed = discord.Embed(
                title="Trade Request",
                description=f"{ctx.author.mention} wants to trade with {user.mention}!",
                color=discord.Color.blue(),
            )
            embed.add_field(
                name="How to trade",
                value=(
                    "1. Responder clicks Accept\n"
                    "2. Both players use `p!ta <items>` to add items (in this channel)\n"
                    "3. Both use `p!t c` to confirm\n"
                    "4. Use `p!t` to view current trade status\n"
                    "5. Use `p!t x` to cancel"
                ),
                inline=False,
            )
            embed.add_field(name="🔵 Initiator", value=ctx.author.mention, inline=True)
            embed.add_field(name="🔴 Responder", value=user.mention, inline=True)
            embed.set_footer(text=f"Trade ID: {trade_id}")
            
            view = TradeActionView(store, trade_id, user.id)
            message = await ctx.send(embed=embed, view=view)
            
            # Store message ID
            bot.active_trades[trade_id]["message_id"] = message.id

    @bot.command(name="tc", aliases=["tconf", "trade_confirm", "confirm"])
    async def trade_confirm(ctx: commands.Context) -> None:
        """Confirm an active trade. Both players must confirm for the trade to complete."""
        restore_active_trades(ctx.author.id)
        
        # Find trade involving this user
        user_trade = None
        for trade_id, trade_info in bot.active_trades.items():
            if ctx.author.id in (trade_info["initiator_id"], trade_info["responder_id"]):
                try:
                    trade = store.get_trade(trade_id)
                    if trade and trade["status"] == "pending":
                        user_trade = (trade_id, trade)
                        break
                except:
                    pass
        
        if not user_trade:
            await ctx.send("You don't have any active trades to confirm.")
            return
        
        trade_id, trade = user_trade
        
        try:
            store.confirm_trade(trade_id, ctx.author.id)
            
            # Refresh trade to check if completed
            trade = store.get_trade(trade_id)
            
            if trade["status"] == "completed":
                initiator = await bot.fetch_user(trade["initiator_id"])
                responder = await bot.fetch_user(trade["responder_id"])
                
                embed = discord.Embed(
                    title="Trade Completed!",
                    description="The trade has been successfully completed.",
                    color=discord.Color.green(),
                )
                
                initiator_cards = json.loads(trade["initiator_cards_json"])
                responder_cards = json.loads(trade["responder_cards_json"])
                
                if initiator_cards or trade["initiator_pokedollars"] or trade["initiator_sleeves"]:
                    items = []
                    if initiator_cards:
                        items.append(f"{len(initiator_cards)} card(s)")
                    if trade["initiator_pokedollars"]:
                        items.append(f"{trade['initiator_pokedollars']} PD")
                    if trade["initiator_sleeves"]:
                        items.append(f"{trade['initiator_sleeves']} sleeve(s)")
                    embed.add_field(name=f"{initiator.name} gave", value=", ".join(items), inline=False)
                
                if responder_cards or trade["responder_pokedollars"] or trade["responder_sleeves"]:
                    items = []
                    if responder_cards:
                        items.append(f"{len(responder_cards)} card(s)")
                    if trade["responder_pokedollars"]:
                        items.append(f"{trade['responder_pokedollars']} PD")
                    if trade["responder_sleeves"]:
                        items.append(f"{trade['responder_sleeves']} sleeve(s)")
                    embed.add_field(name=f"{responder.name} gave", value=", ".join(items), inline=False)
                
                await ctx.send(embed=embed)
                
                # Clean up
                if trade_id in bot.active_trades:
                    del bot.active_trades[trade_id]
            else:
                # Trade not completed yet, waiting for other player
                await ctx.send("✅ You have confirmed the trade. Waiting for the other player to confirm...")
            
        except TradeNotFoundError:
            await ctx.send("Trade not found.")
        except TradeExpiredError:
            await ctx.send("This trade has expired.")
        except ValueError as e:
            await ctx.send(str(e))
        except Exception as e:
            await ctx.send(f"Error: {str(e)}")

    @bot.command(name="ta", aliases=["trade_add", "tadd"])
    async def trade_add(ctx: commands.Context, *items) -> None:
        """Add items to your active trade. Format: p!ta 583 456 100pd 2sleeves or p!ta all"""
        restore_active_trades(ctx.author.id)
        
        # Find trade involving this user
        user_trade_id = None
        for trade_id, trade_info in bot.active_trades.items():
            if ctx.author.id in (trade_info["initiator_id"], trade_info["responder_id"]):
                try:
                    trade = store.get_trade(trade_id)
                    if trade and trade["status"] == "pending":
                        user_trade_id = trade_id
                        break
                except:
                    pass
        
        if not user_trade_id:
            await ctx.send("You don't have an active trade.")
            return
        
        trade = store.get_trade(user_trade_id)
        
        if not trade.get("responder_accepted"):
            await ctx.send(
                "❌ The trade has not been accepted yet. "
                "The requested player must click Accept first."
            )
            return
        
        # Handle "all" - add all cards from inventory
        if len(items) == 1 and items[0].lower() == "all":
            user_cards = store.get_all_user_cards(ctx.author.id)
            
            if not user_cards:
                await ctx.send("You don't have any cards in your inventory.")
                return
            
            # Extract card codes
            cards_to_add = [card["card_code"] for card in user_cards]
            
            try:
                store.add_to_trade(
                    user_trade_id,
                    ctx.author.id,
                    card_codes=cards_to_add,
                    pokedollars=0,
                    sleeves=0,
                )
                
                # Fetch updated trade and show full status
                trade = store.get_trade(user_trade_id)
                if trade:
                    embed = await build_trade_status_embed(trade, bot)
                    embed.set_footer(text=f"Trade ID: {user_trade_id} | Use p!ta to add more items, p!t c to confirm, p!t x to cancel")
                    await ctx.send(embed=embed)
                else:
                    await ctx.send("Error: Could not fetch trade status.")
            
            except TradeNotFoundError:
                await ctx.send("Trade not found.")
            except TradeExpiredError:
                await ctx.send("This trade has expired.")
            except InsufficientItemsError as e:
                await ctx.send(f"❌ {str(e)}")
            except ValueError as e:
                await ctx.send(f"❌ {str(e)}")
            except Exception as e:
                await ctx.send(f"Error: {str(e)}")
            return
        
        # Normalize items: join "5 pd" -> "5pd", "2 sleeves" -> "2sleeves"
        # NOTE: Keep card codes in their original case - card_detail() handles case-insensitive lookup
        normalized_items = []
        i = 0
        while i < len(items):
            item = items[i]
            item_lower = item.lower()
            
            # Check if next item is "pd" or "sleeves"
            if i + 1 < len(items):
                next_item = items[i + 1].lower()
                if next_item == "pd":
                    normalized_items.append(item_lower + "pd")
                    i += 2
                    continue
                elif next_item in ("sleeve", "sleeves"):
                    normalized_items.append(item_lower + "sleeves")
                    i += 2
                    continue
            
            # Keep original case for card codes
            normalized_items.append(item)
            i += 1
        
        # Parse items
        cards_to_add = []
        pd_to_add = 0
        sleeves_to_add = 0
        
        for item in normalized_items:
            item_lower = item.lower()
            if item_lower.endswith("pd"):
                try:
                    amount = int(item_lower.replace("pd", ""))
                    pd_to_add += amount
                except ValueError:
                    await ctx.send(f"Invalid PD amount: {item}")
                    return
            elif item_lower.endswith("sleeves"):
                try:
                    amount = int(item_lower.replace("sleeves", "").replace("s", ""))
                    sleeves_to_add += amount
                except ValueError:
                    await ctx.send(f"Invalid sleeve amount: {item}")
                    return
            else:
                # Keep original case for card codes
                cards_to_add.append(item)
        
        try:
            store.add_to_trade(
                user_trade_id,
                ctx.author.id,
                card_codes=cards_to_add,
                pokedollars=pd_to_add,
                sleeves=sleeves_to_add,
            )
            
            # Fetch updated trade and show full status
            trade = store.get_trade(user_trade_id)
            if trade:
                embed = await build_trade_status_embed(trade, bot)
                embed.set_footer(text=f"Trade ID: {user_trade_id} | Use p!ta to add more items, p!t c to confirm, p!t x to cancel")
                await ctx.send(embed=embed)
            else:
                await ctx.send("Error: Could not fetch trade status.")
        
        except TradeNotFoundError:
            await ctx.send("Trade not found.")
        except TradeExpiredError:
            await ctx.send("This trade has expired.")
        except InsufficientItemsError as e:
            await ctx.send(f"❌ {str(e)}")
        except ValueError as e:
            await ctx.send(f"❌ {str(e)}")
        except Exception as e:
            await ctx.send(f"Error: {str(e)}")

    @bot.command(name="tcodes", aliases=["trade_codes"])
    async def trade_codes(ctx: commands.Context, page: int = 1) -> None:
        """View your card codes to use in trades. Format: p!tcodes or p!tcodes 2"""
        try:
            total, cards = store.inventory_page(ctx.author.id, page)
            
            if not cards:
                await ctx.send("You don't have any cards.")
                return
            
            max_pages = (total + 24) // 25  # 25 cards per page
            if page > max_pages:
                await ctx.send(f"Page {page} doesn't exist. Max pages: {max_pages}")
                return
            
            # Create embed with card codes
            embed = discord.Embed(
                title=f"Your Card Codes (Page {page}/{max_pages})",
                description=f"Total cards: {total}",
                color=discord.Color.blue(),
            )
            
            # Group cards into chunks to avoid field limits
            card_codes = []
            for card in cards:
                card_codes.append(card["card_code"])
            
            # Split into chunks of 25
            chunk_size = 25
            for i in range(0, len(card_codes), chunk_size):
                chunk = card_codes[i:i + chunk_size]
                embed.add_field(
                    name=f"Codes ({i + 1}-{min(i + chunk_size, len(card_codes))})",
                    value="\n".join(chunk),
                    inline=False
                )
            
            embed.set_footer(text="Copy the code and use: p!ta <code>")
            await ctx.send(embed=embed)
            
        except Exception as e:
            await ctx.send(f"Error: {str(e)}")

    @bot.command(name="servers")
    async def servers(ctx: commands.Context) -> None:
        """View all servers the bot is in. Owner only."""
        OWNER_ID = 729509574486523907
        if ctx.author.id != OWNER_ID:
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        guilds = bot.guilds
        if not guilds:
            await ctx.send("The bot is not in any servers.")
            return
        
        embed = discord.Embed(
            title=f"Bot Servers ({len(guilds)})",
            description="All servers the bot is currently in",
            color=discord.Color.blurple(),
        )
        
        # Sort by server name
        sorted_guilds = sorted(guilds, key=lambda g: g.name)
        
        server_list = []
        for guild in sorted_guilds:
            member_count = guild.member_count or 0
            server_list.append(f"**{guild.name}** ({member_count} members)")
        
        # Split into chunks to avoid field limit
        chunk_size = 25
        for i in range(0, len(server_list), chunk_size):
            chunk = server_list[i:i + chunk_size]
            field_name = "Servers" if i == 0 else f"Servers (cont.)"
            embed.add_field(
                name=field_name,
                value="\n".join(chunk),
                inline=False
            )
        
        embed.set_footer(text=f"Total: {len(guilds)} servers")
        await ctx.send(embed=embed)

    return bot



def main() -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("Set the DISCORD_BOT_TOKEN environment variable before starting the bot")

    sets = load_drop_data()
    store = InventoryStore(INVENTORY_DB_PATH)
    store.initialize()
    store.reconcile_catalog_card_ids(
        card for card_set in sets for card in card_set["cards"]
    )
    create_bot(sets, store).run(token)


if __name__ == "__main__":
    main()
