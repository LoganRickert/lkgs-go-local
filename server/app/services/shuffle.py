"""Deck order that spaces repeated items instead of drawing each slot at random."""

import math
import random
from collections import defaultdict
from typing import TypeVar

T = TypeVar("T")


def spotify_order(items: list[T], keys: list[str], rng: random.Random | None = None) -> list[T]:
    """Permute a deck the way Spotify spaces one artist through a playlist.

    Items that share a key are placed at even gaps, with a random offset, so
    that key does not play twice in a row when the list is long enough. A list
    with no repeated key is split into consecutive parts first, and those parts
    are spaced the same way. Every item is used once.
    """

    if len(items) != len(keys):
        raise ValueError("shuffle keys must match the deck")
    if len(items) < 2:
        return list(items)
    rng = rng or random.Random()
    grouped: dict[str, list[T]] = defaultdict(list)
    for item, key in zip(items, _spread_keys(keys), strict=True):
        grouped[key].append(item)
    for group in grouped.values():
        rng.shuffle(group)
    slots: list[T | None] = [None] * len(items)
    names = sorted(grouped, key=lambda name: (-len(grouped[name]), name))
    for name in names:
        group = grouped[name]
        step = len(items) / len(group)
        position = rng.random() * step
        for item in group:
            slots[_free_slot(slots, int(position))] = item
            position += step
    return [item for item in slots if item is not None]


def _spread_keys(keys: list[str]) -> list[str]:
    """Use the given keys when any key repeats. Otherwise cut the list into parts."""

    if len(keys) != len(set(keys)):
        return list(keys)
    count = min(len(keys), max(2, round(math.sqrt(len(keys)))))
    size, extra = divmod(len(keys), count)
    spread: list[str] = []
    for index in range(count):
        width = size + (1 if index < extra else 0)
        spread.extend([f"part-{index}"] * width)
    return spread


def _free_slot(slots: list[object | None], preferred: int) -> int:
    length = len(slots)
    for offset in range(length):
        index = (preferred + offset) % length
        if slots[index] is None:
            return index
    raise RuntimeError("shuffle ran out of room")
