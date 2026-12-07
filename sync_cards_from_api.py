#!/usr/bin/env python3
"""
Fetch all Pokémon cards from the official Pokémon TCG API.
This is the most reliable source for comprehensive card data.
"""

import json
import requests
import time
from pathlib import Path
from typing import Set, Tuple

DATA_PATH = Path(__file__).with_name("drop_cards.json")
API_BASE = "https://api.pokemontcg.io/v2"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def get_current_cards_set() -> Set[Tuple]:
    """Get current cards as (name, set_name, number) tuples."""
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    current = set()
    for s in data["sets"]:
        set_name = s["name"].lower().strip()
        for card in s["cards"]:
            current.add((
                card.get("name", "").lower().strip(),
                set_name,
                str(card.get("number", "")).lower().strip()
            ))
    
    return current


def fetch_all_cards_from_api() -> list:
    """Fetch all cards from Pokémon TCG API with retry logic."""
    all_cards = []
    page = 1
    per_page = 250
    max_retries = 3
    
    print("🔍 Fetching from Pokémon TCG API...")
    
    while page <= 100:  # Safety limit
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                print(f"  Page {page}...", end="", flush=True)
                
                response = requests.get(
                    f"{API_BASE}/cards",
                    params={
                        "pageSize": per_page,
                        "page": page,
                        "q": "id:*"
                    },
                    headers=HEADERS,
                    timeout=30
                )
                
                if response.status_code != 200:
                    print(f" ⚠️  HTTP {response.status_code}")
                    retry_count += 1
                    time.sleep(2 ** retry_count)
                    continue
                
                data = response.json()
                cards = data.get("data", [])
                
                if not cards:
                    print(" ✅ Done!")
                    return all_cards
                
                print(f" ✅ ({len(cards)} cards)")
                
                for card in cards:
                    card_data = {
                        "id": card.get("id", ""),
                        "name": card.get("name", ""),
                        "number": str(card.get("number", "")),
                        "rarity": card.get("rarity", "Unknown"),
                        "image_url": card.get("images", {}).get("large", ""),
                        "pull_rate": None,
                    }
                    
                    # Get set name
                    if card.get("set") and card["set"].get("name"):
                        card_data["set_name"] = card["set"]["name"]
                    else:
                        card_data["set_name"] = "Unknown"
                    
                    all_cards.append(card_data)
                
                # Check if there are more pages
                page_info = data.get("page", {})
                if page >= page_info.get("totalPages", page):
                    print(f"\n  Total cards fetched: {len(all_cards)}")
                    return all_cards
                
                page += 1
                time.sleep(0.5)
                break
                
            except requests.exceptions.Timeout:
                print(f" ⏱️  Timeout (attempt {retry_count + 1})")
                retry_count += 1
                time.sleep(5 * (retry_count + 1))
                
            except requests.exceptions.ConnectionError as e:
                print(f" 🔌 Connection error (attempt {retry_count + 1})")
                retry_count += 1
                time.sleep(5 * (retry_count + 1))
                
            except Exception as e:
                print(f" ❌ Error: {e}")
                retry_count += 1
                time.sleep(2)
        
        if retry_count >= max_retries:
            print(f" ❌ Max retries exceeded for page {page}")
            return all_cards
    
    return all_cards


def add_cards_to_db():
    """Add new cards from API to database."""
    print("=" * 70)
    print("🃏 Pokémon TCG Card Database Sync")
    print("=" * 70)
    
    # Get current cards
    current_cards = get_current_cards_set()
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    print(f"\n📊 Current Database: {len(current_cards)} unique cards")
    print(f"   Sets: {len(db_data['sets'])}\n")
    
    # Fetch from API
    api_cards = fetch_all_cards_from_api()
    
    if not api_cards:
        print("\n❌ Failed to fetch cards from API")
        return 0
    
    print(f"\n📥 API Response: {len(api_cards)} total cards\n")
    
    # Find new cards
    new_cards = []
    duplicates = 0
    
    for card in api_cards:
        card_key = (
            card.get("name", "").lower().strip(),
            card.get("set_name", "").lower().strip(),
            str(card.get("number", "")).lower().strip()
        )
        
        if card_key not in current_cards:
            new_cards.append(card)
        else:
            duplicates += 1
    
    print(f"✨ New Cards Found: {len(new_cards)}")
    print(f"♻️  Already in Database: {duplicates}\n")
    
    if not new_cards:
        print("🎉 Database is fully up-to-date!")
        return 0
    
    # Build set lookup
    sets_by_name = {}
    for s in db_data["sets"]:
        sets_by_name[s["name"].lower()] = s
    
    # Add new cards
    added = 0
    new_sets_created = 0
    
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        set_name_lower = set_name.lower()
        
        # Find or create set
        if set_name_lower in sets_by_name:
            sets_by_name[set_name_lower]["cards"].append(card)
        else:
            new_set = {
                "slug": set_name.lower().replace(" ", "-").replace(":", "").replace("/", "-"),
                "name": set_name,
                "cards": [card],
            }
            db_data["sets"].append(new_set)
            sets_by_name[set_name_lower] = new_set
            new_sets_created += 1
        
        added += 1
    
    # Update metadata
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    db_data["source"]["card_count"] = total_cards
    db_data["source"]["retrieved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S.000000+00:00")
    
    # Save
    print(f"💾 Saving database with {len(new_cards)} new cards...")
    with open(DATA_PATH, "w") as f:
        json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE SUCCESSFUL!")
    print(f"=" * 70)
    print(f"\n📊 Final Database Statistics:")
    print(f"   • Total Sets: {len(db_data['sets'])}")
    print(f"   • Total Cards: {total_cards}")
    print(f"   • Cards Added: {len(new_cards)}")
    print(f"   • New Sets Created: {new_sets_created}")
    print(f"\n🎉 Your card database now has {total_cards} cards!")
    
    return len(new_cards)


if __name__ == "__main__":
    try:
        result = add_cards_to_db()
        exit(0)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        exit(1)
    except Exception as e:
        print(f"\n❌ Fatal Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
