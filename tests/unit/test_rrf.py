import pytest

from nevis.services import reciprocal_rank_fusion


def ids(fused: list[tuple[int, float]]) -> list[int]:
    return [id for id, _ in fused]


def test_ids_found_by_both_retrievers_rank_first() -> None:
    assert ids(reciprocal_rank_fusion([[1, 2, 3], [3, 4]])) == [3, 1, 2, 4]


def test_repeated_ids_count_once_at_their_best_rank() -> None:
    assert ids(reciprocal_rank_fusion([[7, 7, 7, 8]], k=60)) == [7, 8]
    assert ids(reciprocal_rank_fusion([[7, 7, 8], [8]])) == [8, 7]


def test_scores_sum_reciprocal_ranks_across_lists() -> None:
    [(first, first_score), (second, second_score)] = reciprocal_rank_fusion(
        [[1, 2], [2]], k=60
    )

    assert (first, second) == (2, 1)
    assert first_score == pytest.approx(1 / 62 + 1 / 61)
    assert second_score == pytest.approx(1 / 61)


def test_empty_rankings_give_nothing() -> None:
    assert reciprocal_rank_fusion([[], []]) == []
