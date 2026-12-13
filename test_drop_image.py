import unittest
from io import BytesIO
from unittest.mock import Mock, patch

from PIL import Image

from grade_image import HEIGHT as GRADED_HEIGHT
from grade_image import WIDTH as GRADED_WIDTH
from grade_image import create_graded_card_image
from drop_image import (
    CARD_SIZE,
    GAP,
    PADDING,
    create_drop_image,
)


def image_bytes(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (100, 140), color)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class DropImageTests(unittest.TestCase):
    @patch("grade_image.requests.get")
    def test_graded_card_image_contains_a_portrait_card_in_a_slab(self, get):
        response = Mock()
        response.status_code = 200
        response.content = image_bytes((60, 100, 180))
        get.return_value = response

        result = create_graded_card_image(
            {
                "name": "Pikachu",
                "set_name": "Test Set",
                "rarity": "Rare",
                "image_url": "https://cards/pikachu.png",
                "print_number": 4,
                "card_code": "CARD123",
                "grade": 10,
                "grade_label": "Gem Mint",
                "certification_code": "CERT123",
            }
        )

        with Image.open(result) as image:
            self.assertEqual(image.size, (GRADED_WIDTH, GRADED_HEIGHT))
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(
                image.getpixel((GRADED_WIDTH // 2, 1000))[:3],
                (60, 100, 180),
            )
            self.assertNotEqual(
                image.getpixel((GRADED_WIDTH // 2, 1070))[:3],
                (60, 100, 180),
            )

    @patch("drop_image.requests.get")
    def test_composes_three_cards_in_a_single_horizontal_image(self, get):
        colors = [(200, 20, 20), (20, 200, 20), (20, 20, 200)]
        responses = []
        for color in colors:
            response = Mock()
            response.status_code = 200
            response.content = image_bytes(color)
            responses.append(response)
        get.side_effect = responses

        result = create_drop_image(
            [{"name": str(index), "image_url": f"https://cards/{index}.png"} for index in range(3)]
        )

        with Image.open(result) as image:
            expected_width = PADDING * 2 + CARD_SIZE[0] * 3 + GAP * 2
            self.assertEqual(image.size, (expected_width, PADDING * 2 + CARD_SIZE[1]))
            for index, color in enumerate(colors):
                x = PADDING + index * (CARD_SIZE[0] + GAP) + CARD_SIZE[0] // 2
                y = PADDING + CARD_SIZE[1] // 2
                self.assertEqual(image.getpixel((x, y)), color)
        self.assertEqual(get.call_count, 3)

    @patch("drop_image.requests.get")
    def test_rejects_missing_images_instead_of_showing_placeholder_card(self, get):
        response1 = Mock()
        response1.status_code = 200
        response1.content = image_bytes((200, 20, 20))

        response2 = Mock()
        response2.status_code = 404

        response3 = Mock()
        response3.status_code = 200
        response3.content = image_bytes((20, 20, 200))

        get.side_effect = [response1, response2, response3]

        with self.assertRaisesRegex(ValueError, "Card image was not found"):
            create_drop_image(
                [
                    {"name": "card1", "image_url": "https://cards/1.png"},
                    {"name": "card2", "image_url": "https://cards/2.png"},
                    {"name": "card3", "image_url": "https://cards/3.png"},
                ]
            )

        self.assertEqual(get.call_count, 2)

    def test_rejects_cards_without_an_image_url(self):
        with self.assertRaisesRegex(ValueError, "has no image URL"):
            create_drop_image(
                [
                    {"name": "card1"},
                    {"name": "card2", "image_url": "https://cards/2.png"},
                    {"name": "card3", "image_url": "https://cards/3.png"},
                ]
            )

    @patch("drop_image.requests.get")
    def test_rejects_logo_images_even_when_the_server_returns_success(self, get):
        response = Mock()
        response.status_code = 200
        response.content = image_bytes((20, 200, 20))
        get.return_value = response

        landscape = Image.new("RGB", (400, 100), (20, 200, 20))
        output = BytesIO()
        landscape.save(output, format="PNG")
        response.content = output.getvalue()

        with self.assertRaisesRegex(ValueError, "not portrait-oriented"):
            create_drop_image(
                [
                    {"name": "card1", "image_url": "https://cards/1.png"},
                    {"name": "card2", "image_url": "https://cards/2.png"},
                    {"name": "logo", "image_url": "https://cards/logo.png"},
                ]
            )

    @patch("drop_image.requests.get")
    def test_replaces_broken_pokemon_go_cardcodex_urls(self, get):
        response = Mock()
        response.status_code = 200
        response.content = image_bytes((20, 200, 20))
        get.side_effect = [response, response, response]

        create_drop_image(
            [
                {
                    "id": (
                        f"pgo-{number}"
                        if number != 18
                        else "csv-sword & shield-18/78"
                    ),
                    "name": name,
                    "image_url": (
                        f"https://cardcodex.com/broken/pokemon-pgo-{number}-card.png"
                    ),
                }
                for number, name in (
                    (1, "Bulbasaur"),
                    (13, "Numel"),
                    (18, "Radiant Blastoise"),
                )
            ]
        )

        self.assertEqual(
            [call.args[0] for call in get.call_args_list],
            [
                "https://images.pokemontcg.io/pgo/1_hires.png",
                "https://images.pokemontcg.io/pgo/13_hires.png",
                "https://images.pokemontcg.io/pgo/18_hires.png",
            ],
        )

    def test_requires_exactly_three_cards(self):
        with self.assertRaises(ValueError):
            create_drop_image([])

if __name__ == "__main__":
    unittest.main()
