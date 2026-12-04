import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

from sync_drop_data import _all_api_cards, build_drop_data


def api_card(
    card_id: str, name: str, set_id: str, set_name: str, rarity: str
) -> dict:
    return {
        "id": card_id,
        "name": name,
        "number": "1",
        "rarity": rarity,
        "images": {"large": f"https://images.example/{card_id}.png"},
        "set": {"id": set_id, "name": set_name},
    }


class SyncDropDataTests(unittest.TestCase):
    def test_fetches_every_page_of_the_real_card_catalog(self):
        first_page_cards = [{"id": str(index)} for index in range(250)]
        last_page_card = {"id": "250"}
        first_response = Mock()
        first_response.status_code = 200
        first_response.json.return_value = {
            "data": first_page_cards,
            "totalCount": 251,
        }
        last_response = Mock()
        last_response.status_code = 200
        last_response.json.return_value = {
            "data": [last_page_card],
            "totalCount": 251,
        }
        session = Mock(spec=requests.Session)
        session.get.side_effect = [first_response, last_response]

        with tempfile.TemporaryDirectory() as directory:
            cards = _all_api_cards(session, Path(directory))

        self.assertEqual(len(cards), 251)
        self.assertEqual([call.kwargs["params"]["page"] for call in session.get.call_args_list], [1, 2])

    def test_keeps_all_sets_and_attaches_only_matching_set_rates(self):
        rate_sets = [
            {
                "slug": "perfect-order",
                "name": "Perfect Order",
                "tiers": [
                    {
                        "name": "Illustration Rare (IR)",
                        "cards": [{"name": "Pikachu", "pull_rate": 100}],
                    }
                ],
            }
        ]
        api_cards = [
            api_card("me3-1", "Pikachu", "me3", "Perfect Order", "Illustration Rare"),
            api_card("me3-2", "Bulbasaur", "me3", "Perfect Order Alias", "Common"),
            api_card("base1-1", "Bulbasaur", "base1", "Base Set", "Rare"),
        ]

        data = build_drop_data(rate_sets, api_cards)

        self.assertEqual(data["source"]["card_count"], 3)
        self.assertEqual(
            {card_set["name"] for card_set in data["sets"]},
            {"Perfect Order", "Base Set"},
        )
        perfect_order = next(
            card_set for card_set in data["sets"] if card_set["name"] == "Perfect Order"
        )
        pikachu = next(card for card in perfect_order["cards"] if card["name"] == "Pikachu")
        bulbasaur = next(
            card for card in perfect_order["cards"] if card["name"] == "Bulbasaur"
        )
        self.assertEqual(pikachu["pull_rate"], 100)
        self.assertEqual(pikachu["set_name"], "Perfect Order")
        self.assertIsNone(bulbasaur["pull_rate"])
        self.assertEqual(bulbasaur["set_name"], "Perfect Order")


if __name__ == "__main__":
    unittest.main()
