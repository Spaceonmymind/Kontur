"""Owner-scoped reconstruction of a saved three-case report, with no calculations."""

from datetime import datetime, timezone
from urllib.parse import urlsplit
from fastapi import HTTPException
from sqlalchemy import text
from . import agent_inputs as a, research_workspace as ws
from .finance_adapter import digest


def material(conn, s, actor, p, v, run, index):
    row = ws.context(conn, p, v)
    if not row or row["id"] != run or row["snap"]["calculation_version"] != str(v):
        raise HTTPException(409)
    state = ws.view(conn, s, actor, p, v)
    if len(state.get("models", [])) != 3:
        raise HTTPException(409)
    job = state["models"][index]["job"]
    rec = conn.execute(
        text("""select v.name,v.description,v.version_number,i.snapshot,i.digest from project_versions v
      join calculation_jobs j on j.project_id=v.project_id and j.version_id=v.id
      join calculation_inputs i on i.job_id=j.id where j.id=:j and v.id=:v and v.project_id=:p"""),
        dict(j=job, v=v, p=p),
    ).one()
    if digest(rec.snapshot) != rec.digest:
        raise HTTPException(409)
    from .report_language import readings
    meta = dict(
        readings=readings([*state["opinions"].values(),*(v["rationale"] for v in state["proposals"].values())]),
        research=row["snap"]["research"],
        churn_evidence={k: v for k, v in (state.get("assumptions") or {}).get("fields", {}).items()
                        if ".monthly_churn." in k},
        name=rec.name,
        description=rec.description,
        version=rec.version_number,
        date=datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M UTC"),
        bundle=rec.snapshot["bundle"],
    )
    return meta, rec.snapshot["synthetic_inputs"]["data"], state, row["snap"]


def money(n):
    return "нет данных" if n is None else f"{n:,.2f} ₽".replace(",", " ").replace(".", ",")


