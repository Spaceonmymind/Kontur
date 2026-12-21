"""Reproduce the full comparison using private attested copies."""

import json
from collections import Counter, defaultdict
from graphlib import TopologicalSorter
from financial_engine.errors import CalculationError, ErrorCode
from financial_engine.extract_xlsx import extract
from financial_engine.finance_reference import research_result, load_registry
from scripts.financial.f062_verify import (
    ROOT,
    REFERENCE_SHA256,
    compare,
    scenarios,
    write_private,
)

PREFIX = ROOT / "docs/audit/F-06.3"
EXTRA = ROOT / "private_reference/f063"


def books():
    for name, p, h in scenarios():
        yield name, p, h, "16.93"
    controls = [
        json.loads(p.read_text()) for p in sorted(EXTRA.glob("*.provenance.json"))
    ]
    parents = {c["result_sha256"]: c["source_sha256"] for c in controls}
    for c in controls:
        name = c["scenario_id"]
        h = c["result_sha256"]
        seen = set()
        while h != REFERENCE_SHA256:
            if h in seen:
                raise ValueError("cycle")
            seen.add(h)
            h = parents[h]
        yield name, EXTRA / (name + ".xlsx"), c["result_sha256"], c["excel_version"]


def outcome(v, ref):
    row = compare(v, ref)
    b = row["expected"]
    kind = (
        "error"
        if ref["cell_type"] == "e"
        else "blank"
        if b in ("", None)
        else "boolean"
        if isinstance(b, bool)
        else "text"
        if isinstance(b, str)
        else "number"
    )
    if isinstance(v, CalculationError):
        row["actual"]["message"] = v.message
        if kind == "error" and (
            row["match_kind"] == "EXCEL_ERROR"
            or (v.code == ErrorCode.NO_SOLUTION and v.message == b)
        ):
            row["status"] = "ERROR_MATCH"
    elif isinstance(v, bool) != isinstance(b, bool) and ref["cache_present"]:
        row["status"] = "MISMATCH"
    row.pop("match_kind")
    return dict(row, kind=kind)


def main():
    all_cells, old = load_registry(ROOT)
    new = all_cells - set(old)
    assert len(new) == 2529 and len(all_cells) == 6674
    manifest = json.loads((ROOT / "docs/model/MODEL_MANIFEST.json").read_text())
    rows, issues, summary, coverage = [], [], {}, {}
    stats = defaultdict(Counter)
    ids = {
        k: item["formula_id"]
        for item in json.loads((ROOT / "docs/model/FORMULA_CATALOG.json").read_text())[
            "rules"
        ]
        for k in item["applies_to"]
    }
    for name, p, h, version in books():
        result = research_result(ROOT, p, h, version).addresses
        if any(ids[k] != v.rule_id for k, v in result.items()):
            raise ValueError("rule identifier mismatch")
        assert set(result) == all_cells and name not in summary
        graph = {k: set(r.dependencies) & all_cells for k, r in result.items()}
        tuple(TopologicalSorter(graph).static_order())
        expected = extract(p, sorted(result), "EXCEL_RECALCULATED", version)["values"]
        counts = Counter()
        for k, r in sorted(result.items()):
            o = outcome(r.value, expected[k])
            status = o["status"]
            stage = "F-06.3" if k in new else "F-06.2"
            counts[f"{stage}/{status}/{o['kind']}"] += 1
            stats[k][status] += 1
            rows.append(
                dict(
                    scenario=name,
                    address=k,
                    stage=stage,
                    rule_id=r.rule_id,
                    reference_origin="EXCEL_RECALCULATED",
                    excel_version=version,
                    reference_sha256=h,
                    **o,
                )
            )
            if status not in ("EXACT_MATCH", "ERROR_MATCH"):
                reason = {
                    "ОФР + ОДДС!D54": "XIRR",
                    "ОФР + ОДДС!D53": "NPV",
                    "ОФР + ОДДС!D55": "MATCH",
                }.get(k, "UNRESOLVED")
                issues.append(
                    dict(scenario=name, address=k, status=status, classification=reason)
                )
            if name == "baseline" and k in new:
                coverage[k] = dict(
                    rule_id=r.rule_id, baseline=status, dependencies=r.dependencies
                )
        summary[name] = counts
        print(
            name,
            Counter(x["classification"] for x in issues if x["scenario"] == name),
            flush=True,
        )
    for k, item in coverage.items():
        partial = set(stats[k]) - {"EXACT_MATCH", "ERROR_MATCH"} or k in {
            "Финансирование и Налоги!D14",
            "ОФР + ОДДС!D55",
        }
        item.update(
            status="PARTIALLY_IMPLEMENTED" if partial else "IMPLEMENTED",
            comparisons=stats[k],
        )
    write_private(
        str(PREFIX) + "_PARITY_RESULTS.json",
        dict(
            model_id=manifest["model_id"],
            model_version=manifest["model_version"],
            production_approved=False,
            summary=summary,
            entries=rows,
        ),
    )
    for label, data in [
        ("FORMULA_COVERAGE", coverage),
        ("DISCREPANCY_REGISTRY", issues),
    ]:
        (PREFIX.parent / f"{PREFIX.name}_{label}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
