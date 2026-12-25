"""Order past incidents by keywords, and combine several orders into one.

Pure functions. A ranking is a list of keys, best first.
"""

import math
import re
from collections import Counter
from collections.abc import Hashable, Mapping, Sequence

_WORD = re.compile(r"[a-z0-9]+")
# Usual values from the literature. Our collection is too small to tune them.
_SATURATION, _LENGTH_WEIGHT = 1.5, 0.75
_FUSION_OFFSET = 60


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def bm25[K: Hashable](query: str, documents: Mapping[K, str]) -> dict[K, float]:
    """Score every document that shares a word with the query.

    Rare words count more, repetitions count less and less, and long documents get no
    advantage from containing more words.
    """
    counts = {key: Counter(words(text)) for key, text in documents.items()}
    if not counts:
        return {}
    average = sum(sum(count.values()) for count in counts.values()) / len(counts) or 1.0
    scores: dict[K, float] = {}
    for word in dict.fromkeys(words(query)):
        containing = [key for key, count in counts.items() if word in count]
        rarity = math.log(1 + (len(counts) - len(containing) + 0.5) / (len(containing) + 0.5))
        for key in containing:
            times = counts[key][word]
            length = sum(counts[key].values()) / average
            damping = _SATURATION * (1 - _LENGTH_WEIGHT + _LENGTH_WEIGHT * length)
            gain = rarity * times * (_SATURATION + 1) / (times + damping)
            scores[key] = scores.get(key, 0.0) + gain
    return scores


def ranked[K: Hashable](scores: Mapping[K, float]) -> list[K]:
    return sorted(scores, key=lambda key: -scores[key])  # stable: equal scores keep their order


def fuse[K: Hashable](*rankings: Sequence[K]) -> list[K]:
    """Reciprocal rank fusion.

    Scores of different methods have different scales, so only the positions are used.
    """
    scores: dict[K, float] = {}
    for ranking in rankings:
        for position, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1 / (_FUSION_OFFSET + position)
    return ranked(scores)


def similarity(first: Mapping[str, float], second: Mapping[str, float]) -> float:
    """Cosine of two sparse vectors: 1 for the same direction, 0 for nothing in common."""
    product = sum(value * second.get(name, 0.0) for name, value in first.items())
    lengths = math.hypot(*first.values()) * math.hypot(*second.values())
    return product / lengths if lengths else 0.0
