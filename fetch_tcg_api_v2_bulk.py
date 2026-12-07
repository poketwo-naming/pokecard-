#!/usr/bin/env python3
"""
Fetch card images from Pokemon TCG API v2 by querying for all sets and their cards.
This should be more reliable than individual searches.
"""

import json
import requests
import time
from pathlib import Path

DATA_PATH = Path(__file__).with_name("drop_cards.json")

HEADERS = {
    "User-Agent": "Pokecard-Bot/1.0"
}


def fetch_tcg_api_all_sets():
    """Fetch all sets and cards from Pokemon TCG API v2."""
    print("=" * 70)
    print("🖼️  Card Image Populator (TCG API v2 - All Cards)")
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
    
    # Build a lookup map of cards in database
    db_lookup = {}  # (set_name, card_name) -> card data
    for s in db_data["sets"]:
        set_name = s.get("name", "").lower().strip()
        for card in s["cards"]:
            card_name = card.get("name", "").lower().strip()
            key = (set_name, card_name)
            if key not in db_lookup:
                db_lookup[key] = []
            db_lookup[key].append((s, card))
    
    print("🔗 Fetching all sets from Pokemon TCG API v2...\n")
    
    updated = 0
    
    try:
        # Fetch all sets
        sets_url = "https://api.pokemontcg.io/v2/sets"
        sets_response = requests.get(sets_url, headers=HEADERS, timeout=30)
        
        if not sets_response.ok:
            print(f"❌ Failed to fetch sets: {sets_response.status_code}")
            return 0
        
        sets_data = sets_response.json()
        api_sets = sets_data.get("data", [])
        
        print(f"Found {len(api_sets)} sets in API\n")
        
        for set_idx, api_set in enumerate(api_sets):
            set_id = api_set.get("id", "")
            set_name = api_set.get("name", "").lower().strip()
            
            print(f"  [{set_idx+1}/{len(api_sets)}] Checking {api_set.get('name')}...", end="", flush=True)
            
            # Fetch cards in this set
            cards_url = f"https://api.pokemontcg.io/v2/cards?q=e:*{set_id}*&pageSize=250"
            cards_response = requests.get(cards_url, headers=HEADERS, timeout=30)
            
            if not cards_response.ok:
                print(f" ❌")
                continue
            
            cards_data = cards_response.json()
            api_cards = cards_data.get("data", [])
            
            set_updated = 0
            for api_card in api_cards:
                api_card_name = api_card.get("name", "").lower().strip()
                image_url = api_card.get("images", {}).get("large")
                
                if not image_url:
                    continue
                
                # Try to match with our database
                key = (set_name, api_card_name)
                if key in db_lookup:
                    for db_set, db_card in db_lookup[key]:
                        if not db_card.get("image_url"):
                            db_card["image_url"] = image_url
                            updated += 1
                            set_updated += 1
            
            if set_updated > 0:
                print(f" ✅ (+{set_updated})")
            else:
                print(f" ⏭️")
            
            time.sleep(0.1)  # Rate limiting
    
    except Exception as e:
        print(f"\n❌ Error: {e}")
    
    print(f"\n")
    
    # Save
    if updated > 0:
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
    if missing_before > 0 and updated > 0:
        print(f"   • Progress: {((missing_before - missing_after) / missing_before * 100):.1f}%")
    
    return updated


if __name__ == "__main__":
    try:
        result = fetch_tcg_api_all_sets()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
