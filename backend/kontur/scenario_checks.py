"""Non-persistent diagnostics against verified IFTP-2.1 family snapshots."""

from copy import deepcopy
from math import isclose, isfinite
import json

from . import agent_inputs as a, finance_adapter as fa

FACTORS = {
    "churn": "Месячный отток +1 п. п. при заданной активной базе",
    "price": "Цены +10%",
    "demand": "Спрос +10%",
    "salary": "Оклады +10%",
    "opex": "Операционные расходы +10%",
    "launch": "Старт продаж на месяц позже",
    "direct": "Прямые затраты +10%",
    "discount": "Дисконтирование +1 п. п.",
}


def variant(proposals, factor, case="base"):
    """Integer rubles / counts use nearest integer with halves rounded up."""

    def up(n):
        return (11 * n + 5) // 10

    v = deepcopy(proposals)
    if factor not in FACTORS:
        raise ValueError(factor)
    if factor == "salary":
        for position in v["A-08"]["positions"].values():
            position["net_rub_month"] = up(position["net_rub_month"])
            if "salaries" in position:
                position["salaries"] = {m: up(v) for m, v in position["salaries"].items()}
    elif factor == "opex":
        costs = v["A-09"]
        for k in costs:
            if k.endswith(("_month", "_year", "_quarter")):
                costs[k] = up(costs[k])
    elif factor == "discount":
        v["A-12"]["discount"] = round(v["A-12"]["discount"] + 0.01, 12)
    elif factor == "launch":
        v["A-06"]["launch"] += 1
    for offer in v["A-10"]["offers"].values():
        if factor in ("price", "direct"):
            raise ValueError("use kopeck sensitivity after input validation")
        elif factor == "churn":
            rates = offer.get("monthly_churn", {})
            if case in rates:
                rates[case] = round(rates[case] + 0.01, 6)
        elif factor == "demand":
            for triple in offer["volumes"].values():
                triple["base"] = up(triple["base"])
        elif factor == "launch":
            offer["start"] += 1
            if offer["start"] > 60:
                raise ValueError("outside horizon")
            for key in ("volumes", "price_changes"):
                if key in offer:
                    offer[key] = {str(int(m) + 1): x for m, x in offer[key].items() if int(m) < 60}
    return v


def sensitivity(settings, snap, baseline, *, factor_only=None):
    """Vary a single family in a private copy. Never write jobs, change pins or call a provider."""
    raw = snap["synthetic_inputs"]["data"]
    if (factor_only is None and raw["case"] != "base") or snap[
        "contract"
    ] not in a.SEMANTIC_PROFILES:
        return []
    data, sha = fa.bundle(settings.research_bundle)
    if sha != snap["bundle"] or not isinstance(baseline, (int, float)) or not isfinite(baseline):
        return []
    rows = []
    for factor, label in FACTORS.items():
        if factor_only is not None and factor != factor_only:
            continue
        if factor == "churn" and not any("monthly_churn" in t for t in raw["terms"].values()):
            if factor_only:
                rows.append(dict(label=label, reason="Для выбранного сценария ставка оттока не задана."))
            continue
        row = {"label": label}
        try:
            if factor in ("price", "direct"):
                key = "cost" if factor == "direct" else "price"
                if not any(any(s[key]) for s in raw["sources"]):
                    row["reason"] = "Базовая величина равна нулю"
                else:
                    # Do not coerce 330 kopecks back to a whole-ruble user input.
                    result = a._run(settings, deepcopy(snap), sensitivity=key)
                    npv = result["metrics"]["NPV"]["value"]
                    if npv is None or not isfinite(npv):
                        raise ValueError("NPV")
                    row.update(npv=npv, delta=npv - baseline, precision="kopeck")
                rows.append(row)
                continue
            proposed = variant(raw["proposals"], factor, raw["case"])
            if proposed == raw["proposals"]:
                row["reason"] = "Нет изменяемой величины с учётом округления"
            else:
                trial = deepcopy(snap)
                # Pins remain in the original. This is a counterfactual, never an approved input.
                prepared = a.build(
                    data,
                    a.parse(proposed),
                    raw["case"],
                    raw["pins"],
                    raw["conflicts"],
                    live=snap["workflow_provenance"].get("test_fixture") is False,
                    horizon=raw["horizon"],
                    method=snap["contract"],
                )
                trial["synthetic_inputs"]["data"] = json.loads(fa.encode(prepared))
                result = fa.calculate(settings, trial)
                npv = result["metrics"]["NPV"]["value"]
                if npv is None or not isfinite(npv):
                    raise ValueError("NPV")
                row.update(npv=npv, delta=npv - baseline)
                if factor == "churn":
                    totals = commerce(result["trace"][-1]["sources"])
                    changes = {key: {"new": v["new"], "lost": v["lost"]} for key,v in totals.items()
                               if "monthly_churn" in v}
                    row["cohorts"] = changes
                    row["label"] += ". " + "; ".join(
                        f"{proposed['A-10']['offers'][k]['name']} — подключений {v['new']}, выбытий {v['lost']}"
                        for k,v in changes.items())
        except (ValueError, ArithmeticError):
            row["reason"] = "Вариант несовместим с календарём или условиями модели"
        rows.append(row)
    return rows


