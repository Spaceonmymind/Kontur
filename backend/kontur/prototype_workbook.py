"""Personalize a verified OOXML template without rewriting formula or style records."""

import re
from hashlib import sha256
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile

from .prototype_inputs import apply, fields

BOOK_HASH = "1ccb9c29149196ed5bb4df5c67b29fc66f98ea50842765ae9894aefa7ea46993"
SHEETS = ("План проекта", "Капитальные затраты", "ФОТ", "Расходы и Выручка",
          "Финансирование и Налоги", "ОФР + ОДДС")


def recache(xml, sheet, values):
    """Keep the original formula tags intact. Never retain a template result."""
    def update(match):
        opening, cell, formula = match.group(1, 2, 3)
        value = values[f"{sheet}!{cell}"]
        opening = re.sub(r'\s+t="[^"]*"', '', opening)
        if value is None:
            return opening + formula + "</c>"
        if isinstance(value, str):
            opening = opening[:-1] + ' t="str">'
            value = escape(value)
        elif isinstance(value, bool):
            opening = opening[:-1] + ' t="b">'
            value = int(value)
        return f"{opening}{formula}<v>{value}</v></c>"

    return re.sub(r'(<c r="([A-Z]+[0-9]+)"[^>]*>)(<f\b[^>]*?/>|<f\b[^>]*>[^<]*</f>)(?:<v(?:/>|>[^<]*</v>))?</c>', update, xml)


def render(raw, bundle, inputs, trace=None, *, heading=None):
    if sha256(raw).hexdigest() != BOOK_HASH:
        raise ValueError("Unverified workbook")
    apply(bundle, inputs)
    values = {item["address"]: item["value"] for item in trace or []}
    if trace is not None and len(values) != 6674:
        raise ValueError("Incomplete result trace")
    worksheets = {f"xl/worksheets/sheet{i}.xml": name for i, name in enumerate(SHEETS, 1)}
    edits = {}
    for field in fields(bundle):
        if field["key"] in inputs:
            sheet, address = field["address"].rsplit("!", 1)
            edits.setdefault(f"xl/worksheets/sheet{SHEETS.index(sheet) + 1}.xml", {})[address] = inputs[field["key"]]
    result = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(result, "w") as target:
        for entry in source.infolist():
            content = source.read(entry)
            if entry.filename in worksheets or entry.filename == "xl/workbook.xml":
                xml = content.decode("utf-8")
                for address, value in edits.get(entry.filename, {}).items():
                    pattern = rf'(<c\b(?=[^>]*\br="{address}")[^>]*>)(.*?)(</c>)'
                    def replace(match):
                        opening, inner, closing = match.groups()
                        if re.search(r"<f(?:\s|>)", inner) or not re.fullmatch(r"<v>[^<]*</v>", inner):
                            raise ValueError(f"Unverified constant {address}")
                        if isinstance(value, str):
                            opening = re.sub(r'\s+t="[^"]*"', '', opening)[:-1] + ' t="inlineStr">'
                            inner = "<is><t>" + escape(value) + "</t></is>"
                        else:
                            inner = f"<v>{value}</v>"
                        return opening + inner + closing
                    xml, count = re.subn(pattern, replace, xml, flags=re.DOTALL)
                    if count != 1:
                        raise ValueError(f"Missing or ambiguous operand {address}")
                if values and entry.filename in worksheets:
                    xml = recache(xml, worksheets[entry.filename], values)
                    if heading:
                        label = escape(" ".join(heading.split()))
                        xml = xml.replace('<c r="B1" s="1"/>', '<c r="B1" t="inlineStr"><is><t>'+label+'</t></is></c>',1)
                if entry.filename == "xl/workbook.xml":
                    def recalc(match):
                        return re.sub(r'\s*(?:calcMode|fullCalcOnLoad|forceFullCalc)="[^"]*"', '',
                                      match[1]) + ' calcMode="auto" fullCalcOnLoad="1" forceFullCalc="1"/>'
                    xml, count = re.subn(r'(<calcPr\b[^>]*?)/>', recalc, xml)
                    if count != 1:
                        raise ValueError("Calculation settings missing")
                content = xml.encode("utf-8")
            target.writestr(entry, content)
    return result.getvalue()
