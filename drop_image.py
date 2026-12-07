from collections.abc import Mapping, Sequence
from io import BytesIO
import re
from typing import Any

import requests
from PIL import Image


CARD_SIZE = (260, 360)
GAP = 20
PADDING = 16
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
BACKGROUND = (31, 31, 35)


def _fetch_card_image(image_url: str) -> Image.Image:
    """Fetch and validate a card image.
    
    Args:
        image_url: URL to the card image
        
    Returns:
        PIL Image object
        
    Raises:
        ValueError: If the image is corrupted or too large
    """
    try:
        response = requests.get(image_url, timeout=15)
        
        if response.status_code == 404:
            raise ValueError(f"Card image was not found: {image_url}")
        
        response.raise_for_status()
        
        if len(response.content) > MAX_IMAGE_BYTES:
            raise ValueError(f"Card image is too large ({len(response.content)} bytes)")

        with Image.open(BytesIO(response.content)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"Card image has too many pixels ({source.width}x{source.height})")
            if source.height / source.width < 1.2:
                raise ValueError(
                    f"Card image is not portrait-oriented: {image_url}"
                )
            image = source.convert("RGB")
            image.thumbnail(CARD_SIZE, Image.Resampling.LANCZOS)
            return image
    except requests.RequestException:
        raise


def _card_image_url(card: Mapping[str, Any]) -> str:
    image_url = str(card.get("image_url") or "").strip()
    pokemon_go_id = re.search(r"(?:^|[-_])pgo-(\d+)(?:[-_.]|$)", image_url)
    if pokemon_go_id and "cardcodex.com" in image_url:
        return (
            "https://images.pokemontcg.io/pgo/"
            f"{pokemon_go_id.group(1)}_hires.png"
        )
    if not image_url:
        raise ValueError(f"{card.get('name') or 'Card'} has no image URL")
    return image_url


def create_drop_image(cards: Sequence[Mapping[str, Any]]) -> BytesIO:
    if len(cards) != 3:
        raise ValueError("A drop image requires exactly three cards")

    images: list[Image.Image] = []
    for card in cards:
        image = _fetch_card_image(_card_image_url(card))
        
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
