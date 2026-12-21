"""Display only. Coordinates, input flags, formulas and underlying values stay intact."""

from datetime import date
from functools import lru_cache
from math import ceil

NAVY, INK, LINE, ICE, TEAL = "17334C", "15324A", "B7C9D7", "F1F6FA", "CDECE9"


def signed(fmt):
    return f"{fmt};[Red]-{fmt};{fmt}"


MONEY = signed('#,##0.00" ₽"')
COUNT = signed("#,##0")
RATE = signed("0.00##%")
RATIO = signed("0.0000")
# Frozen panes, calendar origin (column, row), additional headers and subtotals.
PLAN, CAP, PAY = "План проекта", "Капитальные затраты", "ФОТ"
COST, FUND, REPORT = "Расходы и Выручка", "Финансирование и Налоги", "ОФР + ОДДС"
PANES = {
    PLAN: "D11",
    CAP: "C7",
    PAY: "D7",
    COST: "D6",
    FUND: "D6",
    REPORT: "D6",
    "Обзор": "B7",
    "Выплаты": "E2",
    "Монетизация": "C2",
    "Продажи": "C2",
    "Спрос": "C2",
    "Когорты": "C2",
    "Источники": "C2",
}
CAL = {
    "Выплаты": (5, 1),
    PLAN: (4, 9),
    PAY: (8, 4),
    COST: (5, 4),
    FUND: (4, 4),
    REPORT: (4, 4),
    "Регистр": (2, 1),
    "Условия": (2, 19),
}
HEAD = {
    "Обзор": (6,),
    PLAN: (9, 10, 12),
    CAP: (6,),
    PAY: (4, 5, 6),
    COST: (4, 5),
    FUND: (4, 5),
    REPORT: (4, 5),
    "Условия": (10, 11, 19),
}
TOTAL = {
    "Обзор": (10, 20, 22, 29, 31),
    CAP: (15,),
    PAY: (61,),
    COST: (31, 51),
    FUND: (12, 14, 35),
    REPORT: (13, 16, 21, 22, 35, 44, 45, 46, 47, 53, 58, 62, 66, 67, 68),
    "Регистр": (30, 59, 60, 61),
}
WIDTH = {
    "Выплаты": [38, 36, 20, 26],
    "Обзор": [44, 34, 21, 23, 22, 17, 26],
    "Источники": [40, 48, 38, 21, 22, 44, 25, 24, 24, 66],
    "Условия": [43, 30],
    "Регистр": [40],
    "Монетизация": [38, 24],
    "Спрос": [38],
    "Продажи": [38],
    "Чувствительность": [53],
    PAY: [4, 36, 13, 14, 22, 23, 5],
    CAP: [4, 42, 18, 24, 18, 25, 23],
    COST: [4, 38, 6, 24],
    REPORT: [4, 40, 6],
    PLAN: [4, 40, 15],
    FUND: [4, 38, 6, 32],
}


def lines(value, width):
    return sum(max(1, ceil(len(line) / max(3, width * 0.81 - 2))) for line in value.split("\n"))


def numeric(s, r, j, people):
    if s == "Обзор":
        if r in (3, 5) or (7 <= r <= 10 and j == 4) or r in (19, 28, 29, 30, 31):
            return COUNT
        if r == 21 or (7 <= r <= 10 and j in (3, 5)):
            return RATE
        if j == 6:
            return RATIO
    if s == PLAN or (s in (PAY, COST, FUND, REPORT) and r == 5):
        return COUNT
    if s == CAP and j in (3, 5):
        return COUNT
    if s == PAY and (r in people or j == 4):
        return COUNT
    if s == FUND:
        if r in (15, 38):
            return RATE
        if r == 42:
            return COUNT
    if s == REPORT:
        if r in (51, 54, 56, 61):
            return RATE
        if r in (55, 59):
            return COUNT
        if r == 57:
            return RATIO
    if s == "Выплаты" and j == 3:
        return RATE
    if s == "Монетизация":
        if j in (19, 20, 21, 22):
            return RATE
        if j not in (4, 5):
            return COUNT
    if s == "Спрос":
        return COUNT
    if s == "Продажи" and j in (2, 3, 4, 9, 10, 11, 16, 17, 18, 19, 20):
        return COUNT
    if s == "Когорты" and j in (1, 2, 3, 6, 7, 8):
        return COUNT
    if s == "Базы ФОТ" and j <= 5:
        return COUNT
    if s == "Корни" and j < 5:
        return signed("0.00000000")
    if s == "Условия":
        if r in (3, 6, 7):
            return COUNT
        if r in (4, 5):
            return RATE
        if 12 <= r <= 18:
            if j == 1:
                return "0"
            if j in (2, 7):
                return COUNT
            if 8 <= j <= 14 or j >= 16:
                return RATE
    return MONEY


