"""Typed research result for audited operational rules, independent of application services."""
from dataclasses import dataclass
from typing import Mapping

from .errors import CalculationError, ErrorCode
from .operational import AddressResult, capex, project_plan
from .operating_costs import operating_costs
from .payroll import payroll


@dataclass(frozen=True)
class OperationalResult:
    model_id: str
    model_version: str
    production_approved: bool
    addresses: Mapping[str, AddressResult]
    future_subsystems: Mapping[str, CalculationError]


def run_operational_research(inputs: Mapping[str, object], registry: Mapping[str, dict]) -> OperationalResult:
    """For controlled experiments only; never authorizes or confirms input parameters."""
    plan, capital = project_plan(inputs), capex(inputs)
    stage_one = {**inputs, **{key: item.value for key, item in plan.items()}}
    wage = payroll(stage_one, registry)
    stage_two = {**stage_one, **{key: item.value for key, item in capital.items()},
                 **{key: item.value for key, item in wage.items()}}
    expenses = operating_costs(stage_two, registry)
    future = {key: CalculationError(ErrorCode.UNCONFIRMED_METHODOLOGY,
                                    'subsystem not implemented in F-06.2')
              for key in ('financing', 'tax', 'income_statement', 'cash_flow', 'investment_metrics')}
    return OperationalResult('KONTUR-IFTP-REFERENCE', '0.1.0-draft', False,
                             {**plan, **capital, **wage, **expenses}, future)
