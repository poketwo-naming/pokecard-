#!/usr/bin/env python3
"""
Scrape Pokémon cards from Trading Card Dex (pokemon.tradingcarddex.com)
Gets card data and images - has 18,000+ cards
"""

import json
import requests
import time
from pathlib import Path
from typing import Set, Tuple, List, Dict
from bs4 import BeautifulSoup

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://pokemon.tradingcarddex.com"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


def get_current_cards() -> Set[Tuple]:
    """Get current cards from database."""
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    current = set()
    for s in data["sets"]:
        set_name = s["name"].lower().strip()
        for card in s["cards"]:
            current.add((
                card.get("name", "").lower().strip(),
                set_name,
                str(card.get("number", "")).lower().strip()
            ))
    
    return current


def scrape_trading_card_dex() -> List[Dict]:
    """Scrape all cards from Trading Card Dex."""
    print("🔍 Scraping Trading Card Dex (pokemon.tradingcarddex.com)...")
    
    all_cards = []
    page = 1
    max_pages = 100
    
    while page <= max_pages:
        try:
            print(f"  Page {page}...", end="", flush=True)
            
            # Fetch the cards list page
            url = f"{BASE_URL}/cards"
            params = {
                "page": page,
                "per_page": 100,
            }
            
            response = requests.get(url, params=params, headers=HEADERS, timeout=20)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Find all card rows
            card_rows = soup.find_all("tr", class_="card-row")
            if not card_rows:
                # Try alternative selector
                card_rows = soup.find_all("div", class_="card-item")
            
            if not card_rows:
                print(" ✅ Done!")
                break
            
            cards_found = 0
            
            for row in card_rows:
                try:
                    # Try to extract card information
                    # Different sites have different structures, so we try multiple selectors
                    
                    # Get card name
                    name_elem = row.find(["span", "a"], class_=["card-name", "pokemon-name"])
                    if not name_elem:
                        name_elem = row.find("td", class_="name")
                    if not name_elem:
                        continue
                    
                    card_name = name_elem.get_text(strip=True)
                    if not card_name:
                        continue
                    
                    # Get set name
                    set_elem = row.find(["span", "a"], class_=["set-name", "set"])
                    if not set_elem:
                        set_elem = row.find("td", class_="set")
                    
                    set_name = set_elem.get_text(strip=True) if set_elem else "Unknown"
                    
                    # Get card number
                    num_elem = row.find(["span", "td"], class_=["card-number", "number"])
                    card_number = num_elem.get_text(strip=True) if num_elem else "0"
                    
                    # Get rarity
                    rarity_elem = row.find(["span", "td"], class_="rarity")
                    rarity = rarity_elem.get_text(strip=True) if rarity_elem else "Unknown"
                    
                    # Get image URL
                    img_elem = row.find("img", class_=["card-image", "card-pic"])
                    image_url = None
                    if img_elem:
                        image_url = img_elem.get("src") or img_elem.get("data-src")
                        if image_url and not image_url.startswith("http"):
                            image_url = f"{BASE_URL}{image_url}"
                    
                    card_data = {
                        "id": f"tcd-{set_name.lower().replace(' ', '-')}-{card_number}",
                        "name": card_name,
                        "set_name": set_name,
                        "number": card_number,
                        "rarity": rarity,
                        "image_url": image_url,
                        "pull_rate": None,
                    }
                    
                    all_cards.append(card_data)
                    cards_found += 1
                    
                except Exception as e:
                    continue
            
            print(f" ✅ ({cards_found} cards)")
            
            if cards_found < 10:  # Probably no more pages
                break
            
            page += 1
            time.sleep(1)
            
        except Exception as e:
            print(f" ⚠️  Error on page {page}: {e}")
            break
    
    return all_cards


