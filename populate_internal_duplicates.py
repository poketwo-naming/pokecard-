#!/usr/bin/env python3
"""
Improved deduplication - match cards within the same set by card number.
Handle cases like "1" vs "1/165"
"""

import json
import re
from pathlib import Path

DATA_PATH = Path(__file__).with_name("drop_cards.json")


def extract_card_number(number_str: str) -> str:
    """Extract the base card number from formats like '1', '1/165', 'TG01', etc."""
    if not number_str:
        return ""
    
    # For formats like "1/165", extract "1"
    if "/" in str(number_str):
        return str(number_str).split("/")[0].strip()
    
    return str(number_str).strip()


def populate_from_internal_duplicates():
    """
    Populate missing images by matching cards within the same set.
    For sets that have both "1" and "1/165" cards with the same name,
    copy the image URL from one to the other.
    """
    print("=" * 70)
    print("🖼️  Card Image Populator (Internal Deduplication)")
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
    
    print("🔗 Matching cards within same set...\n")
    
    for s in db_data["sets"]:
        set_name = s.get("name", "")
        
        # Build lookup: (normalized_name, base_number) -> card
        card_lookup = {}
        
        for card in s["cards"]:
            card_name = card.get("name", "").lower().strip()
            card_number = extract_card_number(card.get("number", ""))
            
            key = (card_name, card_number)
            
            if key not in card_lookup:
                card_lookup[key] = []
            
            card_lookup[key].append(card)
        
        # Find duplicates within this set and copy images
        set_updated = 0
        for (card_name, card_number), cards in card_lookup.items():
            if len(cards) < 2:
                continue
            
            # Sort: cards with images first
            cards_with_img = [c for c in cards if c.get("image_url")]
            cards_without_img = [c for c in cards if not c.get("image_url")]
            
            if cards_with_img and cards_without_img:
                # Copy image from first with image to all without
                image_url = cards_with_img[0]["image_url"]
                for card in cards_without_img:
                    card["image_url"] = image_url
                    updated += 1
                    set_updated += 1
        
        if set_updated > 0:
            print(f"  ✅ {set_name:45} (+{set_updated})")
    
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
        percent = ((missing_before - missing_after) / missing_before * 100)
        print(f"   • Progress: {percent:.1f}%")
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_from_internal_duplicates()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
