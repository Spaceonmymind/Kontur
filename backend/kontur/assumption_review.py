"""Non-financial evidence and consistency notes. No authority to change model inputs."""

from decimal import Decimal
import re
from urllib.parse import urlsplit
from typing import Annotated
from pydantic import Field, StrictInt, ValidationError
from .auth import StrictModel
from .agent_inputs import Text, Key, CASES
from .finance_adapter import encode
from .analysis_brief import compact, ledger


Narrative = Annotated[str, Field(strict=True,min_length=1,max_length=6000,pattern=r"\S")]


class Finding(StrictModel):
    parameter: Narrative
    issue: Narrative
    basis: Narrative
    severity: Narrative
    effect: Narrative
    question: Narrative


GUIDANCE = {
    "A-05": "Изучи конкретный продукт. В study опиши аудиторию, географию, сегменты, потребность, конкурентов (прямые и косвенные), альтернативы, тарифы с единицами, продажи и пределы масштаба. Нет релевантных источников — не называй компании и цены. Не приписывай поиск без evidence. Поставщики и зарплаты не тарифы конкурентов. Отметь пробелы.",
    "A-03": "Обоснуй предложения через целевую аудиторию, альтернативы и каналы продаж из исследования. Не переноси чужую единицу тарификации.",
    "A-07": "Сопоставь технику с наймом и облачной альтернативой. Объясни запас мощностей и отсутствие двойного учёта аренды.",
    "A-08": "В staffing по каждой должности объясни функции, месяц, численность, оклад и загрузку. Сравни постепенный найм, подряд, облако и готовые компоненты для MVP.",
    "A-09": "Объясни каналы привлечения, стоимость, доступный бюджет, границы ответственности подрядчиков и прямых затрат.",
    "A-10": "В demand обоснуй каждый сценарий через сегмент, достижимую аудиторию, каналы, цикл, конверсию, удержание, отток, бюджет и мощность. Для внедрений дай capacity: источник, должность, часы на единицу и доступные часы сотрудника в месяц. Не подгоняй спрос под прибыль.",
    "A-12": "Не утверждай наличие капитала без документа. Отдели заданные взносы от возможных источников. Нет заданных источников — моделируй без взносов и долга. Не запрашивай подтверждение отсутствующих договоров.",
}
MARKET = (
    "audience",
    "geography",
    "segments",
    "needs",
    "direct",
    "indirect",
    "alternatives",
    "tariffs",
    "sales",
    "scale",
)


class Claim(StrictModel):
    field: Text
    basis: Narrative
    evidence: Text | None = None
    quote: Text | None = None
    unit: Text | None = None
    geography: Text | None = None


class Capacity(StrictModel):
    offer: Key
    position: Key
    hours: Annotated[StrictInt, Field(gt=0, le=100000)]
    available: Annotated[StrictInt, Field(gt=0, le=744)]


def extras(role):
    return {"A-05": "study", "A-08": "staffing", "A-10": "demand"}.get(role)


