"""Prepare trusted local inputs outside Docker. No workbook or expected output goes into the service."""

import json
from financial_engine.operating_costs import expand_ref
from financial_engine.operational_reference import load_registry, input_value
from scripts.financial.f063_verify import ROOT, books, extract, write_private


def main():
    formulas, _ = load_registry(ROOT)
    records = {}
    sources = {
        "План проекта!H4",
        "План проекта!H5",
        "План проекта!D9",
        "План проекта!D10",
        "Финансирование и Налоги!D15",
        "Финансирование и Налоги!C17",
        "Финансирование и Налоги!C19",
    }
    sources.update(f"Капитальные затраты!{c}{r}" for r in range(7, 15) for c in "CDE")
    with (ROOT / "docs/audit/F-00.4_FORMULA_REGISTRY.jsonl").open() as stream:
        for line in stream:
            r = json.loads(line)
            if r["sheet_id"] not in {"3", "4", "5", "6"}:
                continue
            records[r["cell_id"]] = r
            for ref in r["references"]:
                if ref["kind"] == "reference":
                    sources.update(
                        ref["sheet"] + "!" + cell for cell in expand_ref(ref["address"])
                    )
    cases = {}
    for name, p, h, v in books():
        if name not in {"baseline", "start_october", "horizon_6"}:
            continue
        raw = extract(p, sorted(sources - formulas), "EXCEL_RECALCULATED", v)
        if raw["source_sha256"] != h:
            raise ValueError("invalid fixture")
        values = {a: input_value(a, x) for a, x in raw["values"].items()}
        cases[name] = dict(parameters=values, source=h)
    for name, c in cases.items():
        changes = [
            k
            for k, x in c["parameters"].items()
            if x != cases["baseline"]["parameters"][k]
        ]
        print(name, changes[:6])
    write_private(
        ROOT / "private_reference/f064.json", dict(records=records, cases=cases)
    )


if __name__ == "__main__":
    main()
