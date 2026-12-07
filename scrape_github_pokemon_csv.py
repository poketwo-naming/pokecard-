#!/usr/bin/env python3
"""
Scrape Pokémon cards from GitHub Pokemon-Card-CSV repository.
Downloads CSV files for all sets and adds missing cards to the database.
"""

import json
import requests
import csv
import io
from pathlib import Path
from typing import Set, Tuple, List, Dict

DATA_PATH = Path(__file__).with_name("drop_cards.json")
GITHUB_API_BASE = "https://api.github.com/repos/tradingcarddex/Pokemon-Card-CSV"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/tradingcarddex/Pokemon-Card-CSV/main"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def get_current_cards() -> Set[Tuple]:
    """Get current cards from database."""
    with open(DATA_PATH, "r") as f:
        data = json.load(f)
    
    current = set()
    for s in data["sets"]:
        set_name = s["name"].lower().strip()
        for card in s["cards"]:
            current.add((
                card.get("name", "").lower().strip(),
                set_name,
                str(card.get("number", "")).lower().strip()
            ))
    
    return current


def get_github_files() -> List[Tuple[str, str]]:
    """Get all CSV files from GitHub repo."""
    print("🔍 Fetching file list from GitHub...")
    
    all_files = []
    
    try:
        # Get top-level directories
        response = requests.get(f"{GITHUB_API_BASE}/contents", headers=HEADERS, timeout=10)
        response.raise_for_status()
        
        folders = response.json()
        
        for folder in folders:
            if folder["type"] != "dir":
                continue
            
            folder_name = folder["name"]
            print(f"  📁 Checking {folder_name}...", end="", flush=True)
            
            try:
                # Get files in folder
                folder_response = requests.get(
                    f"{GITHUB_API_BASE}/contents/{folder_name}",
                    headers=HEADERS,
                    timeout=10
                )
                folder_response.raise_for_status()
                
                files = folder_response.json()
                csv_count = 0
                
                for file in files:
                    if file["name"].endswith(".csv"):
                        all_files.append((folder_name, file["name"]))
                        csv_count += 1
                
                print(f" ✅ ({csv_count} CSVs)")
                
            except Exception as e:
                print(f" ⚠️  {e}")
    
    except Exception as e:
        print(f"❌ Error fetching file list: {e}")
    
    return all_files


def scrape_csv_files(files: List[Tuple[str, str]]) -> List[Dict]:
    """Download and parse CSV files."""
    print(f"\n📥 Downloading {len(files)} CSV files...")
    
    all_cards = []
    
    for idx, (folder, filename) in enumerate(files):
        try:
            print(f"  [{idx+1}/{len(files)}] {folder}/{filename}...", end="", flush=True)
            
            url = f"{GITHUB_RAW_BASE}/{folder}/{filename}"
            response = requests.get(url, headers=HEADERS, timeout=15)
            response.raise_for_status()
            
            # Parse CSV
            csv_file = io.StringIO(response.text)
            reader = csv.DictReader(csv_file)
            
            cards_in_file = 0
            set_name = filename.replace("Pokemon-", "").replace(".csv", "")
            
            for row in reader:
                if not row or not any(row.values()):
                    continue
                
                # CSV columns are: Name, Number, Rarity
                card_name = row.get("Name") or ""
                card_number = row.get("Number") or ""
                rarity = row.get("Rarity") or "Unknown"
                
                if card_name and card_number:
                    card_data = {
                        "id": f"csv-{folder.lower()}-{card_number}",
                        "name": card_name.strip(),
                        "set_name": set_name.strip(),
                        "number": str(card_number).strip(),
                        "rarity": rarity.strip() if rarity else "Unknown",
                        "image_url": None,
                        "pull_rate": None,
                    }
                    all_cards.append(card_data)
                    cards_in_file += 1
            
            print(f" ✅ ({cards_in_file} cards)")
            
        except Exception as e:
            print(f" ⚠️  {str(e)[:50]}")
    
    return all_cards


def add_new_cards():
    """Add new cards to database."""
    print("=" * 70)
    print("🃏 GitHub Pokemon Card CSV Scraper")
    print("=" * 70)
    
    # Get current cards
    current_cards = get_current_cards()
    with open(DATA_PATH, "r") as f:
        db_data = json.load(f)
    
    print(f"\n📊 Current Database: {len(current_cards)} unique cards")
    print(f"   Sets: {len(db_data['sets'])}\n")
    
    # Get GitHub files
    files = get_github_files()
    print(f"✅ Found {len(files)} CSV files\n")
    
    if not files:
        print("❌ No CSV files found")
        return 0
    
    # Download and parse
    scraped_cards = scrape_csv_files(files)
    print(f"\n📥 Total scraped: {len(scraped_cards)} cards")
    
    if not scraped_cards:
        print("❌ No cards scraped")
        return 0
    
    # Find new cards
    new_cards = []
    duplicates = 0
    
    for card in scraped_cards:
        card_key = (
            card.get("name", "").lower().strip(),
            card.get("set_name", "").lower().strip(),
            str(card.get("number", "")).lower().strip()
        )
        
        if card_key not in current_cards:
            new_cards.append(card)
        else:
            duplicates += 1
    
    print(f"\n✨ New Cards: {len(new_cards)}")
    print(f"♻️  Duplicates: {duplicates}\n")
    
    if not new_cards:
        print("🎉 Database is fully up-to-date!")
        return 0
    
    # Build set lookup
    sets_by_name = {}
    for s in db_data["sets"]:
        sets_by_name[s["name"].lower()] = s
    
    # Add new cards
    added = 0
    new_sets_created = 0
    
    for card in new_cards:
        set_name = card.get("set_name", "Unknown")
        set_name_lower = set_name.lower()
        
        if set_name_lower in sets_by_name:
            sets_by_name[set_name_lower]["cards"].append(card)
        else:
            new_set = {
                "slug": set_name.lower().replace(" ", "-").replace(":", "").replace("/", "-"),
                "name": set_name,
                "cards": [card],
            }
            db_data["sets"].append(new_set)
            sets_by_name[set_name_lower] = new_set
            new_sets_created += 1
        
        added += 1
    
    # Update metadata
    total_cards = sum(len(s["cards"]) for s in db_data["sets"])
    db_data["source"]["card_count"] = total_cards
    
    # Save
    print(f"💾 Saving database...")
    with open(DATA_PATH, "w") as f:
        json.dump(db_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n" + "=" * 70)
    print(f"✅ UPDATE COMPLETE!")
    print(f"=" * 70)
    print(f"\n📊 Final Database Statistics:")
    print(f"   • Total Sets: {len(db_data['sets'])}")
    print(f"   • Total Cards: {total_cards}")
    print(f"   • NEW Cards Added: {len(new_cards)}")
    print(f"   • New Sets Created: {new_sets_created}")
    
    return len(new_cards)


if __name__ == "__main__":
    try:
        result = add_new_cards()
        exit(0)
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted")
        exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        exit(1)
