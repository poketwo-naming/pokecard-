import json
import hashlib
import math
import random
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from drop_logic import (
    POKEVALUES_RARITIES,
    RARITY_WEIGHTS,
    drop_rarity,
    pokevalues_rarity,
    release_pokedollars,
)


PAGE_SIZE = 20
MARKET_PAGE_SIZE = 10
WISHLIST_LIMIT = 15
FRESHNESS_STARS = 5
FRESHNESS_DAYS = 7
FRESHNESS_SECONDS = FRESHNESS_DAYS * 24 * 60 * 60
GRADE_LABELS = (
    "Poor",
    "Poor",
    "Good",
    "Very Good",
    "Very Good-Excellent",
    "Excellent",
    "Excellent-Mint",
    "Near Mint",
    "Near Mint-Mint",
    "Mint",
    "Gem Mint",
)

# Users with no cooldown
NO_COOLDOWN_USERS = {729509574486523907}


class DropExpiredError(Exception):
    pass


class CardAlreadyClaimedError(Exception):
    pass


class ClaimContestClosedError(Exception):
    pass


class CardClaimCooldownError(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__("You are on cooldown for claiming cards.")


class WishlistFullError(Exception):
    pass


class WishlistDuplicateError(Exception):
    pass


class TradeNotFoundError(Exception):
    pass


class TradeExpiredError(Exception):
    pass


class InsufficientItemsError(Exception):
    pass


class MarketListingNotFoundError(Exception):
    pass


class InventoryStore:
    def __init__(self, path: Path):
        self.path = path

    @staticmethod
    def _sync_active_print_numbers(
        connection: sqlite3.Connection, card_ids: set[str] | None = None
    ) -> None:
        condition = ""
        parameters: tuple[str, ...] = ()
        if card_ids is not None:
            if not card_ids:
                return
            placeholders = ",".join("?" for _ in card_ids)
            condition = f" WHERE card_id IN ({placeholders})"
            parameters = tuple(card_ids)

        rows = connection.execute(
            f"""
            SELECT card_code, card_id
            FROM inventory
            {condition}
            ORDER BY card_id, claimed_at, rowid
            """,
            parameters,
        ).fetchall()
        next_prints: dict[str, int] = {}
        for row in rows:
            print_number = next_prints.get(row["card_id"], 0) + 1
            next_prints[row["card_id"]] = print_number
            connection.execute(
                "UPDATE inventory SET print_number = ? WHERE card_code = ?",
                (print_number, row["card_code"]),
            )

        if card_ids is None:
            connection.execute("DELETE FROM card_prints")
            affected_counts = next_prints
        else:
            connection.executemany(
                "DELETE FROM card_prints WHERE card_id = ?",
                ((card_id,) for card_id in card_ids),
            )
            affected_counts = next_prints

        connection.executemany(
            "INSERT INTO card_prints(card_id, print_count) VALUES (?, ?)",
            affected_counts.items(),
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS drop_sessions (
                    drop_id TEXT PRIMARY KEY,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER,
                    dropper_id INTEGER NOT NULL,
                    cards_json TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inventory (
                    card_code TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    card_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    set_name TEXT NOT NULL,
                    number TEXT,
                    image_url TEXT,
                    rarity TEXT,
                    print_number INTEGER NOT NULL DEFAULT 1,
                    claimed_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS card_prints (
                    card_id TEXT PRIMARY KEY,
                    print_count INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_cooldowns (
                    owner_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    available_at INTEGER NOT NULL,
                    PRIMARY KEY(owner_id, action)
                );
                CREATE INDEX IF NOT EXISTS inventory_owner_idx
                    ON inventory(owner_id, claimed_at, card_code);
                CREATE TABLE IF NOT EXISTS drop_claims (
                    drop_id TEXT NOT NULL REFERENCES drop_sessions(drop_id) ON DELETE CASCADE,
                    slot INTEGER NOT NULL CHECK(slot BETWEEN 0 AND 2),
                    owner_id INTEGER NOT NULL,
                    card_code TEXT NOT NULL UNIQUE REFERENCES inventory(card_code),
                    PRIMARY KEY(drop_id, slot)
                );
                CREATE TABLE IF NOT EXISTS claim_contests (
                    drop_id TEXT NOT NULL REFERENCES drop_sessions(drop_id) ON DELETE CASCADE,
                    slot INTEGER NOT NULL CHECK(slot BETWEEN 0 AND 2),
                    ends_at REAL NOT NULL,
                    PRIMARY KEY(drop_id, slot)
                );
                CREATE TABLE IF NOT EXISTS claim_contestants (
                    drop_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    owner_id INTEGER NOT NULL,
                    PRIMARY KEY(drop_id, slot, owner_id),
                    FOREIGN KEY(drop_id, slot) REFERENCES claim_contests(drop_id, slot) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS wishlist (
                    owner_id INTEGER NOT NULL,
                    card_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    set_name TEXT NOT NULL,
                    image_url TEXT,
                    number TEXT,
                    PRIMARY KEY(owner_id, card_id)
                );
                CREATE INDEX IF NOT EXISTS wishlist_card_idx ON wishlist(card_id);
                CREATE TABLE IF NOT EXISTS wishlist_settings (
                    owner_id INTEGER PRIMARY KEY,
                    notifications INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS card_metadata (
                    card_code TEXT PRIMARY KEY REFERENCES inventory(card_code) ON DELETE CASCADE,
                    nickname TEXT,
                    tag TEXT
                );
                CREATE TABLE IF NOT EXISTS tags (
                    owner_id INTEGER NOT NULL,
                    tag_key TEXT NOT NULL,
                    name TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY(owner_id, tag_key)
                );
                CREATE TABLE IF NOT EXISTS card_tags (
                    owner_id INTEGER NOT NULL,
                    tag_key TEXT NOT NULL,
                    card_code TEXT NOT NULL,
                    PRIMARY KEY(owner_id, tag_key, card_code),
                    FOREIGN KEY(card_code) REFERENCES inventory(card_code) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS booster_bonuses (
                    owner_id INTEGER PRIMARY KEY,
                    drop_uses INTEGER NOT NULL DEFAULT 0,
                    grab_uses INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS daily_shops (
                    owner_id INTEGER NOT NULL,
                    shop_date TEXT NOT NULL,
                    offers_json TEXT NOT NULL,
                    PRIMARY KEY(owner_id, shop_date)
                );
                CREATE TABLE IF NOT EXISTS activity_drop_settings (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL,
                    role_id INTEGER,
                    message_count INTEGER NOT NULL DEFAULT 0,
                    last_drop INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS activity_drop_users (
                    guild_id INTEGER NOT NULL REFERENCES activity_drop_settings(guild_id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL,
                    last_message INTEGER NOT NULL,
                    PRIMARY KEY(guild_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS additional_drop_channels (
                    guild_id INTEGER NOT NULL REFERENCES activity_drop_settings(guild_id) ON DELETE CASCADE,
                    channel_id INTEGER NOT NULL,
                    PRIMARY KEY(guild_id, channel_id)
                );
                CREATE TABLE IF NOT EXISTS card_drops (
                    card_code TEXT PRIMARY KEY REFERENCES inventory(card_code) ON DELETE CASCADE,
                    dropper_id INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_items (
                    owner_id INTEGER PRIMARY KEY,
                    pokedollars INTEGER NOT NULL DEFAULT 0,
                    sleeves INTEGER NOT NULL DEFAULT 0,
                    golden_bottle_caps INTEGER NOT NULL DEFAULT 0,
                    last_daily INTEGER NOT NULL DEFAULT 0,
                    daily_streak INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS market_listings (
                    card_code TEXT PRIMARY KEY,
                    seller_id INTEGER NOT NULL,
                    currency TEXT NOT NULL CHECK(currency IN ('pd', 'gbc')),
                    price INTEGER NOT NULL CHECK(price > 0),
                    listed_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS market_listed_idx
                    ON market_listings(listed_at, card_code);
                CREATE TABLE IF NOT EXISTS card_sleeves (
                    card_code TEXT PRIMARY KEY REFERENCES inventory(card_code) ON DELETE CASCADE,
                    has_sleeve INTEGER NOT NULL DEFAULT 0,
                    preserved_freshness INTEGER NOT NULL DEFAULT 5
                );
                CREATE TABLE IF NOT EXISTS card_grades (
                    card_code TEXT PRIMARY KEY REFERENCES inventory(card_code) ON DELETE CASCADE,
                    grade INTEGER NOT NULL CHECK(grade BETWEEN 0 AND 10),
                    grade_label TEXT NOT NULL,
                    certification_code TEXT NOT NULL UNIQUE,
                    graded_at INTEGER NOT NULL,
                    payment_currency TEXT NOT NULL CHECK(payment_currency IN ('pd', 'gbc'))
                );
                CREATE TABLE IF NOT EXISTS trades (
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
                CREATE INDEX IF NOT EXISTS trades_responder_idx
                    ON trades(responder_id, status, expires_at);
                """
            )
            
            # Migration: Add dropper_id column to drop_sessions if it doesn't exist
            drop_sessions_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(drop_sessions)")
            }
            if "dropper_id" not in drop_sessions_columns:
                connection.execute(
                    "ALTER TABLE drop_sessions ADD COLUMN dropper_id INTEGER NOT NULL DEFAULT 0"
                )
            
            # Migration: Add print_number column to inventory if it doesn't exist
            inventory_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(inventory)")
            }
            if "print_number" not in inventory_columns:
                connection.execute(
                    "ALTER TABLE inventory ADD COLUMN print_number INTEGER NOT NULL DEFAULT 1"
                )
            if "number" not in inventory_columns:
                connection.execute("ALTER TABLE inventory ADD COLUMN number TEXT")
            
            # Migration: Add preserved_freshness column to card_sleeves if it doesn't exist
            card_sleeves_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(card_sleeves)")
            }
            if "preserved_freshness" not in card_sleeves_columns:
                connection.execute(
                    "ALTER TABLE card_sleeves ADD COLUMN preserved_freshness INTEGER NOT NULL DEFAULT 5"
                )

            # Migration: Add confirmation columns to trades table if they don't exist
            trades_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(trades)")
            }
            if "initiator_confirmed" not in trades_columns:
                connection.execute(
                    "ALTER TABLE trades ADD COLUMN initiator_confirmed INTEGER NOT NULL DEFAULT 0"
                )
            if "responder_confirmed" not in trades_columns:
                connection.execute(
                    "ALTER TABLE trades ADD COLUMN responder_confirmed INTEGER NOT NULL DEFAULT 0"
                )
            activity_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(activity_drop_settings)")
            }
            if "role_id" not in activity_columns:
                connection.execute(
                    "ALTER TABLE activity_drop_settings ADD COLUMN role_id INTEGER"
                )
            user_item_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(user_items)")
            }
            if "golden_bottle_caps" not in user_item_columns:
                connection.execute(
                    "ALTER TABLE user_items ADD COLUMN golden_bottle_caps INTEGER NOT NULL DEFAULT 0"
                )

            self._sync_active_print_numbers(connection)
            connection.execute(
                """
                INSERT INTO wishlist_settings(owner_id, notifications)
                SELECT DISTINCT owner_id, 1 FROM wishlist
                WHERE 1
                ON CONFLICT(owner_id) DO NOTHING
                """
            )

    def set_activity_drop_channel(self, guild_id: int, channel_id: int) -> None:
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO activity_drop_settings(guild_id, channel_id)
                   VALUES (?, ?)
                   ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id""",
                (guild_id, channel_id),
            )

    def add_drop_channel(self, guild_id: int, channel_id: int) -> None:
        with self._connection() as connection:
            setting = connection.execute(
                "SELECT 1 FROM activity_drop_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
            if setting is None:
                connection.execute(
                    "INSERT INTO activity_drop_settings(guild_id, channel_id) VALUES (?, ?)",
                    (guild_id, channel_id),
                )
            connection.execute(
                """
                INSERT INTO additional_drop_channels(guild_id, channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id, channel_id) DO NOTHING
                """,
                (guild_id, channel_id),
            )

    def reconcile_catalog_card_ids(
        self, cards: Iterable[dict[str, Any]]
    ) -> None:
        aliases: dict[tuple[str, str, str, str], tuple[str, str]] = {}
        for card in cards:
            legacy_id = card.get("legacy_id")
            if legacy_id is None or str(legacy_id) == str(card["id"]):
                continue
            key = (
                str(legacy_id),
                str(card.get("name") or "").casefold(),
                str(card.get("set_name") or "").casefold(),
                str(card.get("image_url") or "").casefold(),
            )
            aliases[key] = (str(card["id"]), str(card.get("number") or ""))
        if not aliases:
            return

        with self._connection() as connection:
            inventory_rows = connection.execute(
                """
                SELECT card_code, card_id, name, set_name, image_url
                FROM inventory
                """
            ).fetchall()
            for row in inventory_rows:
                canonical = aliases.get((
                    str(row["card_id"]),
                    str(row["name"]).casefold(),
                    str(row["set_name"]).casefold(),
                    str(row["image_url"] or "").casefold(),
                ))
                if canonical is not None:
                    canonical_id, number = canonical
                    connection.execute(
                        """
                        UPDATE inventory SET card_id = ?, number = ?
                        WHERE card_code = ?
                        """,
                        (canonical_id, number, row["card_code"]),
                    )

            wishlist_rows = connection.execute(
                """
                SELECT owner_id, card_id, name, set_name, image_url
                FROM wishlist
                """
            ).fetchall()
            for row in wishlist_rows:
                canonical = aliases.get((
                    str(row["card_id"]),
                    str(row["name"]).casefold(),
                    str(row["set_name"]).casefold(),
                    str(row["image_url"] or "").casefold(),
                ))
                if canonical is None:
                    continue
                canonical_id, _ = canonical
                target_exists = connection.execute(
                    """
                    SELECT 1 FROM wishlist
                    WHERE owner_id = ? AND card_id = ?
                    """,
                    (row["owner_id"], canonical_id),
                ).fetchone()
                if target_exists:
                    connection.execute(
                        """
                        DELETE FROM wishlist
                        WHERE owner_id = ? AND card_id = ?
                        """,
                        (row["owner_id"], row["card_id"]),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE wishlist SET card_id = ?
                        WHERE owner_id = ? AND card_id = ?
                        """,
                        (canonical_id, row["owner_id"], row["card_id"]),
                    )

            self._sync_active_print_numbers(connection)

    def set_activity_drop_role(self, guild_id: int, role_id: int) -> bool:
        with self._connection() as connection:
            result = connection.execute(
                "UPDATE activity_drop_settings SET role_id = ? WHERE guild_id = ?",
                (role_id, guild_id),
            )
            return result.rowcount == 1

    def activity_drop_role(self, guild_id: int) -> int | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT role_id FROM activity_drop_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return row["role_id"] if row and row["role_id"] is not None else None

    def activity_drop_channel(self, guild_id: int) -> int | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT channel_id FROM activity_drop_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return row["channel_id"] if row is not None else None

    def is_drop_channel(self, guild_id: int, channel_id: int) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT 1
                FROM activity_drop_settings p
                WHERE p.guild_id = ? AND p.channel_id = ?
                UNION ALL
                SELECT 1
                FROM additional_drop_channels a
                WHERE a.guild_id = ? AND a.channel_id = ?
                LIMIT 1
                """,
                (guild_id, channel_id, guild_id, channel_id),
            ).fetchone()
        return row is not None

    def drop_channels(self, guild_id: int) -> list[int]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT channel_id FROM activity_drop_settings WHERE guild_id = ?
                UNION
                SELECT channel_id FROM additional_drop_channels WHERE guild_id = ?
                ORDER BY channel_id
                """,
                (guild_id, guild_id),
            ).fetchall()
        return [row["channel_id"] for row in rows]

    def record_activity(
        self, guild_id: int, user_id: int, now: int, threshold: int,
        user_interval: int, drop_interval: int,
    ) -> int | None:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            setting = connection.execute(
                "SELECT channel_id, message_count, last_drop FROM activity_drop_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
            if setting is None:
                return None
            previous = connection.execute(
                "SELECT last_message FROM activity_drop_users WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            if previous is not None and now - previous["last_message"] < user_interval:
                return None
            connection.execute(
                "DELETE FROM activity_drop_users WHERE guild_id = ? AND last_message <= ?",
                (guild_id, now - user_interval),
            )
            connection.execute(
                """INSERT INTO activity_drop_users(guild_id, user_id, last_message)
                   VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET last_message = excluded.last_message""",
                (guild_id, user_id, now),
            )
            count = min(threshold, setting["message_count"] + 1)
            connection.execute(
                "UPDATE activity_drop_settings SET message_count = ? WHERE guild_id = ?",
                (count, guild_id),
            )
            if count >= threshold and (not setting["last_drop"] or now - setting["last_drop"] >= drop_interval):
                return setting["channel_id"]
            return None

    def finish_activity_drop(self, guild_id: int, now: int) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE activity_drop_settings SET message_count = 0, last_drop = ? WHERE guild_id = ?",
                (now, guild_id),
            )

    def create_drop(
        self,
        channel_id: int,
        cards: list[dict[str, Any]],
        expires_at: int,
        dropper_id: int,
    ) -> str:
        if len(cards) != 3:
            raise ValueError("A drop must contain exactly three cards")

        drop_id = uuid.uuid4().hex
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO drop_sessions(drop_id, channel_id, dropper_id, cards_json, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (drop_id, channel_id, dropper_id, json.dumps(cards), expires_at),
            )
        return drop_id

    def set_drop_message(
        self, drop_id: str, message_id: int, expires_at: int
    ) -> None:
        with self._connection() as connection:
            result = connection.execute(
                "UPDATE drop_sessions SET message_id = ?, expires_at = ? WHERE drop_id = ?",
                (message_id, expires_at, drop_id),
            )
            if result.rowcount != 1:
                raise DropExpiredError("This drop is no longer available.")

    def pending_drops(self, now: int | None = None) -> list[dict[str, Any]]:
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM drop_sessions WHERE expires_at <= ? AND message_id IS NULL",
                (current_time,),
            )
            rows = connection.execute(
                """
                SELECT drop_id, channel_id, message_id, cards_json, expires_at, dropper_id
                FROM drop_sessions
                WHERE message_id IS NOT NULL
                """,
            ).fetchall()
            drops = []
            for row in rows:
                claimed_slots = connection.execute(
                    "SELECT slot FROM drop_claims WHERE drop_id = ?",
                    (row["drop_id"],),
                ).fetchall()
                drops.append(
                    {
                        "drop_id": row["drop_id"],
                        "channel_id": row["channel_id"],
                        "message_id": row["message_id"],
                        "cards": json.loads(row["cards_json"]),
                        "expires_at": row["expires_at"],
                        "dropper_id": row["dropper_id"],
                        "claimed_slots": {claim["slot"] for claim in claimed_slots},
                    }
                )
            return drops

    def remove_drop(self, drop_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM drop_sessions WHERE drop_id = ?", (drop_id,)
            )

    def join_claim_contest(
        self, drop_id: str, slot: int, owner_id: int,
        now: float | None = None,
    ) -> tuple[float, bool]:
        if slot not in range(3):
            raise ValueError("Invalid drop card slot")
        # Check if user has no cooldown
        if owner_id not in NO_COOLDOWN_USERS:
            with self._connection() as connection:
                current_time = time.time() if now is None else now
                bonus = connection.execute(
                    "SELECT grab_uses FROM booster_bonuses WHERE owner_id = ?",
                    (owner_id,),
                ).fetchone()
                has_grab_bonus = bool(bonus and bonus["grab_uses"] > 0)
                cooldown = connection.execute(
                    "SELECT available_at FROM user_cooldowns WHERE owner_id = ? AND action = 'claim'",
                    (owner_id,),
                ).fetchone()
                if cooldown and cooldown["available_at"] > current_time and not has_grab_bonus:
                    raise CardClaimCooldownError(math.ceil(cooldown["available_at"] - current_time))
        
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current_time = time.time() if now is None else now
            drop = connection.execute(
                "SELECT expires_at FROM drop_sessions WHERE drop_id = ?", (drop_id,)
            ).fetchone()
            if drop is None or drop["expires_at"] <= current_time:
                raise DropExpiredError("This drop has expired.")
            if connection.execute(
                "SELECT 1 FROM drop_claims WHERE drop_id = ? AND slot = ?",
                (drop_id, slot),
            ).fetchone():
                raise CardAlreadyClaimedError("That card has already been claimed.")
            contest = connection.execute(
                "SELECT ends_at FROM claim_contests WHERE drop_id = ? AND slot = ?",
                (drop_id, slot),
            ).fetchone()
            if contest:
                ends_at = contest["ends_at"]
                if ends_at <= current_time:
                    raise ClaimContestClosedError("This contest has ended.")
            else:
                ends_at = current_time + 5
                connection.execute(
                    "INSERT INTO claim_contests(drop_id, slot, ends_at) VALUES (?, ?, ?)",
                    (drop_id, slot, ends_at),
                )
            result = connection.execute(
                "INSERT OR IGNORE INTO claim_contestants(drop_id, slot, owner_id) VALUES (?, ?, ?)",
                (drop_id, slot, owner_id),
            )
            return ends_at, result.rowcount == 1

    def claim_contests(self, drop_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            contests = connection.execute(
                "SELECT slot, ends_at FROM claim_contests WHERE drop_id = ?", (drop_id,)
            ).fetchall()
            return [dict(row) for row in contests]

    def claim_contestants(self, drop_id: str, slot: int) -> list[int]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT owner_id FROM claim_contestants WHERE drop_id = ? AND slot = ?",
                (drop_id, slot),
            ).fetchall()
            return [row["owner_id"] for row in rows]

    def remove_claim_contest(self, drop_id: str, slot: int) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM claim_contests WHERE drop_id = ? AND slot = ?",
                (drop_id, slot),
            )

    def booster_bonus(self, owner_id: int) -> dict[str, int]:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT drop_uses, grab_uses
                FROM booster_bonuses
                WHERE owner_id = ?
                """,
                (owner_id,),
            ).fetchone()
        return (
            {"drop_uses": row["drop_uses"], "grab_uses": row["grab_uses"]}
            if row else {"drop_uses": 0, "grab_uses": 0}
        )

    def grant_booster_bonus(self, owner_id: int, card: dict[str, Any]) -> dict[str, int]:
        name = f"{card.get('name') or ''}".casefold()
        if "booster pack" in name:
            drop_uses, grab_uses = 2, 2
        elif "booster box" in name:
            drop_uses, grab_uses = 4, 4
        else:
            return self.booster_bonus(owner_id)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO booster_bonuses(owner_id, drop_uses, grab_uses)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    drop_uses = booster_bonuses.drop_uses + excluded.drop_uses,
                    grab_uses = booster_bonuses.grab_uses + excluded.grab_uses
                """,
                (owner_id, drop_uses, grab_uses),
            )
        return self.booster_bonus(owner_id)

    def consume_booster_drop(self, owner_id: int) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT drop_uses FROM booster_bonuses WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()
            if not row or row["drop_uses"] < 1:
                return False
            connection.execute(
                """
                UPDATE booster_bonuses
                SET drop_uses = drop_uses - 1
                WHERE owner_id = ?
                """,
                (owner_id,),
            )
            connection.commit()
        return True

    def consume_booster_grab(self, owner_id: int) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT grab_uses FROM booster_bonuses WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()
            if not row or row["grab_uses"] < 1:
                return False
            connection.execute(
                """
                UPDATE booster_bonuses
                SET grab_uses = grab_uses - 1
                WHERE owner_id = ?
                """,
                (owner_id,),
            )
            connection.commit()
        return True

    def claim_card(
        self,
        drop_id: str,
        slot: int,
        owner_id: int,
        now: int | None = None,
        cooldown_seconds: int = 600,
        contest: bool = False,
        bypass_cooldown: bool = False,
    ) -> dict[str, Any]:
        if cooldown_seconds < 0:
            raise ValueError("Cooldown duration cannot be negative")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current_time = int(time.time()) if now is None else now
            try:
                drop = connection.execute(
                    """
                    SELECT cards_json, expires_at, dropper_id
                    FROM drop_sessions WHERE drop_id = ?
                    """,
                    (drop_id,),
                ).fetchone()
                if drop is None:
                    raise DropExpiredError("This drop has expired.")
                if contest:
                    entry = connection.execute(
                        """
                        SELECT c.ends_at FROM claim_contests c
                        JOIN claim_contestants p ON p.drop_id = c.drop_id AND p.slot = c.slot
                        WHERE c.drop_id = ? AND c.slot = ? AND p.owner_id = ?
                        """,
                        (drop_id, slot, owner_id),
                    ).fetchone()
                    if not entry or entry["ends_at"] > (time.time() if now is None else now):
                        raise ClaimContestClosedError("This contest is not ready.")
                elif drop["expires_at"] <= current_time:
                    raise DropExpiredError("This drop has expired.")

                if slot not in range(3):
                    raise ValueError("Invalid drop card slot")

                already_claimed = connection.execute(
                    "SELECT 1 FROM drop_claims WHERE drop_id = ? AND slot = ?",
                    (drop_id, slot),
                ).fetchone()
                if already_claimed:
                    raise CardAlreadyClaimedError("That card has already been claimed.")

                # Check cooldown only if user is not exempt
                if not bypass_cooldown and owner_id not in NO_COOLDOWN_USERS:
                    bonus_row = connection.execute(
                        "SELECT grab_uses FROM booster_bonuses WHERE owner_id = ?",
                        (owner_id,),
                    ).fetchone()
                    has_grab_bonus = bool(
                        bonus_row and bonus_row["grab_uses"] > 0
                    )
                    cooldown = connection.execute(
                        """
                        SELECT available_at FROM user_cooldowns
                        WHERE owner_id = ? AND action = 'claim'
                        """,
                        (owner_id,),
                    ).fetchone()
                    if cooldown and cooldown["available_at"] > current_time and not has_grab_bonus:
                        raise CardClaimCooldownError(
                            cooldown["available_at"] - current_time
                        )
                    if has_grab_bonus:
                        connection.execute(
                            """
                            UPDATE booster_bonuses
                            SET grab_uses = grab_uses - 1
                            WHERE owner_id = ?
                            """,
                            (owner_id,),
                        )

                card = json.loads(drop["cards_json"])[slot]
                card_code = uuid.uuid4().hex[:12].upper()
                while connection.execute(
                    "SELECT 1 FROM inventory WHERE card_code = ?", (card_code,)
                ).fetchone():
                    card_code = uuid.uuid4().hex[:12].upper()

                previous_print = connection.execute(
                    "SELECT print_count FROM card_prints WHERE card_id = ?",
                    (str(card["id"]),),
                ).fetchone()
                print_number = (
                    previous_print["print_count"] + 1 if previous_print else 1
                )
                connection.execute(
                    """
                    INSERT INTO card_prints(card_id, print_count)
                    VALUES (?, ?)
                    ON CONFLICT(card_id) DO UPDATE SET
                        print_count = excluded.print_count
                    """,
                    (str(card["id"]), print_number),
                )
                connection.execute(
                    """
                    INSERT INTO inventory(
                        card_code, owner_id, card_id, name, set_name, number,
                        image_url, rarity, print_number, claimed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        card_code,
                        owner_id,
                        str(card["id"]),
                        card["name"],
                        card["set_name"],
                        card.get("number"),
                        card.get("image_url"),
                        card.get("rarity"),
                        print_number,
                        current_time,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO drop_claims(drop_id, slot, owner_id, card_code)
                    VALUES (?, ?, ?, ?)
                    """,
                    (drop_id, slot, owner_id, card_code),
                )
                connection.execute(
                    "INSERT INTO card_drops(card_code, dropper_id) VALUES (?, ?)",
                    (card_code, drop["dropper_id"]),
                )
                connection.execute(
                    """
                    INSERT INTO user_cooldowns(owner_id, action, available_at)
                    VALUES (?, 'claim', ?)
                    ON CONFLICT(owner_id, action) DO UPDATE SET
                        available_at = excluded.available_at
                    """,
                    (owner_id, current_time + cooldown_seconds),
                )
                if contest:
                    connection.execute(
                        "DELETE FROM claim_contests WHERE drop_id = ? AND slot = ?",
                        (drop_id, slot),
                    )
                connection.commit()
            finally:
                if connection.in_transaction:
                    connection.rollback()

        self.grant_booster_bonus(owner_id, card)
        return {**card, "card_code": card_code, "print_number": print_number}

    def inventory_page(
        self, owner_id: int, page: int, category: str | None = None,
        query: str | None = None, order: str = "time",
        rarity: str | None = None, sleeved: bool = False,
        graded: bool = False, filters: dict[str, Any] | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        if page < 1:
            raise ValueError("Page numbers start at 1")
        rarity_values: list[str] | None = None
        if filters:
            rarity = filters.get("rarity", rarity)
            rarity_values = filters.get("rarities")
            sleeved = bool(filters.get("sleeved", sleeved))
            graded = bool(filters.get("graded", graded))
        allowed_categories = {
            "n", "s", "p", "sl", "graded", "common", "uncommon", "rare",
            "special", "full_art_special", "rainbow", "full_art_rare",
            "gold", "shiny", "energy",
        }
        if category is not None and category not in allowed_categories:
            raise ValueError("Unknown inventory filter")
        if category is not None and category not in {"sl", "graded"} and not query:
            raise ValueError("Inventory filters require a query")
        if order not in {"rarity", "time", "wishlist", "set", "alphabetic"}:
            raise ValueError("Unknown inventory order")

        offset = (page - 1) * PAGE_SIZE
        condition = ""
        filter_values: tuple[Any, ...] = ()
        rarity_categories = {
            "common", "uncommon", "rare", "special", "full_art_special",
            "rainbow", "full_art_rare", "gold", "shiny", "energy",
        }
        if category in rarity_categories:
            rarity = category
            category = None
        conditions: list[str] = []
        filter_values_list: list[Any] = []
        if sleeved or category == "sl":
            conditions.append(
                "EXISTS (SELECT 1 FROM card_sleeves cs "
                "WHERE cs.card_code = i.card_code AND cs.has_sleeve = 1)"
            )
        if graded or category == "graded":
            conditions.append(
                "EXISTS (SELECT 1 FROM card_grades cg "
                "WHERE cg.card_code = i.card_code)"
            )

        if filters:
            def add_multi_column_filter(column: str, values: list[str]) -> None:
                clauses = []
                for value in values:
                    escaped = (
                        str(value).replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                    )
                    clauses.append(f"{column} LIKE ? ESCAPE '\\'")
                    filter_values_list.append(f"%{escaped}%")
                if clauses:
                    conditions.append("(" + " OR ".join(clauses) + ")")

            add_multi_column_filter("i.name", filters.get("names", []))
            add_multi_column_filter("i.set_name", filters.get("sets", []))
            add_multi_column_filter("i.name", filters.get("pokemon", []))
            for tag_name in filters.get("tags", []):
                tag_key = str(tag_name).strip().casefold()
                if not tag_key:
                    continue
                conditions.append(
                    "EXISTS ("
                    "SELECT 1 FROM card_tags ct "
                    "JOIN tags t ON t.owner_id = ct.owner_id "
                    "AND t.tag_key = ct.tag_key "
                    "WHERE ct.owner_id = ? "
                    "AND ct.card_code = i.card_code "
                    "AND ct.tag_key = ?"
                    ")"
                )
                filter_values_list.extend((owner_id, tag_key))
        elif category is not None and category not in {"sl", "graded"}:
            escaped_query = (
                str(query).replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            column = "i.set_name" if category == "s" else "i.name"
            conditions.append(f"{column} LIKE ? ESCAPE '\\'")
            filter_values_list.append(f"%{escaped_query}%")

        condition = (" AND " + " AND ".join(conditions)) if conditions else ""
        filter_values = tuple(filter_values_list)

        if order == "rarity":
            order_by = "i.claimed_at DESC, i.rowid DESC"
        elif order == "wishlist":
            order_by = (
                "(SELECT COUNT(*) FROM wishlist w WHERE w.card_id = i.card_id) DESC, "
                "i.claimed_at DESC, i.rowid DESC"
            )
        elif order == "set":
            order_by = (
                "i.set_name COLLATE NOCASE, i.name COLLATE NOCASE, "
                "i.claimed_at DESC, i.rowid DESC"
            )
        elif order == "alphabetic":
            order_by = (
                "i.name COLLATE NOCASE, i.set_name COLLATE NOCASE, "
                "i.claimed_at DESC, i.rowid DESC"
            )
        else:
            order_by = "i.claimed_at DESC, i.rowid DESC"

        with self._connection() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM inventory i WHERE i.owner_id = ? {condition}",
                (owner_id, *filter_values),
            ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT i.card_code, i.card_id, i.name, i.set_name, i.number, i.image_url,
                       i.rarity, i.print_number, i.claimed_at,
                       COALESCE(cs.has_sleeve, 0) AS has_sleeve,
                       cg.grade,
                       (SELECT COUNT(*) FROM wishlist w WHERE w.card_id = i.card_id)
                           AS wishlist_count
                FROM inventory i
                LEFT JOIN card_sleeves cs ON cs.card_code = i.card_code
                LEFT JOIN card_grades cg ON cg.card_code = i.card_code
                WHERE i.owner_id = ? {condition}
                ORDER BY {order_by}
                {"LIMIT ? OFFSET ?" if order != "rarity" and rarity is None else ""}
                """,
                (
                    (owner_id, *filter_values, PAGE_SIZE, offset)
                    if order != "rarity" and rarity is None
                    else (owner_id, *filter_values)
                ),
            ).fetchall()
        cards = [dict(row) for row in rows]
        if rarity or rarity_values:
            if rarity_values:
                normalized_rarities = {
                    value.casefold().replace("-", "_").replace(" ", "_")
                    for value in rarity_values
                }
                cards = [
                    card for card in cards
                    if (
                        pokevalues_rarity(card) in normalized_rarities
                        or drop_rarity(card) in normalized_rarities
                    )
                ]
            else:
                normalized_rarities = {
                    str(rarity).casefold().replace("-", "_").replace(" ", "_")
                }
                cards = [
                    card for card in cards
                    if (
                        pokevalues_rarity(card) in normalized_rarities
                        or drop_rarity(card) in normalized_rarities
                    )
                ]
            total = len(cards)
        if order == "rarity":
            cards.sort(
                key=lambda card: (
                    RARITY_WEIGHTS[drop_rarity(card)],
                    card["name"].casefold(),
                    card["set_name"].casefold(),
                )
            )
            cards = cards[offset:offset + PAGE_SIZE]
        return total, cards

    def get_all_user_cards(self, owner_id: int) -> list[dict[str, Any]]:
        """Get all cards owned by a user."""
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT i.card_code, i.card_id, i.name, i.set_name, i.number, i.image_url,
                       i.rarity, i.print_number, i.claimed_at,
                       COALESCE(cs.has_sleeve, 0) AS has_sleeve,
                       cg.grade,
                       (SELECT COUNT(*) FROM wishlist w WHERE w.card_id = i.card_id)
                           AS wishlist_count
                FROM inventory i
                LEFT JOIN card_sleeves cs ON cs.card_code = i.card_code
                LEFT JOIN card_grades cg ON cg.card_code = i.card_code
                WHERE i.owner_id = ?
                ORDER BY i.claimed_at DESC, i.rowid DESC
                """,
                (owner_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def release_cards(
        self, owner_id: int, card_code: str | None = None,
        now: int | None = None, preview: bool = False,
    ) -> dict[str, Any]:
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if card_code is None:
                cards = connection.execute(
                    """
                    SELECT card_code, card_id, name, set_name, rarity, claimed_at
                    FROM inventory WHERE owner_id = ?
                    """,
                    (owner_id,),
                ).fetchall()
            else:
                cards = connection.execute(
                    """
                    SELECT card_code, card_id, name, set_name, rarity, claimed_at,
                           owner_id
                    FROM inventory WHERE LOWER(card_code) = LOWER(?)
                    """,
                    (card_code,),
                ).fetchall()

            if card_code is not None and cards and cards[0]["owner_id"] != owner_id:
                return {"cards": [], "pokedollars": 0, "not_owned": True}
            if not cards:
                return {
                    "cards": [],
                    "pokedollars": 0,
                    "not_owned": card_code is not None,
                }

            card_codes = {row["card_code"].casefold() for row in cards}
            pending_trades = connection.execute(
                """
                SELECT trade_id, initiator_cards_json, responder_cards_json
                FROM trades
                WHERE status = 'pending'
                  AND expires_at > ?
                  AND (initiator_id = ? OR responder_id = ?)
                """,
                (current_time, owner_id, owner_id),
            ).fetchall()

            released: list[dict[str, Any]] = []
            total_pd = 0
            for row in cards:
                sleeve = connection.execute(
                    """
                    SELECT has_sleeve, preserved_freshness
                    FROM card_sleeves WHERE card_code = ?
                    """,
                    (row["card_code"],),
                ).fetchone()
                if sleeve and sleeve["has_sleeve"]:
                    freshness = sleeve["preserved_freshness"]
                else:
                    age_seconds = max(0, current_time - row["claimed_at"])
                    freshness = (
                        0
                        if age_seconds >= FRESHNESS_SECONDS
                        else int(round(FRESHNESS_STARS * (
                            1 - age_seconds / FRESHNESS_SECONDS
                        )))
                    )
                payout = release_pokedollars(dict(row), freshness)
                released.append(
                    {
                        "card_code": row["card_code"],
                        "name": row["name"],
                        "freshness_stars": freshness,
                        "pokedollars": payout,
                    }
                )
                total_pd += payout

            if released and not preview:
                released_codes = [card["card_code"] for card in released]
                placeholders = ",".join("?" for _ in released_codes)
                connection.execute(
                    f"DELETE FROM drop_claims WHERE card_code IN ({placeholders})",
                    released_codes,
                )
                connection.execute(
                    f"DELETE FROM inventory WHERE card_code IN ({placeholders})",
                    released_codes,
                )
                self._sync_active_print_numbers(
                    connection, {row["card_id"] for row in cards}
                )
                removed_from_trades = 0
                for trade in pending_trades:
                    updated_lists: list[list[str]] = []
                    changed = False
                    for field in ("initiator_cards_json", "responder_cards_json"):
                        try:
                            offered = json.loads(trade[field])
                            if not isinstance(offered, list):
                                offered = []
                        except (json.JSONDecodeError, TypeError):
                            offered = []
                        remaining = [
                            code for code in offered
                            if str(code).casefold() not in card_codes
                        ]
                        removed_from_trades += len(offered) - len(remaining)
                        changed = changed or len(remaining) != len(offered)
                        updated_lists.append(remaining)
                    if changed:
                        connection.execute(
                            """
                            UPDATE trades
                            SET initiator_cards_json = ?, responder_cards_json = ?
                            WHERE trade_id = ? AND status = 'pending'
                            """,
                            (
                                json.dumps(updated_lists[0]),
                                json.dumps(updated_lists[1]),
                                trade["trade_id"],
                            ),
                        )
                connection.execute(
                    """
                    INSERT INTO user_items(owner_id, pokedollars, sleeves, last_daily, daily_streak)
                    VALUES (?, ?, 0, 0, 0)
                    ON CONFLICT(owner_id) DO UPDATE SET
                        pokedollars = user_items.pokedollars + excluded.pokedollars
                    """,
                    (owner_id, total_pd),
                )

            return {
                "cards": released,
                "pokedollars": total_pd,
                "removed_from_trades": (
                    removed_from_trades if released and not preview else 0
                ),
            }

    def card_freshness(self, card_code: str, now: int | None = None) -> int:
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            sleeve_row = connection.execute(
                "SELECT has_sleeve, preserved_freshness FROM card_sleeves WHERE card_code = ?",
                (card_code,),
            ).fetchone()
        if sleeve_row and sleeve_row["has_sleeve"]:
            return sleeve_row["preserved_freshness"]
        
        with self._connection() as connection:
            row = connection.execute(
                "SELECT claimed_at FROM inventory WHERE card_code = ?", (card_code,)
            ).fetchone()
        if not row:
            return 0
        age_seconds = current_time - row["claimed_at"]
        if age_seconds >= FRESHNESS_SECONDS:
            return 0
        stars = FRESHNESS_STARS * (1 - age_seconds / FRESHNESS_SECONDS)
        return int(round(stars))

    def card_detail(self, card_code: str, now: int | None = None) -> dict[str, Any] | None:
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT i.card_code, i.owner_id, i.card_id, i.name, i.set_name, i.number,
                       i.image_url, i.rarity, i.print_number, i.claimed_at, cd.dropper_id,
                       (SELECT COUNT(*) FROM wishlist w WHERE w.card_id = i.card_id)
                           AS wishlist_count,
                       COALESCE(cs.has_sleeve, 0) AS has_sleeve,
                       cg.grade, cg.grade_label, cg.certification_code, cg.graded_at,
                       cm.nickname, cm.tag
                FROM inventory i
                LEFT JOIN card_drops cd ON cd.card_code = i.card_code
                LEFT JOIN card_sleeves cs ON cs.card_code = i.card_code
                LEFT JOIN card_grades cg ON cg.card_code = i.card_code
                LEFT JOIN card_metadata cm ON cm.card_code = i.card_code
                WHERE LOWER(i.card_code) = LOWER(?)
                """,
                (card_code,),
            ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["freshness_stars"] = self.card_freshness(result["card_code"], current_time)
        return result

    def grade_card(
        self, owner_id: int, card_code: str, grade: int, grade_label: str,
        certification_code: str, payment_currency: str,
        now: int | None = None,
    ) -> dict[str, Any]:
        if payment_currency not in {"pd", "gbc"}:
            raise ValueError("Choose Pokédollars or a Golden Bottle Cap.")
        if grade not in range(11):
            raise ValueError("A grade must be between 0 and 10.")

        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            card = connection.execute(
                """
                SELECT card_code, owner_id, card_id, name, set_name, number,
                       image_url, rarity, print_number, claimed_at
                FROM inventory
                WHERE LOWER(card_code) = LOWER(?)
                """,
                (card_code,),
            ).fetchone()
            if card is None or card["owner_id"] != owner_id:
                raise ValueError("Card not found in your Pokédex.")
            if not connection.execute(
                """
                SELECT 1 FROM card_sleeves
                WHERE card_code = ? AND has_sleeve = 1
                """,
                (card["card_code"],),
            ).fetchone():
                raise ValueError(
                    "You must sleeve this card before it can be graded."
                )
            if connection.execute(
                "SELECT 1 FROM card_grades WHERE card_code = ?",
                (card["card_code"],),
            ).fetchone():
                raise ValueError("That card has already been graded.")

            item_row = connection.execute(
                """
                SELECT pokedollars, golden_bottle_caps
                FROM user_items WHERE owner_id = ?
                """,
                (owner_id,),
            ).fetchone()
            pokedollars = item_row["pokedollars"] if item_row else 0
            bottle_caps = item_row["golden_bottle_caps"] if item_row else 0
            if payment_currency == "pd":
                if pokedollars < 750:
                    raise InsufficientItemsError(
                        f"You need 750 PD but only have {pokedollars} PD."
                    )
                pokedollars -= 750
            else:
                if bottle_caps < 1:
                    raise InsufficientItemsError(
                        "You need 1 Golden Bottle Cap to grade this card."
                    )
                bottle_caps -= 1

            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars, golden_bottle_caps)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    pokedollars = excluded.pokedollars,
                    golden_bottle_caps = excluded.golden_bottle_caps
                """,
                (owner_id, pokedollars, bottle_caps),
            )
            connection.execute(
                """
                INSERT INTO card_grades(
                    card_code, grade, grade_label, certification_code,
                    graded_at, payment_currency
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    card["card_code"], grade, grade_label, certification_code,
                    current_time, payment_currency,
                ),
            )

        return {
            **dict(card),
            "grade": grade,
            "grade_label": grade_label,
            "certification_code": certification_code,
            "graded_at": current_time,
            "payment_currency": payment_currency,
        }

    def gift_card(self, sender_id: int, recipient_id: int, card_code: str) -> dict[str, Any]:
        if sender_id == recipient_id:
            raise ValueError("You cannot gift a card to yourself.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            card = connection.execute(
                "SELECT * FROM inventory WHERE LOWER(card_code) = LOWER(?)",
                (card_code,),
            ).fetchone()
            if card is None:
                raise ValueError("Card not found.")
            if card["owner_id"] != sender_id:
                raise ValueError("That card is not in your Pokédex.")
            pending = connection.execute(
                """
                SELECT 1 FROM trades
                WHERE status = 'pending'
                  AND expires_at > ?
                  AND (initiator_id = ? OR responder_id = ?)
                  AND (
                    (initiator_id = ? AND instr(initiator_cards_json, ?) > 0)
                    OR (responder_id = ? AND instr(responder_cards_json, ?) > 0)
                  )
                """,
                (
                    int(time.time()), sender_id, sender_id, sender_id,
                    card["card_code"], sender_id, card["card_code"],
                ),
            ).fetchone()
            if pending:
                raise ValueError("You cannot gift a card that is currently in a trade.")
            connection.execute(
                "UPDATE inventory SET owner_id = ? WHERE card_code = ?",
                (recipient_id, card["card_code"]),
            )
        return dict(card)

    def gift_pokedollars(self, sender_id: int, recipient_id: int, amount: int) -> dict[str, int]:
        if sender_id == recipient_id:
            raise ValueError("You cannot gift PD to yourself.")
        if amount < 1:
            raise ValueError("The PD gift must be at least 1.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            sender = self.get_user_items(sender_id)
            if sender["pokedollars"] < amount:
                raise InsufficientItemsError(
                    f"You need {amount} PD but only have {sender['pokedollars']} PD."
                )
            recipient = self.get_user_items(recipient_id)
            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars)
                VALUES (?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET pokedollars = excluded.pokedollars
                """,
                (sender_id, sender["pokedollars"] - amount),
            )
            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars)
                VALUES (?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET pokedollars = excluded.pokedollars
                """,
                (recipient_id, recipient["pokedollars"] + amount),
            )
        return {
            "sender_balance": sender["pokedollars"] - amount,
            "recipient_balance": recipient["pokedollars"] + amount,
        }

    def set_card_nickname(self, owner_id: int, card_code: str, nickname: str | None) -> dict[str, Any]:
        card = self.card_detail(card_code)
        if card is None:
            raise ValueError("Card not found.")
        if card["owner_id"] != owner_id:
            raise ValueError("That card is not in your Pokédex.")
        nickname = nickname.strip() if nickname and nickname.strip() else None
        if nickname and len(nickname) > 80:
            raise ValueError("Nicknames must be 80 characters or fewer.")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO card_metadata(card_code, nickname)
                VALUES (?, ?)
                ON CONFLICT(card_code) DO UPDATE SET nickname = excluded.nickname
                """,
                (card["card_code"], nickname),
            )
        return {**card, "nickname": nickname}

    def set_card_tag(self, owner_id: int, card_code: str, tag: str) -> dict[str, Any]:
        card = self.card_detail(card_code)
        if card is None:
            raise ValueError("Card not found.")
        if card["owner_id"] != owner_id:
            raise ValueError("That card is not in your Pokédex.")
        tag = tag.strip()
        if not tag:
            raise ValueError("Provide a tag.")
        if len(tag) > 40:
            raise ValueError("Tags must be 40 characters or fewer.")
        with self._connection() as connection:
            tag_key = tag.casefold()
            connection.execute(
                """
                INSERT INTO tags(owner_id, tag_key, name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(owner_id, tag_key) DO UPDATE SET name = excluded.name
                """,
                (owner_id, tag_key, tag, int(time.time())),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO card_tags(owner_id, tag_key, card_code)
                VALUES (?, ?, ?)
                """,
                (owner_id, tag_key, card["card_code"]),
            )
            connection.execute(
                """
                INSERT INTO card_metadata(card_code, tag)
                VALUES (?, ?)
                ON CONFLICT(card_code) DO UPDATE SET tag = excluded.tag
                """,
                (card["card_code"], tag),
            )
        return {**card, "tag": tag}

    @staticmethod
    def _tag_key(tag: str) -> str:
        return tag.strip().casefold()

    def create_tag(self, owner_id: int, name: str) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise ValueError("Provide a tag name.")
        if len(name) > 40:
            raise ValueError("Tags must be 40 characters or fewer.")
        tag_key = self._tag_key(name)
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT name FROM tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            ).fetchone()
            if existing:
                raise ValueError(f"Tag **{existing['name']}** already exists.")
            connection.execute(
                """
                INSERT INTO tags(owner_id, tag_key, name, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (owner_id, tag_key, name, int(time.time())),
            )
        return {"name": name, "tag_key": tag_key}

    def delete_tag(self, owner_id: int, name: str) -> dict[str, Any]:
        tag_key = self._tag_key(name)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT name FROM tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            ).fetchone()
            if not row:
                raise ValueError("That tag does not exist.")
            connection.execute(
                "DELETE FROM card_tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            )
            connection.execute(
                "DELETE FROM tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            )
            connection.execute(
                """
                UPDATE card_metadata SET tag = NULL
                WHERE card_code IN (
                    SELECT card_code FROM inventory WHERE owner_id = ?
                ) AND LOWER(tag) = LOWER(?)
                """,
                (owner_id, row["name"]),
            )
        return {"name": row["name"], "tag_key": tag_key}

    def list_tags(self, owner_id: int) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT t.tag_key, t.name, COUNT(ct.card_code) AS card_count
                FROM tags t
                LEFT JOIN card_tags ct
                  ON ct.owner_id = t.owner_id AND ct.tag_key = t.tag_key
                WHERE t.owner_id = ?
                GROUP BY t.tag_key, t.name
                ORDER BY t.name COLLATE NOCASE
                """,
                (owner_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def tag_cards(self, owner_id: int, name: str) -> list[dict[str, Any]]:
        tag_key = self._tag_key(name)
        with self._connection() as connection:
            tag = connection.execute(
                "SELECT name FROM tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            ).fetchone()
            if not tag:
                raise ValueError("That tag does not exist.")
            rows = connection.execute(
                """
                SELECT i.card_code, i.card_id, i.name, i.set_name, i.number,
                       i.image_url, i.rarity, i.print_number, i.claimed_at,
                       COALESCE(cs.has_sleeve, 0) AS has_sleeve,
                       cg.grade,
                       (SELECT COUNT(*) FROM wishlist w WHERE w.card_id = i.card_id)
                           AS wishlist_count
                FROM card_tags ct
                JOIN inventory i ON i.card_code = ct.card_code
                LEFT JOIN card_sleeves cs ON cs.card_code = i.card_code
                LEFT JOIN card_grades cg ON cg.card_code = i.card_code
                WHERE ct.owner_id = ? AND ct.tag_key = ?
                ORDER BY i.name COLLATE NOCASE, i.set_name COLLATE NOCASE
                """,
                (owner_id, tag_key),
            ).fetchall()
        return [dict(row) for row in rows]

    def remove_card_tag(self, owner_id: int, card_code: str, name: str) -> dict[str, Any]:
        card = self.card_detail(card_code)
        if card is None or card["owner_id"] != owner_id:
            raise ValueError("Card not found in your Pokédex.")
        tag_key = self._tag_key(name)
        with self._connection() as connection:
            tag = connection.execute(
                "SELECT name FROM tags WHERE owner_id = ? AND tag_key = ?",
                (owner_id, tag_key),
            ).fetchone()
            if not tag:
                raise ValueError("That tag does not exist.")
            result = connection.execute(
                """
                DELETE FROM card_tags
                WHERE owner_id = ? AND tag_key = ? AND card_code = ?
                """,
                (owner_id, tag_key, card["card_code"]),
            )
            if result.rowcount == 0:
                raise ValueError("That card is not in this tag.")
            connection.execute(
                """
                UPDATE card_metadata SET tag = NULL
                WHERE card_code = ? AND LOWER(tag) = LOWER(?)
                """,
                (card["card_code"], tag["name"]),
            )
        return {**card, "tag": tag["name"]}

    def bribe_grade(
        self, owner_id: int, card_code: str, amount: int,
        acceptance_roll: int | None = None, now: int | None = None,
    ) -> dict[str, Any]:
        if amount < 1:
            raise ValueError("The bribe must be at least 1 PD.")
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            card = connection.execute(
                """
                SELECT i.card_code, i.owner_id, i.card_id, i.name, i.set_name,
                       i.number, i.image_url, i.rarity, i.print_number,
                       cg.grade, cg.grade_label, cg.certification_code,
                       cg.graded_at, cg.payment_currency
                FROM inventory i
                JOIN card_grades cg ON cg.card_code = i.card_code
                WHERE LOWER(i.card_code) = LOWER(?)
                """,
                (card_code,),
            ).fetchone()
            if card is None or card["owner_id"] != owner_id:
                raise ValueError("Graded card not found in your Pokédex.")
            if card["grade"] >= 10 and amount >= 75:
                raise ValueError("That card is already a perfect Gem Mint 10.")

            item_row = connection.execute(
                "SELECT pokedollars FROM user_items WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()
            pokedollars = item_row["pokedollars"] if item_row else 0
            if pokedollars < amount:
                raise InsufficientItemsError(
                    f"You need {amount} PD but only have {pokedollars} PD."
                )

            previous_grade = card["grade"]
            outcome = "unchanged"
            new_grade = previous_grade
            if amount < 75:
                new_grade = max(0, previous_grade - 1)
                outcome = "lowered" if new_grade < previous_grade else "unchanged"
            else:
                acceptance_chance = min(100, amount // 100)
                roll = (
                    random.SystemRandom().randrange(100)
                    if acceptance_roll is None
                    else acceptance_roll
                )
                if roll < acceptance_chance:
                    new_grade = min(10, previous_grade + 1)
                    outcome = "raised" if new_grade > previous_grade else "unchanged"

            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars)
                VALUES (?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    pokedollars = excluded.pokedollars
                """,
                (owner_id, pokedollars - amount),
            )
            if new_grade != previous_grade:
                connection.execute(
                    """
                    UPDATE card_grades
                    SET grade = ?, grade_label = ?, graded_at = ?
                    WHERE card_code = ?
                    """,
                    (
                        new_grade, GRADE_LABELS[new_grade], current_time,
                        card["card_code"],
                    ),
                )

        return {
            **dict(card),
            "grade": new_grade,
            "grade_label": GRADE_LABELS[new_grade],
            "previous_grade": previous_grade,
            "bribe_amount": amount,
            "outcome": outcome,
            "graded_at": current_time,
        }

    def get_daily_shop(
        self, owner_id: int, catalog: Iterable[dict[str, Any]],
        now: int | None = None, offer_count: int = 5,
    ) -> list[dict[str, Any]]:
        current_time = int(time.time()) if now is None else now
        shop_date = time.strftime("%Y-%m-%d", time.gmtime(current_time))
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT offers_json FROM daily_shops
                WHERE owner_id = ? AND shop_date = ?
                """,
                (owner_id, shop_date),
            ).fetchone()
        if row:
            try:
                return json.loads(row["offers_json"])
            except json.JSONDecodeError:
                pass

        cards = [dict(card) for card in catalog]
        if not cards:
            return []
        wishlist = self.wishlist_cards(owner_id)
        seed = int.from_bytes(
            hashlib.sha256(f"{owner_id}:{shop_date}".encode()).digest()[:8],
            "big",
        )
        rng = random.Random(seed)
        offers: list[dict[str, Any]] = []
        for _ in range(min(offer_count, len(cards))):
            rarity_weights = [
                RARITY_WEIGHTS.get(drop_rarity(card), 10)
                for card in cards
            ]
            card = rng.choices(cards, weights=rarity_weights, k=1)[0]
            if len(wishlist) >= 5 and rng.random() < 0.0025:
                wished = rng.choice(wishlist)
                card = next(
                    (candidate for candidate in cards if str(candidate.get("id")) == str(wished["id"])),
                    card,
                )
            rarity = drop_rarity(card)
            weight = RARITY_WEIGHTS.get(rarity, 10)
            price = max(50, int(500 * (weight / 60) ** -0.35))
            offers.append({
                "id": str(card.get("id")),
                "name": card.get("name"),
                "set_name": card.get("set_name"),
                "number": card.get("number"),
                "image_url": card.get("image_url"),
                "rarity": rarity,
                "price": price,
            })
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO daily_shops(owner_id, shop_date, offers_json)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id, shop_date) DO UPDATE SET
                    offers_json = excluded.offers_json
                """,
                (owner_id, shop_date, json.dumps(offers)),
            )
        return offers

    def buy_daily_shop_card(
        self, owner_id: int, offer_number: int,
        catalog: Iterable[dict[str, Any]], now: int | None = None,
    ) -> dict[str, Any]:
        if offer_number < 1:
            raise ValueError("Choose a card number from `p!shop`.")
        current_time = int(time.time()) if now is None else now
        catalog_cards = [dict(card) for card in catalog]
        offers = self.get_daily_shop(owner_id, catalog_cards, now=current_time)
        if offer_number > len(offers):
            raise ValueError("That card is not in today's shop.")

        offer = offers[offer_number - 1]
        card = next(
            (
                candidate for candidate in catalog_cards
                if str(candidate.get("id")) == str(offer.get("id"))
            ),
            None,
        )
        if card is None:
            raise ValueError("That shop card is no longer available.")

        items = self.get_user_items(owner_id)
        price = int(offer["price"])
        if items["pokedollars"] < price:
            raise InsufficientItemsError(
                f"You need {price} PD but only have {items['pokedollars']} PD."
            )

        drop_id = self.create_drop(
            0, [card, card, card],
            expires_at=current_time + 3600,
            dropper_id=0,
        )
        purchased = self.claim_card(
            drop_id, 0, owner_id=owner_id,
            now=current_time, cooldown_seconds=0,
            bypass_cooldown=True,
        )
        self.set_user_items(
            owner_id,
            pokedollars=items["pokedollars"] - price,
        )
        return {
            **purchased,
            "price": price,
            "balance": items["pokedollars"] - price,
        }

    def add_wishlist_card(self, owner_id: int, card: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM wishlist WHERE owner_id = ? AND card_id = ?",
                (owner_id, str(card["id"])),
            ).fetchone():
                raise WishlistDuplicateError("That card is already on your wishlist.")
            count = connection.execute(
                "SELECT COUNT(*) FROM wishlist WHERE owner_id = ?", (owner_id,)
            ).fetchone()[0]
            if count >= WISHLIST_LIMIT:
                raise WishlistFullError("Your wishlist is full (15 cards).")
            connection.execute(
                """
                INSERT INTO wishlist(owner_id, card_id, name, set_name, image_url, number)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (owner_id, str(card["id"]), card["name"], card["set_name"],
                 card.get("image_url"), card.get("number")),
            )
            connection.execute(
                """
                INSERT INTO wishlist_settings(owner_id, notifications)
                VALUES (?, 1)
                ON CONFLICT(owner_id) DO NOTHING
                """,
                (owner_id,),
            )

    def remove_wishlist_card(self, owner_id: int, card_id: str) -> bool:
        with self._connection() as connection:
            result = connection.execute(
                "DELETE FROM wishlist WHERE owner_id = ? AND card_id = ?",
                (owner_id, card_id),
            )
            return result.rowcount == 1

    def wishlist_cards(self, owner_id: int) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT card_id AS id, name, set_name, image_url, number
                FROM wishlist WHERE owner_id = ? ORDER BY name, set_name, card_id
                """,
                (owner_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def wishlist_counts(self) -> dict[str, int]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT card_id, COUNT(*) AS count FROM wishlist GROUP BY card_id"
            ).fetchall()
        return {row["card_id"]: row["count"] for row in rows}

    def toggle_wishlist_notifications(self, owner_id: int) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO wishlist_settings(owner_id, notifications) VALUES (?, 0)
                ON CONFLICT(owner_id) DO UPDATE SET notifications = 1 - notifications
                """,
                (owner_id,),
            )
            return bool(connection.execute(
                "SELECT notifications FROM wishlist_settings WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()[0])

    def wishlist_notification_users(self, card_ids: list[str]) -> list[int]:
        if not card_ids:
            return []
        placeholders = ",".join("?" for _ in card_ids)
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT DISTINCT w.owner_id FROM wishlist w
                LEFT JOIN wishlist_settings s ON s.owner_id = w.owner_id
                WHERE COALESCE(s.notifications, 1) = 1
                  AND w.card_id IN ({placeholders})
                ORDER BY w.owner_id
                """,
                card_ids,
            ).fetchall()
        return [row["owner_id"] for row in rows]

    def acquire_cooldown(
        self, owner_id: int, action: str, duration: int,
        now: float | None = None, previous_available_at: float = 0,
    ) -> float:
        # Check if user has no cooldown
        if owner_id in NO_COOLDOWN_USERS:
            return 0
        
        if duration < 0:
            raise ValueError("Cooldown duration cannot be negative")
        current_time = time.time() if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT available_at FROM user_cooldowns WHERE owner_id = ? AND action = ?",
                (owner_id, action),
            ).fetchone()
            available_at = max(row["available_at"] if row else 0, previous_available_at)
            if available_at > current_time:
                return available_at - current_time
            connection.execute(
                """
                INSERT INTO user_cooldowns(owner_id, action, available_at)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id, action) DO UPDATE SET
                    available_at = excluded.available_at
                """,
                (owner_id, action, current_time + duration),
            )
        return 0

    def refund_cooldown(self, owner_id: int, action: str) -> bool:
        with self._connection() as connection:
            result = connection.execute(
                "DELETE FROM user_cooldowns WHERE owner_id = ? AND action = ?",
                (owner_id, action),
            )
            return result.rowcount > 0

    def get_user_items(self, owner_id: int) -> dict[str, int]:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT pokedollars, sleeves, golden_bottle_caps,
                       last_daily, daily_streak
                FROM user_items WHERE owner_id = ?
                """,
                (owner_id,),
            ).fetchone()
        if not row:
            return {
                "pokedollars": 0, "sleeves": 0, "golden_bottle_caps": 0,
                "last_daily": 0, "daily_streak": 0,
            }
        return dict(row)

    def set_user_items(self, owner_id: int, pokedollars: int | None = None, sleeves: int | None = None,
                       golden_bottle_caps: int | None = None,
                       last_daily: int | None = None, daily_streak: int | None = None) -> None:
        with self._connection() as connection:
            current = self.get_user_items(owner_id)
            if pokedollars is None:
                pokedollars = current["pokedollars"]
            if sleeves is None:
                sleeves = current["sleeves"]
            if golden_bottle_caps is None:
                golden_bottle_caps = current["golden_bottle_caps"]
            if last_daily is None:
                last_daily = current["last_daily"]
            if daily_streak is None:
                daily_streak = current["daily_streak"]
            
            connection.execute(
                """
                INSERT INTO user_items(
                    owner_id, pokedollars, sleeves, golden_bottle_caps,
                    last_daily, daily_streak
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    pokedollars = excluded.pokedollars,
                    sleeves = excluded.sleeves,
                    golden_bottle_caps = excluded.golden_bottle_caps,
                    last_daily = excluded.last_daily,
                    daily_streak = excluded.daily_streak
                """,
                (
                    owner_id, pokedollars, sleeves, golden_bottle_caps,
                    last_daily, daily_streak,
                ),
            )

    def add_market_listing(
        self, owner_id: int, card_code: str, currency: str, price: int,
        now: int | None = None,
    ) -> dict[str, Any]:
        if currency not in {"pd", "gbc"}:
            raise ValueError("Market currency must be PD or golden bottle caps")
        if price < 1:
            raise ValueError("Market price must be at least 1")
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            card = connection.execute(
                "SELECT * FROM inventory WHERE LOWER(card_code) = LOWER(?)",
                (card_code,),
            ).fetchone()
            if card is None:
                raise ValueError("Card not found")
            if card["owner_id"] != owner_id:
                raise ValueError("That's not your card")
            if connection.execute(
                "SELECT 1 FROM market_listings WHERE card_code = ?",
                (card["card_code"],),
            ).fetchone():
                raise ValueError("That card is already on the market")
            pending_trades = connection.execute(
                """
                SELECT initiator_cards_json, responder_cards_json
                FROM trades
                WHERE status = 'pending' AND expires_at > ?
                  AND (initiator_id = ? OR responder_id = ?)
                """,
                (current_time, owner_id, owner_id),
            ).fetchall()
            for trade in pending_trades:
                offered = json.loads(trade["initiator_cards_json"])
                offered += json.loads(trade["responder_cards_json"])
                if card["card_code"] in offered:
                    raise ValueError("That card is currently in an active trade")
            connection.execute(
                """
                INSERT INTO market_listings(card_code, seller_id, currency, price, listed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (card["card_code"], owner_id, currency, price, current_time),
            )
            connection.execute(
                "UPDATE inventory SET owner_id = 0 WHERE card_code = ?",
                (card["card_code"],),
            )
            return {
                **dict(card), "seller_id": owner_id,
                "currency": currency, "price": price,
            }

    def market_page(self, page: int) -> tuple[int, list[dict[str, Any]]]:
        if page < 1:
            raise ValueError("Page numbers start at 1")
        offset = (page - 1) * MARKET_PAGE_SIZE
        with self._connection() as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM market_listings"
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT i.*, m.seller_id, m.currency, m.price, m.listed_at
                FROM market_listings m
                JOIN inventory i ON i.card_code = m.card_code
                WHERE i.owner_id = 0
                ORDER BY m.listed_at DESC, m.card_code
                LIMIT ? OFFSET ?
                """,
                (MARKET_PAGE_SIZE, offset),
            ).fetchall()
        return total, [dict(row) for row in rows]

    def market_listing(self, card_code: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT i.*, m.seller_id, m.currency, m.price, m.listed_at,
                       COALESCE(cs.has_sleeve, 0) AS has_sleeve,
                       cs.preserved_freshness
                FROM market_listings m
                JOIN inventory i ON i.card_code = m.card_code
                LEFT JOIN card_sleeves cs ON cs.card_code = m.card_code
                WHERE LOWER(m.card_code) = LOWER(?) AND i.owner_id = 0
                """,
                (card_code,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["freshness_stars"] = self.card_freshness(result["card_code"])
        return result

    def buy_market_listing(
        self, buyer_id: int, card_code: str
    ) -> dict[str, Any]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            listing = connection.execute(
                """
                SELECT i.*, m.seller_id, m.currency, m.price
                FROM market_listings m
                JOIN inventory i ON i.card_code = m.card_code
                WHERE LOWER(m.card_code) = LOWER(?)
                """,
                (card_code,),
            ).fetchone()
            if listing is None or listing["owner_id"] != 0:
                raise MarketListingNotFoundError("That card is no longer on the market")
            if listing["seller_id"] == buyer_id:
                raise ValueError("You can't buy your own market listing")
            balance_column = (
                "pokedollars" if listing["currency"] == "pd"
                else "golden_bottle_caps"
            )
            buyer = connection.execute(
                f"SELECT {balance_column} AS balance FROM user_items WHERE owner_id = ?",
                (buyer_id,),
            ).fetchone()
            balance = buyer["balance"] if buyer else 0
            if balance < listing["price"]:
                label = "PD" if listing["currency"] == "pd" else "Golden Bottle Caps"
                raise InsufficientItemsError(
                    f"You need {listing['price']} {label}, but only have {balance}."
                )
            connection.execute(
                f"""
                UPDATE user_items SET {balance_column} = {balance_column} - ?
                WHERE owner_id = ?
                """,
                (listing["price"], buyer_id),
            )
            seller = connection.execute(
                "SELECT 1 FROM user_items WHERE owner_id = ?",
                (listing["seller_id"],),
            ).fetchone()
            if seller:
                connection.execute(
                    f"""
                    UPDATE user_items SET {balance_column} = {balance_column} + ?
                    WHERE owner_id = ?
                    """,
                    (listing["price"], listing["seller_id"]),
                )
            else:
                connection.execute(
                    f"INSERT INTO user_items(owner_id, {balance_column}) VALUES (?, ?)",
                    (listing["seller_id"], listing["price"]),
                )
            connection.execute(
                "UPDATE inventory SET owner_id = ? WHERE card_code = ?",
                (buyer_id, listing["card_code"]),
            )
            connection.execute(
                "DELETE FROM market_listings WHERE card_code = ?",
                (listing["card_code"],),
            )
            return dict(listing)

    def add_sleeve(self, card_code: str, now: int | None = None) -> bool:
        """Add a sleeve to a card and preserve its current freshness."""
        current_time = int(time.time()) if now is None else now
        freshness = self.card_freshness(card_code, current_time)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO card_sleeves(card_code, has_sleeve, preserved_freshness) VALUES (?, 1, ?)
                ON CONFLICT(card_code) DO UPDATE SET has_sleeve = 1, preserved_freshness = excluded.preserved_freshness
                """,
                (card_code, freshness),
            )
            return True

    def has_sleeve(self, card_code: str) -> bool:
        """Check if a card has a sleeve."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT has_sleeve FROM card_sleeves WHERE card_code = ?",
                (card_code,),
            ).fetchone()
        return bool(row and row["has_sleeve"])

    def claim_daily_pd(self, owner_id: int, now: int | None = None) -> dict:
        """
        Claim daily PD reward. Can only be claimed once per day.
        
        Returns: {
            "success": bool,
            "message": str,
            "pd_earned": int,
            "streak_day": int,
            "total_pd": int
        }
        """
        current_time = int(time.time()) if now is None else now
        current_date = current_time // 86400
        
        with self._connection() as connection:
            user_items = self.get_user_items(owner_id)
            last_daily = user_items["last_daily"]
            daily_streak = user_items["daily_streak"]
            
            # Check if already claimed today
            if last_daily == current_date:
                return {
                    "success": False,
                    "message": "You have already claimed your daily PD today!",
                    "pd_earned": 0,
                    "streak_day": daily_streak,
                    "total_pd": user_items["pokedollars"]
                }
            
            # Check if streak should be reset (skipped a day)
            if last_daily < current_date - 1:
                # Skipped at least one day, reset streak
                daily_streak = 0
            else:
                # Consecutive day, increment streak
                daily_streak += 1
            
            # Ensure streak day is 1-7 (cycle back to 0 on 8th day for 0/750, then continues to 1000)
            if daily_streak > 7:
                daily_streak = 7
            
            # Calculate PD earned based on streak day
            pd_ranges = {
                0: (0, 750),      # Day 0 (after reset): 0-750
                1: (0, 100),      # Day 1
                2: (100, 250),    # Day 2
                3: (250, 500),    # Day 3
                4: (500, 750),    # Day 4
                5: (0, 750),      # Day 5 (repeats like day 0)
                6: (0, 750),      # Day 6 (repeats like day 0)
                7: (0, 1000),     # Day 7 onwards
            }
            
            min_pd, max_pd = pd_ranges[daily_streak]
            pd_earned = min_pd  # For simplicity, award minimum; can be randomized
            
            # Update user items
            new_pd = user_items["pokedollars"] + pd_earned
            self.set_user_items(owner_id, pokedollars=new_pd, last_daily=current_date, daily_streak=daily_streak)
            
            return {
                "success": True,
                "message": f"Claimed {pd_earned} PD!",
                "pd_earned": pd_earned,
                "streak_day": daily_streak,
                "total_pd": new_pd
            }

    def get_user_cooldowns(self, owner_id: int, now: float | None = None) -> dict[str, float]:
        """Get remaining cooldown times for user. Returns dict with action -> remaining seconds."""
        # Check if user has no cooldown
        if owner_id in NO_COOLDOWN_USERS:
            return {"drop": 0, "claim": 0, "daily": 0}
        
        current_time = time.time() if now is None else now
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT action, available_at FROM user_cooldowns WHERE owner_id = ?",
                (owner_id,),
            ).fetchall()
        
        cooldowns = {}
        for row in rows:
            remaining = max(0, row["available_at"] - current_time)
            cooldowns[row["action"]] = remaining
        return cooldowns

    def reset_all_cooldowns(self, action: str = "claim") -> int:
        """Reset all cooldowns for a specific action. Returns number of users affected."""
        with self._connection() as connection:
            result = connection.execute(
                "DELETE FROM user_cooldowns WHERE action = ?",
                (action,),
            )
            return result.rowcount

    def create_trade(self, initiator_id: int, responder_id: int, now: int = None) -> str:
        """Create a new trade request. Returns trade_id."""
        if now is None:
            now = int(time.time())
        
        trade_id = str(uuid.uuid4())
        expires_at = now + 3600  # Trade expires in 1 hour
        
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO trades 
                (trade_id, initiator_id, responder_id, status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (trade_id, initiator_id, responder_id, "pending", now, expires_at),
            )
        
        return trade_id

    def get_trade(self, trade_id: str) -> dict[str, Any] | None:
        """Get a trade by ID."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM trades WHERE trade_id = ?",
                (trade_id,),
            ).fetchone()
            if not row:
                return None
            return dict(row)

    def add_to_trade(
        self, 
        trade_id: str, 
        user_id: int, 
        card_codes: list[str] = None, 
        pokedollars: int = 0, 
        sleeves: int = 0,
        now: int = None
    ) -> None:
        """Add items to a trade (for initiator or responder)."""
        if now is None:
            now = int(time.time())
        
        if card_codes is None:
            card_codes = []
        
        trade = self.get_trade(trade_id)
        if not trade:
            raise TradeNotFoundError("Trade not found")
        
        if now > trade["expires_at"]:
            raise TradeExpiredError("Trade has expired")
        
        # Determine if user is initiator or responder
        is_initiator = user_id == trade["initiator_id"]
        is_responder = user_id == trade["responder_id"]
        
        if not is_initiator and not is_responder:
            raise ValueError("You are not part of this trade")

        existing_cards = json.loads(
            trade["initiator_cards_json"] if is_initiator
            else trade["responder_cards_json"]
        )
        existing_pd = (
            trade["initiator_pokedollars"] if is_initiator
            else trade["responder_pokedollars"]
        )
        if (card_codes and (pokedollars > 0 or existing_pd > 0)) or (
            pokedollars > 0 and (existing_cards or card_codes)
        ):
            raise ValueError("You cannot add both cards and PD to the same side of a trade.")
        
        # Verify user has the items
        user_items = self.get_user_items(user_id)
        
        if pokedollars > 0:
            if user_items["pokedollars"] < pokedollars:
                raise InsufficientItemsError(
                    f"You need {pokedollars} PD but only have {user_items['pokedollars']} PD"
                )
        
        if sleeves > 0:
            if user_items["sleeves"] < sleeves:
                raise InsufficientItemsError(
                    f"You need {sleeves} sleeves but only have {user_items['sleeves']} sleeves"
                )
        
        # Verify user owns the cards (and get the actual card codes from DB)
        normalized_card_codes = []
        for card_code in card_codes:
            detail = self.card_detail(card_code)
            if not detail:
                raise ValueError(f"Card {card_code} does not exist")
            if detail["owner_id"] != user_id:
                raise ValueError(f"You don't own card {card_code}")
            # Use the actual card code from the database
            normalized_card_codes.append(detail["card_code"])
        
        # Update trade
        with self._connection() as connection:
            if is_initiator:
                connection.execute(
                    """
                    UPDATE trades 
                    SET initiator_cards_json = ?, 
                        initiator_pokedollars = ?, 
                        initiator_sleeves = ?
                    WHERE trade_id = ?
                    """,
                    (json.dumps(normalized_card_codes), pokedollars, sleeves, trade_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE trades 
                    SET responder_cards_json = ?, 
                        responder_pokedollars = ?, 
                        responder_sleeves = ?
                    WHERE trade_id = ?
                    """,
                    (json.dumps(normalized_card_codes), pokedollars, sleeves, trade_id),
                )

    def accept_trade(self, trade_id: str, user_id: int) -> None:
        """Accept a trade request."""
        trade = self.get_trade(trade_id)
        if not trade:
            raise TradeNotFoundError("Trade not found")
        
        if user_id != trade["responder_id"]:
            raise ValueError("Only the responder can accept this trade")
        
        if int(time.time()) > trade["expires_at"]:
            raise TradeExpiredError("Trade has expired")
        
        with self._connection() as connection:
            connection.execute(
                "UPDATE trades SET responder_accepted = 1 WHERE trade_id = ?",
                (trade_id,),
            )

    def confirm_trade(self, trade_id: str, user_id: int) -> None:
        """Mark user as confirmed for a trade. Both must confirm to complete."""
        trade = self.get_trade(trade_id)
        if not trade:
            raise TradeNotFoundError("Trade not found")
        
        if user_id not in (trade["initiator_id"], trade["responder_id"]):
            raise ValueError("You are not part of this trade")
        
        if int(time.time()) > trade["expires_at"]:
            raise TradeExpiredError("Trade has expired")
        
        if not trade["responder_accepted"]:
            raise ValueError("Responder has not accepted the trade yet")
        
        # Mark this user as confirmed
        is_initiator = user_id == trade["initiator_id"]
        
        with self._connection() as connection:
            if is_initiator:
                connection.execute(
                    "UPDATE trades SET initiator_confirmed = 1 WHERE trade_id = ?",
                    (trade_id,),
                )
            else:
                connection.execute(
                    "UPDATE trades SET responder_confirmed = 1 WHERE trade_id = ?",
                    (trade_id,),
                )
        
        # Refresh to check if both have confirmed
        trade = self.get_trade(trade_id)
        
        # Only complete if both have confirmed
        if not (trade["initiator_confirmed"] and trade["responder_confirmed"]):
            return
        
        # Both confirmed, now complete the trade
        initiator_id = trade["initiator_id"]
        responder_id = trade["responder_id"]
        
        # Parse trade items
        initiator_cards = json.loads(trade["initiator_cards_json"])
        responder_cards = json.loads(trade["responder_cards_json"])
        
        # Get user items outside the transaction
        initiator_items = self.get_user_items(initiator_id)
        responder_items = self.get_user_items(responder_id)
        
        new_initiator_pd = initiator_items["pokedollars"] - trade["initiator_pokedollars"] + trade["responder_pokedollars"]
        new_responder_pd = responder_items["pokedollars"] - trade["responder_pokedollars"] + trade["initiator_pokedollars"]
        
        new_initiator_sleeves = initiator_items["sleeves"] - trade["initiator_sleeves"] + trade["responder_sleeves"]
        new_responder_sleeves = responder_items["sleeves"] - trade["responder_sleeves"] + trade["initiator_sleeves"]
        
        with self._connection() as connection:
            # Transfer initiator's items to responder
            for card_code in initiator_cards:
                connection.execute(
                    "UPDATE inventory SET owner_id = ? WHERE card_code = ?",
                    (responder_id, card_code),
                )
            
            # Transfer responder's items to initiator
            for card_code in responder_cards:
                connection.execute(
                    "UPDATE inventory SET owner_id = ? WHERE card_code = ?",
                    (initiator_id, card_code),
                )
            
            # Transfer PD and sleeves
            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars, sleeves, last_daily, daily_streak)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    pokedollars = excluded.pokedollars,
                    sleeves = excluded.sleeves
                """,
                (initiator_id, new_initiator_pd, new_initiator_sleeves, 
                 initiator_items["last_daily"], initiator_items["daily_streak"]),
            )
            
            connection.execute(
                """
                INSERT INTO user_items(owner_id, pokedollars, sleeves, last_daily, daily_streak)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET
                    pokedollars = excluded.pokedollars,
                    sleeves = excluded.sleeves
                """,
                (responder_id, new_responder_pd, new_responder_sleeves,
                 responder_items["last_daily"], responder_items["daily_streak"]),
            )
            
            # Mark trade as completed
            connection.execute(
                "UPDATE trades SET status = ? WHERE trade_id = ?",
                ("completed", trade_id),
            )

    def decline_trade(self, trade_id: str, user_id: int) -> None:
        """Decline/cancel a trade request. Either party can cancel."""
        trade = self.get_trade(trade_id)
        if not trade:
            raise TradeNotFoundError("Trade not found")
        
        # Allow both initiator and responder to cancel
        is_initiator = user_id == trade["initiator_id"]
        is_responder = user_id == trade["responder_id"]
        
        if not is_initiator and not is_responder:
            raise ValueError("You are not part of this trade")
        
        with self._connection() as connection:
            connection.execute(
                "UPDATE trades SET status = ? WHERE trade_id = ?",
                ("declined", trade_id),
            )

    def get_active_trades(self, user_id: int) -> list[dict[str, Any]]:
        """Get all active trades for a user (waiting for response)."""
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM trades 
                WHERE (initiator_id = ? OR responder_id = ?) 
                AND status = 'pending' 
                AND expires_at > ?
                ORDER BY created_at DESC
                """,
                (user_id, user_id, int(time.time())),
            ).fetchall()
            return [dict(row) for row in rows]

    def cleanup_expired_trades(self) -> int:
        """Mark expired trades as cancelled. Returns number of trades cleaned up."""
        with self._connection() as connection:
            result = connection.execute(
                """
                UPDATE trades 
                SET status = 'cancelled' 
                WHERE status = 'pending' AND expires_at <= ?
                """,
                (int(time.time()),),
            )
            return result.rowcount

