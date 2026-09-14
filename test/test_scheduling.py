import pytest

from ai.scheduling import calculate_delivery_days, delivery_delay_label


@pytest.mark.parametrize(
    ("jours_homme", "expected_days"),
    [(0.1, 15), (10, 15), (10.01, 45), (30, 45), (30.01, 90)],
)
def test_delivery_delay_uses_effort_tiers(jours_homme, expected_days):
    assert calculate_delivery_days(jours_homme) == expected_days


def test_delivery_delay_label_uses_calendar_days():
    assert delivery_delay_label(10) == "15 jours calendaires"


@pytest.mark.parametrize("jours_homme", [0, -1])
def test_delivery_formula_rejects_invalid_inputs(jours_homme):
    with pytest.raises(ValueError):
        calculate_delivery_days(jours_homme)
