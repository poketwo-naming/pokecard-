# Pokémon TCG Card Scraper

A Python-based scraper to download and organize Pokémon Trading Card Game (TCG) cards from the official Pokémon website.

## Overview

This project provides a `PokemonCardScraper` class that:
- Downloads Pokémon cards from the official Pokémon TCG website
- Stores card data in a dictionary/map structure
- Exports data to JSON and CSV formats
- Provides search and filtering capabilities
- Handles cards indexed by name for easy access

## Current Implementation

The current version includes **mock data** for demonstration purposes, as the official Pokémon website uses JavaScript rendering and Incapsula bot protection that requires a headless browser for scraping.

**Mock Data Included:**
- Charizard-GX (Fire type)
- Pikachu (Lightning type)
- Blastoise (Water type)
- Venusaur (Grass type)
- Dragonite (Dragon type)

## Installation

```bash
# Install dependencies
pip install requests beautifulsoup4

# Optional: For live scraping with Selenium
pip install selenium
```

## Usage

### Basic Usage

```python
from main import PokemonCardScraper

# Create scraper instance with mock data
scraper = PokemonCardScraper(use_mock_data=True)

# Load/scrape cards
result = scraper.scrape_all_cards()

# Access all cards as a map
all_cards = scraper.cards
# Output: {"Charizard-GX": {...}, "Pikachu": {...}, ...}

# Get a specific card
card = scraper.get_card('Charizard-GX')
print(card)
# Output: {'name': 'Charizard-GX', 'type': 'Fire', 'hp': 240, ...}

# Filter by type
fire_cards = scraper.get_cards_by_type('Fire')
# Output: {"Charizard-GX": {...}}

# Search cards
results = scraper.search_cards('pikachu')
# Output: {"Pikachu": {...}}

# Export data
scraper.save_to_json('pokemon_cards.json')
scraper.save_to_csv('pokemon_cards.csv')
```

### Discord Card Drops

The optional Discord bot supports `p!drop` (or `p!d`) and displays three cards
with their artwork side by side in one image. Each drop has three numbered
buttons. The first click on a button starts a five-second contest in which
other eligible users can click the same button. The dropper wins if they enter
and are eligible; otherwise a winner is chosen randomly. Each user gets one
entry per card, and claim cooldowns still apply both when entering and when
the winner is chosen. A contest started before expiry finishes even if the
drop expires while it is running, and saved contests resume after a restart.
Claimed cards
are saved to the local SQLite inventory with a unique code for each copy.
`p!dex` displays the user's inventory, up to 20 cards per page; use `p!dex 2`
to view page two. Filter it with `p!dex --n <card name>`,
`p!dex --s <set name>`, or `p!dex --p <Pokémon name>`. Add
`p!search <card name>` (or `p!s <card name>`) as a shortcut for searching your
Pokédex by card name. Add
`ordered rarity`, `ordered time`, `ordered wishlist`, `ordered set`, or
`ordered alphabetic` to change the sort order (for example,
`p!dex --p Pikachu ordered rarity`). The inventory is a Discord embed; each
row shows a card symbol, card name, set name, global print number for that
exact card, and its unique copy code. Print numbers count currently existing
copies; releasing a copy closes gaps so the remaining copies remain numbered
consecutively.
The number after `♡` is how many users have that exact card on their wishlists,
not the number of copies owned.
Start an interactive grading session with `p!grade`. Choose to pay either
750 PD or 1 Golden Bottle Cap, then submit an owned card with
`p!add <cardcode>`. The bot grades and encapsulates the card, saves a permanent
grade and certification code, and asks whether to grade another card.

Use `p!wishlist add <Pokémon name>` (or `p!wl add`) to add a wishlist card.
Include its collector number, such as `p!wl add Pikachu 104/495`, to narrow the
results to the requested print.

