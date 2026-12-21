"""Contract boundaries for the separate synthetic input sheet."""

import pytest
from pydantic import ValidationError

from kontur.research_inputs import Assumptions, FIELDS, apply


def assumptions():
    return Assumptions(launch_month=3, server_quantity=2, server_unit_cost=250_000,
                       employees=2, salary=70_000, server_rent=40_000, marketing_per_sale=20,
                       stock_2_volume=800, stock_2_price=250)


def test_overlays_only_mapped_operand_cells():
    inputs = assumptions()
    baseline = {address: 0 for _, address, *_ in FIELDS}
    baseline["Расходы и Выручка!D40"] = None
    bundle = {"cases": {"baseline": {"parameters": baseline}}, "records": {"Расходы и Выручка!D40": {}}}
    result = apply(bundle, inputs)
    assert result["Расходы и Выручка!E40"] == 250
    assert result["Расходы и Выручка!D40"] is None
    assert baseline["Расходы и Выручка!E40"] == 0
    bundle["records"]["Расходы и Выручка!E40"] = {}
    with pytest.raises(ValueError):
        apply(bundle, inputs)


@pytest.mark.parametrize("changes", [{"salary": "100"}, {"stock_2_price": 0}, {"Расходы и Выручка!D40": 15}])
def test_assumptions_reject_untyped_out_of_bounds_and_spreadsheet_addresses(changes):
    with pytest.raises(ValidationError):
        Assumptions.model_validate({**assumptions().model_dump(), **changes})


def test_approval_maps_only_reviewed_relative_launch_month():
    from kontur.workflow_executors import Blocked, mapped_launch_month

    candidate = dict(parameter_id="P-1-H5", unit="месяц", value_type="numeric",
                     value="36", review="MAPPED_UNCONFIRMED", sources=[{"id": "test-evidence"}])
    approval = {"proposal": {"parameter": "P-1-H5", "proposed": "36"}}
    assert mapped_launch_month(candidate, approval) == 36
    for changes in ({"unit": "год"}, {"applicable_on": "2026-12-14"}, {"value": "37"},
                    {"parameter_id": "P-1-H4"}, {"sources": []}):
        with pytest.raises(Blocked, match="MANUAL_MAPPING_REQUIRED"):
            mapped_launch_month({**candidate, **changes}, approval)
