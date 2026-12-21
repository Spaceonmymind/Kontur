"""Bound model messages before reserving funds. Never round or slice operands."""

from .finance_adapter import encode


def table(rows):
    if not rows or not all(isinstance(row, dict) for row in rows.values()):
        return rows
    fields = list(next(iter(rows.values())))
    if not all(row.keys() == set(fields) for row in rows.values()):
        return rows
    packed = dict(columns=fields, rows={k: [r[f] for f in fields] for k, r in rows.items()})
    return packed if len(encode(packed)) < len(encode(rows)) else rows


def compact_numbers(ctx):
    """Deduplicate repeated dimensions, preserve all keys, units and pinned inputs."""
    for key in ("metrics", "actuals", "saved_calculations"):
        if isinstance(ctx.get(key), list):
            seq = ctx[key]
            packed = table(dict(enumerate(seq)))
            if "columns" in packed:
                ctx[key] = packed
    for name in ("inputs", "financial_inputs"):
        if name not in ctx:
            continue
        data = ctx[name] = dict(ctx[name])
        for role, field in (("A-08", "positions"), ("A-07", "assets")):
            if isinstance(data.get(role), dict) and isinstance(data[role].get(field), dict):
                data[role] = {**data[role], field: table(data[role][field])}
    if "volume_order" in ctx and ctx["volume_order"] == ctx.get("order"):
        del ctx["volume_order"]
    if "offers" in ctx:
        offers = {key: dict(o) for key, o in ctx["offers"].items()}
        for key, o in offers.items():
            if ctx.get("units", {}).get(key) == [o.get("unit"), o.get("price_basis")]:
                del o["unit"]
                del o["price_basis"]
            if o.get("price_unit") and o["price_unit"] == o.get("cost_unit"):
                o["price_and_cost_unit"] = o.pop("price_unit")
                del o["cost_unit"]
        ctx["offers"] = table(offers)


def fit(packet, limit, check_chars=0):
    """One bounded pass. If mandatory fields still overflow caller must refuse."""
    if len(encode(packet)) + check_chars <= limit - 40:
        return
    ctx = packet["context"]
    compact_numbers(ctx)
    if len(encode(packet)) > limit and ctx.get("product") and ctx.get("offers"):
        # Model names and kinds are repeated in the offer terms.
        if packet["role"] in ("A-14", "A-15", "A-16"):
            ctx["product"] = {**ctx["product"], "model": "см. offers"}
    if len(encode(packet)) > limit and packet["role"] in ("A-15", "A-16"):
        # Keep the actual launch and scenario calendar, not the prose of the work plan.
        plan = ctx.get("inputs", {}).get("A-06", {})
        if "stages" in plan:
            ctx["inputs"]["A-06"] = {**plan, "stages_months": [s["months"] for s in plan["stages"]]}
            del ctx["inputs"]["A-06"]["stages"]
    if len(encode(packet)) > limit and packet["role"] in ("A-15", "A-16"):
        team = ctx.get("inputs", {}).get("A-08", {})
        if "positions" in team and "columns" not in team["positions"]:
            cols = ("title", "net_rub_month", "people", "salaries")
            rows = {k: [v.get(col) for col in cols] for k, v in team["positions"].items()}
            ctx["inputs"]["A-08"] = {**team, "positions": dict(columns=cols, rows=rows)}
    if len(encode(packet)) > limit and packet["role"] in ("A-15", "A-16"):
        # All quantities, dates, rates, units and IDs remain. Details are in the snapshot.
        assets = ctx.get("inputs", {}).get("A-07", {}).get("assets", {})
        if assets and "columns" not in assets:
            ctx["inputs"]["A-07"] = {
                **ctx["inputs"]["A-07"],
                "assets": table(
                    {
                        k: {
                            f: v
                            for f, v in rec.items()
                            if f not in ("description", "name", "rationale")
                        }
                        for k, rec in assets.items()
                    }
                ),
            }
        ctx["not_in_context"] = ["asset descriptions"]
        if len(encode(packet)) > limit:
            ctx.pop("product", None)
            ctx["not_in_context"].append("audience")
    for key in ("market_notes", "evidence", "evidence_claims"):
        if len(encode(packet)) > limit and ctx.get(key):
            container = ctx[key].copy()
            ctx[key] = container
            ctx[key + "_incomplete"] = True
            while container and len(encode(packet)) > limit:
                if isinstance(container, list):
                    container.pop()
                else:
                    container.popitem()
    if len(encode(packet)) > limit and "reviews" in ctx:
        ctx["reviews"] = dict(ctx["reviews"])
        for role, review in list(ctx["reviews"].items()):
            if len(encode(packet)) <= limit:
                break
            if len(review.get("reason", "")) > 320:
                ctx["reviews_incomplete"] = True
                ctx["reviews"][role] = {**review, "reason": excerpt(review["reason"], 320)}


