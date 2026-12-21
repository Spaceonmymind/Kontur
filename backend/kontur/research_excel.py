"""Editable IFTP-2.0 author profile. Only pinned rules and server-side inputs."""

from io import BytesIO
import re
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.datavalidation import DataValidation
from . import agent_inputs as a, clean_inputs as c
from .finance_adapter import bundle

SCENARIO_KEYS = a.CASES
CASES = ("Пессимистичный", "Базовый", "Оптимистичный")
FMT = "#,##0.00;[Red](#,##0.00);0.00"


def cohort_sheet(book, raw, flow, terms, sales, report, fund, edit):
    # Cumulative integer-kopeck postings for each cohort; never bill future volumes.
    helper = book.create_sheet("Когорты")
    helper.append(
        [
            "Месяц",
            "Старт",
            "Возраст",
            "Сумма",
            "Прямые",
            "Срок",
            "Интервал",
            "Лаг",
            "Признано",
            "Расход",
            "Счёт",
            "Оплата",
            "Дебиторы",
            "Авансы",
        ]
    )
    terms["G1"] = "Срок услуги, мес."
    for j, key in enumerate(
        ["Истекло", "Продления", "Новые", "Дебиторы", "Авансы", "Выставлено"], 9
    ):
        flow.cell(1, j, key)
    flow["G1"] = "Признано, ₽"
    flow["H1"] = "Получено, ₽"
    flow["D1"] = "Заключено / оплачиваемые единицы"
    flow["E1"] = "Сумма договоров"
    offers = raw["proposals"]["A-10"]["offers"]
    if any(o.get("shares") for o in offers.values()):
        payouts = book.create_sheet("Выплаты")
        payouts.append(["Источник", "Выплата за продажу", "Доля тарифа", "За единицу при стартовой цене, ₽",
                        *[f"='ОФР + ОДДС'!{col(m + 4)}4" for m in range(60)]])
        valid_rate = DataValidation(type="decimal", operator="between", formula1="0", formula2="1",
                                    allow_blank=False, showErrorMessage=True)
        valid_rate.error = "Введите долю от 0 до 100%."
        payouts.add_data_validation(valid_rate)
        terms["E1"] = "Фикс. расход за единицу, ₽"
        flow["U1"] = "Выплаты от цены, ₽"
    h = 1
    for idx, key in enumerate(sorted(raw["terms"])):
        policy = raw["terms"][key]
        active = policy["basis"] == "active"
        i = idx + 2
        t = "'Монетизация'!"
        linked = offers[key].get("shares", {})
        if linked:
            first_payment = payouts.max_row + 1
            for name, rate in sorted(linked.items()):
                row = payouts.max_row + 1
                payouts.cell(row, 1, f"={t}A{i}")
                payouts.cell(row, 2, name).data_type = "s"
                edit(payouts.cell(row, 3), rate)
                valid_rate.add(payouts.cell(row, 3))
                payouts.cell(row, 4, f"=ROUND({t}D{i}*$C{row},2)")
            last_payment = payouts.max_row
        terms[f"G{i}"] = policy["service_months"]
        term = f"{t}G{i}"
        bill = f"{t}F{i}"
        lag = f"{t}H{i}"
        offer = raw["proposals"]["A-10"]["offers"][key]
        monthly = active and offer["kind"] == "SUBSCRIPTION" and policy["term"] == offer["interval"] == offer["recognition"] == 1
        if monthly:
            valid = DataValidation(type="decimal", operator="between", formula1="0",
                                   formula2="1", allow_blank=True, showErrorMessage=True)
            valid.error = "Введите долю от 0 до 1, например 1%."
            terms.add_data_validation(valid)
            for letter, case, label in zip("STU", SCENARIO_KEYS, CASES, strict=True):
                terms[f"{letter}1"] = "Отток в месяц · " + label
                cell = terms[f"{letter}{i}"]
                edit(cell, offer.get("monthly_churn", {}).get(case))
                valid.add(cell)
            terms["V1"] = "Отток · выбранный сценарий"
            ref = f"INDEX(S{i}:U{i},1,'Обзор'!B5)"
            terms[f"V{i}"] = f'=IF(ISBLANK({ref}),"",IF(AND(ISNUMBER({ref}),{ref}>=0,{ref}<=1,ROUND({ref},6)={ref},G{i}=1,F{i}=1),{ref},NA()))'
            for letter, label in zip("PQRST", ("Отток, млн. долей", "По ставке", "Остаток, млн. долей", "Выбыло", "Из них сверх ставки"), strict=True):
                flow[letter+"1"] = label
        first = 2 + 60 * idx
        for m in range(60):
            r = first + m
            if active:
                flow[f"I{r}"] = (
                    f"=IF({term}>{m},0,INDEX(D{first}:D{max(first, r - 1)},MAX(1,{m + 1}-{term})))"
                    if m
                    else 0
                )
                prior = f"C{r - 1}" if m else "0"
                signed = f"C{r}-{prior}+I{r}"
                flow[f"D{r}"] = f"=IF({signed}<0,NA(),{signed})"
                if monthly:
                    carry = f"R{r - 1}" if m else "0"
                    flow[f"P{r}"] = f'=IF({t}V{i}="",0,ROUND({t}V{i}*1000000,0))'
                    flow[f"Q{r}"] = f"=INT((I{r}*P{r}+{carry}+500000)/1000000)"
                    flow[f"R{r}"] = f"=I{r}*P{r}+{carry}-Q{r}*1000000"
                    flow[f"J{r}"] = f"=MIN(D{r},I{r}-Q{r})"
                    flow[f"S{r}"] = f"=I{r}-J{r}"
                    flow[f"T{r}"] = f"=S{r}-Q{r}"
                else:
                    flow[f"J{r}"] = f"=MIN(D{r},I{r})"
                flow[f"K{r}"] = f"=D{r}-J{r}"
            tariff = f"O{r}" if raw["proposals"]["A-10"]["offers"][key].get("price_changes") else f"{t}D{i}"
            flow[f"E{r}"] = (
                f"=IF(OR({term}<1,{term}>60,INT({term})<>{term},{bill}<1,INT({bill})<>{bill},{lag}<0,INT({lag})<>{lag},MOD({term if active else '1'},{bill})<>0,C{r}<0,INT(C{r})<>C{r},{tariff}<0,{t}E{i}<0),NA(),D{r}*{tariff})"
            )
            cost = {"excess": "D", "all": "C", "payroll": None}[policy["cost_basis"]]
            if active:
                cost = "D"
            if linked:
                rate_col = col(m + 5)
                quoted = f"'Продажи'!O{r}" if tariff == f"O{r}" else tariff
                for row in range(first_payment, last_payment + 1):
                    rate = f"$C{row}"
                    # Per beneficiary and per billable unit, before cohort allocation.
                    payouts.cell(row, m + 5, (
                        f"=IF(AND(ISNUMBER({rate}),{rate}>=0,{rate}<=1,ROUND({rate},6)={rate}),"
                        f"'Продажи'!D{r}*ROUND({quoted}*{rate},2),NA())"
                    ))
                flow[f"U{r}"] = f"=SUM('Выплаты'!{rate_col}{first_payment}:{rate_col}{last_payment})"
            start = h + 1
            for n in range(m + 1):
                a = first + n
                h += 1
                price = f"'Продажи'!E{a}"
                direct = f"'Продажи'!{cost}{a}*{t}E{i}" if cost else "0"
                if linked:
                    direct += f"+'Продажи'!U{a}"
                duration = f"F{h}" if active else "1"

                def payment(elapsed):
                    return f"=QUOTIENT(ROUND(D{h}*100,0)*MIN({duration},MAX(0,INT(({elapsed})/G{h})+1)*G{h}),{duration})/100"

                helper.append(
                    [
                        m + 1,
                        n + 1,
                        m - n,
                        "=" + price,
                        "=" + direct,
                        "=" + term,
                        "=" + bill,
                        "=" + lag,
                        f"=QUOTIENT(ROUND(D{h}*100,0)*MIN(F{h},C{h}+1),F{h})/100",
                        f"=QUOTIENT(ROUND(E{h}*100,0)*MIN(F{h},C{h}+1),F{h})/100",
                        payment(f"C{h}"),
                        payment(f"C{h}-H{h}"),
                        f"=MAX(0,I{h}-L{h})",
                        f"=MAX(0,L{h}-I{h})",
                    ]
                )
            for out, src in zip("GFNHLM", "IJKLMN", strict=True):
                value = f"SUM('Когорты'!{src}{start}:{src}{start + m})"
                if m and out not in "LM":
                    value += f"-SUM('Когорты'!{src}{start - m}:{src}{start - 1})"
                flow[out + str(r)] = "=" + value
    for m in range(60):
        x, y = col(4 + m), col(5 + m)

        def aggregate(key):
            return (
                "=SUM("
                + ",".join(f"'Продажи'!{key}{2 + m + 60 * i}" for i in range(len(raw["terms"])))
                + ")"
            )

        sales[y + "51"] = aggregate("G")
        report[x + "21"] = aggregate("H")
        report[x + "64"] = aggregate("L")
        report[x + "65"] = aggregate("M")
        if m:
            fund[x + "9"] = (
                "=SUM("
                + ",".join(
                    f"IF(MOD({m},'Капитальные затраты'!E{i})=0,'Капитальные затраты'!F{i},0)"
                    for i in range(7, 15)
                )
                + ")"
            )
    report["B64"] = "Дебиторская задолженность"
    report["B65"] = "Авансы покупателей"
    report["D28"] = "=-SUM('Расходы и Выручка'!E16:E19,'Расходы и Выручка'!E25:E28)"


