"""One-off device licenses. Map hypotheses only to editable prototype inputs."""

import re

from jsonschema import Draft202012Validator

LIMITS = {
    "buyers": ("integer", 1, 100000),
    "devices": ("integer", 1, 100000),
    "cycle_months": ("integer", 1, 60),
    "launch": ("integer", 1, 60),
    "net_price": ("number", 0.01, 100000000),
    "cac": ("number", 0.01, 1000000000),
    "trend": ("number", -0.5, 0.25),
    "api": ("number", 0, 10000000),
}
CASE = dict(
    type="object",
    additionalProperties=False,
    required=list(LIMITS),
    properties={k: dict(type=t, minimum=lo, maximum=hi) for k, (t, lo, hi) in LIMITS.items()},
)
SCHEMA = dict(
    type="object",
    additionalProperties=False,
    required=["model", "basis", "cases"],
    properties=dict(
        model=dict(const="device_license_once"),
        basis=dict(type="string", minLength=15, maxLength=500),
        cases=dict(type="array", minItems=3, maxItems=3, items=CASE),
    ),
)
INSTRUCTION = (
    "Сначала определи монетизацию. Только для разовых лицензий на устройство верни первым sales "
    "{model:device_license_once,basis:обоснование 15–500 знаков,cases:[пессимистичный,базовый,оптимистичный]}. "
    "Каждый объект: buyers (новые организации/мес на старте), devices (лицензий на сделку), "
    "cycle_months (цикл сделки), launch (месяц продаж), net_price (₽ за лицензию после скидок), "
    "cac (₽/организацию без внедрения), trend (месячная доля изменения продаж), api (₽/лицензию). "
    "Целые объёмы и сроки. Различай срочные и бессрочные аналоги, скидки, пресейл, поддержку. "
    "Нет источника — явно гипотеза. Не используй подписочные drivers для разовой лицензии. "
    "В search_topics выбери релевантные запросы. "
)


def device_project(description):
    return bool(
        re.search(r"лиценз\w*.{0,80}(устройств|рабоч\w+ мест)", description, re.I | re.S)
        and not re.search(r"ежемесячн\w+ подписк|по подписке", description, re.I)
    )


def personalize(workbook, cases, sales, run):
    from .prototype_inputs import apply

    if not Draft202012Validator(SCHEMA).is_valid(sales) or not sales["basis"].strip():
        raise ValueError("Нет проверяемой гипотезы продаж лицензий")
    volumes = [s["buyers"] * s["devices"] for s in sales["cases"]]
    if len(cases) != 3 or not volumes[0] < volumes[1] < volumes[2]:
        raise ValueError("Не согласованы объёмы закупок")
    output = []
    for (values, origins), s in zip(cases, sales["cases"], strict=True):
        values, origins = values.copy(), origins.copy()
        if s["launch"] < s["cycle_months"] or values["P-4-E36"] or values["P-4-F36"]:
            raise ValueError("Проверьте цикл сделки и дополнительные товары")
        changes = {
            "P-4-D36": s["buyers"] * s["devices"],
            "P-4-D22": s["cac"] / s["devices"],
            "P-4-D41": s["trend"],
            "P-4-D23": s["api"],
            "P-1-H5": s["launch"],
        }
        for key, value in changes.items():
            origin = origins[key]
            if origin.get("locked") or origin["source"] in ("manual", "confirmed_ai"):
                if values[key] != value:
                    raise ValueError("Гипотеза расходится с закреплённым входом")
                continue
            values[key] = value
            origins[key] = dict(
                source="ai_estimate",
                confirmed=False,
                analysis_run=str(run),
                rationale=sales["basis"],
                sources=[],
                applicability="PROTOTYPE_ONLY",
                confidence="LOW",
                sales_model=sales["model"],
            )
        apply(workbook, values)
        output.append((values, origins))
    return output


def actual(inputs, trace):
    facts = {p["address"]: p["value"] for p in trace}
    return dict(
        cost=facts.get("Расходы и Выручка!D38"),
        price=facts.get("Расходы и Выручка!D40"),
        markup=inputs["P-4-D39"],
        volume=inputs["P-4-D36"],
        marketing=inputs["P-4-D22"],
        budget=inputs["P-4-D36"] * inputs["P-4-D22"],
    )


def price_hypotheses(settings, cases, sales):
    """For new device plans only, test the proposed net price via the editable markup."""
    from .finance_adapter import PROTOTYPE, calculate, snapshot

    def preview(values):
        snap = snapshot(settings, "preview", "preview", None, PROTOTYPE, 1, 1, values)
        return actual(values, calculate(settings, snap)["trace"])

    result = []
    for (inputs, origins), offer in zip(cases, sales["cases"], strict=True):
        key = "P-4-D39"
        meta = origins[key]
        source = meta.get("base_provenance") or meta
        if source.get("source") == "excel" and not (source.get("locked") or meta.get("locked")):
            cost = preview(inputs)["cost"]
            if cost and cost > 0:
                markup = offer["net_price"] / cost - 1
                if -1 <= markup <= 10:
                    candidate = {**inputs, key: markup}
                    price = preview(candidate)["price"]
                    if price is not None and abs(price - offer["net_price"]) < 0.005:
                        inputs = candidate
                        origins = {**origins, key: dict(
                            source="scenario", confirmed=False, base_provenance=source,
                            rationale="Наценка рассчитана по гипотезе цены лицензии и себестоимости модели.",
                            target_price=offer["net_price"], unit_cost=cost,
                        )}
        result.append((inputs, origins))
    return result
