"""Read-only section projections over validated IFTP author inputs. No project metrics."""

from io import BytesIO

from financial_engine import profile22
from . import agent_inputs as a

COSTS = {
    "infrastructure_month": "Инфраструктура",
    "utilities_month": "Коммунальные расходы",
    "telecom_month": "Связь",
    "licenses_year": "Лицензии",
    "insurance_year": "Страхование",
    "support_month": "Сопровождение",
    "administration_month": "Управление",
    "other_quarter": "Прочие квартальные",
    "other_year": "Прочие годовые",
    "marketing_month": "Маркетинг",
}
PERIOD = {"month": "месяц", "quarter": "квартал", "year": "год"}
CASES = ("Пессимистичный", "Базовый", "Оптимистичный")


def project(proposals, pins, horizon):
    """Project only complete, validated roles. Never pad missing roles with defaults."""
    typed = {k: a.ROLES[k].model_validate(v) for k, v in proposals.items()}
    active = {k: v for k, v in pins.items() if k.split(".")[0] in typed}
    data, _ = a.pinned(typed, active)
    if "A-06" in data and "A-06.first" not in active:
        data["A-06"]["first"] = horizon
    typed = {k: a.ROLES[k].model_validate(v) for k, v in data.items()}
    sections = []

    def add(title, columns, rows, chart=None):
        sections.append(dict(title=title, columns=columns, rows=rows, chart=chart))

    plan = typed.get("A-06")
    if plan:
        if (
            plan.first.day != 1
            or not 2000 <= plan.first.year <= 2099
            or sum(x.months for x in plan.stages) >= plan.launch
        ):
            raise ValueError("Invalid calendar")
        add(
            "План реализации",
            ["Начало", "Старт продаж, месяц"],
            [[plan.first.isoformat(), plan.launch]],
        )
    if plan and (team := typed.get("A-08")):
        people = []
        tax = typed.get("A-11")
        for pos in team.positions.values():
            counts = a.expand(pos.people, 1)
            pay = [pos.salaries.get(str(i + 1), pos.net_rub_month) for i in range(60)]
            people.append((counts, pay))
        if people:
            add(
                "Должности",
                ["Позиция", "Оклад на руки, ₽/мес.", "Численность в конце"],
                [
                    [p.title, p.net_rub_month, counts[-1]]
                    for p, (counts, _) in zip(team.positions.values(), people)
                ],
            )
            rows = []
            for i in range(60):
                dt = a.add_months(plan.first, i)
                row = [
                    dt.strftime("%m.%Y"),
                    sum(c[i] for c, _ in people),
                    sum(c[i] * p[i] for c, p in people),
                ]
                if tax:
                    start = max(0, i + 1 - dt.month)
                    rule = profile22.rates(dt.year)
                    items = [
                        profile22.payroll(
                            c[start : i + 1],
                            p[start : i + 1],
                            rule["ceiling"],
                            rule["it" if tax.it_tariff else "normal"],
                            rule["it_extra" if tax.it_tariff else "extra"],
                            tax.injury_rate,
                            lambda j, k, v: v,
                        )
                        for c, p in people
                    ]
                    row += [round(sum(r[k] for r in items), 2) for k in ("gross_pay", "payroll")]
                rows.append(row)
            add(
                "Команда и выплаты",
                ["Месяц", "Человек", "На руки, ₽"]
                + (["Начислено, ₽", "С взносами, ₽"] if tax else []),
                rows,
                2,
            )
    if assets := typed.get("A-07"):
        add(
            "Капитальные затраты · первичная закупка",
            ["Актив", "Единиц", "Цена, ₽", "Сумма, ₽", "Срок, мес."],
            [
                [v.name, v.quantity, v.rub_per_unit, v.quantity * v.rub_per_unit, v.life_months]
                for v in assets.assets.values()
            ],
        )
    if costs := typed.get("A-09"):
        add(
            "Операционные расходы",
            ["Статья", "Период", "Сумма, ₽"],
            [[label, PERIOD[k.split("_")[-1]], getattr(costs, k)] for k, label in COSTS.items()],
        )
    if plan and (sales := typed.get("A-10")):
        if typed["A-03"].offers != {k: v.kind for k, v in sales.offers.items()} or any(
            v.price_basis is None for v in sales.offers.values()
        ):
            raise ValueError("Invalid offer")
        linked = any(o.shares for o in sales.offers.values())
        add(
            "Тарифы",
            ["Позиция", "Единица", "Цена, ₽", "НДС", "Прямые, ₽"]
            + (["Из них фикс. часть, ₽"] if linked else []),
            [
                [
                    v.name,
                    v.unit,
                    v.price,
                    "включён" if v.price_basis == "gross" else "сверх",
                    a.direct_kopecks(v.price * 100, v.direct, v.shares) / 100,
                ] + ([v.direct] if linked else [])
                for v in sales.offers.values()
            ],
        )
        shares = [[v.name, name, round(rate * 100, 4), a.payment_kopecks(v.price * 100, rate) / 100]
                  for v in sales.offers.values() for name, rate in sorted(v.shares.items())]
        if shares:
            add("Выплаты от цены", ["Источник", "Выплата", "Доля, %", "При стартовой цене, ₽"], shares)
        for case, label in zip(a.CASES, CASES, strict=True):
            sources, terms = a.commercial_inputs(plan, sales, case, active, True, horizon)
            schedule = a.commercial_plan(plan.first, sources, terms=terms)
            add(
                "Договорный прогноз · " + label,
                ["Месяц", "Начислено, ₽", "Прямые, ₽", "Поступления, ₽"],
                [
                    [
                        a.add_months(plan.first, i).strftime("%m.%Y"),
                        *[
                            sum(v["months"][i][k] for v in schedule.values()) / 100
                            for k in ("revenue", "direct", "cash")
                        ],
                    ]
                    for i in range(60)
                ],
                1,
            )
            for key, source in schedule.items():
                months = source["months"]
                if "monthly_churn" in months[0]:
                    add(
                        f"Подписка · {label} · {sales.offers[key].name}",
                        ["Месяц", "Активные", "Истекли", "Продлены", "Выбыло", "Новые", "Отток, %"],
                        [
                            [
                                a.add_months(plan.first, i).strftime("%m.%Y"),
                                m["active_clients"],
                                m["expired"],
                                m["renewals"],
                                m["lost"],
                                m["new_clients"],
                                m["monthly_churn"] * 100,
                            ]
                            for i, m in enumerate(months)
                        ],
                    )
    if tax := typed.get("A-11"):
        add(
            "Налоги · предложение",
            ["Режим", "Травматизм, %"],
            [[tax.regime, tax.injury_rate * 100]],
        )
    if funding := typed.get("A-12"):
        profile22.validate(data["A-12"])
        add(
            "Финансирование · условия",
            ["Собственные средства, ₽", "Месяц", "Ставка, %", "Дисконт, %"],
            [
                [
                    funding.equity_rub,
                    funding.equity_month,
                    funding.interest * 100,
                    funding.discount * 100,
                ]
            ],
        )
        movements = [
            (int(m), label, rub)
            for field, label in (
                ("draw", "Получение займа"),
                ("repayment", "Погашение займа"),
                ("investment", "Вложения инвесторов"),
                ("distribution", "Выплаты инвесторам"),
            )
            for m, rub in getattr(funding, field).items()
        ]
        if movements:
            add(
                "Заявленный график финансирования",
                ["Месяц", "Операция", "Сумма, ₽"],
                sorted(movements),
            )
    return data, sections


