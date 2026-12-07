#!/usr/bin/env python3
"""
Deduplicate and merge card data.
Copy image URLs from existing cards to CSV-imported duplicates based on name and set matching.
"""

import json
from pathlib import Path
from difflib import SequenceMatcher

DATA_PATH = Path(__file__).with_name("drop_cards.json")


def normalize_set_name(name: str) -> str:
    """Normalize set name for comparison."""
    return name.lower().replace(" ", "-").replace("_", "-")


def match_csv_to_original_set(csv_set_name: str, existing_sets: dict) -> str:
    """Find the best matching original set for a CSV set."""
    csv_normalized = normalize_set_name(csv_set_name)
    
    best_match = None
    best_score = 0
    
    for existing_name in existing_sets.keys():
        existing_normalized = normalize_set_name(existing_name)
        
        # Calculate similarity
        similarity = SequenceMatcher(None, csv_normalized, existing_normalized).ratio()
        
        if similarity > best_score:
            best_score = similarity
            best_match = existing_name
    
    # Only return if similarity is reasonably high
    if best_score > 0.6:
        return best_match
    
    return None


def populate_from_duplicates():
    """Populate missing images by finding duplicates from existing sets."""
    print("=" * 70)
    print("🖼️  Card Image Populator (Deduplication)")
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
    
    # Build lookup maps
    # Map: set_name -> { card_name -> card }
    sets_by_name = {}
    sets_with_images = {}
    
    for s in db_data["sets"]:
        set_name = s.get("name", "")
        
        # Create card lookup for this set
        cards_by_name = {}
        for card in s["cards"]:
            card_name = card.get("name", "").lower().strip()
            if card_name not in cards_by_name:
                cards_by_name[card_name] = []
            cards_by_name[card_name].append(card)
        
        sets_by_name[set_name] = cards_by_name
        
        # Track sets with images
        has_images = any(c.get("image_url") for c in s["cards"])
        if has_images:
            sets_with_images[set_name] = cards_by_name
    
    print("🔗 Matching CSV cards to existing cards by name and set...\n")
    
    updated = 0
    
    for s in db_data["sets"]:
        set_name = s.get("name", "")
        
        # Skip if this set already has images
        if any(c.get("image_url") for c in s["cards"]):
            continue
        
        # Try to find matching original set
        matched_set = match_csv_to_original_set(set_name, sets_with_images)
        
        if not matched_set:
            continue
        
        print(f"  📦 {set_name} -> {matched_set}...", end="", flush=True)
        
        set_updated = 0
        matched_cards = sets_with_images[matched_set]
        
        for card in s["cards"]:
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "").lower().strip()
            
            # Find matching card in original set
            if card_name in matched_cards:
                for original_card in matched_cards[card_name]:
                    if original_card.get("image_url"):
                        card["image_url"] = original_card["image_url"]
                        updated += 1
                        set_updated += 1
                        break
        
        if set_updated > 0:
            print(f" ✅ (+{set_updated})")
        else:
            print(f" ⏭️")
    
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
        result = populate_from_duplicates()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
