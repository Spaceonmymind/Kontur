"""Load the accepted draft contract using Draft 2020-12 and explicit integrity checks."""
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .errors import ContractError, ErrorCode

EXPECTED_MODEL = 'KONTUR-IFTP-REFERENCE'
EXPECTED_VERSION = '0.1.0-draft'
EXPECTED_BOOK = '1ccb9c29149196ed5bb4df5c67b29fc66f98ea50842765ae9894aefa7ea46993'


def load_contract(directory: Path, workbook_path: Path | None = None):
    directory = Path(directory)
    if workbook_path is not None:
        try:
            actual_book = hashlib.sha256(Path(workbook_path).read_bytes()).hexdigest()
        except OSError as exc:
            raise ContractError('source workbook unavailable') from exc
        if actual_book != EXPECTED_BOOK:
            raise ContractError('source workbook checksum mismatch')
    pins = json.loads((Path(__file__).parent / 'contract_hashes.json').read_text())
    try:
        raw = {name: (directory / name).read_bytes() for name in pins}
    except OSError as exc:
        raise ContractError('contract file unavailable') from exc
    for name, value in raw.items():
        if hashlib.sha256(value).hexdigest() != pins[name]:
            raise ContractError(f'checksum mismatch: {name}')
    try:
        contents = {name: json.loads(value) for name, value in raw.items()}
        manifest = contents['MODEL_MANIFEST.json']
        if (manifest['model_id'], manifest['model_version'], manifest['source_workbook_sha256']) != (EXPECTED_MODEL, EXPECTED_VERSION, EXPECTED_BOOK):
            raise ContractError('unexpected model identity')
        versions = ('parameter_registry_version', 'formula_catalog_version', 'metric_registry_version', 'validation_rules_version')
        if any(manifest.get(key) != EXPECTED_VERSION for key in versions):
            raise ContractError('unexpected registry version')
        expected = {'parameters': 'PARAMETER_REGISTRY.json', 'groups': 'PARAMETER_GROUPS.json',
                    'formulas': 'FORMULA_CATALOG.json', 'metrics': 'METRIC_REGISTRY.json', 'policy': 'INPUT_POLICY.json'}
        if manifest['registries'] != expected:
            raise ContractError('unexpected registry references')
        schema = contents['MODEL_CONTRACT.schema.json']
        Draft202012Validator.check_schema(schema)
        contract = {'manifest': manifest, **{key: contents[name] for key, name in expected.items()}}
        Draft202012Validator(schema).validate(contract)
        params = contract['parameters']['parameters']
        rules = contract['formulas']['rules']
        formula_ids = {x['formula_id'] for x in rules}
        parameter_ids = {x['parameter_id'] for x in params}
        addresses = {address for rule in rules for address in rule['applies_to']}
        if len(parameter_ids) != len(params) or len(formula_ids) != len(rules):
            raise ContractError('duplicate identifier')
        if len(params) != 972 or sum(p['classification'] == 'POTENTIAL_INPUT' for p in params) != 97 or sum(p['classification'] != 'POTENTIAL_INPUT' for p in params) != 875:
            raise ContractError('parameter counts inconsistent')
        metric_ids = {m['metric_id'] for m in contract['metrics']['metrics']}
        if len(metric_ids) != 19 or len(metric_ids) != len(contract['metrics']['metrics']):
            raise ContractError('metric registry inconsistent')
        if len(addresses) != 6674 or contract['policy']['formula_cell_count'] != 6674:
            raise ContractError('formula address count inconsistent')
        if any(set(p.get('calculation_groups', [])) - formula_ids for p in params):
            raise ContractError('parameter references unknown formula')
        if any(set(p.get('downstream_metrics', [])) - metric_ids for p in params):
            raise ContractError('parameter references unknown metric')
        if any(p.get('automatic_fill_allowed') for p in params):
            raise ContractError('automatic fill is not allowed in draft')
        if any(set(g['parameter_ids']) - parameter_ids for g in contract['groups']['parameter_groups']):
            raise ContractError('group references unknown parameter')
        if any(m.get('source_formula_id') and m['source_formula_id'] not in formula_ids for m in contract['metrics']['metrics']):
            raise ContractError('metric references unknown formula')
        return contract
    except ContractError:
        raise
    except Exception as exc:
        raise ContractError('invalid contract') from exc


def validate_user_inputs(contract, supplied: dict):
    """Draft has no approved inputs. No test flag can bypass this gate."""
    parameters = {p['parameter_id']: p for p in contract['parameters']['parameters']}
    protected = {address for rule in contract['formulas']['rules'] for address in rule['applies_to']}
    for key in supplied:
        if key in protected:
            raise ContractError(f'{ErrorCode.UNSUPPORTED_FORMULA}: protected formula address')
        if key not in parameters:
            raise ContractError(f'{ErrorCode.INVALID_VALUE}: unknown input')
        raise ContractError(f'{ErrorCode.UNCONFIRMED_PARAMETER}: no input approved in draft')
    return {}
