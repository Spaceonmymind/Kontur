"""Readable values-only report from a persisted research calculation."""

from math import isfinite

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel

METRICS = {
    "NPV": "Чистая приведённая стоимость, руб.",
    "FCF": "Свободный денежный поток, руб.",
    "XIRR": "Внутренняя норма доходности",
    "PP": "Срок окупаемости, мес.",
    "ROI": "Рентабельность инвестиций",
    "PI": "Индекс прибыльности",
}
MONEY = "#,##0.00 [$₽-419];[Red]-#,##0.00 [$₽-419];0.00 [$₽-419]"
PERCENT = '0.00%;[Red]-0.00%;0.00%'
DATE = "dd.mm.yyyy"
NUMBER = "#,##0.00"


def report(snapshot, literal):
    book = Workbook()
    book.remove(book.active)
    calc = snapshot["calculation"]
    project = snapshot["project"]
    metrics = {key.removeprefix("M-"): value for key, value in calc["metrics"].items()}

    def add(title, headers, rows, formats=(), widths=()):
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "B2"
        for index, row in enumerate((headers, *rows), 1):
            for col, value in enumerate(row, 1):
                cell = sheet.cell(index, col)
                if isinstance(value, str):
                    cell.value = literal(value)
                    cell.data_type = "s"
                elif value is not None:
                    cell.value = value
                cell.alignment = Alignment(vertical="top", wrap_text=col == 1 or isinstance(value, str))
                if index == 1:
                    cell.font = Font(name="Aptos", bold=True, color="FFFFFF", size=11)
                    cell.fill = PatternFill("solid", fgColor="243344")
                else:
                    cell.font = Font(name="Aptos", size=11)
                    if index % 2 == 0:
                        cell.fill = PatternFill("solid", fgColor="EEF3F8")
                    if col <= len(formats) and formats[col - 1]:
                        cell.number_format = formats[col - 1]
        sheet.row_dimensions[1].height = 25
        for col in range(1, len(headers) + 1):
            sheet.column_dimensions[get_column_letter(col)].width = widths[col - 1] if col <= len(widths) else 25
        return sheet

    overview = add("Обзор", ("Показатель", "Значение", "Примечание"), [
        ("Проект", project["name"], None),
        ("Версия проекта", project.get("number"), None),
        ("Сценарий", snapshot["scenario"] or "Базовый", None),
        ("Назначение", ("Отчёт прототипа ИФТП" if calc.get("case") == "iftp_prototype_v1" else "Учебный финансовый отчёт"), "Значения сохранённого расчёта"),
        *((label, metrics[key]["value"], "Нет результата" if metrics[key]["error"] else None)
          for key, label in METRICS.items() if key in metrics),
    ], widths=(39, 39, 52))
    for row in overview.iter_rows(min_row=6):
        label = row[0].value
        if label in {METRICS["NPV"], METRICS["FCF"]}:
            row[1].number_format = MONEY
        elif label in {METRICS["XIRR"], METRICS["ROI"]}:
            row[1].number_format = PERCENT
        elif label == METRICS["PI"]:
            row[1].number_format = NUMBER

    for title, columns in (
        ("Выручка и расходы", (("revenue", "Выручка"), ("cost", "Себестоимость"),
                               ("marketing", "Коммерческие расходы"), ("profit", "Чистая прибыль"))),
        ("CAPEX и ФОТ", (("investment_paid", "Инвестиционные платежи"), ("payroll_paid", "Выплаты персоналу"))),
        ("Денежные потоки", (("cash", "Денежный поток без финансирования"),)),
    ):
        periods = calc["series"]
        visible = [(key, label) for key, label in columns if any(p.get(key) is not None for p in periods)]
        if not visible:
            continue
        rows = []
        for period in periods:
            serial = period.get("date_serial")
            date = from_excel(serial) if isinstance(serial, (float, int)) and isfinite(serial) and 1 <= serial < 2958466 else None
            rows.append((period["period"], date, *(period.get(key) for key, _ in visible)))
        sheet = add(title, ("Месяц проекта", "Дата", *(label for _, label in visible)), rows,
                    (None, DATE, *((MONEY,) * len(visible))))
        chart = LineChart()
        chart.title = title
        chart.y_axis.title = "₽"
        chart.x_axis.title = "Месяц проекта"
        chart.add_data(Reference(sheet, min_col=3, max_col=2 + len(visible), min_row=1, max_row=len(rows) + 1),
                       titles_from_data=True)
        chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=len(rows) + 1))
        sheet.add_chart(chart, f"{get_column_letter(4 + len(visible))}2")

    comparisons = calc.get("comparisons", [])
    if comparisons:
        sheet = add("Сравнение сценариев", ("Сценарий", "Показатель", "Расчёт отчёта", "Расчёт сравнения"), comparisons,
                    widths=(31, 39, 27, 27))
        for row in sheet.iter_rows(min_row=2):
            label = row[1].value
            fmt = PERCENT if label in {METRICS["XIRR"], METRICS["ROI"]} else MONEY if label in {METRICS["NPV"], METRICS["FCF"]} else NUMBER
            row[2].number_format = row[3].number_format = fmt
    add("Допущения и ограничения", ("Параметр", "Значение", "Источник"), [
        *calc.get("report_assumptions", []),
        ("Назначение", ("Методология прототипа на основе исходной книги ИФТП." if calc.get("case") == "iftp_prototype_v1" else "Учебный расчёт."), None),
        ("Расчёт", "Формулы содержатся в отдельном шаблоне ИФТП.", None),
        *([("Показатели", "Часть значений недоступна для выбранных входов.", None)] if calc.get("errors") else []),
    ], widths=(45, 70, 32))
    if snapshot.get("generated"):
        from .export_templates import info, sources
        add("Проект", ("Свойство", "Значение"), [
            *info(snapshot), ("Методика", calc["contract"]), ("Сформирован", snapshot["generated"])
        ], widths=(32, 85))
        rows = [(k, v, "Не указана", "Снимок расчёта", "Метаданные", calc["id"])
                for k, v in sources(snapshot)]
        for key, value in calc["parameters"].items():
            rows.append((key, str(value), "Не указана", calc["bundle"], calc["confirmation"], calc["id"]))
        for key, value, origin in calc.get("report_assumptions", []):
            rows.append((key, value, "Не указана", origin, calc["confirmation"], calc["id"]))
        add("Источники", ("Параметр / ID", "Значение", "Дата получения", "Происхождение",
                          "Подтверждение", "Расчёт"), rows, widths=(44, 44, 22, 38, 28, 42))
    return book
