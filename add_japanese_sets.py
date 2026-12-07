#!/usr/bin/env python3
"""
Add Japanese Pokémon TCG cards to database.
Scrapes from CardCodex Japanese sets using improved parsing.
"""

import json
import asyncio
import re
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

DATA_PATH = Path(__file__).with_name("drop_cards.json")


async def scrape_japanese_set_cards(page, set_url: str, set_name: str) -> list:
    """Scrape cards from a single Japanese set page."""
    cards = []
    
    try:
        await page.goto(set_url, wait_until="networkidle", timeout=40000)
        await page.wait_for_timeout(3000)
        
        # Get page content
        content = await page.content()
        soup = BeautifulSoup(content, 'html.parser')
        
        # Method 1: Look for data attributes in elements
        # CardCodex often stores card data in data-* attributes or data JSON
        script_tags = soup.find_all('script', type='application/json')
        for script in script_tags:
            try:
                json_data = json.loads(script.string)
                # Try to find card data in JSON
                if isinstance(json_data, list):
                    for item in json_data:
                        if isinstance(item, dict) and ('name' in item or 'title' in item):
                            card_name = item.get('name') or item.get('title')
                            image = item.get('image') or item.get('src') or item.get('thumbnail')
                            if card_name and image:
                                cards.append({
                                    'name': card_name,
                                    'image_url': image if image.startswith('http') else ('https://cardcodex.com' + image),
                                    'number': item.get('number') or ''
                                })
                elif isinstance(json_data, dict):
                    # Look for nested card arrays
                    for key, value in json_data.items():
                        if isinstance(value, list):
                            for item in value:
                                if isinstance(item, dict) and 'name' in item:
                                    image = item.get('image') or item.get('src')
                                    if image:
                                        cards.append({
                                            'name': item.get('name'),
                                            'image_url': image if image.startswith('http') else ('https://cardcodex.com' + image),
                                            'number': item.get('number') or ''
                                        })
            except:
                continue
        
        # Method 2: Parse visible card containers
        if not cards:
            # Look for elements with card images
            img_tags = soup.find_all('img', src=re.compile(r'\.(jpg|png|gif)', re.I))
            
            for img in img_tags:
                src = img.get('src', '')
                alt = img.get('alt', '')
                title = img.get('title', '')
                
                card_name = alt or title
                if card_name and ('card' in src.lower() or 'pokemon' in src.lower() or 'cardcodex' in src):
                    if not src.startswith('http'):
                        src = 'https://cardcodex.com' + src
                    
                    # Avoid duplicates
                    if not any(c['name'] == card_name for c in cards):
                        cards.append({
                            'name': card_name,
                            'image_url': src,
                            'number': ''
                        })
        
        return cards
    
    except Exception as e:
        print(f" ❌ ({str(e)[:40]})")
        return []


async def add_japanese_sets():
    """Add Japanese Pokémon TCG sets to database."""
    print("=" * 70)
    print("🇯🇵 Adding Japanese Pokémon TCG Cards")
    print("=" * 70)
    
    # Load database
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    # List of known Japanese set URLs from CardCodex
    japanese_sets_to_scrape = [
        ("https://cardcodex.com/pokemon/sword-shield/pokemon-go-ja/", "Pokemon GO (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/sword-and-shield-ja/", "Sword & Shield (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/vivid-voltage-ja/", "Vivid Voltage (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/shining-fates-ja/", "Shining Fates (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/battle-styles-ja/", "Battle Styles (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/chilling-reign-ja/", "Chilling Reign (Japanese)"),
        ("https://cardcodex.com/pokemon/sword-shield/evolving-skies-ja/", "Evolving Skies (Japanese)"),
        ("https://cardcodex.com/pokemon/scarlet-violet/scarlet-and-violet-ja/", "Scarlet & Violet (Japanese)"),
        ("https://cardcodex.com/pokemon/scarlet-violet/paldea-evolved-ja/", "Paldea Evolved (Japanese)"),
        ("https://cardcodex.com/pokemon/scarlet-violet/obsidian-flames-ja/", "Obsidian Flames (Japanese)"),
    ]
    
    total_cards_added = 0
    sets_added = 0
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            print(f"\n📥 Scraping {len(japanese_sets_to_scrape)} Japanese sets...\n")
            
            for set_url, set_name in japanese_sets_to_scrape:
                print(f"  {set_name}...", end="", flush=True)
                
                cards = await scrape_japanese_set_cards(page, set_url, set_name)
                
                if cards:
                    # Create database entry
                    db_set = {
                        'name': set_name,
                        'slug': set_name.lower().replace(' ', '-').replace("'", '').replace('&', 'and'),
                        'cards': []
                    }
                    
                    for idx, card in enumerate(cards):
                        db_card = {
                            'id': f"ja-{idx}",
                            'name': card['name'],
                            'set_name': set_name,
                            'number': card.get('number', str(idx + 1)),
                            'image_url': card['image_url'],
                            'rarity': '',
                            'pull_rate': None
                        }
                        db_set['cards'].append(db_card)
                    
                    db_data['sets'].append(db_set)
                    sets_added += 1
                    total_cards_added += len(cards)
                    print(f" ✅ ({len(cards)} cards)")
                else:
                    print(f" ⏭️ (0 cards)")
        
        finally:
            await browser.close()
    
    print(f"\n")
    
    # Save
    if total_cards_added > 0:
        print(f"💾 Saving {total_cards_added} Japanese cards in {sets_added} sets...")
        with open(DATA_PATH, "w") as f:
            json.dump(db_data, f, indent=2, ensure_ascii=False)
        
        # Verify
        total = sum(len(s['cards']) for s in db_data['sets'])
        print(f"   Total cards in database: {total:,}")
    
    print(f"\n" + "=" * 70)
    print(f"✅ COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Japanese sets added: {sets_added}")
    print(f"   • Japanese cards added: {total_cards_added}")
    
    return total_cards_added


if __name__ == "__main__":
    try:
        result = asyncio.run(add_japanese_sets())
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
