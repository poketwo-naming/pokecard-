from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any

import requests
from PIL import Image


CARD_SIZE = (260, 360)
GAP = 20
PADDING = 16
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
BACKGROUND = (31, 31, 35)
FALLBACK_IMAGE_COLOR = (100, 100, 100)


def _create_placeholder_image() -> Image.Image:
    """Create a placeholder image for missing card artwork."""
    image = Image.new("RGB", CARD_SIZE, FALLBACK_IMAGE_COLOR)
    return image


def _fetch_card_image(image_url: str) -> Image.Image:
    """Fetch and validate a card image, with fallback for missing images.
    
    Args:
        image_url: URL to the card image
        
    Returns:
        PIL Image object (placeholder if image is unavailable)
        
    Raises:
        ValueError: If the image is corrupted or too large
    """
    try:
        response = requests.get(image_url, timeout=15)
        
        # If image is not found, return a placeholder
        if response.status_code == 404:
            return _create_placeholder_image()
        
        response.raise_for_status()
        
        if len(response.content) > MAX_IMAGE_BYTES:
            raise ValueError(f"Card image is too large ({len(response.content)} bytes)")

        with Image.open(BytesIO(response.content)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"Card image has too many pixels ({source.width}x{source.height})")
            image = source.convert("RGB")
            image.thumbnail(CARD_SIZE, Image.Resampling.LANCZOS)
            return image
    except requests.RequestException as e:
        # Network errors or other request issues - use placeholder
        if isinstance(e, requests.HTTPError) and e.response.status_code == 404:
            return _create_placeholder_image()
        raise


def create_drop_image(cards: Sequence[Mapping[str, Any]]) -> BytesIO:
    if len(cards) != 3:
        raise ValueError("A drop image requires exactly three cards")

    images: list[Image.Image] = []
    for card in cards:
        image_url = card.get("image_url")
        
        # Use placeholder if no image URL is available
        if not image_url:
            image = _create_placeholder_image()
        else:
            image = _fetch_card_image(image_url)
        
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
