"""F-06 handoff. Only the nine pre-existing synthetic operands are executable."""

from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, model_validator

from .auth import StrictModel
from .research_inputs import Assumptions, FIELDS

# Timing describes the workbook operand, not an instruction to rewrite its schedule.
_PERIODS = {
    "launch_month": "project_month_index",
    "server_quantity": "capex_schedule",
    "server_unit_cost": "capex_schedule",
    "employees": "architect_schedule",
    "salary": "architect_monthly",
    "server_rent": "monthly",
    "marketing_per_sale": "product_1_sale",
    "stock_2_volume": "product_2_initial_month",
    "stock_2_price": "product_2_unit",
}
OPERANDS = {key: (label, address, unit, _PERIODS[key]) for key, address, _, label, unit in FIELDS}


class FinancialInput(StrictModel):
    parameter: str
    label: str
    address: str
    unit: str
    period: str
    value: StrictInt
    source: str = Field(min_length=1, max_length=160, pattern=r"\S")
    origin: Literal[
        "user", "verified_market", "ai_hypothesis", "template", "calculated", "synthetic"
    ]
    confirmation: Literal["proposed", "confirmed", "rejected"]
    scenario_id: UUID
    locked: StrictBool


class Mapping(StrictModel):
    schema_version: Literal["iftp-inputs/1"]
    project_id: UUID
    version_id: UUID
    scenario_id: UUID
    inputs: list[FinancialInput] = Field(min_length=9, max_length=9)

    @model_validator(mode="after")
    def check_operands(self):
        if {i.parameter for i in self.inputs} != set(OPERANDS):
            raise ValueError("Nine distinct reference operands required")
        for i in self.inputs:
            if i.scenario_id != self.scenario_id or OPERANDS[i.parameter] != (
                i.label,
                i.address,
                i.unit,
                i.period,
            ):
                raise ValueError("Incompatible operand or scenario")
        return self


def adapt(mapping: Mapping) -> Assumptions:
    # Never trust a client-supplied approval, even with a valid cell address.
    if any(i.origin != "synthetic" or i.confirmation != "proposed" for i in mapping.inputs):
        raise ValueError("Only unapproved synthetic research is executable")
    return Assumptions.model_validate({i.parameter: i.value for i in mapping.inputs})


def submit(conn, settings, owner, key, mapping: Mapping):
    from .calculation_service import start
    from .research_inputs import CASE

    values = adapt(mapping)
    provenance = mapping.model_dump(mode="json")
    provenance["inputs"].sort(key=lambda item: item["parameter"])
    return start(
        conn,
        settings,
        owner,
        mapping.project_id,
        mapping.version_id,
        mapping.scenario_id,
        key,
        CASE,
        values,
        provenance=provenance,
    )
