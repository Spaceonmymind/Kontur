"""Generic calendar periods, not a claim about the workbook's unresolved time rules."""
import calendar
from dataclasses import dataclass
from datetime import date


def add_months(value: date, months: int) -> date:
    if not isinstance(value, date) or isinstance(months, bool) or not isinstance(months, int):
        raise ValueError('date and integer months required')
    index = value.year * 12 + value.month - 1 + months
    year, month = divmod(index, 12)
    if year < 1 or year > 9999:
        raise ValueError('date outside supported range')
    return date(year, month + 1, min(value.day, calendar.monthrange(year, month + 1)[1]))


@dataclass(frozen=True)
class Period:
    index: int  # zero based
    start: date
    end: date  # inclusive
    calendar_year: int
    project_year: int  # one based


def periods(start: date, count: int) -> tuple[Period, ...]:
    if not isinstance(start, date) or start.day != 1 or isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1200:
        raise ValueError('start must be first of month; count must be 1..1200')
    result = []
    for i in range(count):
        a, b = add_months(start, i), add_months(start, i + 1)
        result.append(Period(i, a, date.fromordinal(b.toordinal()-1), a.year, i // 12 + 1))
    return tuple(result)


def occurs(index: int, every: int, start_index: int = 0) -> bool:
    if any(isinstance(x, bool) or not isinstance(x, int) for x in (index, every, start_index)) or index < 0 or start_index < 0 or every <= 0:
        raise ValueError('nonnegative indexes and positive frequency required')
    return index >= start_index and (index - start_index) % every == 0
