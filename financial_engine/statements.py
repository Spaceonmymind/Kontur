"""Workbook-specific income and cash-flow rules; investment metrics are deferred."""

import re
from datetime import date, timedelta
from collections.abc import Mapping

from .errors import CalculationError, ErrorCode
from .investment import xirr
from .operational import AddressResult, column
from .primitives import binary, divide, npv, number, sum_range

SHEET = "ОФР + ОДДС"


def payback_match(series, address):
    """D55, exact MATCH on the reference array. Never skip engine failures."""
    for i, value in enumerate(series, 1):
        if isinstance(value, CalculationError):
            if value.code in {ErrorCode.INVALID_VALUE, ErrorCode.DIVISION_BY_ZERO} or (
                value.code in {ErrorCode.CALCULATION_ERROR, ErrorCode.NO_SOLUTION}
                and value.message in {"#REF!", "#N/A", "#NUM!"}
            ):
                continue
            return CalculationError(
                ErrorCode.UNCONFIRMED_METHODOLOGY, "unresolved MATCH dependency", address
            )
        if isinstance(value, (str, bool)) or (
            isinstance(value, (int, float)) and value > 1
        ):
            return float(i)
    return CalculationError(ErrorCode.NO_SOLUTION, "#N/A", address)


def statements_research(inputs: Mapping[str, object], registry: Mapping[str, dict]):
    rules = {k: v for k, v in registry.items() if k.startswith(SHEET + "!")}
    resolved, pending = {}, set()

    def get(key):
        if key in resolved:
            return resolved[key].value
        if key in rules:
            evaluate(key)
            return resolved[key].value
        return inputs.get(
            key,
            CalculationError(
                ErrorCode.MISSING_INPUT, "missing research dependency", key
            ),
        )

    def evaluate(address):
        if address in resolved:
            return
        if address in pending:
            raise ValueError("cyclic statement dependency")
        pending.add(address)
        record = rules[address]
        match = re.fullmatch(r"([A-Z]+)(\d+)", record["address"])
        col, row = match[1], int(match[2])
        idx = 0
        for ch in col:
            idx = idx * 26 + ord(ch) - 64
        j = idx - 4
        cost_col = column(idx + 1) if idx >= 4 else ""
        deps = []

        def read(sheet, cell):
            key = sheet + "!" + cell
            deps.append(key)
            return get(key)

        def n(value):
            if isinstance(value, CalculationError):
                return value
            return number(0 if value is None or value == "" else value)

        def op(a, b, method):
            a, b = n(a), n(b)
            if isinstance(a, CalculationError):
                return a
            if isinstance(b, CalculationError):
                return b
            return binary(a, b, method)

        def neg(value):
            value = n(value)
            return value if isinstance(value, CalculationError) else -value

        def aggregate(sheet, cells):
            return sum_range([read(sheet, cell) for cell in cells])

        def addition(sheet, cells):
            total = 0.0
            for cell in cells:
                total = op(total, read(sheet, cell), "add")
                if isinstance(total, CalculationError):
                    break
            return total

        if row in (4, 5):
            value = read("План проекта", column(4 + j) + ("9" if row == 4 else "10"))
        elif row in (45, 47):
            rowno = 44 if row == 45 else 46
            value = aggregate(SHEET, [column(4 + k) + str(rowno) for k in range(j + 1)])
        elif row == 46:
            value = aggregate(SHEET, [col + str(r) for r in (21, 22, 31, 32)])
        elif col == "D" and row in {53, 54, 55, 56, 57, 58}:
            if row == 53:
                rate = divide(read(SHEET, "D51"), 12)
                flows = [read(SHEET, column(4 + k) + "46") for k in range(60)]
                failure = next(
                    (v for v in flows if isinstance(v, CalculationError)), None
                )
                value = (
                    rate
                    if isinstance(rate, CalculationError)
                    else (failure if failure else npv(rate, flows))
                )
            elif row == 54:
                flows = [read(SHEET, column(4 + k) + "46") for k in range(60)]
                serials = [read(SHEET, column(4 + k) + "4") for k in range(60)]
                failure = next(
                    (v for v in flows + serials if isinstance(v, CalculationError)),
                    None,
                )
                if failure:
                    value = failure
                elif any(
                    not isinstance(v, (int, float))
                    or isinstance(v, bool)
                    or v < 61
                    or v >= 2958465
                    for v in serials
                ):
                    value = CalculationError(
                        ErrorCode.INVALID_VALUE, "unsupported XIRR date", address
                    )
                else:
                    dates = [
                        date(1899, 12, 30) + timedelta(days=int(s)) for s in serials
                    ]
                    value = xirr(flows, dates)
            elif row == 55:
                series = [read(SHEET, column(4 + k) + "47") for k in range(60)]
                value = payback_match(series, address)
            elif row == 58:
                value = aggregate(SHEET, [column(4 + k) + "46" for k in range(60)])
            elif row == 57:
                numerator = aggregate(SHEET, [column(4 + k) + "16" for k in range(60)])
                denominator = aggregate(
                    SHEET, [column(4 + k) + "35" for k in range(60)]
                )
                value = (
                    numerator
                    if isinstance(numerator, CalculationError)
                    else (
                        denominator
                        if isinstance(denominator, CalculationError)
                        else divide(numerator, denominator)
                    )
                )
            else:
                revenues = aggregate(SHEET, [column(4 + k) + "21" for k in range(60)])
                investments = aggregate(
                    SHEET, [column(4 + k) + "35" for k in range(60)]
                )
                difference = op(revenues, investments, "subtract")
                ratio = (
                    difference
                    if isinstance(difference, CalculationError)
                    else (
                        investments
                        if isinstance(investments, CalculationError)
                        else divide(difference, investments)
                    )
                )
                value = (
                    ratio if isinstance(ratio, CalculationError) else divide(ratio, 12)
                )
        elif row in {
            9,
            10,
            11,
            12,
            13,
            14,
            16,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            32,
            35,
            36,
            39,
            40,
            44,
        }:
            guard = read(SHEET, col + "4")
            if isinstance(guard, CalculationError):
                value = guard
            elif guard is None or guard == "":
                value = False if row == 39 else ""
            elif row == 9:
                tax = op(1, read("Финансирование и Налоги", col + "38"), "add")
                sales = read("Расходы и Выручка", cost_col + "51")
                value = (
                    tax
                    if isinstance(tax, CalculationError)
                    else (
                        sales
                        if isinstance(sales, CalculationError)
                        else divide(sales, tax)
                    )
                )
            elif row in (10, 11):
                mode = read("Финансирование и Налоги", col + "37")
                if isinstance(mode, CalculationError):
                    value = mode
                else:
                    denominator = 1.22 if mode == "ОСН" else 1.0
                    if row == 11:
                        expense = read("Расходы и Выручка", cost_col + "22")
                        part = (
                            expense
                            if isinstance(expense, CalculationError)
                            else divide(expense, denominator)
                        )
                        value = neg(part)
                    else:
                        rows = (9, 10, 11, 12, 16, 17, 18, 19, 23, 24, 25, 26, 27, 28)
                        costs = addition(
                            "Расходы и Выручка", [cost_col + str(r) for r in rows]
                        )
                        part = (
                            costs
                            if isinstance(costs, CalculationError)
                            else divide(costs, denominator)
                        )
                        for r in (13, 14, 15):
                            part = op(
                                part,
                                read("Расходы и Выручка", cost_col + str(r)),
                                "add",
                            )
                        value = neg(part)
            elif row in (12, 25, 40):
                period = n(read(SHEET, col + "5"))
                launch = n(read("План проекта", "H5"))
                failure = next(
                    (v for v in (period, launch) if isinstance(v, CalculationError)),
                    None,
                )
                value = (
                    failure
                    if failure
                    else (
                        0.0
                        if period < launch
                        else neg(
                            read(
                                "Финансирование и Налоги", "D23" if row == 40 else "D22"
                            )
                        )
                    )
                )
            elif row in (13, 44):
                rows = (9, 10, 11, 12) if row == 13 else (21, 22, 31, 32, 35, 39)
                value = addition(SHEET, [col + str(r) for r in rows])
            elif row in (14, 26, 27) or (row == 28 and j == 0):
                taxrow = 35 if row in (14, 26) else 34
                value = neg(read("Финансирование и Налоги", col + str(taxrow)))
            elif row in (16, 22, 35, 39):
                bounds = {16: (13, 14), 22: (23, 28), 35: (36, 38), 39: (40, 42)}[row]
                value = aggregate(
                    SHEET, [col + str(k) for k in range(bounds[0], bounds[1] + 1)]
                )
            elif row == 21:
                value = read("Расходы и Выручка", cost_col + "51")
            elif row == 23:
                value = neg(
                    addition(
                        "Расходы и Выручка",
                        [cost_col + str(k) for k in (9, 10, 11, 12, 15, 22, 23, 24)],
                    )
                )
            elif row == 24:
                value = neg(read("Расходы и Выручка", cost_col + "13"))
            elif row == 28:
                a = aggregate(
                    "Расходы и Выручка",
                    [cost_col + str(k) for k in (16, 17, 18, 19, 25, 26, 27, 28)],
                )
                value = neg(a)
            elif row == 32:
                value = neg(read("Финансирование и Налоги", col + "9"))
            elif row == 36:
                cash = n(read("Финансирование и Налоги", col + "12"))
                value = (
                    cash
                    if isinstance(cash, CalculationError)
                    else (-cash if cash < 0 else 0.0)
                )
        else:
            value = CalculationError(
                ErrorCode.UNSUPPORTED_FORMULA, "F-06.3 metric not implemented", address
            )
        pending.remove(address)
        resolved[address] = AddressResult(
            address,
            f"F-{record['sheet_id']}-{record['shared_master'] or record['address']}",
            record["expanded_formula"],
            value,
            tuple(deps),
        )

    for key in sorted(rules):
        evaluate(key)
    return resolved
