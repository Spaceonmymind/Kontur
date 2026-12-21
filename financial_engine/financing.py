"""Workbook-specific funding primitives; unimplemented rows remain explicit."""

from collections.abc import Mapping
from datetime import date, timedelta

from .errors import CalculationError, ErrorCode
from .operational import AddressResult, column
from .primitives import binary, divide, number, sum_range

SHEET = "Финансирование и Налоги"


def funding_prefix_before_positive(values):
    """D14: sum before first strictly positive item; if none, sum entire range.

    Array comparison ranks text (including formula "") and logical cells
    above numbers. A genuinely empty reference compares as zero.
    """
    previous = []
    for value in values:
        if isinstance(value, CalculationError):
            return value
        if isinstance(value, (str, bool)):
            return sum_range(previous)
        if value is None:
            previous.append(value)
            continue
        n = number(value)
        if isinstance(n, CalculationError):
            return n
        if n > 0:
            return sum_range(previous)
        previous.append(n)
    return sum_range(previous)


def reference_tax_regime_and_rate(ytd, mode):
    """Rules D37/D38 from the workbook, not current tax law."""
    ytd = number(ytd)
    if isinstance(ytd, CalculationError):
        return ytd
    regime = (0.0 if mode is None else mode) if ytd < 518850000 else "ОСН"
    rate = (
        0.22
        if mode == "ОСН" or ytd > 518850000
        else (0.07 if ytd > 28825000 else (0.05 if ytd > 20000000 else 0.0))
    )
    return regime, rate


