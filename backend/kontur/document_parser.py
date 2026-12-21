"""Untrusted input. Run only inside the restricted parser child."""

import csv
import json
import re
from io import BytesIO, StringIO
from pathlib import PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

from defusedxml.ElementTree import fromstring
from docx import Document
from docx.table import Table
from markdown_it import MarkdownIt
from openpyxl import load_workbook
import pdfplumber
from pptx import Presentation


class Reject(ValueError):
    pass


def check(ok, code="INVALID_CONTENT"):
    if not ok:
        raise Reject(code)


def package(data, kind, limits):
    main = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml", "xlsx": "xl/workbook.xml"}
    with ZipFile(BytesIO(data)) as archive:
        items = archive.infolist()
        check(len(items) <= limits["entries"], "ARCHIVE_LIMIT")
        names = set()
        printer_settings = printer_type = False
        total = cells = 0
        for info in items:
            name = info.filename
            parts = PurePosixPath(name)
            lower = name.lower()
            check(
                name == info.orig_filename
                and not parts.is_absolute()
                and ".." not in parts.parts
                and not any(c in name for c in ("\\", ":", "%"))
                and lower not in names,
                "UNSAFE_PATH",
            )
            names.add(lower)
            total += info.file_size
            check(
                info.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                and not info.flag_bits & 1
                and total <= limits["unpacked"]
                and info.file_size <= max(1, info.compress_size) * limits["ratio"],
                "ARCHIVE_LIMIT",
            )
            printer = kind == "pptx" and re.fullmatch(
                r"ppt/printerSettings/printerSettings[0-9]+[.]bin", name
            )
            if printer:
                printer_settings = True
            check(
                not any(
                    x in lower
                    for x in (
                        "vbaproject",
                        "embeddings/",
                        "activex/",
                        "externallinks/",
                        "macrosheets/",
                        "oleobject",
                    )
                )
                and (printer or not lower.endswith((".bin", ".exe", ".js", ".vbs"))),
                "ACTIVE_CONTENT",
            )
            raw = archive.read(info)
            if lower.endswith((".xml", ".rels", ".vml")) or raw.lstrip().startswith(b"<"):
                root = fromstring(raw, forbid_dtd=True)
                for el in root.iter():
                    tag = el.tag.split("}")[-1]
                    if (
                        name == "[Content_Types].xml"
                        and tag == "Default"
                        and el.get("Extension") == "bin"
                    ):
                        printer_type = (
                            el.get("ContentType")
                            == "application/vnd.openxmlformats-officedocument.presentationml.printerSettings"
                        )
                    if tag == "Relationship":
                        target = el.get("Target", "")
                        check(
                            el.get("TargetMode", "Internal") == "Internal"
                            and not re.match(r"^(?:[a-zA-Z]+:|//|\\)", target),
                            "EXTERNAL_LINK",
                        )
                    check(
                        "macroenabled" not in el.get("ContentType", "").lower()
                        and tag not in ("oleObject", "altChunk"),
                        "ACTIVE_CONTENT",
                    )
                    if kind == "xlsx" and tag == "c":
                        cells += 1
                        check(cells <= limits["cells"], "CELL_LIMIT")
        check(not printer_settings or printer_type, "ACTIVE_CONTENT")
        check(
            "[content_types].xml" in names
            and main[kind] in names
            and sum(m in names for m in main.values()) == 1,
            "TYPE_MISMATCH",
        )


