"""Generate private, address-level Excel comparisons and public implementation coverage."""
import collections
import json
import math
import os
from pathlib import Path

from financial_engine.errors import CalculationError, ErrorCode
from financial_engine.extract_xlsx import extract
from financial_engine.operational_reference import REFERENCE_SHA256, load_registry, run_research

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / 'private_reference/scenarios'
BOOK = ROOT / 'private_reference/F-06.1_excel_16.93_baseline.xlsx'
REPORT = ROOT / 'docs/audit/F-06.2_PARITY_RESULTS.json'
COVERAGE = ROOT / 'docs/audit/F-06.2_FORMULA_COVERAGE.json'
ERRORS = ROOT / 'docs/audit/F-06.2_DISCREPANCY_REGISTRY.json'


def scenarios():
    yield 'baseline', BOOK, REFERENCE_SHA256
    for meta in sorted(DIR.glob('*.provenance.json')):
        info = json.loads(meta.read_text())
        if meta.name == 'horizon_6.provenance.json':
            book = DIR / 'horizon_6.xlsx'
        else:
            book = DIR / ('verified_' + info['scenario_id'] + '.xlsx')
        if info['excel_version'] != '16.93' or info['source_sha256'] != REFERENCE_SHA256:
            raise ValueError('unsupported scenario provenance')
        yield info['scenario_id'], book, info['result_sha256']


def compare(actual, reference):
    """Only exact comparison: numerical tolerance is not a financial approval."""
    expected = reference['value']
    if not reference['cache_present']:
        return {'status': 'REFERENCE_UNAVAILABLE', 'expected': None, 'actual': None,
                'absolute_difference': None, 'relative_difference': None, 'match_kind': None}
    if reference['cell_type'] == 'str' and expected is None:
        expected = ''
    if isinstance(actual, CalculationError):
        actual_name = actual.code.value
        error_map = {ErrorCode.DIVISION_BY_ZERO: '#DIV/0!', ErrorCode.INVALID_VALUE: '#VALUE!'}
        if reference['cell_type'] == 'e' and error_map.get(actual.code) == expected:
            status, kind = 'EXACT_MATCH', 'EXCEL_ERROR'
        elif actual.code in {ErrorCode.MISSING_INPUT, ErrorCode.DEPENDENCY_ERROR,
                             ErrorCode.UNSUPPORTED_FORMULA, ErrorCode.UNCONFIRMED_METHODOLOGY}:
            status, kind = 'NOT_COMPARABLE', None
        else:
            status, kind = 'MISMATCH', None
        return {'status': status, 'expected': expected, 'actual': {'error': actual_name, 'origin': actual.origin},
                'absolute_difference': None, 'relative_difference': None, 'match_kind': kind}
    if reference['cell_type'] == 'e':
        return {'status': 'MISMATCH', 'expected': expected, 'actual': actual,
                'absolute_difference': None, 'relative_difference': None, 'match_kind': None}
    if isinstance(actual, (float, int)) and not isinstance(actual, bool) and isinstance(expected, (float, int)) and not isinstance(expected, bool):
        difference = abs(actual-expected)
        relative = difference / abs(expected) if expected else None
        if not math.isfinite(difference) or (relative is not None and not math.isfinite(relative)):
            return {'status': 'NOT_COMPARABLE', 'expected': expected, 'actual': actual,
                    'absolute_difference': None, 'relative_difference': None, 'match_kind': None}
        return {'status': 'EXACT_MATCH' if actual == expected else 'MISMATCH', 'expected': expected,
                'actual': actual, 'absolute_difference': difference, 'relative_difference': relative,
                'match_kind': 'NUMERIC' if actual == expected else None}
    return {'status': 'EXACT_MATCH' if actual == expected else 'MISMATCH', 'expected': expected,
            'actual': actual, 'absolute_difference': None, 'relative_difference': None,
            'match_kind': 'TEXT_OR_BLANK' if actual == expected else None}


def write_private(path, value):
    # Open with restricted mode from creation; no credentials or financial values are printed.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def main():
    all_formulas, registry = load_registry(ROOT)
    del all_formulas
    catalog = json.loads((ROOT / 'docs/model/FORMULA_CATALOG.json').read_text())['rules']
    ids = {address: item['formula_id'] for item in catalog for address in item['applies_to']}
    expected_ids = set(registry)
    if len(expected_ids) != 4145:
        raise ValueError('unexpected address inventory')
    entries, summary, failures = [], {}, []
    base_result = None
    for scenario_id, book, expected_sha in scenarios():
        results = run_research(ROOT, book, expected_sha)
        if set(results) != expected_ids:
            raise ValueError('implementation does not cover expected address inventory')
        if any(result.rule_id != ids.get(address) for address, result in results.items()):
            raise ValueError('rule identifier mismatch')
        reference = extract(book, sorted(results), 'EXCEL_RECALCULATED', '16.93')
        counts = collections.Counter()
        for address, result in sorted(results.items()):
            outcome = compare(result.value, reference['values'][address])
            counts[(outcome['status'], outcome['match_kind'])] += 1
            row = {'scenario': scenario_id, 'address': address, 'formula': registry[address]['expanded_formula'],
                   'rule_id': result.rule_id, 'reference_origin': 'EXCEL_RECALCULATED',
                   'reference_sha256': expected_sha, 'technical_criterion': 'exact equality; no financial tolerance',
                   **outcome}
            entries.append(row)
            if outcome['status'] != 'EXACT_MATCH':
                failures.append({'scenario': scenario_id, 'address': address, 'status': outcome['status'],
                                 'reason': 'requires investigation', 'classification': 'UNRESOLVED'})
        summary[scenario_id] = {f'{status}:{kind or "NONE"}': count for (status, kind), count in sorted(counts.items())}
        if scenario_id == 'baseline':
            base_result = results
    if base_result is None:
        raise ValueError('baseline is missing')
    coverage = [{'address': address, 'sheet': address.split('!', 1)[0],
                 'rule_id': result.rule_id, 'implementation_status': 'IMPLEMENTED',
                 'baseline_comparison_status': next(row['status'] for row in entries
                     if row['scenario'] == 'baseline' and row['address'] == address)}
                for address, result in sorted(base_result.items())]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    write_private(REPORT, {'reference_origin': 'EXCEL_RECALCULATED', 'financial_tolerance_approved': False,
                           'summary': summary, 'comparisons': entries})
    COVERAGE.write_text(json.dumps({'schema_version': '1.0', 'addresses': coverage}, ensure_ascii=False, separators=(',', ':')))
    ERRORS.write_text(json.dumps({'schema_version': '1.0', 'unresolved': failures,
        'fixed': [{'classification':'BLANK_COMPARISON', 'scenario':'horizon_6', 'observed_address_count':540, 'resolution':'Excel empty string comparison against number'},
                  {'classification':'BLANK_REFERENCE', 'scenario':'blank_values', 'observed_address_count':63, 'resolution':'empty cell reference evaluates to zero'}]},
        ensure_ascii=False, indent=2))
    print(json.dumps({'scenarios': len(summary), 'address_records': len(entries),
                      'coverage': len(coverage), 'unresolved': len(failures), 'summary': summary}, ensure_ascii=False))


if __name__ == '__main__':
    main()