List an owned card globally with `p!add market <cardcode> <price>`, using a
price such as `500pd`, `2gbc`, or `2 Golden Bottle Caps`. Golden Bottle Caps are
shown in `p!inv` but currently cannot be obtained. View all active listings
with `p!market` (or `p!market 2`), inspect one with `p!v market <cardcode>` /
`p!v m <cardcode>`, and purchase with `p!market buy <cardcode>`. Purchases use
a confirmation prompt and the selected currency is transferred atomically
from buyer to seller.
Successful claims are announced publicly in the channel. Drops expire after
one minute, and their buttons are removed automatically. If the bot is offline
at expiry, it removes the buttons when it reconnects. Each user can run
`p!drop`/`p!d` once every 20 minutes, claim one card every 10 minutes,
and collect `p!daily` once every 24 hours. These cooldowns survive bot
restarts when the same SQLite database is retained.
Configure a role for automatic activity-drop notifications with
`p!drop ping set @role`. The role is pinged only for activity drops, not manual
`p!drop` commands. Configure the drop channel first with
`p!set drop channel #channel`. Manual `p!drop` and `p!d` commands are only
accepted in that channel.
The configured server `1581692645879840790` may add multiple drop channels with
the same command. It also receives automatic bot drops every 3–5 minutes in
one randomly selected configured drop channel.

Release cards with `p!release <cardcode>` or the shorter `p!r <cardcode>`.
Use `p!release all` / `p!r all` to release every available card. Payouts use
both rarity and freshness: a five-star common card earns 10 PD, while a
five-star shiny earns the 150 PD maximum. Every missing star reduces the
payout proportionally. Released copies are automatically removed from any
pending trade offers.
The bot asks for confirmation before either a single-card or `all` release;
choosing No leaves every card and trade offer unchanged.

Wishlists are saved in the same SQLite database as inventories:

- `p!wishlist add pikachu` searches card names, with the most-wishlisted
  results first. Cards with no wishlists are ordered by the bot's drop rarity,
  rarest first; missing or unrecognized rarities count as rare. Browse the
  pages, select a card, and confirm with Yes. No returns to the same results page.
- `p!wishlist` shows your cards; each user can have up to 15 different cards.
- `p!wishlist remove pikachu` removes a matching card. If more than one card
  has that exact name, select the one to remove.
- `p!wishlist set` toggles wishlist drop notifications on or off. Notifications
  are on by default for wishlists created now and existing wishlists without a
  saved preference; an explicit opt-out remains saved. When an opted-in user's wishlisted card drops, they are mentioned
  above the drop image. The person who requested the drop is always mentioned.

Each wishlister reduces a card's selection weight to `1 / (1 + wishlist count)`
of its original weight. Mixed drops apply this within and across rarity pools;
named-set drops apply it to published hit probabilities and filler selection.
The remaining odds are redistributed to other eligible cards. When there are
too few alternatives, the bot still fills all three slots, so a card cannot
always become rarer (for example, in a set containing only one card).

