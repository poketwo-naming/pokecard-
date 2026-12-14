import random
import re
from collections.abc import Mapping, Sequence
from typing import Any


RARITY_WEIGHTS = {
    "common": 60,
    "uncommon": 22,
    "energy": 5,
    "rare": 10,
    "special": 1.5,
    "full_art_special": 0.8,
    "rainbow": 0.4,
    "full_art_rare": 0.2,
    "gold": 0.08,
    "shiny": 0.02,
}
GOOD_DROP_RARITIES = {
    "rare",
    "special",
    "full_art_special",
    "rainbow",
    "full_art_rare",
    "gold",
    "shiny",
}

RELEASE_PD_AT_FIVE_STARS = {
    "energy": 5,
    "common": 10,
    "uncommon": 20,
    "rare": 35,
    "special": 50,
    "full_art_special": 75,
    "rainbow": 100,
    "full_art_rare": 115,
    "gold": 135,
    "shiny": 150,
}
MAX_RELEASE_PD = 150

# Approximate release year per set-ID era, used when a set has no release_date.
ERA_YEARS = (
    ("base", 1999), ("gym", 2000), ("neo", 2000), ("ecard", 2002), ("ex", 2004),
    ("dp", 2008), ("pl", 2009), ("hgss", 2010), ("bw", 2012), ("xy", 2015),
    ("sm", 2018), ("swsh", 2021), ("sv", 2024), ("me", 2026),
)
AGE_DECAY_PER_YEAR = 0.85
MIN_AGE_WEIGHT = 0.002
SHINY_WEIGHT = 0.02
CURRENT_YEAR = 2026


def set_age_weight(card_set: Mapping[str, Any]) -> float:
    """Older sets are exponentially rarer to drop."""
    year = None
    release = str(card_set.get("release_date") or "")
    if re.match(r"\d{4}", release):
        year = int(release[:4])
    else:
        slug = str(card_set.get("slug") or "").casefold()
        for prefix, era_year in sorted(ERA_YEARS, key=lambda e: -len(e[0])):
            if slug.startswith(prefix):
                year = era_year
                break
    if year is None:
        return 1.0
    age = max(0, CURRENT_YEAR - year)
    return max(MIN_AGE_WEIGHT, AGE_DECAY_PER_YEAR**age)


def is_shiny(card: Mapping[str, Any]) -> bool:
    text = f"{card.get('rarity') or ''} {card.get('name') or ''}".casefold()
    return bool(re.search(r"shiny|shining|radiant|amazing", text))


POKEVALUES_RARITIES = (
    "common",
    "uncommon",
    "promo",
    "rare",
    "holo_rare",
    "double_rare",
    "classic_collection",
    "ultra_rare",
    "secret_rare",
    "illustration_rare",
    "shiny_holo_rare",
    "special_illustration_rare",
    "shiny_rare",
    "hyper_rare",
    "ace_spec_rare",
    "rainbow_rare",
    "prism_rare",
    "radiant_rare",
    "pikachu_rare",
)


def pokevalues_rarity(card: Mapping[str, Any]) -> str:
    """Classify a card using PokeValues' 19-card rarity chart."""
    rarity = str(card.get("rarity") or "").casefold().replace("_", " ").strip()
    name = str(card.get("name") or "").casefold()
    number = str(card.get("number") or "")

    if "pikachu rare" in rarity or "pikachu rare" in name:
        return "pikachu_rare"
    if "radiant" in rarity or "radiant" in name:
        return "radiant_rare"
    if "prism" in rarity or "prism" in name:
        return "prism_rare"
    if "ace spec" in rarity or "rare ace" in rarity:
        return "ace_spec_rare"
    if "classic collection" in rarity:
        return "classic_collection"
    if "special illustration" in rarity or "special illustration" in name:
        return "special_illustration_rare"
    if "illustration rare" in rarity:
        return "illustration_rare"
    if "shiny holo" in rarity or "rare shining" in rarity:
        return "shiny_holo_rare"
    if "shiny rare" in rarity or "rare shiny" in rarity:
        return "shiny_rare"
    if "hyper rare" in rarity or "mega hyper" in rarity:
        return "hyper_rare"
    if "rainbow" in rarity:
        return "rainbow_rare"
    if "secret" in rarity or "rare secret" in rarity:
        return "secret_rare"
    if "promo" in rarity:
        return "promo"
    if "ultra rare" in rarity or rarity in {
        "rare ultra", "shiny ultra rare", "rare shiny gx",
    } or re.search(r"rare holo (?:gx|v|vmax|vstar)", rarity):
        return "ultra_rare"
    if rarity == "double rare" or "holo ex" in rarity:
        return "double_rare"
    if "holo" in rarity:
        return "holo_rare"
    if rarity == "common":
        return "common"
    if rarity == "uncommon":
        return "uncommon"
    if rarity == "rare" or rarity.endswith(" rare"):
        return "rare"

    match = re.search(r"(\d+)\s*/\s*(\d+)", number)
    if match and int(match.group(1)) > int(match.group(2)):
        if is_shiny(card):
            return "shiny_rare"
        if re.search(r"\b(?:ex|gx|v|max|vmax|vstar)\b", name + " " + rarity):
            return "secret_rare"
        return "secret_rare"
    return "rare"


