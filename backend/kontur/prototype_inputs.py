"""Opt-in IFTP prototype input profile over pinned constants and dependencies."""

from math import isfinite

from .financial_agents import contract

CASE = "iftp_prototype_v1"
PROFILE = "prototype / IFTP baseline"
REGIMES = ["ОСН", "УСН доходы", "УСН доходы минус расходы"]


def fields(bundle):
    baseline = bundle["cases"]["baseline"]["parameters"]
    registry = contract()["PARAMETER_REGISTRY.json"]["parameters"]
    result = []
    for item in registry:
        sheet = item["excel"]["sheet"]
        cell = item["excel"]["address"]
        address = f"{sheet}!{cell}"
        label = item["display_name"]
        value = baseline.get(address)
        if (item["classification"] != "POTENTIAL_INPUT" or item["has_formula"]
                or not item["calculation_groups"] or address in bundle["records"]
                or type(value) not in (int, float, str)):
            continue
        choices = None
        minimum, maximum = 0, 10**12
        if sheet == "План проекта":
            group = "Общие параметры"
            label = label or "Дата начала проекта"
            unit = "месяц" if cell in {"H4", "H5"} else "дата Excel"
            minimum, maximum = (1, 60) if cell in {"H4", "H5"} else (36526, 73415)
        elif sheet == "Капитальные затраты":
            group = "Инвестиции и оборудование"
            unit = {"C": "шт.", "D": "₽/шт.", "E": "мес."}[cell[0]]
            label = f"{label or 'Позиция ' + cell[1:]} · " + {"C": "количество", "D": "стоимость", "E": "срок службы"}[cell[0]]
            if cell.startswith("E"):
                minimum, maximum = 1, 600
        elif sheet == "ФОТ":
            group = "Персонал и зарплаты"
            unit = "чел." if cell.startswith("D") else "₽/мес."
            label = f"{label or 'Роль, строка ' + cell[1:]} · " + ("численность" if cell.startswith("D") else "оклад")
        elif sheet == "Расходы и Выручка":
            row = int(cell[1:])
            if row >= 36:
                group = "Продажи и выручка"
                unit = {36: "шт./мес.", 39: "доля", 40: "₽/шт.", 41: "доля"}[row]
                label = {36: f"Товар {'DEF'.index(cell[0])+1} · начальные продажи",
                         39: "Маржа товара 1", 40: f"Товар {'DEF'.index(cell[0])+1} · цена",
                         41: "Месячный тренд продаж"}[row]
                if row in {39, 41}:
                    minimum, maximum = -1, 10
            else:
                group = "Переменные расходы" if row >= 22 else "Постоянные расходы"
                unit = "₽/продажу" if row >= 22 else "₽"
                label = f"{OPERATING_LABELS.get(cell, 'Статья ' + cell[1:])} · {label}"
        else:
            group = "Финансирование и налоги"
            unit = "доля" if sheet == "ОФР + ОДДС" else "режим"
            if address == "Финансирование и Налоги!D27":
                choices = REGIMES
            elif address != "ОФР + ОДДС!D51":
                continue
            else:
                minimum, maximum = 0, 10
        integer = unit in {"шт.", "шт./мес.", "мес.", "месяц", "дата Excel"}
        result.append(dict(key=item["parameter_id"], address=address, group=group, label=label, unit=unit,
                           minimum=minimum, maximum=maximum, default=value, choices=choices, integer=integer))
    return result


OPERATING_LABELS = {
    'D9': 'Аренда серверной',
    'D10': 'Коммунальные услуги',
    'D11': 'Телекоммуникации',
    'D12': 'Лицензии',
    'D15': 'Страхование',
    'D16': 'Прочие расходы',
    'D17': 'Прочие расходы',
    'D18': 'Прочие расходы',
    'D19': 'Прочие расходы',
    'D22': 'Маркетинг',
    'D23': 'API',
    'D24': 'Платёжные комиссии',
    'D25': 'Прочие расходы',
    'D26': 'Прочие расходы',
    'D27': 'Прочие расходы',
    'D28': 'Прочие расходы',
}


