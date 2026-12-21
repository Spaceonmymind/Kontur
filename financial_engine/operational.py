"""Research-only audited spreadsheet rules; does not grant user input permissions."""
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping

from .errors import CalculationError, ErrorCode
from .primitives import binary, divide, number, sum_range
from .time_model import add_months


@dataclass(frozen=True)
class AddressResult:
    address: str
    rule_id: str
    expression: str
    value: object
    dependencies: tuple[str, ...]


def column(n: int) -> str:
    if n < 1:
        raise ValueError('column index must be positive')
    out = ''
    while n:
        n, rem = divmod(n-1, 26)
        out = chr(65+rem) + out
    return out


def _address(sheet, cell):
    return f'{sheet}!{cell}'


def _input(values, address):
    return values.get(address, CalculationError(ErrorCode.MISSING_INPUT, 'missing research input', address))


def project_plan(values: Mapping[str, object]) -> dict[str, AddressResult]:
    """118 shared formulas E9:BK10. Input dates use Excel 1900 serials >= 61."""
    sheet = 'План проекта'
    horizon_id, start_id, index_id = (_address(sheet, x) for x in ('H4', 'D9', 'D10'))
    horizon, start, index = (_input(values, x) for x in (horizon_id, start_id, index_id))
    hn, sn, ix = (x if isinstance(x, CalculationError) else number(x) for x in (horizon, start, index))
    if not isinstance(hn, CalculationError) and (not hn.is_integer() or not 0 <= hn <= 60):
        hn = CalculationError(ErrorCode.INVALID_VALUE, 'supported horizon is an integer from 0 to 60', horizon_id)
    results = {}
    prior_date, prior_index = sn, ix
    for col in range(5, 64):
        c, previous = column(col), column(col-1)
        addr, idx_addr = _address(sheet, c+'9'), _address(sheet, c+'10')
        prev_addr, prev_idx = _address(sheet, previous+'9'), _address(sheet, previous+'10')
        if isinstance(hn, CalculationError):
            value = hn
        elif col-4 >= hn:
            value = ''
        elif isinstance(prior_date, CalculationError):
            value = CalculationError(ErrorCode.DEPENDENCY_ERROR, 'previous date unavailable', prev_addr)
        elif not isinstance(prior_date, (float, int)) or not 61 <= prior_date < 2958465:
            value = CalculationError(ErrorCode.INVALID_VALUE, 'unsupported Excel date serial', prev_addr)
        else:
            try:
                day = date(1899, 12, 30) + timedelta(days=int(prior_date))
                next_day = add_months(date(day.year, day.month, 1), 1)
                value = float((next_day-date(1899, 12, 30)).days)
            except (ValueError, OverflowError):
                value = CalculationError(ErrorCode.CALCULATION_ERROR, 'invalid date', addr)
        if value == '':
            idx_value = ''
        elif isinstance(value, CalculationError):
            idx_value = CalculationError(ErrorCode.DEPENDENCY_ERROR, 'period date unavailable', addr)
        elif isinstance(prior_index, CalculationError):
            idx_value = CalculationError(ErrorCode.DEPENDENCY_ERROR, 'previous index unavailable', prev_idx)
        else:
            idx_value = binary(prior_index, 1, 'add')
        results[addr] = AddressResult(addr, 'F-1-E9', f'IF(COLUMN()-COLUMN($D$9)<$H$4,DATE(YEAR({previous}9),MONTH({previous}9)+1,1),"")', value, (horizon_id, prev_addr))
        results[idx_addr] = AddressResult(idx_addr, 'F-1-E10', f'IF({c}9="","",{previous}10+1)', idx_value, (addr, prev_idx))
        prior_date, prior_index = value, idx_value
    return results


def capex(values: Mapping[str, object]) -> dict[str, AddressResult]:
    """18 audited formulas, with spreadsheet blank operands in multiplication as zero."""
    sheet = 'Капитальные затраты'
    result = {}
    for row in range(7, 15):
        a, b, life = (_address(sheet, f'{c}{row}') for c in ('C', 'D', 'E'))
        out, allocation = (_address(sheet, f'{c}{row}') for c in ('F', 'G'))
        av, bv, lv = (_input(values, x) for x in (a, b, life))
        # Excel arithmetic reference to an empty cell is zero; a missing input is not empty.
        av, bv, lv = (0 if x is None else x for x in (av, bv, lv))
        cost = binary(av, bv, 'multiply') if not isinstance(av, CalculationError) and not isinstance(bv, CalculationError) else next(x for x in (av, bv) if isinstance(x, CalculationError))
        allocated = cost if isinstance(cost, CalculationError) else (lv if isinstance(lv, CalculationError) else divide(cost, lv))
        result[out] = AddressResult(out, 'F-2-F7', f'D{row}*C{row}', cost, (a, b))
        result[allocation] = AddressResult(allocation, 'F-2-G7', f'F{row}/E{row}', allocated, (out, life))
    for c in ('F', 'G'):
        out = _address(sheet, c+'15')
        deps = tuple(_address(sheet, f'{c}{row}') for row in range(7, 15))
        result[out] = AddressResult(out, 'F-2-F15', f'SUM({c}7:{c}14)', sum_range([result[x].value for x in deps]), deps)
    return result
