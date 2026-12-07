#!/usr/bin/env python3
"""
Scrape Japanese Pokémon TCG cards from CardCodex and add to database.
"""

import json
import asyncio
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

DATA_PATH = Path(__file__).with_name("drop_cards.json")


async def scrape_japanese_sets():
    """Find all Japanese Pokémon TCG sets on CardCodex."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            print("🔗 Loading CardCodex Japanese sets list...")
            url = "https://cardcodex.com/pokemon/card-list/?lang=ja"
            await page.goto(url, wait_until="networkidle", timeout=30000)
            await page.wait_for_timeout(2000)
            
            content = await page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            # Find set links
            set_links = soup.find_all('a', href=lambda x: x and '/pokemon/' in str(x) and 'ja' in str(x).lower())
            
            japanese_sets = []
            seen_urls = set()
            
            for link in set_links:
                name = link.text.strip()
                url = link.get('href', '')
                
                if name and url and name not in ['Japanese Sets', 'Japanese SetsJapanese Sets']:
                    full_url = url if url.startswith('http') else 'https://cardcodex.com' + url
                    
                    if full_url not in seen_urls and 'ja/' in full_url.lower():
                        seen_urls.add(full_url)
                        japanese_sets.append({
                            'name': name,
                            'url': full_url
                        })
            
            return japanese_sets
        
        finally:
            await browser.close()


async def scrape_set_cards(page, set_url: str, set_name: str) -> list:
    """Scrape all cards from a Japanese set."""
    cards = []
    
    try:
        print(f"  Scraping {set_name}...", end="", flush=True)
        await page.goto(set_url, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)
        
        content = await page.content()
        soup = BeautifulSoup(content, 'html.parser')
        
        # Find card elements
        card_elements = soup.find_all(['a', 'div'], class_=lambda x: x and 'card' in str(x).lower())
        
        # Also try to find card images and links
        card_links = soup.find_all('a', href=lambda x: x and '/card/' in str(x))
        
        for link in card_links:
            try:
                # Get card name
                card_name = link.get('title') or link.text.strip()
                if not card_name:
                    continue
                
                # Get card URL
                card_url = link.get('href', '')
                if not card_url:
                    continue
                
                if not card_url.startswith('http'):
                    card_url = 'https://cardcodex.com' + card_url
                
                # Try to get image URL
                img = link.find('img')
                image_url = None
                if img:
                    image_url = img.get('src', '')
                    if image_url:
                        if not image_url.startswith('http'):
                            image_url = 'https://cardcodex.com' + image_url
                
                # Try to extract card number from URL or page
                card_number = ""
                if '/card/' in card_url:
                    parts = card_url.split('/card/')[-1].strip('/').split('/')
                    if parts:
                        card_number = parts[-1]
                
                cards.append({
                    'name': card_name.strip(),
                    'number': card_number,
                    'image_url': image_url,
                    'url': card_url
                })
            
            except Exception as e:
                continue
        
        print(f" ✅ ({len(cards)} cards)")
        return cards
    
    except Exception as e:
        print(f" ❌ Error")
        return []


async def add_japanese_cards():
    """Add all Japanese Pokémon TCG cards to database."""
    print("=" * 70)
    print("🇯🇵 Japanese Pokémon TCG Card Scraper")
    print("=" * 70)
    
    # Load existing database
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    # Scrape Japanese sets
    print("\n🔍 Finding Japanese sets...")
    japanese_sets = await scrape_japanese_sets()
    print(f"✅ Found {len(japanese_sets)} Japanese sets\n")
    
    # Scrape cards from each set
    added_cards = 0
    added_sets = 0
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            print("📥 Scraping cards from Japanese sets...\n")
            
            for set_data in japanese_sets[:30]:  # Limit to first 30 sets
                set_name = set_data['name']
                set_url = set_data['url']
                
                cards = await scrape_set_cards(page, set_url, set_name)
                
                if cards:
                    # Add to database
                    db_set = {
                        'name': set_name + ' (Japanese)',
                        'slug': set_name.lower().replace(' ', '-').replace("'", ''),
                        'cards': []
                    }
                    
                    for idx, card in enumerate(cards):
                        db_card = {
                            'id': f"ja-{set_name.lower().replace(' ', '-')}-{card['number'] or idx}",
                            'name': card['name'],
                            'set_name': set_name,
                            'number': card['number'],
                            'image_url': card['image_url'],
                            'rarity': '',
                            'pull_rate': None
                        }
                        db_set['cards'].append(db_card)
                    
                    db_data['sets'].append(db_set)
                    added_sets += 1
                    added_cards += len(cards)
            
        finally:
            await browser.close()
    
    print(f"\n")
    
    # Save
    if added_cards > 0:
        print(f"💾 Saving {added_cards} new Japanese cards in {added_sets} sets...")
        with open(DATA_PATH, "w") as f:
            json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 70)
    print(f"✅ COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Results:")
    print(f"   • Sets added: {added_sets}")
    print(f"   • Cards added: {added_cards}")
    
    # Count total
    total_cards = sum(len(s['cards']) for s in db_data['sets'])
    print(f"   • Total cards in DB: {total_cards:,}")
    
    return added_cards


if __name__ == "__main__":
    try:
        result = asyncio.run(add_japanese_cards())
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
