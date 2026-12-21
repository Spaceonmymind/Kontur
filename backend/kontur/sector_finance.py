"""Indicative project cash flows in RUB, no reference-workbook cash or metrics."""

from datetime import date
from math import fsum, isfinite
from financial_engine.investment import xirr

VERSION = "SF-1.0"
DEFAULTS = {
    "launch": ("Первый месяц продаж, мес.", 1),
    "equipment": ("Доля оборудования, %", 60),
    "payroll": ("ФОТ, ₽/мес.", 300000),
    "charges": ("Начисления, %", 30),
    "marketing": ("Маркетинг, ₽/мес.", 50000),
    "admin": ("Управление, ₽/мес.", 30000),
    "infra": ("Доп. инфраструктура, ₽/мес.", 20000),
    "implementation": ("Затраты на внедрение, ₽/клиент", 75000),
    "capex": ("CAPEX на старте, ₽", 1500000),
    "equity": ("Взнос на старте, ₽", 0),
    "tax": ("Условный налог на прибыль, %", 20),
    "discount": ("Дисконт за год, %", 20),
    "lag": ("Срок оплаты, мес.", 1),
}
LABELS = {
    "payroll": "ФОТ",
    "charges": "Начисления",
    "marketing": "Маркетинг",
    "admin": "Управление",
    "infra": "Доп. инфраструктура",
    "opex": "OPEX",
    "depreciation": "Амортизация",
    "ebit": "Операционная прибыль",
    "tax": "Налог",
    "receipts": "Поступления",
    "payments": "Выплаты без CAPEX",
    "wc": "Дебиторская задолженность",
    "delta": "Изменение оборотного капитала",
    "fcf": "FCF",
    "balance": "Остаток с финансированием",
}
DATES = [date(2027 + i // 12, 1 + i % 12, 1) for i in range(61)]


def defaults(key):
    return {
        k: (3 if k == "lag" and key == "govtech_finance" else v)
        for k, (_, v) in DEFAULTS.items()
        if k != "implementation" or key == "ai_agents"
    }


def valid(key, values):
    return all(
        (k in defaults(key) or k == "clients")
        and isfinite(v)
        and 0 <= v <= (12 if k == "lag" else 100 if k in ("tax", "charges", "discount") else 1e12)
        and (k != "launch" or (int(v) == v and 1 <= v <= 9))
        and (k != "equipment" or v <= 100)
        and (k != "lag" or int(v) == v)
        for k, v in values.items()
    )


def metrics(flows, rate):
    discounted = [
        v / (1 + rate) ** ((d - DATES[0]).days / 365) for v, d in zip(flows, DATES, strict=True)
    ]
    root = xirr(flows, DATES)
    unstable = False
    if isinstance(root, float):
        residual = fsum(
            v / (1 + root) ** ((d - DATES[0]).days / 365) for v, d in zip(flows, DATES, strict=True)
        )
        if abs(residual) > 0.01:
            unstable = True
            root = None
    signs = [v > 0 for v in flows if v]
    changes = sum(a != b for a, b in zip(signs, signs[1:]))
    cumulative = [fsum(flows[: i + 1]) for i in range(len(flows))]
    last = max((i for i, x in enumerate(cumulative) if x < 0), default=-1)
    capital = -flows[0]
    return dict(
        npv=fsum(discounted),
        fcf=fsum(flows),
        xirr=root if isinstance(root, float) else None,
        reason=""
        if isinstance(root, float)
        else (
            "Возможны несколько корней"
            if changes > 1
            else "Нет смены знака"
            if not changes
            else "Численно неустойчиво"
            if unstable
            else "Корень не определён"
        ),
        pi=fsum(discounted[1:]) / capital if capital else None,
        roi=fsum(flows) / capital if capital else None,
        pp=last + 1 if capital and last < 60 else None,
        need=-min(0, min(cumulative)),
    )


def attach(m, forecast):
    key = m["choice"]["key"]
    user = m["choice"].get("finance", {})
    if not valid(key, user):
        raise ValueError("Invalid budget")
    user = {
        **{k: v["value"] for k, v in m.get("advice", {}).items() if k not in m["fields"]},
        **user,
    }
    a = defaults(key) | user
    staff = m["choice"].get("staff") or m.get("proposed_staff", [])
    if staff:
        a["payroll"] = sum(t["salary"] * t["count"] for t in staff)
    if "clients" in a:
        a.pop("clients")
    forecast.update(
        profile=VERSION,
        notice="SF-1.0 · Предварительная отраслевая оценка, отдельно от ИФТП. Период 2027–2031. Суммы без НДС. Реальные договоры и учётная политика не подтверждены.",
        assumptions=[
            [
                DEFAULTS[k][0],
                v,
                ("Штатная гипотеза AI" if m.get("proposed_staff") else "По штатному плану")
                if k == "payroll" and staff
                else "Гипотеза AI"
                if k in m.get("advice", {})
                else "Ввод пользователя"
                if k in user
                else "Пример",
            ]
            for k, v in a.items()
        ],
        labels=LABELS,
    )
    for plan in forecast["plans"]:
        for i, c in enumerate(plan["cases"]):
            factor = (1.1, 1, 0.9)[i]
            capex = a["capex"] * factor
            cash = a["equity"] - capex
            lag = int(a["lag"])
            wc = 0
            flows = [-capex]
            rows = c["months"]
            if len(rows) != 60:
                raise ValueError("Expected 60 months")
            for j, r in enumerate(rows):
                if key == "ai_agents":
                    r["costs"]["Внедрения"] = (
                        r["counts"]["Новые клиенты"] * a["implementation"] * factor
                    )
                    r["cost"] = fsum(r["costs"].values())
                    r["profit"] = r["revenue"] - r["cost"]
                t = {k: a[k] * factor for k in ("payroll", "marketing", "admin", "infra")}
                if staff:
                    t["payroll"] = (
                        sum(t1["salary"] * t1["count"] for t1 in staff if t1["start"] <= j + 1)
                        * factor
                    )
                t["charges"] = t["payroll"] * a["charges"] / 100
                opex = fsum(t.values())
                dep = capex / 60
                ebit = r["profit"] - opex - dep
                tax = max(0, ebit) * a["tax"] / 100
                receipts = rows[j - lag]["revenue"] if j >= lag else 0
                delta = r["revenue"] - receipts
                wc += delta
                payments = r["cost"] + opex + tax
                fcf = receipts - payments
                flows.append(fcf)
                cash += fcf
                r["cash"] = dict(
                    **t,
                    opex=opex,
                    depreciation=dep,
                    ebit=ebit,
                    tax=tax,
                    receipts=receipts,
                    payments=payments,
                    wc=wc,
                    delta=delta,
                    fcf=fcf,
                    balance=cash,
                )
            for j, y in enumerate(c["years"]):
                part = rows[j * 12 : j * 12 + 12]
                for k in ("cost", "profit"):
                    y[k] = fsum(r[k] for r in part)
                y["costs"] = {k: fsum(r["costs"][k] for r in part) for k in part[0]["costs"]}
                y["cash"] = {
                    k: part[-1]["cash"][k]
                    if k in ("wc", "balance")
                    else fsum(r["cash"][k] for r in part)
                    for k in LABELS
                }
            result = metrics(flows, a["discount"] / 100)
            gap = max(0, result["need"] - a["equity"])
            notes = [m["risk"]]
            if gap:
                notes.append("Проверьте покрытие кассового разрыва. Взноса недостаточно.")
            if wc > 0.01:
                notes.append(
                    "Часть выручки останется к получению после горизонта. Проверьте сроки оплаты."
                )
            if result["npv"] <= 0:
                notes.append(
                    "Приведённый поток не покрывает инвестиции. Проверьте спрос и постоянные расходы."
                )
            else:
                notes.append(
                    "Положительная оценка зависит от допущений. Подтвердите продажи и ставки затрат."
                )
            c["investment"] = dict(
                **result, gap=gap, capex=capex, equity=a["equity"], factor=factor, notes=notes
            )
    return forecast
