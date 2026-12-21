"""Research-only adapter for the protected recalculated baseline and formula registry."""
import hashlib
import json
from pathlib import Path

from .errors import CalculationError, ErrorCode
from .extract_xlsx import extract
from .operating_costs import expand_ref
from .operational_model import run_operational_research

REFERENCE_SHA256 = 'ef0c1b87166cbf2e95ae1064509b30ac0f10c6fbeb8c9241d777ea082dc06e95'


def load_registry(root: Path):
    all_formulas, selected = set(), {}
    path = root / 'docs/audit/F-00.4_FORMULA_REGISTRY.jsonl'
    if hashlib.sha256(path.read_bytes()).hexdigest() != 'c71eac284ac0922b0d872bd654e739a8ae9585364688c17eef773b94045b5663':
        raise ValueError('formula registry checksum mismatch')
    with path.open() as stream:
        for line in stream:
            record = json.loads(line)
            address = record['cell_id']
            all_formulas.add(address)
            if record['sheet_id'] in {'1', '2', '3', '4'}:
                selected[address] = record
    return all_formulas, selected


def run_research(root: Path, workbook: Path, expected_sha256: str, excel_version='16.93'):
    if hashlib.sha256(workbook.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError('recalculated reference hash mismatch')
    all_formulas, records = load_registry(root)
    selected = {k: v for k, v in records.items() if k.startswith(('ФОТ!', 'Расходы и Выручка!'))}
    sources = {'План проекта!H4', 'План проекта!D9', 'План проекта!D10'}
    sources.update(f'Капитальные затраты!{c}{r}' for r in range(7, 15) for c in 'CDE')
    for record in selected.values():
        for reference in record['references']:
            if reference['kind'] == 'reference':
                for cell in expand_ref(reference['address']):
                    address = reference['sheet']+'!'+cell
                    if address not in all_formulas:
                        sources.add(address)
    if sources & all_formulas:
        raise ValueError('a formula address cannot be loaded as a research input')
    raw = extract(workbook, sorted(sources), 'EXCEL_RECALCULATED', excel_version)
    values = {address: input_value(address, item) for address, item in raw['values'].items()}
    return run_operational_research(values, selected).addresses


def run_baseline(root: Path, workbook: Path):
    return run_research(root, workbook, REFERENCE_SHA256)


def input_value(address, item):
    """Preserve Excel error cells distinctly from strings and ordinary blanks."""
    if item['cell_type'] != 'e':
        return item['value']
    error = item['value']
    known = {'#DIV/0!': ErrorCode.DIVISION_BY_ZERO, '#VALUE!': ErrorCode.INVALID_VALUE}
    return CalculationError(known.get(error, ErrorCode.CALCULATION_ERROR), str(error), address)
