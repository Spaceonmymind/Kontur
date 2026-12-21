"""Illustrative demand and product economics. Never computes investment metrics."""

import json
import math
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictFloat
from sqlalchemy import text

from .auth import StrictModel

CAT = json.loads(Path(__file__).with_name("markets.json").read_text())
PROFILES = {
    "ai_agents": (
        "ИИ и ИИ-агенты",
        "ИИ-агенты автоматизация стоимость платной задачи внедрение",
        "Сколько задач оплачивается и кто покрывает повторные вызовы?",
        "Стоимость обработки неоплаченных задач может превысить доход.",
    ),
    "data_api": (
        "Данные и API",
        "корпоративные данные API поставщики тарифы за запрос лицензирование пакеты",
        "Оплачивается подписка или полезные запросы? Какова доля совпадений?",
        "Проверьте права на данные и затраты на неуспешные запросы.",
    ),
    "blockchain": (
        "Блокчейн",
        "блокчейн оператор узла тариф узел в месяц комиссия транзакции аудит смарт-контрактов",
        "Кому принадлежит комиссия и сколько узлов оплачивают участники?",
        "Доход зависит от загрузки сети и обязательных аудитов.",
    ),
    "edtech": (
        "EdTech",
        "онлайн-школы цена курса возвраты продления стоимость обучения преподаватели",
        "Каковы возвраты, доля продлений и нагрузка на преподавателя?",
        "Продления ограничены предыдущей когортой. Нужна проверка вместимости групп.",
    ),
    "govtech_finance": (
        "GovTech для государственных финансов",
        "государственные финансы цифровые решения закупки цена контракта приёмка этапов сопровождение",
        "Какие инициативы профинансированы, каковы условия закупки и сроки оплаты этапов?",
        "Победа, приёмка и оплата различаются. Вероятностная оценка не гарантирует поступления.",
    ),
}
ANNUAL = {"blockchain": "CHAIN_SECURITY_AUDIT_YEAR", "edtech": "EDU_CONTENT_COST_YEAR"}
NAMES = ["Пессимистичный", "Базовый", "Оптимистичный"]


class Position(StrictModel):
    role: str = Field(min_length=1, max_length=60, pattern=r"^[^=+@\-\s][^\r\n]*$")
    count: int = Field(strict=True, ge=1, le=10000)
    salary: StrictFloat = Field(ge=0, le=1e9)
    start: int = Field(strict=True, ge=1, le=60)


class Choice(StrictModel):
    staff: list[Position] = Field(default_factory=list, max_length=30)
    key: Literal["ai_agents", "data_api", "blockchain", "edtech", "govtech_finance"]
    tariff: Literal["unknown", "subscription", "usage"] = "unknown"
    annual: int | None = Field(default=None, strict=True, gt=0, le=100000000)
    finance: dict[str, StrictFloat] = Field(default_factory=dict)
    overrides: dict[str, StrictFloat] = Field(default_factory=dict)


def forecast(field, value):
    out = [value]
    for _ in range(4):
        if field["rule"] != "fixed":
            value *= 1 + field["rate"]
            if field["rule"] == "capped":
                value = min(1, value)
        out.append(value)
    return out


