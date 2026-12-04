#!/usr/bin/env python3
"""
Quick Start Guide - Pokémon Card Scraper

This script demonstrates the basic usage of the PokemonCardScraper class.
Run this file to see examples of how to use the scraper.
"""

from main import PokemonCardScraper


def main():
    # Initialize the scraper with mock data
    print("Initializing Pokémon Card Scraper...\n")
    scraper = PokemonCardScraper(use_mock_data=True)
    
    # Load cards
    result = scraper.scrape_all_cards()
    print(f"Loaded {result['total']} cards\n")
    
    # Example 1: Access all cards as a map
    print("=" * 60)
    print("Example 1: Access All Cards (as dictionary/map)")
    print("=" * 60)
    all_cards = scraper.cards
    print(f"Card names: {list(all_cards.keys())}")
    print(f"Total: {len(all_cards)} cards\n")
    
    # Example 2: Get a specific card
    print("=" * 60)
    print("Example 2: Get Specific Card")
    print("=" * 60)
    pikachu = scraper.get_card('Pikachu')
    if pikachu:
        print(f"Name: {pikachu['name']}")
        print(f"Type: {pikachu['type']}")
        print(f"HP: {pikachu['hp']}")
        print(f"Set: {pikachu['set']}")
        print(f"Rarity: {pikachu['rarity']}")
        print(f"Price: {pikachu['price']}\n")
    
    # Example 3: Filter cards by type
    print("=" * 60)
    print("Example 3: Filter Cards by Type")
    print("=" * 60)
    fire_cards = scraper.get_cards_by_type('Fire')
    print(f"Fire type cards: {list(fire_cards.keys())}")
    
    water_cards = scraper.get_cards_by_type('Water')
    print(f"Water type cards: {list(water_cards.keys())}\n")
    
    # Example 4: Search cards
    print("=" * 60)
    print("Example 4: Search Cards")
    print("=" * 60)
    results = scraper.search_cards('rare')
    print(f"Cards matching 'rare': {list(results.keys())}\n")
    
    # Example 5: Iterate over all cards
    print("=" * 60)
    print("Example 5: Iterate Over All Cards")
    print("=" * 60)
    for name, card in scraper.cards.items():
        print(f"- {name}: {card['type']} type (HP: {card['hp']})")
    print()
    
    # Example 6: Export data
    print("=" * 60)
    print("Example 6: Export Data")
    print("=" * 60)
    scraper.save_to_json('my_pokemon_cards.json')
    scraper.save_to_csv('my_pokemon_cards.csv')
    print("Data exported successfully!\n")
    
    # Example 7: Get summary
    print("=" * 60)
    print("Example 7: Display Summary")
    print("=" * 60)
    scraper.print_summary()


if __name__ == "__main__":
    main()
