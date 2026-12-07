#!/usr/bin/env python3
"""
Scrape Pokémon cards from CardCodex and add missing ones to the database.
"""

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://cardcodex.com"
POKEMON_LIST_URL = f"{BASE_URL}/pokemon/card-list/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_page(url: str, retries: int = 3) -> str | None:
    """Fetch a page with retries."""
    for attempt in range(retries):
        try:
            response = requests.get(url, headers=HEADERS, timeout=10)
            response.raise_for_status()
            return response.text
        except requests.RequestException as e:
            print(f"  Attempt {attempt + 1}/{retries} failed: {e}")
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    return None


def scrape_pokemon_cards() -> list[dict[str, Any]]:
    """Scrape all Pokémon cards from CardCodex."""
    cards = []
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
        print(f"\n📥 Scraping {gen_name}...")
        url = f"{POKEMON_LIST_URL}{gen_param}"

        html = fetch_page(url)
        if not html:
            print(f"  ❌ Failed to fetch {gen_name}")
            continue

        soup = BeautifulSoup(html, "html.parser")

        # Find all Pokemon links with card info
        pokemon_links = soup.find_all("a", class_="pokemon-name")
        print(f"  Found {len(pokemon_links)} Pokémon")

        for link in pokemon_links:
            pokemon_name = link.get_text(strip=True)
            pokemon_url = urljoin(BASE_URL, link.get("href"))

            # Fetch individual Pokémon page to get all card variants
            pokemon_html = fetch_page(pokemon_url)
            if not pokemon_html:
                continue

            pokemon_soup = BeautifulSoup(pokemon_html, "html.parser")

            # Find all card entries for this Pokémon
            card_rows = pokemon_soup.find_all("tr", class_="card-row")
            for row in card_rows:
                try:
                    # Extract card info
                    cols = row.find_all("td")
                    if len(cols) < 4:
                        continue

                    card_name = cols[0].get_text(strip=True)
                    set_name = cols[1].get_text(strip=True)
                    card_number = cols[2].get_text(strip=True)
                    rarity = cols[3].get_text(strip=True) if len(cols) > 3 else "Unknown"

                    # Try to find image
                    img = row.find("img", class_="card-image")
                    image_url = img.get("src") if img else None
                    if image_url and not image_url.startswith("http"):
                        image_url = urljoin(BASE_URL, image_url)

                    card = {
                        "name": card_name,
                        "set_name": set_name,
                        "number": card_number,
                        "rarity": rarity,
                        "image_url": image_url,
                        "pull_rate": None,
                        "id": f"cardcodex-{set_name.lower().replace(' ', '-')}-{card_number}",
                    }
                    cards.append(card)
                except Exception as e:
                    print(f"    Error parsing card: {e}")
                    continue

            time.sleep(0.5)  # Rate limiting

    return cards


def add_cards_to_database():
    """Add scraped cards to the database."""
    print("📥 Scraping CardCodex for cards...")
    scraped_cards = scrape_pokemon_cards()
    print(f"\n✅ Scraped {len(scraped_cards)} cards from CardCodex")

    if not scraped_cards:
        print("❌ No cards scraped")
        return

    # Load current database
    print(f"\nLoading {DATA_PATH}...")
    with open(DATA_PATH, "r") as f:
        current_data = json.load(f)

    # Get current card IDs
    current_card_ids = set()
    current_sets = {}
    for card_set in current_data["sets"]:
        set_name = card_set["name"]
        current_sets[set_name] = card_set
        for card in card_set["cards"]:
            current_card_ids.add(card.get("id", ""))

    print(f"Current database: {len(current_data['sets'])} sets, {len(current_card_ids)} cards")

    # Find new cards
    new_cards = []
    duplicate_cards = []
    
    for card in scraped_cards:
        card_id = card.get("id", "")
        card_name = card.get("name", "")
        set_name = card.get("set_name", "")
        
        # Check if card already exists
        if card_id in current_card_ids:
            duplicate_cards.append(card)
            continue
            
        # Also check by name + set + number combination
        exists = False
        if set_name in current_sets:
            for existing_card in current_sets[set_name]["cards"]:
                if (existing_card.get("name") == card_name and
                    existing_card.get("number") == card.get("number")):
                    exists = True
                    break
        
        if not exists:
            new_cards.append(card)

    print(f"\nNew cards to add: {len(new_cards)}")
    print(f"Duplicate cards: {len(duplicate_cards)}")

    # Add new cards to sets
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        
        if set_name in current_sets:
            current_sets[set_name]["cards"].append(card)
        else:
            # Create new set
            new_set = {
                "slug": set_name.lower().replace(" ", "-"),
                "name": set_name,
                "cards": [card],
            }
            current_data["sets"].append(new_set)

    # Update metadata
    total_cards = sum(len(s["cards"]) for s in current_data["sets"])
    current_data["source"]["card_count"] = total_cards
    current_data["source"]["retrieved_at"] = time.strftime(
        "%Y-%m-%dT%H:%M:%S.000000+00:00"
    )

    print(f"\n📊 Database Summary:")
    print(f"  - Total sets: {len(current_data['sets'])}")
    print(f"  - Total cards: {total_cards}")
    print(f"  - New cards added: {len(new_cards)}")

    # Save updated database
    print(f"\nSaving to {DATA_PATH}...")
    with open(DATA_PATH, "w") as f:
        json.dump(current_data, f, indent=2, ensure_ascii=False)
    print("✅ Database saved!")


if __name__ == "__main__":
    try:
        add_cards_to_database()
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