def validate_draft(bundle, inputs):
    catalog = {item["key"]: item for item in fields(bundle)}
    baseline = {}
    for key, value in inputs.items():
        field = catalog.get(key)
        if not field:
            raise ValueError(f"Unknown input: {key}")
        if field["choices"]:
            valid = isinstance(value, str) and value in field["choices"]
        else:
            valid = (type(value) in (float, int) and field["minimum"] <= value <= field["maximum"]
                     and isfinite(value) and (not field["integer"] or int(value) == value))
        if not valid:
            raise ValueError(f"Invalid input: {key}")
        baseline[field["address"]] = value
    if ("План проекта!H5" in baseline and "План проекта!H4" in baseline
            and baseline["План проекта!H5"] > baseline["План проекта!H4"]):
        raise ValueError("Launch month exceeds horizon")
    return baseline


def apply(bundle, inputs):
    """Legacy reference replay only. Never use as a draft initializer."""
    baseline = bundle["cases"]["baseline"]["parameters"] | validate_draft(bundle, inputs)
    if baseline["План проекта!H5"] > baseline["План проекта!H4"]:
        raise ValueError("Launch month exceeds horizon")
    return baseline


# Explicit sensitivity assumptions over actual IFTP operands.
SCENARIO_FACTORS = {
    "P-4-E36": (0.8, 1.0, 1.2),     # Monthly sales
    # D22 also affects derived D40. Vary only in the labelled estimate sensitivity below.
    "P-4-E40": (0.98, 1.0, 1.02),   # Independent price of the second product
    "P-4-D9": (0.95, 1.0, 1.05),      # Server-room infrastructure expense
    "P-2-D7": (1.05, 1.0, 0.97),     # Server unit acquisition expense
}


SENSITIVITY_REASON = {
    "P-4-D36": "Стартовый спрос при замедлении или ускорении закупок.",
    "P-4-D39": "Давление скидок или более сильная переговорная позиция меняют наценку на 10 п.п.",
    "P-4-D41": "Повторяемость новых сделок меняет месячный тренд на 0,5 п.п.",
    "P-4-E36": "Объём продаж второй позиции изменяет поступления и расходы на каждую продажу.",
    "P-4-E40": "Проверка цены одной продажи второй позиции при изменении спроса.",
    "P-4-D22": "Расход привлечения на продажу влияет также на расчётную цену первого товара.",
    "P-4-D11": "Связь и передача данных масштабируются вместе с нагрузкой.",
    "P-4-D12": "Проверка годовой стоимости лицензий при изменении команды.",
    "P-4-D23": "Рост объёма запросов меняет затраты API на продажу.",
    "P-4-D9": "Масштаб обслуживания меняет потребность в серверной инфраструктуре.",
    "P-2-D7": "Границы закупочной цены сервера до получения коммерческого предложения.",
    "P-3-E20": "Затраты на найм технического руководителя при разных условиях подбора.",
    "P-1-H5": "При сохранённой команде интеграции могут сдвинуть начало продаж.",
}