def build(path, meta, raw, models):
    data, sha = bundle(path)
    if sha != meta["bundle"] or len(models) != 3:
        raise ValueError("Incompatible calculation")
    from .report_language import render
    book = Workbook()
    summary = book.active
    summary.title = "Обзор"

    def sheet(title, header=()):
        ws = book.create_sheet(title.rstrip("!"))
        if header:
            ws.append(header)
        return ws

    plan, cap, staff, sales, fund, report = [
        sheet(x) for x in (c.PLAN, c.CAPEX, c.STAFF, c.SALES, c.FUND, c.REPORT)
    ]
    terms = sheet(
        "Монетизация",
        [
            "Источник",
            "Единица",
            "Старт, мес.",
            "Цена, ₽",
            "Прямые, ₽",
            "Интервал",
            "Признание, мес.",
            "Оплата, мес.",
            "Включено",
            "Пакет",
            "Тип",
        ],
    )
    demand = sheet("Спрос", ["Источник", "С месяца", *CASES, "Выбрано"])
    flow = sheet(
        "Продажи",
        [
            "Источник",
            "Месяц",
            "Объём",
            "К оплате",
            "Начислено, ₽",
            "Затраты, ₽",
            "Мес. признания",
            "Мес. оплаты",
        ],
    )
    origin = sheet(
        "Источники",
        [
            "Вход / связь",
            "Параметр",
            "Значение снимка",
            "Единица",
            "Период",
            "Источник",
            "Дата получения",
            "Происхождение",
            "Статус",
            "Основание",
        ],
    )

    def literal(cell, value):
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"

    def edit(cell, value):
        literal(cell, value)
        cell.font = Font(color="0056AF", bold=True)
        cell.fill = PatternFill("solid", fgColor="DAF0FF")

    def put(key, val, editable=False):
        name, addr = key.split("!")
        (edit if editable else literal)(book[name][addr], val)

    semantic = raw.get("method") in a.SEMANTIC_PROFILES
    summary.append(
        ["КОНТУР • ИФТП 2.1.1" if raw.get("method")==a.CALENDAR_VERSION else "КОНТУР • ИФТП 2.1" if semantic else "КОНТУР • ИФТП 2.0", raw.get("method", a.VERSION)]
    )
    for title, key in [("Проект", "name"), ("Версия", "version"), ("Сформировано", "date")]:
        summary.append([title, None])
        literal(summary.cell(summary.max_row, 2), meta[key])
    summary.append(["Сценарий • 1, 2 или 3"])
    edit(summary["B5"], a.CASES.index(raw["case"]) + 1)
    dv = DataValidation(type="list", formula1='"1,2,3"', showErrorMessage=True)
    summary.add_data_validation(dv)
    dv.add("B5")
    summary["C5"] = '=CHOOSE(B5,"Пессимистичный","Базовый","Оптимистичный")'
    summary.append(
        ["Сценарий «как сохранено»", "NPV, ₽", "XIRR", "Окупаемость, мес.", "ROI", "PI", "FCF, ₽"]
    )
    metrics = ("NPV", "XIRR", "PP", "ROI", "PI", "FCF")
    for x in models:
        summary.append(
            [
                x["name"],
                *[
                    x["metrics"][k]["value"]
                    if not x["metrics"][k]["error"]
                    else {
                        "NO_SOLUTION": "Нет за 60 мес." if k == "PP" else "Нет решения",
                        "UNCONFIRMED_METHODOLOGY": "Не подтверждён" if semantic else "Неоднозначно",
                    }.get(x["metrics"][k]["error"], "Недоступно")
                    for k in metrics
                ],
            ]
        )
    summary.append(["Пересчёт Excel", *[f"='ОФР + ОДДС'!D{i}" for i in range(53, 59)]])
    for msg in (
        "Голубые ячейки — входы. Переключите номер сценария в B5. Строки 7–9 сохраняют исходные результаты.",
        "Изменения локальны. Проверьте согласованность объёмов, месяца запуска, налогов и целых единиц.",
        "Горизонт 60 месяцев. Дата старта — первое число месяца. CAPEX оплачивается в первом месяце.",
        "Начисление и оплата раздельны. Начальная точка спроса связана со стартом. Остальные — абсолютные месяцы.",
        "Не меняйте порядок точек спроса. Интервалы и отсрочки задаются целыми месяцами. Не допускается оплата до старта проекта.",
        "NPV по месячным потокам с годовой ставкой / 12. При нескольких сменах знака XIRR не подтверждён.",
        "Снимок источников не меняется. Гипотезы требуют проверки. Файл не утверждает инвестиционное решение.",
    ):
        summary.append([msg])
        summary.merge_cells(
            start_row=summary.max_row, end_row=summary.max_row, start_column=1, end_column=7
        )
    for k, v in raw["inputs"]["operands"].items():
        if k not in raw["calendar"]:
            put(k, v, k != c.PLAN + "H4" and (not k.startswith(c.REPORT) or k.endswith("!D51")))
    plan["D10"] = 1
    plan["H5"] = f"=MIN('Монетизация'!C2:C{len(raw['sources']) + 1})"
    for r, label in [(9, "Дата"), (10, "Месяц"), (4, "Горизонт, мес."), (5, "Старт продаж")]:
        plan[f"B{r}"] = label
    for i, stage in enumerate(raw["proposals"]["A-06"]["stages"], 13):
        literal(plan[f"B{i}"], stage["name"])
        plan[f"C{i}"] = stage["months"]
    plan["B12"] = "Этапы • снимок"
    plan["C12"] = "Месяцев"
    for i in range(5, 64):
        prev = col(i - 1)
        plan.cell(9, i, f"=DATE(YEAR({prev}9),MONTH({prev}9)+1,1)")
        plan.cell(10, i, f"={prev}10+1")
    for i, t in enumerate(
        ["Позиция", "Количество", "Цена, ₽", "Срок, мес.", "Всего, ₽", "Аморт., ₽"], 2
    ):
        cap.cell(6, i, t)
    for r, k in enumerate(sorted(raw["proposals"]["A-07"]["assets"]), 7):
        literal(cap[f"B{r}"], raw["proposals"]["A-07"]["assets"][k]["name"])
    for r in range(7, 15):
        cap[f"F{r}"] = f"=D{r}*C{r}"
        cap[f"G{r}"] = f"=F{r}/E{r}"
    for letter in "FG":
        cap[letter + "15"] = f"=SUM({letter}7:{letter}14)"
    records = data["records"]
    if raw.get("method") in (a.CALENDAR_VERSION,a.ECONOMIC_VERSION):
        from financial_engine.monetization import insurance_tail
        _, records = insurance_tail(c.layout(data)[0], records)
    for k, v in records.items():
        name, addr = k.split("!")
        row = int(re.search(r"\d+", addr)[0])
        if k in raw["calendar"] or (name == sales.title and (22 <= row <= 28 or row >= 36)):
            continue
        book[name][addr] = "=" + v["expanded_formula"]
    for k, n in raw["calendar"].items():
        put(k, n, True)
    staff["B6"] = "Команда"
    staff["E6"] = "На руки, ₽"
    staff["F6"] = "С начислениями"
    for k, pathinfo in raw["lineage"].items():
        pathkey = pathinfo[0]
        if k.startswith(c.STAFF + "E") and ".unused" not in pathkey:
            row = int(k.split("!E")[1])
            literal(
                staff[f"B{row}"],
                raw["proposals"]["A-08"]["positions"][pathkey.split(".")[2]]["title"],
            )
            staff[f"B{row - 1}"] = "Численность"
        if ".unused" in pathkey and k.startswith(c.STAFF):
            continue
        item = a.provenance(raw, k)
        evidence = meta.get("churn_evidence", {}).get(pathkey, {})
        if item["origin"] == "ai_hypothesis" and evidence.get("origin") == "Описание продукта":
            item.update(source=evidence["quote"], rationale=evidence["basis"], origin="description")
        origin.append(
            [
                k,
                pathkey,
                str(item["value"]),
                item["unit"],
                str(item["period"]),
                render(item["source"],meta.get("readings",{})),
                "Не указана",
                {"description": "Описание продукта", "ai_hypothesis": "Оценка", "user": "Пользователь", "calculated": "По правилам модели",
                 "verified_market": "Проверенный источник"}[item["origin"]],
                "Подтверждено" if item["confirmation"] == "confirmed" else "Предложение",
                render(item["rationale"],meta.get("readings",{})),
            ]
        )
    for item in meta.get("research", []):
        origin.append(
            [
                "Исследование",
                "Материал без привязки к цене",
                str(item.get("quote", ""))[:800],
                "—",
                "—",
                item.get("url") or "Нет ссылки",
                str(item.get("retrieved_at") or "Не указана"),
                "Исследование",
                "Не подтверждено",
                "Не является основанием для подстановки числа",
            ]
        )
    for row in origin:
        for cell in row:
            cell.data_type = "s"
    for name in (c.STAFF, c.SALES, c.FUND, c.REPORT):
        ws = book[name[:-1]]
        ws["B4"] = "Дата"
        ws["B5"] = "Месяц"
    for r, t in {
        9: "Инфраструктура",
        10: "Коммунальные",
        11: "Связь",
        12: "Лицензии",
        13: "ФОТ",
        14: "Амортизация",
        15: "Страхование",
        16: "Сопровождение",
        17: "Управление",
        18: "Прочие / квартал",
        19: "Прочие / год",
        22: "Маркетинг",
        23: "Прямые затраты",
        31: "Расходы",
        51: "Выручка",
    }.items():
        sales[f"B{r}"] = t
    for r, t in {
        9: "CAPEX",
        10: "Расходы",
        11: "Выручка",
        12: "Баланс до привлечения",
        14: "Дефицит до профицита",
        15: "Годовая ставка",
        27: "Режим",
        35: "Налог",
        37: "Применяемый режим",
        38: "Ставка НДС",
    }.items():
        fund[f"B{r}"] = t
    for r, t in {
        9: "Выручка без НДС",
        10: "Себестоимость",
        11: "Коммерческие",
        12: "Проценты",
        13: "До налога",
        14: "Налог",
        16: "Прибыль",
        21: "Поступления",
        22: "Выплаты",
        24: "ФОТ",
        32: "CAPEX",
        35: "Финансирование",
        37: "Собственные средства",
        44: "Поток",
        45: "Накоплено",
        46: "FCF",
        47: "Накопленный FCF",
        51: "Дисконт",
        **dict(enumerate(metrics, 53)),
    }.items():
        report[f"B{r}"] = t
    assumptions = raw["proposals"]["A-12"]
    fund["B41"] = "Взнос, ₽"
    fund["B42"] = "Месяц взноса"
    edit(fund["D41"], assumptions["equity_rub"])
    edit(fund["D42"], assumptions["equity_month"])
    for i, title in enumerate(["Состав", "На конец", "Оклад", "С начислениями"], 3):
        staff.cell(6, i, title)
    for k in raw["inputs"]["operands"]:
        if k.startswith(c.STAFF + "D"):
            r = int(k.split("!D")[1])
            staff[f"D{r}"] = f"=BO{r - 1}"
    edit(sales["D22"], raw["marketing"][0] / 100)
    offers = raw["proposals"]["A-10"]["offers"]
    ids = sorted(offers)
    for i, k in enumerate(ids, 2):
        o = offers[k]
        terms.append(
            [
                o["name"],
                o["unit"],
                o["start"],
                o["price"],
                o["direct"],
                o["interval"],
                o["recognition"],
                o["cash_lag"],
                o["included"],
                o["package"],
                o["kind"],
            ]
        )
        for cell in terms[i]:
            literal(cell, cell.value)
        for j in range(3, 10):
            edit(terms.cell(i, j), terms.cell(i, j).value)
        lo = demand.max_row + 1
        for month, values in sorted(o["volumes"].items(), key=lambda x: int(x[0])):
            r = demand.max_row + 1
            literal(demand.cell(r, 1), o["name"])
            if r == lo:
                demand.cell(r, 2, f"='Монетизация'!C{i}")
            else:
                edit(demand.cell(r, 2), int(month))
            for j, case in enumerate(a.CASES, 3):
                edit(demand.cell(r, j), values[case])
            demand.cell(r, 6, f"=INDEX(C{r}:E{r},1,'Обзор'!B5)")
        hi = demand.max_row
        t = "'Монетизация'!"
        for m in range(60):
            r = flow.max_row + 1
            literal(flow.cell(r, 1), k)
            flow.cell(r, 2, f"='План проекта'!{col(m + 4)}10")
            flow.cell(
                r, 3, f"=IF(B{r}<{t}C{i},0,LOOKUP(B{r},'Спрос'!B{lo}:B{hi},'Спрос'!F{lo}:F{hi}))"
            )
            included = f"C{2 + 60 * ids.index(o['package']) + m}*{t}I{i}" if o["package"] else "0"
            flow.cell(r, 4, f"=MAX(0,C{r}-{included})")
            tariff = f"{t}D{i}"
            if changes := o.get("price_changes"):
                flow["O1"] = "Цена новых продаж, ₽"
                if str(m+1) in changes:
                    edit(flow[f"O{r}"], changes[str(m+1)])
                else:
                    flow[f"O{r}"] = f"=O{r-1}" if m else f"={tariff}"
                tariff = f"O{r}"
            flow.cell(r, 5, f"=D{r}*{tariff}")
            flow.cell(r, 6, f"=C{r}*{t}E{i}")
            flow.cell(r, 7, f"=B{r}+{t}G{i}")
            flow.cell(r, 8, f"={t}C{i}+INT((B{r}-{t}C{i})/{t}F{i})*{t}F{i}+{t}H{i}")
    end = flow.max_row

    def total(when, amount, month):
        return f"=SUMIF('Продажи'!{when}2:{when}{end},{month},'Продажи'!{amount}2:{amount}{end})"

    for m in range(60):
        x, y = col(4 + m), col(5 + m)
        sales[y + "22"] = "=$D$22"
        sales[y + "23"] = total("B", "F", y + "5")
        sales[y + "51"] = total("G", "E", y + "5")
        report[x + "21"] = total("H", "E", x + "5")
        report[x + "37"] = (
            f"=IF({x}5='Финансирование и Налоги'!D42,'Финансирование и Налоги'!D41,0)"
        )
        fund[x + "12"] = f"='ОФР + ОДДС'!{x}21-{x}10-{x}9"
        prev = col(3 + m)
        report[x + "60"] = f"=IF({x}46=0,{prev}60,SIGN({x}46))"
        report[x + "61"] = f"=IF({prev}60*{x}60<0,1,0)"
    fund["N35"] = re.sub(r"\bM(?=\d+\b)", "N", fund["M35"].value)
    fund["D14"] = ArrayFormula("D14", fund["D14"].value)
    report["D55"] = ArrayFormula("D55", '=IFERROR(MATCH(TRUE,D47:BK47>1,0),"Нет окупаемости")')
    report["D54"] = (
        '=IF(SUM(D61:BK61)>1,"Не подтверждён",IFERROR(XIRR(D46:BK46,D4:BK4),"Нет решения"))'
    )
    if not semantic:
        report["D54"] = report["D54"].value.replace("Не подтверждён", "Неоднозначно")
    if semantic:
        cohort_sheet(book, raw, flow, terms, sales, report, fund, edit)
    tests=models[1].get("diagnostics",{}).get("sensitivity",[]) if len(models)==3 else []
    if tests:
        effects=book.create_sheet("Чувствительность")
        effects.append(["Фактор · базовый сценарий, снимок", "NPV, ₽", "Изменение NPV, ₽"])
        for row in tests:
            effects.append([row["label"],row.get("npv"),row.get("delta",row.get("reason"))])
    if meta.get("readings"):
        origin.append(["¹ Вероятное прочтение повреждённого слова по другим текстам анализа."])
    for ws in book:
        ws.freeze_panes = "C2"
        ws.sheet_view.showGridLines = False
        for j in range(1, ws.max_column + 1):
            ws.column_dimensions[col(j)].width = 32 if j <= 2 or ws == origin else 21
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="19344C")
        for row in ws:
            for cell in row:
                if cell.data_type in ("f", "n") and cell.value is not None:
                    cell.number_format = FMT
    for ws, first, r in [(plan, 4, 9), (staff, 8, 4), (sales, 5, 4), (fund, 4, 4), (report, 4, 4)]:
        for j in range(first, first + 60):
            ws.cell(r, j).number_format = "dd.mm.yyyy"
    if terms.max_column >= 22:
        for letter in "STUV":
            terms.column_dimensions[letter].width = 38
            for cell in terms[letter][1:]:
                cell.number_format = '0.00##%'
        for letter in "PR":
            flow.column_dimensions[letter].hidden = True
    for ws in (plan, cap, staff, sales, fund, report):
        ws["A1"] = ws.title
        ws.column_dimensions["A"].width = 4
        ws.merge_cells("A1:F1")
    for ws in (terms, demand, flow, origin):
        ws.auto_filter.ref = ws.dimensions
    for j in (3, 6, 10):
        origin.column_dimensions[col(j)].width = 55
    for r in range(7, 11):
        for j in (3, 5):
            summary.cell(r, j).number_format = "0.0000%"
    for cell in (report["D54"], report["D56"], report["D51"], fund["D15"]):
        cell.number_format = "0.0000%"
    ledger_rows = {}
    if raw.get("method")==a.ECONOMIC_VERSION:
        from .excel22 import build as extend
        ledger_rows = extend(book, raw, edit)
    out = BytesIO()
    from .excel_presentation import polish
    polish(book, raw, ledger_rows)
    book.save(out)
    return out.getvalue()