def book(meta, raw, state, snap, index):
    models = state["models"]
    from .report_language import prose
    selected = models[index]
    proposals = raw["proposals"]
    plan, assets, team, costs, sales, tax, funding = [proposals[f"A-{i:02}"] for i in range(6, 13)]
    sections = []

    def add(title, lines, table=None, urls=None):
        sections.append(dict(title=title, lines=lines, table=table, urls=urls or []))

    add(
        "Продукт и рынок",
        [
            meta["description"],
            "Аудитория — " + proposals["A-03"]["audience"],
            "Рынок — " + state["market"],
            "Сравниваемые решения — "
            + (", ".join(proposals["A-05"]["competitors"]) or "не указаны"),
            proposals["A-05"]["limitations"],
        ],
    )
    payments = []
    for key, o in sales["offers"].items():
        if not o.get("shares"):
            continue
        def origin(field):
            return "закреплено пользователем" if f"A-10.offers.{key}.{field}" in raw["pins"] else "предложение AI"

        payments.append(f'{o["name"]} · фиксированная часть за продажу — {money(o["direct"])} ({origin("direct")}).')
        for label, rate in sorted(o["shares"].items()):
            per_unit = money(a.payment_kopecks(o["price"] * 100, rate) / 100)
            percent = f"{rate * 100:.4f}".rstrip("0").rstrip(".").replace(".", ",")
            payments.append(f'{label} — {percent}% тарифа ({origin("shares." + label)}), {per_unit} при стартовой цене.')
    add(
        "Модель выручки",
        [
            "Объёмы до вычета включённых единиц. Цена и прямые затраты в рублях на указанную единицу при стартовой цене.", *payments
        ],
        [["Источник", "Единица", "Цена", "Затраты", "Старт / объём"]]
        + [
            [
                o["name"],
                o["unit"],
                money(o["price"]) + (" без НДС" if o.get("price_basis")=="net" else " с НДС") + "".join(
                    f" · с мес. {m} — {money(value)}"
                    for m, value in sorted(o.get("price_changes", {}).items(), key=lambda p: int(p[0]))
                ),
                money(a.direct_kopecks(o["price"] * 100, o["direct"], o.get("shares", {})) / 100),
                str(o["start"]) + " / " + str(o["volumes"][str(o["start"])][raw["case"]]),
            ]
            for o in sales["offers"].values()
        ],
    )
    cohorts = [
        [sales["offers"][key]["name"], f"{row['monthly_churn']:.4%}".replace(".", ","),
         *[str(row[k]) for k in ("end", "expired", "renewed", "lost", "new")]]
        for key, row in selected.get("commercial", {}).items() if "monthly_churn" in row
    ]
    if cohorts:
        add("Движение подписок",
            ["Активные на конец горизонта. Новые подключения включают замещение выбывших."],
            [["Источник", "Отток/мес.", "Активны", "Истекло", "Продлено", "Выбыло", "Новые"], *cohorts])
    add(
        "План и капитальные затраты",
        [
            "Начало — " + plan["first"] + ". Старт продаж в месяце " + str(plan["launch"]) + ".",
            *[f"{i['name']} · {i['months']} мес." for i in plan["stages"]],
            *[
                f"{i['name']} · {i['quantity']} шт. по {money(i['rub_per_unit'])}, срок {i['life_months']} мес."
                for i in assets["assets"].values()
            ],
        ],
    )
    add(
        "Команда и расходы",
        [
            "Численность по месяцам изменения и оклад на руки.",
            *[
                f"{i['title']} · {money(i['net_rub_month'])}/мес. · "
                + ", ".join(
                    f"с мес. {t} — {n} чел."
                    for t, n in sorted(i["people"].items(), key=lambda x: int(x[0]))
                )
                for i in team["positions"].values()
            ],
            "Инфраструктура в месяц — " + money(costs["infrastructure_month"]),
            "Маркетинг в месяц — " + money(costs["marketing_month"]),
        ],
    )
    add(
        "Финансирование и налоги",
        [
            f"Собственный взнос в месяце {funding['equity_month']} — {money(funding['equity_rub'])}",
            f"Ставка займа {funding['interest']:.2%}. Дисконтирование {funding['discount']:.2%}. Режим на старте — {tax['regime']}.",
        ],
    )

    modern = "INV_NPV" in selected["metrics"]
    labels={"INV_NPV":"NPV инвесторов","ROI":"ROI инвесторов","DPP":"Диск. окупаемость","INV_XIRR":"XIRR инвесторов","NEED":"Потребность","GAP":"Макс. дефицит","NPV":"NPV проекта","XIRR":"XIRR проекта"} if modern else {}
    names=["NPV","FCF","PI","ROI","PP","XIRR"]
    if modern:
        names.extend(["DPP","INV_NPV","INV_XIRR","NEED","GAP"])
        years=selected.get("workspace",{}).get("years",[])
        if years:
            for title,items in (
                ("Результаты по годам", [("Выручка без НДС","9"),("Валовая прибыль","gross_profit"),("EBITDA","ebitda"),("Опер. прибыль","ebit"),("Чистая прибыль","16")]),
                ("Денежные потоки", [("FCF","46"),("После долга","after_debt"),("Инвесторы","investor"),("Долг","debt"),("Остаток","45")]),
                ("Команда и налоги",[("ФОТ","payroll"),("НДФЛ","pit"),("Взносы","levies"),("НДС уплачен","vat_due"),("Налог уплачен","paid_tax")]),
            ):
                add(title + " · " + selected["name"],["Тыс. ₽. Долг и денежный остаток показаны на конец года."],
                    [["Год"]+[label for label,_ in items]]+[[str(i)]+[f"{row[key]/1000:,.2f}".replace(","," ").replace(".",",") for _,key in items] for i,row in enumerate(years,1)])

    def show(m, k):
        obj = m["metrics"][k]
        n = obj["value"]
        if obj["error"] or n is None:
            if k in ("PP","DPP") and obj["error"] == "NO_SOLUTION":
                return "Нет за 60 мес."
            if obj["error"] in ("MULTIPLE_ROOTS", "UNCONFIRMED_METHODOLOGY"):
                return "Не подтверждён"
            return "Нет решения" if obj["error"] == "NO_SOLUTION" else "Недоступно"
        if k in ("ROI", "XIRR","INV_XIRR"):
            return f"{n:.3%}"
        if k == "PI":
            return f"{n:.3f}"
        return str(int(n)) + " мес." if k in ("PP","DPP") else money(n)

    add(
        "Сценарии и инвестиционные показатели",
        [
            "ИФТП 2.2 · Россия. FCF до финансирования, ACT/365 от первой даты. PI по дисконтированным притокам и оттокам FCF. ROI по заданным потокам. Без выплат и стоимости выхода −100% не доказывает полной потери инвестиций. С 2028 года применены прогнозные параметры." if modern else "ROI и PI по ИФТП зависят от объёма финансирования. ",
            "Диагностический расчёт. Положительный NPV сам по себе не подтверждает инвестиционную привлекательность."
        ],
        [["Метрика"] + [m["name"] for m in models]]
        + [[("Первое достижение "+k if modern and k in ("PP","DPP") else labels.get(k,k))] + [show(m, k) for m in models] for k in names]
        + ([["Устойчивая "+k+" до конца горизонта"]+[
            str(m["payback"][k]["stable"])+" мес." if m["payback"][k]["stable"] is not None
            else "Не достигнута" for m in models] for k in ("PP","DPP")] if modern and all(m.get("payback") for m in models) else []),
    )
    add(
        "Проверка, риски и ограничения",
        [m["name"]+" · "+v for m in models for v in m.get("consistency",[])] +
        [(("Частичная проверка. "+state["progress"]["coverage"][k]+" ") if k in state.get("progress",{}).get("coverage",{}) else "")+state.get("reading",{}).get(k,v) for k,v in state["opinions"].items()
            if k!="A-21" or not models[1].get("diagnostics",{}).get("sensitivity") or state.get("assessments",{}).get(k)!="INSUFFICIENT_DATA"]
        or ["Заключения отсутствуют."],
    )
    tests=models[1].get("diagnostics",{}).get("sensitivity",[])
    if tests:
        add("Чувствительность базового сценария",["Один фактор за раз. Остальные условия базового расчёта сохранены."],
            [["Фактор","NPV","Изменение NPV"]]+[[v["label"],money(v.get("npv")),money(v["delta"]) if "delta" in v else v["reason"]] for v in tests])
    refs = snap["research"]
    urls = []
    for item in refs:
        url = item.get("url")
        if not isinstance(url, str):
            continue
        try:
            target = urlsplit(url)
            if (
                target.scheme == "https"
                and target.hostname
                and not target.username
                and not target.password
            ):
                urls.append(url)
        except ValueError:
            continue
    add(
        "Происхождение предпосылок",
        [
            "Гипотезы требуют подтверждения. Ручное закрепление не подтверждает рыночную цену.",
            *[
                o["name"]
                + " · "
                + (
                    "цена закреплена пользователем"
                    if "A-10.offers." + key + ".price" in raw["pins"]
                    else "цена — гипотеза AI"
                )
                + " · "
                + prose(o["rationale"], meta.get("readings",{}))
                for key, o in sales["offers"].items()
            ],
            *(
                [str(x.get("quote", ""))[:260] for x in refs[:5]]
                if refs
                else ["Внешние источники не приложены."]
            ),
        ],
        urls=list(dict.fromkeys(urls)),
    )
    for title, keys, head in [
        (
            "ОФР",
            ["net_sales", "expenses", "tax", "profit"],
            ["Продажи без НДС", "Себестоимость", "Налог", "Прибыль"],
        ),
        ("ОДДС", ["receipts", "payroll", "capex", "cash"], ["Поступления", "ФОТ", "CAPEX", "FCF"]),
    ]:
        add(
            title + " · " + selected["name"],
            ["Помесячная выборка за 60 месяцев. Расходы приведены со знаком исходного отчёта."],
            [["Месяц", *head]]
            + [[str(m["month"]), *[money(m[k]) for k in keys]] for m in selected["months"]],
        )
    return dict(
        name=meta["name"],
        date=meta["date"],
        title=f"{state.get('method','IFTP-2.0-research')} · Версия {meta['version']} · {selected['name']}",
        notice="Предварительная исследовательская модель. Использованы контрольные ответы и непроверенные предпосылки."
        if raw["inputs"]["origin"] == "synthetic" or state.get("chat_mode")=="mock"
        else "Исследовательская модель. Предложения AI — гипотезы, требующие подтверждения.",
        sections=sections,
        bars=[
            dict(label=m["name"], value=m["metrics"]["NPV"]["value"])
            for m in models
            if m["metrics"]["NPV"]["value"] is not None
        ],
    )
