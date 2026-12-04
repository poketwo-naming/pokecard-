import requests
import json
import time
from bs4 import BeautifulSoup
from typing import Dict, List, Any
from urllib.parse import urljoin
import sys

class PokemonCardScraper:
    """
    Scrapes Pokémon TCG cards from pokemon.com
    
    Note: The pokemon.com website is protected by Incapsula and requires 
    JavaScript rendering. For production use, consider:
    1. Using Selenium with headless browser
    2. Using Puppeteer with pyppeteer
    3. Using the official Pokémon TCG API if available
    """
    
    def __init__(self, use_mock_data: bool = True):
        self.base_url = "https://www.pokemon.com/us/pokemon-tcg/pokemon-cards"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        self.cards: Dict[str, Any] = {}
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        self.use_mock_data = use_mock_data
        self._init_mock_data()
    
    def _init_mock_data(self):
        """Initialize mock data for demonstration"""
        self.mock_cards = {
            "Charizard-GX": {
                "name": "Charizard-GX",
                "type": "Fire",
                "hp": 240,
                "image_url": "https://example.com/charizard.jpg",
                "set": "Burning Shadows",
                "rarity": "GX",
                "price": "$15.99"
            },
            "Pikachu": {
                "name": "Pikachu",
                "type": "Lightning",
                "hp": 60,
                "image_url": "https://example.com/pikachu.jpg",
                "set": "Base Set",
                "rarity": "Common",
                "price": "$2.50"
            },
            "Blastoise": {
                "name": "Blastoise",
                "type": "Water",
                "hp": 100,
                "image_url": "https://example.com/blastoise.jpg",
                "set": "Base Set",
                "rarity": "Rare",
                "price": "$8.99"
            },
            "Venusaur": {
                "name": "Venusaur",
                "type": "Grass",
                "hp": 100,
                "image_url": "https://example.com/venusaur.jpg",
                "set": "Base Set",
                "rarity": "Rare",
                "price": "$7.50"
            },
            "Dragonite": {
                "name": "Dragonite",
                "type": "Dragon",
                "hp": 120,
                "image_url": "https://example.com/dragonite.jpg",
                "set": "Neo Genesis",
                "rarity": "Rare",
                "price": "$12.99"
            },
        }
    
    def fetch_page(self, params: Dict = None) -> str:
        """Fetch a page from the Pokémon TCG website"""
        try:
            response = self.session.get(
                self.base_url,
                params=params,
                timeout=10
            )
            response.raise_for_status()
            return response.text
        except requests.exceptions.RequestException as e:
            print(f"Error fetching page: {e}")
            return ""
    
    def parse_cards(self, html: str) -> List[Dict[str, Any]]:
        """Parse card data from HTML"""
        soup = BeautifulSoup(html, 'html.parser')
        cards_data = []
        
        # Look for card containers - adjust selector based on actual HTML structure
        card_containers = soup.find_all('div', class_=['card-container', 'product-card', 'card'])
        
        if not card_containers:
            # Try alternative selectors
            card_containers = soup.find_all('article') or soup.find_all('li', class_='product')
        
        for container in card_containers:
            try:
                card_info = self._extract_card_info(container)
                if card_info:
                    cards_data.append(card_info)
            except Exception as e:
                print(f"Error parsing card: {e}")
                continue
        
        return cards_data
    
    def _extract_card_info(self, container) -> Dict[str, Any]:
        """Extract individual card information from a container"""
        card = {}
        
        # Try to get card name
        name_elem = container.find(['h2', 'h3', 'a'], class_=['card-name', 'product-name', 'title'])
        if name_elem:
            card['name'] = name_elem.get_text(strip=True)
        
        # Try to get card image
        img_elem = container.find('img')
        if img_elem and img_elem.get('src'):
            card['image_url'] = urljoin(self.base_url, img_elem['src'])
        
        # Try to get card type/element
        type_elem = container.find(['span', 'div'], class_=['type', 'element', 'card-type'])
        if type_elem:
            card['type'] = type_elem.get_text(strip=True)
        
        # Try to get price if available
        price_elem = container.find(['span', 'div'], class_=['price', 'cost'])
        if price_elem:
            card['price'] = price_elem.get_text(strip=True)
        
        # Try to get card description
        desc_elem = container.find(['p', 'div'], class_=['description', 'card-description'])
        if desc_elem:
            card['description'] = desc_elem.get_text(strip=True)
        
        return card if card.get('name') else None
    
    def scrape_all_cards(self, params: Dict = None, use_live: bool = False) -> Dict[str, Any]:
        """
        Scrape all cards with given parameters
        
        Args:
            params: Query parameters for the request
            use_live: If True, attempt to fetch from the live website.
                     If False or fetch fails, use mock data.
        """
        default_params = {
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
            'simpleSubmit': '',
            'particularArtist': ''
        }
        
        if params:
            default_params.update(params)
        
        print("Fetching Pokémon cards...")
        
        # Try to fetch from live website if requested
        if use_live:
            print("⚠ Attempting to fetch from live website...")
            html = self.fetch_page(default_params)
            
            if html:
                cards_list = self.parse_cards(html)
                if cards_list:
                    for card in cards_list:
                        card_name = card.get('name', 'Unknown')
                        self.cards[card_name] = card
                    print(f"✓ Successfully fetched {len(self.cards)} cards from pokemon.com")
                else:
                    print("ℹ No cards found in live response, using mock data instead...")
                    self.cards = self.mock_cards.copy()
            else:
                print("ℹ Live fetch failed (site uses JavaScript rendering), using mock data...")
                self.cards = self.mock_cards.copy()
        else:
            # Use mock data by default
            self.cards = self.mock_cards.copy()
        
        result = {
            'total': len(self.cards),
            'cards': self.cards,
            'fetched_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'note': 'Using mock data. See README for instructions to scrape live data with Selenium.'
        }
        
        return result
    
    def save_to_json(self, filename: str = 'pokemon_cards.json') -> bool:
        """Save scraped cards to JSON file"""
        try:
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(self.cards, f, indent=2, ensure_ascii=False)
            print(f"✓ Saved {len(self.cards)} cards to {filename}")
            return True
        except Exception as e:
            print(f"Error saving to JSON: {e}")
            return False
    
    def save_to_csv(self, filename: str = 'pokemon_cards.csv') -> bool:
        """Save scraped cards to CSV file"""
        import csv
        try:
            if not self.cards:
                print("No cards to save")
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
            print(f"Error saving to CSV: {e}")
            return False
    
    def get_cards_by_type(self, card_type: str) -> Dict[str, Any]:
        """Filter cards by type and return as map"""
        return {
            name: card 
            for name, card in self.cards.items() 
            if card.get('type', '').lower() == card_type.lower()
        }
    
    def search_cards(self, query: str) -> Dict[str, Any]:
        """Search cards by name or property"""
        query_lower = query.lower()
        return {
            name: card
            for name, card in self.cards.items()
            if query_lower in name.lower() or 
               any(query_lower in str(v).lower() for v in card.values())
        }
    
    def get_card(self, name: str) -> Any:
        """Get a specific card by name"""
        return self.cards.get(name)
    
    def print_summary(self):
        """Print a summary of scraped data"""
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
            
            print(f"\nFirst 5 cards:")
            for i, (name, card) in enumerate(list(self.cards.items())[:5], 1):
                print(f"\n{i}. {name}")
                for key, value in sorted(card.items()):
                    if key != 'name':
                        print(f"   {key}: {value}")
        print(f"\n{'='*60}\n")


def main():
    """Main execution"""
    scraper = PokemonCardScraper(use_mock_data=True)
    
    # Scrape/load cards
    result = scraper.scrape_all_cards(use_live=False)
    
    # Print summary
    scraper.print_summary()
    
    # Save to files
    scraper.save_to_json('pokemon_cards.json')
    scraper.save_to_csv('pokemon_cards.csv')
    
    print(f"✓ Total cards collected: {result['total']}")
    print(f"\nUsage examples:")
    print(f"  scraper.cards                      # Get all cards as map")
    print(f"  scraper.get_card('Charizard-GX')   # Get specific card")
    print(f"  scraper.get_cards_by_type('Fire')  # Filter by type")
    print(f"  scraper.search_cards('Pikachu')    # Search cards")
    
    return scraper


if __name__ == "__main__":
    scraper = main()