def scrape_tcgdb() -> List[Dict]:
    """Fallback: Scrape from TCGdb (www.tcgdb.org)"""
    print("\n🔍 Scraping TCGdb (www.tcgdb.org) as fallback...")
    
    all_cards = []
    page = 1
    max_pages = 100
    
    while page <= max_pages:
        try:
            print(f"  Page {page}...", end="", flush=True)
            
            url = "https://www.tcgdb.org/api/pokemon/cards"
            params = {
                "page": page,
                "limit": 100,
            }
            
            response = requests.get(url, params=params, headers=HEADERS, timeout=20)
            response.raise_for_status()
            
            data = response.json()
            cards = data.get("data", [])
            
            if not cards:
                print(" ✅ Done!")
                break
            
            print(f" ✅ ({len(cards)} cards)")
            
            for card in cards:
                card_data = {
                    "id": card.get("id", ""),
                    "name": card.get("name", ""),
                    "set_name": card.get("set", {}).get("name", "Unknown") if isinstance(card.get("set"), dict) else str(card.get("set", "Unknown")),
                    "number": str(card.get("number", "")),
                    "rarity": card.get("rarity", "Unknown"),
                    "image_url": card.get("image_url") or card.get("image", {}).get("url", ""),
                    "pull_rate": None,
                }
                all_cards.append(card_data)
            
            page += 1
            time.sleep(1)
            
        except Exception as e:
            print(f" ⚠️  Error: {e}")
            break
    
    return all_cards


def add_new_cards():
    """Add new cards from Trading Card Dex to database."""
    print("=" * 70)
    print("🃏 Trading Card Dex Scraper")
    print("=" * 70)
    
    # Get current cards
    current_cards = get_current_cards()
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    print(f"\n📊 Current Database: {len(current_cards)} unique cards")
    print(f"   Sets: {len(db_data['sets'])}\n")
    
    # Scrape Trading Card Dex
    scraped_cards = scrape_trading_card_dex()
    
    # Fallback to TCGdb if needed
    if not scraped_cards or len(scraped_cards) < 100:
        print("\n⚠️  Limited results from Trading Card Dex, trying TCGdb...")
        tcgdb_cards = scrape_tcgdb()
        if len(tcgdb_cards) > len(scraped_cards):
            scraped_cards = tcgdb_cards
    
    if not scraped_cards:
        print("\n❌ Failed to scrape cards from either source")
        return 0
    
    print(f"\n📥 Scraped: {len(scraped_cards)} total cards\n")
    
    # Find new cards
    new_cards = []
    duplicates = 0
    
    for card in scraped_cards:
        card_key = (
            card.get("name", "").lower().strip(),
            card.get("set_name", "").lower().strip(),
            str(card.get("number", "")).lower().strip()
        )
        
        if card_key not in current_cards:
            new_cards.append(card)
        else:
            duplicates += 1
    
    print(f"✨ New Cards Found: {len(new_cards)}")
    print(f"♻️  Already in Database: {duplicates}\n")
    
    if not new_cards:
        print("🎉 Database is fully up-to-date!")
        return 0
    
    # Build set lookup
    sets_by_name = {}
    for s in db_data["sets"]:
        sets_by_name[s["name"].lower()] = s
    
    # Add new cards
    added = 0
    new_sets_created = 0
    
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        set_name_lower = set_name.lower()
        
        # Find or create set
        if set_name_lower in sets_by_name:
            sets_by_name[set_name_lower]["cards"].append(card)
        else:
            new_set = {
                "slug": set_name.lower().replace(" ", "-").replace(":", "").replace("/", "-"),
                "name": set_name,
                "cards": [card],
            }
            db_data["sets"].append(new_set)
            sets_by_name[set_name_lower] = new_set
            new_sets_created += 1
        
        added += 1
    
    # Update metadata
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    db_data["source"]["card_count"] = total_cards
    db_data["source"]["retrieved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S.000000+00:00")
    
    # Save
    print(f"💾 Saving database with {len(new_cards)} new cards...")
    with open(DATA_PATH, "w") as f:
        json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE SUCCESSFUL!")
    print(f"=" * 70)
    print(f"\n📊 Final Database Statistics:")
    print(f"   • Total Sets: {len(db_data['sets'])}")
    print(f"   • Total Cards: {total_cards}")
    print(f"   • Cards Added: {len(new_cards)}")
    print(f"   • New Sets Created: {new_sets_created}")
    print(f"\n🎉 Your database now has {total_cards} cards!")
    
    return len(new_cards)


if __name__ == "__main__":
    try:
        result = add_new_cards()
        exit(0)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        exit(1)
    except Exception as e:
        print(f"\n❌ Fatal Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
