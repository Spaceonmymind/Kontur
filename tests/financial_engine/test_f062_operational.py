"""Research-only checks; scenario values do not become authorized user parameters."""
from datetime import date
from pathlib import Path

import pytest

from financial_engine.errors import CalculationError, ErrorCode
from financial_engine.extract_xlsx import extract
from financial_engine.operational import capex, project_plan

ROOT = Path(__file__).resolve().parents[2]
BOOK = ROOT / 'private_reference/F-06.1_excel_16.93_baseline.xlsx'
SHEET = 'Капитальные затраты'


def expected_and_inputs():
    if not BOOK.exists():
        pytest.skip('protected Excel reference required')
    inputs = ['План проекта!H4', 'План проекта!D9', 'План проекта!D10']
    inputs += [f'{SHEET}!{c}{r}' for r in range(7, 15) for c in 'CDE']
    source = extract(BOOK, inputs, 'EXCEL_RECALCULATED', '16.93')
    assert source['source_sha256'] == 'ef0c1b87166cbf2e95ae1064509b30ac0f10c6fbeb8c9241d777ea082dc06e95'
    values = {k: v['value'] for k, v in source['values'].items()}
    result = {**project_plan(values), **capex(values)}
    reference = extract(BOOK, list(result), 'EXCEL_RECALCULATED', '16.93')['values']
    return values, result, reference


def test_136_excel_addresses_base():
    _, result, reference = expected_and_inputs()
    assert len(result) == 136
    for address, item in result.items():
        expected = reference[address]
        if item.value == '' and expected['value'] is None:
            continue
        assert item.value == expected['value'], address
        assert item.rule_id and item.dependencies


def test_project_time_boundaries():
    origin = (date(2023, 10, 1) - date(1899, 12, 30)).days
    items = project_plan({'План проекта!H4': 6, 'План проекта!D9': origin, 'План проекта!D10': 1})
    assert items['План проекта!E9'].value == (date(2023, 11, 1)-date(1899, 12, 30)).days
    assert items['План проекта!I9'].value == (date(2024, 3, 1)-date(1899, 12, 30)).days
    assert items['План проекта!J9'].value == ''
    assert items['План проекта!J10'].value == ''


def test_capex_zero_blank_and_errors():
    values = {f'{SHEET}!{c}{r}': 1 for r in range(7, 15) for c in 'CDE'}
    values[f'{SHEET}!C7'] = 0
    values[f'{SHEET}!C8'] = None
    values[f'{SHEET}!E9'] = 0
    rows = capex(values)
    assert rows[f'{SHEET}!F7'].value == 0
    assert rows[f'{SHEET}!F8'].value == 0
    assert rows[f'{SHEET}!G9'].value.code == ErrorCode.DIVISION_BY_ZERO
    assert isinstance(rows[f'{SHEET}!G15'].value, CalculationError)
    del values[f'{SHEET}!C10']
    assert capex(values)[f'{SHEET}!F10'].value.code == ErrorCode.MISSING_INPUT


def test_payroll_all_formula_cells_against_excel():
    from financial_engine.operational_reference import run_baseline

    if not BOOK.exists():
        pytest.skip('protected Excel reference required')
    result = run_baseline(ROOT, BOOK)
    payroll = {k: v for k, v in result.items() if k.startswith('ФОТ!')}
    assert len(payroll) == 2329
    reference = extract(BOOK, list(payroll), 'EXCEL_RECALCULATED', '16.93')['values']
    for address, item in payroll.items():
        expected = reference[address]
        if item.value == '' and expected['value'] is None and expected['cell_type'] == 'str':
            continue
        assert item.value == expected['value'], address
        assert item.rule_id and item.dependencies


def test_operating_all_formula_cells_against_excel():
    from financial_engine.operational_reference import run_baseline

    if not BOOK.exists():
        pytest.skip('protected Excel reference required')
    result = run_baseline(ROOT, BOOK)
    selected = {k: v for k, v in result.items() if k.startswith('Расходы и Выручка!')}
    assert len(selected) == 1680
    reference = extract(BOOK, list(selected), 'EXCEL_RECALCULATED', '16.93')['values']
    for address, item in selected.items():
        expected = reference[address]
        if item.value == '' and expected['value'] is None and expected['cell_type'] == 'str':
            continue
        assert item.value == expected['value'], address
        assert item.rule_id and item.dependencies


def test_unsupported_horizon_is_not_silently_truncated():
    p = project_plan({'План проекта!H4': 61, 'План проекта!D9': 45000, 'План проекта!D10': 1})
    assert p['План проекта!E9'].value.code == ErrorCode.INVALID_VALUE


SCENARIOS = [
    'horizon_6', 'payroll_change', 'periodic_costs', 'three_products', 'start_october',
    'zero_values', 'blank_values', 'staff_months', 'capex_zero_life', 'product_2_only',
    'product_3_only', 'invalid_text', 'horizon_zero', 'start_midmonth',
    'capex_all_zero', 'start_july_2027', 'zero_revenue_only',
]


