"""Offline SF-1.0 acceptance on the five demo /market JSON responses. No engine imports."""

import json
import sys
from calendar import monthrange
from decimal import Decimal as D, getcontext
from pathlib import Path
from math import ceil

getcontext().prec = 52
days = [0]
for j in range(60):
    days.append(days[-1] + monthrange(2027 + j // 12, j % 12 + 1)[1])
errors = {}


def check(a, b, group="RUB", eps="1e-6"):
    diff = abs(D(a) - D(b))
    errors[group] = max(diff, errors.get(group, 0))
    assert diff < D(eps), (group, a, b, diff)


def investment(f, v):
    # Solve polynomial in daily discount factor, with integer powers.
    def pv(q):
        if not q:
            return f[0]
        return sum(x * q**t for x, t in zip(f, days, strict=True))

    npv = pv(D("1.2") ** (D(1) / -365))
    check(v["npv"], npv, "NPV")
    check(v["pi"], 1 - npv / f[0], "PI", "1e-10")
    check(v["roi"], -sum(f) / f[0], "ROI", "1e-10")
    check(v["fcf"], sum(f))
    balances = [sum(f[:i]) for i in range(1, 62)]
    pp = next((i for i in range(1, 61) if min(balances[i:]) >= 0), None)
    assert pp == v["pp"]
    check(v["need"], -min(balances))
    check(v["gap"], max(0, -min(balances) - v["equity"]))
    signs = [x > 0 for x in f if x]
    n = sum(a != b for a, b in zip(signs, signs[1:]))
    if n != 1:
        assert v["xirr"] is None and v["reason"] == (
            "Нет смены знака" if not n else "Возможны несколько корней"
        )
        return str(n) + " changes"
    lo, hi = D(0), D(2)
    assert pv(lo) < 0 < pv(hi)
    for _ in range(130):
        mid = (lo + hi) / 2
        if pv(mid) > 0:
            hi = mid
        else:
            lo = mid
    rate = mid**-365 - 1
    if v["xirr"] is None:
        assert v["reason"] == "Численно неустойчиво"
        # Even binary64 rounding of this independent root is ill-conditioned.
        assert abs(pv((1 + D(float(rate))) ** (D(1) / -365))) > D(".01")
        return "unstable"
    check(v["xirr"], rate, "XIRR", "1e-10")
    check(pv((1 + v["xirr"]) ** (D(1) / -365)), 0, "residual", ".01")
    return str(round(rate, 7))


def audit(m):
    key = m["choice"]["key"]
    assert m["forecast"]["profile"] == "SF-1.0"
    assert m["choice"].get("finance", {}) in (
        [{}, {"implementation": 75000}] if key == "ai_agents" else [{}]
    )
    lag = 3 if key == "govtech_finance" else 1
    for plan in m["forecast"]["plans"]:
        for idx, c in enumerate(plan["cases"]):
            mult = D(11 - idx) / 10
            cap = 1500000 * mult
            v = c["investment"]
            check(v["capex"], cap)
            check(v["equity"], 0)
            f = [-cap]
            sales = [D(0)] * lag
            last = prev = eligible = D(0)
            assert len(c["months"]) == 60 and len(c["years"]) == 5
            for y, actual in enumerate(c["years"]):
                inputs = m["cases"][idx]["years"][y]
                x = {k: D(v) for k, v in inputs["inputs"].items()}
                target = D(inputs["units"][3])
                check(actual["units"], target)
                delay = 3 if idx == 0 and y == 0 else 0
                active = 9 if idx == 2 else 12 - delay
                renewed = min(target, eligible * x.get("EDU_RENEWAL_RATE", 0))
                eligible = target - (target - renewed) * x.get("EDU_REFUND_RATE", 0)
                rows = c["months"][12 * y : 12 * y + 12]
                for j, r in enumerate(rows):
                    step = j + 1 - delay
                    n = target / active if 1 <= step <= active else D(0)
                    if key not in ("edtech", "govtech_finance"):
                        n = (
                            target
                            - max(D(0), target - last)
                            * min(active, max(0, active - step))
                            / active
                        )
                    check(n, r["units"])
                    if key == "ai_agents":
                        add = max(0, n - prev)
                        all_tasks = (
                            n * x["AI_AGENTS_PER_CLIENT"] * x["AI_TASKS_AGENT_MONTH"]
                        )
                        rev = (
                            all_tasks
                            * x["AI_PAID_TASK_SHARE"]
                            * x["AI_PRICE_PAID_TASK"]
                            + add * x["AI_IMPLEMENTATION_FEE"]
                        )
                        costs = {
                            "Внедрения": add * 75000 * mult,
                            "Все обработки": all_tasks * x["AI_VAR_COST_ALL_TASK"],
                        }
                    elif key == "data_api":
                        calls = n * x["DATA_API_CALLS_CLIENT_MONTH"]
                        rev = (
                            calls * x["DATA_USABLE_SHARE"] * x["DATA_PRICE_CALL"]
                            if "Подписка" not in r["income"]
                            else n * x["DATA_SUBSCRIPTION_MONTH"]
                        )
                        costs = {
                            "Хранение": n * x["DATA_STORAGE_COST_CLIENT_MONTH"],
                            "Обработка": calls * x["DATA_PROCESSING_COST_CALL"],
                            "Исходные данные": rev * x["DATA_SOURCE_COST_SHARE"],
                        }
                    elif key == "blockchain":
                        nodes = n * x["CHAIN_NODES_PER_PARTICIPANT"]
                        rev = (
                            n * x["CHAIN_TX_PARTICIPANT_MONTH"] * x["CHAIN_TX_FEE"]
                            + nodes * x["CHAIN_NODE_FEE_MONTH"]
                        )
                        costs = {
                            "Аудит": x["CHAIN_SECURITY_AUDIT_YEAR"] / 12,
                            "Инфраструктура": nodes * x["CHAIN_NODE_COST_MONTH"],
                        }
                    elif key == "edtech":
                        renew = renewed / active if n else 0
                        rev = (n - renew) * (1 - x["EDU_REFUND_RATE"]) * x[
                            "EDU_COURSE_PRICE"
                        ] + renew * x["EDU_RENEWAL_PRICE"]
                        costs = {
                            "Платформа": target * x["EDU_PLATFORM_COST_LEARNER_MONTH"],
                            "Контент": x["EDU_CONTENT_COST_YEAR"] / 12,
                            "Обучение": ceil(target / x["EDU_TEACHER_CAPACITY"])
                            * x["EDU_TEACHER_COST_MONTH"],
                        }
                    else:
                        stages = (
                            n
                            * x["GOV_FUNDING_PROB"]
                            * x["GOV_WIN_PROB"]
                            * x["GOV_ACCEPTED_STAGES"]
                        )
                        accepted = (
                            stages * x["GOV_CONTRACT_VALUE"] / x["GOV_TOTAL_STAGES"]
                        )
                        rev = accepted * (1 + x["GOV_SUPPORT_FEE_RATE"])
                        costs = {
                            "Этапы": stages * x["GOV_DELIVERY_COST_STAGE"],
                            "Сопровождение": accepted * x["GOV_SUPPORT_COST_RATE"],
                        }
                    prev = n
                    for k, vv in costs.items():
                        check(vv, r["costs"][k])
                    direct = sum(costs.values())
                    check(rev, r["revenue"])
                    check(sum(r["income"].values()), rev)
                    check(direct, r["cost"])
                    check(rev - direct, r["profit"])
                    sales.append(rev)
                    income = rev - direct - 490000 * mult - cap / 60
                    tax = max(D(0), income) / 5
                    received = sales[-lag - 1]
                    f.append(income - tax + cap / 60 + received - rev)
                    for k, z in dict(
                        payroll=300000 * mult,
                        charges=90000 * mult,
                        admin=30000 * mult,
                        marketing=50000 * mult,
                        infra=20000 * mult,
                        opex=490000 * mult,
                        ebit=income,
                        depreciation=cap / 60,
                        tax=tax,
                        receipts=received,
                        payments=direct + 490000 * mult + tax,
                        wc=sum(sales[-lag:]),
                        delta=rev - received,
                        fcf=f[-1],
                        balance=sum(f),
                    ).items():
                        check(z, r["cash"][k])
                last = target
                for k in ("revenue", "cost", "profit"):
                    check(sum(r[k] for r in rows), actual[k])
                for group in ("cash", "counts", "income", "costs"):
                    for k, z in actual[group].items():
                        check(
                            z,
                            rows[-1][group][k]
                            if (group == "cash" and k in ("wc", "balance"))
                            or (group == "counts" and k in ("Активные агенты", "Узлы"))
                            else sum(r[group][k] for r in rows),
                        )
            print(
                key,
                idx,
                round(v["npv"], 2),
                round(v["pi"], 4),
                round(v["roi"] * 100, 2),
                v["pp"],
                round(v["need"], 2),
                investment(f, v),
            )


if __name__ == "__main__":
    for name in ("ai_agents", "data_api", "blockchain", "edtech", "govtech_finance"):
        obj = json.loads(
            (Path(sys.argv[1]) / (name + ".json")).read_text(), parse_float=D
        )
        assert obj["choice"]["key"] == name
        audit(obj)
    print({k: float(v) for k, v in errors.items()})