def scenario_parameters(bundle, saved, origins, *, business_plan=False):
    catalog = {field["key"]: field for field in fields(bundle)}
    baseline = {key: saved.get(key, field["default"]) for key, field in catalog.items()}
    metadata = {key: origins.get(key, {"source": (
        "manual" if baseline[key] != field["default"] else "excel"
    )}) for key, field in catalog.items()}
    cases = []
    for index in range(3):
        values, sources = baseline.copy(), metadata.copy()
        factors_by_key = dict(SCENARIO_FACTORS)
        for key, factors in {"P-4-D22": (1.15, 1, 0.9), "P-4-D23": (1.1, 1, 0.95),
                             "P-3-E20": (1.1, 1, 0.95), "P-1-H5": (1.15, 1, 0.9)}.items():
            if metadata.get(key, {}).get("source") == "ai_estimate":
                factors_by_key[key] = factors
        if business_plan:
            factors_by_key.update({"P-1-H5": (1.15, 1, 0.9), "P-4-D36": (0.8, 1, 1.2),
                                   "P-4-D22": (1.15, 1, 0.9), "P-4-D23": (1.1, 1, 0.95)})
        if business_plan:
            for key in ("P-4-D11", "P-4-D12"):
                if metadata.get(key, {}).get("source") == "ai_estimate":
                    factors_by_key[key] = (1.1, 1, 0.95)
        # D40 transmits higher unit costs to customers. Stress demand and pricing
        # power separately, without treating variable costs as sales drivers.
        if baseline["P-4-D36"] > 0:
            factors_by_key.update({"P-4-D36":(.8,1,1.2),"P-4-D39":(1,1,1),
                                   "P-4-D41":(1,1,1),"P-1-H5":(1.15,1,.9)})
            factors_by_key.pop("P-4-D22",None)
            factors_by_key.pop("P-4-D23",None)
        for key, factors in factors_by_key.items():
            field = catalog.get(key)
            if field is None or metadata[key].get("locked") or (
                metadata[key]["source"] in {"manual", "confirmed_ai"} and
                (business_plan or key in {"P-4-D36","P-4-D39","P-4-D41","P-1-H5"}) and
                not (metadata[key].get("clarified") and key in {"P-4-D36","P-1-H5"})
            ):
                continue
            original = baseline[key]
            changed = min(field["maximum"], max(field["minimum"], original * factors[index]))
            if key in {"P-4-D39","P-4-D41"}:
                shift = .10 if key=="P-4-D39" else .005
                changed = max(field["minimum"],min(field["maximum"],original+(index-1)*shift))
            if field["integer"]:
                changed = round(changed)
            if key == "P-1-H5":
                changed = min(changed, baseline["P-1-H4"])
            if changed != original:
                values[key] = changed
                sources[key] = {"source": "scenario", **({"delta":changed-original} if key in {"P-4-D39","P-4-D41"} else {"factor": factors[index]}),
                                "base_source": metadata[key]["source"], "base_provenance": metadata[key],
                                "rationale": SENSITIVITY_REASON[key]}
        apply(bundle, values)
        cases.append((values, sources))
    if min(sum(left[key] != right[key] for key in baseline)
           for (left, _), (right, _) in zip(cases, cases[1:])) < 2:
        raise ValueError("Недостаточно незакреплённых отличающихся входов для трёх сценариев")
    return cases


def apply_agent_proposals(bundle, saved, origins, proposals):
    """Apply validated estimates only over workbook defaults or unconfirmed planning seeds."""
    from collections import Counter

    catalog = {field["key"]: field for field in fields(bundle)}
    counts = Counter(item["parameter_id"] for item in proposals)
    values, provenance = saved.copy(), origins.copy()
    for item in proposals:
        key = item["parameter_id"]
        field = catalog.get(key)
        if field and item.get("hypothesis"):
            if not any(checked_estimates([dict(key=key, value=item["value"], basis=item["rationale"])],
                                         estimate_catalog(bundle, role)) for role in ESTIMATE_KEYS):
                continue
            item = dict(item, review="MAPPED_UNCONFIRMED", value_type="numeric", currency=None,
                        sources=[{"kind": "prototype_hypothesis", "reference": field["default"],
                                  "label": field["label"], "unit": field["unit"]}])
        previous = origins.get(key, {})
        replace_seed = (item.get("hypothesis") and previous.get("source") == "planning"
                        and previous.get("confirmed") is False and previous.get("applicability") == "PROTOTYPE_ONLY"
                        and key in saved and item["value"] != saved[key])
        if (counts[key] != 1 or not field or previous.get("locked") or previous.get("confirmed") or
                (not replace_seed and (previous.get("source") not in (None, "excel")
                                       or (key in saved and saved[key] != field["default"]))) or
                item.get("review") != "MAPPED_UNCONFIRMED" or
                item["value_type"] != "numeric" or item["unit"] != field["unit"] or
                item["currency"] not in (None, "RUB") or not item["sources"]):
            continue
        try:
            value = float(item["value"])
            candidate = {**values, key: value}
            apply(bundle, candidate)
        except (ValueError, TypeError):
            continue
        values = candidate
        provenance[key] = {"source": "ai_estimate", "interval": item.get("interval"), "confidence": item.get("confidence"), "rationale": item["rationale"],
                           "sources": item["sources"], "confirmed": False,
                           "applicability": "PROTOTYPE_ONLY", "uncertainty": item.get("uncertainty", "HIGH"),
                           "unit": field["unit"], "label": field["label"]}
        if replace_seed:
            provenance[key]["replaced_planning"] = dict(value=saved[key], rationale=previous.get("rationale"))
    return values, provenance


