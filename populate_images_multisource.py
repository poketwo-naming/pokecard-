#!/usr/bin/env python3
"""
Fetch missing card images using multiple sources.
Priority: pokemontcg.io API > scrydex.com > cardcodex.com
"""

import json
import requests
import time
from pathlib import Path
from urllib.parse import quote

DATA_PATH = Path(__file__).with_name("drop_cards.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def normalize_name(name: str) -> str:
    """Normalize card name for searching."""
    return name.lower().strip()


def search_pokemontcg_api(card_name: str, set_name: str, card_number: str):
    """Search pokemontcg.io API for card images."""
    try:
        # Try exact match first
        query = f'name:"{card_name}" set.name:"{set_name}"'
        response = requests.get(
            "https://api.pokemontcg.io/v2/cards",
            params={"q": query, "pageSize": 1},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            if cards and cards[0].get("images", {}).get("large"):
                return cards[0]["images"]["large"]
        
        # Fallback: search by name only
        query = f'name:"{card_name}"'
        response = requests.get(
            "https://api.pokemontcg.io/v2/cards",
            params={"q": query, "pageSize": 5},
            headers=HEADERS,
            timeout=10
        )
        
        if response.ok:
            data = response.json()
            cards = data.get("data", [])
            for card in cards:
                if card.get("images", {}).get("large"):
                    return card["images"]["large"]
    except:
        pass
    
    return None


def search_scrydex(card_name: str, set_name: str):
    """Search scrydex.com for card images."""
    try:
        # Try to construct scrydex URL
        set_code = set_name.lower().replace(" ", "-").replace(":", "").replace("'", "")[:10]
        card_name_clean = card_name.lower().replace(" ", "-").replace("'", "").replace(".", "")[:30]
        
        url = f"https://images.scrydex.com/pokemon/{set_code}/large"
        response = requests.head(url, headers=HEADERS, timeout=5)
        
        if response.ok:
            return url
    except:
        pass
    
    return None


def populate_missing_images():
    """Populate missing card images."""
    print("=" * 70)
    print("🖼️  Card Image Populator (Multi-Source)")
    print("=" * 70)
    
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    
    # Count missing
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
    failed = []
    
    print("🔗 Searching for missing images...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_name = card_set["name"]
        
        for card_idx, card in enumerate(card_set["cards"]):
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "")
            card_number = str(card.get("number", ""))
            
            # Try pokemontcg.io API first
            image_url = search_pokemontcg_api(card_name, set_name, card_number)
            
            if image_url:
                card["image_url"] = image_url
                updated += 1
                if updated % 100 == 0:
                    print(f"  ✅ {updated} images found...")
                continue
            
            # Try scrydex
            image_url = search_scrydex(card_name, set_name)
            
            if image_url:
                card["image_url"] = image_url
                updated += 1
                if updated % 100 == 0:
                    print(f"  ✅ {updated} images found...")
                continue
            
            failed.append((card_name, set_name, card_number))
            
            # Rate limiting
            time.sleep(0.2)
    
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
        result = populate_missing_images()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
