"""Read-only projections over scoped receipts and validated IFTP results."""

from datetime import date
import re
from sqlalchemy import text

from .assumption_review import Finding
from .partial_answer import decode


def restore(conn, row, slots):
    """Enrich this read only. Never accept numeric inputs or verdicts from raw prose."""
    calls = {
        s["result"]["call"]: k
        for k, s in slots.items()
        if (s.get("result") or {}).get("call")
        and (k == "A-10" or "A-13" <= k <= "A-22")
    }
    if not calls:
        return
    for call, receipt in conn.execute(
        text("""
        SELECT a.id, r.opinion FROM ai_calls a JOIN review_call_results r ON a.id=r.call_id
        WHERE a.id=ANY(:ids) AND a.project_key=:p AND a.user_key=:u AND a.status='SUCCEEDED'
        AND r.opinion->>'model'=a.model AND r.opinion->>'role'=a.details#>>'{configuration,role}'
        """),
        dict(ids=list(calls), p=str(row["project_id"]), u=str(row["owner_id"])),
    ):
        k = calls[call]
        if receipt.get("role") != k or not isinstance(receipt.get("raw"), str):
            continue
        entry = slots[k]["result"]
        try:
            obj, opened, _ = decode(receipt["raw"])
            if not isinstance(obj, dict):
                continue
            if k == "A-10":
                from .assumption_review import extract

                demand = extract(k, {"demand": obj.get("demand")}).get("demand", {})
                if demand:
                    entry.setdefault("research", {}).setdefault("demand", {}).update(demand)
                continue
            if receipt.get("finish") == "length" or opened:
                entry["cut"] = True
            if k > "A-17":
                continue
            if not entry.get("finding") and "finding" not in opened and obj.get("finding"):
                entry["finding"] = Finding.model_validate(obj["finding"]).model_dump()
        except (ValueError, TypeError, RecursionError):
            continue


def coverage(slots):
    out = {}
    for role, slot in slots.items():
        rec = slot.get("result") or {}
        if not "A-13" <= role <= "A-22" or not rec.get("opinion"):
            continue
        reasons = []
        profile = rec.get("profile") or {}
        if rec.get("cut") or profile.get("cut"):
            reasons.append("Ответ прерван до завершения заключения.")
        missed = profile.get("omitted_checks", 0)
        if missed:
            reasons.append(f"В запрос не вошло проверок — {missed}.")
        if role == "A-17":
            if rec.get("predates_review"):
                reasons.append("Итог составлен до повторного запроса и не учитывает его результат.")
            elif profile.get("missing_reviews") or any(
                k in slots and slots[k].get("state") in ("FAILED", "BLOCKED")
                for k in ("A-13", "A-14", "A-15", "A-16")
            ):
                reasons.append("При подведении итога были доступны не все независимые заключения.")
        if profile.get("incomplete_context"):
            reasons.append("Часть материалов не вошла в контекст запроса.")
        if rec.get("review_incomplete") and not rec.get("finding"):
            reasons.append("Нет полного обоснования замечания.")
        if reasons:
            out[role] = " ".join(reasons)
    return out


def recovery(months, raw):
    """Elapsed months from first ledger date, same ACT/365 as profile22.investment."""
    from financial_engine.profile22 import add_months

    start = date.fromisoformat(raw["horizon"])
    rate = (1 + raw["proposals"]["A-12"]["discount"]) ** (1 / 12) - 1
    result = {}
    for key in ("PP", "DPP"):
        first = stable = lost = None
        spent = False
        amount = 0
        for i, m in enumerate(months):
            x = m["ledger"]["fcf"]
            if key == "DPP":
                x /= (1 + rate) ** (12 * (add_months(start, i) - start).days / 365)
            amount += x
            if amount < 0:
                if stable is not None and lost is None:
                    lost = i
                stable = None
                spent = True
            elif spent and stable is None:
                stable = i
                if first is None:
                    first = i
        result[key] = dict(first=first, stable=stable, lost=lost, end=round(amount, 2))
    return result


def compare(props, schedule, demand):
    """Flag hypotheses for reconciliation, not automatic changes to volumes."""
    offers = props["A-10"]["offers"]
    issues = []
    setups = [k for k, o in offers.items() if o["kind"] == "IMPLEMENTATION" and k in schedule]
    contracts = [
        k
        for k, o in offers.items()
        if o["kind"] in ("LICENSE", "SUBSCRIPTION") and "new" in schedule.get(k, {})
    ]
    if setups and contracts and all("total" in schedule[k] for k in setups):
        count = sum(schedule[k]["total"] for k in setups)
        new = sum(schedule[k]["new"] for k in contracts)
        if count != new:
            issues.append(
                f"Внедрения — {count}, новые подключения — {new}. Уточните, возможны ли отдельные или повторные внедрения."
            )
    for key in contracts:
        s = schedule[key]
        if s.get("contraction_lost"):
            issues.append(f"{offers[key]['name']}: сокращение базы требует дополнительных выбытий "
                          f"сверх заданного оттока — {s['contraction_lost']}. Проверьте траекторию спроса.")
        if (
            "monthly_churn" not in s
            and s["expired"]
            and not s["lost"]
            and re.search(
                "отток|непродл|отказ от продл",
                demand + " " + offers[key].get("rationale", ""),
                re.I,
            )
        ):
            issues.append(
                f"{offers[key]['name']}: из {s['expired']} истёкших периодов продлены все {s['renewed']}. Проверьте допущение об оттоке."
            )
    business = props["A-03"].get("rationale", "")
    for key in setups:
        offer = offers[key]
        terms = offer.get("rationale", "") + " " + offer.get("description", "")
        after = r"после (?:при[её]мки|сдачи|выполнения)"
        before = r"предоплат|аванс"
        for a, b in [(after, before), (before, after)]:
            if re.search(r"внедрен[^.!?]{0,100}" + a, business, re.I) and re.search(b, terms, re.I):
                issues.append(
                    f"{offer['name']}: описания допускают разные сроки оплаты — аванс и расчёт после приёмки. Уточните условия договора."
                )
                break
    return issues
