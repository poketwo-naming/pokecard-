import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from inventory_store import (
    CardAlreadyClaimedError,
    CardClaimCooldownError,
    ClaimContestClosedError,
    DropExpiredError,
    InsufficientItemsError,
    InventoryStore,
    WishlistDuplicateError,
    WishlistFullError,
)
from drop_logic import release_pokedollars


def cards() -> list[dict[str, str]]:
    return [
        {
            "id": f"card-{slot}",
            "name": "Pikachu",
            "set_name": "Perfect Order",
            "image_url": "https://cards.example/pikachu.png",
            "rarity": "Common",
        }
        for slot in range(3)
    ]


class InventoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = InventoryStore(Path(self.temp_dir.name) / "inventory.sqlite3")
        self.store.initialize()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_activity_progress_throttling_and_cooldown_survive_restart(self):
        self.assertIsNone(self.store.record_activity(1, 1, 100, 2, 10, 300))
        self.store.set_activity_drop_channel(1, 123)
        self.assertIsNone(self.store.record_activity(1, 1, 100, 2, 10, 300))
        self.assertIsNone(self.store.record_activity(1, 1, 109, 2, 10, 300))
        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        self.assertEqual(restarted.activity_drop_channel(1), 123)
        self.assertIsNone(restarted.activity_drop_channel(2))
        self.assertEqual(restarted.record_activity(1, 1, 110, 2, 10, 300), 123)
        restarted.finish_activity_drop(1, 110)
        self.assertIsNone(restarted.record_activity(1, 2, 111, 2, 10, 300))
        self.assertIsNone(restarted.record_activity(1, 3, 112, 2, 10, 300))
        self.assertEqual(restarted.record_activity(1, 3, 410, 2, 10, 300), 123)
        restarted.set_activity_drop_channel(1, 456)
        self.assertEqual(restarted.record_activity(1, 4, 411, 2, 10, 300), 456)
        self.assertIsNone(restarted.record_activity(2, 4, 411, 2, 10, 300))

    def test_market_listing_and_pd_purchase_transfer_card_and_payment(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.add_sleeve(card["card_code"], now=10)
        self.store.set_user_items(43, pokedollars=500)

        listing = self.store.add_market_listing(
            42, card["card_code"], "pd", 300, now=20
        )

        self.assertEqual(self.store.inventory_page(42, 1)[0], 0)
        self.assertEqual(listing["price"], 300)
        detail = self.store.market_listing(card["card_code"])
        self.assertTrue(detail["has_sleeve"])
        self.assertEqual(detail["freshness_stars"], 5)

        self.store.buy_market_listing(43, card["card_code"])

        self.assertEqual(self.store.market_page(1)[0], 0)
        self.assertEqual(
            self.store.card_detail(card["card_code"])["owner_id"], 43
        )
        self.assertEqual(self.store.get_user_items(43)["pokedollars"], 200)
        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 300)

    def test_market_rejects_insufficient_golden_bottle_caps(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.add_market_listing(
            42, card["card_code"], "gbc", 2, now=20
        )
        self.store.set_user_items(43, golden_bottle_caps=1)

        with self.assertRaises(InsufficientItemsError):
            self.store.buy_market_listing(43, card["card_code"])

        self.assertEqual(self.store.market_listing(card["card_code"])["seller_id"], 42)
        self.assertEqual(
            self.store.get_user_items(43)["golden_bottle_caps"], 1
        )

    def test_market_pages_are_capped_at_ten_cards(self):
        for index in range(11):
            drop_id = self.store.create_drop(
                1, cards(), expires_at=100, dropper_id=999
            )
            card = self.store.claim_card(
                drop_id, index % 3, owner_id=42, now=10, cooldown_seconds=0
            )
            self.store.add_market_listing(
                42, card["card_code"], "pd", index + 1, now=index
            )

        total, first_page = self.store.market_page(1)
        _, second_page = self.store.market_page(2)

        self.assertEqual(total, 11)
        self.assertEqual(len(first_page), 10)
        self.assertEqual(len(second_page), 1)

    def test_activity_drop_role_persists_with_settings(self):
        self.assertFalse(self.store.set_activity_drop_role(1, 42))
        self.store.set_activity_drop_channel(1, 123)
        self.assertTrue(self.store.set_activity_drop_role(1, 42))

        restarted = InventoryStore(self.store.path)
        restarted.initialize()

        self.assertEqual(restarted.activity_drop_role(1), 42)
        self.assertIsNone(restarted.activity_drop_role(2))

    def test_additional_drop_channels_are_persisted(self):
        self.store.set_activity_drop_channel(1, 123)
        self.store.add_drop_channel(1, 456)

        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        self.assertEqual(restarted.drop_channels(1), [123, 456])
        self.assertTrue(restarted.is_drop_channel(1, 123))
        self.assertTrue(restarted.is_drop_channel(1, 456))
        self.assertFalse(restarted.is_drop_channel(1, 789))

    def test_card_grading_charges_payment_once_and_persists(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.set_user_items(42, pokedollars=900)
        self.store.add_sleeve(card["card_code"], now=10)

        graded = self.store.grade_card(
            42, card["card_code"], 10, "Gem Mint", "CERT123", "pd", now=20
        )

        self.assertEqual(graded["grade"], 10)
        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 150)
        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        detail = restarted.card_detail(card["card_code"])
        self.assertEqual(detail["grade_label"], "Gem Mint")
        self.assertEqual(detail["certification_code"], "CERT123")
        with self.assertRaisesRegex(ValueError, "already been graded"):
            restarted.grade_card(
                42, card["card_code"], 9, "Mint", "CERT456", "pd", now=30
            )

    def test_card_grading_requires_a_sleeve(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.set_user_items(42, pokedollars=900)

        with self.assertRaisesRegex(ValueError, "must sleeve"):
            self.store.grade_card(
                42, card["card_code"], 10, "Gem Mint", "CERT123", "pd", now=20
            )

        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 900)
        self.assertIsNone(self.store.card_detail(card["card_code"])["grade"])

    def test_card_bribe_uses_amount_to_raise_lower_or_leave_grade(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.set_user_items(42, pokedollars=10_000)
        self.store.add_sleeve(card["card_code"], now=10)
        self.store.grade_card(
            42, card["card_code"], 7, "Near Mint", "CERT123", "pd", now=20
        )

        lowered = self.store.bribe_grade(
            42, card["card_code"], 74, acceptance_roll=0, now=30
        )
        self.assertEqual((lowered["outcome"], lowered["grade"]), ("lowered", 6))

        unchanged = self.store.bribe_grade(
            42, card["card_code"], 200, acceptance_roll=2, now=40
        )
        self.assertEqual((unchanged["outcome"], unchanged["grade"]), ("unchanged", 6))

        raised = self.store.bribe_grade(
            42, card["card_code"], 300, acceptance_roll=2, now=50
        )
        self.assertEqual((raised["outcome"], raised["grade"]), ("raised", 7))
        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 8_676)
        detail = self.store.card_detail(card["card_code"])
        self.assertEqual((detail["grade"], detail["grade_label"]), (7, "Near Mint"))

    def test_card_bribe_rejects_ungraded_card_without_charging(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.set_user_items(42, pokedollars=500)

        with self.assertRaisesRegex(ValueError, "Graded card"):
            self.store.bribe_grade(42, card["card_code"], 100)

        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 500)

    def test_card_grading_rejects_an_insufficient_bottle_cap_balance(self):
        drop_id = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        card = self.store.claim_card(
            drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        self.store.add_sleeve(card["card_code"], now=10)

        with self.assertRaisesRegex(InsufficientItemsError, "Golden Bottle Cap"):
            self.store.grade_card(
                42, card["card_code"], 9, "Mint", "CERT123", "gbc", now=20
            )

        self.assertIsNone(self.store.card_detail(card["card_code"])["grade"])

    def test_each_copy_gets_a_unique_code_and_claims_persist(self):
        first_drop = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        second_drop = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)

        first_copy = self.store.claim_card(first_drop, 0, owner_id=42, now=10)
        second_copy = self.store.claim_card(second_drop, 0, owner_id=43, now=10)

        self.assertNotEqual(first_copy["card_code"], second_copy["card_code"])
        self.assertEqual(first_copy["print_number"], 1)
        self.assertEqual(second_copy["print_number"], 2)
        total, inventory = self.store.inventory_page(owner_id=42, page=1)
        self.assertEqual(total, 1)
        self.assertEqual({card["set_name"] for card in inventory}, {"Perfect Order"})
        self.assertEqual(inventory[0]["print_number"], 1)

    def test_same_named_card_variants_have_independent_prints(self):
        first_variant = {
            **cards()[0],
            "id": "card-moltres-12",
            "name": "Moltres",
            "number": "12",
            "image_url": "https://cards.example/moltres-12.png",
        }
        second_variant = {
            **cards()[1],
            "id": "card-moltres-27",
            "name": "Moltres",
            "number": "27",
            "image_url": "https://cards.example/moltres-27.png",
        }
        for index, variant in enumerate((first_variant, second_variant)):
            drop_id = self.store.create_drop(
                1, [variant, variant, variant], expires_at=100, dropper_id=999
            )
            claimed = self.store.claim_card(
                drop_id, 0, owner_id=42, now=10 + index, cooldown_seconds=0
            )
            self.assertEqual(claimed["print_number"], 1)

        _, inventory = self.store.inventory_page(42, 1)
        self.assertEqual(
            {card["print_number"] for card in inventory},
            {1},
        )
        self.assertEqual(
            {card["number"] for card in inventory},
            {"12", "27"},
        )

    def test_a_drop_card_can_only_be_claimed_once(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        self.store.claim_card(drop_id, 0, owner_id=42, now=10)

        with self.assertRaises(CardAlreadyClaimedError):
            self.store.claim_card(drop_id, 0, owner_id=43, now=10)

    def test_expired_drop_cannot_be_claimed(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=10, dropper_id=999)

        with self.assertRaises(DropExpiredError):
            self.store.claim_card(drop_id, 0, owner_id=42, now=10)

    def test_expired_published_drops_remain_until_buttons_are_removed(self):
        drop_id = self.store.create_drop(123, cards(), expires_at=10, dropper_id=999)
        self.store.set_drop_message(drop_id, 456, expires_at=20)
        unpublished = self.store.create_drop(123, cards(), expires_at=10, dropper_id=999)

        pending = self.store.pending_drops(now=20)

        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["drop_id"], drop_id)
        self.assertEqual(pending[0]["channel_id"], 123)
        self.assertEqual(pending[0]["message_id"], 456)
        self.assertEqual(pending[0]["expires_at"], 20)
        with self.assertRaises(DropExpiredError):
            self.store.claim_card(drop_id, 0, owner_id=42, now=20)
        with self.assertRaises(DropExpiredError):
            self.store.set_drop_message(unpublished, 789, expires_at=30)
        self.store.remove_drop(drop_id)
        self.assertEqual(self.store.pending_drops(now=20), [])

    def test_user_can_claim_again_after_ten_minutes(self):
        first_drop = self.store.create_drop(1, cards(), expires_at=2000, dropper_id=999)
        second_drop = self.store.create_drop(1, cards(), expires_at=2000, dropper_id=999)
        self.store.claim_card(first_drop, 0, owner_id=42, now=10)
        restarted_store = InventoryStore(self.store.path)
        restarted_store.initialize()

        with self.assertRaises(CardClaimCooldownError) as error:
            restarted_store.claim_card(second_drop, 0, owner_id=42, now=609)
        self.assertEqual(error.exception.retry_after, 1)

        next_card = restarted_store.claim_card(
            second_drop, 0, owner_id=42, now=610
        )
        self.assertEqual(next_card["print_number"], 2)

    def test_contest_window_persists_and_can_finish_after_drop_expiry(self):
        drop = self.store.create_drop(1, cards(), expires_at=103, dropper_id=42)
        self.assertEqual(self.store.join_claim_contest(drop, 0, 1, now=100), (105, True))
        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        self.assertEqual(restarted.join_claim_contest(drop, 0, 2, now=102), (105, True))
        self.assertEqual(restarted.join_claim_contest(drop, 0, 2, now=102), (105, False))
        with self.assertRaises(DropExpiredError):
            restarted.join_claim_contest(drop, 0, 3, now=103)
        with self.assertRaises(ClaimContestClosedError):
            restarted.claim_card(drop, 0, 1, now=104, contest=True)
        card = restarted.claim_card(drop, 0, 2, now=105, contest=True)
        self.assertEqual(card["name"], "Pikachu")
        self.assertEqual(restarted.claim_contests(drop), [])
        self.assertEqual(restarted.inventory_page(2, 1)[0], 1)

    def test_contest_rejects_late_entries_while_drop_is_open(self):
        drop = self.store.create_drop(1, cards(), expires_at=200, dropper_id=42)
        self.store.join_claim_contest(drop, 0, 1, now=100)
        with self.assertRaises(ClaimContestClosedError):
            self.store.join_claim_contest(drop, 0, 2, now=105)

    def test_cooldowns_are_scoped_by_user_and_action(self):
        self.assertEqual(self.store.acquire_cooldown(42, "drop", 1200, now=10.5), 0)
        self.assertEqual(self.store.acquire_cooldown(42, "drop", 1200, now=11), 1199.5)
        self.assertEqual(self.store.acquire_cooldown(43, "drop", 1200, now=11), 0)
        self.assertEqual(self.store.acquire_cooldown(42, "daily", 86400, now=11), 0)
        self.assertEqual(self.store.reset_all_cooldowns("drop"), 2)
        self.assertEqual(self.store.acquire_cooldown(42, "drop", 1200, now=12), 0)
        self.assertEqual(self.store.acquire_cooldown(42, "daily", 86400, now=12), 86399)

    def test_refund_cooldown_only_removes_the_requested_user_action(self):
        self.store.acquire_cooldown(42, "drop", 1200, now=10)
        self.store.acquire_cooldown(42, "daily", 86400, now=10)
        self.store.acquire_cooldown(43, "drop", 1200, now=10)

        self.assertTrue(self.store.refund_cooldown(42, "drop"))
        self.assertFalse(self.store.refund_cooldown(42, "drop"))
        self.assertEqual(
            self.store.acquire_cooldown(42, "drop", 1200, now=11), 0
        )
        self.assertEqual(
            self.store.acquire_cooldown(42, "daily", 86400, now=11), 86399
        )
        self.assertEqual(
            self.store.acquire_cooldown(43, "drop", 1200, now=11), 1199
        )

    def test_simultaneous_cooldown_attempts_only_allow_one(self):
        def acquire(_):
            return InventoryStore(self.store.path).acquire_cooldown(
                42, "drop", 1200, now=10
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(acquire, range(8)))
        self.assertEqual(results.count(0), 1)
        self.assertEqual(results.count(1200), 7)

    def test_inventory_pages_are_capped_at_twenty_cards(self):
        for _ in range(7):
            drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
            for slot in range(3):
                self.store.claim_card(
                    drop_id, slot, owner_id=42, now=10, cooldown_seconds=0
                )

        total, first_page = self.store.inventory_page(owner_id=42, page=1)
        _, second_page = self.store.inventory_page(owner_id=42, page=2)

        self.assertEqual(total, 21)
        self.assertEqual(len(first_page), 20)
        self.assertEqual(len(second_page), 1)

    def test_inventory_page_filters_by_name_set_and_pokemon(self):
        inventory_cards = [
            {"id": "pika-a", "name": "Pikachu ex", "set_name": "Surging Sparks"},
            {"id": "pika-b", "name": "Pikachu", "set_name": "151"},
            {"id": "char", "name": "Charizard ex", "set_name": "Obsidian Flames"},
        ]
        for card in inventory_cards:
            drop_id = self.store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=999
            )
            self.store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )

        self.assertEqual(self.store.inventory_page(42, 1, "n", "char")[0], 1)
        self.assertEqual(
            self.store.inventory_page(42, 1, "s", "surging")[1][0]["name"],
            "Pikachu ex",
        )
        self.assertEqual(self.store.inventory_page(42, 1, "p", "pikachu")[0], 2)
        self.assertEqual(self.store.inventory_page(42, 1, "n", "mew")[0], 0)

    def test_inventory_page_filters_sleeved_cards(self):
        inventory_cards = [
            {"id": "sleeved", "name": "Pikachu", "set_name": "151"},
            {"id": "plain", "name": "Charizard", "set_name": "Obsidian Flames"},
        ]
        claimed = []
        for card in inventory_cards:
            drop_id = self.store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=999
            )
            claimed.append(
                self.store.claim_card(
                    drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
                )
            )
        self.store.add_sleeve(claimed[0]["card_code"], now=10)

        total, sleeved = self.store.inventory_page(42, 1, "sl")

        self.assertEqual(total, 1)
        self.assertEqual(sleeved[0]["card_code"], claimed[0]["card_code"])
        self.assertTrue(sleeved[0]["has_sleeve"])

    def test_inventory_page_filters_graded_cards(self):
        inventory_cards = [
            {"id": "graded", "name": "Pikachu", "set_name": "151"},
            {"id": "plain", "name": "Charizard", "set_name": "Obsidian Flames"},
        ]
        claimed = []
        for card in inventory_cards:
            drop_id = self.store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=999
            )
            claimed.append(
                self.store.claim_card(
                    drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
                )
            )
        self.store.set_user_items(42, pokedollars=750)
        self.store.add_sleeve(claimed[0]["card_code"], now=10)
        self.store.grade_card(
            42, claimed[0]["card_code"], 10, "Gem Mint", "CERT123", "pd", now=20
        )

        total, graded = self.store.inventory_page(42, 1, "graded")

        self.assertEqual(total, 1)
        self.assertEqual(graded[0]["card_code"], claimed[0]["card_code"])
        self.assertEqual(graded[0]["grade"], 10)

    def test_inventory_page_supports_each_order(self):
        inventory_cards = [
            {
                "id": "common",
                "name": "Zubat",
                "set_name": "Beta",
                "rarity": "Common",
            },
            {
                "id": "rare",
                "name": "Bulbasaur",
                "set_name": "Alpha",
                "rarity": "Hyper Rare",
            },
            {
                "id": "other",
                "name": "Mew",
                "set_name": "Gamma",
                "rarity": "Rare",
            },
        ]
        for card in inventory_cards:
            drop_id = self.store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=999
            )
            self.store.claim_card(
                drop_id, 0, owner_id=42, now=10, cooldown_seconds=0
            )
        self.store.add_wishlist_card(1, inventory_cards[0])
        self.store.add_wishlist_card(2, inventory_cards[0])
        self.store.add_wishlist_card(1, inventory_cards[1])

        def names(order):
            return [
                card["name"]
                for card in self.store.inventory_page(42, 1, order=order)[1]
            ]

        self.assertEqual(names("rarity")[0], "Bulbasaur")
        self.assertEqual(names("wishlist")[:2], ["Zubat", "Bulbasaur"])
        self.assertEqual(names("alphabetic"), ["Bulbasaur", "Mew", "Zubat"])
        self.assertEqual(names("set"), ["Bulbasaur", "Zubat", "Mew"])
        self.assertEqual(names("time")[0], "Mew")

    def test_wishlist_limit_duplicates_removal_and_persistence(self):
        for index in range(15):
            self.store.add_wishlist_card(42, {**cards()[0], "id": str(index)})
        with self.assertRaises(WishlistDuplicateError):
            self.store.add_wishlist_card(42, {**cards()[0], "id": "0"})
        with self.assertRaises(WishlistFullError):
            self.store.add_wishlist_card(42, {**cards()[0], "id": "15"})
        self.store.add_wishlist_card(43, {**cards()[0], "id": "0"})
        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        self.assertEqual(len(restarted.wishlist_cards(42)), 15)
        self.assertEqual(restarted.wishlist_counts()["0"], 2)
        self.assertTrue(restarted.remove_wishlist_card(42, "0"))
        self.assertFalse(restarted.remove_wishlist_card(42, "0"))
        restarted.add_wishlist_card(42, {**cards()[0], "id": "15"})
        self.assertEqual(restarted.wishlist_counts()["0"], 1)

    def test_notifications_are_opt_in_deduplicated_and_persistent(self):
        for owner in (42, 43):
            for card in cards()[:2]:
                self.store.add_wishlist_card(owner, card)
        self.assertEqual(
            self.store.wishlist_notification_users(["card-0"]), [42, 43]
        )
        self.assertFalse(self.store.toggle_wishlist_notifications(42))
        self.assertEqual(
            self.store.wishlist_notification_users(["card-0"]), [43]
        )
        self.assertTrue(self.store.toggle_wishlist_notifications(42))
        restarted = InventoryStore(self.store.path)
        self.assertEqual(
            restarted.wishlist_notification_users(["card-0", "card-1"]),
            [42, 43],
        )
        self.assertFalse(restarted.toggle_wishlist_notifications(42))
        self.assertEqual(
            restarted.wishlist_notification_users(["card-0"]), [43]
        )

    def test_catalog_reconciliation_separates_reused_card_ids(self):
        legacy_id = "csv-shared-1/100"
        first_card = {
            **cards()[0],
            "id": legacy_id,
            "name": "Bulbasaur",
            "set_name": "Set A",
            "image_url": "https://cards.example/bulbasaur.png",
        }
        second_card = {
            **cards()[1],
            "id": legacy_id,
            "name": "Sprigatito",
            "set_name": "Set B",
            "image_url": "https://cards.example/sprigatito.png",
        }
        for index, card in enumerate((first_card, second_card)):
            drop = self.store.create_drop(
                1, [card, card, card], expires_at=100, dropper_id=999
            )
            self.store.claim_card(
                drop, 0, owner_id=40 + index, now=10, cooldown_seconds=0
            )
        self.store.add_wishlist_card(99, first_card)

        first_id = "card-bulbasaur"
        second_id = "card-sprigatito"
        self.store.reconcile_catalog_card_ids([
            {**first_card, "id": first_id, "legacy_id": legacy_id},
            {**second_card, "id": second_id, "legacy_id": legacy_id},
        ])

        self.assertEqual(
            self.store.wishlist_notification_users([first_id]), [99]
        )
        self.assertEqual(
            self.store.wishlist_notification_users([second_id]), []
        )
        _, first_inventory = self.store.inventory_page(40, 1)
        _, second_inventory = self.store.inventory_page(41, 1)
        self.assertEqual(first_inventory[0]["card_id"], first_id)
        self.assertEqual(first_inventory[0]["print_number"], 1)
        self.assertEqual(second_inventory[0]["card_id"], second_id)
        self.assertEqual(second_inventory[0]["print_number"], 1)

    def test_inventory_shows_global_wishlist_count_for_card_id(self):
        drop = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        self.store.claim_card(drop, 0, owner_id=42, now=10)
        self.store.add_wishlist_card(42, cards()[0])
        self.store.add_wishlist_card(43, cards()[0])
        self.assertEqual(self.store.inventory_page(42, 1)[1][0]["wishlist_count"], 2)

    def test_existing_inventory_is_migrated_into_global_prints(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy_path) as connection:
            connection.execute(
                """
                CREATE TABLE inventory (
                    card_code TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    card_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    set_name TEXT NOT NULL,
                    image_url TEXT,
                    rarity TEXT,
                    claimed_at INTEGER NOT NULL
                )
                """
            )
            connection.executemany(
                """
                INSERT INTO inventory(
                    card_code, owner_id, card_id, name, set_name, claimed_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    ("OLD000000001", 42, "same-card", "Pikachu", "Perfect Order", 1),
                    ("OLD000000002", 43, "same-card", "Pikachu", "Perfect Order", 2),
                ],
            )

        legacy_store = InventoryStore(legacy_path)
        legacy_store.initialize()
        legacy_cards = cards()
        legacy_cards[0]["id"] = "same-card"
        drop_id = legacy_store.create_drop(1, legacy_cards, expires_at=100, dropper_id=999)
        card = legacy_store.claim_card(drop_id, 0, owner_id=44, now=10)

        self.assertEqual(card["print_number"], 3)

    def test_card_freshness_decays_from_five_to_zero_over_seven_days(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)
        card_code = claimed["card_code"]

        # At claim time, should have 5 stars
        self.assertEqual(self.store.card_freshness(card_code, now=10), 5)

        # At midpoint (3.5 days), should have ~2-3 stars (2.5 rounds to 2 or 3)
        three_days_later = 10 + (3 * 24 * 3600)
        freshness_at_3_days = self.store.card_freshness(card_code, now=three_days_later)
        self.assertIn(freshness_at_3_days, [2, 3])

        # At 7 days, should have 0 stars
        seven_days_later = 10 + (7 * 24 * 3600)
        self.assertEqual(self.store.card_freshness(card_code, now=seven_days_later), 0)

        # After 7 days, should still be 0
        eight_days_later = 10 + (8 * 24 * 3600)
        self.assertEqual(self.store.card_freshness(card_code, now=eight_days_later), 0)

    def test_card_detail_returns_freshness_and_dropper_info(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)
        card_code = claimed["card_code"]

        detail = self.store.card_detail(card_code, now=10)

        self.assertIsNotNone(detail)
        self.assertEqual(detail["card_code"], card_code)
        self.assertEqual(detail["owner_id"], 42)
        self.assertEqual(detail["dropper_id"], 999)
        self.assertEqual(detail["freshness_stars"], 5)
        self.assertEqual(detail["print_number"], 1)
        self.assertEqual(detail["name"], "Pikachu")
        self.assertEqual(detail["set_name"], "Perfect Order")

    def test_user_items_start_empty(self):
        items = self.store.get_user_items(42)
        self.assertEqual(items["pokedollars"], 0)
        self.assertEqual(items["sleeves"], 0)
        self.assertEqual(items["daily_streak"], 0)

    def test_set_and_get_user_items(self):
        self.store.set_user_items(42, pokedollars=500, sleeves=3, daily_streak=5)
        items = self.store.get_user_items(42)
        self.assertEqual(items["pokedollars"], 500)
        self.assertEqual(items["sleeves"], 3)
        self.assertEqual(items["daily_streak"], 5)

    def test_sleeve_on_card_keeps_it_at_five_stars(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)
        card_code = claimed["card_code"]

        # At 7 days, normally would be 0 stars
        seven_days_later = 10 + (7 * 24 * 3600)
        self.assertEqual(self.store.card_freshness(card_code, now=seven_days_later), 0)

        # Apply sleeve
        self.store.add_sleeve(card_code)
        self.assertTrue(self.store.has_sleeve(card_code))

        # Now should stay at 5 stars
        self.assertEqual(self.store.card_freshness(card_code, now=seven_days_later), 5)
        self.assertEqual(self.store.card_freshness(card_code, now=10 + (30 * 24 * 3600)), 5)

    def test_card_detail_includes_sleeve_status(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)
        card_code = claimed["card_code"]

        detail = self.store.card_detail(card_code, now=10)
        self.assertEqual(detail["has_sleeve"], 0)

        self.store.add_sleeve(card_code)
        detail = self.store.card_detail(card_code, now=10)
        self.assertEqual(detail["has_sleeve"], 1)

    def test_release_payout_uses_rarity_and_freshness_with_a_150_pd_cap(self):
        self.assertEqual(
            release_pokedollars({"rarity": "Common"}, freshness_stars=5), 10
        )
        self.assertEqual(
            release_pokedollars({"rarity": "Hyper Rare"}, freshness_stars=5), 135
        )
        self.assertEqual(
            release_pokedollars({"rarity": "Amazing Rare"}, freshness_stars=5), 150
        )
        self.assertEqual(
            release_pokedollars({"rarity": "Amazing Rare"}, freshness_stars=2), 60
        )
        self.assertEqual(
            release_pokedollars({"rarity": "Common"}, freshness_stars=0), 0
        )

    def test_release_one_card_awards_pd_and_removes_it(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)

        result = self.store.release_cards(42, claimed["card_code"], now=10)

        self.assertEqual(result["pokedollars"], 10)
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(self.store.inventory_page(42, 1)[0], 0)
        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 10)

    def test_releasing_copies_keeps_print_numbers_dense(self):
        claimed = []
        for index in range(3):
            drop_id = self.store.create_drop(
                1, cards(), expires_at=100, dropper_id=999
            )
            claimed.append(
                self.store.claim_card(
                    drop_id, 0, owner_id=index + 40, now=index + 10,
                    cooldown_seconds=0,
                )
            )

        self.store.release_cards(40, claimed[0]["card_code"], now=20)
        _, owner_41_cards = self.store.inventory_page(41, 1)
        _, owner_42_cards = self.store.inventory_page(42, 1)

        self.assertEqual(owner_41_cards[0]["print_number"], 1)
        self.assertEqual(owner_42_cards[0]["print_number"], 2)

        next_drop = self.store.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        next_copy = self.store.claim_card(
            next_drop, 0, owner_id=43, now=30, cooldown_seconds=0
        )
        self.assertEqual(next_copy["print_number"], 3)

    def test_initialize_repairs_inflated_print_counters_and_numbers(self):
        first_drop = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        card = self.store.claim_card(
            first_drop, 0, owner_id=42, now=10, cooldown_seconds=0
        )
        with sqlite3.connect(self.store.path) as connection:
            connection.execute(
                "UPDATE inventory SET print_number = 8 WHERE card_code = ?",
                (card["card_code"],),
            )
            connection.execute(
                "UPDATE card_prints SET print_count = 8 WHERE card_id = ?",
                (card["id"],),
            )

        restarted = InventoryStore(self.store.path)
        restarted.initialize()
        next_drop = restarted.create_drop(
            1, cards(), expires_at=100, dropper_id=999
        )
        next_card = restarted.claim_card(
            next_drop, 0, owner_id=43, now=20, cooldown_seconds=0
        )

        self.assertEqual(next_card["print_number"], 2)
        _, owner_42_cards = restarted.inventory_page(42, 1)
        self.assertEqual(owner_42_cards[0]["print_number"], 1)

    def test_release_all_releases_every_card_and_updates_active_trades(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = [
            self.store.claim_card(
                drop_id, slot, owner_id=42, now=10, cooldown_seconds=0
            )
            for slot in range(3)
        ]
        trade_id = self.store.create_trade(42, 43, now=10)
        self.store.add_to_trade(trade_id, 42, [claimed[0]["card_code"]], now=10)

        result = self.store.release_cards(42, now=10)

        self.assertEqual(result["pokedollars"], 30)
        self.assertEqual(result["removed_from_trades"], 1)
        self.assertEqual(self.store.get_all_user_cards(42), [])
        self.assertEqual(self.store.get_trade(trade_id)["initiator_cards_json"], "[]")
        self.assertEqual(self.store.get_user_items(42)["pokedollars"], 30)

    def test_release_rejects_other_users_card_and_active_trade_card(self):
        drop_id = self.store.create_drop(1, cards(), expires_at=100, dropper_id=999)
        claimed = self.store.claim_card(drop_id, 0, owner_id=42, now=10)

        wrong_owner = self.store.release_cards(43, claimed["card_code"], now=10)
        self.assertTrue(wrong_owner["not_owned"])

        trade_id = self.store.create_trade(42, 43, now=10)
        self.store.add_to_trade(trade_id, 42, [claimed["card_code"]], now=10)
        released = self.store.release_cards(42, claimed["card_code"], now=10)
        self.assertEqual(released["removed_from_trades"], 1)
        self.assertEqual(self.store.inventory_page(42, 1)[0], 0)
        self.assertEqual(self.store.get_trade(trade_id)["initiator_cards_json"], "[]")


if __name__ == "__main__":
    unittest.main()
