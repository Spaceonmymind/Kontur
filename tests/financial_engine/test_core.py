import json
import math
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from financial_engine.contract import ContractError, load_contract, validate_user_inputs
from financial_engine.errors import CalculationError, ErrorCode
from financial_engine.execution import Rule, execute
from financial_engine.parity import Origin, Reference, Status, compare
from financial_engine.primitives import choose, divide, excel_round, number, sum_range
from financial_engine.time_model import add_months, occurs, periods

ROOT = Path(__file__).resolve().parents[2]


def test_contract_and_guard():
    contract = load_contract(ROOT / 'docs/model')
    assert len(contract['parameters']['parameters']) == 972
    assert len({address for r in contract['formulas']['rules'] for address in r['applies_to']}) == 6674
    assert validate_user_inputs(contract, {}) == {}
    with pytest.raises(ContractError, match='UNCONFIRMED_PARAMETER'):
        validate_user_inputs(contract, {'P-1-H4': 60})
    with pytest.raises(ContractError, match='UNSUPPORTED_FORMULA'):
        validate_user_inputs(contract, {'Капитальные затраты!F15': 0})


def test_reject_modified_contract(tmp_path):
    model = ROOT / 'docs/model'
    for name in json.loads((ROOT / 'financial_engine/contract_hashes.json').read_text()):
        (tmp_path / name).write_bytes((model / name).read_bytes())
    (tmp_path / 'INPUT_POLICY.json').write_text('{}')
    with pytest.raises(ContractError, match='checksum'):
        load_contract(tmp_path)


def test_schema_standard_dialect():
    schema = json.loads((ROOT / 'docs/model/MODEL_CONTRACT.schema.json').read_text())
    assert schema['$schema'].endswith('2020-12/schema')
    Draft202012Validator.check_schema(schema)
    assert not Draft202012Validator(schema).is_valid({'manifest': {}})


def test_calendar_and_project_year():
    p = periods(date(2023, 10, 1), 14)
    assert p[0].index == 0 and p[0].calendar_year == 2023 and p[0].project_year == 1
    assert p[3].start == date(2024, 1, 1) and p[3].project_year == 1
    assert p[4].end == date(2024, 2, 29)
    assert p[12].start == date(2024, 10, 1) and p[12].project_year == 2
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert occurs(3, 3) and not occurs(2, 3)
    with pytest.raises(ValueError):
        periods(date(2024, 1, 2), 1)
    with pytest.raises(ValueError):
        occurs(1, 0)


@pytest.mark.parametrize('bad', [None, '1', True, float('inf'), float('nan'), 10**400])
def test_invalid_numeric(bad):
    assert isinstance(number(bad), CalculationError)


def test_primitives():
    assert divide(10, 2) == 5
    assert divide(1, 0).code == ErrorCode.DIVISION_BY_ZERO
    assert sum_range([1, None, '', '2', True, 2]) == 3
    error = CalculationError(ErrorCode.CALCULATION_ERROR, 'bad')
    assert sum_range([1, error]) == error
    assert excel_round(2.5, 0) == 3 and excel_round(-2.5, 0) == -3
    assert choose(True, lambda: 4, lambda: 1/0) == 4
    assert isinstance(choose('true', lambda: 1, lambda: 2), CalculationError)


def test_dag_order_trace_and_determinism():
    rules = (Rule('total', ('twice', 'one'), lambda a, b: a+b), Rule('twice', ('input',), lambda x: x*2))
    one = execute(rules, {'input': 3, 'one': 1}, 'synthetic', 'test')
    two = execute(tuple(reversed(rules)), {'input': 3, 'one': 1}, 'synthetic', 'test')
    assert one == two and one.values['total'] == 7
    assert [r['rule_id'] for r in one.trace] == ['twice', 'total']
    with pytest.raises(ValueError, match='cyclic'):
        execute((Rule('a', ('b',), lambda x: x), Rule('b', ('a',), lambda x: x)), {}, 'synthetic', 'test')
    with pytest.raises(ValueError, match='missing'):
        execute((Rule('a', ('missing',), lambda x: x),), {}, 'synthetic', 'test')


def test_error_propagation():
    result = execute((Rule('a', ('x',), lambda x: divide(x, 0)), Rule('b', ('a',), lambda x: x+1)), {'x': 1}, 'synthetic', 'test')
    assert result.values['a'].code == ErrorCode.DIVISION_BY_ZERO
    assert result.values['b'].code == ErrorCode.DEPENDENCY_ERROR
    assert result.trace[1]['status'] == 'DEPENDENCY_ERROR'


def test_parity_statuses():
    ref = Reference('sheet!A1', 10., Origin.EXCEL_RECALCULATED, 'sha256')
    assert compare(10., ref, implemented=False)['status'] == Status.NOT_IMPLEMENTED
    assert compare(10., None, implemented=True)['status'] == Status.REFERENCE_UNAVAILABLE
    assert compare(10., ref, implemented=True)['status'] == Status.NOT_COMPARABLE
    assert compare(10., ref, implemented=True, absolute_tolerance=0)['status'] == Status.MATCH
    assert compare(11., ref, implemented=True, absolute_tolerance=0)['status'] == Status.MISMATCH
    assert compare(math.inf, ref, implemented=True)['status'] == Status.NOT_COMPARABLE


def test_16_existing_cases_retained():
    cases = json.loads((ROOT / 'docs/audit/F-00.7_REFERENCE_TEST_CASES.json').read_text())['cases']
    assert len(cases) == 16
    assert all(compare(None, None, implemented=False)['status'] == Status.NOT_IMPLEMENTED for _ in cases)


