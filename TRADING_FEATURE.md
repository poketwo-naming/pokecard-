# Trading Feature Guide

## Overview

The trading feature allows users to trade Pokecards, Pokédollars (PD), and sleeves with each other. Everything happens in the channel - no DMs required! Only the person who is asked to trade needs to accept via a button, then both players add items and confirm.

## Commands

### View Your Card Codes

```
p!tcodes
p!tcodes 2
p!trade_codes
```

View all your card codes that you can use in trades. Shows up to 25 cards per page.

**Example:**
```
p!tcodes
Bot: Shows all your card codes in an easy-to-copy format
```

### Initiating a Trade

```
p!t <user>
p!trade <user>
```

Initiates a trade request with another user in the channel. The responder will see an Accept/Decline button.

**Example:**
```
p!t @john
```

### Viewing Trade Status

```
p!t
p!trade
```

View the current active trade status showing what each player has offered.

**Example output:**
```
Trade Status
Initiator (@john) offers: 1 card(s), 100 PD
Responder (@jane) offers: 2 card(s), 50 PD
Status: ✅ Accepted
```

### Cancelling a Trade

```
p!t x
p!trade x
```

Cancels your active trade. Either player can cancel at any time before confirmation.

**Example:**
```
p!t x
```

### Adding Items to a Trade

```
p!ta <items>
p!trade_add <items>
p!tadd <items>
```

Add items to your side of the trade. Use this command in the channel. You can add items multiple times!

**Format:**
- All cards: `p!ta all` - Adds every card from your inventory
- Single card: `p!ta 583`
- Multiple cards: `p!ta 583 456 789` - Add multiple cards in one message
- Pokédollars: `p!ta 500pd` or `p!ta 1000pd`
- Sleeves: `p!ta 2sleeves` or `p!ta 5sleeves`
- Combination: `p!ta 583 456 100pd 2sleeves`

**Examples:**
```
p!ta 583
p!ta 583 456 789
p!ta all
p!ta 500pd
p!ta 2sleeves
p!ta 583 456 100pd
```

Each player can add items as many times as they want. Each time you add items, the trade status embed updates showing all items currently in the trade.

### Confirming a Trade

```
p!t c
p!trade confirm
p!tc
p!tconf
```

**Both players must confirm the trade for it to complete.** When you confirm, you will either:
- See "Trade Completed!" if the other player has also confirmed
- See "Waiting for the other player to confirm..." if waiting for them

**Flow:**
1. Initiator uses `p!t <user>` to start trade (in channel)
2. Responder clicks Accept button (in the same channel)
3. Both players use `p!ta` to add items (in the same channel)
4. **Both players** use `p!t c` to confirm and complete (trade only completes when both confirm)

## Trade Details

- **Trade Timeout:** 1 hour - trades expire if not completed within this time
- **Trade State:** Stored in `trades` table with status: pending → completed/declined/cancelled
- **Card Transfer:** Cards are transferred with full ownership, including freshness rating and sleeves
- **PD Transfer:** Pokédollars are transferred directly
- **Sleeve Transfer:** Sleeves are transferred as individual items
- **Channel-based:** Everything happens in the channel - no DMs required
- **View Status:** Use `p!t` to see what each player has offered
- **Cancel Anytime:** Either player can cancel with `p!t x` before confirmation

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
    responder_accepted INTEGER NOT NULL DEFAULT 0,
    initiator_confirmed INTEGER NOT NULL DEFAULT 0,
    responder_confirmed INTEGER NOT NULL DEFAULT 0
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

### New Commands
- `p!t <user>` / `p!trade <user>` - Initiate trade
- `p!ta <items>` / `p!trade_add <items>` / `p!tadd <items>` - Add items to trade
- `p!t c` / `p!tc` / `p!tconf` / `p!trade confirm` - Confirm trade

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

**Channel:**
```
User1: p!t @User2
Bot: Trade Request
     User1 wants to trade with User2!
     
     [Accept] [Decline]
```

**User2 clicks Accept button**

**View trade status:**
```
User1: p!t
Bot: Trade Status
     User1 offers: *(nothing yet)*
     User2 offers: *(nothing yet)*
     Status: ✅ Accepted
```

**Add items:**
```
User1: p!ta 583 100pd
Bot: Items Added to Trade
     Added: 1 card(s), 100 PD
     Trade ID: abc-def-123

User1: p!t
Bot: Trade Status
     User1 offers: 1 card(s), 100 PD
     User2 offers: *(nothing yet)*
     Status: ✅ Accepted
```

**Other player adds items:**
```
User2: p!ta 456 50pd
Bot: Items Added to Trade
     Added: 1 card(s), 50 PD
     Trade ID: abc-def-123

User2: p!t
Bot: Trade Status
     User1 offers: 1 card(s), 100 PD
     User2 offers: 1 card(s), 50 PD
     Status: ✅ Accepted
```

**Confirm the trade:**
```
User1: p!t c
Bot: ✅ You have confirmed the trade. Waiting for the other player to confirm...

User2: p!t c
Bot: Trade Completed!
     You gave: 1 card(s), 50 PD
     User1 gave: 1 card(s), 100 PD
```

**Result:**
- User1 now owns card 456, loses 100 PD, gains 50 PD
- User2 now owns card 583, loses 50 PD, gains 100 PD

## Multiple Additions Example

Users can add items as many times as they want:

```
User1: p!t @User2
Bot: Trade Request...
     [Accept] [Decline]

User2: (clicks Accept)

User1: p!ta 583 456
Bot: Trade Status
     🔵 User1 offers: Cards (2): • 583 • 456
     🔴 User2 offers: *(nothing yet)*

User2: p!ta 100pd 2sleeves
Bot: Trade Status
     🔵 User1 offers: Cards (2): • 583 • 456
     🔴 User2 offers: PD: 100, Sleeves: 2

User1: p!ta 50pd
Bot: Trade Status
     🔵 User1 offers: Cards (2): • 583 • 456, PD: 50
     🔴 User2 offers: PD: 100, Sleeves: 2

User2: p!ta 789
Bot: Trade Status
     🔵 User1 offers: Cards (2): • 583 • 456, PD: 50
     🔴 User2 offers: Cards (1): • 789, PD: 100, Sleeves: 2
```

## Add All Cards Example

Add your entire inventory with one command:

```
User1: p!t @User2
Bot: Trade Request...
     [Accept] [Decline]

User2: (clicks Accept)

User1: p!ta all
Bot: Trade Status
     🔵 User1 offers: Cards (47): • 583 • 456 • 789 ... (all 47 cards listed)
     🔴 User2 offers: *(nothing yet)*

User2: p!ta all
Bot: Trade Status
     🔵 User1 offers: Cards (47): • 583 • 456 • 789 ...
     🔴 User2 offers: Cards (52): • 999 • 888 • 777 ...
```

**Cancel instead of confirming:**
```
User1: p!t x
Bot: Trade Cancelled
     The trade has been cancelled.
```
