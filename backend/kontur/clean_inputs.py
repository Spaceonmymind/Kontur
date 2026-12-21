"""Explicit synthetic operands for the pinned IFTP graph. No reference economics."""

from math import isfinite
from typing import Literal

from pydantic import Field, StrictFloat, StrictInt, StrictStr

from .auth import StrictModel
from .prototype_inputs import REGIMES

CASE = "clean_iftp_research"
VERSION = "iftp-clean/1"
PLAN = "План проекта!"
CAPEX = "Капитальные затраты!"
STAFF = "ФОТ!"
SALES = "Расходы и Выручка!"
FUND = "Финансирование и Налоги!"
REPORT = "ОФР + ОДДС!"


class Inputs(StrictModel):
    contract: Literal["iftp-clean/1"]
    origin: Literal["synthetic","ai_hypothesis"]
    status: Literal["proposed"]
    source: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,80}$")
    operands: dict[str, StrictInt | StrictFloat | StrictStr] = Field(max_length=1000)


class Incomplete(ValueError):
    def __init__(self, missing):
        self.missing = sorted(missing)
        super().__init__("INSUFFICIENT_DATA")


def layout(data):
    # The bundle's digest is verified before use. Retain only the non-economic
    # index/label and empty reference ranges (including the sheet's lookbacks).
    keys = set(data["addresses"] if "addresses" in data else data["cases"]["baseline"]["parameters"])
    fixed = {PLAN + "D10": 1, SALES + "B43": "Кол-во продаж товара 1"}
    for k in keys:
        if k in {FUND + "C17", FUND + "C19", FUND + "N35"} or (
            k.startswith(SALES)
            and k[len(SALES) :]
            not in {
                "B43",
                "D9",
                "D10",
                "D11",
                "D12",
                "D15",
                "D16",
                "D17",
                "D18",
                "D19",
                "D22",
                "D23",
                "D24",
                "D25",
                "D26",
                "D27",
                "D28",
                "D36",
                "E36",
                "F36",
                "D39",
                "E40",
                "F40",
                "D41",
            }
        ):
            fixed[k] = None
    required = keys - fixed.keys()
    if len(required) != 910 or len(keys) != 2381 or not fixed.keys() <= keys:
        raise ValueError("unrecognized IFTP layout")
    return fixed, required


def apply(data, inputs):
    fixed, required = layout(data)
    values = inputs.operands
    if values.keys() - required:
        raise ValueError("not a clean input")
    if required - values.keys():
        raise Incomplete(required - values.keys())
    for key, value in values.items():
        cell = key.split("!")[1]
        if key == FUND + "D27":
            if value not in REGIMES:
                raise ValueError("invalid regime")
            continue
        if type(value) not in (int, float) or not -1 <= value <= 10**12 or not isfinite(value):
            raise ValueError("invalid operand")
        if value < 0 and key not in (SALES + "D39", SALES + "D41"):
            raise ValueError("negative operand")
        if (
            key.startswith(PLAN)
            or key in {SALES + c + "36" for c in "DEF"}
            or (key.startswith(CAPEX) and not cell.startswith("D"))
            or (key.startswith(STAFF) and not cell.startswith("E"))
        ):
            if value != int(value):
                raise ValueError("integer operand required")
        if key.startswith(STAFF) and not cell.startswith(("D", "E")) and value not in (0, 1):
            raise ValueError("invalid staff calendar")
        if key.startswith(CAPEX + "E") and not 1 <= value <= 600:
            raise ValueError("invalid asset life")
    if not (
        36526 <= values[PLAN + "D9"] <= 73415
        and 1 <= values[PLAN + "H5"] <= values[PLAN + "H4"] <= 60
    ):
        raise ValueError("invalid project calendar")
    return fixed | values
