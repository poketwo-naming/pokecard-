#!/usr/bin/env python3
"""
Fetch and add missing image URLs for Pokémon cards.
Uses the Pokémon TCG API to find images for cards that are missing them.
"""

import json
import requests
import time
from pathlib import Path
from typing import Dict, Optional

DATA_PATH = Path(__file__).with_name("drop_cards.json")
API_BASE = "https://api.pokemontcg.io/v2"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def normalize_card_name(name: str) -> str:
    """Normalize card name for matching."""
    return name.lower().strip()


def search_card_on_api(card_name: str, set_name: str) -> Optional[Dict]:
    """Search for a card on the Pokémon TCG API."""
    try:
        # Try searching by card name and set
        query = f'name:"{card_name}" set.name:"{set_name}"'
        response = requests.get(
            f"{API_BASE}/cards",
            params={"q": query, "pageSize": 1},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            if cards:
                return cards[0]
        
        # Fallback: search by name only
        query = f'name:"{card_name}"'
        response = requests.get(
            f"{API_BASE}/cards",
            params={"q": query, "pageSize": 5},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            # Return the first match or best match
            if cards:
                return cards[0]
    
    except Exception as e:
        pass
    
    return None


def update_card_images():
    """Update missing image URLs in the card database."""
    print("=" * 70)
    print("🖼️  Card Image URL Filler")
    print("=" * 70)
    
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    total_cards = sum(len(s["cards"]) for s in data["sets"])
    missing_images = 0
    updated = 0
    failed = 0
    
    # Count missing images first
    for card_set in data["sets"]:
        for card in card_set["cards"]:
            if not card.get("image_url"):
                missing_images += 1
    
    print(f"\n📊 Database: {total_cards} cards total")
    print(f"🚫 Missing images: {missing_images} cards\n")
    
    if missing_images == 0:
        print("✅ All cards have images!")
        return 0
    
    processed = 0
    
    # Try to find images for cards
    for set_idx, card_set in enumerate(data["sets"]):
        set_name = card_set["name"]
        
        for card_idx, card in enumerate(card_set["cards"]):
            # Skip cards that already have images
            if card.get("image_url"):
                continue
            
            processed += 1
            card_name = card.get("name", "")
            card_number = card.get("number", "")
            
            print(f"[{processed}/{missing_images}] {card_name} ({set_name}) #{card_number}...", end="", flush=True)
            
            # Search for the card on the API
            api_card = search_card_on_api(card_name, set_name)
            
            if api_card:
                image_url = api_card.get("images", {}).get("large")
                if image_url:
                    card["image_url"] = image_url
                    print(f" ✅")
                    updated += 1
                else:
                    print(f" ⚠️  No image in API")
                    failed += 1
            else:
                print(f" ❌")
                failed += 1
            
            # Rate limiting
            time.sleep(0.3)
    
    # Save updated database
    print(f"\n💾 Saving updated database...")
    with open(DATA_PATH, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 70)
    print(f"✅ Update Complete!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Cards updated: {updated}")
    print(f"   • Cards failed: {failed}")
    print(f"   • Still missing: {missing_images - updated}")
    
    return updated


if __name__ == "__main__":
    try:
        result = update_card_images()
        exit(0)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
