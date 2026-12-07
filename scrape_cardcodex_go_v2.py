#!/usr/bin/env python3
"""
Scrape GO set cards from CardCodex - simple version that extracts from rendered HTML.
"""

import json
import asyncio
from pathlib import Path
from bs4 import BeautifulSoup

try:
    from playwright.async_api import async_playwright
except:
    import subprocess
    subprocess.run(["pip", "install", "playwright", "-q"], check=True)
    from playwright.async_api import async_playwright

DATA_PATH = Path(__file__).with_name("drop_cards.json")


async def scrape_cardcodex_go():
    """Scrape GO set images from CardCodex."""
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
    
    if not missing_cards:
        print("✅ All GO cards have images")
        return 0
    
    updated = 0
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            print(f"\n🔗 Loading CardCodex GO set page...")
            
            # Navigate to GO set
            url = "https://cardcodex.com/pokemon/sword-shield/pokemon-go/"
            await page.goto(url, wait_until="networkidle", timeout=60000)
            
            print(f"✅ Page loaded, waiting for rendering...")
            
            # Wait for any card-related content
            await page.wait_for_timeout(5000)  # Wait 5 seconds for JS to render
            
            # Get the rendered HTML
            content = await page.content()
            
            # Parse with BeautifulSoup
            soup = BeautifulSoup(content, "html.parser")
            
            print(f"🔍 Parsing HTML...")
            
            # Look for all images that might be cards
            all_imgs = soup.find_all("img")
            print(f"   Found {len(all_imgs)} images total")
            
            # Look for card-related images and links
            # CardCodex usually has specific structures
            image_map = {}
            
            # Try to find images with alt text or data attributes
            for img in all_imgs:
                try:
                    alt_text = img.get("alt", "").strip()
                    title = img.get("title", "").strip()
                    src = img.get("src", "").strip()
                    
                    if not src or not src.startswith("http"):
                        if src and src.startswith("/"):
                            src = "https://www.cardcodex.com" + src
                        elif src:
                            src = "https://www.cardcodex.com/" + src
                        else:
                            continue
                    
                    # Check if this might be a card image
                    card_name = alt_text or title
                    if not card_name:
                        continue
                    
                    card_name = card_name.strip()
                    
                    # Match with missing cards
                    for missing_name in missing_cards.keys():
                        if missing_name.lower() in card_name.lower() or card_name.lower() in missing_name.lower():
                            if card_name not in [m for m in image_map.keys()] or len(src) > 50:
                                image_map[card_name] = src
                                print(f"  ✅ {card_name}: {src[:70]}...")
                                break
                
                except Exception as e:
                    continue
            
            print(f"\n💾 Found {len(image_map)} card images")
            
            # Apply found images to database
            for card_name_found, url in image_map.items():
                for missing_name in missing_cards.keys():
                    if missing_name.lower() == card_name_found.lower():
                        missing_cards[missing_name]["image_url"] = url
                        updated += 1
                        break
        
        except Exception as e:
            print(f"❌ Error during scraping: {e}")
            import traceback
            traceback.print_exc()
        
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
    print(f"   • Missing before: {len(missing_cards)}")
    print(f"   • Updated: {updated}")
    print(f"   • Missing after: {missing_after}")
    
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
