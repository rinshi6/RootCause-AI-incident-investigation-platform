"""Ranking scores, and how sure we can be about them."""

import math
from collections.abc import Sequence
from itertools import pairwise

import numpy as np


def rank_of(answer: str, ranking: Sequence[str]) -> int | None:
    """Position of the answer, starting at 1. None if the ranking does not contain it."""
    return ranking.index(answer) + 1 if answer in ranking else None


def accuracy_at(k: int, ranks: Sequence[int | None]) -> float:
    """AC@k: share of cases with the answer among the first `k`."""
    return sum(rank is not None and rank <= k for rank in ranks) / len(ranks)


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float:
    """1 for a first place, 1/2 for a second, 0 when the answer is missing."""
    return sum(1 / rank for rank in ranks if rank is not None) / len(ranks)


def ndcg_at(k: int, grades: Sequence[int], available: Sequence[int]) -> float:
    """Quality of the first `k` results, relative to the best possible order.

    A grade of 2 counts three times as much as a grade of 1, and early places count more.
    """

    def gain(order: Sequence[int]) -> float:
        return sum((2**g - 1) / math.log2(place + 1) for place, g in enumerate(order[:k], 1))

    best = gain(sorted(available, reverse=True))
    return gain(grades) / best if best else 0.0


def grouped_interval(hits: Sequence[float], groups: Sequence[str]) -> tuple[float, float]:
    """95% bootstrap interval of the average that draws whole groups.

    Repetitions of one experiment succeed or fail together. Treating them as independent
    cases would make the interval far too narrow.
    """
    by_group: dict[str, list[float]] = {}
    for hit, group in zip(hits, groups, strict=True):
        by_group.setdefault(group, []).append(hit)
    right = np.array([sum(members) for members in by_group.values()])
    size = np.array([len(members) for members in by_group.values()])
    drawn = np.random.default_rng(0).integers(len(size), size=(10_000, len(size)))
    accuracy = right[drawn].sum(axis=1) / size[drawn].sum(axis=1)
    low, high = np.quantile(accuracy, [0.025, 0.975])
    return float(low), float(high)


def paired_p_value(first: Sequence[bool], second: Sequence[bool], groups: Sequence[str]) -> float:
    """Exact permutation test: could the two methods be equally good on these same cases?

    If they were, swapping them within an experiment would change nothing. So every way to
    swap whole experiments is counted, and the result is the share that differs at least as
    much as what was observed. With one case per experiment this is McNemar's test.
    """
    differences: dict[str, int] = {}
    for a, b, group in zip(first, second, groups, strict=True):
        differences[group] = differences.get(group, 0) + int(a) - int(b)
    shares = {0: 1.0}  # of all swaps so far, by the total difference they give
    for difference in differences.values():
        swapped: dict[int, float] = {}
        for total, share in shares.items():
            for result in (total + difference, total - difference):
                swapped[result] = swapped.get(result, 0.0) + share / 2
        shares = swapped
    observed = abs(sum(differences.values()))
    return min(1.0, sum(share for total, share in shares.items() if abs(total) >= observed))


def precision_recall_f1(
    faulty: Sequence[float], normal: Sequence[float], threshold: float
) -> tuple[float, float, float]:
    """Treat a score at or above the threshold as an alarm."""
    hits = int(np.sum(np.asarray(faulty) >= threshold))
    false_alarms = int(np.sum(np.asarray(normal) >= threshold))
    precision = hits / (hits + false_alarms) if hits + false_alarms else 0.0
    recall = hits / len(faulty)
    f1 = 2 * precision * recall / (precision + recall) if hits else 0.0
    return precision, recall, f1


def best_threshold(faulty: Sequence[float], normal: Sequence[float]) -> float:
    """The threshold with the highest F1. Use it on development cases only."""
    values = sorted({*faulty, *normal})
    # Halfway between neighbours, so that no threshold sits exactly on a case.
    candidates = [(low + high) / 2 for low, high in pairwise(values)] or values
    return max(candidates, key=lambda value: precision_recall_f1(faulty, normal, value)[2])