The bot imports per-card odds from the
[Barno Collects Pull Rate Calculator](https://barnocollects.com/pull-rate-calculator)
and the full card list, artwork, and actual set names from the
[Pokémon TCG API](https://pokemontcg.io/). The card catalog includes all
available API sets (20,811 cards across 177 sets in the current catalog).
Published per-card rates are used for named-set drops. If the API interrupts
a sync, rerun the command to resume from
cached pages; the temporary cache is removed after a successful sync.
Rate entries that cannot be matched unambiguously to a card record are reported
in `drop_cards.json` and omitted rather than attached to the wrong card.

Install the requirements and build the local card catalog:

```bash
pip install -r requirements.txt
python3 sync_drop_data.py
```

Set `DISCORD_BOT_TOKEN` to your bot token and enable the Message Content Intent
for the bot in the Discord Developer Portal, then start it:

```bash
export DISCORD_BOT_TOKEN="your-token"
python3 drop_bot.py
```

`p!drop` and `p!d` mix cards from all sets by default, using three different
sets whenever at least three are available. Choose a single set explicitly
with `p!drop Perfect Order`;
use `p!sets` to list available sets. All commands also accept uppercase `P!`,
for example `P!d` and `P!dex`.
Set `INVENTORY_DB_PATH` to a persistent disk location on your bot host so
inventories and cooldowns survive restarts and redeploys. Cooldowns that were
only in memory before this update cannot be recovered, but existing daily
claim times are retained.

Server administrators with Manage Server can enable activity drops with
`p!set drop channel #channel`. Messages in any channel in that server count,
except bot messages, empty messages, and `p!` commands. Each user contributes
at most one message every 10 seconds. After 30 counted messages, a drop is
posted in the configured channel, with at least three minutes between activity
drops. If the threshold is reached during the cooldown, the next eligible
message after it ends triggers the drop. Progress and the channel setting survive restarts. Activity drops have
the same claim buttons, expiry, and wishlist notifications as normal drops,
but no dropper priority or personal drop cooldown.

Each mixed-drop slot rolls a rarity: common 60%, uncommon 22%, rare 10%,
ex/GX/V and similar 1.5%, full-art ex/GX and similar 0.8%, rainbow 0.4%,
illustration/full-art rare 0.2%, gold/hyper rare 0.08%, and shiny 0.02%.
Both activity and `p!drop` use these existing bot weights; they are
renormalized, not exact percentages or published pack odds. Available weights are renormalized when a
rarity is unavailable among eligible sets; cards are chosen randomly within
the selected rarity. The catalog's rarity labels do not distinguish every
artwork variant, so secret rares are treated as full-art rares, and cards with
missing or unrecognized rarity are treated as rare. Cards labeled shiny,
shining, radiant, or amazing use the shiny weight; artwork without such a
label cannot be identified as shiny from the catalog.

Named-set drops retain their published per-card rates: a card listed as
`1 in N` has a `1/N` hit chance per command before wishlist adjustments;
labeled shiny cards have 2% of that hit chance. The remaining slots are filled by
cards without a rate where available.

### Run the Script

```bash
python3 main.py
```

This will:
1. Load mock card data
2. Display a summary of all cards
3. Save data to `pokemon_cards.json` and `pokemon_cards.csv`

## Data Structure

Each card is stored as a dictionary with the following fields:

```json
{
  "name": "Charizard-GX",
  "type": "Fire",
  "hp": 240,
  "image_url": "https://example.com/charizard.jpg",
  "set": "Burning Shadows",
  "rarity": "GX",
  "price": "$15.99"
}
```

The main data structure is a **map/dictionary** indexed by card name:

```python
cards = {
  "Charizard-GX": {...},
  "Pikachu": {...},
  "Blastoise": {...},
  ...
}
```

## Scraping Live Data

To scrape **live data** from pokemon.com, you'll need to use Selenium to handle JavaScript rendering and bot protection:

### Setup Selenium

```bash
# Install Selenium and ChromeDriver
pip install selenium

# Download ChromeDriver from: https://chromedriver.chromium.org/
# Or use webdriver-manager for automatic driver management
pip install webdriver-manager
```

### Create a Selenium-based Scraper

Create a new file `scraper_selenium.py`:

```python
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service
import json
import time

class PokemonCardSeleniumScraper:
    def __init__(self):
        options = webdriver.ChromeOptions()
        options.add_argument('--headless')  # Run in background
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        
        service = Service(ChromeDriverManager().install())
        self.driver = webdriver.Chrome(service=service, options=options)
    
    def scrape_live(self):
        """Scrape live cards from pokemon.com"""
        url = "https://www.pokemon.com/us/pokemon-tcg/pokemon-cards?cardName=&cardText=&evolvesFrom=&card-grass=on&card-fire=on&card-water=on&card-lightning=on&card-psychic=on&card-fighting=on&card-darkness=on&card-metal=on&card-colorless=on&card-fairy=on&card-dragon=on&simpleSubmit=&particularArtist="
        
        self.driver.get(url)
        
        # Wait for cards to load
        WebDriverWait(self.driver, 10).until(
            EC.presence_of_all_elements_located((By.CLASS_NAME, "card-container"))
        )
        
        time.sleep(2)  # Allow extra time for all images to load
        
        # Extract card data
        cards = {}
        card_elements = self.driver.find_elements(By.CLASS_NAME, "card-container")
        
        for element in card_elements:
            try:
                name = element.find_element(By.CLASS_NAME, "card-name").text
                card_type = element.find_element(By.CLASS_NAME, "card-type").text
                price = element.find_element(By.CLASS_NAME, "price").text
                image_url = element.find_element(By.TAG_NAME, "img").get_attribute("src")
                
                cards[name] = {
                    "name": name,
                    "type": card_type,
                    "price": price,
                    "image_url": image_url
                }
            except Exception as e:
                print(f"Error extracting card: {e}")
                continue
        
        self.driver.quit()
        return cards

# Usage
# scraper = PokemonCardSeleniumScraper()
# cards = scraper.scrape_live()
# with open('live_cards.json', 'w') as f:
#     json.dump(cards, f, indent=2)
```

### Alternative: Use Official API

Check if Pokémon offers an official API:
- [Pokémon TCG API](https://docs.pokemontcg.io/) - Free API for TCG data
- [Pokémon API](https://pokeapi.co/) - For general Pokémon data

## API Methods

### `PokemonCardScraper`

#### `__init__(use_mock_data=True)`
Initialize the scraper with optional mock data.

#### `scrape_all_cards(params=None, use_live=False)`
Scrape or load cards. Returns a dictionary with total count and timestamp.

```python
result = scraper.scrape_all_cards(use_live=False)
# Returns: {'total': 5, 'cards': {...}, 'fetched_at': '2024-01-01 12:00:00', ...}
```

#### `get_card(name: str)`
Retrieve a specific card by name.

```python
card = scraper.get_card('Pikachu')
```

#### `get_cards_by_type(card_type: str)`
Get all cards of a specific type (returns a map/dict).

```python
fire_cards = scraper.get_cards_by_type('Fire')
```

#### `search_cards(query: str)`
Search cards by name or any property (returns a map/dict).

```python
results = scraper.search_cards('rare')
```

#### `save_to_json(filename='pokemon_cards.json')`
Export cards to JSON format.

#### `save_to_csv(filename='pokemon_cards.csv')`
Export cards to CSV format.

#### `print_summary()`
Display a formatted summary of all cards.

## Output Files

### pokemon_cards.json
Complete card data in JSON format, indexed by card name.

```json
{
  "Charizard-GX": {
    "name": "Charizard-GX",
    "type": "Fire",
    "hp": 240,
    ...
  },
  ...
}
```

### pokemon_cards.csv
Card data in CSV format with headers.

```
name,type,hp,image_url,...
Charizard-GX,Fire,240,https://example.com/charizard.jpg,...
...
```

## Troubleshooting

### "No cards found"
- The website structure may have changed. Check the HTML structure and update selectors in `_extract_card_info()`.
- Try using the Selenium-based approach for JavaScript-rendered content.

### "Incapsula bot protection"
- Use Selenium with a real browser instance
- Add delays between requests
- Rotate user agents
- Consider using official APIs instead

### Dependencies Issues
```bash
# Ensure all dependencies are installed
pip install -r requirements.txt

# Or install individually
pip install requests beautifulsoup4 selenium webdriver-manager
```

## Project Structure

```
pokecard-/
├── main.py                 # Main scraper class and entry point
├── pokemon_cards.json      # Exported card data (JSON)
├── pokemon_cards.csv       # Exported card data (CSV)
├── scraper_selenium.py     # Optional: Selenium-based scraper
└── README.md              # This file
```

## Notes

- **Current State**: Uses mock data for demonstration
- **Future Enhancement**: Implement live scraping with Selenium or use official Pokémon TCG API
- **Bot Protection**: The official Pokémon website has Incapsula bot protection
- **Rate Limiting**: If implementing live scraping, add delays to respect server load

## License

This project is for educational purposes only. Respect the terms of service of pokémon.com and ensure compliance with their robots.txt and legal requirements before scraping.

## Related Resources

- [Official Pokémon TCG](https://www.pokemon.com/us/pokemon-tcg/)
- [Pokémon TCG API](https://docs.pokemontcg.io/)
- [Pokémon API](https://pokeapi.co/)
- [Selenium Documentation](https://selenium-python.readthedocs.io/)
- [BeautifulSoup Documentation](https://www.crummy.com/software/BeautifulSoup/bs4/doc/)