def financing_research(inputs: Mapping[str, object], registry: Mapping[str, dict], *, separate_cash=False):
    """Partial research implementation; no Excel cached formula values are inputs."""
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
            raise ValueError("cyclic financing dependency")
        pending.add(address)
        record = rules[address]
        import re

        parsed = re.fullmatch(r"([A-Z]+)(\d+)", record["address"])
        col, row = parsed[1], int(parsed[2])
        idx = 0
        for char in col:
            idx = idx * 26 + ord(char) - 64
        j = idx - 4
        deps = []

        def read(sheet, cell):
            key = sheet + "!" + cell
            deps.append(key)
            return get(key)

        def calc_number(value):
            if isinstance(value, CalculationError):
                return value
            return number(0 if value is None or value == "" else value)

        def op(a, b, method):
            a, b = calc_number(a), calc_number(b)
            if isinstance(a, CalculationError):
                return a
            if isinstance(b, CalculationError):
                return b
            return binary(a, b, method)

        def values(rowno, count):
            return [read(SHEET, column(4 + n) + str(rowno)) for n in range(count)]

        if row in (4, 5):
            value = read("План проекта", column(4 + j) + ("9" if row == 4 else "10"))
        elif row == 14 and col == "D":
            value = funding_prefix_before_positive(values(12, 60))
        elif row in (21, 22, 23) and col == "D":
            if row == 21:
                value = op(read(SHEET, "D22"), read(SHEET, "D23"), "add")
            else:
                horizon = calc_number(read("План проекта", "H4"))
                launch = calc_number(read("План проекта", "H5"))
                failure = next(
                    (v for v in (horizon, launch) if isinstance(v, CalculationError)),
                    None,
                )
                if failure:
                    value = failure
                else:
                    divisor = horizon - launch + 1
                    if row == 22:
                        series = values(19, 60)
                        failure = next(
                            (v for v in series if isinstance(v, CalculationError)), None
                        )
                        nums = [
                            v
                            for v in series
                            if isinstance(v, (int, float)) and not isinstance(v, bool)
                        ]
                        value = (
                            failure
                            if failure
                            else divide(max(nums) if nums else 0, divisor)
                        )
                    else:
                        source = calc_number(read(SHEET, "D14"))
                        value = (
                            source
                            if isinstance(source, CalculationError)
                            else divide(-source, divisor)
                        )
        elif row in (37, 38):
            mode = read(SHEET, "D27")
            if isinstance(mode, CalculationError):
                value = mode
            elif row == 38 and mode == "ОСН":
                value = 0.22
            else:
                current_date = read(SHEET, col + "4")
                if isinstance(current_date, CalculationError):
                    value = current_date
                elif current_date in (None, ""):
                    value = 0.0 if row == 38 else (0.0 if mode is None else mode)
                else:
                    serial = calc_number(current_date)
                    if (
                        isinstance(serial, CalculationError)
                        or serial < 61
                        or serial >= 2958465
                    ):
                        value = CalculationError(
                            ErrorCode.INVALID_VALUE, "unsupported Excel date", col + "4"
                        )
                    else:
                        day = date(1899, 12, 30) + timedelta(days=int(serial))
                        year_start = float(
                            (date(day.year, 1, 1) - date(1899, 12, 30)).days
                        )
                        revenue = []
                        for k in range(60):
                            expense_col = column(5 + k)
                            entry_date = read("Расходы и Выручка", expense_col + "4")
                            if isinstance(entry_date, CalculationError):
                                # SUMIFS criteria errors need additional Excel research.
                                revenue.append(entry_date)
                            elif (
                                isinstance(entry_date, (float, int))
                                and not isinstance(entry_date, bool)
                                and year_start <= entry_date <= serial
                            ):
                                revenue.append(
                                    read("Расходы и Выручка", expense_col + "51")
                                )
                        ytd = sum_range(revenue)
                        if isinstance(ytd, CalculationError):
                            value = ytd
                        else:
                            result = reference_tax_regime_and_rate(ytd, mode)
                            value = (
                                result
                                if isinstance(result, CalculationError)
                                else result[0 if row == 37 else 1]
                            )
        elif row in (9, 10, 11, 12, 17, 18, 19, 30, 31, 32):
            if row == 9 and j == 0:
                value = read("Капитальные затраты", "F15")
            else:
                guard_col = column(idx - 1) if row == 19 and j > 0 else col
                guard = read(SHEET, guard_col + "4")
                if isinstance(guard, CalculationError):
                    value = guard
                elif guard is None or guard == "":
                    value = ""
                elif row == 9:
                    period = calc_number(read(SHEET, col + "5"))
                    if isinstance(period, CalculationError):
                        value = period
                    else:
                        terms = []
                        for k in range(7, 15):
                            length = calc_number(
                                read("Капитальные затраты", "E" + str(k))
                            )
                            if isinstance(length, CalculationError):
                                terms.append(length)
                            elif length == 0:
                                terms.append(
                                    CalculationError(
                                        ErrorCode.DIVISION_BY_ZERO,
                                        "MOD divisor is zero",
                                    )
                                )
                            elif period % length == 0:
                                terms.append(read("Капитальные затраты", "F" + str(k)))
                            else:
                                terms.append(0.0)
                        value = sum_range(terms)
                elif row in (10, 11):
                    revenue = read(
                        "Расходы и Выручка",
                        column(idx + 1) + ("31" if row == 10 else "51"),
                    )
                    value = (
                        op(
                            revenue,
                            read("Расходы и Выручка", column(idx + 1) + "14"),
                            "subtract",
                        )
                        if row == 10
                        else revenue
                    )
                elif row == 12:
                    value = op(
                        op(
                            (read("ОФР + ОДДС", col + "21") if separate_cash else read(SHEET, col + "11")),
                            read(SHEET, col + "10"), "subtract"
                        ),
                        read(SHEET, col + "9"),
                        "subtract",
                    )
                elif row == 17:
                    series = values(12, j + 1)
                    failure = next(
                        (v for v in series if isinstance(v, CalculationError)), None
                    )
                    if failure:
                        value = failure
                    elif not any(
                        isinstance(v, (float, int))
                        and not isinstance(v, bool)
                        and v > 0
                        for v in series
                    ):
                        total = sum_range(series)
                        value = (
                            -total if not isinstance(total, CalculationError) else total
                        )
                    else:
                        prev = read(SHEET, column(idx - 1) + "17")
                        total = calc_number(read(SHEET, "D14"))
                        h = calc_number(read("План проекта", "H4"))
                        start = calc_number(read("План проекта", "H5"))
                        failure = next(
                            (
                                v
                                for v in (prev, total, h, start)
                                if isinstance(v, CalculationError)
                            ),
                            None,
                        )
                        if failure:
                            value = failure
                        else:
                            repayment = divide(-total, h - start + 1)
                            value = (
                                repayment
                                if isinstance(repayment, CalculationError)
                                else op(prev, repayment, "subtract")
                            )
                elif row == 18:
                    interest = op(
                        read(SHEET, col + "17"), read(SHEET, "D15"), "multiply"
                    )
                    value = (
                        interest
                        if isinstance(interest, CalculationError)
                        else divide(interest, 12)
                    )
                elif row == 19 and j == 0:
                    value = read(SHEET, col + "18")
                elif row == 19:
                    prev = read(SHEET, column(idx - 1) + "19")
                    prevdate = read(SHEET, column(idx - 1) + "4")
                    if isinstance(prevdate, CalculationError):
                        value = prevdate
                    elif prevdate is None or prevdate == "":
                        value = ""
                    else:
                        period, launch = (
                            calc_number(read(SHEET, col + "5")),
                            calc_number(read("План проекта", "H5")),
                        )
                        failure = next(
                            (
                                v
                                for v in (period, launch)
                                if isinstance(v, CalculationError)
                            ),
                            None,
                        )
                        if failure:
                            value = failure
                        elif period < launch:
                            interest = op(prev, read(SHEET, "D15"), "multiply")
                            interest = (
                                interest
                                if isinstance(interest, CalculationError)
                                else divide(interest, 12)
                            )
                            value = op(
                                op(prev, interest, "add"),
                                read(SHEET, col + "18"),
                                "add",
                            )
                        else:
                            value = op(prev, read(SHEET, col + "18"), "add")
                elif row in (30, 31):
                    raw = read(SHEET, col + ("9" if row == 30 else "11"))
                    value = (
                        raw if isinstance(raw, CalculationError) else divide(raw, 122)
                    )
                    value = (
                        value
                        if isinstance(value, CalculationError)
                        else op(value, 22, "multiply")
                    )
                else:
                    a, b, current = (
                        sum_range(values(30, j + 1)),
                        sum_range(values(31, j + 1)),
                        read(SHEET, col + "31"),
                    )
                    failure = next(
                        (v for v in (a, b, current) if isinstance(v, CalculationError)),
                        None,
                    )
                    if failure:
                        value = failure
                    else:
                        delta = a - b
                        value = (
                            0.0
                            if delta > 0
                            else (
                                -delta
                                if delta + current > 0
                                else current - read(SHEET, col + "30")
                            )
                        )
        else:
            value = CalculationError(
                ErrorCode.UNSUPPORTED_FORMULA, "F-06.3 rule not implemented", address
            )
        if separate_cash and row == 12:
            record = dict(record, expanded_formula=f"IFTP-2: receipts - {col}10 - {col}9")
        pending.remove(address)
        resolved[address] = AddressResult(
            address,
            f"F-{record['sheet_id']}-{record['shared_master'] or record['address']}",
            record["expanded_formula"],
            value,
            tuple(deps),
        )

    for address in sorted(rules):
        evaluate(address)
    return resolved


