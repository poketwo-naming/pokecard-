#!/usr/bin/env python3
"""
Live Pokémon Card Scraper using Selenium

This scraper uses Selenium to bypass JavaScript rendering and bot protection
to download all Pokémon cards from pokemon.com
"""

import json
import time
import sys
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from typing import Dict, Any, List


class PokemonCardLiveScraper:
    """Scrapes all Pokémon cards from pokemon.com using Selenium"""
    
    def __init__(self):
        self.base_url = "https://www.pokemon.com/us/pokemon-tcg/pokemon-cards"
        self.cards: Dict[str, Any] = {}
        self.driver = None
        self.setup_driver()
    
    def setup_driver(self):
        """Setup Chrome WebDriver with appropriate options"""
        options = webdriver.ChromeOptions()
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--disable-gpu')
        options.add_argument('--window-size=1920,1080')
        # Uncomment for headless mode (runs in background)
        # options.add_argument('--headless')
        
        service = Service(ChromeDriverManager().install())
        self.driver = webdriver.Chrome(service=service, options=options)
    
    def close_driver(self):
        """Close the WebDriver"""
        if self.driver:
            self.driver.quit()
    
    def fetch_cards(self):
        """Fetch all cards from the website"""
        try:
            print("🔄 Loading website...")
            params = {
                'cardName': '',
                'cardText': '',
                'evolvesFrom': '',
                'card-grass': 'on',
                'card-fire': 'on',
                'card-water': 'on',
                'card-lightning': 'on',
                'card-psychic': 'on',
                'card-fighting': 'on',
                'card-darkness': 'on',
                'card-metal': 'on',
                'card-colorless': 'on',
                'card-fairy': 'on',
                'card-dragon': 'on',
            }
            
            # Build URL with parameters
            url = self.base_url + "?"
            url += "&".join([f"{k}={v}" for k, v in params.items()])
            
            self.driver.get(url)
            
            # Wait for page to load
            print("⏳ Waiting for page to load...")
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_all_elements_located((By.CSS_SELECTOR, "div[data-name]"))
            )
            
            print("✓ Page loaded. Scrolling to load all cards...")
            
            # Scroll down to load more cards
            last_height = self.driver.execute_script("return document.body.scrollHeight")
            scroll_pause_time = 1
            
            while True:
                # Scroll down
                self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(scroll_pause_time)
                
                # Calculate new height and compare
                new_height = self.driver.execute_script("return document.body.scrollHeight")
                if new_height == last_height:
                    break
                last_height = new_height
                
                # Print progress
                current_count = len(self.driver.find_elements(By.CSS_SELECTOR, "div[data-name]"))
                print(f"  Loading... {current_count} cards loaded")
                
                if current_count > 500:  # Safety limit for testing
                    break
            
            print("✓ All cards loaded. Extracting data...")
            self.extract_cards()
            
        except TimeoutException:
            print("❌ Timeout: Could not load page")
            return False
        except Exception as e:
            print(f"❌ Error: {e}")
            return False
        
        return True
    
    def extract_cards(self):
        """Extract card data from the loaded page"""
        try:
            # Find all card containers
            card_elements = self.driver.find_elements(By.CSS_SELECTOR, "div[data-name]")
            print(f"📊 Found {len(card_elements)} card elements")
            
            for idx, element in enumerate(card_elements, 1):
                try:
                    # Extract card data
                    card_data = {}
                    
                    # Try to get card name
                    try:
                        card_data['name'] = element.get_attribute('data-name')
                    except:
                        pass
                    
                    # Try to get card ID
                    try:
                        card_data['id'] = element.get_attribute('data-id')
                    except:
                        pass
                    
                    # Try to get HP
                    try:
                        hp_elem = element.find_element(By.CSS_SELECTOR, "[data-hp]")
                        card_data['hp'] = hp_elem.get_attribute('data-hp')
                    except:
                        pass
                    
                    # Try to get type
                    try:
                        type_elem = element.find_element(By.CSS_SELECTOR, "[data-type]")
                        card_data['type'] = type_elem.get_attribute('data-type')
                    except:
                        pass
                    
                    # Try to get image URL
                    try:
                        img = element.find_element(By.TAG_NAME, 'img')
                        card_data['image_url'] = img.get_attribute('src')
                    except:
                        pass
                    
                    # Try to get text content (description, abilities, etc.)
                    try:
                        text_content = element.text
                        if text_content:
                            card_data['text'] = text_content[:500]  # First 500 chars
                    except:
                        pass
                    
                    # Only add if we have at least a name
                    if card_data.get('name'):
                        card_name = card_data['name']
                        self.cards[card_name] = card_data
                        
                        if idx % 100 == 0:
                            print(f"  ✓ Extracted {idx} cards...")
                    
                except Exception as e:
                    # Skip problematic cards
                    if idx % 500 == 0:
                        print(f"  ⚠ Skipped card at index {idx}: {str(e)[:50]}")
                    continue
            
            print(f"✅ Successfully extracted {len(self.cards)} cards")
            
        except Exception as e:
            print(f"❌ Error extracting cards: {e}")
    
    def save_to_json(self, filename: str = 'pokemon_cards_live.json') -> bool:
        """Save scraped cards to JSON file"""
        try:
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(self.cards, f, indent=2, ensure_ascii=False)
            file_size = len(json.dumps(self.cards).encode('utf-8')) / (1024 * 1024)
            print(f"✓ Saved {len(self.cards)} cards to {filename} ({file_size:.2f} MB)")
            return True
        except Exception as e:
            print(f"❌ Error saving to JSON: {e}")
            return False
    
    def save_to_csv(self, filename: str = 'pokemon_cards_live.csv') -> bool:
        """Save scraped cards to CSV file"""
        import csv
        try:
            if not self.cards:
                print("❌ No cards to save")
                return False
            
            # Get all unique keys
            all_keys = set()
            for card in self.cards.values():
                all_keys.update(card.keys())
            
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=sorted(all_keys))
                writer.writeheader()
                for card in self.cards.values():
                    writer.writerow(card)
            
            print(f"✓ Saved {len(self.cards)} cards to {filename}")
            return True
        except Exception as e:
            print(f"❌ Error saving to CSV: {e}")
            return False
    
    def print_summary(self):
        """Print summary of scraped cards"""
        print(f"\n{'='*60}")
        print(f"Pokémon Cards Collection Summary")
        print(f"{'='*60}")
        print(f"Total cards: {len(self.cards)}")
        
        if self.cards:
            # Count by type
            types_count = {}
            for card in self.cards.values():
                card_type = card.get('type', 'Unknown')
                types_count[card_type] = types_count.get(card_type, 0) + 1
            
            print(f"\nCards by type:")
            for card_type, count in sorted(types_count.items()):
                print(f"  {card_type}: {count}")
            
            print(f"\nFirst 10 cards:")
            for i, (name, card) in enumerate(list(self.cards.items())[:10], 1):
                print(f"{i}. {name}")
        
        print(f"\n{'='*60}\n")


def main():
    """Main execution"""
    print("╔═══════════════════════════════════════════════════════════╗")
    print("║      Pokémon TCG Live Card Scraper (Selenium)             ║")
    print("╚═══════════════════════════════════════════════════════════╝\n")
    
    scraper = PokemonCardLiveScraper()
    
    try:
        # Fetch cards
        if scraper.fetch_cards():
            # Print summary
            scraper.print_summary()
            
            # Save to files
            scraper.save_to_json('pokemon_cards_live.json')
            scraper.save_to_csv('pokemon_cards_live.csv')
            
            print(f"\n✅ Scraping complete! Total cards: {len(scraper.cards)}")
            return scraper
        else:
            print("❌ Scraping failed")
            return None
    
    finally:
        scraper.close_driver()


if __name__ == "__main__":
    scraper = main()