def reconcile(raw, trace):
    """Check all sources in kopecks, including post-horizon collections."""
    issues = []
    months = trace["months"]
    sources = {x["id"]: x for x in raw["sources"]}
    plan = raw["proposals"]["A-06"]
    offers = raw["proposals"]["A-10"]["offers"]
    if len(months) != 60 or set(sources) != set(offers) or set(trace["sources"]) != set(offers):
        return ["Неполный календарь или состав источников дохода"]
    if sum(t["months"] for t in plan["stages"]) >= plan["launch"]:
        issues.append("Не завершена разработка к старту продаж")
    for key, o in offers.items():
        src = sources[key]
        term = raw["terms"][key]
        if (
            o["price_unit"] != o["cost_unit"]
            or o["price_unit"] != "RUB/" + o["unit"]
            or raw["proposals"]["A-09"]["unit"] != "RUB"
        ):
            issues.append("Валюта или единица цены и затрат различаются")
        if (
            o["start"] < plan["launch"]
            or o["interval"] < 1
            or not -59 <= o["cash_lag"] <= 59
            or term["term"] % o["interval"]
            or src["interval"] != o["interval"]
            or src["unit"] != o["unit"]
            or src["collections"][0][0] != o["cash_lag"]
            or term["service_months"] != max(o["recognition"], 1)
        ):
            issues.append("Срок договора, запуска или оплаты не согласован")
        stream = trace["sources"][key]
        total = 0
        if len(stream["months"]) != 60:
            issues.append("Неполный график продаж")
            continue
        rate = o.get("monthly_churn", {}).get(raw["case"])
        if term.get("monthly_churn") != rate:
            issues.append("Ставка оттока не совпадает с параметром сценария")
        previous = 0
        prices = {1: o["price"], **{int(k): v for k, v in o.get("price_changes", {}).items()}}
        expected_cost = 0
        for i, m in enumerate(stream["months"]):
            if rate is not None:
                if (m.get("monthly_churn") != rate or m.get("expired") != previous
                    or m["renewals"] + m["lost"] != previous
                    or m["new_clients"] + m["renewals"] != m["active_clients"]
                    or m["active_clients"] != src["volume"][i]):
                    issues.append("Движение подписок не согласовано с активной базой или ставкой оттока")
                previous = m["active_clients"]
            price = 100 * prices[max(k for k in prices if k <= i + 1)]
            if (
                price != m["price"]
                or price != src["price"][i]
                or m["volume"] != src["volume"][i]
                or (i + 1 < o["start"] and m["volume"])
            ):
                issues.append("Расхождение цены, старта или количества продаж")
            if o.get("shares"):
                cost = a.direct_kopecks(price, o["direct"], o["shares"])
                if cost != src["cost"][i]:
                    issues.append("Прямые затраты не соответствуют цене и ставкам выплат")
                expected_cost += cost * m["billable"]
            total += m["billable"] * price
        if o.get("shares") and sum(m["direct"] for m in stream["months"]) + sum(stream["future_direct"]) != expected_cost:
            issues.append("Сумма прямых затрат не соответствует оплачиваемым продажам")
        for field in ("revenue", "invoice", "cash"):
            if sum(m[field] for m in stream["months"]) + sum(stream["future_" + field]) != total:
                issues.append(
                    "Стоимость договоров расходится с начислениями, счетами или поступлениями"
                )
    balance = 0
    for i, m in enumerate(months):
        balance += m["revenue"] - m["cash"]
        if not isclose(balance, m["receivable"] - m["advance"], rel_tol=1e-10, abs_tol=0.005):
            issues.append("Поступления не согласованы с выручкой, авансами и задолженностью")
        if not isclose(
            m["cash"], m["statement"].get("21", m["statement"].get(21)), rel_tol=0, abs_tol=0.005
        ):
            issues.append("Поступления расходятся с отчётом о движении денег")
    return list(dict.fromkeys(issues))