def prepare(req, role, inputs):
    ctx = req["context"]
    req["schema"]=compact(req["schema"])
    # Preserve the ID for claims without repeating the description or its locator.
    if ctx.get("description_source"):
        ctx["description_id"]="description"
    for key in ("description_source","product"):
        if key=="description_source" or ctx.get(key)==ctx.get("description"):
            ctx.pop(key,None)
    if not ctx.get("clarification"):
        ctx.pop("clarification",None)
    if not ctx.get("declared") or ctx["declared"]==ctx.get("inputs",{}).get("A-03",{}).get("offers"):
        ctx.pop("declared",None)
    market = inputs.get("A-05") or {}
    business = (inputs.get("A-03") or {}).get("answer") or {}
    if role != "A-05":
        facts = market.get("research", {}).get("study", {})
        base = market.get("answer") or {}
        ctx["market_notes"] = dict(facts) or {
            k: base[k] for k in ("competitors", "limitations") if k in base
        }
        ctx["audience"] = business.get("audience")
        ctx["inputs"].pop("A-05", None)
    if role == "A-10":
        team = (inputs.get("A-08") or {}).get("answer") or {}
        costs = (inputs.get("A-09") or {}).get("answer") or {}
        ctx["staff"] = {k: x["people"] for k, x in team.get("positions", {}).items()}
        ctx["marketing_month"] = costs.get("marketing_month")
        ctx["fixed_infrastructure_month"]=costs.get("infrastructure_month")
        ctx["support_month"]=costs.get("support_month")
    req["system"] += " " + GUIDANCE.get(role, "")
    prop = req["schema"]["properties"]
    if role=="A-09":
        prop["expense_lines"]={"type":"array","description":"Детализируй индивидуальные расходы: category (уникальное название), bucket (ключ статьи с периодом), rub (целая сумма в рублях за период). По каждой детализированной статье сумма строк равна её значению."}
    if role in {"A-05","A-03"}:
        req["system"]=("В offers только клиентские продажи. Вознаграждения и комиссии — расходы соответствующей продажи, не отдельные offers. Укажи способ оплаты и каналы продаж. Не заменяй неподдерживаемые сделки." if role=="A-03" else GUIDANCE[role]+" Сравни поставщиков и конкурентов отдельно. Отметь отсутствие источников.")
    if role not in ("A-05", "A-03"):
        prop["bases"] = {
            "type": "array",
            "items": {
                "type": "object",
                "description": "field или fields[] (пути от корня ответа с общим основанием), basis. Для цитаты evidence (id), quote, geography, unit",
            },
        }
        req["system"] += (
            " bases в корне. Одно общее основание на связанные поля, цитаты дословно."
        )
    if role in ("A-08","A-10"):
        req["system"] += " Вместо точек при точной сезонности допустим объект {start,cycle,until:60} с повтором месячных значений с месяца start."
        obj,field=("Position","people") if role=="A-08" else ("Offer","volumes")
        slot=req["schema"]["$defs"][obj]["properties"][field]
        if role=="A-08":
            slot["description"]="Точки изменения или повторяемый цикл с месяца 1"
    if role == "A-10":
        # Request change points, never a repeated monthly matrix. Keep named records readable.
        schema=req["schema"]
        schema["$defs"]["Offer"]["properties"]["volumes"]["additionalProperties"]={
            "type":"array","minItems":3,"maxItems":3,"items":{"type":"integer","minimum":0,"maximum":100000000}}
        schema["$defs"].pop("Demand",None)
        req["system"] += (" В volumes только месяцы изменения с ключом номера месяца и тройкой [пессимистичный, базовый, оптимистичный]. "
                         "До следующего изменения объём сохраняется. price_changes только при смене цены новых продаж после start (месяц → рубли за единицу). Сначала все offers. "
                         "Для месячной подписки (SUBSCRIPTION, interval=recognition=1) передай явно заданный отток в "
                         "offers.<ключ>.monthly_churn по сценариям pessimistic, base, optimistic как доли 0..1, 1%=0.01. "
                         "Сохрани явный ноль, при отсутствии пропусти. volumes — активная база после выбытия. "
                         "Обоснуй драйвер один раз без повторов по месяцам.")
        prop["capacity"] = {
            "type": "array",
            "items": {"type": "object", "description": "offer, position, hours, available"},
        }
    key = extras(role)
    if key:
        fields = {"study": MARKET, "demand": CASES, "staffing": ()}[key]
        prop[key] = {
            "type": "object",
            "description": ", ".join(fields) or "ключи должностей → объяснения",
        }
    if role in ("A-08","A-10"):
        value=slot.get("additionalProperties") or next(iter(slot.get("patternProperties",{}).values()),{"type":"integer"})
        req["schema"]["$defs"][obj]["properties"][field]={"oneOf":[slot,{
            "type":"object","properties":{"start":{"type":"integer"},"cycle":{"type":"array","items":value},"until":{"const":60}},
            "required":["start","cycle","until"],"additionalProperties":False}]}
    items = list(ledger(ctx.pop("evidence",[])))
    ctx["evidence"] = []
    for key in ("inputs","market_notes","audience"):
        if not ctx.get(key):
            ctx.pop(key,None)

    def size():
        return len(
            encode(
                dict(
                    role=role,
                    instruction=req["system"],
                    **{k: req[k] for k in ("context", "schema")},
                )
            )
        )

    relevant = {
        "A-07":("scale","needs","tariffs","limitations"),
        "A-08":("scale","geography","segments","needs","sales","limitations"),
        "A-09":("sales","geography","scale","tariffs","limitations"),
        "A-10":("tariffs","sales","segments","scale","needs","limitations","competitors","alternatives","geography"),
        "A-12":("scale","sales","limitations"),
    }
    notes=ctx.pop("market_notes",{})
    if notes:
        ctx["market_notes"]={}
        for key in relevant.get(role,notes):
            if key not in notes or notes[key]==ctx.get("audience"):
                continue
            ctx["market_notes"][key]=notes[key]
            if size()>7700:
                del ctx["market_notes"][key]
                ctx["market_notes_incomplete"]=True
    # Prefer actual price passages to titles; keep project statements first.
    items = sorted(
        items,
        key=lambda i: (
            i["kind"] != "project",
            not bool(re.search(r"\d\s*(?:₽|руб|RUB)", i["text"])),
        ),
    )
    for item in items:
        if item.get("text")==ctx.get("description") and item.get("kind")=="project":
            continue
        ctx["evidence"].append(item)
        if size() > 7960:
            ctx["evidence"].pop()
            ctx["evidence_incomplete"] = True
    return req


