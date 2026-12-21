"""Workbook-specific OPEX and three product series; formulas are not user inputs."""
import re
from collections.abc import Mapping

from .errors import CalculationError, ErrorCode
from .operational import AddressResult, column
from .primitives import binary, divide, number, sum_range

SHEET = 'Расходы и Выручка'


def colnum(name):
    n = 0
    for ch in name:
        n = n*26 + ord(ch)-64
    return n


def expand_ref(address):
    address = address.replace('$', '')
    if ':' not in address:
        return [address]
    left, right = address.split(':')
    a, b = re.fullmatch(r'([A-Z]+)(\d+)', left), re.fullmatch(r'([A-Z]+)(\d+)', right)
    if not a or not b:
        raise ValueError('unsupported range')
    return [f'{column(c)}{r}' for r in range(int(a[2]), int(b[2])+1)
            for c in range(colnum(a[1]), colnum(b[1])+1)]


def operating_costs(values: Mapping[str, object], registry: Mapping[str, dict]) -> dict[str, AddressResult]:
    rules = {key: record for key, record in registry.items() if key.startswith(SHEET+'!')}
    resolved, pending = {}, set()

    def get(key):
        if key in resolved:
            return resolved[key].value
        if key in rules:
            evaluate(key)
            return resolved[key].value
        return values.get(key, CalculationError(ErrorCode.MISSING_INPUT, 'missing research dependency', key))

    def evaluate(address):
        if address in resolved:
            return
        if address in pending:
            raise ValueError('cyclic operating dependency')
        pending.add(address)
        record = rules[address]
        formula = record['expanded_formula']
        match = re.fullmatch(r'([A-Z]+)(\d+)', record['address'])
        col, row = match[1], int(match[2])
        deps = []
        def read(ref, sheet=SHEET):
            key = sheet+'!'+ref.replace('$', '')
            deps.append(key)
            return get(key)
        def scalar(v):
            return v if isinstance(v, CalculationError) else number(0 if v is None or v == '' else v)
        def cell_reference(v):
            return 0.0 if v is None else v
        def product(a, b):
            a, b = scalar(a), scalar(b)
            if isinstance(a, CalculationError):
                return a
            if isinstance(b, CalculationError):
                return b
            return binary(a, b, 'multiply')
        def sum_cells(ref):
            return sum_range([read(c) for c in expand_ref(ref)])
        def live():
            v = read(col+'4')
            return v if isinstance(v, CalculationError) else v is not None and v != ''
        def active():
            raw_period = read(col+'5')
            launch = scalar(read('H5', 'План проекта'))
            # Excel orders text after numbers: a formula yielding "" is not < numeric launch.
            if raw_period == '' and not isinstance(launch, CalculationError):
                return True
            period = scalar(raw_period)
            if isinstance(period, CalculationError):
                return period
            if isinstance(launch, CalculationError):
                return launch
            return period >= launch
        def month():
            return scalar(read(col+'5'))
        def errors(*args):
            return next((x for x in args if isinstance(x, CalculationError)), None)

        cross = re.fullmatch(r"'([^']+)'!\$?([A-Z]+)\$?(\d+)", formula)
        if cross:
            value = read(cross[2]+cross[3], cross[1])
        elif row in (9, 10, 11, 16, 17) and formula.startswith('IF(COUNTBLANK('):
            guard = live() if row != 10 else (lambda v: v if isinstance(v, CalculationError) else v is not None and v != '')(read(col+'5'))
            value = guard if isinstance(guard, CalculationError) else (cell_reference(read('D'+str(row))) if guard else '')
        elif row in (12, 15, 18, 19) and 'MOD(' in formula:
            guard, period = live(), month()
            failure = errors(guard, period)
            frequency = int(re.search(r'MOD\([^,]+,(\d+)\)', formula)[1])
            value = failure if failure else ('' if not guard else (cell_reference(read('D'+str(row))) if period % frequency == 0 else 0.0))
        elif row == 14 and formula.startswith('IF(COUNTBLANK('):
            guard = live()
            value = guard if isinstance(guard, CalculationError) else (cell_reference(read('G15', 'Капитальные затраты')) if guard else '')
        elif row in (22, 23, 24, 25, 26, 27, 28, 43, 44, 45):
            enabled = active()
            if isinstance(enabled, CalculationError):
                value = enabled
            elif not enabled:
                value = 0.0
            else:
                guard = live()
                if isinstance(guard, CalculationError):
                    value = guard
                elif not guard:
                    value = ''
                elif row in (43, 44, 45):
                    initial_col = {43:'D',44:'E',45:'F'}[row]
                    if col == 'E':
                        value = cell_reference(read(initial_col+'36'))
                    else:
                        previous = scalar(read(column(colnum(col)-1)+str(row)))
                        if isinstance(previous, CalculationError):
                            value = previous
                        elif previous == 0:
                            value = cell_reference(read(initial_col+'36'))
                        else:
                            growth = scalar(read('D41'))
                            value = growth if isinstance(growth, CalculationError) else product(previous, 1+growth)
                elif row in (22,23,24,25):
                    value = product(read('D'+str(row)), read(col+'43'))
                else:
                    period = month()
                    if isinstance(period, CalculationError):
                        value = period
                    else:
                        frequency = 12 if row == 28 else 4
                        if period % frequency:
                            value = 0.0
                        elif row == 27:
                            value = product(read('D27'), read(col+'43'))
                        else:
                            spans = re.findall(r'SUM\(([^)]+)\)', formula)
                            span = spans[0] if row == 26 or period < 12 else spans[-1]
                            value = product(read('D'+str(row)), sum_cells(span))
        elif row in (31,51) and formula.startswith('IF(COUNTBLANK('):
            guard = live()
            span = re.search(r'SUM\(([^)]+)\)', formula)[1]
            value = guard if isinstance(guard, CalculationError) else (sum_cells(span) if guard else '')
        elif row in (47,48,49) and formula.startswith('IF(COUNTBLANK('):
            guard = live()
            price = {47:'D40',48:'E40',49:'F40'}[row]
            value = guard if isinstance(guard, CalculationError) else (product(read(col+str(row-4)), read(price)) if guard else '')
        elif row == 37 and col in ('D','E','F'):
            span = re.search(r'SUM\(([^)]+)\)', formula)[1]
            cells = [read(c) for c in expand_ref(span)]
            total = sum_range(cells)
            count = sum(1 for v in cells if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0)
            value = total if isinstance(total, CalculationError) else divide(total, count)
            if (col in ('E', 'F') and isinstance(value, CalculationError)
                    and (value.code in {ErrorCode.DIVISION_BY_ZERO, ErrorCode.INVALID_VALUE}
                         or (value.code == ErrorCode.CALCULATION_ERROR and value.message.startswith('#')))):
                value = 0.0
        elif address == SHEET+'!D38':
            cells = [read(c) for c in expand_ref('E31:BL31')]
            failure = next((v for v in cells if isinstance(v, CalculationError)), None)
            numeric = [v for v in cells if isinstance(v, (int,float)) and not isinstance(v,bool)]
            avg = failure if failure else divide(sum_range(numeric), len(numeric))
            den = read('D37')
            value = avg if isinstance(avg, CalculationError) else (den if isinstance(den, CalculationError) else divide(avg, den))
        elif address == SHEET+'!D40':
            factor = scalar(read('D39'))
            value = factor if isinstance(factor, CalculationError) else product(read('D38'), 1+factor)
        else:
            value = CalculationError(ErrorCode.UNSUPPORTED_FORMULA, 'unrecognized operating formula', address)
        pending.remove(address)
        resolved[address] = AddressResult(address, f"F-{record['sheet_id']}-{record['shared_master'] or record['address']}", formula, value, tuple(deps))

    for address in sorted(rules):
        evaluate(address)
    return resolved
