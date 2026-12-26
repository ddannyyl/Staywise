from decimal import Decimal

import pytest

from app.domain.scoring import displayed_score, driving_score, price_score


@pytest.mark.parametrize(("actual", "expected"), [
    ("900", "60.54"), ("1000", "50.00"), ("1010", "49.00"),
    ("0", "100.00"), ("1", "100.00"), ("100000", "0.00"),
])
def test_approved_price_curve(actual, expected):
    assert displayed_score(price_score(Decimal(actual), Decimal(1000))) == Decimal(expected)


@pytest.mark.parametrize(("actual", "target", "expected"), [
    ("0", "60", "100.00"), ("59", "60", "100.00"), ("60", "60", "100.00"),
    ("61", "60", "98.35"), ("71", "60", "83.17"), ("75", "60", "77.69"),
    ("135", "120", "88.22"), ("1000", "60", "0.00"),
])
def test_approved_driving_curve(actual, target, expected):
    assert displayed_score(driving_score(Decimal(actual), Decimal(target))) == Decimal(expected)


def test_same_overage_is_worse_against_shorter_target():
    assert driving_score(Decimal(35), Decimal(20)) < driving_score(Decimal(135), Decimal(120))


@pytest.mark.parametrize("function", [price_score, driving_score])
@pytest.mark.parametrize(("actual", "target"), [
    ("NaN", "60"), ("Infinity", "60"), ("-1", "60"), ("60", "0"),
    ("60", "-1"), ("60", "NaN"), ("60", "Infinity"),
])
def test_formula_domain_rejects_unknown_nonfinite_or_invalid_numbers(function, actual, target):
    with pytest.raises(ValueError):
        function(Decimal(actual), Decimal(target))


def test_two_decimal_display_rounding():
    assert displayed_score(Decimal("75.005")) == Decimal("75.01")


def test_extreme_finite_ratios_do_not_overflow():
    assert price_score(Decimal("1e1000"), Decimal("1")) == 0
    assert price_score(Decimal("1"), Decimal("1e1000")) == 100
    assert driving_score(Decimal("1e1000"), Decimal("1")) == 0
