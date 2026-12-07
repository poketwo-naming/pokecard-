#!/usr/bin/env python3
"""
Fetch ALL cards from Pokémon TCG API and add missing ones to database.
"""

import json
import math
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import requests

CARD_API_URL = "https://api.pokemontcg.io/v2"
DATA_PATH = Path(__file__).with_name("drop_cards.json")
PAGE_SIZE = 250
MAX_REQUEST_ATTEMPTS = 8
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _request_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    """Fetch JSON from API with retries."""
    for attempt in range(MAX_REQUEST_ATTEMPTS):
        try:
            response = requests.get(url, params=params, timeout=30)
        except requests.RequestException:
            if attempt == MAX_REQUEST_ATTEMPTS - 1:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUSES:
                response.raise_for_status()
                return response.json()
            if attempt == MAX_REQUEST_ATTEMPTS - 1:
                response.raise_for_status()
        time.sleep(min(2**attempt, 15))

    raise RuntimeError("Request retries exhausted")


def fetch_all_cards() -> list[dict[str, Any]]:
    """Fetch ALL cards from the API (no filtering)."""
    cards = []
    page_size = PAGE_SIZE

    # First, get total count
    print("Fetching first page to get total count...")
    first_page = _request_json(
        f"{CARD_API_URL}/cards",
        {
            "pageSize": page_size,
            "page": 1,
            "select": "id,name,number,rarity,images,set",
        },
    )

    total_count = first_page.get("totalCount", 0)
    total_pages = math.ceil(total_count / page_size)
    print(f"Total cards available: {total_count:,}")
    print(f"Total pages: {total_pages}")

    cards = list(first_page.get("data", []))

    # Fetch remaining pages
    for page in range(2, total_pages + 1):
        print(f"Fetching page {page}/{total_pages}...", end=" ", flush=True)
        response = _request_json(
            f"{CARD_API_URL}/cards",
            {
                "pageSize": page_size,
                "page": page,
                "select": "id,name,number,rarity,images,set",
            },
        )
        page_cards = response.get("data", [])
        cards.extend(page_cards)
        print(f"({len(cards):,} total)")

        if page % 10 == 0:
            time.sleep(1)  # Rate limiting

    print(f"\n✅ Fetched {len(cards):,} total cards")
    return cards


def build_card_dict(api_cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build a dict of cards by ID."""
    card_dict = {}
    for card in api_cards:
        card_id = card.get("id")
        if not card_id:
            continue

        card_dict[card_id] = {
            "id": card_id,
            "name": card.get("name", "Unknown"),
            "set_name": card.get("set", {}).get("name", "Unknown"),
            "number": card.get("number"),
            "rarity": card.get("rarity", "Common"),
            "image_url": card.get("images", {}).get("large"),
            "pull_rate": None,
        }

    return card_dict


def expand_database():
    """Expand the card database with all available cards."""
    print("Loading current database...")
    with open(DATA_PATH, "r") as f:
        current_data = json.load(f)

    # Get all current card IDs
    current_card_ids = set()
    current_sets_by_name = {}
    for card_set in current_data["sets"]:
        current_sets_by_name[card_set["name"]] = card_set
        for card in card_set["cards"]:
            current_card_ids.add(card["id"])

    print(f"Current database has {len(current_card_ids):,} unique cards")

    # Fetch all cards
    all_api_cards = fetch_all_cards()

    # Build card dict
    new_cards_by_id = build_card_dict(all_api_cards)

    # Find missing cards
    missing_card_ids = set(new_cards_by_id.keys()) - current_card_ids
    print(f"Found {len(missing_card_ids):,} NEW cards to add!")

    # Organize cards by set
    new_cards_by_set = defaultdict(list)
    for card_id in missing_card_ids:
        card = new_cards_by_id[card_id]
        set_name = card["set_name"]
        new_cards_by_set[set_name].append(card)

    # Add cards to existing sets or create new ones
    added_to_existing = 0
    new_sets_created = 0

    for set_name, cards in new_cards_by_set.items():
        if set_name in current_sets_by_name:
            # Add to existing set
            current_sets_by_name[set_name]["cards"].extend(cards)
            added_to_existing += len(cards)
        else:
            # Create new set
            new_set = {
                "slug": "",  # Will be set from first card if available
                "name": set_name,
                "cards": cards,
            }
            current_data["sets"].append(new_set)
            new_sets_created += 1

    # Sort sets by name and deduplicate cards within sets
    current_data["sets"] = sorted(current_data["sets"], key=lambda s: s["name"].casefold())

    for card_set in current_data["sets"]:
        # Remove duplicates
        seen_ids = set()
        unique_cards = []
        for card in card_set["cards"]:
            card_id = card["id"]
            if card_id not in seen_ids:
                seen_ids.add(card_id)
                unique_cards.append(card)
        card_set["cards"] = unique_cards

    # Update metadata
    total_cards = sum(len(s["cards"]) for s in current_data["sets"])
    current_data["source"]["card_count"] = total_cards
    current_data["source"]["retrieved_at"] = time.strftime(
        "%Y-%m-%dT%H:%M:%S.000000+00:00"
    )

    print(f"\n✅ Expansion complete!")
    print(f"  - Cards added to existing sets: {added_to_existing:,}")
    print(f"  - New sets created: {new_sets_created:,}")
    print(f"  - Total sets now: {len(current_data['sets'])}")
    print(f"  - Total cards now: {total_cards:,}")

    # Save updated database
    print(f"\nSaving to {DATA_PATH}...")
    with open(DATA_PATH, "w") as f:
        json.dump(current_data, f, indent=2, ensure_ascii=False)
    print("✅ Database saved!")


if __name__ == "__main__":
    try:
        expand_database()
    except Exception as e:
        print(f"❌ Error: {e}")
        exit(1)
