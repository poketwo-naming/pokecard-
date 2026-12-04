import unittest
from io import BytesIO
from unittest.mock import Mock, patch

from PIL import Image

from drop_image import (
    CARD_SIZE,
    GAP,
    INVENTORY_ROW_HEIGHT,
    INVENTORY_WIDTH,
    PADDING,
    create_drop_image,
    create_inventory_image,
)


def image_bytes(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (100, 140), color)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class DropImageTests(unittest.TestCase):
    @patch("drop_image.requests.get")
    def test_composes_three_cards_in_a_single_horizontal_image(self, get):
        colors = [(200, 20, 20), (20, 200, 20), (20, 20, 200)]
        responses = []
        for color in colors:
            response = Mock()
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

    def test_requires_exactly_three_cards(self):
        with self.assertRaises(ValueError):
            create_drop_image([])

    @patch("drop_image.requests.get")
    def test_inventory_image_shows_small_cards_in_rows(self, get):
        response = Mock()
        response.content = image_bytes((100, 120, 140))
        get.return_value = response

        result = create_inventory_image(
            [
                {
                    "image_url": "https://cards.example/pikachu.png",
                    "name": "Pikachu",
                    "set_name": "Perfect Order",
                    "card_code": "ABC123",
                    "print_number": 41,
                }
            ],
            page=1,
            total_pages=1,
        )

        with Image.open(result) as image:
            self.assertEqual(
                image.size, (INVENTORY_WIDTH, 44 + INVENTORY_ROW_HEIGHT)
            )
        get.assert_called_once()

    def test_inventory_image_rejects_more_than_twenty_cards(self):
        with self.assertRaises(ValueError):
            create_inventory_image([{}] * 21, page=1, total_pages=2)


if __name__ == "__main__":
    unittest.main()
