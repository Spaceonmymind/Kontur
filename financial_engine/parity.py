"""Reference provenance and honest address-level comparison."""
from dataclasses import dataclass
from enum import StrEnum
import math


class Origin(StrEnum):
    XLSX_CACHED = 'XLSX_CACHED'
    EXCEL_RECALCULATED = 'EXCEL_RECALCULATED'
    ALTERNATIVE_ENGINE = 'ALTERNATIVE_ENGINE'
    INDEPENDENT_REFERENCE = 'INDEPENDENT_REFERENCE'
    NOT_AVAILABLE = 'NOT_AVAILABLE'


class Status(StrEnum):
    MATCH = 'MATCH'
    MISMATCH = 'MISMATCH'
    NOT_COMPARABLE = 'NOT_COMPARABLE'
    NOT_IMPLEMENTED = 'NOT_IMPLEMENTED'
    REFERENCE_UNAVAILABLE = 'REFERENCE_UNAVAILABLE'


@dataclass(frozen=True)
class Reference:
    address: str
    value: object
    origin: Origin
    source_sha256: str


def compare(actual, reference: Reference | None, *, implemented: bool, absolute_tolerance: float | None = None):
    if not implemented:
        return {'status': Status.NOT_IMPLEMENTED, 'absolute_difference': None, 'relative_difference': None}
    if reference is None or reference.origin == Origin.NOT_AVAILABLE:
        return {'status': Status.REFERENCE_UNAVAILABLE, 'absolute_difference': None, 'relative_difference': None}
    if (isinstance(actual, bool) or isinstance(reference.value, bool)
        or not isinstance(actual, (float, int)) or not isinstance(reference.value, (float, int))):
        return {'status': Status.NOT_COMPARABLE, 'absolute_difference': None, 'relative_difference': None}
    try:
        finite = math.isfinite(actual) and math.isfinite(reference.value)
    except (OverflowError, TypeError):
        finite = False
    if not finite:
        return {'status': Status.NOT_COMPARABLE, 'absolute_difference': None, 'relative_difference': None}
    absolute = abs(actual - reference.value)
    try:
        finite_difference = math.isfinite(absolute)
    except OverflowError:
        finite_difference = False
    if not finite_difference:
        return {'status': Status.NOT_COMPARABLE, 'absolute_difference': None, 'relative_difference': None}
    relative = absolute / abs(reference.value) if reference.value else None
    if relative is not None and not math.isfinite(relative):
        relative = None
    if absolute_tolerance is None:
        status = Status.NOT_COMPARABLE
    elif not math.isfinite(absolute_tolerance) or absolute_tolerance < 0:
        raise ValueError('invalid explicit tolerance')
    else:
        status = Status.MATCH if absolute <= absolute_tolerance else Status.MISMATCH
    return {'status': status, 'absolute_difference': absolute, 'relative_difference': relative}


def report_cases(cases, actuals, references, tolerances):
    """Produce explicit outcomes; missing addresses and scenarios are never reported as matches."""
    report = []
    for case in cases:
        case_id = case['id']
        expected = references.get(case_id, {})
        produced = actuals.get(case_id, {})
        addresses = sorted(set(expected) | set(produced))
        if not addresses:
            report.append({'case_id': case_id, 'address': None, 'status': Status.NOT_IMPLEMENTED})
            continue
        for address in addresses:
            ref = expected.get(address)
            result = compare(produced.get(address), ref, implemented=address in produced,
                             absolute_tolerance=tolerances.get((case_id, address)))
            report.append({'case_id': case_id, 'address': address,
                           'reference_origin': ref.origin if ref else Origin.NOT_AVAILABLE, **result})
    return report
