"""One operating schedule, before overheads, tax, investment and financing."""

import io
import math


VERSION = "sector-1"
UNITS = {
    "ai_agents": "клиентов",
    "data_api": "клиентов",
    "blockchain": "участников",
    "edtech": "обучающихся",
    "govtech_finance": "инициатив",
}
MODEL = {
    "ai_agents": "Оплата задач и разовые внедрения",
    "data_api": "Подписка или оплата полезных запросов",
    "blockchain": "Комиссия за транзакции и аренда узлов",
    "edtech": "Курсы за вычетом возвратов и продления",
    "govtech_finance": "Ожидаемая приёмка этапов и сопровождение",
}
NOTICE = "Иллюстративная оценка. Только прямые затраты. Нет полного бюджета, налогов и графика платежей. Инвестиционные показатели не рассчитаны."
TIMING = [
    "Старт с 4-го месяца, набор до конца года",
    "Равномерный набор с 1-го месяца",
    "Ускоренный набор за первые 9 месяцев",
]


def month(key, x, n, new, renew, mode):
    if key == "ai_agents":
        agents = n * x["AI_AGENTS_PER_CLIENT"]
        tasks = agents * x["AI_TASKS_AGENT_MONTH"]
        paid = tasks * x["AI_PAID_TASK_SHARE"]
        counts = {
            "Новые клиенты": new,
            "Активные агенты": agents,
            "Все задачи": tasks,
            "Платные задачи": paid,
        }
        income = {
            "Задачи": paid * x["AI_PRICE_PAID_TASK"],
            "Внедрения": new * x["AI_IMPLEMENTATION_FEE"],
        }
        costs = {"Все обработки": tasks * x["AI_VAR_COST_ALL_TASK"]}
    elif key == "data_api":
        calls = n * x["DATA_API_CALLS_CLIENT_MONTH"]
        useful = calls * x["DATA_USABLE_SHARE"]
        counts = {"Запросы": calls, "Полезные запросы": useful}
        income = (
            {"Подписка": n * x["DATA_SUBSCRIPTION_MONTH"]}
            if mode == "subscription"
            else {"Полезные запросы": useful * x["DATA_PRICE_CALL"]}
        )
        costs = {
            "Обработка": calls * x["DATA_PROCESSING_COST_CALL"],
            "Хранение": n * x["DATA_STORAGE_COST_CLIENT_MONTH"],
            "Исходные данные": sum(income.values()) * x["DATA_SOURCE_COST_SHARE"],
        }
    elif key == "blockchain":
        tx = n * x["CHAIN_TX_PARTICIPANT_MONTH"]
        nodes = n * x["CHAIN_NODES_PER_PARTICIPANT"]
        counts = {"Транзакции": tx, "Узлы": nodes}
        income = {"Комиссия": tx * x["CHAIN_TX_FEE"], "Узлы": nodes * x["CHAIN_NODE_FEE_MONTH"]}
        costs = {
            "Инфраструктура": nodes * x["CHAIN_NODE_COST_MONTH"],
            "Аудит": x["CHAIN_SECURITY_AUDIT_YEAR"] / 12,
        }
    elif key == "edtech":
        sold = n - renew
        gross = sold * x["EDU_COURSE_PRICE"]
        counts = {"Новые курсы": sold, "Продления": renew}
        income = {
            "Курсы": gross,
            "Возвраты": -gross * x["EDU_REFUND_RATE"],
            "Продления": renew * x["EDU_RENEWAL_PRICE"],
        }
        costs = {
            "Обучение": math.ceil(x["cohort"] / x["EDU_TEACHER_CAPACITY"])
            * x["EDU_TEACHER_COST_MONTH"],
            "Контент": x["EDU_CONTENT_COST_YEAR"] / 12,
            "Платформа": x["cohort"] * x["EDU_PLATFORM_COST_LEARNER_MONTH"],
        }
    else:
        funded = n * x["GOV_FUNDING_PROB"]
        wins = funded * x["GOV_WIN_PROB"]
        stages = wins * x["GOV_ACCEPTED_STAGES"]
        contract = wins * x["GOV_CONTRACT_VALUE"]
        accepted = contract * x["GOV_ACCEPTED_STAGES"] / x["GOV_TOTAL_STAGES"]
        counts = {
            "С финансированием": funded,
            "Ожидание побед": wins,
            "Контрактование, ₽ (оценка)": contract,
            "Принятые этапы": stages,
        }
        income = {
            "Приёмка (оценка)": accepted,
            "Сопровождение (оценка)": accepted * x["GOV_SUPPORT_FEE_RATE"],
        }
        costs = {
            "Этапы": stages * x["GOV_DELIVERY_COST_STAGE"],
            "Сопровождение": accepted * x["GOV_SUPPORT_COST_RATE"],
        }
    revenue = sum(income.values())
    cost = sum(costs.values())
    return dict(
        units=n,
        counts=counts,
        income=income,
        costs=costs,
        revenue=revenue,
        cost=cost,
        profit=revenue - cost,
    )


