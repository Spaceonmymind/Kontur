"""Read nonformula inputs from an attested workbook for F-06.3 research only."""

import hashlib
from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping
from .operational import AddressResult
import json
from pathlib import Path

from .extract_xlsx import extract
from .financing import financing_research, financing_tax_tail
from .operating_costs import expand_ref
from .operational_reference import input_value, load_registry, run_research
from .statements import statements_research


def full_research(
    root: Path, workbook: Path, expected_sha256: str, excel_version="16.93"
):
    if hashlib.sha256(workbook.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError("recalculated reference hash mismatch")
    formula_cells, _ = load_registry(root)
    selected = {}
    with (root / "docs/audit/F-00.4_FORMULA_REGISTRY.jsonl").open() as stream:
        for line in stream:
            record = json.loads(line)
            if record["sheet_id"] in {"5", "6"}:
                selected[record["cell_id"]] = record
    sources = set()
    for record in selected.values():
        for ref in record["references"]:
            if ref["kind"] != "reference":
                continue
            for cell in expand_ref(ref["address"]):
                addr = ref["sheet"] + "!" + cell
                if addr not in formula_cells:
                    sources.add(addr)
    sources.update(
        {
            "План проекта!H4",
            "План проекта!H5",
            "Финансирование и Налоги!D15",
            "Финансирование и Налоги!C17",
            "Финансирование и Налоги!C19",
        }
    )
    if sources & formula_cells:
        raise ValueError("formula results cannot be loaded as input")
    raw = extract(workbook, sorted(sources), "EXCEL_RECALCULATED", excel_version)
    values = {
        address: input_value(address, item) for address, item in raw["values"].items()
    }
    operational = run_research(root, workbook, expected_sha256, excel_version)
    values.update({address: result.value for address, result in operational.items()})
    initial = financing_research(values, selected)
    values.update({address: result.value for address, result in initial.items()})
    first_statements = statements_research(values, selected)
    values.update(
        {address: result.value for address, result in first_statements.items()}
    )
    final_tax = financing_tax_tail(values, selected)
    values.update({address: result.value for address, result in final_tax.items()})
    final_financing = {**initial, **final_tax}
    final_statements = statements_research(values, selected)
    return {**operational, **final_financing, **final_statements}


def financing_baseline(root: Path, workbook: Path, expected_sha256: str):
    all_results = full_research(root, workbook, expected_sha256)
    return {
        k: v for k, v in all_results.items() if k.startswith("Финансирование и Налоги!")
    }


@dataclass(frozen=True)
class ResearchResult:
    model_id: str
    model_version: str
    input_sha256: str
    addresses: Mapping[str, AddressResult]
    production_approved: bool = False


def research_result(
    root: Path, workbook: Path, expected_sha256: str, excel_version="16.93"
) -> ResearchResult:
    manifest = json.loads((root / "docs/model/MODEL_MANIFEST.json").read_text())
    addresses = full_research(root, workbook, expected_sha256, excel_version)
    if set(addresses) != load_registry(root)[0] or any(
        k != v.address for k, v in addresses.items()
    ):
        raise ValueError("incomplete research calculation")
    if hashlib.sha256(workbook.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError("input changed during calculation")
    return ResearchResult(
        manifest["model_id"],
        manifest["model_version"],
        expected_sha256,
        MappingProxyType(addresses),
    )