class Normalized:
    def __init__(self, limits):
        self.limits = limits
        self.blocks = []
        self.warnings = set()
        self.meta = {}
        self.size = 0

    def add(self, kind, location, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return
        item = dict(kind=kind, locator=location, content=value)
        raw = json.dumps(item, ensure_ascii=False, allow_nan=False)
        check("\\u0000" not in raw, "INVALID_TEXT")
        self.size += len(raw.encode())
        check(
            self.size <= self.limits["output"] and len(self.blocks) < self.limits["blocks"],
            "OUTPUT_LIMIT",
        )
        self.blocks.append(item)

    def finish(self):
        if not self.blocks:
            self.warnings.add("NO_CONTENT")
        result = dict(
            metadata=self.meta,
            blocks=self.blocks,
            warnings=sorted(self.warnings),
            complete=not self.warnings,
        )
        check(
            len(json.dumps(result, ensure_ascii=False).encode()) <= self.limits["output"],
            "OUTPUT_LIMIT",
        )
        return result


def pdf(data, out):
    check(data.startswith(b"%PDF-"))
    with pdfplumber.open(BytesIO(data)) as book:
        check(len(book.pages) <= out.limits["pages"], "PAGE_LIMIT")
        check(
            not any(k in book.doc.catalog for k in ("OpenAction", "AA", "Collection")),
            "ACTIVE_CONTENT",
        )
        out.meta["pages"] = len(book.pages)
        for i, page in enumerate(book.pages, 1):
            text = page.extract_text()
            if not text.strip():
                out.warnings.add("OCR_REQUIRED")
                out.meta.setdefault("no_text_pages", []).append(i)
            else:
                out.add("text", dict(page=i), text)
            if page.images:
                out.warnings.add("IMAGES_NOT_EXTRACTED")
            for n, table in enumerate(page.extract_tables(), 1):
                out.add("table", dict(page=i, table=n), table)
            page.close()


def docx(data, out):
    book = Document(BytesIO(data))
    props = book.core_properties
    out.meta.update(title=props.title, author=props.author, subject=props.subject)
    p = t = 0
    for item in book.iter_inner_content():
        if isinstance(item, Table):
            t += 1
            out.add("table", dict(table=t), [[c.text for c in row.cells] for row in item.rows])
        else:
            p += 1
            style = item.style.name if item.style else ""
            kind = (
                "heading"
                if style.startswith(("Heading", "Title"))
                else "list"
                if style.startswith("List") or item._p.xpath("./w:pPr/w:numPr")
                else "paragraph"
            )
            out.add(kind, dict(paragraph=p), item.text)
    if book.inline_shapes:
        out.warnings.add("IMAGES_NOT_EXTRACTED")


def pptx(data, out):
    book = Presentation(BytesIO(data))
    check(len(book.slides) <= out.limits["slides"], "SLIDE_LIMIT")
    out.meta["slides"] = len(book.slides)
    for i, slide in enumerate(book.slides, 1):
        title = slide.shapes.title
        for n, shape in enumerate(slide.shapes, 1):
            loc = dict(slide=i, shape=n)
            if shape.has_table:
                out.add("table", loc, [[c.text for c in row.cells] for row in shape.table.rows])
            elif shape.has_text_frame:
                out.add("heading" if shape == title else "text", loc, shape.text)
            else:
                out.warnings.add(
                    "IMAGES_NOT_EXTRACTED" if shape.shape_type == 13 else "UNSUPPORTED_SHAPE"
                )
        if slide.has_notes_slide:
            frame = slide.notes_slide.notes_text_frame
            if frame:
                out.add("notes", dict(slide=i), frame.text)


def xlsx(data, out):
    book = load_workbook(BytesIO(data), keep_links=False)
    check(len(book.sheetnames) <= out.limits["sheets"], "SHEET_LIMIT")
    cache = load_workbook(BytesIO(data), keep_links=False, data_only=True)
    out.meta["sheets"] = book.sheetnames
    out.meta["recalculated"] = False

    def scalar(v):
        if hasattr(v, "isoformat"):
            return v.isoformat()
        if v is None or isinstance(v, (str, float, bool, int)):
            return v
        out.warnings.add("UNSUPPORTED_CELL")
        return None

    count = 0
    out.meta["first_nonempty_rows"] = {}
    for ws in book.worksheets:
        if ws._charts or ws._images:
            out.warnings.add("UNSUPPORTED_DRAWING")
        for table in ws.tables.values():
            out.add(
                "table",
                dict(sheet=ws.title, range=table.ref),
                dict(name=table.name, headers=table.column_names),
            )
        # Iterate sparse cells, never expand a user-controlled rectangular dimension.
        for _, cell in sorted(ws._cells.items()):
            if cell.value is None:
                continue
            out.meta["first_nonempty_rows"].setdefault(ws.title, cell.row)
            count += 1
            check(count <= out.limits["cells"], "CELL_LIMIT")
            if cell.data_type == "f":
                value = dict(
                    formula=scalar(cell.value),
                    cached=scalar(cache[ws.title][cell.coordinate].value),
                    recalculated=False,
                )
                if value["cached"] is None:
                    out.warnings.add("CACHE_UNAVAILABLE")
            else:
                value = dict(value=scalar(cell.value), type=cell.data_type)
            out.add("cell", dict(sheet=ws.title, address=cell.coordinate), value)


def decode(data, out):
    check(not data.startswith((b"PK", b"%PDF", b"MZ", b"\x7fELF", b"\xd0\xcf\x11\xe0")))
    for encoding in (
        ["utf-16"] if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "cp1251"]
    ):
        try:
            text = data.decode(encoding)
        except UnicodeError:
            continue
        check(not re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text))
        out.meta["encoding"] = (
            "utf-8"
            if encoding == "utf-8-sig" and not data.startswith(b"\xef\xbb\xbf")
            else encoding
        )
        if encoding == "cp1251":
            out.warnings.add("ENCODING_INFERRED")
        return text
    raise Reject("INVALID_ENCODING")


def parse(kind, data, limits):
    out = Normalized(limits)
    registry = {"pdf": pdf, "docx": docx, "pptx": pptx, "xlsx": xlsx}
    if kind in registry:
        if kind != "pdf":
            package(data, kind, limits)
        registry[kind](data, out)
    else:
        text = decode(data, out)
        if kind == "csv":
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
            out.meta["delimiter"] = dialect.delimiter
            count = 0
            reader = csv.reader(StringIO(text, newline=""), dialect, strict=True)
            for i, row in enumerate(reader, 1):
                count += len(row)
                check(count <= limits["cells"], "CELL_LIMIT")
                if i == 1:
                    out.meta["first_row_candidate_headers"] = row
                out.add("table", dict(record=i, end_line=reader.line_num), row)
        elif kind == "md":
            lines = text.splitlines()
            for token in MarkdownIt("commonmark", {"html": False}).parse(text):
                if token.map and token.type in (
                    "heading_open",
                    "paragraph_open",
                    "fence",
                    "code_block",
                    "hr",
                ):
                    a, b = token.map
                    out.add(
                        "heading"
                        if token.type == "heading_open"
                        else token.type.removesuffix("_open"),
                        dict(line=a + 1, end_line=b),
                        "\n".join(lines[a:b]),
                    )
        elif kind == "txt":
            for n, line in enumerate(text.splitlines(), 1):
                out.add("text", dict(line=n), line)
        else:
            raise Reject("TYPE_MISMATCH")
    if not out.blocks and "IMAGES_NOT_EXTRACTED" in out.warnings:
        out.warnings.add("OCR_REQUIRED")
    return out.finish()