def assess(settings, snap, trace, metrics):
    if snap["contract"] not in a.SEMANTIC_PROFILES:
        return {}
    raw = snap["synthetic_inputs"]["data"]
    result = {"issues": reconcile(raw, trace)}
    if raw["case"] == "base":
        result["sensitivity"] = sensitivity(settings, snap, metrics["NPV"]["value"])
    return result


def commerce(sources):
    """Report the engine's recorded units. Renewals are not observed customer retention."""
    from .analysis_brief import change_points

    result = {}
    for key, source in sources.items():
        rows = source["months"]
        if len(rows) != 60:
            continue
        volume = [r["volume"] for r in rows]
        last = max((i for i, n in enumerate(volume, 1) if n), default=0)
        facts = dict(
            series=change_points({str(i): v for i, v in enumerate(volume, 1)}),
            last=last,
            peak=max(volume),
            end=volume[-1],
        )
        if rows[-1].get("active_clients") is not None:
            signed = sum(r["new_or_renewed"] for r in rows)
            expired = signed - volume[-1]
            renewed = sum(r["renewals"] for r in rows)
            if "monthly_churn" in rows[-1]:
                facts.update(monthly_churn=rows[-1]["monthly_churn"],
                             contraction_lost=sum(r["contraction_lost"] for r in rows),
                             planned_lost=sum(r["planned_lost"] for r in rows))
            facts.update(
                new=signed - renewed, expired=expired, renewed=renewed, lost=expired - renewed
            )
        else:
            facts.update(total=sum(volume))
        result[key] = facts
    return result


def cash_facts(months):
    balances = [m["ledger"]["balance"] for m in months]
    trough = min(balances)
    return dict(
        first_gap=next((m for m, x in enumerate(balances, 1) if x < 0), None),
        peak_gap=balances.index(trough) + 1 if trough < 0 else None,
        end_balance=round(balances[-1], 2),
        vat_rates=sorted({m["ledger"]["vat_rate"] for m in months}),
    )


