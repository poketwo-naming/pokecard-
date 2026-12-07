#!/usr/bin/env python3
"""
Scrape card images from CardCodex (cardcodex.com) and add to database.
Uses Selenium to handle JavaScript-rendered pages.
"""

import json
import time
from pathlib import Path
from typing import Dict, List, Optional
import logging

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.options import Options
except ImportError:
    print("Installing Selenium...")
    import subprocess
    subprocess.check_call(["pip", "install", "selenium", "webdriver-manager"])
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.options import Options

DATA_PATH = Path(__file__).with_name("drop_cards.json")
BASE_URL = "https://cardcodex.com"
POKEMON_LIST_URL = f"{BASE_URL}/pokemon/card-list"

logging.basicConfig(level=logging.WARNING)


def setup_driver():
    """Setup Selenium Chrome driver."""
    chrome_options = Options()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    
    try:
        from webdriver_manager.chrome import ChromeDriverManager
        from selenium.webdriver.chrome.service import Service
        service = Service(ChromeDriverManager().install())
        return webdriver.Chrome(service=service, options=chrome_options)
    except:
        return webdriver.Chrome(options=chrome_options)


def scrape_cardcodex_images():
    """Scrape card images from CardCodex."""
    print("🔍 Scraping CardCodex for card images...")
    
    driver = None
    all_cards = []
    
    try:
        driver = setup_driver()
        
        # List of generations to scrape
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
            url = f"{POKEMON_LIST_URL}/{gen_param}"
            
            driver.get(url)
            
            # Wait for page to load
            try:
                WebDriverWait(driver, 10).until(
                    EC.presence_of_all_elements_located((By.CLASS_NAME, "pokemon-card"))
                )
            except:
                print(f"    ⚠️  Timeout loading {gen_name}")
                continue
            
            # Get all Pokemon links
            pokemon_links = driver.find_elements(By.CSS_SELECTOR, "a[href*='/pokemon/card-list/']")
            print(f"    Found {len(pokemon_links)} Pokémon")
            
            # Only process first 50 per generation to avoid timeouts
            for idx, link in enumerate(pokemon_links[:50]):
                try:
                    pokemon_name = link.text.strip()
                    pokemon_url = link.get_attribute("href")
                    
                    if not pokemon_url or not pokemon_name or pokemon_name in ["Pokédex", "Scan a card"]:
                        continue
                    
                    print(f"      [{idx+1}] {pokemon_name}...", end="", flush=True)
                    
                    # Open Pokemon page
                    driver.get(pokemon_url)
                    time.sleep(1)
                    
                    # Get all card rows/items
                    try:
                        card_elements = driver.find_elements(By.CLASS_NAME, "card-item")
                        if not card_elements:
                            card_elements = driver.find_elements(By.CLASS_NAME, "pokemon-card-item")
                        
                        cards_in_pokemon = 0
                        
                        for card_elem in card_elements:
                            try:
                                # Get card image
                                img = card_elem.find_element(By.TAG_NAME, "img")
                                image_url = img.get_attribute("src") or img.get_attribute("data-src")
                                
                                if not image_url:
                                    continue
                                
                                # Make absolute URL
                                if image_url and not image_url.startswith("http"):
                                    image_url = f"{BASE_URL}{image_url}"
                                
                                # Try to get card info from the element
                                card_name = ""
                                card_number = ""
                                set_name = ""
                                rarity = ""
                                
                                # Try different selectors
                                try:
                                    card_name_elem = card_elem.find_element(By.CLASS_NAME, "card-name")
                                    card_name = card_name_elem.text.strip()
                                except:
                                    card_name = pokemon_name
                                
                                try:
                                    card_number_elem = card_elem.find_element(By.CLASS_NAME, "card-number")
                                    card_number = card_number_elem.text.strip()
                                except:
                                    pass
                                
                                try:
                                    set_name_elem = card_elem.find_element(By.CLASS_NAME, "set-name")
                                    set_name = set_name_elem.text.strip()
                                except:
                                    pass
                                
                                try:
                                    rarity_elem = card_elem.find_element(By.CLASS_NAME, "rarity")
                                    rarity = rarity_elem.text.strip()
                                except:
                                    pass
                                
                                if card_name and image_url:
                                    all_cards.append({
                                        "name": card_name,
                                        "number": card_number,
                                        "set_name": set_name,
                                        "rarity": rarity,
                                        "image_url": image_url,
                                    })
                                    cards_in_pokemon += 1
                            except:
                                continue
                        
                        print(f" ✅ ({cards_in_pokemon} cards)")
                    except:
                        print(f" ⚠️  No cards found")
                    
                    time.sleep(0.5)
                    
                except Exception as e:
                    print(f" ❌ Error: {str(e)[:30]}")
                    continue
            
            time.sleep(1)
    
    finally:
        if driver:
            driver.quit()
    
    return all_cards


def match_and_update_cardcodex_images():
    """Match CardCodex cards with database and update images."""
    print("=" * 70)
    print("🖼️  CardCodex Image Scraper")
    print("=" * 70)
    
    # Load database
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
    
    # Scrape CardCodex
    cardcodex_cards = scrape_cardcodex_images()
    
    if not cardcodex_cards:
        print("\n❌ Failed to scrape images from CardCodex")
        return 0
    
    print(f"\n📥 Scraped {len(cardcodex_cards)} cards from CardCodex\n")
    
    # Build lookup index from CardCodex
    cardcodex_index = {}
    for card in cardcodex_cards:
        key = (
            card["name"].lower().strip(),
            card["set_name"].lower().strip(),
            str(card["number"]).lower().strip()
        )
        if card["image_url"]:
            cardcodex_index[key] = card["image_url"]
    
    print(f"📊 CardCodex index: {len(cardcodex_index)} cards with images\n")
    
    # Try to match and update
    updated = 0
    
    print("🔗 Matching cards and updating images...\n")
    
    for set_idx, card_set in enumerate(db_data["sets"]):
        set_name = card_set["name"]
        
        for card_idx, card in enumerate(card_set["cards"]):
            # Skip if already has image
            if card.get("image_url"):
                continue
            
            card_name = card.get("name", "")
            card_number = str(card.get("number", ""))
            
            # Try to find in CardCodex index
            key = (card_name.lower().strip(), set_name.lower().strip(), card_number.lower().strip())
            
            if key in cardcodex_index:
                card["image_url"] = cardcodex_index[key]
                updated += 1
                if updated % 50 == 0:
                    print(f"  ✅ {updated} cards updated...")
    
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
    if missing_before > 0:
        print(f"   • Progress: {((missing_before - missing_after) / missing_before * 100):.1f}%")
    
    return updated


if __name__ == "__main__":
    try:
        result = match_and_update_cardcodex_images()
        exit(0)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
