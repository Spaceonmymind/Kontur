"""Run the limited audited rule against a recalculated baseline; no parity claim."""
import argparse
import json
from pathlib import Path

from .execution import execute
from .extract_xlsx import extract
from .parity import Origin, Reference, report_cases
from .reference_rules import CAPEX_TOTAL
from .test_inputs import load_test_inputs


def run(root: Path, workbook: Path, excel_version: str):
    cases = json.loads((root / 'docs/audit/F-00.7_REFERENCE_TEST_CASES.json').read_text())['cases']
    previous = json.loads((root / 'docs/audit/F-00.7_COMPARISON_RESULTS.json').read_text())['comparisons']
    baseline_addresses = {f"{v['excel_sheet']}!{v['excel_address']}" for v in previous}
    addresses = set(baseline_addresses)
    target = 'Капитальные затраты!F15'
    addresses.update(CAPEX_TOTAL.dependencies)
    addresses.add(target)
    source = extract(workbook, sorted(addresses), 'EXCEL_RECALCULATED', excel_version)
    values = source['values']
    refs = {address: Reference(address, values[address]['value'],
                Origin.EXCEL_RECALCULATED if values[address]['cache_present'] else Origin.NOT_AVAILABLE,
                source['source_sha256']) for address in baseline_addresses | {target}}
    raw_inputs = {address: values[address]['value'] for address in CAPEX_TOTAL.dependencies}
    research = load_test_inputs({'case_id': 'CASE-01', 'origin': 'EXCEL_RECALCULATED', 'values': raw_inputs})
    # Deliberately separate audited-cell experiment; not the production input gate.
    result = execute((CAPEX_TOTAL,), research.values, 'KONTUR-IFTP-REFERENCE', '0.1.0-draft')
    actuals = {'CASE-01': {target: result.values['F-2-F15']}}
    reports = report_cases(cases, actuals, {'CASE-01': refs}, {('CASE-01', target): 0.0})
    return {'origin': Origin.EXCEL_RECALCULATED, 'source_sha256': source['source_sha256'],
            'excel_version': excel_version, 'financial_tolerance_approved': False,
            'comparison_note': 'Zero tolerance here is an exact technical comparison only.',
            'scenarios': [{'id': c['id'], 'input_description': c['inputs'],
                           'machine_inputs': 'PARTIAL_BASELINE_ONLY' if c['id'] == 'CASE-01' else 'NOT_AVAILABLE'}
                          for c in cases], 'cases': reports}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--excel-version', required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.workbook, args.excel_version), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
