"""Small explicitly scoped primitives, not an Excel interpreter."""
import math
from decimal import Decimal, ROUND_HALF_UP

from .errors import CalculationError, ErrorCode


def number(value):
    if value is None:
        return CalculationError(ErrorCode.MISSING_INPUT, 'missing value')
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return CalculationError(ErrorCode.INVALID_VALUE, 'finite number required')
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return CalculationError(ErrorCode.INVALID_VALUE, 'number outside supported range')
    return result if math.isfinite(result) else CalculationError(ErrorCode.INVALID_VALUE, 'finite number required')


def divide(a, b):
    a, b = number(a), number(b)
    if isinstance(a, CalculationError):
        return a
    if isinstance(b, CalculationError):
        return b
    if b == 0:
        return CalculationError(ErrorCode.DIVISION_BY_ZERO, 'division by zero')
    return number(a / b)


def sum_range(values):
    # Range SUM semantics: blank/text/bool ignored; typed errors propagate.
    total = 0.0
    for value in values:
        if isinstance(value, CalculationError):
            return value
        if value is None or isinstance(value, (str, bool)):
            continue
        n = number(value)
        if isinstance(n, CalculationError):
            return n
        total += n
        if not math.isfinite(total):
            return CalculationError(ErrorCode.CALCULATION_ERROR, 'non-finite sum')
    return total


def excel_round(value, digits):
    value = number(value)
    if isinstance(value, CalculationError):
        return value
    if isinstance(digits, bool) or not isinstance(digits, int) or not -15 <= digits <= 15:
        return CalculationError(ErrorCode.INVALID_VALUE, 'digits outside supported range')
    try:
        return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))
    except ArithmeticError:
        return CalculationError(ErrorCode.CALCULATION_ERROR, 'rounding failed')


def choose(condition, when_true, when_false):
    if isinstance(condition, CalculationError):
        return condition
    if not isinstance(condition, bool):
        return CalculationError(ErrorCode.INVALID_VALUE, 'boolean condition required')
    return when_true() if condition else when_false()


def npv(rate, flows):
    """Periodic end-of-period NPV; provisional pending Excel edge-case validation."""
    rate = number(rate)
    if isinstance(rate, CalculationError):
        return rate
    if rate <= -1:
        return CalculationError(ErrorCode.INVALID_VALUE, 'rate must exceed -1')
    total = 0.0
    try:
        for period, flow in enumerate(flows, start=1):
            flow = number(flow)
            if isinstance(flow, CalculationError):
                return flow
            total += flow / ((1 + rate) ** period)
        result = number(total)
        return result
    except (OverflowError, ZeroDivisionError):
        return CalculationError(ErrorCode.CALCULATION_ERROR, 'NPV outside supported range')


def xnpv(rate, flows, dates):
    """Actual dates, 365-day year; illustrative primitive, not approved XIRR."""
    from datetime import date

    rate = number(rate)
    if isinstance(rate, CalculationError):
        return rate
    if rate <= -1 or not flows or len(flows) != len(dates) or any(not isinstance(d, date) for d in dates):
        return CalculationError(ErrorCode.INVALID_VALUE, 'invalid rate, values, or dates')
    if any(d < dates[0] for d in dates):
        return CalculationError(ErrorCode.INVALID_VALUE, 'dates before first date')
    total = 0.0
    try:
        for flow, day in zip(flows, dates, strict=True):
            flow = number(flow)
            if isinstance(flow, CalculationError):
                return flow
            total += flow / ((1 + rate) ** ((day - dates[0]).days / 365.0))
        return number(total)
    except (OverflowError, ZeroDivisionError):
        return CalculationError(ErrorCode.CALCULATION_ERROR, 'XNPV outside supported range')


def binary(a, b, operation: str):
    """Strict numeric operations; coercion of Excel cell types is unresolved."""
    left, right = number(a), number(b)
    if isinstance(left, CalculationError):
        return left
    if isinstance(right, CalculationError):
        return right
    if operation == 'add':
        result = left + right
    elif operation == 'subtract':
        result = left - right
    elif operation == 'multiply':
        result = left * right
    elif operation == 'less':
        return left < right
    elif operation == 'equal':
        return left == right
    else:
        return CalculationError(ErrorCode.UNSUPPORTED_FORMULA, 'operation not supported')
    if not math.isfinite(result):
        return CalculationError(ErrorCode.CALCULATION_ERROR, 'non-finite result')
    return result


def running_total(values):
    """Strict cumulative values; an error makes all later values unavailable."""
    total = 0.0
    output = []
    failure = None
    for value in values:
        if failure is not None:
            output.append(CalculationError(ErrorCode.DEPENDENCY_ERROR, 'prior period failed'))
            continue
        total = binary(total, value, 'add')
        if isinstance(total, CalculationError):
            failure = total
        output.append(total)
    return tuple(output)
