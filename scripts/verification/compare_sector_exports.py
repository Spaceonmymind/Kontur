"""Reopen an exported sector workbook and its Excel full-rebuild copy."""

import argparse
from math import isclose
from zipfile import ZipFile

from openpyxl import load_workbook


def compare(original, rebuilt):
    expected = load_workbook(original, data_only=True)
    expressions = load_workbook(original)
    actual = load_workbook(rebuilt, data_only=True)
    assert expected.sheetnames == actual.sheetnames
    with ZipFile(original) as file:
        charts = sum(
            n.startswith("xl/charts/chart") and n.endswith(".xml")
            for n in file.namelist()
        )
    assert charts in (3, 6)
    count = 0
    for sheet in expressions:
        for row in sheet:
            for cell in row:
                if cell.data_type != "f":
                    continue
                count += 1
                left = expected[sheet.title][cell.coordinate].value
                right = actual[sheet.title][cell.coordinate]
                assert left is not None and right.data_type != "e"
                if isinstance(left, (float, int)) and isinstance(
                    right.value, (float, int)
                ):
                    same = isclose(left, right.value, abs_tol=1e-5, rel_tol=1e-10)
                else:
                    same = left == right.value
                if not same:
                    raise ValueError(
                        f"{sheet.title} {cell.coordinate} {left} vs {right.value}"
                    )
    assert count > charts * 1000
    return count, charts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("original")
    parser.add_argument("rebuilt")
    args = parser.parse_args()
    print(args.original, compare(args.original, args.rebuilt))
