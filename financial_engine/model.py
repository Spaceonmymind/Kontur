"""Draft production-facing contract gate; no confirmed input is currently accepted."""
from dataclasses import dataclass
from typing import Mapping

from .contract import validate_user_inputs
from .errors import CalculationError, ErrorCode


@dataclass(frozen=True)
class ModelResult:
    model_id: str
    model_version: str
    values: Mapping[str, object]
    unavailable: Mapping[str, CalculationError]
    trace: tuple[dict, ...]


def calculate(contract: dict, user_inputs: dict) -> ModelResult:
    """No test bypass. Research-only cell experiments use the explicit rule runner."""
    validate_user_inputs(contract, user_inputs)
    manifest = contract['manifest']
    unavailable = {metric['metric_id']: CalculationError(
        ErrorCode.UNCONFIRMED_METHODOLOGY, 'Financial rule is not approved or implemented',
        metric.get('source_formula_id')) for metric in contract['metrics']['metrics']}
    return ModelResult(manifest['model_id'], manifest['model_version'], {}, unavailable, ())