def drop_rarity(card: Mapping[str, Any]) -> str:
    rarity = str(card.get("rarity") or "").casefold().replace("_", " ")
    name = str(card.get("name") or "").casefold()
    set_name = str(card.get("set_name") or "").casefold()
    image_url = str(card.get("image_url") or "").casefold()
    identifier = (
        f"{card.get('id') or ''} {card.get('number') or ''}"
    ).casefold()
    
    # Energy cards are more common
    if "energy" in name and re.search(r"\b(?:basic\s+)?(?:normal|fire|water|grass|electric|ice|fighting|poison|ground|flying|psychic|bug|rock|ghost|dragon|dark|steel|fairy)\s+energy\b", name):
        return "energy"
    
    is_gallery = bool(
        re.search(r"\b(?:tg|gg)\d+\b", identifier)
        or "trainer gallery" in rarity
        or "galarian gallery" in set_name
        or "trainer gallery" in set_name
    )
    is_alternate_full_art = bool(
        re.search(
            r"(?:alternate[-_ /]?art|alt[-_ /]?art|character[-_ /]?rare|"
            r"special[-_ /]?illustration)",
            f"{rarity} {image_url}",
        )
    )

    if is_shiny(card):
        return "shiny"

    if "gold" in rarity or "hyper rare" in rarity:
        return "gold"
    if "illustration rare" in rarity or "rare secret" in rarity:
        return "full_art_rare"
    
    # Alt Art should be checked before rainbow to avoid misclassification
    if is_alternate_full_art:
        if re.search(r"\b(?:ex|gx|lv\.?x|vmax|vstar|v)\b", rarity + " " + name):
            return "full_art_special"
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
    if is_gallery:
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


def release_pokedollars(card: Mapping[str, Any], freshness_stars: int) -> int:
    if not 0 <= freshness_stars <= 5:
        raise ValueError("Freshness stars must be between 0 and 5")
    base_reward = RELEASE_PD_AT_FIVE_STARS[drop_rarity(card)]
    return min(MAX_RELEASE_PD, round(base_reward * freshness_stars / 5))


