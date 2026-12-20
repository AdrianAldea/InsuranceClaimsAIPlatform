"""Tests for the payout rules.

Run only these with:  uv run pytest services/worker/tests -v
"""

from decimal import Decimal

import pytest

from claims_worker.rules import EstimateLine, calculate_payout


def d(value: str) -> Decimal:
    """Short helper: build a Decimal from text, never from a float."""
    return Decimal(value)


def ana_estimate() -> list[EstimateLine]:
    """Ana's repair estimate from the plan: four lines, €1,840 in total."""
    return [
        EstimateLine("L1", "Rear bumper repair and paint", d("700.00"), d("140.00")),
        EstimateLine("L2", "Rear light unit", d("300.00"), d("60.00")),
        EstimateLine("L3", "Labour, 4 hours", d("350.00"), d("50.00")),
        EstimateLine("L7", "Polish front door (old scratches)", d("200.00"), d("40.00")),
    ]


def test_ana_example_from_the_plan() -> None:
    # 1,840 claimed - 240 for line 7 (excluded by clause 6.1) - 200 excess = 1,400
    result = calculate_payout(
        ana_estimate(), ["L7"], limit=d("15000"), excess=d("200"), covered=True
    )
    assert result.amount == d("1400.00")
    assert result.removed_total == d("240.00")
    assert result.eligible_total == d("1600.00")
    assert result.excess_applied == d("200.00")
    assert result.capped_at_limit is False


def test_not_covered_pays_nothing_but_still_explains_the_lines() -> None:
    result = calculate_payout(ana_estimate(), [], limit=d("15000"), excess=d("200"), covered=False)
    assert result.amount == d("0.00")
    assert result.eligible_total == d("1840.00")


def test_limit_is_applied_before_the_excess() -> None:
    lines = [EstimateLine("L1", "Engine", d("20000.00"))]
    result = calculate_payout(lines, [], limit=d("15000"), excess=d("200"), covered=True)
    # min(20,000, 15,000) - 200 = 14,800. Excess first would give 15,000 instead.
    assert result.amount == d("14800.00")
    assert result.capped_at_limit is True


def test_excess_larger_than_the_damage_gives_zero_not_a_negative_amount() -> None:
    lines = [EstimateLine("L1", "Mirror cap", d("90.00"), d("18.00"))]
    result = calculate_payout(lines, [], limit=d("15000"), excess=d("200"), covered=True)
    assert result.amount == d("0.00")
    assert result.excess_applied == d("108.00")


def test_betterment_is_not_paid() -> None:
    lines = [EstimateLine("L1", "New tyre for a worn one", d("120.00"), d("24.00"), d("60.00"))]
    result = calculate_payout(lines, [], limit=d("15000"), excess=d("0"), covered=True)
    assert result.amount == d("84.00")


def test_rounds_half_up_to_one_cent_at_the_end() -> None:
    lines = [
        EstimateLine("L1", "Part A", d("10.005")),
        EstimateLine("L2", "Part B", d("10.000")),
    ]
    result = calculate_payout(lines, [], limit=d("15000"), excess=d("0"), covered=True)
    assert result.amount == d("20.01")


def test_same_input_always_gives_the_same_amount() -> None:
    results = {
        calculate_payout(ana_estimate(), ["L7"], d("15000"), d("200"), True).amount
        for _ in range(100)
    }
    assert results == {d("1400.00")}


def test_removing_a_line_that_is_not_on_the_estimate_is_an_error() -> None:
    with pytest.raises(ValueError, match="not on the estimate"):
        calculate_payout(ana_estimate(), ["L99"], d("15000"), d("200"), True)


def test_repeated_line_ids_are_an_error() -> None:
    lines = [EstimateLine("L1", "A", d("1")), EstimateLine("L1", "B", d("2"))]
    with pytest.raises(ValueError, match="unique"):
        calculate_payout(lines, [], d("15000"), d("0"), True)


def test_floats_are_refused() -> None:
    with pytest.raises(TypeError, match="Decimal"):
        EstimateLine("L1", "Bumper", 100.0)  # type: ignore[arg-type]


def test_negative_amounts_are_refused() -> None:
    with pytest.raises(ValueError, match="negative"):
        EstimateLine("L1", "Credit note", d("-50.00"))
