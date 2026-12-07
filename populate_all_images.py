#!/usr/bin/env python3
"""
Fetch and add missing image URLs for all Pokémon cards.
Uses the Pokémon TCG API to populate image URLs for cards.
"""

import json
import requests
import time
from pathlib import Path
from collections import defaultdict

DATA_PATH = Path(__file__).with_name("drop_cards.json")
API_BASE = "https://api.pokemontcg.io/v2"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_all_cards_from_api():
    """Fetch all cards from the Pokémon TCG API."""
    print("🔍 Fetching all cards from Pokémon TCG API...")
    
    all_cards = []
    page = 1
    max_retries = 3
    
    while page <= 500:  # Safety limit
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                print(f"  Page {page}...", end="", flush=True)
                
                response = requests.get(
                    f"{API_BASE}/cards",
                    params={
                        "pageSize": 250,
                        "page": page,
                        "q": "id:*"
                    },
                    headers=HEADERS,
                    timeout=20
                )
                
                if response.status_code == 502:
                    print(f" ⚠️  API down (502)")
                    retry_count += 1
                    time.sleep(5)
                    continue
                
                response.raise_for_status()
                
                data = response.json()
                cards = data.get("data", [])
                
                if not cards:
                    print(" ✅ Done!")
                    return all_cards
                
                print(f" ✅ ({len(cards)} cards)")
                
                for card in cards:
                    card_data = {
                        "name": card.get("name", ""),
                        "number": str(card.get("number", "")),
                        "set_name": card.get("set", {}).get("name", "") if isinstance(card.get("set"), dict) else str(card.get("set", "")),
                        "image_url": card.get("images", {}).get("large", ""),
                    }
                    all_cards.append(card_data)
                
                # Check if there are more pages
                page_info = data.get("page", {})
                if page >= page_info.get("totalPages", page):
                    print(f"\n📥 Total cards from API: {len(all_cards)}\n")
                    return all_cards
                
                page += 1
                time.sleep(0.3)
                break
                
            except requests.exceptions.Timeout:
                print(f" ⏱️  Timeout (attempt {retry_count + 1})")
                retry_count += 1
                time.sleep(5)
                
            except Exception as e:
                print(f" ❌ Error: {str(e)[:40]}")
                retry_count += 1
                time.sleep(2)
        
        if retry_count >= max_retries:
            print(f" ❌ Max retries exceeded for page {page}")
            break
    
    return all_cards


def match_and_update_images():
    """Match API cards with database cards and update images."""
    print("=" * 70)
    print("🖼️  Pokémon Card Image Filler (Using TCG API)")
    print("=" * 70)
    
    # Load current database
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    
    # Count missing images
    missing_before = 0
    for card_set in db_data["sets"]:
        for card in card_set["cards"]:
            if not card.get("image_url"):
                missing_before += 1
    
    print(f"\n📊 Database: {total_cards} cards")
    print(f"🚫 Missing images: {missing_before}\n")
    
    if missing_before == 0:
        print("✅ All cards already have images!")
        return 0
    
    # Fetch API cards
    api_cards = fetch_all_cards_from_api()
    
    if not api_cards:
        print("❌ Failed to fetch cards from API")
        return 0
    
    # Build lookup index from API: (name, set_name, number) -> image_url
    api_index = {}
    for card in api_cards:
        key = (
            card["name"].lower().strip(),
            card["set_name"].lower().strip(),
            str(card["number"]).lower().strip()
        )
        if card["image_url"]:
            api_index[key] = card["image_url"]
    
    print(f"📊 API index: {len(api_index)} cards with images\n")
    
    # Try to match and update
    updated = 0
    unmatched = []
    
    print("🔗 Matching cards and updating images...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_name = card_set["name"]
        
        for card_idx, card in enumerate(card_set["cards"]):
            # Skip if already has image
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "")
            card_number = str(card.get("number", ""))
            
            # Try to find in API
            key = (card_name.lower().strip(), set_name.lower().strip(), card_number.lower().strip())
            
            if key in api_index:
                card["image_url"] = api_index[key]
                updated += 1
                print(f"✅ {card_name} ({set_name}) #{card_number}")
            else:
                unmatched.append((card_name, set_name, card_number))
    
    print(f"\n")
    
    # Save updated database
    print(f"💾 Saving updated database with {updated} new images...")
    with open(DATA_PATH, "w") as f:
        json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    # Count missing after
    missing_after = 0
    for card_set in db_data["sets"]:
        for card in card_set["cards"]:
            if not card.get("image_url"):
                missing_after += 1
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Cards updated: {updated}")
    print(f"   • Before: {missing_before} missing")
    print(f"   • After: {missing_after} missing")
    print(f"   • Progress: {((missing_before - missing_after) / missing_before * 100):.1f}%")
    
    if unmatched and unmatched[:5]:
        print(f"\n📝 Sample unmatched cards:")
        for name, set_name, num in unmatched[:5]:
            print(f"   • {name} ({set_name}) #{num}")
    
    return updated


if __name__ == "__main__":
    try:
        result = match_and_update_images()
        exit(0)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
