# Trading Feature Guide

## Overview

The trading feature allows users to trade Pokecards, Pokédollars (PD), and sleeves with each other. Only the person who is asked to trade needs to accept the trade request, then both players can add items and confirm.

## Commands

### Initiating a Trade

```
p!t <user>
p!trade <user>
```

Initiates a trade request with another user. The bot will DM the recipient with an accept/decline button.

**Example:**
```
p!t @john
```

### Adding Items to a Trade

During an active trade (after the recipient accepts), reply in DMs with:

- **Card codes:** `583` or `583 456 789` (space-separated)
- **Pokédollars:** `500 pd` or `1000 pd`
- **Sleeves:** `2 sleeves` or `5 sleeves`
- **Combination:** `583 456 500 pd 2 sleeves`

**Examples:**
```
583
500 pd
2 sleeves
583 456 100 pd
```

Each player adds their items separately. The bot validates that:
- You own the cards you're offering
- You have enough PD/sleeves to offer
- Cards/PD/sleeves aren't already locked in another trade

### Confirming a Trade

```
p!t c
p!trade confirm
p!tc
p!tconf
```

Confirms the trade. Both players must have accepted for either player to confirm.

**Flow:**
1. Initiator uses `p!t <user>` to start trade
2. Responder gets DM with Accept/Decline button
3. Responder clicks Accept
4. Both players add items via DMs
5. Either player uses `p!t c` to confirm and complete

## Trade Details

- **Trade Timeout:** 1 hour - trades expire if not completed within this time
- **Trade State:** Stored in `trades` table with status: pending → completed/declined/cancelled
- **Card Transfer:** Cards are transferred with full ownership, including freshness rating and sleeves
- **PD Transfer:** Pokédollars are transferred directly
- **Sleeve Transfer:** Sleeves are transferred as individual items

## Database Schema

### trades table
```sql
CREATE TABLE trades (
    trade_id TEXT PRIMARY KEY,
    initiator_id INTEGER NOT NULL,
    responder_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    initiator_cards_json TEXT NOT NULL DEFAULT '[]',
    initiator_pokedollars INTEGER NOT NULL DEFAULT 0,
    initiator_sleeves INTEGER NOT NULL DEFAULT 0,
    responder_cards_json TEXT NOT NULL DEFAULT '[]',
    responder_pokedollars INTEGER NOT NULL DEFAULT 0,
    responder_sleeves INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    responder_accepted INTEGER NOT NULL DEFAULT 0
);
```

## Implementation Details

### New Exception Classes
- `TradeNotFoundError` - Trade doesn't exist
- `TradeExpiredError` - Trade has timed out
- `InsufficientItemsError` - User doesn't have enough items

### New Methods in InventoryStore
- `create_trade(initiator_id, responder_id, now)` - Create a trade
- `get_trade(trade_id)` - Fetch trade details
- `add_to_trade(trade_id, user_id, card_codes, pokedollars, sleeves, now)` - Add items to trade
- `accept_trade(trade_id, user_id)` - Accept a pending trade
- `decline_trade(trade_id, user_id)` - Decline a pending trade
- `confirm_trade(trade_id, user_id)` - Complete a trade (both players must accept)
- `get_active_trades(user_id)` - Get pending trades for a user
- `cleanup_expired_trades()` - Mark old trades as cancelled

### New Views
- `TradeActionView` - Buttons for Accept/Decline

### New Event Listener
- `on_trade_message` - Processes DM messages during active trades to add items

## Testing

Run tests with:
```bash
python -m pytest test_trades.py -v
```

Tests cover:
- Creating trades
- Adding items (cards, PD, sleeves)
- Accepting/declining trades
- Completing trades
- Item transfer verification
- Error handling (insufficient items, expired trades)
- Active trades retrieval

## Example Trading Session

**Discord:**
```
User1: p!t @User2
Bot: User2, User1 wants to trade with you! Check your DMs.
```

**User2's DM:**
```
Bot: Trade Request
    User1 wants to trade with you!
    
    How to trade:
    1. Wait for both players to accept
    2. Reply with card codes or amounts (e.g., 583 or 500 pd or 2 sleeves)
    3. Use p!t c to confirm the trade
    
    Trade ID: abc-def-123
    
    [Accept] [Decline]
```

**User2 clicks Accept**

**User1's DM:**
```
User1: 583
Bot: Added 1 card(s) to the trade!

User1: 100 pd
Bot: Added 100 PD to the trade!
```

**User2's DM:**
```
User2: 456
Bot: Added 1 card(s) to the trade!

User2: 50 pd
Bot: Added 50 PD to the trade!
```

**User1 confirms:**
```
User1: p!t c
Bot: Trade Completed!
     User1 gave: 1 card(s), 100 PD
     User2 gave: 1 card(s), 50 PD
```

**Result:**
- User1 now owns card 456, loses 100 PD, gains 50 PD
- User2 now owns card 583, loses 50 PD, gains 100 PD
