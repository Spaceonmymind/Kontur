"""Read cached cell results from a workbook without recalculating or rewriting it."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

NS = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'p': 'http://schemas.openxmlformats.org/package/2006/relationships'}


def extract(path: Path, addresses: list[str], origin: str, excel_version: str | None = None):
    if origin not in ('XLSX_CACHED', 'EXCEL_RECALCULATED', 'ALTERNATIVE_ENGINE'):
        raise ValueError('unsupported origin')
    if origin == 'EXCEL_RECALCULATED' and not excel_version:
        raise ValueError('Excel version and recalculation provenance required')
    data = path.read_bytes()
    result = {'source_sha256': hashlib.sha256(data).hexdigest(), 'origin': origin,
              'excel_version': excel_version, 'values': {}}
    with zipfile.ZipFile(path) as book:
        sheets = ET.fromstring(book.read('xl/workbook.xml')).findall('x:sheets/x:sheet', NS)
        relations = ET.fromstring(book.read('xl/_rels/workbook.xml.rels'))
        targets = {r.attrib['Id']: r.attrib['Target'].lstrip('/') for r in relations}
        names = {s.attrib['name']: targets[s.attrib['{'+NS['r']+'}id']] for s in sheets}
        shared = []
        if 'xl/sharedStrings.xml' in book.namelist():
            root = ET.fromstring(book.read('xl/sharedStrings.xml'))
            shared = [''.join(x.text or '' for x in item.findall('.//x:t', NS)) for item in root]
        grouped = {}
        for address in addresses:
            sheet, cell = address.rsplit('!', 1)
            if sheet not in names:
                raise ValueError('unknown worksheet')
            grouped.setdefault(sheet, []).append(cell)
        for sheet, cells in grouped.items():
            target = names[sheet]
            target = target if target.startswith('xl/') else 'xl/' + target
            root = ET.fromstring(book.read(target))
            found = {c.attrib['r']: c for c in root.findall('.//x:sheetData/x:row/x:c', NS) if c.attrib.get('r') in cells}
            for cell in cells:
                element = found.get(cell)
                value = element.find('x:v', NS) if element is not None else None
                typ = element.attrib.get('t', 'n') if element is not None else 'absent'
                raw = value.text if value is not None else None
                if raw is not None and typ == 's':
                    parsed = shared[int(raw)]
                elif raw is not None and typ == 'b':
                    parsed = raw == '1'
                elif raw is not None and typ == 'n':
                    parsed = float(raw)
                else:
                    parsed = raw
                result['values'][f'{sheet}!{cell}'] = {'value': parsed, 'cell_type': typ,
                                                        'cache_present': value is not None}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--origin', choices=['XLSX_CACHED', 'EXCEL_RECALCULATED', 'ALTERNATIVE_ENGINE'], required=True)
    parser.add_argument('--excel-version')
    parser.add_argument('--address', action='append', required=True)
    args = parser.parse_args()
    print(json.dumps(extract(args.workbook, args.address, args.origin, args.excel_version), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