def subscription_rates(value, demand, extra):
    """Older receipts used a scenario-level rate, only unambiguous for one monthly tariff."""
    offers = value.get("offers")
    if not isinstance(offers, dict):
        return
    eligible = {key: o for key, o in offers.items() if isinstance(o, dict)
                and o.get("kind") == "SUBSCRIPTION" and o.get("interval") == o.get("recognition") == 1}
    rates = {k: v["monthly_churn"] for k, v in demand.items()
             if k in CASES and isinstance(v, dict) and v.get("monthly_churn") is not None}
    if not rates:
        return
    extra["monthly_churn"] = rates
    if len(eligible) != 1:
        extra["unmapped_churn"] = True
        extra["incomplete"] = True
        return
    key, offer = next(iter(eligible.items()))
    by_case = offer.setdefault("monthly_churn", {})
    for case, rate in rates.items():
        if not isinstance(by_case, dict) or (case in by_case and by_case[case] != rate):
            from .author_recovery import Correction
            raise Correction(f"offers.{key}.monthly_churn.{case}: противоречивые ставки")
        by_case[case] = rate
    extra["churn_source"] = key


def extract(role, value):
    extra = {}
    key = extras(role)
    if key:
        obj = value.pop(key, {})
        allowed = {"study": MARKET, "demand": CASES, "staffing": (value.get("positions") or {})}[
            key
        ]
        if isinstance(obj, dict) and isinstance(allowed, (dict, tuple, list)):
            if key=="demand":
                subscription_rates(value, obj, extra)
                # Retain narrative demand independently from the typed per-offer rates.
                obj={k:("; ".join(x for x in v.values() if isinstance(x,str)) if isinstance(v,dict) else v)
                     for k,v in obj.items()}
            extra[key] = {
                k: v
                for k, v in obj.items()
                if k in allowed and isinstance(v, str) and 0 < len(v.strip()) <= (6000 if key=="demand" else 500)
            }
    for name, model in [("bases", Claim), ("capacity", Capacity)]:
        if role in ("A-03", "A-05") or (name == "capacity" and role != "A-10"):
            continue
        seq = value.pop(name, [])
        extra[name] = []
        if not isinstance(seq, list) or len(seq)>128:
            extra["incomplete"]=True
        if isinstance(seq, list):
            for idx, item in enumerate(seq[:128]):
                try:
                    if name=="bases" and isinstance(item,dict) and "fields" in item:
                        paths=item["fields"]
                        if (not isinstance(paths,list) or not 1<=len(paths)<=64 or "field" in item
                            or any(not isinstance(x,str) or not x.strip() or len(x)>500 for x in paths)):
                            extra["incomplete"]=True
                            continue
                        entry=Claim.model_validate({**{k:v for k,v in item.items() if k!="fields"},"field":paths[0]}).model_dump()
                        entry["fields"]=list(dict.fromkeys(paths))
                        extra[name].append(entry)
                    else:
                        extra[name].append(model.model_validate(item).model_dump())
                except ValidationError as exc:
                    extra["incomplete"] = True
                    extra.setdefault("invalid_annotations", []).append({
                        "section": name, "index": idx, "errors": [
                            {"path": list(e["loc"]), "error": e["type"]}
                            for e in exc.errors(include_input=False)[:5]
                        ],
                    })
    # Link accepted legacy citations after validation, without mutating receipt fields.
    source = extra.get("churn_source")
    if source:
        for claim in extra["bases"]:
            fields = claim.get("fields", [claim["field"]])
            for case in extra["monthly_churn"]:
                if f"demand.{case}.monthly_churn" in fields:
                    path = f"offers.{source}.monthly_churn.{case}"
                    if path not in fields:
                        claim["fields"] = fields = [*fields, path]
    return extra


