#!/usr/bin/env python3
"""
Populate GO set images by directly constructing CardCodex URLs.
"""

import json
from pathlib import Path

DATA_PATH = Path(__file__).with_name("drop_cards.json")


def construct_cardcodex_url(card_name: str, card_number: str) -> str:
    """
    Construct CardCodex URL for GO set cards.
    Based on pattern: https://cardcodex.com/wp-content/uploads/2025/08/{name}-pgo-{num}...
    """
    # Normalize card name
    card_slug = card_name.lower().replace(" ", "-").replace("'", "").replace(".", "")
    
    # Extract base number from "1/78" format
    if "/" in str(card_number):
        base_num = str(card_number).split("/")[0]
    else:
        base_num = str(card_number)
    
    # Build URL - CardCodex stores at this pattern
    # Format: cardcodex.com/wp-content/uploads/2025/08/{name}-pgo-{num}...
    url = f"https://cardcodex.com/wp-content/uploads/2025/08/{card_slug}-pgo-{base_num}"
    
    return url


def populate_go_urls():
    """Populate GO set by constructing URLs."""
    print("=" * 70)
    print("🖼️  GO Set Image URL Constructor")
    print("=" * 70)
    
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    # Find GO set
    go_set = None
    for s in db_data["sets"]:
        if s.get("name") == "GO":
            go_set = s
            break
    
    if not go_set:
        print("❌ GO set not found")
        return 0
    
    missing_before = sum(1 for c in go_set["cards"] if not c.get("image_url"))
    print(f"\n📦 GO Set: {missing_before} missing images\n")
    
    if missing_before == 0:
        print("✅ All cards have images")
        return 0
    
    updated = 0
    
    print("🔗 Constructing CardCodex URLs...\n")
    
    for card in go_set["cards"]:
        if card.get("image_url"):
            continue
        
        card_name = card.get("name", "")
        card_number = card.get("number", "")
        
        if card_name:
            url = construct_cardcodex_url(card_name, card_number)
            card["image_url"] = url
            updated += 1
            
            if updated % 20 == 0:
                print(f"  ✅ {updated} URLs constructed...")
    
    print(f"\n")
    
    # Save
    if updated > 0:
        print(f"💾 Saving {updated} constructed URLs...")
        with open(DATA_PATH, "w") as f:
            json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    missing_after = sum(1 for c in go_set["cards"] if not c.get("image_url"))
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Before: {missing_before} missing")
    print(f"   • Updated: {updated}")
    print(f"   • After: {missing_after} missing")
    print(f"\n📋 Sample URLs constructed:")
    
    count = 0
    for card in go_set["cards"]:
        if card.get("image_url") and "cardcodex" in card.get("image_url", ""):
            if count < 3:
                print(f"   {card.get('name')}: {card['image_url'][:75]}...")
                count += 1
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_go_urls()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
