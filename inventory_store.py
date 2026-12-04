import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


PAGE_SIZE = 20


class DropExpiredError(Exception):
    pass


class CardAlreadyClaimedError(Exception):
    pass


class CardClaimCooldownError(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__("You are on cooldown for claiming cards.")


class InventoryStore:
    def __init__(self, path: Path):
        self.path = path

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
                    cards_json TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inventory (
                    card_code TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    card_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    set_name TEXT NOT NULL,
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
                """
            )
            inventory_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(inventory)")
            }
            if "print_number" not in inventory_columns:
                connection.execute(
                    "ALTER TABLE inventory ADD COLUMN print_number INTEGER NOT NULL DEFAULT 1"
                )
                previous_prints: dict[str, int] = {}
                rows = connection.execute(
                    """
                    SELECT rowid, card_code, card_id
                    FROM inventory
                    ORDER BY claimed_at, rowid
                    """
                ).fetchall()
                for row in rows:
                    print_number = previous_prints.get(row["card_id"], 0) + 1
                    previous_prints[row["card_id"]] = print_number
                    connection.execute(
                        "UPDATE inventory SET print_number = ? WHERE card_code = ?",
                        (print_number, row["card_code"]),
                    )
                for card_id, print_count in previous_prints.items():
                    connection.execute(
                        "INSERT INTO card_prints(card_id, print_count) VALUES (?, ?)",
                        (card_id, print_count),
                    )

            connection.execute(
                """
                INSERT INTO card_prints(card_id, print_count)
                SELECT card_id, MAX(print_number)
                FROM inventory
                WHERE 1
                GROUP BY card_id
                ON CONFLICT(card_id) DO UPDATE SET
                    print_count = MAX(print_count, excluded.print_count)
                """
            )

    def create_drop(
        self,
        channel_id: int,
        cards: list[dict[str, Any]],
        expires_at: int,
    ) -> str:
        if len(cards) != 3:
            raise ValueError("A drop must contain exactly three cards")

        drop_id = uuid.uuid4().hex
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO drop_sessions(drop_id, channel_id, cards_json, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (drop_id, channel_id, json.dumps(cards), expires_at),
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
                SELECT drop_id, channel_id, message_id, cards_json, expires_at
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
                        "claimed_slots": {claim["slot"] for claim in claimed_slots},
                    }
                )
            return drops

    def remove_drop(self, drop_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM drop_sessions WHERE drop_id = ?", (drop_id,)
            )

    def claim_card(
        self,
        drop_id: str,
        slot: int,
        owner_id: int,
        now: int | None = None,
        cooldown_seconds: int = 600,
    ) -> dict[str, Any]:
        if cooldown_seconds < 0:
            raise ValueError("Cooldown duration cannot be negative")
        current_time = int(time.time()) if now is None else now
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                drop = connection.execute(
                    """
                    SELECT cards_json, expires_at
                    FROM drop_sessions WHERE drop_id = ?
                    """,
                    (drop_id,),
                ).fetchone()
                if drop is None or drop["expires_at"] <= current_time:
                    raise DropExpiredError("This drop has expired.")

                if slot not in range(3):
                    raise ValueError("Invalid drop card slot")

                already_claimed = connection.execute(
                    "SELECT 1 FROM drop_claims WHERE drop_id = ? AND slot = ?",
                    (drop_id, slot),
                ).fetchone()
                if already_claimed:
                    raise CardAlreadyClaimedError("That card has already been claimed.")

                cooldown = connection.execute(
                    """
                    SELECT available_at FROM user_cooldowns
                    WHERE owner_id = ? AND action = 'claim'
                    """,
                    (owner_id,),
                ).fetchone()
                if cooldown and cooldown["available_at"] > current_time:
                    raise CardClaimCooldownError(
                        cooldown["available_at"] - current_time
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
                        card_code, owner_id, card_id, name, set_name,
                        image_url, rarity, print_number, claimed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        card_code,
                        owner_id,
                        str(card["id"]),
                        card["name"],
                        card["set_name"],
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
                    """
                    INSERT INTO user_cooldowns(owner_id, action, available_at)
                    VALUES (?, 'claim', ?)
                    ON CONFLICT(owner_id, action) DO UPDATE SET
                        available_at = excluded.available_at
                    """,
                    (owner_id, current_time + cooldown_seconds),
                )
                connection.commit()
            finally:
                if connection.in_transaction:
                    connection.rollback()

        return {**card, "card_code": card_code, "print_number": print_number}

    def inventory_page(
        self, owner_id: int, page: int
    ) -> tuple[int, list[dict[str, Any]]]:
        if page < 1:
            raise ValueError("Page numbers start at 1")

        offset = (page - 1) * PAGE_SIZE
        with self._connection() as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM inventory WHERE owner_id = ?", (owner_id,)
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT card_code, card_id, name, set_name, image_url, rarity,
                       print_number, claimed_at
                FROM inventory
                WHERE owner_id = ?
                ORDER BY claimed_at DESC, rowid DESC
                LIMIT ? OFFSET ?
                """,
                (owner_id, PAGE_SIZE, offset),
            ).fetchall()
        return total, [dict(row) for row in rows]
