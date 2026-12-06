import json
import math
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup


RATE_SOURCE_URL = "https://barnocollects.com/pull-rate-calculator"
CARD_API_URL = "https://api.pokemontcg.io/v2"
OUTPUT_PATH = Path(__file__).with_name("drop_cards.json")
CACHE_DIR = Path(__file__).with_name(".pokemon-card-api-cache")
PAGE_SIZE = 250
MAX_REQUEST_ATTEMPTS = 8
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
RARITY_NAMES = {
    "Double Rare (ex)": "Double Rare",
    "Illustration Rare (IR)": "Illustration Rare",
    "Ultra Rare (Full Art)": "Ultra Rare",
    "Special Illustration Rare (SIR)": "Special Illustration Rare",
    "Mega Hyper Rare (Gold)": "Mega Hyper Rare",
    "Mega Attack Rare": "Mega Attack Rare",
}
API_SET_IDS = {
    "perfect-order": "me3",
    "chaos-rising": "me4",
    "ascended": "me2pt5",
    "pitch-black": "me5",
    "phantasmal": "me2",
    "mega-base": "me1",
}


def _matching_bracket(text: str, start: int, opening: str, closing: str) -> int:
    depth = 0
    quote: str | None = None
    escaped = False
    line_comment = False
    block_comment = False
    index = start

    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""

        if line_comment:
            if char == "\n":
                line_comment = False
        elif block_comment:
            if char == "*" and next_char == "/":
                block_comment = False
                index += 1
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char == "/" and next_char == "/":
            line_comment = True
            index += 1
        elif char == "/" and next_char == "*":
            block_comment = True
            index += 1
        elif char in "\"'`":
            quote = char
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
        index += 1

    raise ValueError(f"Unclosed {opening!r} in pull-rate page")


def _javascript_strings(text: str) -> list[str]:
    strings = re.findall(r'"((?:\\.|[^"\\])*)"', text)
    return [json.loads(f'"{value}"') for value in strings]


def _parse_tier(tier_block: str) -> dict[str, Any]:
    name = re.search(r'name:\s*"([^"]+)"', tier_block)
    tier_rate = re.search(r'rate:\s*(\d+)', tier_block)
    cards_open = tier_block.find("[", tier_block.find("cards:"))
    if not name or not tier_rate or cards_open < 0:
        raise ValueError("Could not parse a pull-rate tier")

    cards_close = _matching_bracket(tier_block, cards_open, "[", "]")
    cards_text = tier_block[cards_open + 1 : cards_close]
    mapping = re.search(
        r"\.map\(function\(n\)\s*\{\s*return\s*\{\s*name:n,\s*rate:(\d+)\s*\};",
        tier_block[cards_close + 1 :],
    )
    if mapping:
        card_rate = int(mapping.group(1))
        cards = [
            {"name": card_name, "pull_rate": card_rate}
            for card_name in _javascript_strings(cards_text)
        ]
    else:
        cards = [
            {"name": card_name, "pull_rate": int(card_rate)}
            for card_name, card_rate in re.findall(
                r'\{\s*name:\s*"([^"]+)"\s*,\s*rate:\s*(\d+)\s*\}',
                cards_text,
            )
        ]
    if not cards:
        raise ValueError(f"No cards found in pull-rate tier {name.group(1)!r}")

    return {
        "name": name.group(1),
        "pull_rate": int(tier_rate.group(1)),
        "cards": cards,
    }


