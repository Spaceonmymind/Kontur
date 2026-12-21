"""Formulas over the dated, versioned sector schedule. Never opens the reference file."""

from xlsxwriter.utility import xl_col_to_name as col
from .sector_finance import DEFAULTS, DATES


def formulas(book, summary, sh, m, case, pos, idx, fmt, head):
    data = m["forecast"]
    v = case["investment"]
    name = sh.get_name()
    s = idx + 1
    ref = "'Инвестиции'!"
    multiplier = f"{ref}L{s}"
    budget = {
        k: f"{ref}B{11 + i}"
        for i, (label, *_) in enumerate(data["assumptions"])
        for k, (t, _) in DEFAULTS.items()
        if label == t
    }
    summary.write_formula(idx, 2, f"={budget['capex'].split('!')[1]}*L{s}", fmt, v["capex"])
    summary.write_formula(idx, 3, "=" + budget["equity"].split("!")[1], fmt, v["equity"])
    base = case["months"][0]
    keys = (
        [("income", k) for k in base["income"]]
        + [("costs", k) for k in base["costs"]]
        + [("counts", k) for k in base["counts"]]
        + [("cash", k) for k in data["labels"]]
    )
    loc = {pair: col(5 + i) for i, pair in enumerate(keys)}

    def cash(k):
        return loc["cash", k]

    fields = sorted(m["fields"], key=lambda k: m["fields"][k]["row"])
    for j, r in enumerate(case["months"]):
        n = j + 8
        b = f"B{n}"

        def driver(k):
            cell = f"'Основания'!{col(3 + j // 12)}{9 + pos * (len(fields) + 1) + fields.index(k)}"
            return f"({cell}/100)" if m["fields"][k]["unit"].startswith("%") else cell

        def put(c, expr, val):
            sh.write_formula(c + str(n), "=" + expr, fmt, val)

        def entry(g, k, expr):
            put(loc[g, k], expr, r[g][k])

        def cost(k, expr):
            entry("costs", k, expr)

        def sale(k, expr):
            entry("income", k, expr)

        def count(k):
            return loc["counts", k] + str(n)

        d = driver
        key = m["choice"]["key"]
        if key == "ai_agents":
            entry("counts", "Новые клиенты", f"MAX(0,{b}-" + (f"B{n - 1})" if j else "0)"))
            entry("counts", "Активные агенты", b + "*" + d("AI_AGENTS_PER_CLIENT"))
            entry(
                "counts", "Все задачи", count("Активные агенты") + "*" + d("AI_TASKS_AGENT_MONTH")
            )
            entry("counts", "Платные задачи", count("Все задачи") + "*" + d("AI_PAID_TASK_SHARE"))
            sale("Задачи", count("Платные задачи") + "*" + d("AI_PRICE_PAID_TASK"))
            sale("Внедрения", count("Новые клиенты") + "*" + d("AI_IMPLEMENTATION_FEE"))
            cost(
                "Внедрения",
                count("Новые клиенты") + "*" + budget["implementation"] + "*" + multiplier,
            )
            cost("Все обработки", count("Все задачи") + "*" + d("AI_VAR_COST_ALL_TASK"))
        elif key == "data_api":
            entry("counts", "Запросы", b + "*" + d("DATA_API_CALLS_CLIENT_MONTH"))
            entry("counts", "Полезные запросы", count("Запросы") + "*" + d("DATA_USABLE_SHARE"))
            if "Подписка" in r["income"]:
                sale("Подписка", b + "*" + d("DATA_SUBSCRIPTION_MONTH"))
            else:
                sale("Полезные запросы", count("Полезные запросы") + "*" + d("DATA_PRICE_CALL"))
            cost("Обработка", count("Запросы") + "*" + d("DATA_PROCESSING_COST_CALL"))
            cost("Хранение", b + "*" + d("DATA_STORAGE_COST_CLIENT_MONTH"))
            cost("Исходные данные", f"C{n}*" + d("DATA_SOURCE_COST_SHARE"))
        elif key == "blockchain":
            entry("counts", "Узлы", b + "*" + d("CHAIN_NODES_PER_PARTICIPANT"))
            entry("counts", "Транзакции", b + "*" + d("CHAIN_TX_PARTICIPANT_MONTH"))
            sale("Комиссия", count("Транзакции") + "*" + d("CHAIN_TX_FEE"))
            sale("Узлы", count("Узлы") + "*" + d("CHAIN_NODE_FEE_MONTH"))
            cost("Аудит", d("CHAIN_SECURITY_AUDIT_YEAR") + "/12")
            cost("Инфраструктура", count("Узлы") + "*" + d("CHAIN_NODE_COST_MONTH"))
        elif key == "edtech":
            entry("counts", "Новые курсы", b + "-" + count("Продления"))
            sale("Курсы", count("Новые курсы") + "*" + d("EDU_COURSE_PRICE"))
            sale("Возвраты", "-" + loc["income", "Курсы"] + str(n) + "*" + d("EDU_REFUND_RATE"))
            sale("Продления", count("Продления") + "*" + d("EDU_RENEWAL_PRICE"))
            cost(
                "Обучение",
                f"ROUNDUP(B{3 + j // 12}/"
                + d("EDU_TEACHER_CAPACITY")
                + ",0)*"
                + d("EDU_TEACHER_COST_MONTH"),
            )
            cost("Контент", d("EDU_CONTENT_COST_YEAR") + "/12")
            cost("Платформа", f"B{3 + j // 12}*" + d("EDU_PLATFORM_COST_LEARNER_MONTH"))
        else:
            entry("counts", "С финансированием", b + "*" + d("GOV_FUNDING_PROB"))
            entry("counts", "Ожидание побед", count("С финансированием") + "*" + d("GOV_WIN_PROB"))
            entry(
                "counts",
                "Контрактование, ₽ (оценка)",
                count("Ожидание побед") + "*" + d("GOV_CONTRACT_VALUE"),
            )
            entry(
                "counts", "Принятые этапы", count("Ожидание побед") + "*" + d("GOV_ACCEPTED_STAGES")
            )
            sale(
                "Приёмка (оценка)",
                count("Принятые этапы")
                + "*"
                + d("GOV_CONTRACT_VALUE")
                + "/"
                + d("GOV_TOTAL_STAGES"),
            )
            accepted = loc["income", "Приёмка (оценка)"] + str(n)
            sale("Сопровождение (оценка)", accepted + "*" + d("GOV_SUPPORT_FEE_RATE"))
            cost("Этапы", count("Принятые этапы") + "*" + d("GOV_DELIVERY_COST_STAGE"))
            cost("Сопровождение", accepted + "*" + d("GOV_SUPPORT_COST_RATE"))
        for letter, group, k in [("C", "income", "revenue"), ("D", "costs", "cost")]:
            put(letter, "+".join(loc[group, x] + str(n) for x in r[group]), r[k])
        put("E", f"C{n}-D{n}", r["profit"])

        def t(k):
            return cash(k) + str(n)

        lag = budget["lag"]
        fixed = {
            k: budget[k] + "*" + multiplier for k in ("payroll", "admin", "infra", "marketing")
        }
        if m["choice"].get("staff") or m.get("proposed_staff"):
            fixed["payroll"] = "+".join(
                f"IF({j + 1}>='Команда'!D{i},'Команда'!B{i}*'Команда'!C{i}*{multiplier},0)"
                for i in range(2, len(m["choice"].get("staff") or m["proposed_staff"]) + 2)
            )
        fixed.update(
            charges=t("payroll") + "*" + budget["charges"] + "/100",
            opex="+".join(t(k) for k in [*fixed, "charges"]),
            depreciation=f"{ref}C{s}/60",
            ebit=f"E{n}-" + t("opex") + "-" + t("depreciation"),
            tax="MAX(0," + t("ebit") + ")*" + budget["tax"] + "/100",
            receipts=f"IF({j + 1}<={lag},0,INDEX(C$8:C$67,{j + 1}-{lag}))",
            payments=f"D{n}+" + t("opex") + "+" + t("tax"),
            delta=f"C{n}-" + t("receipts"),
            wc=f"SUM({cash('delta')}$8:{t('delta')})",
            fcf=t("receipts") + "-" + t("payments"),
            balance=f"{ref}D{s}-{ref}C{s}+SUM({cash('fcf')}$8:{t('fcf')})",
        )
        for k, expr in fixed.items():
            entry("cash", k, expr)
    for i, y in enumerate(case["years"]):
        a = 8 + 12 * i
        for c in range(1, len(keys) + 5):
            g, k = keys[c - 5] if c >= 5 else ("", ("", "units", "revenue", "cost", "profit")[c])
            stock = (
                (g == "cash" and k in ("wc", "balance"))
                or (g == "counts" and k in ("Узлы", "Активные агенты"))
                or (c == 1 and m["choice"]["key"] not in ("govtech_finance", "edtech"))
            )
            letter = col(c)
            expr = f"={letter}{a + 11}" if stock else f"=SUM({letter}{a}:{letter}{a + 11})"
            sh.write_formula(i + 2, c, expr, fmt, (y[g] if g else y)[k])
    sh.write_row("A70", ["Дата", "FCF", "PV", "Накоплено", "Месяц с дефицитом"], head)
    f = [-v["capex"]] + [r["cash"]["fcf"] for r in case["months"]]
    disc = next(x[1] for x in data["assumptions"] if x[0] == DEFAULTS["discount"][0]) / 100
    for i, dt in enumerate(DATES):
        n = 71 + i
        sh.write_datetime("A" + str(n), dt, book.add_format({"num_format": "dd.mm.yyyy"}))
        sh.write_formula(f"B{n}", f"=-{ref}C{s}" if i == 0 else f"={cash('fcf')}{7 + i}", fmt, f[i])
        sh.write_formula(
            f"C{n}",
            f"=B{n}/(1+{budget['discount']}/100)^((A{n}-A71)/365)",
            fmt,
            f[i] / (1 + disc) ** ((dt - DATES[0]).days / 365),
        )
        sh.write_formula(f"D{n}", f"=SUM(B71:B{n})", fmt, sum(f[: i + 1]))
        sh.write_formula(f"E{n}", f"=IF(D{n}<0,{i},0)", fmt, i if sum(f[: i + 1]) < 0 else 0)
    link = f"'{name}'!"
    for letter, expr, val in [
        ("E", f"SUM({link}C71:C131)", v["npv"]),
        ("J", f"SUM({link}B71:B131)", v["fcf"]),
        ("K", f"MAX(0,-MIN({link}D71:D131)-D{s})", v["gap"]),
    ]:
        summary.write_formula(letter + str(s), "=" + expr, fmt, val)
    if v["capex"]:
        summary.write_formula(f"G{s}", f"=(E{s}+C{s})/C{s}", fmt, v["pi"])
        summary.write_formula(f"H{s}", f"=J{s}/C{s}*100", fmt, v["roi"] * 100)
        summary.write_formula(
            f"I{s}",
            f'=IF({link}D131<0,"Нет в горизонте",1+MAX({link}E71:E131))',
            None,
            v["pp"] or "Нет в горизонте",
        )
    if v["xirr"] is not None:
        # Excel may stop several kopecks short of zero at high annual rates.
        # One Newton correction of the same dated cash-flow equation.
        seed = f'XIRR({link}B71:B131,{link}A71:A131,{v["xirr"]})'
        years = f"(({link}A71:A131-{link}A71)/365)"
        present = f"({link}B71:B131/(1+{seed})^{years})"
        corrected = f"{seed}+(1+{seed})*SUMPRODUCT({present})/SUMPRODUCT({years}*{present})"
        summary.write_formula(
            f"F{s}",
            f'=IFERROR(({corrected})*100,"Проверить")',
            fmt,
            v["xirr"] * 100,
        )
    chart = book.add_chart({"type": "line"})
    for label, c in [
        ("Выручка", 2),
        ("Прямые затраты", 3),
        ("FCF", next(i for i, x in enumerate(keys, 5) if x == ("cash", "fcf"))),
    ]:
        chart.add_series(
            {"name": label, "values": [name, 7, c, 66, c], "categories": [name, 7, 0, 66, 0]}
        )
    chart.set_title({"name": case["name"] + " · ₽"})
    sh.insert_chart("G71", chart)
