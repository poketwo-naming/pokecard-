#!/usr/bin/env python3
"""
Scrape Pokémon cards directly from CardCodex website.
Fetches all cards across all generations and adds missing ones.
"""

import json
import requests
import time
from pathlib import Path
from typing import Set, Tuple, Dict, List
from bs4 import BeautifulSoup

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://cardcodex.com"
CARDCODEX_API = "https://cardcodex.com/api"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://cardcodex.com/pokemon/"
}


def get_current_cards() -> Tuple[Set[Tuple[str, str, str]], dict]:
    """Get current cards from database."""
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    current_cards = set()
    for card_set in data["sets"]:
        set_name = card_set["name"]
        for card in card_set["cards"]:
            current_cards.add((
                card.get("name", "").lower().strip(),
                set_name.lower().strip(),
                str(card.get("number", "")).lower().strip()
            ))
    
    return current_cards, data


def fetch_cardcodex_pokemon_data() -> List[Dict]:
    """Fetch Pokémon data from CardCodex."""
    print("🔍 Fetching Pokémon list from CardCodex...")
    
    all_cards = []
    
    # Generations to scrape
    generations = [
        ("", "Gen I"),
        ("?gen=generation-ii", "Gen II"),
        ("?gen=generation-iii", "Gen III"),
        ("?gen=generation-iv", "Gen IV"),
        ("?gen=generation-v", "Gen V"),
        ("?gen=generation-vi", "Gen VI"),
        ("?gen=generation-vii", "Gen VII"),
        ("?gen=generation-viii", "Gen VIII"),
        ("?gen=generation-ix", "Gen IX"),
    ]
    
    for gen_param, gen_name in generations:
        print(f"\n  📍 Scraping {gen_name}...")
        
        try:
            url = f"{BASE_URL}/pokemon/card-list/{gen_param}"
            
            response = requests.get(url, headers=HEADERS, timeout=20)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Find all Pokemon card links
            pokemon_links = soup.find_all("a", class_="pokemon-link")
            if not pokemon_links:
                # Try alternative selector
                pokemon_links = soup.find_all("a", href=lambda x: x and "/pokemon/card-list/" in x)
            
            print(f"    Found {len(pokemon_links)} Pokémon")
            
            for idx, link in enumerate(pokemon_links[:50]):  # Limit to prevent timeout
                pokemon_url = link.get("href")
                pokemon_name = link.get_text(strip=True)
                
                if not pokemon_url:
                    continue
                
                if not pokemon_url.startswith("http"):
                    pokemon_url = f"{BASE_URL}{pokemon_url}"
                
                try:
                    print(f"      [{idx+1}] Fetching {pokemon_name}...", end="", flush=True)
                    
                    poke_response = requests.get(pokemon_url, headers=HEADERS, timeout=15)
                    poke_response.raise_for_status()
                    
                    poke_soup = BeautifulSoup(poke_response.text, "html.parser")
                    
                    # Find card table rows
                    card_rows = poke_soup.find_all("tr")
                    card_count = 0
                    
                    for row in card_rows:
                        tds = row.find_all("td")
                        if len(tds) >= 3:
                            try:
                                # Extract card info
                                card_name_elem = tds[0]
                                set_elem = tds[1]
                                num_elem = tds[2]
                                rarity_elem = tds[3] if len(tds) > 3 else None
                                
                                card_name = card_name_elem.get_text(strip=True)
                                set_name = set_elem.get_text(strip=True)
                                card_number = num_elem.get_text(strip=True)
                                rarity = rarity_elem.get_text(strip=True) if rarity_elem else "Unknown"
                                
                                # Try to get image
                                img_elem = row.find("img", class_="card-image")
                                image_url = img_elem.get("src") if img_elem else None
                                
                                if card_name and set_name and card_number:
                                    card_data = {
                                        "id": f"cardcodex-{set_name.lower().replace(' ', '-')}-{card_number}",
                                        "name": card_name,
                                        "set_name": set_name,
                                        "number": card_number,
                                        "rarity": rarity,
                                        "image_url": image_url,
                                        "pull_rate": None,
                                    }
                                    all_cards.append(card_data)
                                    card_count += 1
                            except Exception as e:
                                continue
                    
                    print(f" ✅ ({card_count} cards)")
                    time.sleep(0.5)
                    
                except requests.RequestException as e:
                    print(f" ⚠️  Error: {str(e)[:50]}")
                    time.sleep(1)
        
        except requests.RequestException as e:
            print(f"    ❌ Failed to fetch {gen_name}: {e}")
    
    return all_cards


