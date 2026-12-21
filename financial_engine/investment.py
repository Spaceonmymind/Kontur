"""Bounded investment primitives; multiple-root behaviour remains unresolved."""

import math
from datetime import date

from .errors import CalculationError, ErrorCode
from .primitives import number


def xirr(flows, dates, guess=0.1):
    """XIRR with one sign change, actual days/365, bounded bracketed iterations.

    This is not a claim that Excel uses the same iteration path or guess behaviour. Multiple sign
    changes are deliberately blocked, since multiple roots may exist.
    """
    if (
        len(flows) != len(dates)
        or not flows
        or not isinstance(guess, (int, float))
        or not math.isfinite(guess)
        or guess <= -1
    ):
        return CalculationError(ErrorCode.INVALID_VALUE, "invalid XIRR inputs")
    cash = []
    for value in flows:
        if isinstance(value, CalculationError):
            return value
        n = number(value)
        if isinstance(n, CalculationError):
            return n
        cash.append(n)
    if any(not isinstance(day, date) for day in dates) or any(
        day < dates[0] for day in dates
    ):
        return CalculationError(ErrorCode.INVALID_VALUE, "invalid dates")
    if any(a > b for a, b in zip(dates, dates[1:])) or len(set(dates)) != len(dates):
        return CalculationError(
            ErrorCode.UNCONFIRMED_METHODOLOGY, "strictly increasing dates required"
        )
    signs = [v > 0 for v in cash if v != 0]
    if not signs or all(signs) or not any(signs):
        return CalculationError(ErrorCode.NO_SOLUTION, "#NUM!")
    if sum(a != b for a, b in zip(signs, signs[1:])) > 1:
        return CalculationError(
            ErrorCode.UNCONFIRMED_METHODOLOGY, "multiple XIRR roots may exist"
        )
    years = [(d - dates[0]).days / 365.0 for d in dates]
    scale = max(map(abs, cash))
    cash = [v / scale for v in cash]

    # XNPV in y=log(1+rate) coordinates, rescaled to avoid overflow.
    def scaled(y):
        powers = [-y * t for t in years]
        anchor = max(e for v, e in zip(cash, powers) if v)
        terms = [
            v * math.exp(e - anchor) for v, e in zip(cash, powers, strict=True) if v
        ]
        return math.fsum(terms)

    lower, upper = -32.0, 32.0
    low_value, high_value = scaled(lower), scaled(upper)
    if low_value == 0:
        return math.expm1(lower)
    if high_value == 0:
        return math.expm1(upper)
    if (low_value > 0) == (high_value > 0):
        return CalculationError(
            ErrorCode.UNCONFIRMED_METHODOLOGY, "XIRR root outside supported bracket"
        )
    for step in range(100):
        middle = (
            math.log1p(guess)
            if step == 0 and lower < math.log1p(guess) < upper
            else (lower + upper) / 2
        )
        middle_value = scaled(middle)
        if middle_value == 0 or upper - lower <= 1e-13:
            rate = math.expm1(middle)
            return (
                rate
                if math.isfinite(rate) and rate > -1
                else CalculationError(ErrorCode.NO_SOLUTION, "#NUM!")
            )
        if (middle_value > 0) == (low_value > 0):
            lower, low_value = middle, middle_value
        else:
            upper, high_value = middle, middle_value
    return CalculationError(ErrorCode.NO_SOLUTION, "#NUM!")
