#!/usr/bin/env python3
"""
Fetch Japanese exclusive cards from Pokémon TCG API and merge with existing database.
"""

import json
import logging
import requests
from pathlib import Path
from collections import defaultdict

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CARD_API_URL = "https://api.pokemontcg.io/v2"
OUTPUT_PATH = Path(__file__).with_name("drop_cards.json")

# Japanese set identifiers (these are typically JP versions of international sets)
JAPANESE_SET_PATTERNS = ["jpp", "jpb", "s4a", "s6a", "s8a", "s9", "s10", "s11", "s12"]


def fetch_all_sets():
    """Fetch all sets from Pokémon TCG API."""
    all_sets = []
    page = 1
    page_size = 100

    while True:
        url = f"{CARD_API_URL}/sets"
        params = {"pageSize": page_size, "page": page}
        
        logger.info(f"Fetching sets page {page}...")
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error(f"Error fetching sets: {e}")
            break

        page_sets = data.get("data", [])
        if not page_sets:
            break

        all_sets.extend(page_sets)
        logger.info(f"  Got {len(page_sets)} sets (total: {len(all_sets)})")

        total_count = data.get("totalCount", 0)
        if total_count <= len(all_sets):
            break

        page += 1

    return all_sets


def fetch_cards_for_set(set_id: str) -> list[dict]:
    """Fetch all cards for a specific set."""
    all_cards = []
    page = 1
    page_size = 250

    while True:
        url = f"{CARD_API_URL}/cards"
        params = {
            "q": f"set.id:{set_id}",
            "pageSize": page_size,
            "page": page,
            "select": "id,name,number,rarity,images,set",
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.warning(f"Error fetching cards for {set_id}: {e}")
            break

        page_cards = data.get("data", [])
        if not page_cards:
            break

        for card in page_cards:
            card_data = {
                "id": card.get("id"),
                "name": card.get("name"),
                "set_name": card.get("set", {}).get("name", "Unknown"),
                "number": card.get("number"),
                "rarity": card.get("rarity", "Common"),
                "image_url": card.get("images", {}).get("large"),
                "pull_rate": None,
            }
            if card_data["id"] and card_data["name"] and card_data["image_url"]:
                all_cards.append(card_data)

        total_count = data.get("totalCount", 0)
        if total_count <= len(all_cards):
            break

        page += 1

    return all_cards


def merge_databases():
    """Fetch Japanese cards and merge with existing database."""
    # Load current database
    with open(OUTPUT_PATH, "r", encoding="utf-8") as f:
        current_data = json.load(f)

    current_sets = {s["slug"]: s for s in current_data.get("sets", [])}
    logger.info(f"Loaded {len(current_sets)} existing sets")

    # Fetch all sets from API
    all_api_sets = fetch_all_sets()
    logger.info(f"Found {len(all_api_sets)} total sets in API")

    # Identify Japanese sets
    japanese_sets = []
    for api_set in all_api_sets:
        set_id = api_set.get("id", "")
        set_name = api_set.get("name", "")
        
        # Check for Japanese indicators
        is_japanese = any(
            pattern in set_id.lower() 
            for pattern in JAPANESE_SET_PATTERNS
        ) or any(
            indicator in set_name.lower()
            for indicator in ["japanese", "japan", "jp ", "(japan)"]
        )
        
        if is_japanese and set_id not in current_sets:
            japanese_sets.append(api_set)

    logger.info(f"Found {len(japanese_sets)} new Japanese sets to add")

    # Fetch cards for new Japanese sets
    new_sets = []
    for api_set in japanese_sets:
        set_id = api_set.get("id")
        set_name = api_set.get("name")
        logger.info(f"Fetching cards for: {set_name} ({set_id})...")

        cards = fetch_cards_for_set(set_id)
        if cards:
            new_sets.append({
                "slug": set_id,
                "name": set_name,
                "cards": cards,
            })
            logger.info(f"  Added {len(cards)} cards")

    # Merge with existing sets
    merged_sets = current_data.get("sets", [])
    merged_sets.extend(new_sets)

    # Sort sets alphabetically for consistency
    merged_sets.sort(key=lambda s: s["name"].lower())

    # Update source info
    total_cards = sum(len(s["cards"]) for s in merged_sets)
    updated_data = {
        "source": {
            "pull_rates": "https://barnocollects.com/pull-rate-calculator",
            "card_data": "https://pokemontcg.io/",
            "retrieved_at": current_data["source"]["retrieved_at"],
            "card_count": total_cards,
            "sets_with_card_rates": current_data["source"]["sets_with_card_rates"],
            "note": f"Added {len(new_sets)} Japanese exclusive sets",
        },
        "sets": merged_sets,
    }

    # Save updated database
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_data, f, indent=2, ensure_ascii=False)

    logger.info(f"✅ Updated database saved to {OUTPUT_PATH}")
    logger.info(f"   Total sets: {len(merged_sets)} (added {len(new_sets)})")
    logger.info(f"   Total cards: {total_cards}")

    return updated_data


if __name__ == "__main__":
    try:
        merge_databases()
    except Exception as e:
        logger.error(f"❌ Error: {e}")
        exit(1)
