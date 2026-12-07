#!/usr/bin/env python3
"""
Scrape GO set cards from CardCodex using Selenium.
Specifically targets: https://cardcodex.com/pokemon/sword-shield/pokemon-go/
"""

import json
import time
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager

DATA_PATH = Path(__file__).with_name("drop_cards.json")


def setup_driver():
    """Setup Selenium WebDriver with headless mode."""
    options = webdriver.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--headless=new")  # Use new headless mode
    options.add_argument("--disable-gpu")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
    
    try:
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        return driver
    except Exception as e:
        print(f"❌ Failed to setup Chrome WebDriver: {e}")
        return None


def scrape_cardcodex_set(driver, set_url: str, card_names: set) -> dict:
    """
    Scrape card images from a CardCodex set page.
    Returns mapping of card_name -> image_url
    """
    results = {}
    
    try:
        print(f"  Loading {set_url}...")
        driver.get(set_url)
        
        # Wait for cards to load
        wait = WebDriverWait(driver, 20)
        
        # Wait for card containers to appear
        try:
            wait.until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-card-name], .card-item, .card-link")))
        except TimeoutException:
            print(f"    ⚠️  Timeout waiting for cards to load")
            return results
        
        # Give page time to fully render
        time.sleep(3)
        
        # Look for card links and images
        # CardCodex typically has cards in a grid with specific structures
        card_elements = driver.find_elements(By.CSS_SELECTOR, "a[href*='/card/'], [data-card-name]")
        
        print(f"    Found {len(card_elements)} card elements")
        
        for elem in card_elements:
            try:
                # Try to get card name from various attributes
                name = None
                url = None
                
                # Try data attributes
                name = elem.get_attribute("data-card-name")
                if not name:
                    name = elem.get_attribute("title")
                if not name:
                    name = elem.text.strip()
                
                # Try to get image URL
                img = elem.find_element(By.TAG_NAME, "img") if elem.tag_name != "img" else elem
                if img:
                    url = img.get_attribute("src")
                    if url and url.startswith("/"):
                        url = "https://www.cardcodex.com" + url
                    elif url and not url.startswith("http"):
                        url = "https://www.cardcodex.com/" + url
                
                # Also try the link href
                if not url and elem.tag_name == "a":
                    href = elem.get_attribute("href")
                    if href and "/card/" in href:
                        url = "https://www.cardcodex.com" + href if href.startswith("/") else href
                
                if name and url and name.lower() in {n.lower() for n in card_names}:
                    # Match by lowercase name
                    for original_name in card_names:
                        if original_name.lower() == name.lower():
                            results[original_name] = url
                            print(f"    ✅ {original_name}")
                            break
            
            except Exception as e:
                continue
    
    except Exception as e:
        print(f"    ❌ Error: {e}")
    
    return results


def populate_from_cardcodex_go():
    """Populate GO set images from CardCodex."""
    print("=" * 70)
    print("🖼️  GO Set Image Populator (CardCodex Selenium)")
    print("=" * 70)
    
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    # Find GO set and collect missing card names
    go_set = None
    missing_cards = {}
    
    for s in db_data["sets"]:
        if s.get("name") == "GO":
            go_set = s
            for card in s["cards"]:
                if not card.get("image_url"):
                    missing_cards[card.get("name")] = card
            break
    
    if not go_set:
        print("❌ GO set not found in database")
        return 0
    
    print(f"\n📦 GO Set: {len(missing_cards)} missing images")
    
    if not missing_cards:
        print("✅ All GO cards have images")
        return 0
    
    # Setup driver
    driver = setup_driver()
    if not driver:
        return 0
    
    updated = 0
    
    try:
        # Scrape GO set from CardCodex
        # The URL provided by user
        set_url = "https://cardcodex.com/pokemon/sword-shield/pokemon-go/"
        
        print(f"\n🔗 Scraping CardCodex GO set...\n")
        
        image_map = scrape_cardcodex_set(driver, set_url, set(missing_cards.keys()))
        
        # Apply found images
        for card_name, card in missing_cards.items():
            if card_name in image_map:
                card["image_url"] = image_map[card_name]
                updated += 1
    
    finally:
        driver.quit()
    
    print(f"\n")
    
    # Save
    if updated > 0:
        print(f"💾 Saving with {updated} new GO set images...")
        with open(DATA_PATH, "w") as f:
            json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    # Count after
    missing_after = sum(1 for c in go_set["cards"] if not c.get("image_url"))
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Before: {len(missing_cards)} missing")
    print(f"   • Updated: {updated}")
    print(f"   • After: {missing_after} missing")
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_from_cardcodex_go()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