def test_financial_primitives_are_explicit_and_provisional():
    from financial_engine.primitives import npv, xnpv

    assert npv(0.1, [110, 121]) == pytest.approx(200)
    assert npv(-1, [1]).code == ErrorCode.INVALID_VALUE
    assert npv(0, [1, None]).code == ErrorCode.MISSING_INPUT
    assert xnpv(0.1, [-100, 110], [date(2023, 1, 1), date(2024, 1, 1)]) == pytest.approx(0)
    assert xnpv(0.1, [1], []).code == ErrorCode.INVALID_VALUE


def test_audited_excel_sum_rule():
    from financial_engine.reference_rules import CAPEX_TOTAL

    sample = {address: value for address, value in zip(CAPEX_TOTAL.dependencies, [1., 2., 3., 4., 5., 6., 7., 8.], strict=True)}
    result = execute((CAPEX_TOTAL,), sample, 'KONTUR-IFTP-REFERENCE', '0.1.0-draft')
    assert result.values['F-2-F15'] == 36


def test_case_report_does_not_invent_results():
    from financial_engine.parity import report_cases

    cases = json.loads((ROOT / 'docs/audit/F-00.7_REFERENCE_TEST_CASES.json').read_text())['cases']
    ref = Reference('sheet!A1', 42., Origin.EXCEL_RECALCULATED, 'source-hash')
    reports = report_cases(cases, {'CASE-01': {'sheet!A1': 42.}}, {'CASE-01': {'sheet!A1': ref}}, {})
    assert len(reports) == 16
    assert reports[0]['status'] == Status.NOT_COMPARABLE
    assert all(r['status'] == Status.NOT_IMPLEMENTED for r in reports[1:])


def test_arithmetic_comparison_and_cumulative_errors():
    from financial_engine.primitives import binary, running_total

    assert binary(2, 3, 'add') == 5
    assert binary(2, 3, 'subtract') == -1
    assert binary(2, 3, 'multiply') == 6
    assert binary(2, 3, 'less') is True
    assert binary(2, 2, 'equal') is True
    assert binary(1e308, 1e308, 'multiply').code == ErrorCode.CALCULATION_ERROR
    assert binary(1, 2, 'unknown').code == ErrorCode.UNSUPPORTED_FORMULA
    values = running_total([1, 2, None, 4])
    assert values[:2] == (1, 3)
    assert values[2].code == ErrorCode.MISSING_INPUT
    assert values[3].code == ErrorCode.DEPENDENCY_ERROR


def test_isolated_import_has_no_service_or_network_dependencies():
    import ast
    import subprocess
    import sys

    forbidden = {'fastapi', 'redis', 'sqlalchemy', 'requests', 'httpx', 'socket', 'openai'}
    for path in (ROOT / 'financial_engine').glob('*.py'):
        tree = ast.parse(path.read_text())
        imports = [n.module.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
        imports += [a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert not forbidden.intersection(imports), path.name
    result = subprocess.run([sys.executable, '-I', '-c',
        f'import sys; sys.path.insert(0, {str(ROOT)!r}); from financial_engine.primitives import divide; print(divide(8,2))'],
        check=True, capture_output=True, text=True)
    assert result.stdout.strip() == '4.0'


def test_model_entrypoint_cannot_bypass_input_policy():
    from financial_engine.model import calculate

    contract = load_contract(ROOT / 'docs/model')
    output = calculate(contract, {})
    assert output.values == {} and len(output.unavailable) == 19
    with pytest.raises(ContractError, match='UNCONFIRMED_PARAMETER'):
        calculate(contract, {'P-1-H4': 60})


def test_source_workbook_hash_when_supplied(tmp_path):
    wrong = tmp_path / 'not_a_workbook.xlsx'
    wrong.write_bytes(b'wrong')
    with pytest.raises(ContractError, match='workbook checksum'):
        load_contract(ROOT / 'docs/model', wrong)
    source = ROOT / 'Финансовая_модель_для_курса_ИФТП_2 (5).xlsx'
    assert load_contract(ROOT / 'docs/model', source)['manifest']['model_id'] == 'KONTUR-IFTP-REFERENCE'


def test_nonfinite_inputs_do_not_become_financial_results():
    outcome = execute((Rule('out', ('x',), lambda x: x + 1),), {'x': math.inf}, 'synthetic', 'test')
    assert outcome.values['x'].code == ErrorCode.INVALID_VALUE
    assert outcome.values['out'].code == ErrorCode.DEPENDENCY_ERROR


def test_extract_xlsx_rejects_unproven_excel_origin(tmp_path):
    from financial_engine.extract_xlsx import extract

    with pytest.raises(ValueError, match='version'):
        extract(tmp_path / 'unused.xlsx', ['Sheet!A1'], 'EXCEL_RECALCULATED')
    with pytest.raises(ValueError, match='origin'):
        extract(tmp_path / 'unused.xlsx', ['Sheet!A1'], 'INDEPENDENT_REFERENCE')


def test_research_inputs_do_not_approve_model_inputs():
    from financial_engine.test_inputs import load_test_inputs

    fixture = load_test_inputs({'case_id': 'CASE-01', 'origin': 'SYNTHETIC', 'values': {'P-1-H4': 60}})
    assert fixture.values['P-1-H4'] == 60.0
    with pytest.raises(ValueError):
        load_test_inputs({'case_id': 'CASE-01', 'origin': 'SYNTHETIC', 'values': {'x': math.inf}})
    with pytest.raises(ContractError, match='UNCONFIRMED_PARAMETER'):
        validate_user_inputs(load_contract(ROOT / 'docs/model'), dict(fixture.values))
