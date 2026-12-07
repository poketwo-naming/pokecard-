#!/usr/bin/env python3
"""
Fetch card images from CardCodex using requests + BeautifulSoup.
"""

import json
import time
import requests
from pathlib import Path
from collections import defaultdict
from bs4 import BeautifulSoup

DATA_PATH = Path(__file__).with_name("drop_cards.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}

# Map database set names to CardCodex set slugs
SET_SLUG_MAP = {
    "Scarlet-and-Violet": "sv",
    "Paldea-Evolved": "sv04pt5",
    "Surging-Sparks": "sv05",
    "Paradox-Rift": "sv04",
    "Fusion-Strike": "swsh09",
    "SWSH-Black-Star-Promos": "swsh-black-star-promos",
    "Ascended-Heroes": "sv03pt5",
    "Cosmic-Eclipse": "swsh04pt5",
    "Unified-Minds": "swsh04",
}


def fetch_cardcodex_image(card_name: str, set_slug: str) -> str:
    """Fetch card image URL from CardCodex."""
    try:
        # Try to find the card page
        url = f"https://www.cardcodex.com/en/card/{set_slug}/{card_name.lower().replace(' ', '-')}"
        response = requests.get(url, headers=HEADERS, timeout=10)
        
        if response.ok:
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Look for image in common locations
            img_elem = soup.select_one("img.card-image, img.cardimage, img[src*='card'], .card img")
            if img_elem and img_elem.get("src"):
                img_url = img_elem.get("src")
                # Make absolute URL
                if img_url.startswith("/"):
                    img_url = "https://www.cardcodex.com" + img_url
                elif not img_url.startswith("http"):
                    img_url = "https://www.cardcodex.com/" + img_url
                return img_url
    except:
        pass
    
    return None


def populate_from_cardcodex():
    """Populate missing images from CardCodex."""
    print("=" * 70)
    print("🖼️  Card Image Populator (CardCodex HTTP Scraper)")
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
    failed_sets = set()
    
    print("🔗 Fetching from CardCodex...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_name = card_set.get("name", "")
        set_slug = SET_SLUG_MAP.get(set_name)
        
        if not set_slug:
            # Try to auto-generate slug from name
            set_slug = set_name.lower().replace("_", "-").replace(" ", "-")
        
        cards_missing_in_set = sum(1 for c in card_set["cards"] if not c.get("image_url"))
        
        if cards_missing_in_set == 0:
            continue
        
        print(f"  📦 {set_name} ({cards_missing_in_set} missing)...", end="", flush=True)
        set_updated = 0
        
        for card_idx, card in enumerate(card_set["cards"]):
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "")
            
            image_url = fetch_cardcodex_image(card_name, set_slug)
            
            if image_url:
                card["image_url"] = image_url
                updated += 1
                set_updated += 1
            
            # Rate limiting
            time.sleep(0.3)
        
        if set_updated == 0:
            failed_sets.add(set_name)
            print(f" ❌")
        else:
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
    
    if failed_sets:
        print(f"\n⚠️  Failed sets ({len(failed_sets)}):")
        for name in sorted(failed_sets):
            print(f"   • {name}")
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_from_cardcodex()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