def extract_rate_sets(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    script = next(
        (
            element.string or element.get_text()
            for element in soup.find_all("script")
            if "var SETS =" in (element.string or element.get_text())
        ),
        None,
    )
    if script is None:
        raise ValueError("The calculator page did not contain its rate data")

    sets_start = script.index("{", script.index("var SETS ="))
    sets_end = _matching_bracket(script, sets_start, "{", "}")
    sets_text = script[sets_start + 1 : sets_end]
    sets: list[dict[str, Any]] = []
    set_pattern = re.compile(r'"([^"]+)"\s*:\s*\{')
    cursor = 0

    while match := set_pattern.search(sets_text, cursor):
        set_start = match.end() - 1
        set_end = _matching_bracket(sets_text, set_start, "{", "}")
        set_block = sets_text[set_start : set_end + 1]
        label = re.search(r'label:\s*"([^"]+)"', set_block)
        tiers_open = set_block.find("[", set_block.find("tiers:"))
        if not label or tiers_open < 0:
            raise ValueError(f"Could not parse set {match.group(1)!r}")
        tiers_end = _matching_bracket(set_block, tiers_open, "[", "]")
        tiers_text = set_block[tiers_open + 1 : tiers_end]

        tiers: list[dict[str, Any]] = []
        tier_cursor = 0
        while tier_match := re.search(r'\{\s*name:\s*"([^"]+)"', tiers_text[tier_cursor:]):
            tier_start = tier_cursor + tier_match.start()
            tier_end = _matching_bracket(tiers_text, tier_start, "{", "}")
            tiers.append(_parse_tier(tiers_text[tier_start : tier_end + 1]))
            tier_cursor = tier_end + 1

        sets.append(
            {
                "slug": match.group(1),
                "name": label.group(1),
                "tiers": tiers,
            }
        )
        cursor = set_end + 1

    if not sets:
        raise ValueError("No sets found in calculator rate data")
    return sets


def _request_json(
    session: requests.Session, url: str, params: dict[str, Any]
) -> dict[str, Any]:
    for attempt in range(MAX_REQUEST_ATTEMPTS):
        try:
            response = session.get(url, params=params, timeout=30)
        except requests.RequestException:
            if attempt == MAX_REQUEST_ATTEMPTS - 1:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUSES:
                response.raise_for_status()
                return response.json()
            if attempt == MAX_REQUEST_ATTEMPTS - 1:
                response.raise_for_status()
        time.sleep(min(2**attempt, 15))

    raise RuntimeError("Request retries exhausted")


def _all_api_cards(
    session: requests.Session, cache_dir: Path = CACHE_DIR
) -> list[dict[str, Any]]:
    cache_dir.mkdir(parents=True, exist_ok=True)

    def cached_page(page: int) -> dict[str, Any] | None:
        cache_path = cache_dir / f"page-{page}.json"
        if not cache_path.exists():
            return None
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("data"), list) else None

    def save_page(page: int, data: dict[str, Any]) -> None:
        cache_path = cache_dir / f"page-{page}.json"
        temporary_path = cache_path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        temporary_path.replace(cache_path)

    def request_page(page: int) -> dict[str, Any]:
        data = _request_json(
            session,
            f"{CARD_API_URL}/cards",
            {
                "q": "id:*",
                "pageSize": PAGE_SIZE,
                "page": page,
                "select": "id,name,number,rarity,images,set",
            },
        )
        save_page(page, data)
        return data

    first_page = cached_page(1) or request_page(1)
    cards = list(first_page.get("data", []))
    total_count = first_page.get("totalCount", len(cards))
    total_pages = math.ceil(total_count / PAGE_SIZE)
    print(f"Downloading {total_count:,} cards in {total_pages} pages...")
    if len(cards) != min(PAGE_SIZE, total_count):
        raise ValueError("The cached first card page has an unexpected number of records")

    for page in range(2, total_pages + 1):
        response = cached_page(page) or request_page(page)
        expected_page_size = min(PAGE_SIZE, total_count - (page - 1) * PAGE_SIZE)
        if len(response.get("data", [])) != expected_page_size:
            raise ValueError(f"Card API page {page} has an unexpected number of records")
        cards.extend(response.get("data", []))
        if page % 10 == 0 or page == total_pages:
            print(f"Downloaded card page {page}/{total_pages}")

    if not cards:
        raise ValueError("The card API returned no cards")
    if len(cards) != total_count:
        raise ValueError(
            f"The card API reported {total_count} cards but returned {len(cards)}"
        )
    if len({card.get("id") for card in cards}) != len(cards):
        raise ValueError("The card API returned duplicate card IDs")
    return cards


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _source_name(name: str) -> tuple[str, str | None]:
    match = re.search(r"\((?:#\s*)?(\d+)(?:/\d+)?\)\s*$", name)
    if not match:
        return name, None
    return name[: match.start()].strip(), str(int(match.group(1)))


def _match_card(
    source_card: dict[str, Any], tier_name: str, api_cards: list[dict[str, Any]]
) -> dict[str, Any]:
    clean_name, card_number = _source_name(source_card["name"])
    candidates = [
        card
        for card in api_cards
        if _normalize(card.get("name", "")) == _normalize(clean_name)
    ]
    if card_number is not None:
        candidates = [
            card
            for card in candidates
            if str(int(card.get("number", "0").split("/")[0])) == card_number
        ]
    else:
        expected_rarity = RARITY_NAMES.get(tier_name, tier_name)
        rarity_matches = [
            card
            for card in candidates
            if _normalize(card.get("rarity", "")) == _normalize(expected_rarity)
        ]
        candidates = rarity_matches
    if len(candidates) != 1:
        raise ValueError(
            f"Could not uniquely match {source_card['name']!r} "
            f"({tier_name}) in the card API; found {len(candidates)} matches"
        )

    return candidates[0]


