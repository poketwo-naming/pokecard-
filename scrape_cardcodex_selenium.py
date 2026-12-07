#!/usr/bin/env python3
"""
Scrape Pokémon cards from CardCodex using Selenium for JavaScript rendering.
"""

import json
import time
from pathlib import Path
from typing import Any

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.options import Options
except ImportError:
    print("Selenium not installed. Installing...")
    import subprocess
    subprocess.check_call(["pip", "install", "selenium", "webdriver-manager"])
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.options import Options

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://cardcodex.com"


def scrape_cardcodex_with_selenium() -> list[dict[str, Any]]:
    """Scrape CardCodex using Selenium."""
    cards = []
    
    # Setup Chrome options
    chrome_options = Options()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    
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
    
    driver = None
    try:
        from webdriver_manager.chrome import ChromeDriverManager
        from selenium.webdriver.chrome.service import Service
        
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=chrome_options)
    except:
        print("Using default ChromeDriver...")
        driver = webdriver.Chrome(options=chrome_options)
    
    try:
        for gen_param, gen_name in generations:
            print(f"\n📥 Scraping {gen_name}...")
            url = f"{BASE_URL}/pokemon/card-list/{gen_param}"
            
            driver.get(url)
            
            # Wait for content to load
            try:
                WebDriverWait(driver, 10).until(
                    EC.presence_of_all_elements_located((By.CLASS_NAME, "pokemon-card"))
                )
            except:
                print(f"  ⚠️  Timeout waiting for content")
                continue
            
            # Get all Pokemon links
            pokemon_links = driver.find_elements(By.CSS_SELECTOR, "a[href*='/pokemon/card-list/']")
            print(f"  Found {len(pokemon_links)} Pokémon")
            
            for i, link in enumerate(pokemon_links[:10]):  # Limit to 10 per gen for testing
                try:
                    pokemon_name = link.text.strip()
                    pokemon_url = link.get_attribute("href")
                    
                    if not pokemon_url or not pokemon_name:
                        continue
                    
                    print(f"    {i+1}. Fetching {pokemon_name}...", end="", flush=True)
                    
                    # Open Pokemon page
                    driver.get(pokemon_url)
                    time.sleep(1)
                    
                    # Get all card rows
                    try:
                        card_elements = driver.find_elements(By.CLASS_NAME, "card-row")
                        for card_elem in card_elements:
                            try:
                                cols = card_elem.find_elements(By.TAG_NAME, "td")
                                if len(cols) < 3:
                                    continue
                                
                                card_name = cols[0].text.strip()
                                set_name = cols[1].text.strip() if len(cols) > 1 else "Unknown"
                                card_number = cols[2].text.strip() if len(cols) > 2 else "0"
                                rarity = cols[3].text.strip() if len(cols) > 3 else "Unknown"
                                
                                card = {
                                    "id": f"cardcodex-{set_name.lower().replace(' ', '-')}-{card_number}",
                                    "name": card_name,
                                    "set_name": set_name,
                                    "number": card_number,
                                    "rarity": rarity,
                                    "image_url": None,
                                    "pull_rate": None,
                                }
                                cards.append(card)
                            except:
                                continue
                        
                        print(f" ✅ ({len(card_elements)} cards)")
                    except:
                        print(f" ⚠️  No cards found")
                        
                except Exception as e:
                    print(f" ❌ Error: {e}")
                    continue
                
                time.sleep(0.5)
    
    finally:
        if driver:
            driver.quit()
    
    return cards


def add_cards_to_database():
    """Add scraped cards to database."""
    print("📥 Starting CardCodex scraper with Selenium...")
    scraped_cards = scrape_cardcodex_with_selenium()
    print(f"\n✅ Scraped {len(scraped_cards)} cards from CardCodex")
    
    if not scraped_cards:
        print("No new cards found")
        return
    
    # Load database
    with open(DATA_PATH, "r") as f:
        current_data = json.load(f)
    
    # Get current cards
    current_card_ids = set()
    current_sets = {}
    for card_set in current_data["sets"]:
        set_name = card_set["name"]
        current_sets[set_name] = card_set
        for card in card_set["cards"]:
            current_card_ids.add(card.get("id", ""))
    
    print(f"Current: {len(current_data['sets'])} sets")
    
    # Find new cards
    new_cards = []
    for card in scraped_cards:
        if card.get("id", "") not in current_card_ids:
            new_cards.append(card)
    
    print(f"New cards: {len(new_cards)}")
    
    # Add to database
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        if set_name in current_sets:
            current_sets[set_name]["cards"].append(card)
        else:
            current_data["sets"].append({
                "slug": set_name.lower().replace(" ", "-"),
                "name": set_name,
                "cards": [card],
            })
    
    # Update metadata
    total = sum(len(s["cards"]) for s in current_data["sets"])
    current_data["source"]["card_count"] = total
    
    # Save
    with open(DATA_PATH, "w") as f:
        json.dump(current_data, f, indent=2, ensure_ascii=False)
    
    print(f"✅ Saved! Total cards: {total}")


if __name__ == "__main__":
    add_cards_to_database()