def financing_tax_tail(inputs: Mapping[str, object], registry: Mapping[str, dict]):
    """The two workbook tax rows; upstream statements and rates must already exist."""
    results = {}

    def get(key):
        return inputs.get(
            key,
            CalculationError(
                ErrorCode.MISSING_INPUT, "missing research dependency", key
            ),
        )

    def n(value):
        return (
            value
            if isinstance(value, CalculationError)
            else number(0 if value is None or value == "" else value)
        )

    def op(a, b, method):
        a, b = n(a), n(b)
        if isinstance(a, CalculationError):
            return a
        if isinstance(b, CalculationError):
            return b
        return binary(a, b, method)

    for key, record in registry.items():
        if not key.startswith(SHEET + "!"):
            continue
        import re

        part = re.fullmatch(r"([A-Z]+)(\d+)", record["address"])
        col, row = part[1], int(part[2])
        if row not in (34, 35):
            continue
        idx = 0
        for char in col:
            idx = idx * 26 + ord(char) - 64
        expense_col = column(idx + 1)
        deps = []

        def read(sheet, cell):
            addr = sheet + "!" + cell
            deps.append(addr)
            return get(addr)

        if row == 34:
            revenue = read("Расходы и Выручка", expense_col + "51")
            cost_cells = [
                expense_col + str(k)
                for k in (*range(9, 13), *range(16, 20), *range(22, 29))
            ]
            costs = sum_range(
                [read("Расходы и Выручка", cell) for cell in cost_cells]
                + [read(SHEET, col + "9")]
            )
            margin = (
                CalculationError(ErrorCode.INVALID_VALUE, "#VALUE!", expense_col + "51")
                if revenue == ""
                else op(revenue, costs, "subtract")
            )
            if isinstance(margin, CalculationError):
                value = margin
            elif margin < 0:
                value = 0.0
            else:
                rate = n(read(SHEET, col + "38"))
                if isinstance(rate, CalculationError):
                    value = rate
                else:
                    basis = revenue if rate in (0.05, 0.07) else margin
                    part = divide(basis, 1 + rate)
                    value = (
                        part
                        if isinstance(part, CalculationError)
                        else op(part, rate, "multiply")
                    )
        else:
            guard = read(SHEET, col + "4")
            if isinstance(guard, CalculationError):
                value = guard
            elif guard is None or guard == "":
                value = ""
            else:
                mode = read(SHEET, col + "37")
                if isinstance(mode, CalculationError):
                    value = mode
                elif mode == "ОСН":
                    profit = n(read("ОФР + ОДДС", col + "13"))
                    value = (
                        profit
                        if isinstance(profit, CalculationError)
                        else (0.0 if profit < 0 else op(profit, 0.25, "multiply"))
                    )
                else:
                    selected = read(SHEET, "D27")
                    if isinstance(selected, CalculationError):
                        value = selected
                    elif selected == "УСН доходы":
                        value = op(read("ОФР + ОДДС", col + "9"), 0.06, "multiply")
                    else:
                        profit = n(read("ОФР + ОДДС", col + "13"))
                        value = (
                            profit
                            if isinstance(profit, CalculationError)
                            else (0.0 if profit < 0 else op(profit, 0.15, "multiply"))
                        )
        results[key] = AddressResult(
            key,
            f"F-{record['sheet_id']}-{record['shared_master'] or record['address']}",
            record["expanded_formula"],
            value,
            tuple(deps),
        )
    return results
