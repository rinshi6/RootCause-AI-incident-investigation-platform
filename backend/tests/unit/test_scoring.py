import pytest

from rootcause.evaluation.scoring import (
    accuracy_at,
    best_threshold,
    grouped_interval,
    mean_reciprocal_rank,
    paired_p_value,
    precision_recall_f1,
    rank_of,
)


def test_ranking_scores_match_hand_calculation() -> None:
    ranking = ["cart", "ad", "payment"]
    ranks = [rank_of(answer, ranking) for answer in ("cart", "ad", "payment", "email")]
    assert ranks == [1, 2, 3, None]
    assert [accuracy_at(k, ranks) for k in (1, 2, 3, 5)] == [0.25, 0.5, 0.75, 0.75]
    assert mean_reciprocal_rank(ranks) == pytest.approx((1 + 1 / 2 + 1 / 3) / 4)


def test_interval_is_wider_when_repetitions_agree() -> None:
    hits = [True] * 5 + [False] * 5 + [True] * 10
    low, high = grouped_interval(hits, [str(i // 5) for i in range(20)])
    alone_low, alone_high = grouped_interval(hits, [str(i) for i in range(20)])
    assert low < alone_low < 0.75 < alone_high <= high


def test_paired_p_value() -> None:
    alone = [str(number) for number in range(8)]
    assert paired_p_value([True] * 8, [True] * 8, alone) == 1.0
    # Six disagreements, all in favour of one side: 2 * 0.5 ** 6, as McNemar's exact test.
    better, worse = [True] * 8, [False] * 6 + [True] * 2
    assert paired_p_value(better, worse, alone) == pytest.approx(0.03125)
    assert paired_p_value(worse, better, alone) == pytest.approx(0.03125)
    # The same results from two experiments with four runs each prove nothing.
    assert paired_p_value(better, worse, ["a"] * 4 + ["b"] * 4) == pytest.approx(0.5)
    # Differences 2, 1 and -1. Of 8 swaps, 6 give a total of at least 2 in either direction.
    first = [True, True, True, False]
    second = [False, False, False, True]
    assert paired_p_value(first, second, ["a", "a", "b", "c"]) == pytest.approx(0.75)


def test_precision_recall_f1() -> None:
    faulty, normal = [1.0, 5.0, 6.0, 7.0], [2.0, 5.5, 0.0, 0.0]
    assert precision_recall_f1(faulty, normal, 5.0) == (0.75, 0.75, 0.75)
    assert precision_recall_f1(faulty, normal, 99.0) == (0.0, 0.0, 0.0)


def test_best_threshold_separates_the_groups() -> None:
    assert best_threshold([8.0, 10.0], [1.0, 2.0]) == 5.0
