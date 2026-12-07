#!/usr/bin/env python3
"""
Directly construct pokemontcg.io image URLs using set/card number patterns.
This avoids API rate limits and timeouts.
"""

import json
from pathlib import Path

DATA_PATH = Path(__file__).with_name("drop_cards.json")


def construct_tcg_image_url(set_code: str, card_number: str) -> str:
    """
    Construct pokemontcg.io image URL using standard pattern.
    Format: https://images.pokemontcg.io/{set_code}/{card_number}_hires.png
    """
    # Normalize set code
    set_code = set_code.strip().lower()
    # Remove special characters but keep hyphens
    set_code = "".join(c if c.isalnum() or c == "-" else "" for c in set_code)
    
    # Normalize card number
    card_number = str(card_number).strip()
    
    return f"https://images.pokemontcg.io/{set_code}/{card_number}_hires.png"


def populate_missing_images():
    """Populate missing card images using URL construction."""
    print("=" * 70)
    print("🖼️  Card Image Populator (Direct URL Construction)")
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
    
    print("🔗 Constructing pokemontcg.io URLs...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_code = card_set.get("code", "")
        
        for card_idx, card in enumerate(card_set["cards"]):
            if card.get("image_url"):
                continue
            
            card_number = str(card.get("number", ""))
            
            # Construct URL
            if set_code and card_number:
                image_url = construct_tcg_image_url(set_code, card_number)
                card["image_url"] = image_url
                updated += 1
                
                if updated % 1000 == 0:
                    print(f"  ✅ {updated} URLs constructed...")
    
    print(f"\n")
    
    # Save
    print(f"💾 Saving with {updated} new image URLs...")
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
    
    # Show sample URLs
    if updated > 0:
        print(f"\n📋 Sample constructed URLs:")
        count = 0
        for s in db_data["sets"]:
            for card in s["cards"]:
                if card.get("image_url") and "pokemontcg.io" in card.get("image_url", ""):
                    if count < 5:
                        print(f"   {card.get('name', '?')}: {card['image_url']}")
                        count += 1
    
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
