#!/usr/bin/env python3
"""
Scrape missing cards from CardCodex and add them to the database.
Compares current database with CardCodex data.
"""

import json
import requests
from pathlib import Path
from typing import Set, Tuple
from urllib.parse import quote

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://cardcodex.com"
API_URL = "https://api.pokemontcg.io/v2"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def get_current_cards() -> Tuple[Set[Tuple[str, str, str]], dict]:
    """Get current cards from database as (name, set, number) tuples."""
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    current_cards = set()
    sets_map = {}
    
    for card_set in data["sets"]:
        set_name = card_set["name"]
        sets_map[set_name] = card_set
        for card in card_set["cards"]:
            # Normalize for comparison
            current_cards.add((
                card.get("name", "").lower().strip(),
                set_name.lower().strip(),
                str(card.get("number", "")).lower().strip()
            ))
    
    return current_cards, sets_map


def fetch_cardcodex_cards() -> list[dict]:
    """Fetch cards from CardCodex by scraping or API."""
    print("🔍 Fetching cards from Pokémon TCG API (official source)...")
    
    cards = []
    page = 1
    per_page = 250
    
    try:
        while True:
            url = f"{API_URL}/cards"
            params = {
                "q": "id:*",
                "pageSize": per_page,
                "page": page
            }
            
            print(f"  Fetching page {page}...", end="", flush=True)
            response = requests.get(url, params=params, headers=HEADERS, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            page_cards = data.get("data", [])
            
            if not page_cards:
                print(" ✅ Done!")
                break
            
            print(f" ✅ ({len(page_cards)} cards)")
            
            for card in page_cards:
                try:
                    card_data = {
                        "id": card.get("id", ""),
                        "name": card.get("name", ""),
                        "set_name": card.get("set", {}).get("printedTotal", ""),
                        "set_series": card.get("set", {}).get("series", ""),
                        "number": str(card.get("number", "")),
                        "rarity": card.get("rarity", "Unknown"),
                        "image_url": card.get("images", {}).get("large", ""),
                        "pull_rate": None,
                    }
                    
                    # Get actual set name
                    if "set" in card and "name" in card["set"]:
                        card_data["set_name"] = card["set"]["name"]
                    
                    cards.append(card_data)
                except Exception as e:
                    continue
            
            # Check if there are more pages
            page_info = data.get("page", {})
            if page >= page_info.get("totalPages", 1):
                break
            
            page += 1
    
    except Exception as e:
        print(f"\n❌ Error fetching from API: {e}")
        return []
    
    return cards


def add_new_cards():
    """Add new cards from CardCodex to the database."""
    print("📥 Scraping CardCodex for new cards...\n")
    
    # Get current cards
    current_cards, sets_map = get_current_cards()
    print(f"📊 Current database: {len(current_cards)} unique cards")
    
    # Fetch CardCodex cards
    cardcodex_cards = fetch_cardcodex_cards()
    print(f"📊 CardCodex API: {len(cardcodex_cards)} cards found\n")
    
    if not cardcodex_cards:
        print("❌ No cards fetched from CardCodex")
        return 0
    
    # Find new cards
    new_cards = []
    duplicates = 0
    
    for card in cardcodex_cards:
        card_key = (
            card.get("name", "").lower().strip(),
            card.get("set_name", "").lower().strip(),
            str(card.get("number", "")).lower().strip()
        )
        
        if card_key not in current_cards:
            new_cards.append(card)
        else:
            duplicates += 1
    
    print(f"✅ New cards to add: {len(new_cards)}")
    print(f"⏭️  Duplicate cards: {duplicates}\n")
    
    if not new_cards:
        print("🎉 Database is already up to date!")
        return 0
    
    # Load full data
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    # Add new cards to sets
    added_count = 0
    new_sets = []
    
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        
        # Find existing set
        set_found = False
        for existing_set in data["sets"]:
            if existing_set["name"].lower() == set_name.lower():
                existing_set["cards"].append(card)
                set_found = True
                added_count += 1
                break
        
        # Create new set if not found
        if not set_found:
            new_set = {
                "slug": set_name.lower().replace(" ", "-").replace(":", ""),
                "name": set_name,
                "cards": [card],
            }
            new_sets.append(new_set)
            data["sets"].append(new_set)
            added_count += 1
    
    # Update metadata
    total_cards = sum(len(s["cards"]) for s in data["sets"])
    data["source"]["card_count"] = total_cards
    data["source"]["retrieved_at"] = requests.utils.datetime.datetime.utcnow().isoformat() + "Z"
    
    # Save updated database
    print(f"💾 Saving updated database...")
    with open(DATA_PATH, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    print(f"\n✨ Success!")
    print(f"📊 Final database stats:")
    print(f"  - Total sets: {len(data['sets'])}")
    print(f"  - Total cards: {total_cards}")
    print(f"  - New cards added: {len(new_cards)}")
    print(f"  - New sets created: {len(new_sets)}")
    
    return len(new_cards)


if __name__ == "__main__":
    try:
        new_count = add_new_cards()
        if new_count == 0:
            print("\n✅ No new cards needed - database is complete!")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