def load_scenario(name):
    import json
    import hashlib
    from financial_engine.operational_reference import REFERENCE_SHA256, load_registry, run_research

    prefix = 'horizon_6' if name == 'horizon_6' else 'verified_'+name
    meta_path = ROOT / f'private_reference/scenarios/{prefix}.provenance.json'
    workbook = ROOT / f'private_reference/scenarios/{prefix}.xlsx'
    if not meta_path.is_file() or not workbook.is_file():
        pytest.skip(f'protected reference scenario {name} unavailable')
    metadata = json.loads(meta_path.read_text())
    assert hashlib.sha256(workbook.read_bytes()).hexdigest() == metadata['result_sha256']
    assert metadata['excel_version'] == '16.93'
    assert metadata['source_sha256'] == REFERENCE_SHA256
    edits = metadata['edits']
    edit_addresses = [e['sheet']+'!'+e['cell'] for e in edits]
    formula_cells, _ = load_registry(ROOT)
    assert not set(edit_addresses) & formula_cells
    actual_edits = extract(workbook, edit_addresses, 'EXCEL_RECALCULATED', '16.93')['values']
    for edit, address in zip(edits, edit_addresses, strict=True):
        assert actual_edits[address]['value'] == edit['test_value'], address
    outputs = run_research(ROOT, workbook, metadata['result_sha256'])
    return workbook, outputs


@pytest.mark.parametrize('name', SCENARIOS)
def test_recalculated_control_scenario_matches_addresses(name):
    from scripts.financial.f062_verify import compare

    workbook, result = load_scenario(name)
    assert len(result) == 4145
    reference = extract(workbook, list(result), 'EXCEL_RECALCULATED', '16.93')['values']
    mismatches = [(address, compare(item.value, reference[address])['status'])
                  for address, item in result.items()
                  if compare(item.value, reference[address])['status'] != 'EXACT_MATCH']
    assert mismatches == []


def test_periodic_costs_and_all_three_product_rows():
    _, periodic = load_scenario('periodic_costs')
    p = lambda cell: periodic['Расходы и Выручка!'+cell].value  # noqa: E731
    assert p('F18') == 0 and p('G18') == 1200 and p('H18') == 0
    assert p('G26') == 0 and p('H26') > 0 and p('H27') > 0
    assert p('P12') == 120000 and p('P28') > 0
    _, products = load_scenario('three_products')
    value = lambda cell: products['Расходы и Выручка!'+cell].value  # noqa: E731
    assert value('F43') == 70000 and value('F44') == 500 and value('F45') == 250
    assert value('F47') > 0 and value('F48') == 300000 and value('F49') == 100000
    assert value('F51') == value('F47') + value('F48') + value('F49')


def test_payroll_monthly_changes_and_error_propagation():
    _, staff = load_scenario('staff_months')
    assert staff['ФОТ!H18'].value > 0 and staff['ФОТ!I18'].value == 0
    assert staff['ФОТ!Z18'].value > 0
    _, zero = load_scenario('capex_zero_life')
    assert zero['Капитальные затраты!G7'].value.code == ErrorCode.DIVISION_BY_ZERO
    assert zero['Капитальные затраты!G15'].value.code == ErrorCode.DIVISION_BY_ZERO
    assert zero['Расходы и Выручка!E14'].value.code == ErrorCode.DIVISION_BY_ZERO


def test_integrated_model_is_deterministic_and_future_is_explicit():
    from financial_engine.operational_model import run_operational_research
    from financial_engine.operational_reference import load_registry, run_baseline

    _, registry = load_registry(ROOT)
    empty = run_operational_research({}, registry)
    assert empty.production_approved is False
    assert len(empty.addresses) == 4145
    assert set(empty.future_subsystems) == {'financing', 'tax', 'income_statement', 'cash_flow', 'investment_metrics'}
    assert all(value.code == ErrorCode.UNCONFIRMED_METHODOLOGY for value in empty.future_subsystems.values())
    if not BOOK.exists():
        pytest.skip('protected Excel reference required')
    assert run_baseline(ROOT, BOOK) == run_baseline(ROOT, BOOK)


def test_missing_horizon_preserves_missing_input_error():
    p = project_plan({'План проекта!D9': 45000, 'План проекта!D10': 1})
    assert p['План проекта!E9'].value.code == ErrorCode.MISSING_INPUT


def test_excel_error_inputs_are_not_coerced_to_text_or_zero():
    from financial_engine.operational_reference import input_value

    div_error = input_value('Капитальные затраты!C7', {'cell_type': 'e', 'value': '#DIV/0!'})
    values = {f'{SHEET}!{c}{r}': 1 for r in range(7, 15) for c in 'CDE'}
    values[f'{SHEET}!C7'] = div_error
    rows = capex(values)
    assert rows[f'{SHEET}!F7'].value.code == ErrorCode.DIVISION_BY_ZERO
    assert rows[f'{SHEET}!G7'].value.code == ErrorCode.DIVISION_BY_ZERO
    assert rows[f'{SHEET}!F15'].value.code == ErrorCode.DIVISION_BY_ZERO
    unknown = input_value('x', {'cell_type': 'e', 'value': '#N/A'})
    assert unknown.code == ErrorCode.CALCULATION_ERROR and unknown.message == '#N/A'