def choose_rated_card(
    cards: Sequence[Mapping[str, Any]], roll: float,
    wishlist_counts: Mapping[str, int] | None = None,
    good_card_weight_scale: float = 1.0,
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
        weight_scale = (
            max(0.0, good_card_weight_scale)
            if drop_rarity(card) in GOOD_DROP_RARITIES
            else 1.0
        )
        cumulative_probability += weight_scale * (SHINY_WEIGHT if is_shiny(card) else 1) / card["pull_rate"] / (
            1 + (wishlist_counts or {}).get(str(card.get("id")), 0)
        )
        if roll < cumulative_probability:
            return card
    return None


def draw_drop(
    cards: Sequence[Mapping[str, Any]], rng: random.Random | None = None,
    wishlist_counts: Mapping[str, int] | None = None,
    guarantee_good_card: bool = False,
    good_card_weight_scale: float = 1.0,
) -> list[Mapping[str, Any]]:
    if not cards:
        raise ValueError("A drop set must contain at least one card")

    rated_cards = [card for card in cards if card.get("pull_rate") is not None]
    filler_cards = [card for card in cards if card.get("pull_rate") is None]

    generator = rng or random.SystemRandom()
    hit = choose_rated_card(
        rated_cards,
        generator.random(),
        wishlist_counts,
        good_card_weight_scale=good_card_weight_scale,
    )
    if hit:
        available = filler_cards or [card for card in cards if card is not hit]
        if available:
            drop = weighted_cards(
                available, 2, generator, wishlist_counts,
                good_card_weight_scale,
            )
        else:
            drop = [hit, hit]
        drop.append(hit)
    elif filler_cards:
        drop = weighted_cards(
            filler_cards, 3, generator, wishlist_counts,
            good_card_weight_scale,
        )
    else:
        drop = (weighted_cards(
                    cards, 3, generator, wishlist_counts,
                    good_card_weight_scale,
                )
                if wishlist_counts else generator.choices(cards, k=3))

    if guarantee_good_card:
        drop = ensure_good_card(drop, cards, generator, wishlist_counts)
    generator.shuffle(drop)
    return drop


def weighted_cards(
    cards: Sequence[Mapping[str, Any]], count: int, generator: random.Random,
    wishlist_counts: Mapping[str, int] | None,
    good_card_weight_scale: float = 1.0,
) -> list[Mapping[str, Any]]:
    if (
        good_card_weight_scale == 1.0
        and not wishlist_counts
        and not any(is_shiny(card) for card in cards)
    ):
        if len(cards) >= count:
            return generator.sample(cards, count)
        return generator.choices(cards, k=count)
    available = list(cards)
    selected = []
    for _ in range(count):
        if not available:
            available = list(cards)
        weights = []
        for card in available:
            weight = (SHINY_WEIGHT if is_shiny(card) else 1)
            if drop_rarity(card) in GOOD_DROP_RARITIES:
                weight *= max(0.0, good_card_weight_scale)
            weight /= 1 + (wishlist_counts or {}).get(str(card.get("id")), 0)
            weights.append(weight)
        index = generator.choices(range(len(available)), weights=weights, k=1)[0]
        selected.append(available.pop(index))
    return selected


def draw_mixed_drop(
    sets: Sequence[Mapping[str, Any]], rng: random.Random | None = None,
    wishlist_counts: Mapping[str, int] | None = None,
    guarantee_good_card: bool = False,
    good_card_weight_scale: float = 1.0,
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

    set_weights = [set_age_weight(card_set) for card_set in sets]

    def candidate_weight(set_index: int, card: Mapping[str, Any]) -> float:
        return set_weights[set_index] / (
            1 + (wishlist_counts or {}).get(str(card.get("id")), 0)
        )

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
        rarity_weights = []
        for name in rarities:
            candidates = available[name]
            mean_weight = sum(
                candidate_weight(index, card) for index, card in candidates
            ) / len(candidates)
            rarity_weight = RARITY_WEIGHTS[name] * mean_weight
            if name in GOOD_DROP_RARITIES:
                rarity_weight *= max(0.0, good_card_weight_scale)
            rarity_weights.append(rarity_weight)
        rarity = generator.choices(
            rarities, weights=rarity_weights, k=1
        )[0]
        candidates = available[rarity]
        weights = [candidate_weight(index, card) for index, card in candidates]
        set_index, card = generator.choices(candidates, weights=weights, k=1)[0]
        used_sets.add(set_index)
        selected.append((set_index, card))
        drop.append(card)

    if guarantee_good_card:
        all_cards = [card for card_set in sets for card in card_set["cards"]]
        drop = ensure_good_card(drop, all_cards, generator, wishlist_counts)
    generator.shuffle(drop)
    return drop


def ensure_good_card(
    drop: Sequence[Mapping[str, Any]],
    available_cards: Sequence[Mapping[str, Any]],
    generator: random.Random,
    wishlist_counts: Mapping[str, int] | None = None,
) -> list[Mapping[str, Any]]:
    guaranteed_drop = list(drop)
    if any(drop_rarity(card) in GOOD_DROP_RARITIES for card in guaranteed_drop):
        return guaranteed_drop

    good_cards = [
        card for card in available_cards
        if drop_rarity(card) in GOOD_DROP_RARITIES
    ]
    if not good_cards:
        raise ValueError("A guaranteed good drop requires at least one rare-or-better card")

    selected_ids = {
        str(card["id"]) for card in guaranteed_drop if card.get("id") is not None
    }
    unique_candidates = [
        card for card in good_cards
        if card.get("id") is None or str(card["id"]) not in selected_ids
    ]
    candidates = unique_candidates or good_cards
    weights = [
        RARITY_WEIGHTS[drop_rarity(card)]
        / (1 + (wishlist_counts or {}).get(str(card.get("id")), 0))
        for card in candidates
    ]
    replacement = generator.choices(candidates, weights=weights, k=1)[0]
    guaranteed_drop[generator.randrange(len(guaranteed_drop))] = replacement
    return guaranteed_drop
