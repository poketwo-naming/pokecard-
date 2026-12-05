#!/usr/bin/env python3
"""
Script to reset all user cooldowns for the drop command.
Run this from your bot server where the inventory.sqlite3 database is located.

Usage: python reset_cooldowns.py
"""

import os
from pathlib import Path
from inventory_store import InventoryStore

def main():
    # Get the database path - same as in drop_bot.py
    db_path = Path(os.environ.get("INVENTORY_DB_PATH", Path(__file__).with_name("inventory.sqlite3")))
    
    print(f"Database path: {db_path}")
    print(f"Database exists: {db_path.exists()}")
    
    if not db_path.exists():
        print("❌ Database file not found!")
        return False
    
    try:
        store = InventoryStore(db_path)
        affected = store.reset_all_cooldowns('claim')
        print(f"✅ Successfully reset cooldowns for {affected} users!")
        print("All users can now use p!d/p!drop immediately.")
        return True
    except Exception as e:
        print(f"❌ Error resetting cooldowns: {e}")
        return False

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