def build_drop_data(
    rate_sets: list[dict[str, Any]], api_cards: list[dict[str, Any]]
) -> dict[str, Any]:
    api_cards_by_set: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for api_card in api_cards:
        api_set = api_card.get("set")
        if api_set and api_set.get("id"):
            api_cards_by_set[api_set["id"]].append(api_card)

    rate_by_card_id: dict[str, int] = {}
    unmatched_rates: list[dict[str, str | int]] = []
    for source_set in rate_sets:
        set_id = API_SET_IDS.get(source_set["slug"])
        if set_id is None:
            raise ValueError(
                f"No Pokémon TCG API set ID configured for {source_set['name']!r}"
            )
        set_cards = api_cards_by_set.get(set_id, [])
        if not set_cards:
            raise ValueError(
                f"No cards found for {source_set['name']!r} (API set {set_id})"
            )
        set_rates_by_id: dict[str, int] = {}

        for tier in source_set["tiers"]:
            for source_card in tier["cards"]:
                try:
                    api_card = _match_card(source_card, tier["name"], set_cards)
                except ValueError as error:
                    unmatched_rates.append(
                        {
                            "set": source_set["name"],
                            "card": source_card["name"],
                            "rarity": tier["name"],
                            "pull_rate": source_card["pull_rate"],
                            "reason": str(error),
                        }
                    )
                    continue
                card_id = api_card.get("id")
                if not card_id:
                    raise ValueError(f"Missing card ID for {source_card['name']!r}")
                if card_id in rate_by_card_id:
                    raise ValueError(f"Duplicate pull-rate mapping for card {card_id!r}")
                rate_by_card_id[card_id] = source_card["pull_rate"]
                set_rates_by_id[card_id] = source_card["pull_rate"]

        total_probability = sum(1 / rate for rate in set_rates_by_id.values())
        if total_probability > 1:
            raise ValueError(
                f"Per-card rates for {source_set['name']} total "
                f"{total_probability:.1%}, which cannot be represented as one pull"
            )

    sets_by_id: dict[str, dict[str, Any]] = {}
    for api_card in api_cards:
        api_set = api_card.get("set")
        if not api_set or not api_set.get("id") or not api_set.get("name"):
            continue
        card_id = api_card.get("id")
        name = api_card.get("name")
        image_url = api_card.get("images", {}).get("large")
        if not card_id or not name or not image_url:
            continue

        set_id = api_set["id"]
        card_set = sets_by_id.setdefault(
            set_id,
            {
                "slug": set_id,
                "name": api_set["name"],
                "release_date": api_set.get("releaseDate"),
                "cards": [],
            },
        )
        card_set["cards"].append(
            {
                "id": card_id,
                "name": name,
                "set_name": card_set["name"],
                "number": api_card.get("number"),
                "rarity": api_card.get("rarity"),
                "image_url": image_url,
                "pull_rate": rate_by_card_id.get(card_id),
            }
        )

    result_sets = sorted(
        sets_by_id.values(), key=lambda card_set: card_set["name"].casefold()
    )
    if not result_sets:
        raise ValueError("No complete card records with artwork were found")

    return {
        "source": {
            "pull_rates": RATE_SOURCE_URL,
            "card_data": "https://pokemontcg.io/",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "card_count": sum(len(card_set["cards"]) for card_set in result_sets),
            "sets_with_card_rates": len(rate_sets),
        },
        "sets": result_sets,
        "unmatched_rates": unmatched_rates,
    }


def main() -> None:
    session = requests.Session()
    session.headers["User-Agent"] = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    response = session.get(RATE_SOURCE_URL, timeout=30)
    response.raise_for_status()
    rates = extract_rate_sets(response.text)
    api_cards = _all_api_cards(session)
    data = build_drop_data(rates, api_cards)
    OUTPUT_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    for cache_file in CACHE_DIR.glob("page-*"):
        if cache_file.is_file():
            cache_file.unlink()
    CACHE_DIR.rmdir()
    print(f"Saved {sum(len(item['cards']) for item in data['sets'])} cards to {OUTPUT_PATH}")
    if data["unmatched_rates"]:
        print(
            f"Warning: {len(data['unmatched_rates'])} pull-rate entries did not match "
            "card metadata and were omitted; see unmatched_rates in drop_cards.json.",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