def report(state, name, date):
    from .analysis_scope import BLOCKS

    sections = []
    for _, (title, target, *_) in BLOCKS.items():
        text = state.get("reading", {}).get("A-" + target)
        if text:
            sections.append(dict(title=title, lines=[text], urls=[]))
    for block in state["sections"]:
        sections.append(
            dict(
                title=block["title"],
                lines=[],
                urls=[],
                table=[block["columns"], *[[str(x) for x in r] for r in block["rows"]]],
            )
        )
    return dict(
        name=name,
        title="Выборочный анализ · неполный состав",
        date=date,
        notice=("Контрольные ответы. " if state["chat_mode"] == "mock" else "")
        + "Предварительные данные. Полная финансовая модель не рассчитана. Прогноз указан в базе цен договоров. Выплаты на руки не включают начисления.",
        sections=sections,
        bars=[],
    )


def spreadsheet(book, sections):
    import xlsxwriter

    buf = BytesIO()
    with xlsxwriter.Workbook(
        buf, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    ) as wb:
        from datetime import datetime
        from functools import lru_cache
        from .excel_presentation import NAVY, ICE, LINE, INK, COUNT, MONEY, signed, lines

        @lru_cache(None)
        def fmt(kind, number="General", jan=False):
            header = kind == "head"
            props = dict(
                font_name="Calibri",
                font_size=11,
                bold=header or kind == "title",
                font_color="#FFFFFF" if header else "#" + INK,
                bg_color="#" + NAVY if header else "#FFFFFF" if kind == "plain" else "#" + ICE,
                text_wrap=number == "General",
                valign="vcenter",
                border=1,
                border_color="#" + LINE,
                num_format=number,
            )
            if jan:
                props.update(top=2, top_color="#168582")
            return wb.add_format(props)

        sheet = wb.add_worksheet("Выборочный анализ")
        sheet.hide_gridlines(2)
        sheet.freeze_panes(2, 1)
        sheet.set_column(0, 0, 44)
        sheet.set_column(1, 1, 88)
        for i, k in enumerate(("name", "title", "notice", "date")):
            sheet.merge_range(i, 0, i, 1, book[k], fmt("head" if i < 2 else "shade"))
            sheet.set_row(i, max(32, lines(book[k], 132) * 16 + 10))
        row = 5
        for s in book["sections"]:
            if s["lines"]:
                sheet.write_string(row, 0, s["title"], fmt("title"))
                sheet.write_string(row, 1, s["lines"][0], fmt("plain"))
                sheet.set_row(
                    row, min(408, max(lines(s["title"], 44), lines(s["lines"][0], 88)) * 16 + 14)
                )
                row += 1
        for n, s in enumerate(sections):
            safe = "".join(" " if c in "[]:*?/\\'" else c for c in s["title"])
            sheet = wb.add_worksheet(str(n + 1) + " " + safe[:25])
            sheet.hide_gridlines(2)
            sheet.set_column(0, 0, 42)
            sheet.set_column(1, len(s["columns"]) - 1, 26)
            sheet.write_row(0, 0, s["columns"], fmt("head"))
            sheet.set_row(0, 44)
            sheet.freeze_panes(1, 1)
            for i, row in enumerate(s["rows"], 1):
                jan = i > 1 and str(row[0]).startswith("01.") and s["columns"][0] == "Месяц"
                height = 24
                for j, (key, value) in enumerate(zip(s["columns"], row, strict=True)):
                    number = "General"
                    if isinstance(value, (float, int)):
                        # Rates in the partial table are already in percentage points.
                        number = (
                            MONEY if "₽" in key else signed('0.00##"%"') if "%" in key else COUNT
                        )
                    elif isinstance(value, str):
                        if key in ("Месяц", "Начало"):
                            try:
                                value = datetime.strptime(
                                    value, "%m.%Y" if key == "Месяц" else "%Y-%m-%d"
                                )
                                number = "mm.yyyy" if key == "Месяц" else "dd.mm.yyyy"
                            except ValueError:
                                pass
                        if number == "General":
                            height = max(height, lines(value, 26 if j else 42) * 16 + 10)
                    sheet.write(i, j, value, fmt("plain" if i % 2 else "shade", number, jan))
                sheet.set_row(i, min(408, height))
    return buf.getvalue()
