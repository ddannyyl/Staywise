"""Approved absolute score formulas. Decimal avoids binary tie-break artifacts."""

from decimal import Decimal, ROUND_HALF_UP, localcontext

HUNDRED = Decimal(100)


def _finite_nonnegative(actual: Decimal, target: Decimal) -> None:
    if not actual.is_finite() or actual < 0 or not target.is_finite() or target <= 0:
        raise ValueError("actual must be finite/nonnegative and target finite/positive")


def price_score(actual: Decimal, target: Decimal) -> Decimal:
    _finite_nonnegative(actual, target)
    # The continuous limit at a confirmed zero total is 100; no price is inferred.
    if actual == 0:
        return HUNDRED
    with localcontext() as context:
        context.prec = 40
        # ln(a) - ln(t) is ln(a/t) without quotient overflow/underflow.
        return max(Decimal(0), min(HUNDRED, Decimal(50) - HUNDRED * (actual.ln() - target.ln())))


def driving_score(actual: Decimal, target: Decimal) -> Decimal:
    _finite_nonnegative(actual, target)
    if actual <= target:
        return HUNDRED
    with localcontext() as context:
        context.prec = 40
        # Above target, 1 + (actual - target) / target equals actual / target.
        return max(Decimal(0), HUNDRED - HUNDRED * (actual.ln() - target.ln()))


def displayed_score(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