def schedule(key, case, index, mode, launch=1):
    flow = key in ("edtech", "govtech_finance")
    rows = []
    years = []
    previous = 0
    retained = 0
    for y, year in enumerate(case["years"]):
        target = year["units"][3]
        x = year["inputs"]
        start = (int(launch) - 1 + (3 if index == 0 else 0)) if not y else 0
        length = min(9, 12 - start) if index == 2 else 12 - start
        renew = min(target, retained * x.get("EDU_RENEWAL_RATE", 0))
        retained = (target - renew) * (1 - x.get("EDU_REFUND_RATE", 0)) + renew
        opening = previous
        for j in range(12):
            active = start <= j < start + length
            if flow:
                n = target / length if active else 0
            else:
                share = max(0, min(1, (j + 1 - start) / length))
                n = min(target, opening + (target - opening) * share)
            rows.append(
                month(
                    key,
                    dict(x, cohort=target),
                    n,
                    max(0, n - previous),
                    renew / length if active else 0,
                    mode,
                )
            )
            previous = n
        periods = rows[-12:]
        totals = {k: sum(r[k] for r in periods) for k in ("revenue", "cost", "profit")}
        for section in ("costs", "income", "counts"):
            totals[section] = {k: sum(r[section][k] for r in periods) for k in periods[0][section]}
        for k in ("Активные агенты", "Узлы"):
            if k in totals["counts"]:
                totals["counts"][k] = periods[-1]["counts"][k]
        years.append(dict(**totals, units=target))
    return dict(
        name=case["name"],
        timing=f"Старт продаж с месяца {int(launch) + (3 if index == 0 else 0)}",
        months=rows,
        years=years,
    )


def project(m):
    key = m["choice"]["key"]
    if m["unit"] != UNITS[key] or len(m["cases"]) != 3:
        raise ValueError("Incompatible market units")
    for f in ("PAM_UNITS_INPUT", "SALES_CAPACITY", "DELIVERY_CAPACITY"):
        if m["fields"][f]["unit"] != UNITS[key]:
            raise ValueError("Capacity unit mismatch")
    for k, f in m["fields"].items():
        if f["unit"] != EXPECTED[key][k]:
            raise ValueError("Driver unit mismatch")
    tariff = m["choice"]["tariff"]
    modes = ["usage", "subscription"] if key == "data_api" and tariff == "unknown" else [tariff]
    return dict(
        method=VERSION,
        notice=NOTICE,
        unit=UNITS[key],
        plans=[
            dict(
                label=(
                    {"usage": "Оплата полезных запросов", "subscription": "Подписка"}[mode]
                    if key == "data_api"
                    else MODEL[key]
                ),
                cases=[
                    schedule(
                        key,
                        c,
                        i,
                        mode,
                        m["choice"]
                        .get("finance", {})
                        .get("launch", m.get("advice", {}).get("launch", {}).get("value", 1)),
                    )
                    for i, c in enumerate(m["cases"])
                ],
            )
            for mode in modes
        ],
    )