def scrape_all_cardcodex() -> List[Dict]:
    """
    Fallback: Scrape CardCodex by directly hitting their data endpoints.
    """
    print("🔍 Attempting alternative CardCodex scrape method...")
    
    all_cards = []
    page = 1
    per_page = 100
    
    while page <= 50:  # Safety limit
        try:
            print(f"  Fetching page {page}...", end="", flush=True)
            
            # Try to hit an API endpoint or search
            url = f"{BASE_URL}/pokemon/card-list/"
            params = {
                "paged": page,
                "posts_per_page": per_page,
            }
            
            response = requests.get(url, params=params, headers=HEADERS, timeout=15)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Look for card data in page
            card_elements = soup.find_all("div", class_="card-item")
            if not card_elements:
                print(" ✅ Done!")
                break
            
            print(f" ✅ ({len(card_elements)} items)")
            page += 1
            time.sleep(1)
            
        except Exception as e:
            print(f" ⚠️  Error: {e}")
            break
    
    return all_cards


def add_new_cards():
    """Add new cards from CardCodex to database."""
    print("=" * 60)
    print("🎮 CardCodex Card Scraper")
    print("=" * 60)
    
    # Get current cards
    current_cards, current_data = get_current_cards()
    print(f"\n📊 Current database: {len(current_cards)} unique cards\n")
    
    # Fetch CardCodex cards
    cardcodex_cards = fetch_cardcodex_pokemon_data()
    
    if not cardcodex_cards:
        print("\n⚠️  Trying fallback method...")
        cardcodex_cards = scrape_all_cardcodex()
    
    print(f"\n📊 CardCodex scrape found: {len(cardcodex_cards)} cards")
    
    if not cardcodex_cards:
        print("❌ Could not fetch any cards from CardCodex")
        return 0
    
    # Find new cards
    new_cards = []
    duplicates = 0
    
    for card in cardcodex_cards:
        card_key = (
            card.get("name", "").lower().strip(),
            card.get("set_name", "").lower().strip(),
            str(card.get("number", "")).lower().strip()
        )
        
        if card_key not in current_cards:
            new_cards.append(card)
        else:
            duplicates += 1
    
    print(f"✅ New cards found: {len(new_cards)}")
    print(f"⏭️  Duplicates (already in DB): {duplicates}\n")
    
    if not new_cards:
        print("🎉 Database is already up to date!")
        return 0
    
    # Add new cards
    added_count = 0
    new_sets_count = 0
    
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        
        # Find or create set
        set_found = False
        for existing_set in current_data["sets"]:
            if existing_set["name"].lower() == set_name.lower():
                existing_set["cards"].append(card)
                set_found = True
                added_count += 1
                break
        
        if not set_found:
            new_set = {
                "slug": set_name.lower().replace(" ", "-").replace(":", "").replace("/", "-"),
                "name": set_name,
                "cards": [card],
            }
            current_data["sets"].append(new_set)
            added_count += 1
            new_sets_count += 1
    
    # Update metadata
    total_cards = sum(len(s["cards"]) for s in current_data["sets"])
    current_data["source"]["card_count"] = total_cards
    
    # Save
    print(f"💾 Saving updated database...")
    with open(DATA_PATH, "w") as f:
        json.dump(current_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 60)
    print(f"✨ Update Complete!")
    print(f"=" * 60)
    print(f"📊 Database Statistics:")
    print(f"  • Total sets: {len(current_data['sets'])}")
    print(f"  • Total cards: {total_cards}")
    print(f"  • New cards added: {len(new_cards)}")
    print(f"  • New sets created: {new_sets_count}")
    
    return len(new_cards)


if __name__ == "__main__":
    try:
        new_count = add_new_cards()
        exit(0 if new_count >= 0 else 1)
    except Exception as e:
        print(f"\n❌ Fatal Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