def economy(key, x, n, previous, tariff):
    def v(name):
        return x[name]

    if key == "ai_agents":
        agents = n * v("AI_AGENTS_PER_CLIENT")
        tasks = agents * v("AI_TASKS_AGENT_MONTH") * 12
        paid = tasks * v("AI_PAID_TASK_SHARE")
        return {
            "Активные агенты": agents,
            "Задачи за год": tasks,
            "Платные задачи": paid,
            "Доход за задачи, ₽": paid * v("AI_PRICE_PAID_TASK"),
            "Обработка, ₽": tasks * v("AI_VAR_COST_ALL_TASK"),
            "Внедрения по приросту клиентов, ₽": max(0, n - previous) * v("AI_IMPLEMENTATION_FEE"),
        }
    if key == "data_api":
        calls = n * v("DATA_API_CALLS_CLIENT_MONTH") * 12
        useful = calls * v("DATA_USABLE_SHARE")
        out = {
            "Запросы": calls,
            "Полезные запросы": useful,
            "Обработка, ₽": calls * v("DATA_PROCESSING_COST_CALL"),
            "Хранение, ₽": n * 12 * v("DATA_STORAGE_COST_CLIENT_MONTH"),
        }
        for mode, label, amount in [
            ("usage", "за запросы", useful * v("DATA_PRICE_CALL")),
            ("subscription", "по подписке", n * 12 * v("DATA_SUBSCRIPTION_MONTH")),
        ]:
            if tariff in ("unknown", mode):
                out["Доход " + label + ", ₽"] = amount
                out["Закупка данных " + label + ", ₽"] = amount * v("DATA_SOURCE_COST_SHARE")
        return out
    if key == "blockchain":
        tx = n * v("CHAIN_TX_PARTICIPANT_MONTH") * 12
        nodes = n * v("CHAIN_NODES_PER_PARTICIPANT")
        return {
            "Транзакции": tx,
            "Доход от комиссий, ₽": tx * v("CHAIN_TX_FEE"),
            "Узлы, экв.": nodes,
            "Доход за узлы, ₽": nodes * 12 * v("CHAIN_NODE_FEE_MONTH"),
            "Инфраструктура, ₽": nodes * 12 * v("CHAIN_NODE_COST_MONTH"),
            "Аудит, ₽": v("CHAIN_SECURITY_AUDIT_YEAR"),
        }
    if key == "edtech":
        renew = min(n, previous * v("EDU_RENEWAL_RATE"))
        sold = n - renew
        gross = sold * v("EDU_COURSE_PRICE")
        return {
            "Новые курсы": sold,
            "Продажи курсов до возвратов, ₽": gross,
            "Возвраты, ₽": gross * v("EDU_REFUND_RATE"),
            "Продления": renew,
            "Доход от продлений, ₽": renew * v("EDU_RENEWAL_PRICE"),
            "Преподаватели, ₽": math.ceil(n / v("EDU_TEACHER_CAPACITY"))
            * 12
            * v("EDU_TEACHER_COST_MONTH"),
            "Контент, ₽": v("EDU_CONTENT_COST_YEAR"),
            "Платформа, ₽": n * 12 * v("EDU_PLATFORM_COST_LEARNER_MONTH"),
        }
    funded = n * v("GOV_FUNDING_PROB")
    wins = funded * v("GOV_WIN_PROB")
    amount = wins * v("GOV_CONTRACT_VALUE")
    accepted = wins * v("GOV_ACCEPTED_STAGES")
    recognized = amount * v("GOV_ACCEPTED_STAGES") / v("GOV_TOTAL_STAGES")
    return {
        "Потенциал контрактов, ₽": n * v("GOV_CONTRACT_VALUE"),
        "Оценка финансируемых инициатив, экв.": funded,
        "Ожидаемые победы, экв.": wins,
        "Ожидание контрактования, ₽": amount,
        "Оценка принятых этапов": accepted,
        "Оценка признания при равных этапах, ₽": recognized,
        "Стоимость принятых этапов, ₽": accepted * v("GOV_DELIVERY_COST_STAGE"),
        "Сопровождение, доход за год, ₽": recognized * v("GOV_SUPPORT_FEE_RATE"),
        "Сопровождение, расход за год, ₽": recognized * v("GOV_SUPPORT_COST_RATE"),
    }


