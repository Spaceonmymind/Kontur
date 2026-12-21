"""Offline, editable Office templates for the immutable research export contract."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt

CONTRACT = "1"
TEMPLATES = {"xlsx": "financial-report/3", "docx": "research-report/1", "pptx": "research-deck/1"}
MIME = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
NOTICE = "Исследовательские данные · DRAFT_UNCONFIRMED · эксплуатационное применение запрещено"
MISSING = "Недостаточно сохранённых данных"


def display(value):
    if value is None:
        return "Нет данных"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    return str(value)


def lines(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from lines(child, f"{prefix} / {key}" if prefix else key)
    elif isinstance(value, list):
        for index, child in enumerate(value, 1):
            yield from lines(child, f"{prefix} / {index}")
    else:
        yield prefix, display(value)


def safe(value):
    # OOXML text nodes cannot contain XML 1.0 control characters.
    return "".join(char for char in display(value) if char in "\t\n\r" or
                   32 <= ord(char) <= 0xD7FF or 0xE000 <= ord(char) <= 0xFFFD or ord(char) >= 0x10000)


def metrics(snap):
    source = snap["calculation"]
    for key, item in source["metrics"].items():
        yield (key, display(item["value"]), display(item["error"]), item["unit"], item["period"], item["address"])


def sources(snap):
    calc = snap["calculation"]
    return [
        ("Расчёт", calc["id"]), ("Хеш входов", calc["digest"]), ("Набор входов", calc.get("bundle", "—")),
        ("Финансовый контракт", calc["contract"]), ("Версия движка", calc["engine"]),
        ("Workflow F-13", display(snap["analysis_id"])),
        *lines((snap["analysis"] or {}).get("evidence", {})),
    ]


def info(snap):
    return [("Проект", snap["project"]["name"]), ("ID проекта", snap["project"]["id"]),
            ("Версия", snap["project"]["version"]), ("Сценарий", display(snap["scenario"])),
            ("Статус расчёта", snap["calculation"]["state"]),
            ("Статус аналитики", (snap["analysis"] or {}).get("overall_status", "Нет данных")),
            ("Статус входов", snap["calculation"]["confirmation"]), ("Назначение", NOTICE)]


def xlsx(snap):
    book = Workbook()
    book.remove(book.active)
    calc = snap["calculation"]
    analysis = snap["analysis"] or {}
    tabs = {
        "Проект": [*info(snap), ("Описание", snap["project"]["description"])],
        "Входы": lines(calc["parameters"]),
        "Показатели": [("Метрика", "Значение", "Ошибка", "Единица", "Период", "Ячейка"), *metrics(snap)],
        "Денежные потоки": [("Период", "Дата Excel", "Прибыль", "Денежный поток"),
                           *((p["period"], p["date_serial"], p["profit"], p["cash"]) for p in calc["series"])],
        "Сценарии": lines(analysis.get("scenarios") or MISSING, "Сценарии"),
        "Чувствительность": lines(analysis.get("sensitivity") or MISSING, "Чувствительность"),
        "Аналитика": lines({k: analysis[k] for k in ("risks", "recommendations", "unresolved_questions")
                            if k in analysis} or MISSING, "Аналитика"),
        "Предупреждения": [("Ограничение", w) for w in snap["warnings"]] + list(lines(calc["errors"], "Ошибки")),
        "Источники": sources(snap),
    }
    for title, rows in tabs.items():
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "B2"
        for row_number, row in enumerate(rows, 1):
            for column, value in enumerate(row, 1):
                cell = sheet.cell(row_number, column, safe(value))
                # Explicit literal type also covers leading =, +, -, @ and control separators.
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if row_number == 1:
                    cell.font = Font(bold=True, color="183B56")
                sheet.column_dimensions[cell.column_letter].width = 38 if column == 1 else 34
    return book


def docx(snap):
    doc = Document()
    analysis = snap["analysis"] or {}
    doc.add_heading(safe(snap["project"]["name"]), 0)
    doc.add_paragraph(NOTICE)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.add_run("KONTUR · ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)

    def table(headers, rows):
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Light Shading Accent 1"
        for cell, label in zip(table.rows[0].cells, headers, strict=True):
            cell.text = label
        for row in rows:
            for cell, value in zip(table.add_row().cells, row, strict=True):
                cell.text = safe(value)

    table(("Поле", "Значение"), info(snap))
    doc.add_heading("Описание проекта", 1)
    doc.add_paragraph(safe(snap["project"]["description"] or MISSING))
    for title in ("Бизнес-модель", "Рынок и источники", "План реализации", "CAPEX",
                  "Персонал и ФОТ", "Операционные расходы", "Выручка"):
        doc.add_heading(title, 1)
        doc.add_paragraph(MISSING)
    doc.add_heading("Финансовые показатели", 1)
    table(("Метрика", "Значение", "Ошибка", "Единица", "Период", "Ячейка"), metrics(snap))
    for title, key in (("Сценарный анализ", "scenarios"), ("Чувствительность", "sensitivity"),
                       ("Риски", "risks"), ("Рекомендации", "recommendations"),
                       ("Нерешённые вопросы", "unresolved_questions")):
        doc.add_heading(title, 1)
        table(("Поле", "Значение"), lines(analysis.get(key) or MISSING, title))
    doc.add_heading("Источники и ограничения", 1)
    table(("Источник", "Значение"), [*sources(snap), *lines(snap["warnings"], "Ограничения"),
                                     *lines(snap["calculation"]["errors"], "Ошибки")])
    return doc


def pptx(snap):
    deck = Presentation()
    analysis = snap["analysis"] or {}

    def add(title, values):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = title
        box = slide.shapes.add_textbox(Inches(.55), Inches(1.55), Inches(8.9), Inches(5.1))
        box.text_frame.word_wrap = True
        for i, value in enumerate(values):
            p = box.text_frame.paragraphs[0] if not i else box.text_frame.add_paragraph()
            p.text = safe(value)
            p.font.size = Pt(19)
            p.space_after = Pt(11)
        foot = slide.shapes.add_textbox(Inches(.55), Inches(7), Inches(8.9), Inches(.3))
        foot.text_frame.text = "KONTUR · Исследовательский статус"

    def paged(title, rows):
        # Split long self-contained lines before pagination so no text is silently cut off.
        wrapped = []
        for value in rows:
            value = safe(value)
            wrapped.extend(value[i:i + 105] for i in range(0, len(value), 105))
        for index in range(0, len(wrapped), 7):
            add(title if not index else f"{title} · продолжение", wrapped[index:index + 7])

    paged("Инвестиционный обзор", [snap["project"]["name"], NOTICE, *[f"{k}: {v}" for k, v in info(snap)[1:6]]])
    paged("Проблема и решение", [snap["project"]["description"] or MISSING])
    add("Рынок и бизнес-модель", [MISSING])
    add("Финансовая структура", ["Источник: сохранённый исследовательский расчёт.",
                                 f"Идентификатор: {snap['calculation']['id']}"])
    values = list(metrics(snap))
    if not values:
        add("Ключевые показатели", [MISSING])
    for offset in range(0, len(values), 6):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Ключевые показатели" if not offset else "Ключевые показатели · продолжение"
        rows = [("Метрика", "Значение", "Единица и период", "Ячейка и ошибка")]
        rows.extend((key, value, f"{unit} · {period}", f"{address} · {error}" if error != "Нет данных" else address)
                    for key, value, error, unit, period, address in values[offset:offset + 6])
        table = slide.shapes.add_table(len(rows), 4, Inches(.5), Inches(1.55), Inches(9), Inches(4.9)).table
        for column, width in zip(table.columns, (1.45, 1.8, 2.45, 3.3), strict=True):
            column.width = Inches(width)
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                cell = table.cell(i, j)
                cell.text = safe(value)
                cell.text_frame.word_wrap = True
                cell.text_frame.paragraphs[0].font.size = Pt(13)
    points = [point for point in snap["calculation"]["series"]
              if type(point["cash"]) in {int, float}]
    if points:
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Денежный поток · исследовательский расчёт"
        chart = CategoryChartData()
        chart.categories = [str(point["period"]) for point in points]
        chart.add_series("Денежный поток", [point["cash"] for point in points])
        slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(.6), Inches(1.6),
                               Inches(8.8), Inches(4.9), chart)
    for title, key, field in (("Сценарии", "scenarios", "id"), ("Риски", "risks", "description"),
                              ("Рекомендации", "recommendations", "action")):
        paged(title, [f"{item.get(field, MISSING)} · {item.get('review') or item.get('kind') or item.get('state', '')}"
                      for item in analysis.get(key, [])] or [MISSING])
    paged("Источники и ограничения", [*(f"{key}: {value}" for key, value in sources(snap)), *snap["warnings"]])
    add("Итог", ["Исследовательские материалы требуют проверки.",
                 f"Состояние расчёта: {snap['calculation']['state']}.",
                 f"Состояние аналитики: {analysis.get('overall_status', 'Нет данных')}."])
    return deck


def render(kind, snapshot):
    raw = BytesIO()
    if kind == "xlsx" and snapshot.get("template") in {TEMPLATES["xlsx"], "financial-report/2"}:
        from .finance_xlsx import report

        report(snapshot, safe).save(raw)
    else:
        {"xlsx": xlsx, "docx": docx, "pptx": pptx}[kind](snapshot).save(raw)
    normalized = BytesIO()
    with ZipFile(raw) as source, ZipFile(normalized, "w") as target:
        for name in sorted(source.namelist()):
            payload = source.read(name)
            if name == "docProps/core.xml":
                # Core timestamps supplied by Office libraries otherwise depend on the clock.
                import re
                payload = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:[^>]+>)",
                                 rb"\g<1>2000-01-01T00:00:00Z\g<2>", payload)
            target.writestr(ZipInfo(name), payload, compress_type=ZIP_DEFLATED)
    data = normalized.getvalue()
    if not 0 < len(data) <= 8 * 1024 * 1024:
        raise ValueError("file size")
    opened = {"xlsx": lambda stream: load_workbook(stream, read_only=True),
              "docx": Document, "pptx": Presentation}[kind](BytesIO(data))
    if kind == "xlsx":
        opened.close()
    return data
