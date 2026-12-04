from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any

import requests
from PIL import Image, ImageDraw


CARD_SIZE = (260, 360)
GAP = 20
PADDING = 16
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
BACKGROUND = (31, 31, 35)
INVENTORY_THUMBNAIL = (42, 56)
INVENTORY_ROW_HEIGHT = 64
INVENTORY_WIDTH = 760


def create_drop_image(cards: Sequence[Mapping[str, Any]]) -> BytesIO:
    if len(cards) != 3:
        raise ValueError("A drop image requires exactly three cards")

    images: list[Image.Image] = []
    for card in cards:
        image_url = card.get("image_url")
        if not image_url:
            raise ValueError(f"Card {card.get('name')!r} has no image URL")

        response = requests.get(image_url, timeout=15)
        response.raise_for_status()
        if len(response.content) > MAX_IMAGE_BYTES:
            raise ValueError(f"Card image for {card.get('name')!r} is too large")

        with Image.open(BytesIO(response.content)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"Card image for {card.get('name')!r} is too large")
            image = source.convert("RGB")
            image.thumbnail(CARD_SIZE, Image.Resampling.LANCZOS)
            images.append(image)

    width = PADDING * 2 + CARD_SIZE[0] * len(images) + GAP * (len(images) - 1)
    height = PADDING * 2 + CARD_SIZE[1]
    canvas = Image.new("RGB", (width, height), BACKGROUND)

    for index, image in enumerate(images):
        x = PADDING + index * (CARD_SIZE[0] + GAP) + (CARD_SIZE[0] - image.width) // 2
        y = PADDING + (CARD_SIZE[1] - image.height) // 2
        canvas.paste(image, (x, y))

    output = BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    output.seek(0)
    return output


def create_inventory_image(
    cards: Sequence[Mapping[str, Any]], page: int, total_pages: int
) -> BytesIO:
    if not cards:
        raise ValueError("An inventory page requires at least one card")
    if len(cards) > 20:
        raise ValueError("An inventory page cannot contain more than 20 cards")

    images: list[Image.Image] = []
    for card in cards:
        image_url = card.get("image_url")
        if not image_url:
            raise ValueError(f"Card {card.get('name')!r} has no image URL")

        response = requests.get(image_url, timeout=15)
        response.raise_for_status()
        if len(response.content) > MAX_IMAGE_BYTES:
            raise ValueError(f"Card image for {card.get('name')!r} is too large")

        with Image.open(BytesIO(response.content)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"Card image for {card.get('name')!r} is too large")
            thumbnail = source.convert("RGB")
            thumbnail.thumbnail(INVENTORY_THUMBNAIL, Image.Resampling.LANCZOS)
            images.append(thumbnail)

    header_height = 44
    row_count = len(cards)
    canvas = Image.new(
        "RGB",
        (INVENTORY_WIDTH, header_height + row_count * INVENTORY_ROW_HEIGHT),
        BACKGROUND,
    )
    draw = ImageDraw.Draw(canvas)
    draw.text((16, 14), f"Pokédex · Page {page}/{total_pages}", fill=(255, 255, 255))

    for index, (card, thumbnail) in enumerate(zip(cards, images, strict=True)):
        y = header_height + index * INVENTORY_ROW_HEIGHT
        if index % 2 == 0:
            draw.rectangle(
                (0, y, INVENTORY_WIDTH, y + INVENTORY_ROW_HEIGHT),
                fill=(39, 39, 44),
            )
        image_x = 12 + (INVENTORY_THUMBNAIL[0] - thumbnail.width) // 2
        image_y = y + (INVENTORY_ROW_HEIGHT - thumbnail.height) // 2
        canvas.paste(thumbnail, (image_x, image_y))

        details = (
            f"{card['name']}  ·  {card['set_name']}  ·  "
            f"Print #{card['print_number']}  ·  {card['card_code']}"
        )
        draw.text(
            (68, y + (INVENTORY_ROW_HEIGHT - 11) // 2),
            details,
            fill=(245, 245, 245),
        )

    output = BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    output.seek(0)
    return output