def build(choice):
    key = choice.key
    from .sector_finance import valid

    if not valid(key, choice.finance):
        raise HTTPException(422, "Invalid sector assumptions")
    name, query, question, risk = PROFILES[key]
    source = CAT["markets"][key]
    fields = source["fields"]
    code = ANNUAL.get(key)
    if (
        (choice.annual and not code)
        or (key != "data_api" and choice.tariff != "unknown")
        or choice.overrides.keys() - fields.keys()
    ):
        raise HTTPException(422, "Incompatible market option")
    if choice.staff and "payroll" in choice.finance:
        raise HTTPException(422, "Duplicate payroll")
    series = {}
    if code in choice.overrides and choice.annual:
        raise HTTPException(422, "Choose either indexed forecast or flat confirmed cost")
    for k, f in fields.items():
        value = choice.overrides.get(k, f["base"])
        if k in {"GOV_TOTAL_STAGES", "GOV_ACCEPTED_STAGES"} and not float(value).is_integer():
            raise HTTPException(422, "Stages must be integers")
        if not 0 <= value <= 1e12 or (f["unit"].startswith("%") and value > 1):
            raise HTTPException(422, "Invalid assumption")
        series[k] = forecast(f, value)
    if choice.annual:
        series[code] = [choice.annual] * 5
    cases = []
    for lag in (-1, 0, 1):
        years = []
        previous = 0
        for year in range(5):
            # One forecast step earlier/later. Stress costs in the opposite direction.
            x = {}
            for k, values in series.items():
                nearby = values[max(0, year - 1) : year + 2]
                adverse = "COST" in k or k in ("EDU_REFUND_RATE", "CHAIN_SECURITY_AUDIT_YEAR")
                direction = -lag if adverse else lag
                x[k] = (min(nearby) if direction < 0 else max(nearby)) if lag else values[year]
                # Year-one target is a shared anchor. Advance demand only halfway
                # towards next year, never duplicate year five or extrapolate year six.
                if lag == 1 and (
                    k.startswith(("PAM_", "TAM_", "SAM_", "SOM_"))
                    or k in {"SALES_CAPACITY", "DELIVERY_CAPACITY", "PLAN_REALIZATION"}
                ):
                    x[k] = (
                        values[year] if year == 0 else (values[year] + values[min(4, year + 1)]) / 2
                    )
                if fields[k]["unit"].startswith("%") and x[k] > 1:
                    raise HTTPException(422, "Forecast exceeds 100%")
            if (
                x.get("EDU_TEACHER_CAPACITY", 1) <= 0
                or not 0 <= x.get("GOV_ACCEPTED_STAGES", 0) <= x.get("GOV_TOTAL_STAGES", 1)
                or not x.get("GOV_TOTAL_STAGES", 1)
            ):
                raise HTTPException(422, "Invalid capacity or stages")
            pam = x["PAM_UNITS_INPUT"]
            tam = pam * x["TAM_PRODUCT_FIT"] * x["TAM_GEO_FIT"]
            sam = tam * x["SAM_SEGMENT_FIT"] * x["SAM_TECH_FIT"] * x["SAM_CHANNEL_ACCESS"]
            som = (
                min(sam * x["SOM_TARGET_SHARE"], x["SALES_CAPACITY"], x["DELIVERY_CAPACITY"])
                * x["PLAN_REALIZATION"]
            )
            if "clients" in choice.finance:
                limit = min(sam, x["SALES_CAPACITY"], x["DELIVERY_CAPACITY"])
                if not year and not lag and choice.finance["clients"] > limit:
                    raise HTTPException(422, "Demand exceeds capacity")

                if year == 0:
                    first_som = som
                som = min(limit, choice.finance["clients"] * (som / first_som if first_som else 1))
            units = [pam, tam, sam, som]
            drivers = economy(key, x, som, previous, choice.tariff)
            years.append(
                dict(
                    units=units,
                    rubles=[u * x["PAM_ANNUAL_SPEND"] for u in units],
                    drivers=drivers,
                    inputs=x,
                )
            )
            previous = som * (1 - x["EDU_REFUND_RATE"]) if key == "edtech" else som
        cases.append(dict(name=NAMES[lag + 1], years=years))
    return dict(
        method=2,
        demand_path="shared_origin_midpoint",
        choice=choice.model_dump(),
        name=name,
        version=CAT["version"],
        sheet=source["sheet"],
        fields=fields,
        unit=fields["PAM_UNITS_INPUT"]["unit"],
        query=query,
        question=question,
        risk=risk,
        cases=cases,
        mapping=dict(
            driver=code,
            field="P-4-D19" if code else None,
            annual=choice.annual,
            applied=False,
            period="12,24,36,48,60",
            unit="RUB/year",
            rule="identity_flat" if code else None,
            source="user" if choice.annual else "illustrative",
            allowed=bool(choice.annual),
            restriction="Only separate flat annual expense in empty slot"
            if code
            else "No equivalent unit and period",
        ),
    )


def lookup(conn, p, v=None):
    result = (
        conn.execute(
            text("""SELECT d.data FROM project_input_drafts d
        JOIN project_versions a ON a.id=d.version_id AND a.project_id=d.project_id
        WHERE d.project_id=:p AND d.section='finance' AND d.scope='industry:v1'
        AND (CAST(:v AS uuid) IS NULL OR a.version_number <=
          (SELECT version_number FROM project_versions WHERE id=:v AND project_id=:p))
        ORDER BY a.version_number DESC LIMIT 1"""),
            dict(p=p, v=v),
        ).scalar()
        or None
    )

    # No inherited historical SF metrics on versions without their own snapshot.
    if result and result.get("forecast") and v is not None:
        exact = conn.execute(
            text("""SELECT 1 FROM project_input_drafts WHERE project_id=:p
                AND version_id=:v AND section='finance' AND scope='industry:v1'"""),
            dict(p=p, v=v),
        ).scalar()
        if not exact:
            return dict(build(Choice.model_validate(result["choice"])), draft=True)
    if result and result.get("draft") and not result.get("input_profile"):
        return dict(build(Choice.model_validate(result["choice"])), draft=True)
    if result and result["mapping"].get("version_id") != str(v):
        result["mapping"].update(applied=False, conflict=False)
    return result


