"""Research fixture loader; these values are never approved model inputs."""
from dataclasses import dataclass
from typing import Mapping

from .primitives import number
from .errors import CalculationError


@dataclass(frozen=True)
class ResearchInputs:
    case_id: str
    origin: str
    values: Mapping[str, float]


def load_test_inputs(payload: dict) -> ResearchInputs:
    if set(payload) != {'case_id', 'origin', 'values'}:
        raise ValueError('invalid test input fields')
    if not isinstance(payload['case_id'], str) or not payload['case_id']:
        raise ValueError('case identifier required')
    if payload['origin'] not in {'SYNTHETIC', 'XLSX_CACHED', 'EXCEL_RECALCULATED', 'INDEPENDENT_REFERENCE'}:
        raise ValueError('test data provenance required')
    if not isinstance(payload['values'], dict):
        raise ValueError('values must be a mapping')
    values = {}
    for key, raw in payload['values'].items():
        if not isinstance(key, str) or not key:
            raise ValueError('invalid input identifier')
        parsed = number(raw)
        if isinstance(parsed, CalculationError):
            raise ValueError('invalid numeric test value')
        values[key] = parsed
    return ResearchInputs(payload['case_id'], payload['origin'], values)
