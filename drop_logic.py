import random
from collections.abc import Mapping, Sequence
from typing import Any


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
    selected_set = generator.choice(sets)
    hit = choose_rated_card(selected_set["cards"], generator.random())
    drop = [hit] if hit is not None else []

    filler_sets = [
        [card for card in card_set["cards"] if card.get("pull_rate") is None]
        for card_set in sets
    ]
    filler_sets = [cards for cards in filler_sets if cards]
    if not filler_sets:
        filler_sets = [card_set["cards"] for card_set in sets]

    while len(drop) < 3:
        available_sets = [
            available
            for cards in filler_sets
            if (available := [card for card in cards if card not in drop])
        ]
        card = generator.choice(generator.choice(available_sets or filler_sets))
        drop.append(card)

    generator.shuffle(drop)
    return drop