def workbook(m, name, version):
    import xlsxwriter

    data = m["forecast"]
    stream = io.BytesIO()
    with xlsxwriter.Workbook(
        stream, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    ) as book:
        head = book.add_format({"bold": True, "bg_color": "#20344B", "font_color": "white"})
        number = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00);0.00"})
        info = book.add_worksheet("Основания")
        info.set_column(0, 0, 66)
        info.set_column(1, 7, 23)
        for i, s in enumerate(
            [
                name + " · версия " + str(version),
                m["name"],
                ("Тестовые ответы AI. " if m.get("fixture") else "")
                + data["notice"].replace("SF-1.0 · ", "").replace(", отдельно от ИФТП", "")
                + (" Предпросмотр." if m.get("finance_preview") else ""),
                m["risk"],
                "Источники — иллюстрации файла и уточнения пользователя. Суммы в рублях.",
                "В годовых строках база на конец года, для курсов и инициатив — объём за год.",
                "Все суммы по закупкам вероятностные, оплата по условному графику."
                if m["choice"]["key"] == "govtech_finance"
                else "",
            ]
        ):
            info.merge_range(i, 0, i, 7, s, head if not i else None)
        line = 7
        for i, c in enumerate(m["cases"]):
            info.write_row(
                line,
                0,
                [c["name"], "Единица", "Основание", *[f"Год {n}" for n in range(1, 6)]],
                head,
            )
            line += 1
            for k, f in sorted(m["fields"].items(), key=lambda z: z[1]["row"]):
                user = k in m["choice"]["overrides"] or (
                    m.get("method") == 2 and m["mapping"]["annual"] and k == m["mapping"]["driver"]
                )
                info.write_row(
                    line,
                    0,
                    [
                        f["label"],
                        f["unit"],
                        "Пользователь"
                        if user
                        else "Гипотеза AI"
                        if k in m.get("advice", {})
                        else "Пример",
                    ],
                )
                info.write_row(
                    line,
                    3,
                    [
                        y["inputs"][k] * (100 if f["unit"].startswith("%") else 1)
                        for y in c["years"]
                    ],
                )
                line += 1
        team = book.add_worksheet("Команда")
        team.set_column(0, 5, 30)
        team.write_row(0, 0, ["Роль", "Численность", "Оклад, ₽", "Месяц найма"], head)
        for ii, staff in enumerate(m["choice"].get("staff") or m.get("proposed_staff", []), 1):
            team.write_row(ii, 0, [staff[k] for k in ("role", "count", "salary", "start")])
        if not (m["choice"].get("staff") or m.get("proposed_staff")):
            pool = next(v for k, v, _ in data["assumptions"] if k.startswith("ФОТ"))
            team.write_row(1,0,["Общий ФОТ без разбивки, ₽/мес.",None,pool])
        else:
            team.write(32,0,"Штатная гипотеза AI" if m.get("proposed_staff") else "План пользователя")
        team.write(
            36,
            0,
            "Сроки и график объёмов зафиксированы версией. Для смены сроков и проверки XIRR пересчитайте в приложении.",
        )
        team.write(37, 0, "Распределение CAPEX между оборудованием и лицензиями, ₽")
        for i, c in enumerate(data["plans"][0]["cases"]):
            equipment = next(
                (v for k, v, _ in data["assumptions"] if k.startswith("Доля оборудования")), 60
            )
            team.write_row(
                38 + i,
                0,
                [
                    c["name"],
                    c["investment"]["capex"] * equipment / 100,
                    c["investment"]["capex"] * (1 - equipment / 100),
                ],
                number,
            )
        summary = book.add_worksheet("Инвестиции")
        summary.set_column(0, 14, 24)
        summary.write_row(
            0,
            0,
            [
                "План",
                "Сценарий",
                "CAPEX, ₽",
                "Взнос, ₽",
                "NPV, ₽",
                "XIRR, %",
                "PI",
                "ROI, %",
                "Окупаемость, мес.",
                "FCF со стартом, ₽",
                "Дефицит, ₽",
                "Коэффициент затрат",
            ],
            head,
        )
        summary.set_column(0, 0, 42)
        for i, row in enumerate(data["assumptions"], 10):
            summary.write_row(i, 0, row)
        for j, line in enumerate(
            [
                "FCF на старте = −CAPEX. Взнос влияет только на остаток. Дисконт по фактическим дням / 365.",
                "ROI = суммарный FCF со стартом / CAPEX. PI = приведённый FCF месяцев 1–60 / CAPEX.",
                "Амортизация за 60 месяцев. Налог на положительную месячную прибыль без переноса убытков.",
                "Коэффициент применяется к CAPEX, общим расходам и затратам внедрения. Оплата после признания с указанным лагом.",
                "Поступления после горизонта не учтены. Нет НДС, кредита или терминальной стоимости.",
            ],
            23,
        ):
            summary.merge_range(j, 0, j, 11, line)
        for p, plan in enumerate(data["plans"], 1):
            for pos, case in enumerate(plan["cases"]):
                v = case["investment"]
                idx = 1 + 3 * (p - 1) + pos
                summary.write_row(
                    idx,
                    0,
                    [
                        plan["label"],
                        case["name"],
                        v["capex"],
                        v["equity"],
                        v["npv"],
                        100 * v["xirr"] if v["xirr"] is not None else v["reason"],
                        v["pi"] if v["pi"] is not None else "Нет CAPEX",
                        100 * v["roi"] if v["roi"] is not None else "Нет CAPEX",
                        v["pp"] or "Нет в горизонте",
                        v["fcf"],
                        v["gap"],
                        v["factor"],
                    ],
                    number,
                )
                summary.merge_range(
                    28 + idx,
                    0,
                    28 + idx,
                    11,
                    case["name"] + " · " + " ".join(v["notes"]),
                    book.add_format({"text_wrap": True}),
                )
                summary.set_row(28 + idx, 54)
                sheet = book.add_worksheet(str(p) + " " + case["name"])
                sheet.set_column(0, 24, 24)
                sheet.merge_range("A1:H1", plan["label"] + " · " + case["timing"], head)
                groups = ["income", "costs", "counts"]
                labels = ["Период", data["unit"], "Выручка, ₽", "Затраты, ₽", "Валовая прибыль, ₽"]
                for g, title in zip(groups, ["Доход", "Расход", "Объём"], strict=True):
                    labels.extend(title + " · " + k for k in case["months"][0][g])
                sheet.write_row(
                    1, 0, labels + [label + ", ₽" for label in data["labels"].values()], head
                )
                sheet.set_column(5, 35, 32)
                sheet.freeze_panes(2, 2)
                for j, r in enumerate(case["years"] + case["months"]):
                    sheet.write(j + 2, 0, f"Год {j + 1}" if j < 5 else f"Месяц {j - 4}")
                    sheet.write_row(
                        j + 2,
                        1,
                        [
                            r["units"],
                            r["revenue"],
                            r["cost"],
                            r["profit"],
                            *(r[g][k] for g in groups for k in case["months"][0][g]),
                            *(r["cash"][k] for k in data["labels"]),
                        ],
                        number,
                    )
                from .sector_excel import formulas

                formulas(book, summary, sheet, m, case, pos, idx, number, head)
    return stream.getvalue()


