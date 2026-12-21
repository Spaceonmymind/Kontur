"""Read the supplied XLSX without executing it. Only three forecast rules are supported."""

import hashlib
import json
import sys
from pathlib import Path

import openpyxl

SHEETS = {
    "ИИ и агенты": "ai_agents",
    "Данные и API": "data_api",
    "Блокчейн": "blockchain",
    "EdTech": "edtech",
    "GovTech": "govtech_finance",
}


def extract(path):
    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
    if set(book.sheetnames) != set(SHEETS):
        raise ValueError(book.sheetnames)
    catalog = {}
    for sheet in book:
        fields = {}
        for n, row in enumerate(sheet.values, 1):
            if n not in (*range(7, 18), *range(20, sheet.max_row - 1)):
                continue
            key, label, unit, value, *rest = row[1:11]
            formulas, rate, source = rest[:4], rest[4], rest[5]
            growth = [f"={c}{n}*(1+$J${n})" for c in "EFGH"]
            options = {
                "fixed": [f"=$E${n}"] * 4,
                "growth": growth,
                "capped": [f"=MIN(1,{s[1:]})" for s in growth],
            }
            rule = next(
                (k for k, expected in options.items() if expected == formulas), None
            )
            if (
                not rule
                or not key
                or key in fields
                or not isinstance(value, (int, float))
            ):
                raise ValueError((sheet.title, n, formulas))
            fields[key] = dict(
                row=n,
                label=label,
                unit=unit,
                base=value,
                rule=rule,
                rate=rate,
                formulas=formulas,
                source=source,
                status="illustrative",
            )
        catalog[SHEETS[sheet.title]] = dict(sheet=sheet.title, fields=fields)
    return dict(version=hashlib.sha256(path.read_bytes()).hexdigest(), markets=catalog)


if __name__ == "__main__":
    data = extract(Path(sys.argv[1]))
    Path("backend/kontur/markets.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )
