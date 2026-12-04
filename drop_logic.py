import random
import re
from collections.abc import Mapping, Sequence
from typing import Any


RARITY_WEIGHTS = {
    "common": 60,
    "uncommon": 22,
    "rare": 10,
    "special": 5,
    "full_art_special": 2,
    "rainbow": 0.6,
    "full_art_rare": 0.3,
    "gold": 0.1,
}


def drop_rarity(card: Mapping[str, Any]) -> str:
    rarity = str(card.get("rarity") or "").casefold().replace("_", " ")
    name = str(card.get("name") or "").casefold()

    if "gold" in rarity or "hyper rare" in rarity:
        return "gold"
    if "illustration rare" in rarity or "rare secret" in rarity:
        return "full_art_rare"
    if "rainbow" in rarity:
        return "rainbow"
    if "full art" in rarity:
        if re.search(r"\b(?:ex|gx|lv\.?x|vmax|vstar|v)\b", rarity + " " + name):
            return "full_art_special"
        return "full_art_rare"
    if rarity in {"ultra rare", "rare ultra", "shiny ultra rare", "rare shiny gx"}:
        if re.search(r"\b(?:ex|gx|lv\.?x|vmax|vstar|v)\b", rarity + " " + name):
            return "full_art_special"
        return "full_art_rare"
    if (
        rarity == "double rare"
        or re.search(r"\b(?:ex|gx|lv\.?x|vmax|vstar|v)\b", rarity)
        or re.search(r"(?:-|\s)(?:ex|gx|lv\.?x|vmax|vstar|v)\b", name)
    ):
        return "special"
    if rarity == "common":
        return "common"
    if rarity == "uncommon":
        return "uncommon"
    return "rare"


def choose_rated_card(
    cards: Sequence[Mapping[str, Any]], roll: float
) -> Mapping[str, Any] | None:
    if not 0 <= roll < 1:
        raise ValueError("roll must be between 0 and 1")

    rated_cards = [card for card in cards if card.get("pull_rate") is not None]
    for card in rated_cards:
        rate = card["pull_rate"]
        if not isinstance(rate, int) or rate < 1:
            raise ValueError(f"Invalid pull rate for card {card.get('name')!r}")
    total_probability = sum(1 / card["pull_rate"] for card in rated_cards)
    if total_probability > 1:
        raise ValueError("The sum of per-card pull probabilities cannot exceed 100%")

    cumulative_probability = 0.0
    for card in rated_cards:
        cumulative_probability += 1 / card["pull_rate"]
        if roll < cumulative_probability:
            return card
    return None


def draw_drop(
    cards: Sequence[Mapping[str, Any]], rng: random.Random | None = None
) -> list[Mapping[str, Any]]:
    if not cards:
        raise ValueError("A drop set must contain at least one card")

    rated_cards = [card for card in cards if card.get("pull_rate") is not None]
    filler_cards = [card for card in cards if card.get("pull_rate") is None]

    generator = rng or random.SystemRandom()
    hit = choose_rated_card(rated_cards, generator.random())
    if hit:
        available = filler_cards or [card for card in cards if card is not hit]
        if len(available) >= 2:
            drop = generator.sample(available, 2)
        elif available:
            drop = generator.choices(available, k=2)
        else:
            drop = [hit, hit]
        drop.append(hit)
    elif len(filler_cards) >= 3:
        drop = generator.sample(filler_cards, 3)
    elif filler_cards:
        drop = generator.choices(filler_cards, k=3)
    else:
        drop = generator.choices(cards, k=3)

    generator.shuffle(drop)
    return drop


def draw_mixed_drop(
    sets: Sequence[Mapping[str, Any]], rng: random.Random | None = None
) -> list[Mapping[str, Any]]:
    if not sets or any(not card_set["cards"] for card_set in sets):
        raise ValueError("A mixed drop needs non-empty sets")

    generator = rng or random.SystemRandom()
    pools: dict[str, list[tuple[int, Mapping[str, Any]]]] = {
        rarity: [] for rarity in RARITY_WEIGHTS
    }
    for set_index, card_set in enumerate(sets):
        for card in card_set["cards"]:
            pools[drop_rarity(card)].append((set_index, card))

    drop: list[Mapping[str, Any]] = []
    selected: list[tuple[int, Mapping[str, Any]]] = []
    used_sets: set[int] = set()
    while len(drop) < 3:
        available = {
            rarity: [(index, card) for index, card in cards if (index, card) not in selected]
            for rarity, cards in pools.items()
        }
        unused_sets = {
            rarity: [(index, card) for index, card in cards if index not in used_sets]
            for rarity, cards in available.items()
        }
        if any(unused_sets.values()):
            available = unused_sets
        elif not any(available.values()):
            available = pools
        rarities = [rarity for rarity, cards in available.items() if cards]
        rarity = generator.choices(
            rarities, weights=[RARITY_WEIGHTS[name] for name in rarities], k=1
        )[0]
        set_index, card = generator.choice(available[rarity])
        used_sets.add(set_index)
        selected.append((set_index, card))
        drop.append(card)

    generator.shuffle(drop)
    return drop