def unit_for(path, p):
    key = path.split(".")[-1]
    if path.startswith("A-10.offers."):
        offer = p["A-10"]["offers"][path.split(".")[2]]
        if ".shares." in path:
            return "доля тарифа"
        if key in ("price", "direct") or ".price_changes." in path:
            return "RUB/" + offer["unit"]
        if ".monthly_churn." in path:
            return "доля/мес."
        if ".volumes." in path:
            return offer["unit"]
    if ".people." in path:
        return "чел."
    if ".salaries." in path:
        return "RUB/чел./мес."
    if key in ("it_tariff","capitalize"):
        return "признак"
    if key in ("previous_income","residual") or path.startswith(("A-12.investment.","A-12.draw.","A-12.repayment.","A-12.distribution.")):
        return "RUB"
    if key in ("discount", "interest","investor_discount","injury_rate"):
        return "доля"
    if key == "included":
        return "единиц в пакете"
    if key == "net_rub_month":
        return "RUB/чел./мес."
    if key == "rub_per_unit":
        return "RUB/шт."
    if key == "equity_rub":
        return "RUB"
    if path.startswith("A-09."):
        return "RUB/" + {"month": "мес.", "year": "год", "quarter": "квартал"}.get(
            key.split("_")[-1], "период"
        )
    return "шт." if key == "quantity" else "мес."


def match(item, claim, number, unit):
    # Literal single amount with adjacent unit only. No ranges or currency conversions.
    quote = claim.get("quote") or ""
    if (
        not item
        or not quote
        or quote not in item["text"]
        or claim.get("unit") != unit
        or not unit.startswith("RUB/")
    ):
        return False
    line = next((x for x in item["text"].splitlines() if quote in x), "")
    if len(re.findall(r"\d+(?:[.,]\d+)?", line)) != 1 or re.search(
        r"от\s+|до\s+|~|≈|не более|не менее|скид|диапазон|примерно|[–—−-]", line, re.I
    ):
        return False
    amount = re.search(
        r"(?<![\d.,-])(\d{1,12})\s*(?:₽|руб\.?|RUB)\s*/\s*" + re.escape(unit[4:]) + r"(?![\w/])",
        line,
    )
    return bool(amount and Decimal(amount[1]) == Decimal(str(number)))


def citations(fields):
    groups = {}
    for path, rec in fields.items():
        if rec.get("quote"):
            key = (rec.get("url") or rec["title"], rec["quote"], rec.get("published"), rec.get("retrieved"))
            groups.setdefault(key, []).append(path)
    return [
        f"{', '.join(paths)}: {quote} ({source}, публикация {date or 'не указана'}, получено {stamp or 'без даты'})"
        for (source, quote, date, stamp), paths in groups.items()
    ]


def stated_churn(description, quote, fraction):
    """Verify an existing typed value against an exact owner quote. Never infer a rate."""
    if not quote or not re.search(r"(?:^|[.!?;\n])\s*" + re.escape(quote) + r"(?=$|[.!?;\s])", description):
        return False
    line = re.fullmatch(
        r"(?:ежемесячный|месячный)\s+отток(?:\s+клиентов)?\s*(?:—|–|:|=|-)?\s*"
        r"(\d{1,3}(?:[.,]\d{1,4})?)\s*%[.]?", quote.strip(), re.I,
    )
    return bool(line and Decimal(line[1].replace(",", ".")) == Decimal(str(fraction)) * 100)


