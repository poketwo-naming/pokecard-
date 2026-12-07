#!/usr/bin/env python3
"""
Scrape CardCodex images using Selenium with proper batching and error handling.
"""

import json
import time
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

DATA_PATH = Path(__file__).with_name("drop_cards.json")

# Map database set names to CardCodex URLs
SET_URL_MAP = {
    "Scarlet-and-Violet": "sv",
    "Paldea-Evolved": "sv04pt5",
    "Surging-Sparks": "sv05",
    "Paradox-Rift": "sv04",
    "Fusion-Strike": "swsh09",
    "SWSH-Black-Star-Promos": "black-star-promos-sv",
    "Ascended-Heroes": "sv03pt5",
    "Cosmic-Eclipse": "swsh04pt5",
    "Unified-Minds": "swsh04",
    "151": "sv03pt5",
}


def setup_driver():
    """Setup Selenium WebDriver."""
    from webdriver_manager.chrome import ChromeDriverManager
    from selenium.webdriver.chrome.service import Service
    
    options = webdriver.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--start-maximized")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
    
    try:
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        return driver
    except Exception as e:
        print(f"❌ Failed to setup Chrome WebDriver: {e}")
        return None


def fetch_cardcodex_image_selenium(driver, card_name: str, set_url: str) -> str:
    """Fetch card image URL from CardCodex using Selenium."""
    try:
        # Construct URL
        card_name_slug = card_name.lower().replace(" ", "-").replace("'", "")
        url = f"https://www.cardcodex.com/en/card/{set_url}/{card_name_slug}"
        
        driver.get(url)
        
        # Wait for card image to load
        wait = WebDriverWait(driver, 10)
        img_element = wait.until(
            EC.presence_of_all_elements_located((By.CSS_SELECTOR, "img[src*='card']"))
        )
        
        # Get the main card image
        for img in driver.find_elements(By.CSS_SELECTOR, "img"):
            src = img.get_attribute("src")
            if src and ("card" in src or "image" in src) and ("cardcodex" in src or "amazonaws" in src or "cdn" in src):
                # Make absolute URL if needed
                if src.startswith("/"):
                    src = "https://www.cardcodex.com" + src
                elif not src.startswith("http"):
                    src = "https://www.cardcodex.com/" + src
                return src
        
    except TimeoutException:
        pass
    except Exception as e:
        pass
    
    return None


def populate_from_cardcodex_selenium():
    """Populate missing images from CardCodex using Selenium."""
    print("=" * 70)
    print("🖼️  Card Image Populator (CardCodex Selenium)")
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
    
    # Setup driver
    driver = setup_driver()
    if not driver:
        print("❌ Could not initialize WebDriver")
        return 0
    
    updated = 0
    failed_sets = set()
    
    print("🔗 Fetching from CardCodex (Selenium)...\n")
    
    try:
        for set_idx, card_set in enumerate(db_data["sets"]):
            set_name = card_set.get("name", "")
            set_url = SET_URL_MAP.get(set_name, set_name.lower().replace(" ", "-"))
            
            cards_missing_in_set = sum(1 for c in card_set["cards"] if not c.get("image_url"))
            
            if cards_missing_in_set == 0:
                continue
            
            print(f"  📦 {set_name} ({cards_missing_in_set} missing)...", end="", flush=True)
            set_updated = 0
            
            for card_idx, card in enumerate(card_set["cards"]):
                if card.get("image_url"):
                    continue
                
                card_name = card.get("name", "")
                
                image_url = fetch_cardcodex_image_selenium(driver, card_name, set_url)
                
                if image_url:
                    card["image_url"] = image_url
                    updated += 1
                    set_updated += 1
                
                # Rate limiting
                time.sleep(0.5)
            
            if set_updated == 0:
                failed_sets.add(set_name)
                print(f" ❌")
            else:
                print(f" ✅ (+{set_updated})")
    
    finally:
        driver.quit()
    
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
        print(f"   • Progress: {((missing_before - missing_after) / missing_before * 100):.1f}%")
    
    if failed_sets:
        print(f"\n⚠️  Failed sets ({len(failed_sets)}):")
        for name in sorted(failed_sets)[:10]:
            print(f"   • {name}")
    
    return updated


if __name__ == "__main__":
    try:
        result = populate_from_cardcodex_selenium()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
