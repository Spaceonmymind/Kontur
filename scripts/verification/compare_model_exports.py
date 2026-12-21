"""Read-only comparison of browser downloads, recalculated copies and saved API results."""

import csv
from collections import defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import openpyxl
from openpyxl.utils.datetime import to_excel


def load(path):
    return json.loads(path.read_text())


def value(cell):
    return to_excel(cell.value) if isinstance(cell.value, datetime) else cell.value


def formulas(workbook):
    return {
        f"{sheet.title}!{c.coordinate}": (
            getattr(c.value, "text", c.value),
            c.number_format,
        )
        for sheet in workbook
        for row in sheet
        for c in row
        if c.data_type == "f"
    }


def compare(folder, cases):
    graph = load(Path("docs/audit/F-00.4_DEPENDENCY_GRAPH.json"))
    original = next(
        p
        for p in Path.cwd().glob("*.xlsx")
        if hashlib.sha256(p.read_bytes()).hexdigest() == graph["source_sha256"]
    )
    template = openpyxl.load_workbook(original)
    expected = formulas(template)
    dependents = defaultdict(set)
    ranges = {item["id"]: item["members"] for item in graph["ranges"]}
    for edge in graph["formula_edges"]:
        for ref in edge["precedents"]:
            for addr in ranges.get(ref, [ref]):
                dependents[addr].add(edge["formula"])
    targets = {i["cell_id"]: i["outputs_reached"] for i in graph["parameter_mapping"]}
    fields = load(folder / "fields.json")
    assert len(fields) == len({f["address"] for f in fields}) == 86
    summary, inputs, points = {}, [], []
    for case in cases:
        info = load(folder / f"{case}.json")
        saved, draft = info["saved"], info["draft"]["data"]
        raw = folder / f"{case}.xlsx"
        recalc = folder / f"{case}-recalc.xlsx"
        exported = openpyxl.load_workbook(raw)
        cached = openpyxl.load_workbook(raw, data_only=True)
        excel = openpyxl.load_workbook(recalc, data_only=True)
        assert template.sheetnames == exported.sheetnames == excel.sheetnames
        assert formulas(exported) == expected
        with ZipFile(raw) as z:
            broken = [
                n
                for n in z.namelist()
                if n.startswith("xl/worksheets/") and b"#REF!" in z.read(n)
            ]
        errors = [
            f"{sheet.title}!{c.coordinate}"
            for sheet in excel
            for row in sheet
            for c in row
            if c.data_type == "e"
        ]
        changed = mismatched = 0
        for field in fields:
            address, key = field["address"], field["key"]
            sheet, cell = address.split("!")
            before, after = template[sheet][cell], exported[sheet][cell]
            same = (
                draft[key]
                == saved["assumptions"][key]
                == value(after)
                == value(excel[sheet][cell])
            )
            assert before.number_format == after.number_format
            changed += value(before) != value(after)
            mismatched += not same
            inputs.append(
                [
                    case,
                    saved["job"]["id"],
                    key,
                    field["label"],
                    address,
                    value(before),
                    draft[key],
                    saved["assumptions"][key],
                    value(after),
                    value(excel[sheet][cell]),
                    same,
                    "; ".join(sorted(dependents[address])),
                    "; ".join(targets.get(address, [])),
                ]
            )
        controls = [
            (k, "D" + str(i), saved["metrics"][k]["value"])
            for i, k in enumerate(("NPV", "XIRR", "PP", "ROI", "PI", "FCF"), 53)
        ]
        for month in saved["periods"]:
            for name, row in dict(
                revenue=9,
                cost=10,
                marketing=11,
                profit=16,
                payroll_paid=24,
                investment_paid=32,
                net_cash=44,
                cumulative_cash=45,
                cash=46,
            ).items():
                controls.append(
                    (
                        name,
                        openpyxl.utils.get_column_letter(month["period"] + 3)
                        + str(row),
                        month[name],
                    )
                )
        stats = defaultdict(list)
        cache_diff = 0
        for key, cell, engine in controls:
            actual = value(excel["ОФР + ОДДС"][cell])
            cache = value(cached["ОФР + ОДДС"][cell])
            cache_diff += engine != cache
            delta = (
                actual - engine
                if isinstance(actual, (float, int)) and isinstance(engine, (float, int))
                else None
            )
            if delta is not None:
                stats[key].append(abs(delta))
            points.append(
                [case, key, cell, engine, cache, actual, delta, engine == actual]
            )
        summary[case] = dict(
            job=saved["job"],
            sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),
            formulas=len(expected),
            sheets=len(excel.sheetnames),
            errors=errors,
            broken=broken,
            changed=changed,
            mismatched=mismatched,
            cache_diff=cache_diff,
            controls=len(controls),
            max_abs_delta={k: max(v) for k, v in stats.items()},
        )
        print(
            case,
            changed,
            mismatched,
            cache_diff,
            len(errors),
            summary[case]["max_abs_delta"],
            flush=True,
        )
    for filename, columns, rows in [
        (
            "inputs",
            "Случай;Расчёт;Ключ;Название;Ячейка;Оригинал;Сохранено;Снимок;Экспорт;Excel;Совпадение;Прямые зависимости;Выходы графа",
            inputs,
        ),
        (
            "comparison",
            "Случай;Показатель;Ячейка;Движок;Кэш XLSX;Excel;Excel минус движок;Точное совпадение",
            points,
        ),
    ]:
        with (folder / f"{filename}.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as out:
            writer = csv.writer(out, delimiter=";")
            writer.writerow(columns.split(";"))
            writer.writerows(rows)
    (folder / "check.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    compare(Path(sys.argv[1]), sys.argv[2:])