def inspect(proposals, pins, slots, *, description=""):
    def result(k):
        return (slots.get(k) or {}).get("result") or {}

    def notes(k):
        return result(k).get("research") or {}

    evidence = {x["id"]: x for x in result("sources").get("items", [])}
    fields = {}
    issues = []
    findings = {}
    for i in range(13, 18):
        k = f"A-{i}"
        entry = result(k)
        if entry.get("finding"):
            findings[k] = entry["finding"]
        elif entry.get("review_incomplete"):
            issues.append(
                "Не все замечания проверки содержат обоснование, последствия и конкретный вопрос."
            )
    if not any(x["kind"] == "research" for x in evidence.values()):
        issues.append(
            "Рыночных фрагментов в снимке нет. Тарифы и объёмы требуют независимой проверки."
        )
    if any(notes(k).get("incomplete") for k in proposals):
        issues.append(
            "Уточните основания оценок, для которых отсутствует пояснение."
        )

    # A manual revision reuses the saved A-10 receipt, including its legacy demand paths.
    monthly = [
        key for key, offer in proposals.get("A-10", {}).get("offers", {}).items()
        if offer.get("kind") == "SUBSCRIPTION" and offer.get("interval") == offer.get("recognition") == 1
    ]

    def visit(path, value, claims):
        if isinstance(value, (dict, list)):
            for k, v in value.items() if isinstance(value, dict) else enumerate(value):
                visit(path + "." + str(k), v, claims)
            return
        if type(value) not in (int, float) and not path.endswith((".first", ".regime")):
            return
        role, field = path.split(".", 1)
        claim = claims.get(field, {})
        if role == "A-10" and len(monthly) == 1 and field.startswith(f"offers.{monthly[0]}.monthly_churn."):
            claim = claim or claims.get(f"demand.{field.split('.')[-1]}.monthly_churn", {})
        user = path in pins
        unit = (
            "дата"
            if field == "first"
            else "режим"
            if field == "regime"
            else unit_for(path, proposals)
        )
        rec = dict(
            value=value,
            unit=unit,
            origin="Ввод пользователя" if user else "Гипотеза AI",
            uncertainty="не оценена" if user else "высокая",
            basis="Закреплено пользователем"
            if user
            else claim.get("basis") or proposals[role]["rationale"],
            specific=user or bool(claim),
        )
        if path == "A-06.first" and not user:
            rec.update(
                origin="Расчётный календарь",
                basis="Начало горизонта из снимка модели",
                specific=True,
            )
        fields[path] = rec
        if ".monthly_churn." in path and claim.get("evidence") == "description":
            if stated_churn(description, claim.get("quote"), value):
                rec.update(origin=rec["origin"] if user else "Описание продукта",
                           title="Описание продукта", quote=claim["quote"],
                           conversion="Проценты в долю за месяц", specific=True)
            elif not user:
                issues.append("Сверьте месячный отток с описанием продукта.")
            return
        if user or not claim.get("evidence"):
            return
        item = evidence.get(claim["evidence"])
        if claim["evidence"] not in notes(role).get("sent", []) or not match(
            item, claim, value, unit
        ):
            issues.append(f"{unit}: фрагмент не подтверждает величину или единицу. Сверить тариф.")
            return
        kind = item["kind"]
        if kind not in ("research", "project", "document"):
            return
        url = item["source"] if kind == "research" else ""
        if url and not url.startswith(("https://", "http://")):
            return
        if kind == "research" and not item.get("retrieved_at"):
            return
        rec.update(
            origin={
                "project": "Сведения пользователя",
                "document": "Документ",
                "research": "Публикация",
            }[kind]
            + " · требуется проверка",
            url=url,
            title=item.get("title") or urlsplit(url).hostname or item["source"],
            quote=claim["quote"],
            retrieved=item.get("retrieved_at"),
            published=item.get("publication_date"),
            geography=claim.get("geography"),
            currency="RUB",
            original=value,
            conversion="Без пересчёта",
        )

    for role, answer in proposals.items():
        visit(role, answer, {key.removeprefix(role + "."):x for x in notes(role).get("bases", []) for key in x.get("fields",[x["field"]])})
    for line in notes("A-09").get("expense_lines",[]):
        path="A-09."+line["bucket"]
        if path in fields and path not in pins:
            fields[path].setdefault("breakdown",[]).append(dict(label=line["category"],rub=line["rub"]))
    if notes("A-10").get("unmapped_churn"):
        issues.append("Не удалось однозначно определить подписку. Укажите отток по каждому тарифу и сценарию.")
    demand = notes("A-10").get("demand", {})
    staff = notes("A-08").get("staffing", {})

    def answer(k):
        return proposals.get(k) or {}

    positions = answer("A-08").get("positions", {})
    offers = answer("A-10").get("offers", {})
    if offers and any(k not in demand for k in CASES):
        issues.append(
            "Спрос: нет обоснования каждого сценария. Сверить привлечение и удержание с бюджетом."
        )
    if any(k not in staff for k in positions):
        issues.append("Команда: не по всем должностям объяснены найм и загрузка.")
    if answer("A-12") and "A-12.equity_rub" not in pins:
        issues.append(
            "Собственные средства влияют на кассовый дефицит. Уточните сумму и дату взноса."
        )

    def at(schedule, i):
        return next(
            (
                v
                for k, v in sorted(schedule.items(), key=lambda x: int(x[0]), reverse=True)
                if int(k) <= i
            ),
            None,
        )

    links = notes("A-10").get("capacity", [])
    for key, o in offers.items():
        if o["kind"] == "IMPLEMENTATION" and not any(
            link["offer"] == key and link["position"] in positions for link in links
        ):
            issues.append(
                o["name"] + ": нет привязки трудоёмкости к команде. Сверить доступные часы."
            )
    for key, pos in positions.items():
        group = {
            link["offer"]: link
            for link in links
            if link["position"] == key
            and link["offer"] in offers
            and offers[link["offer"]]["kind"] in ("IMPLEMENTATION", "SERVICE")
        }
        if not group:
            continue
        for case, label in zip(CASES, ("пессимистичный", "базовый", "оптимистичный"), strict=True):
            worst = None
            for i in range(1, 61):
                required = sum(
                    q[case] * link["hours"]
                    for k, link in group.items()
                    if (q := at(offers[k]["volumes"], i)) is not None
                )
                count = at(pos["people"], i)
                if count is None:
                    continue
                available = count * min(link["available"] for link in group.values())
                if required > available and (not worst or required - available > worst[0]):
                    worst = (required - available, i, required, available)
            if worst:
                gap, i, need, have = worst
                issues.append(
                    f"{pos['title']}, {label}, месяц {i}: требуется {need} ч, доступно {have} ч. Дефицит {gap} ч. Риск срыва внедрений, уточните загрузку."
                )
    for key, o in offers.items():
        growth = any(len({v[case] for v in o["volumes"].values()}) > 1 for case in CASES)
        if growth and not demand:
            issues.append(
                o["name"] + ": динамика объёма без объяснения каналов, конверсии и удержания."
            )
        if o["price_unit"] != o["cost_unit"] or o["price_unit"] != "RUB/" + o["unit"]:
            issues.append(o["name"] + ": цена и прямые затраты несопоставимы по единице.")
        from .agent_inputs import below_cost
        if below_cost(o["price"], o.get("price_changes", {}), o["direct"], o.get("shares", {})):
            issues.append(
                o["name"]
                + ": прямые затраты превышают цену. Проверить состав затрат и покрытие убытка."
            )
        if o["kind"] == "IMPLEMENTATION" and any(link["offer"] == key for link in links) and o["direct"]:
            issues.append(
                o["name"]
                + ": проверить, не включена ли работа штатной команды повторно в прямые затраты."
            )
    quantities = sum(x["quantity"] for x in answer("A-07").get("assets", {}).values())
    if quantities and positions:
        first = sum(at(x["people"], 1) or 0 for x in positions.values())
        if quantities > first:
            issues.append(
                f"На старте {quantities} ед. активов и {first} сотрудников. Сверить назначение и срок закупки, количество активов не равно числу рабочих мест."
            )
    # Only flag conflicting observations; never select a particular price.
    for path, rec in fields.items():
        if not rec.get("quote") or not (path.endswith(".price") or ".price_changes." in path):
            continue
        for item in evidence.values():
            if item["kind"] != "research":
                continue
            for line in item["text"].splitlines():
                n = re.search(r"\b(\d{1,12})\s*(?:₽|руб|RUB)", line)
                if (
                    n
                    and int(n[1]) != rec["value"]
                    and match(item, dict(quote=line, unit=rec["unit"]), int(n[1]), rec["unit"])
                ):
                    issues.append(
                        offers[path.split(".")[2]]["name"]
                        + f": в материалах разные цены ({rec['value']} и {n[1]} {rec['unit']}). Проверить продукт, географию и период."
                    )
                    break
    return dict(
        fields=fields,
        findings=findings,
        issues=sorted(set(issues), key=lambda x: ("Дефицит" not in x, x)),
        demand=demand,
        staffing=staff,
        study=notes("A-05").get("study", {}),
    )