def save_inputs(conn, p, v, market, *, draft=False):
    """Industry data is not a calculation. Persist no SF metrics in new versions."""
    if market:
        market = (dict(choice=market["choice"], draft=True) if draft else
                  dict(market, draft=True, input_profile="iftp-inputs/1"))
        market.pop("forecast", None)
    _store(conn, p, v, market)


def freeze(conn, p, v, market, *, draft=False):
    """Historical SF-1.0 reproducibility only. Application writes use save_inputs."""
    if draft and market:
        market = dict(choice=market["choice"], draft=True)
    if market and not draft and "forecast" not in market:
        from .sector_forecast import project

        market["forecast"] = project(market)

    if market and not draft and not market["forecast"].get("profile"):
        from .sector_finance import attach

        attach(market, market["forecast"])
    _store(conn, p, v, market)


def _store(conn, p, v, market):
    conn.execute(
        text("""INSERT INTO project_input_drafts(project_id,version_id,section,scope,revision,data)
        VALUES(:p,:v,'finance','industry:v1',1,CAST(:m AS jsonb))"""),
        dict(p=p, v=v, m=json.dumps(market or {}, allow_nan=False)),
    )


def brief(m):
    if not m:
        return {}
    from .sector_finance import DEFAULTS, defaults

    supplied = m["choice"].get("finance", {})
    base = m["cases"][1]["years"]

    return dict(
        finance_inputs=supplied,
        missing_finance=[DEFAULTS[k][0] for k in defaults(m["choice"]["key"]) if k not in supplied],
        finance_task="Для недостающих статей предложи оценки в указанных единицах с обоснованием. Сначала ввод пользователя, затем проверенные рыночные данные, затем явно помеченные гипотезы. Не выдавай примеры за факты. Не рассчитывай NPV.",
        name=m["name"],
        query=m["query"],
        question=m["question"],
        risk=m["risk"],
        tariff=m["choice"]["tariff"],
        illustrative_som=[round(y["units"][3], 4) for y in base],
        first_year=(
            m["forecast"]["plans"][0]["cases"][1]["years"][0]
            if "forecast" in m and len(m["forecast"]["plans"]) == 1
            else {"альтернативы без сложения": ["плата за полезный запрос", "ежемесячная подписка"]}
            if m["choice"]["key"] == "data_api" and m["choice"]["tariff"] == "unknown"
            else base[0]["drivers"]
        ),
        limitation="Прогноз до общих затрат. Не трактуй инвестиционные показатели книги как показатели этого рынка.",
        user_inputs=m["choice"]["overrides"],
        unit=m["unit"],
        drivers=[f["label"] for f in m["fields"].values() if f["row"] >= 20],
        notice="Иллюстрация без подтверждения рынком. Проверь спрос и цены. Не переноси объёмы в продажи ИФТП.",
    )


def apply_cost(market, cases):
    """User-authorized level annual commitment only, never extrapolate indexed file rates."""
    if not market or not market["mapping"]["annual"]:
        return
    key = "P-4-D19"
    amount = market["mapping"]["annual"]
    if market.get("method") == 2:
        code = market["mapping"]["driver"]
        if any(y["inputs"][code] != amount for c in market["cases"] for y in c["years"]):
            raise ValueError("Inconsistent annual amount")
        amount = market["cases"][1]["years"][0]["inputs"][code]
    if all(
        origins[key].get("source") == "industry"
        and values[key] == amount
        and origins[key].get("driver") == market["mapping"]["driver"]
        for values, origins in cases
    ):
        market["mapping"]["applied"] = True
        return
    for values, origins in cases:
        previous = origins[key]
        if (
            previous.get("locked")
            or previous["source"] not in ("excel", "industry")
            or (values[key] and previous["source"] != "industry")
        ):
            market["mapping"]["conflict"] = True
            return
    for values, origins in cases:
        values[key] = amount
        origins[key] = dict(
            source="industry",
            confirmed=True,
            locked=True,
            rationale="Постоянный годовой расход, подтверждённый пользователем",
            driver=market["mapping"]["driver"],
            catalog=market["version"],
        )
    market["mapping"]["applied"] = True
