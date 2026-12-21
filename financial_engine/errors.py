"""Typed failures; unavailable numbers are never silently coerced to zero."""
from dataclasses import dataclass
from enum import StrEnum


class ErrorCode(StrEnum):
    MISSING_INPUT = 'MISSING_INPUT'
    INVALID_VALUE = 'INVALID_VALUE'
    UNCONFIRMED_PARAMETER = 'UNCONFIRMED_PARAMETER'
    CALCULATION_ERROR = 'CALCULATION_ERROR'
    DIVISION_BY_ZERO = 'DIVISION_BY_ZERO'
    NO_SOLUTION = 'NO_SOLUTION'
    UNSUPPORTED_FORMULA = 'UNSUPPORTED_FORMULA'
    UNCONFIRMED_METHODOLOGY = 'UNCONFIRMED_METHODOLOGY'
    DEPENDENCY_ERROR = 'DEPENDENCY_ERROR'


@dataclass(frozen=True)
class CalculationError:
    code: ErrorCode
    message: str
    origin: str | None = None


class ContractError(ValueError):
    pass
