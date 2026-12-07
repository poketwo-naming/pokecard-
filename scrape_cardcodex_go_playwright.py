#!/usr/bin/env python3
"""
Scrape GO set cards from CardCodex using Playwright.
"""

import json
import asyncio
from pathlib import Path
from bs4 import BeautifulSoup

try:
    from playwright.async_api import async_playwright
except:
    print("Installing playwright...")
    import subprocess
    subprocess.run(["pip", "install", "playwright", "-q"], check=True)
    from playwright.async_api import async_playwright

DATA_PATH = Path(__file__).with_name("drop_cards.json")


async def scrape_cardcodex_go():
    """Scrape GO set images from CardCodex using Playwright."""
    print("=" * 70)
    print("🖼️  GO Set Image Populator (Playwright)")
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
    print(f"   Cards: {', '.join(sorted(missing_cards.keys())[:5])}...")
    
    if not missing_cards:
        print("✅ All GO cards have images")
        return 0
    
    updated = 0
    
    async with async_playwright() as p:
        # Launch browser
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            print(f"\n🔗 Loading CardCodex GO set page...")
            
            # Navigate to GO set
            url = "https://cardcodex.com/pokemon/sword-shield/pokemon-go/"
            await page.goto(url, wait_until="networkidle", timeout=30000)
            
            print(f"✅ Page loaded")
            
            # Wait for content to render
            await page.wait_for_selector("a[href*='/card/'], .card-link, [data-card]", timeout=10000)
            
            # Get page content
            content = await page.content()
            
            # Parse with BeautifulSoup
            soup = BeautifulSoup(content, "html.parser")
            
            # Look for card links
            card_links = soup.find_all("a", href=lambda x: x and "/card/" in str(x))
            print(f"🔍 Found {len(card_links)} card links on page")
            
            # Extract images from cards
            image_map = {}
            
            for link in card_links:
                try:
                    # Get card name from link text or title
                    card_name = link.get("title") or link.text.strip()
                    if not card_name:
                        continue
                    
                    card_name = card_name.strip()
                    
                    # Look for image in link or nearby
                    img = link.find("img")
                    if not img:
                        # Try to get from sibling
                        img = link.find_next("img")
                    
                    if img:
                        img_url = img.get("src")
                        if img_url:
                            # Make absolute URL
                            if img_url.startswith("/"):
                                img_url = "https://www.cardcodex.com" + img_url
                            elif not img_url.startswith("http"):
                                img_url = "https://www.cardcodex.com/" + img_url
                            
                            # Match with missing cards (case-insensitive)
                            for missing_name in missing_cards.keys():
                                if missing_name.lower() == card_name.lower():
                                    image_map[missing_name] = img_url
                                    print(f"  ✅ {missing_name}: {img_url[:60]}...")
                                    break
                
                except Exception as e:
                    continue
            
            print(f"\n💾 Matched {len(image_map)} cards")
            
            # Apply found images
            for card_name, url in image_map.items():
                if card_name in missing_cards:
                    missing_cards[card_name]["image_url"] = url
                    updated += 1
        
        except Exception as e:
            print(f"❌ Error during scraping: {e}")
        
        finally:
            await browser.close()
    
    # Save
    if updated > 0:
        print(f"\n💾 Saving {updated} new GO set images...")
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
        result = asyncio.run(scrape_cardcodex_go())
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