EXPECTED = {
    "ai_agents": {
        "AI_AGENTS_PER_CLIENT": "агентов/клиента",
        "AI_IMPLEMENTATION_FEE": "₽/клиента",
        "AI_PAID_TASK_SHARE": "%",
        "AI_PRICE_PAID_TASK": "₽/задачу",
        "AI_TASKS_AGENT_MONTH": "задач/мес.",
        "AI_VAR_COST_ALL_TASK": "₽/задачу",
        "DELIVERY_CAPACITY": "клиентов",
        "PAM_ANNUAL_SPEND": "₽/год",
        "PAM_UNITS_INPUT": "клиентов",
        "PLAN_REALIZATION": "%",
        "SALES_CAPACITY": "клиентов",
        "SAM_CHANNEL_ACCESS": "%",
        "SAM_SEGMENT_FIT": "%",
        "SAM_TECH_FIT": "%",
        "SOM_TARGET_SHARE": "%",
        "TAM_GEO_FIT": "%",
        "TAM_PRODUCT_FIT": "%",
    },
    "blockchain": {
        "CHAIN_NODES_PER_PARTICIPANT": "узлов/участника",
        "CHAIN_NODE_COST_MONTH": "₽/узел/мес.",
        "CHAIN_NODE_FEE_MONTH": "₽/узел/мес.",
        "CHAIN_SECURITY_AUDIT_YEAR": "₽/год",
        "CHAIN_TX_FEE": "₽/транзакцию",
        "CHAIN_TX_PARTICIPANT_MONTH": "транзакций/мес.",
        "DELIVERY_CAPACITY": "участников",
        "PAM_ANNUAL_SPEND": "₽/год",
        "PAM_UNITS_INPUT": "участников",
        "PLAN_REALIZATION": "%",
        "SALES_CAPACITY": "участников",
        "SAM_CHANNEL_ACCESS": "%",
        "SAM_SEGMENT_FIT": "%",
        "SAM_TECH_FIT": "%",
        "SOM_TARGET_SHARE": "%",
        "TAM_GEO_FIT": "%",
        "TAM_PRODUCT_FIT": "%",
    },
    "data_api": {
        "DATA_API_CALLS_CLIENT_MONTH": "запросов/мес.",
        "DATA_PRICE_CALL": "₽/запрос",
        "DATA_PROCESSING_COST_CALL": "₽/запрос",
        "DATA_SOURCE_COST_SHARE": "% выручки",
        "DATA_STORAGE_COST_CLIENT_MONTH": "₽/мес.",
        "DATA_SUBSCRIPTION_MONTH": "₽/мес.",
        "DATA_USABLE_SHARE": "%",
        "DELIVERY_CAPACITY": "клиентов",
        "PAM_ANNUAL_SPEND": "₽/год",
        "PAM_UNITS_INPUT": "клиентов",
        "PLAN_REALIZATION": "%",
        "SALES_CAPACITY": "клиентов",
        "SAM_CHANNEL_ACCESS": "%",
        "SAM_SEGMENT_FIT": "%",
        "SAM_TECH_FIT": "%",
        "SOM_TARGET_SHARE": "%",
        "TAM_GEO_FIT": "%",
        "TAM_PRODUCT_FIT": "%",
    },
    "edtech": {
        "DELIVERY_CAPACITY": "обучающихся",
        "EDU_CONTENT_COST_YEAR": "₽/год",
        "EDU_COURSE_PRICE": "₽/курс",
        "EDU_PLATFORM_COST_LEARNER_MONTH": "₽/мес.",
        "EDU_REFUND_RATE": "%",
        "EDU_RENEWAL_PRICE": "₽/продление",
        "EDU_RENEWAL_RATE": "%",
        "EDU_TEACHER_CAPACITY": "человек",
        "EDU_TEACHER_COST_MONTH": "₽/мес.",
        "PAM_ANNUAL_SPEND": "₽/год",
        "PAM_UNITS_INPUT": "обучающихся",
        "PLAN_REALIZATION": "%",
        "SALES_CAPACITY": "обучающихся",
        "SAM_CHANNEL_ACCESS": "%",
        "SAM_SEGMENT_FIT": "%",
        "SAM_TECH_FIT": "%",
        "SOM_TARGET_SHARE": "%",
        "TAM_GEO_FIT": "%",
        "TAM_PRODUCT_FIT": "%",
    },
    "govtech_finance": {
        "DELIVERY_CAPACITY": "инициатив",
        "GOV_ACCEPTED_STAGES": "этапов",
        "GOV_CONTRACT_VALUE": "₽/контракт",
        "GOV_DELIVERY_COST_STAGE": "₽/этап",
        "GOV_FUNDING_PROB": "%",
        "GOV_SUPPORT_COST_RATE": "% признанной выручки",
        "GOV_SUPPORT_FEE_RATE": "% признанной выручки",
        "GOV_TOTAL_STAGES": "этапов",
        "GOV_WIN_PROB": "%",
        "PAM_ANNUAL_SPEND": "₽/год",
        "PAM_UNITS_INPUT": "инициатив",
        "PLAN_REALIZATION": "%",
        "SALES_CAPACITY": "инициатив",
        "SAM_CHANNEL_ACCESS": "%",
        "SAM_SEGMENT_FIT": "%",
        "SAM_TECH_FIT": "%",
        "SOM_TARGET_SHARE": "%",
        "TAM_GEO_FIT": "%",
        "TAM_PRODUCT_FIT": "%",
    },
}
