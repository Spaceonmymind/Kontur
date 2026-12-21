"""Workbook-specific payroll templates; unsupported expressions fail closed."""
import re
from collections.abc import Mapping

from .errors import CalculationError, ErrorCode
from .operational import AddressResult
from .primitives import binary, divide, number

SHEET = 'ФОТ'
CELL = r'\$?([A-Z]{1,3})\$?(\d+)'


def payroll(values: Mapping[str, object], registry: Mapping[str, dict]) -> dict[str, AddressResult]:
    rules = {key: record for key, record in registry.items() if key.startswith(SHEET+'!')}
    resolved, pending = {}, set()

    def get(key):
        if key in resolved:
            return resolved[key].value
        if key in rules:
            evaluate(key)
            return resolved[key].value
        return values.get(key, CalculationError(ErrorCode.MISSING_INPUT, 'missing research dependency', key))

    def cell(col, row):
        return f'{SHEET}!{col}{row}'

    def arithmetic(value):
        if isinstance(value, CalculationError):
            return value
        return number(0 if value is None or value == '' else value)

    def evaluate(address):
        if address in resolved:
            return
        if address in pending:
            raise ValueError('cyclic payroll dependency')
        pending.add(address)
        formula = rules[address]['expanded_formula']
        deps = []
        def read(ref):
            deps.append(ref)
            return get(ref)
        cross = re.fullmatch(r"'План проекта'!"+CELL, formula)
        rate = re.fullmatch(CELL+r'/0\.87\*1\.302', formula)
        conditional = re.fullmatch(r'IF\(COUNTBLANK\('+CELL+r'\)>0,"",(.*)\)', formula)
        if cross:
            dep = f'План проекта!{cross[1]}{cross[2]}'
            value = read(dep)
        elif rate:
            dep = cell(rate[1], rate[2])
            a = arithmetic(read(dep))
            b = divide(a, .87) if not isinstance(a, CalculationError) else a
            value = binary(b, 1.302, 'multiply') if not isinstance(b, CalculationError) else b
        elif conditional:
            guard = cell(conditional[1], conditional[2])
            check = read(guard)
            body = conditional[3]
            if isinstance(check, CalculationError):
                value = CalculationError(ErrorCode.DEPENDENCY_ERROR, 'guard unavailable', guard)
            elif check is None or check == '':
                value = ''
            else:
                terms = body.split('+')
                product = re.fullmatch(CELL+r'\*'+CELL, body)
                single = re.fullmatch(CELL, body)
                if product:
                    refs = [cell(product[1], product[2]), cell(product[3], product[4])]
                    a, b = [arithmetic(read(ref)) for ref in refs]
                    value = binary(a, b, 'multiply') if not isinstance(a, CalculationError) and not isinstance(b, CalculationError) else next(x for x in (a, b) if isinstance(x, CalculationError))
                elif single:
                    raw = read(cell(single[1], single[2]))
                    value = 0.0 if raw is None else raw
                elif len(terms) > 1 and all(re.fullmatch(CELL, term) for term in terms):
                    value = 0.0
                    for term in terms:
                        part = re.fullmatch(CELL, term)
                        raw = arithmetic(read(cell(part[1], part[2])))
                        if isinstance(raw, CalculationError):
                            value = raw
                            break
                        value = binary(value, raw, 'add')
                        if isinstance(value, CalculationError):
                            break
                else:
                    value = CalculationError(ErrorCode.UNSUPPORTED_FORMULA, 'unrecognized payroll body', address)
        else:
            value = CalculationError(ErrorCode.UNSUPPORTED_FORMULA, 'unrecognized payroll formula', address)
        pending.remove(address)
        resolved[address] = AddressResult(address, f"F-{rules[address]['sheet_id']}-{rules[address]['shared_master'] or rules[address]['address']}", formula, value, tuple(deps))

    for address in sorted(rules):
        evaluate(address)
    return resolved
