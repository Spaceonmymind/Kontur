"""One-at-a-time attribution for inverted saved prototype results."""

from functools import lru_cache
from types import SimpleNamespace
from .finance_adapter import calculate, snapshot, PROTOTYPE


@lru_cache(maxsize=64)
def _npv(path, items):
    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    frozen = snapshot(settings, "local", "sensitivity", None, PROTOTYPE, 1, 1, dict(items))
    return calculate(settings, frozen)["metrics"]["NPV"]["value"]


def explain(path, rows):
    if len(rows) != 3 or any(r["stale"] or not r["metrics"] for r in rows):
        return
    for left, right in zip(rows, rows[1:]):
        low, high = (r["metrics"]["NPV"]["value"] for r in (left, right))
        if low is None or high is None or low <= high:
            continue
        effects = {}
        # Revert one changed input at a time in the higher-NPV member.
        for key, value in right["inputs"].items():
            if left["inputs"].get(key) == value:
                continue
            if len(effects) >= 12:
                break
            try:
                without = _npv(path, tuple(sorted({**left["inputs"], key: value}.items())))
            except ValueError:
                without = None
            effects[key] = None if without is None else low - without
        left["sensitivity"] = effects


def assess(row, index):
    """Read only the saved job. Economic warnings never change an engine status."""
    from .license_sales import actual

    trace = row.pop("points") or []
    provenance = row.pop("origin") or {}
    sales = provenance.get("sales") or {}
    inputs = row.get("inputs") or {}
    metrics = row.get("metrics") or {}
    if row["state"] not in ("SUCCEEDED", "PARTIAL") or not metrics or not trace:
        row["metrics"] = None
        return
    facts = {item["address"]: item["value"] for item in trace}

    def periods(n, sheet="ОФР + ОДДС", start=3):
        def column(i):
            return (chr(i // 26 + 64) if i >= 26 else "") + chr(i % 26 + 65)
        return [facts.get(f"{sheet}!{column(i)}{n}") for i in range(start, start + 60)]

    cash, revenue = periods(46), periods(9)
    signs = [v > 0 for v in cash if v]
    switches = sum(a != b for a, b in zip(signs, signs[1:]))
    warnings = []
    commercial = None
    volume = inputs.get("P-4-D36")
    price = facts.get("Расходы и Выручка!D40")
    if len(sales.get("cases", [])) == 3 and volume is not None:
        offer = sales["cases"][index]
        row["license"] = actual(inputs, trace)
        row["offer"] = offer
        for left, right in zip(sales["cases"], sales["cases"][1:]):
            if (left["buyers"] * left["devices"] >= right["buyers"] * right["devices"]
                    or left["trend"] > right["trend"] or left["launch"] < right["launch"]):
                warnings.append("Спрос, темп роста и сроки запуска расходятся с порядком сценариев.")
                break
        if inputs.get("P-4-E36") or inputs.get("P-4-F36") or sales.get("model") != "device_license_once":
            warnings.append("Проверьте соответствие единицы продажи разовой лицензии на устройство.")
        if volume != offer["buyers"] * offer["devices"]:
            warnings.append("Объём не совпадает с количеством закупленных лицензий.")
        if abs(inputs["P-4-D22"] * offer["devices"] - offer["cac"]) > 0.005:
            warnings.append("Расход привлечения не совпадает с размером сделки.")
        if price is None or abs(price - offer["net_price"]) >= 0.005:
            warnings.append("Спрос оценён для другой цены. До проверки сделок NPV не обосновывает инвестиции.")
        cost = row["license"]["cost"]
        target = offer["net_price"]
        production, selling = periods(10), periods(11)
        units = periods(43, "Расходы и Выручка", 4)
        if cost is None or cost <= 0 or price is None or price <= 0:
            warnings.append("Не подтверждены цена или себестоимость единицы.")
        elif price < cost:
            warnings.append("Продажа ниже полной себестоимости. Маржа лицензии отрицательная.")
        if cost is not None and target < cost and (price is None or price >= cost):
            warnings.append("При ожидаемой цене маржа лицензии будет отрицательной.")
        if any(inputs.get(k) != offer[f] for k, f in (
            ("P-4-D23", "api"), ("P-4-D41", "trend"), ("P-1-H5", "launch")
        )) or offer["launch"] < offer["cycle_months"]:
            warnings.append("Расходы API, темп продаж или срок запуска расходятся с планом сделки.")
        if None in production + selling + revenue + units:
            warnings.append("Не хватает данных для сверки затрат, продаж и маржи.")
        else:
            turnover = sum(revenue)
            margin = (turnover + sum(production)) / turnover if turnover > 0 else None
            if margin is None or margin < 0:
                warnings.append("Отрицательная валовая маржа по ОФР." if margin is not None
                                else "При отсутствии выручки валовая маржа не определена.")
            if any(x > 0 for x in production + selling) or any(x < 0 for x in units):
                warnings.append("Проверьте знаки расходов и объёмов реализации.")
            commercial = dict(
                target=target, cost=cost, markup=inputs["P-4-D39"], units=sum(units),
                final_units=units[-1], gross_margin=margin,
                operating_cost=-sum(production)-sum(selling),
                unit_margin=(price-cost)/price if price and price > 0 and cost is not None else None,
                target_margin=(target-cost)/target if target > 0 and cost is not None else None,
                investment_approved=False,
            )
        # The sales schema describes an estimate, never evidence of orders at this price.
        warnings.append("Спрос по этой цене не подтверждён сделками. Инвестиционный вывод не утверждён.")
    else:
        source = (provenance.get("input_origins") or {}).get("P-4-D36", {})
        if volume == 70000 and source.get("source", "excel") in ("excel", "planning"):
            warnings.append("70 000 продаж из книги не подтверждены заказами.")
        if not volume or source.get("source", "excel") in ("excel", "planning", "scenario"):
            warnings.append("Нужны обоснование объёма и проверка единицы продажи.")
    if None in cash or None in revenue or metrics.get("NPV", {}).get("value") is None:
        warnings.append("Нет полного ряда денежных потоков, выручки или NPV.")
    row["assessment"] = dict(
        warnings=warnings, switches=switches, commercial=commercial,
        revenue=sum(revenue) if None not in revenue else None,
        early=sum(cash[:36]) if None not in cash[:36] else None,
        price=price, volume=volume, marketing=inputs.get("P-4-D22"),
    )
