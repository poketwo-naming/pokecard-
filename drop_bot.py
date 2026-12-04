import asyncio
import json
import os
from pathlib import Path
from typing import Any

import discord
import requests
from discord.ext import commands

from drop_image import create_drop_image
from drop_logic import choose_rated_card, draw_drop


DATA_PATH = Path(os.environ.get("DROP_DATA_PATH", Path(__file__).with_name("drop_cards.json")))


def load_drop_data(path: Path = DATA_PATH) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as data_file:
        data = json.load(data_file)

    sets = data.get("sets")
    if not isinstance(sets, list) or not sets:
        raise ValueError(f"{path} must contain a non-empty 'sets' list")

    for card_set in sets:
        cards = card_set.get("cards")
        if not isinstance(cards, list) or len(cards) < 3:
            raise ValueError(f"Set {card_set.get('name')!r} must contain at least three cards")
        for card in cards:
            rate = card.get("pull_rate")
            if rate is not None and (not isinstance(rate, int) or rate < 1):
                raise ValueError(f"Card {card.get('name')!r} has an invalid pull rate")
            if not card.get("name"):
                raise ValueError("Every drop card needs a name")
        if sum(card.get("pull_rate") is None for card in cards) < 3:
            raise ValueError(
                f"Set {card_set.get('name')!r} needs at least three filler cards"
            )
        choose_rated_card(cards, 0)
    return sets


def create_bot(sets: list[dict[str, Any]]) -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix="p!", intents=intents)
    sets_by_name = {card_set["name"].casefold(): card_set for card_set in sets}
    default_set_name = os.environ.get("DROP_SET", sets[0]["name"])
    if default_set_name.casefold() not in sets_by_name:
        raise ValueError(f"DROP_SET does not match an available set: {default_set_name!r}")

    @bot.command(name="sets")
    async def list_sets(ctx: commands.Context) -> None:
        await ctx.send("Available sets: " + ", ".join(card_set["name"] for card_set in sets))

    @bot.command(name="drop", aliases=["d"])
    async def drop(ctx: commands.Context, *, set_name: str | None = None) -> None:
        selected_name = set_name or default_set_name
        card_set = sets_by_name.get(selected_name.casefold())
        if card_set is None:
            await ctx.send(
                f"Unknown set {selected_name!r}. Use `p!sets` to see available sets."
            )
            return

        cards = draw_drop(card_set["cards"])
        try:
            image = await asyncio.to_thread(create_drop_image, cards)
        except (requests.RequestException, OSError, ValueError) as error:
            await ctx.send(f"Couldn't load the card images for this drop: {error}")
            return

        description = "\n".join(
            f"**{card['name']}**"
            + (
                f" — 1 in {card['pull_rate']}"
                if card.get("pull_rate") is not None
                else ""
            )
            for card in cards
        )
        embed = discord.Embed(
            title=f"{card_set['name']} drop",
            description=description,
            color=discord.Color.gold(),
        )
        embed.set_image(url="attachment://drop.png")
        await ctx.send(embed=embed, file=discord.File(image, filename="drop.png"))

    return bot


def main() -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("Set the DISCORD_BOT_TOKEN environment variable before starting the bot")

    sets = load_drop_data()
    create_bot(sets).run(token)


if __name__ == "__main__":
    main()
