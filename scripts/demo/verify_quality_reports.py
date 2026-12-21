"""Offline assertions for the five fresh quality-browser exports (requires PyMuPDF)."""

import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pymupdf


def compact(value):
    return re.sub(r"\s", "", value)


def verify(directory, index):
    version = 3 if index == 0 else 2
    data = json.loads((directory / f"{index}.json").read_text())
    assert len(data) == 3 and all(not row["stale"] for row in data)
    with ZipFile(directory / f"{index}.docx") as package:
        body = ET.fromstring(package.read("word/document.xml"))
        assert body.find(".//{*}drawing") is not None
        assert body.find(".//{*}tbl") is not None
        word = compact("".join(body.itertext()))
    with pymupdf.open(directory / f"{index}.pdf") as pdf:
        assert any(page.get_images() for page in pdf)
        assert all(len(compact(page.get_text())) > 45 for page in pdf)
        portable = compact("".join(page.get_text() for page in pdf))
    for report in (word, portable):
        assert f"версия{version}" in report and "Тестоваяверсия" in report
        assert "Начальныйобъёмизшаблона" not in report
        for row in data:
            assert row["name"] in report
            for key, item in row["metrics"].items():
                if item["value"] is None:
                    assert item["error"]
                    continue
                percent = key in ("ROI", "XIRR")
                number = item["value"] * (100 if percent else 1)
                shown = f"{number:.2f}".rstrip("0").rstrip(".").replace(".", ",")
                unit = "%" if percent else "₽" if key in ("NPV", "FCF") else "мес." if key == "PP" else ""
                assert shown + unit in report, (index, row["name"], key, shown)
    print(f"{index} · DOCX and PDF checked")


if __name__ == "__main__":
    for product in range(5):
        verify(Path(sys.argv[1]), product)