def ledger_format(key):
    # The ledger is generated in posting order. Rates and amounts can move
    # independently of their row numbers, so use the posting key.
    if key in ("interest", "special", "vat_rate"):
        return RATE
    if key == "avg":
        return RATIO
    if key in (
        "due",
        "compound",
        "osn",
        "on_income",
        "people",
        "annual_staff",
        "general",
    ) or key.endswith(("_hit", "_sign", "_flip")):
        return COUNT
    return MONEY


def polish(book, raw, ledger_rows=None):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as col

    first = date.fromisoformat(raw["proposals"]["A-06"]["first"])
    ledger_keys = {index: key for key, index in (ledger_rows or {}).items()}
    reserved = set()
    people = set()
    for key, path in raw["lineage"].items():
        sheet, _, address = key.partition("!")
        if sheet == PAY and address.startswith("E"):
            end = int(address[1:])
            people.add(end - 1)
            if path[0].startswith("A-08.positions.unused."):
                book[PAY].row_dimensions.group(end - 1, end, hidden=True)
        if sheet == CAP and address.startswith("C") and path[0] == "A-07.assets.unused":
            book[CAP].row_dimensions.group(int(address[1:]), hidden=True)
        if path[0] == "A-07.assets.unused" or path[0].startswith("A-08.positions.unused."):
            reserved.add(key)

    thin = Side(style="thin", color=LINE)
    year = Side(style="medium", color="168582")

    @lru_cache(None)
    def style(kind, band, left, top, text):
        fg, bg = {
            "header": ("FFFFFF", NAVY),
            "input": ("0056AF", "DAF0FF"),
            "total": ("084C50", TEAL),
            "body": (INK, ICE if band else "FFFFFF"),
        }[kind]
        return (
            Font(name="Calibri", size=11, color=fg, bold=kind != "body"),
            PatternFill("solid", fgColor=bg),
            Border(left=year if left else thin, top=year if top else thin, right=thin, bottom=thin),
            Alignment(vertical="center", wrap_text=text, horizontal="left" if text else "right"),
        )

    for ws in book:
        s = ws.title
        ws.freeze_panes = PANES.get(s, "B2")
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 85
        widths = WIDTH.get(s, [])
        start, axis = CAL.get(s, (0, 0))
        for j in range(1, ws.max_column + 1):
            ws.column_dimensions[col(j)].width = widths[j - 1] if j <= len(widths) else 24
        if s == "Обзор":
            for n in (25, 26):
                if (
                    ws.max_row >= n
                    and ws.cell(n, 1).value
                    and all(c.value is None for c in ws[n][1:])
                ):
                    ws.merge_cells(f"A{n}:G{n}")
        prior = None
        for r, row in enumerate(ws.rows, 1):
            if s == "Источники" and row[0].value in reserved:
                ws.row_dimensions.group(r, hidden=True)
            head = r == 1 or r in HEAD.get(s, ())
            total = r in TOTAL.get(s, ())
            height = 32 if head else 24 if total else 21
            if not any(c.value is not None for c in row):
                ws.row_dimensions[r].height = 7
                continue
            month = (
                row[1].value
                if s in ("Продажи", "Спрос", "Базы ФОТ")
                else row[0].value
                if s == "Когорты"
                else None
            )
            jan = (
                isinstance(month, int)
                and (month + first.month - 2) % 12 == 0
                and month != 1
                and month != prior
            )
            if s == "Продажи" and r > 1:
                # The month cell links to the plan. Each source occupies exactly 60 rows.
                jan = (first.month - 1 + (r - 2) % 60) % 12 == 0
            prior = month
            for j, c in enumerate(row, 1):
                if j == 1 and s in (PLAN, CAP, PAY, COST, FUND, REPORT) and r != 1:
                    continue
                text = c.data_type == "s" and isinstance(c.value, str)
                input_cell = c.fill.fgColor.value == "00DAF0FF"
                kind = "input" if input_cell else "header" if head else "total" if total else "body"
                boundary = bool(
                    start and r >= axis and j >= start and (first.month - 1 + j - start) % 12 == 0
                )
                c.font, c.fill, c.border, c.alignment = style(kind, r % 2, boundary, jan, text)
                if text:
                    width = ws.column_dimensions[col(j)].width
                    if (
                        r == 1
                        and j == 1
                        and width == 4
                        or s == "Обзор"
                        and j == 1
                        and r in (11, 12, 13, 14, 15, 16, 17, 25, 26)
                    ):
                        width = 110
                    height = max(height, lines(c.value, width) * 16 + 9)
                elif c.value is not None or input_cell:
                    if r == axis and j >= start:
                        c.number_format = "dd.mm.yyyy"
                    elif s == "Регистр":
                        c.number_format = ledger_format(ledger_keys.get(r, ""))
                    else:
                        c.number_format = numeric(s, r, j, people)
            ws.row_dimensions[r].height = min(408, height)
