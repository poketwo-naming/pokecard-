#!/usr/bin/env python3
"""
Update the card database with latest cards from Pokémon TCG API.
"""

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

POKEMON_TCG_API = "https://api.pokemontcg.io/v2"


async def fetch_sets() -> list[dict[str, Any]]:
    """Fetch all sets from Pokémon TCG API."""
    sets = []
    page_size = 100
    page = 1

    async with aiohttp.ClientSession() as session:
        while True:
            url = f"{POKEMON_TCG_API}/sets?pageSize={page_size}&q=legalities.unlimited:legal"
            logger.info(f"Fetching sets (page {page})...")

            try:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status != 200:
                        logger.error(f"Failed to fetch sets: {resp.status}")
                        break

                    data = await resp.json()
                    page_sets = data.get("data", [])
                    if not page_sets:
                        break

                    sets.extend(page_sets)
                    logger.info(f"  Got {len(page_sets)} sets (total: {len(sets)})")

                    if data.get("pageInfo", {}).get("totalCount", 0) <= len(sets):
                        break

                    page += 1
                    await asyncio.sleep(0.1)  # Rate limiting
            except asyncio.TimeoutError:
                logger.warning("Request timed out, stopping...")
                break
            except Exception as e:
                logger.error(f"Error fetching sets: {e}")
                break

    return sets


async def fetch_cards_for_set(session: aiohttp.ClientSession, set_id: str) -> list[dict[str, Any]]:
    """Fetch all cards for a specific set."""
    cards = []
    page_size = 100
    page = 1

    while True:
        url = f"{POKEMON_TCG_API}/cards?q=q:set.id:{set_id}&pageSize={page_size}"

        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    logger.warning(f"Failed to fetch cards for set {set_id}: {resp.status}")
                    break

                data = await resp.json()
                page_cards = data.get("data", [])
                if not page_cards:
                    break

                for card in page_cards:
                    cards.append(
                        {
                            "id": card.get("id"),
                            "name": card.get("name"),
                            "set_name": card.get("set", {}).get("name", "Unknown"),
                            "number": card.get("number"),
                            "rarity": card.get("rarity", "Common"),
                            "image_url": card.get("images", {}).get("large"),
                            "pull_rate": None,
                        }
                    )

                if data.get("pageInfo", {}).get("totalCount", 0) <= len(cards):
                    break

                page += 1
                await asyncio.sleep(0.05)  # Rate limiting
        except asyncio.TimeoutError:
            logger.warning(f"Request timed out fetching cards for {set_id}")
            break
        except Exception as e:
            logger.error(f"Error fetching cards for set {set_id}: {e}")
            break

    return cards


async def update_card_database() -> dict[str, Any]:
    """Update the card database with latest data from Pokémon TCG API."""
    logger.info("Starting card database update...")

    # Fetch all sets
    all_sets = await fetch_sets()
    logger.info(f"Found {len(all_sets)} sets total")

    # Fetch cards for each set
    result_sets = []
    async with aiohttp.ClientSession() as session:
        for i, card_set in enumerate(all_sets, 1):
            set_id = card_set.get("id")
            set_name = card_set.get("name")
            logger.info(f"[{i}/{len(all_sets)}] Fetching cards for {set_name}...")

            cards = await fetch_cards_for_set(session, set_id)
            if cards:
                result_sets.append(
                    {
                        "slug": set_id,
                        "name": set_name,
                        "cards": cards,
                    }
                )
                logger.info(f"  Got {len(cards)} cards")

            await asyncio.sleep(0.1)

    total_cards = sum(len(s["cards"]) for s in result_sets)
    logger.info(f"Update complete: {len(result_sets)} sets, {total_cards} total cards")

    return {
        "source": {
            "pull_rates": "https://barnocollects.com/pull-rate-calculator",
            "card_data": "https://pokemontcg.io/",
            "retrieved_at": datetime.utcnow().isoformat() + "+00:00",
            "card_count": total_cards,
            "sets_with_card_rates": 0,
        },
        "sets": result_sets,
    }


def main():
    """Main entry point."""
    output_path = Path(__file__).with_name("pokemon_cards_updated.json")

    try:
        # Run the async update
        data = asyncio.run(update_card_database())

        # Save to file
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        logger.info(f"✅ Saved to {output_path}")
        logger.info(f"Sets: {len(data['sets'])}")
        logger.info(f"Cards: {data['source']['card_count']}")
    except Exception as e:
        logger.error(f"❌ Error: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit(main())