def consultation(settings, snap, question):
    """What-if only. Use the same typed inputs, unit, calendar and monthly ledger."""
    import re
    from decimal import Decimal, ROUND_HALF_UP

    q = question.casefold().replace("ё", "е")
    raw = snap["synthetic_inputs"]["data"]
    if snap["contract"] != a.ECONOMIC_VERSION:
        return "Выберите расчёт ИФТП-2.2."
    data, sha = fa.bundle(settings.research_bundle)
    if sha != snap["bundle"]:
        raise ValueError("bundle")
    baseline = a._run(settings, snap)
    months = baseline["trace"][-1]["months"]

    def trial(proposals):
        prepared = a.build(
            data,
            a.parse(proposals),
            raw["case"],
            raw["pins"],
            raw["conflicts"],
            live=snap["workflow_provenance"].get("test_fixture") is False,
            horizon=raw["horizon"],
            method=snap["contract"],
        )
        copy = deepcopy(snap)
        copy["synthetic_inputs"]["data"] = json.loads(fa.encode(prepared))
        return fa.calculate(settings, copy)

    def rub(n):
        return f"{n:,.2f} ₽".replace(",", " ").replace(".", ",")

    def funding(result):
        m = result["metrics"]
        return f"Потребность в финансировании {rub(m['NEED']['value'])}, дефицит {rub(m['GAP']['value'])}"

    salary = re.search("фот|оклад|зарплат|фонд.{0,8}оплат", q)
    if salary:
        rates = re.findall(r"([+−-]?\d{1,3}(?:[.,]\d{1,2})?)\s*%", q)
        if len(rates) != 1 or len(re.findall(r"\d+(?:[.,]\d+)?", q)) != 1:
            return "Укажите одно изменение окладов на весь горизонт, например «Снизить ФОТ на 10%»."
        rate = Decimal(rates[0].replace(",", ".").replace("−", "-"))
        lower = re.search("сниз|сниж|уменьш|сокра|ниже|меньше", q)
        higher = re.search("рост|увелич|повыс|повыш|выраст|больше", q)
        if (
            lower
            and higher
            or lower
            and rates[0].startswith("+")
            or higher
            and rate < 0
            or not (lower or higher or rates[0][0] in "+-−")
        ):
            return "Уточните направление изменения окладов, например «ФОТ +10%»."
        rate = -abs(rate) if lower else rate
        if rate < -100:
            return "Нельзя снизить оклады больше чем на 100%."

        def change(n):
            return int((Decimal(n) * (100 + rate) / 100).quantize(1, rounding=ROUND_HALF_UP))

        values = deepcopy(raw["proposals"])
        for position in values["A-08"]["positions"].values():
            position["net_rub_month"] = change(position["net_rub_month"])
            for month, value in position.get("salaries", {}).items():
                position["salaries"][month] = change(value)
        revised = trial(values)
        return (
            f"Оклады на руки {rate:+}% во всех месяцах при прежнем штате. "
            f"NPV {rub(baseline['metrics']['NPV']['value'])} → {rub(revised['metrics']['NPV']['value'])}. "
            f"До изменения. {funding(baseline)}. После изменения. {funding(revised)}."
        )
    price = bool(re.search("цен[ауые]|тариф", q))
    clients = bool(re.search("клиент|подписчик|пользовател", q))
    if price or clients:
        if price and clients or "%" in q or re.search("окупаем|npv|финансирован", q):
            return (
                "Выберите один порог по операционной прибыли — цену или число активных подписчиков."
            )
        candidates = [
            (k, o)
            for k, o in raw["proposals"]["A-10"]["offers"].items()
            if o["kind"] == "SUBSCRIPTION" and o["interval"] == 1 and o["recognition"] in (0, 1)
        ]
        if len(candidates) != 1:
            return "Нужна одна месячная подписка. Договоры, внедрения и лицензии не приравниваются к клиентам."
        key, offer = candidates[0]
        if clients and not re.search(
            "клиент|компани|организаци|подписчик|пользовател", offer["unit"], re.I
        ):
            return "В этой модели единица подписки не соответствует одному клиенту."
        # Last month only, no redistribution of volumes across past cohorts.
        if re.search(r"\d", q) and not re.fullmatch(r"\D*60\D*", q):
            return "Порог доступен для месяца 60 при неизменных остальных условиях."
        if offer["start"] >= 60 or not raw["sources"]:
            return "Недостаточно периодов для проверки порога."

        def ebit(n):
            proposed = deepcopy(raw["proposals"])
            x = proposed["A-10"]["offers"][key]
            if price:
                x.setdefault("price_changes", {})["60"] = n
            else:
                last = max(x["volumes"], key=int)
                x["volumes"]["60"] = {**x["volumes"][last], raw["case"]: n}
            return trial(proposed)["trace"][-1]["months"][-1]["ledger"]["ebit"]

        unit = (
            ("₽ с НДС" if offer.get("price_basis") != "net" else "₽ без НДС")
            if price
            else offer["unit"]
        )
        minimum = ebit(0)
        if minimum >= 0:
            return f"В месяце 60 операционная прибыль уже неотрицательна при нулевом значении ({unit})."
        probe = 1000
        gain = ebit(probe) - minimum
        if gain <= 0:
            return "Рост выбранного параметра не увеличивает операционную прибыль месяца 60."
        from math import ceil

        guess = ceil(-minimum * probe / gain)
        for n in (guess, guess + 1, guess - 1):
            if 0 < n <= (10**10 if price else 10**8):
                value = ebit(n)
                if value >= 0 and ebit(n - 1) < 0:
                    return (
                        f"Порог операционной безубыточности в месяце 60 — {n:,} ".replace(",", " ")
                        + f"({unit}). Операционная прибыль {rub(value)}. При значении на единицу меньше — убыток. "
                        "Изменена только месячная подписка за последний месяц. Расходы и другие продажи заданы прежним планом."
                    )
        return "На соседних значениях параметра подтвердить порог не удалось."
    if "финансирован" in q or "дефицит" in q:
        if re.search(r"\d|если|при измен", q):
            return "Для сравнения укажите изменение, например «Как изменится финансирование при росте ФОТ на 10%?»."
        return funding(baseline) + "."
    if "безубыт" in q:
        active = [m["ledger"]["ebit"] >= 0 and m["ledger"]["net_sales"] > 0 for m in months]
        first = next((str(i + 1) for i, v in enumerate(active) if v), "не достигнута")
        stable = next((str(i + 1) for i in range(len(active)) if all(active[i:])), "не достигнута")
        return (
            f"Операционная безубыточность при положительной выручке и неотрицательной операционной прибыли. "
            f"Первый месяц — {first}, устойчиво до конца горизонта — {stable}."
        )
    return "Уточните показатель — безубыточность, число клиентов, цена, ФОТ или финансирование."
