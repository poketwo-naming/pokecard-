from collections.abc import Mapping
from io import BytesIO
import textwrap
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont


WIDTH = 760
HEIGHT = 1160
CARD_SIZE = (650, 780)
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    names = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        )
        if not bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        )
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fetch_card(image_url: str) -> Image.Image:
    response = requests.get(image_url, timeout=15)
    response.raise_for_status()
    if len(response.content) > MAX_IMAGE_BYTES:
        raise ValueError("The card image is too large to grade.")
    with Image.open(BytesIO(response.content)) as source:
        card = source.convert("RGB")
        scale = min(CARD_SIZE[0] / card.width, CARD_SIZE[1] / card.height)
        size = (
            max(1, round(card.width * scale)),
            max(1, round(card.height * scale)),
        )
        return card.resize(size, Image.Resampling.LANCZOS)


def create_graded_card_image(card: Mapping[str, Any]) -> BytesIO:
    image_url = str(card.get("image_url") or "").strip()
    if not image_url:
        raise ValueError(f"{card.get('name') or 'Card'} has no image URL.")
    artwork = _fetch_card(image_url)

    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (8, 8, 10, 255))
    draw = ImageDraw.Draw(canvas)

    for inset, color, width in (
        (12, (190, 194, 198, 255), 5),
        (24, (38, 39, 43, 255), 18),
        (43, (230, 230, 232, 255), 4),
        (52, (65, 66, 70, 255), 7),
    ):
        draw.rounded_rectangle(
            (inset, inset, WIDTH - inset, HEIGHT - inset),
            radius=25,
            outline=color,
            width=width,
        )

    label = (72, 75, WIDTH - 72, 250)
    draw.rounded_rectangle(label, radius=8, fill=(248, 248, 248, 255))
    draw.rounded_rectangle(label, radius=8, outline=(185, 22, 28, 255), width=10)
    draw.rectangle((88, 232, WIDTH - 88, 238), fill=(28, 28, 28, 255))

    heading = _font(25, bold=True)
    body = _font(22, bold=True)
    small = _font(17, bold=True)
    grade_font = _font(43, bold=True)
    draw.text((92, 91), "POKECARD GRADING", font=heading, fill=(20, 20, 20))
    draw.text((92, 130), str(card["name"]), font=body, fill=(20, 20, 20))
    draw.text((92, 169), str(card["set_name"]), font=small, fill=(40, 40, 40))
    draw.text((92, 202), f"PRINT #{card.get('print_number', 1)}", font=small, fill=(40, 40, 40))
    draw.text((WIDTH - 155, 97), "GRADE", font=small, fill=(20, 20, 20))
    draw.text((WIDTH - 145, 120), str(card["grade"]), font=grade_font, fill=(20, 20, 20))
    draw.text(
        (WIDTH - 210, 202),
        f"#{card['certification_code']}",
        font=small,
        fill=(40, 40, 40),
    )

    x = (WIDTH - artwork.width) // 2
    y = 270 + (CARD_SIZE[1] - artwork.height) // 2
    card_box = (x - 12, y - 12, x + artwork.width + 12, y + artwork.height + 12)
    draw.rounded_rectangle(card_box, radius=12, fill=(22, 22, 24, 255))
    draw.rounded_rectangle(card_box, radius=12, outline=(145, 145, 150, 255), width=3)
    canvas.paste(artwork, (x, y))

    meta_lines = [
        f"Pokemon / Name: {card['name']}",
        f"Series: {card['set_name']}",
        f"Rarity: {card.get('rarity') or 'Unknown'}",
        f"Card Code: {card['card_code']}",
    ]
    y = 1065
    metadata_font = _font(15, bold=True)
    for line in meta_lines:
        wrapped = textwrap.wrap(line, width=68) or [line]
        for part in wrapped[:1]:
            draw.text((74, y), part, font=metadata_font, fill=(235, 235, 235))
            y += 18

    output = BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    output.seek(0)
    return output