def excerpt(text, limit):
    import re

    if len(text) <= limit:
        return text
    parts = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if len(" ".join([*parts, sentence])) > limit:
            break
        parts.append(sentence)
    return " ".join([*parts, "[см. оригинал]"])


def dialogue(turn, limit=7900):
    """Select complete topic records. Mark unavailable sections, never infer from gaps."""
    from .analysis_brief import change_points
    from copy import deepcopy

    msg = deepcopy(turn)
    for offer in msg["inputs"].values():
        if isinstance(offer, dict) and offer.get("volumes") and msg.get("case"):
            if isinstance(offer.get("monthly_churn"), dict):
                offer["monthly_churn"] = offer["monthly_churn"].get(msg["case"])
            offer["volumes"] = {k: v[msg["case"]] for k, v in offer["volumes"].items()}
    for item in msg["inputs"].values():
        if isinstance(item, dict) and item.get("volumes"):
            item["volumes"] = change_points(item["volumes"])
    if len(encode(msg)) <= limit:
        return msg
    compact_numbers(msg)
    topics = {
        "A-06": ("план", "запуск", "срок"),
        "A-07": ("актив", "капит", "оборуд", "capex"),
        "A-08": ("команд", "зарплат", "штат", "фот", "оклад", "сотруд"),
        "A-09": ("расход", "затрат", "opex"),
        "A-11": ("ндс", "налог", "взнос"),
        "A-12": ("финанс", "капитал", "инвест", "кредит", "займ", "дефицит"),
    }
    q = msg["question"].lower()
    required = {r for r, terms in topics.items() if any(t in q for t in terms)}
    omitted = msg["not_in_context"] = []
    for key in ("history", "sources"):
        while msg.get(key) and len(encode(msg)) > limit:
            if key not in omitted:
                omitted.append(key)
            msg[key] = msg[key][1:]
    for key in ("opinions", "sensitivity"):
        if (
            key in msg
            and len(encode(msg)) > limit
            and not any(t in q for t in ("проверк", "эксперт", "чувств", "риски"))
        ):
            del msg[key]
            omitted.append(key)
    if len(encode(msg)) > limit:
        msg["inputs"] = table(msg["inputs"])
        if msg.get("opinions"):
            roles = ["A-19"] if "риск" in q else ["A-17", "A-22"]
            msg["opinions"] = {k: v for k, v in msg["opinions"].items() if k in roles}
            omitted.append("other opinions")
    for key in topics:
        if len(encode(msg)) > limit and key not in required and key in msg["financial_inputs"]:
            del msg["financial_inputs"][key]
            omitted.append(key)
    if len(encode(msg)) > limit:
        if not any(t in q for t in ("сравн", "сценари", "вариант")):
            msg["saved_calculations"] = [
                r for r in turn["saved_calculations"] if r["name"] == turn["scenario"]
            ]
            omitted.append("other scenarios")
    if len(encode(msg)) > limit and not any(
        t in q for t in ("цен", "продаж", "тариф", "выруч", "спрос")
    ):
        msg.pop("inputs", None)
        omitted.append("commercial terms")
    return msg
