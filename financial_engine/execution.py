"""Small explicit rule registry; expressions are trusted Python callables, never eval."""
from dataclasses import dataclass
import math
from collections.abc import Callable, Mapping

from .errors import CalculationError, ErrorCode
from .primitives import number


@dataclass(frozen=True)
class Rule:
    id: str
    dependencies: tuple[str, ...]
    calculate: Callable[..., object]


@dataclass(frozen=True)
class Run:
    model_id: str
    model_version: str
    values: dict
    trace: tuple[dict, ...]


def execute(rules: tuple[Rule, ...], inputs: Mapping[str, object], model_id: str, model_version: str) -> Run:
    registry = {rule.id: rule for rule in rules}
    if len(registry) != len(rules) or any(not r.id or len(set(r.dependencies)) != len(r.dependencies) for r in rules):
        raise ValueError('invalid or duplicate rule')
    if set(inputs) & set(registry):
        raise ValueError('inputs cannot overwrite a rule')
    order, state = [], {}
    def visit(key):
        if state.get(key) == 1:
            raise ValueError('cyclic dependency')
        if state.get(key) == 2 or key in inputs:
            return
        if key not in registry:
            raise ValueError(f'missing dependency: {key}')
        state[key] = 1
        for dep in registry[key].dependencies:
            visit(dep)
        state[key] = 2
        order.append(key)
    for key in sorted(registry):
        visit(key)
    values = {key: (CalculationError(ErrorCode.INVALID_VALUE, 'non-finite input', key)
                    if isinstance(value, float) and not math.isfinite(value) else value)
              for key, value in inputs.items()}
    trace = []
    for key in order:
        rule = registry[key]
        dependencies = [values[dep] for dep in rule.dependencies]
        failed = next(((dep, value) for dep, value in zip(rule.dependencies, dependencies, strict=True)
                       if isinstance(value, CalculationError)), None)
        if failed:
            failed_id, failed_error = failed
            result = CalculationError(ErrorCode.DEPENDENCY_ERROR, 'dependency failed', failed_error.origin or failed_id)
        else:
            try:
                result = rule.calculate(*dependencies)
                if isinstance(result, (int, float)) and not isinstance(result, bool):
                    result = number(result)
            except Exception:
                result = CalculationError(ErrorCode.CALCULATION_ERROR, 'rule failed', key)
        values[key] = result
        trace.append({'rule_id': key, 'dependencies': rule.dependencies,
                      'status': result.code.value if isinstance(result, CalculationError) else 'OK'})
    return Run(model_id, model_version, values, tuple(trace))
