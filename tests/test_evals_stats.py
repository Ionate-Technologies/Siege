"""Tests for pass@1, Wilson intervals and exact McNemar."""

import pytest

from siege.evals.records import EpisodeResult
from siege.evals.stats import mcnemar_exact, paired_outcomes, pass_at_1, wilson_interval


def ep(task_id: str, reward: float) -> EpisodeResult:
    return EpisodeResult(
        task_id=task_id, seed=0, rung=1, split="val", model="m", reward=reward, conditions={}
    )


def test_pass_at_1() -> None:
    assert pass_at_1([ep("a", 1.0), ep("b", 0.0), ep("c", 1.0), ep("d", 1.0)]) == 0.75


def test_pass_at_1_empty() -> None:
    with pytest.raises(ValueError):
        pass_at_1([])


def test_wilson_known_value() -> None:
    low, high = wilson_interval(8, 10)
    assert low == pytest.approx(0.490, abs=5e-4)
    assert high == pytest.approx(0.943, abs=5e-4)


def test_wilson_other_known_value() -> None:
    low, high = wilson_interval(50, 100)
    assert low == pytest.approx(0.4038, abs=5e-4)
    assert high == pytest.approx(0.5962, abs=5e-4)


@pytest.mark.parametrize("n", [1, 5, 30, 1000])
def test_wilson_edges_in_unit_interval(n: int) -> None:
    low0, high0 = wilson_interval(0, n)
    assert low0 == 0.0 and 0.0 < high0 <= 1.0
    low1, high1 = wilson_interval(n, n)
    assert high1 == 1.0 and 0.0 <= low1 < 1.0


def test_wilson_confidence_widens() -> None:
    narrow = wilson_interval(8, 10, 0.80)
    wide = wilson_interval(8, 10, 0.99)
    assert wide[0] < narrow[0] and wide[1] > narrow[1]


def test_wilson_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        wilson_interval(0, 0)
    with pytest.raises(ValueError):
        wilson_interval(11, 10)
    with pytest.raises(ValueError):
        wilson_interval(5, 10, 1.0)


def test_mcnemar_hand_computed() -> None:
    # b01=1, b10=9: p = 2 * (C(10,0) + C(10,1)) / 2^10 = 22 / 1024.
    a = [False] + [True] * 9
    b = [True] + [False] * 9
    result = mcnemar_exact(a, b)
    assert (result.b01, result.b10, result.n_pairs) == (1, 9, 10)
    assert result.p_value == pytest.approx(0.021484375)


def test_mcnemar_no_discordant() -> None:
    result = mcnemar_exact([True, False, True], [True, False, True])
    assert result.p_value == 1.0 and result.b01 == result.b10 == 0


def test_mcnemar_balanced_is_one() -> None:
    assert mcnemar_exact([True, False], [False, True]).p_value == 1.0


def test_mcnemar_symmetric() -> None:
    a = [True, True, True, False, False, True, True, True]
    b = [False, False, False, True, True, True, False, False]
    forward, backward = mcnemar_exact(a, b), mcnemar_exact(b, a)
    assert forward.p_value == pytest.approx(backward.p_value)
    assert (forward.b01, forward.b10) == (backward.b10, backward.b01)


def test_mcnemar_length_mismatch() -> None:
    with pytest.raises(ValueError):
        mcnemar_exact([True], [True, False])


def test_paired_outcomes_aligns_by_task() -> None:
    a = [ep("x", 1.0), ep("y", 0.0)]
    b = [ep("y", 1.0), ep("x", 1.0)]
    assert paired_outcomes(a, b) == ([True, False], [True, True])


def test_paired_outcomes_mismatch_error() -> None:
    with pytest.raises(ValueError, match="task sets differ"):
        paired_outcomes([ep("x", 1.0), ep("y", 1.0)], [ep("x", 1.0), ep("z", 1.0)])


def test_paired_outcomes_duplicate_error() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        paired_outcomes([ep("x", 1.0), ep("x", 0.0)], [ep("x", 1.0)])
