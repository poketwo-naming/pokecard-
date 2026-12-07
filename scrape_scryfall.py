#!/usr/bin/env python3
"""
Fetch card images from Scryfall, which has Pokemon TCG data.
"""

import json
import time
import requests
from pathlib import Path

DATA_PATH = Path(__file__).with_name("drop_cards.json")

HEADERS = {
    "User-Agent": "Pokecard-Bot/1.0"
}


def search_scryfall_pokemon(card_name: str, set_name: str) -> str:
    """Search Scryfall for Pokemon card images."""
    try:
        # Scryfall API for Pokemon cards
        query = f'name:"{card_name}" set:"{set_name}"'
        response = requests.get(
            "https://api.scryfall.com/cards/search",
            params={"q": query},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            if cards and cards[0].get("image_uris", {}).get("large"):
                return cards[0]["image_uris"]["large"]
        
        # Fallback: search by name only
        response = requests.get(
            "https://api.scryfall.com/cards/search",
            params={"q": f'name:"{card_name}"'},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            for card in cards:
                if card.get("image_uris", {}).get("large"):
                    return card["image_uris"]["large"]
    except:
        pass
    
    return None


def populate_from_scryfall():
    """Populate missing images from Scryfall."""
    print("=" * 70)
    print("🖼️  Card Image Populator (Scryfall)")
    print("=" * 70)
    
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    
    # Count missing before
    missing_before = 0
    for s in db_data["sets"]:
        for card in s["cards"]:
            if not card.get("image_url"):
                missing_before += 1
    
    print(f"\n📊 Database: {total_cards} cards")
    print(f"🚫 Missing images: {missing_before}\n")
    
    if missing_before == 0:
        print("✅ All cards have images!")
        return 0
    
    updated = 0
    
    print("🔗 Fetching from Scryfall...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_name = card_set.get("name", "")
        
        cards_missing_in_set = sum(1 for c in card_set["cards"] if not c.get("image_url"))
        
        if cards_missing_in_set == 0:
            continue
        
        print(f"  📦 {set_name} ({cards_missing_in_set} missing)...", end="", flush=True)
        set_updated = 0
        
        for card_idx, card in enumerate(card_set["cards"]):
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "")
            
            image_url = search_scryfall_pokemon(card_name, set_name)
            
            if image_url:
                card["image_url"] = image_url
                updated += 1
                set_updated += 1
            
            # Rate limiting - Scryfall recommends 50-100ms
            time.sleep(0.1)
        
        print(f" ✅ (+{set_updated})")
    
    print(f"\n")
    
    # Save
    print(f"💾 Saving with {updated} new images...")
    with open(DATA_PATH, "w") as f:
        json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    # Count after
    missing_after = 0
    for s in db_data["sets"]:
        for card in s["cards"]:
            if not card.get("image_url"):
                missing_after += 1
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Before: {missing_before} missing")
    print(f"   • Updated: {updated}")
    print(f"   • After: {missing_after} missing")
    if missing_before > 0:
        print(f"   • Progress: {((missing_before - missing_after) / missing_before * 100):.1f}%")
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_from_scryfall()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