# Prototype hypotheses only. Product prices and volumes require a separate evidenced
# proposal because a recurring subscription is not an IFTP unit sale.
ESTIMATE_KEYS = {
    "A-03": (*(f"P-3-{column}{row}" for row in range(28, 41, 2) for column in "DE"),
             "P-1-H5", "P-3-D18", "P-3-E18", "P-3-D20", "P-3-E20",
             "P-3-D22", "P-3-E22", "P-3-D24", "P-3-E24", "P-3-D26", "P-3-E26"),
    "A-10": ("P-2-C7", "P-2-D7", "P-4-D9", "P-4-D11", "P-4-D12", "P-4-D22", "P-4-D23"),
}


def estimate_catalog(workbook, role):
    return {f["key"]: [f["label"], f["unit"], f["default"]] for f in fields(workbook)
            if f["key"] in ESTIMATE_KEYS.get(role, ()) and f["default"] > 0}


def checked_estimates(raw, catalog):
    from collections import Counter

    result = []
    counts = Counter(item["key"] for item in raw)
    for item in raw:
        key, value = item["key"], item["value"]
        if key not in catalog or counts[key] != 1 or not item["basis"].strip():
            continue
        label, unit, reference = catalog[key]
        if (type(value) not in (int, float) or value == reference or not reference / 2 <= value <= reference * 2
                or (unit in {"чел.", "месяц", "шт."} and int(value) != value)):
            continue
        result.append(dict(parameter_id=key, value=value, unit=unit, label=label,
                           rationale=item["basis"], reference=reference, hypothesis=True))
    return result


def complete_plan(workbook, values, origins, description):
    """Unverified MVP planning assumptions. Never derive financial outputs here."""
    import re

    catalog = {field["key"]: field for field in fields(workbook)}
    plan = {}
    if re.search(r"подпис|saas|облач|веб|платформ", description, re.I):
        plan.update({
            "P-3-D22": (1, "MVP с единым веб-кабинетом — один дизайнер до проверки спроса"),
            "P-3-D30": (2, "Для веб-продукта — минимальная поддержка мобильных клиентов в пределах профиля"),
            "P-2-C7": (5, "Пилотный контур на собственных серверах — два узла приложения, два данных и резерв. Не цена облака"),
        })
    if re.search(r"персонал|кадров|рекрут|\bhr\b", description, re.I):
        plan["P-3-D38"] = (2, "Кадровые данные — раздельная работа над доступом и безопасностью интеграций")
    if re.search(r"документ|договор|контракт|эдо", description, re.I):
        plan["P-3-D24"] = (3, "Документы — отдельные аналитики для маршрутов согласования, версий и интеграций")
    if re.search(r"воронк|отдел.{0,3} продаж|\bcrm\b|лидоген", description, re.I):
        plan["P-3-D28"] = (4, "Автоматизация продаж — ядро, импорт, интеграции и обработка событий воронки")
    if re.search(r"\b(ai|ии)\b|машинн|нейросет", description, re.I):
        plan["P-3-D26"] = (3, "Для AI — подготовка выборок, конвейер данных и мониторинг качества")
    for key, (value, reason) in plan.items():
        field = catalog.get(key)
        meta = origins.get(key, {})
        if (not field or meta.get("locked") or meta.get("source") not in (None, "excel")
                or values.get(key, field["default"]) != field["default"] or value == field["default"]):
            continue
        if not any(checked_estimates([dict(key=key, value=value, basis=reason)], estimate_catalog(workbook, role))
                   for role in ESTIMATE_KEYS):
            continue
        candidate = {**values, key: value}
        try:
            apply(workbook, candidate)
        except ValueError:
            continue
        values = candidate
        origins[key] = dict(source="planning", rationale=reason, confirmed=False,
                            uncertainty="HIGH", applicability="PROTOTYPE_ONLY")
    for key, meta in list(origins.items()):
        if key in catalog:
            ref = catalog[key]["default"]
            current = values.get(key, ref)
            significant = (key in {*ESTIMATE_KEYS["A-03"], *ESTIMATE_KEYS["A-10"], "P-4-D36"}
                           and current != ref and abs(current - ref) >= abs(ref) * .05)
            origins[key] = dict(meta, reference=ref, significant=significant)
    return values, origins
