"""Questions are display metadata. Only registered project inputs may become operands."""

from datetime import date
from typing import Any, Annotated
from fastapi import HTTPException
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import text
from . import agent_inputs as a, partial_answer as partial, author_recovery
from .auth import StrictModel
from .finance_adapter import digest


class InputProblem(HTTPException):
    """Only application-authored labels, never provider text or raw payloads."""


Explanation=Annotated[str,Field(min_length=1,max_length=4000,pattern=r"\S")]


class Reply(StrictModel):
    role: str = Field(pattern=r"^A-\d{2}$")
    values: dict[str, Any] = Field(default_factory=dict, max_length=32)
    estimate: bool = False


LABELS = partial.LABELS | dict(
    investment="Внешние инвестиции",
    draw="Выдача займа",
    repayment="Погашение основного долга",
    distribution="Выплаты инвесторам",
    investor_discount="Требуемая доходность инвестора",
    discount="Ставка дисконтирования проекта",
    equity_rub="Собственные средства",
    interest="Годовая ставка займа",
    capitalize="Капитализировать проценты",
    pay_every="Период уплаты процентов",
    previous_income="Доход прошлого года",
    injury_rate="Тариф на травматизм",
    context="Уточнение для расчёта",
)
FLOWS = ("investment", "draw", "repayment", "distribution")
FUND = (
    "equity_rub",
    "equity_month",
    *FLOWS,
    "interest",
    "pay_every",
    "capitalize",
    "discount",
    "investor_discount",
)
WHY = dict(
    discount="Для приведения будущих потоков проекта к началу расчёта.",
    investor_discount="Нужна только для приведённого потока инвестора.",
    equity_rub="Укажите ноль, если вклад не запланирован.",
    investment="Добавьте каждый транш отдельно. Пустой график означает отсутствие поступлений.",
    draw="Оставьте пустым, если нет займа.",
    distribution="Только плановые выплаты в течение 60 месяцев.",
    launch="Определяет первый допустимый месяц продаж.",
    regime="Выберите режим с учётом условий вашего проекта. Юрисдикция модели — РФ.",
)


QUESTIONS = {
    "A-03":"Какие продукты или услуги оплачивает покупатель и в каких единицах?",
    "A-05":"Какие предложения конкурентов и тарифы нужно сравнить?",
    "A-06":"В каком месяце начнутся продажи и какая подготовка ещё нужна до запуска?",
    "A-07":"Какое оборудование нужно купить, сколько оно стоит и когда потребуется?",
    "A-08":"Какие должности, оклады и месяцы найма нужно учесть?",
    "A-09":"Какие регулярные расходы запланированы и с какой периодичностью?",
    "A-10":"Что является единицей продажи, сколько она стоит и каков план продаж?",
    "A-11":"Какой налоговый режим выбран для проекта?",
    "A-12":"Сколько собственных и привлечённых средств будет внесено и в какие месяцы?",
}


def spec(role, key, info):
    model = a.ROLES.get(role)
    if key == "context":
        field = Explanation
    elif (
        not model
        or key not in model.model_fields
        or key not in LABELS
        or key in ("rationale", "source", "unit", "variable_basis", "other_flows")
    ):
        return
    else:
        field = model.model_fields[key].rebuild_annotation()
    schema = TypeAdapter(field).json_schema()
    typ = schema.get("type")
    fmt = (
        "schedule"
        if key in FLOWS
        else "percent"
        if key in ("discount", "investor_discount", "interest", "injury_rate")
        else "month"
        if key in ("equity_month", "pay_every", "launch")
        else "boolean"
        if key == "capitalize"
        else "date"
        if key == "first"
        else "select"
        if schema.get("enum")
        else "list"
        if key == "competitors"
        else "money"
        if typ == "integer" and schema.get("maximum") == 10**10
        else "number"
        if typ in ("integer", "number")
        else "text"
        if typ == "string"
        else None
    )
    if not fmt:
        return

    def label(k, fallback):
        v = info.get(k)
        return v.strip() if isinstance(v, str) and 0 < len(v.strip()) < 220 else fallback

    related = {
        "equity_rub": ["equity_month"],
        "draw": ["interest", "pay_every", "repayment", "capitalize"],
        "investment": ["investor_discount", "distribution"],
    }
    required = (
        key in ("discount", "equity_rub")
        if role == "A-12" and key != "context"
        else key == "context" or model.model_fields[key].is_required()
    )
    rec = info.get("recommendation")
    if key not in ("discount", "marketing_month", "launch", "infrastructure_month"):
        rec = None
    if rec is not None:
        try:
            TypeAdapter(field).validate_python(rec, strict=True)
        except ValidationError:
            rec = None
    return dict(
        id=key,
        title=LABELS[key],
        question=label("question", QUESTIONS.get(role,"Какие данные следует учесть при проверке?")
                       if key=="context" else f"Какое значение указать для поля «{LABELS[key]}»?"),
        why=label("why", WHY.get(key, "Используется в параметрах этого этапа.")),
        type=fmt,
        unit=dict(schedule="₽", money="₽", percent="% годовых", month="мес.").get(fmt, ""),
        allowed=schema.get("enum", []),
        required=required,
        recommendation=rec,
        minimum=schema.get("minimum", 0 if fmt == "percent" else None),
        maximum=schema.get("maximum", 10 if fmt == "percent" else None),
        related=related.get(key, []),
    )


def needs_russian_recovery(row, slots):
    """Only older runs with no calculations and exactly one platform-owned gap."""
    snap = row["snap"]
    tax = slots.get("A-11", {})
    batch = slots.get("scenarios", {})
    result = batch.get("result") or {}
    answer = (tax.get("result") or {}).get("answer") or {}
    return (
        snap.get("method") == a.ECONOMIC_VERSION
        and not snap.get("manual_revision")
        and tax.get("state") == "SUCCEEDED"
        and bool(answer)
        and answer.get("jurisdiction") in (None, "OTHER")
        and "A-11.jurisdiction" not in snap["iftp2"]["pins"]
        and batch.get("state") == "SUCCEEDED"
        and result.get("technical_error") == "INSUFFICIENT_DATA"
        and result.get("missing") == ["A-11.jurisdiction"]
        and result.get("scenarios") == []
    )


def pending(conn, row, slots):
    result = {}
    for role, part in conn.execute(
        text(
            """select distinct on(step) step,data from workflow_events where workflow_id=:id and event='ANSWER_FRAGMENT' order by step,id desc"""
        ),
        dict(id=row["id"]),
    ):
        if (
            role not in slots
            or slots[role]["state"] not in ("BLOCKED", "FAILED")
            or slots[role]["error"]
            not in ("INVALID_PROPOSAL", "INSUFFICIENT_DATA", "CLARIFICATION_REQUIRED")
        ):
            continue
        fields = part["fields"]
        qs = part.get("questions") or fields.get("questions") or []
        if not isinstance(qs, list):
            qs = []
        hints = {q["id"]: q for q in qs if isinstance(q, dict) and isinstance(q.get("id"), str)}
        if not hints and not fields.get("question") and not part.get("question"):
            if not fields or not (set(part.get("missing",[]))-{"rationale","source"}) or role not in QUESTIONS:
                continue
        saved = row["snap"].get("responses_by_role", {}).get(role, {})
        keys = FUND if role == "A-12" else list(hints) or part["missing"]
        if role == "A-11":
            # Never reuse country questions, including free-text hints from legacy prompts.
            keys = [k for k in keys if k not in ("context", "jurisdiction")]
            hints = {}
        if role=="A-06":
            from .user_terms import plan_terms
            first,launch=plan_terms(row["snap"])
            if launch:
                keys=[k for k in keys if k!="launch"]
            if first:
                keys=[k for k in keys if k!="first"]
        if role=="A-12" and not row["snap"].get("financial_clarification") and fields.get("discount") is not None:
            keys=[key for key in keys if fields.get(key) is None or key in hints]

        items = [s for k in keys if k not in saved and (s := spec(role, k, hints.get(k, {})))]
        if role == "A-11" and not items:
            if "regime" not in fields and "regime" not in saved:
                items = [spec(role, "regime", {})]
            else:
                continue
        if not items and not saved:
            items = [
                spec(role, "context", dict(question=fields.get("question") or part.get("question")))
            ]
        if items:
            for item in items:
                k=item["id"]
                item.update(stage=role,status="unanswered",current=fields.get(k),
                            impact="расчёт и зависимые заключения" if role in a.ROLES else "экспертная проверка",
                            classification="required" if item["required"] else "optional")
            result[role] = dict(
                fields=items,
                estimate=bool(
                    row["snap"]["iftp2"].get("accept_hypotheses")
                    and role in ("A-06", "A-09", "A-12")
                    and all(
                        i["id"]
                        in {"discount", "launch", "marketing_month", "infrastructure_month", *FUND}
                        for i in items
                    )
                    and (role != "A-12" or not row["snap"].get("financial_clarification"))
                ),
                fragment=part,
            )
    return result


def expert_forms(row,slots):
    # A recorded judgement remains usable until a new explicit response supersedes it.
    if row["state"] not in ("SUCCEEDED","PARTIAL","BLOCKED","FAILED") or row["snap"].get("manual_revision"):
        return {}
    forms={}
    for role, step in slots.items():
        rec=step.get("result") or {}
        finding=rec.get("finding") or {}
        if ("A-13"<=role<="A-17" and step["state"]=="SUCCEEDED" and
            rec.get("opinion",{}).get("verdict")=="CLARIFY" and finding.get("question")
            and not row["snap"].get("responses_by_role",{}).get(role)):
            q=spec(role,"context",{})
            q.update(question=finding["question"],why=finding["effect"],stage=role,status="unanswered",classification="expert",current=None,impact="сводная проверка и зависимые заключения")
            forms[role]=dict(fields=[q],estimate=False,expert=True)
    return forms


def affected(dag,role):
    changed={role}
    while True:
        new=changed|{step.name for step in dag.steps if set(step.needs)&changed}
        if new==changed:
            return new
        changed=new


def validate(role, form, values):
    keys = {q["id"] for q in form["fields"]}
    if values.keys() - keys:
        raise InputProblem(422, "Неизвестный параметр")
    out = {}
    for q in form["fields"]:
        key = q["id"]
        v = values.get(key)
        if v is None and not q["required"]:
            continue
        try:
            if key == "jurisdiction":
                raise ValueError
            if key == "context":
                t = TypeAdapter(Explanation)
            else:
                t = TypeAdapter(a.ROLES[role].model_fields[key].rebuild_annotation())
            if q["type"] == "boolean":
                if type(v) is not bool:
                    raise ValueError
                v = int(v)
            if q["type"] == "date":
                v = date.fromisoformat(v)
                if v.day != 1 or not 2000 <= v.year <= 2099:
                    raise ValueError
            if key == "competitors" and len(v) > 50:
                raise ValueError
            out[key] = t.dump_python(t.validate_python(v, strict=True), mode="json")
        except (ValueError, TypeError):
            raise InputProblem(
                422, q["title"] + " — проверьте тип, диапазон и обязательность значения"
            ) from None
    if not out:
        raise InputProblem(422, "Введите хотя бы одно значение")
    return out


def preliminary(value, snap, question, questions):
    """Distinguish absent financing from an incomplete positive commitment."""
    obj = dict(value)
    pinned = any(k.startswith("A-12.") for k in snap["iftp2"].get("pins", {}))
    if (
        not obj
        and isinstance(question, str)
        and question.strip()
        and not questions
        and not pinned
        and not snap.get("financial_clarification")
        and not snap.get("responses_by_role", {}).get("A-12")
        and snap["iftp2"].get("accept_hypotheses")
    ):
        # Transparent stress assumption, NOT an observed cost of capital.
        obj = dict(
            discount=0.25,
            source="Расчётное допущение для проверки чувствительности, не рыночная ставка.",
            rationale="Источники не заданы. Моделируем без поступлений капитала и долга. Для диагностики будущий рубль через год оцениваем в 80 копеек (ставка 25%). Замените ставку на требуемую доходность проекта.",
        )
    if "discount" not in obj:
        return obj
    for key in (*FLOWS, "residual", "pay_every", "capitalize"):
        if obj.get(key) is None:
            obj.pop(key, None)
    if not obj.get("draw"):
        obj["interest"] = 0
    if obj.get("equity_rub") is None:
        obj["equity_rub"] = 0
    if obj["equity_rub"] == 0 and obj.get("equity_month") is None:
        obj["equity_month"] = 1
    obj.setdefault("other_flows", "none")
    return obj


def funding(values):
    v = dict(equity_rub=0, equity_month=1, interest=0, other_flows="none")
    v.update(values)
    if v["equity_rub"] and not values.get("equity_month"):
        raise InputProblem(422, "Укажите месяц взноса")
    if any(v.get("draw", {}).values()):
        if "interest" not in values:
            raise InputProblem(422, "Укажите ставку займа, включая нулевую")
    elif v["interest"] or v.get("capitalize"):
        raise InputProblem(422, "Для процентов укажите выдачу займа")
    try:
        a.profile22.validate(v)
    except ValueError:
        raise InputProblem(422, "Погашение превышает выданный долг") from None
    return v


def prepare(reply, form, records, snap):
    role = reply.role
    if reply.estimate:
        if not form["estimate"] or reply.values:
            raise InputProblem(422, "Для этих сведений нужна явная информация")
        snap.setdefault("estimate_requested", []).append(role)
        return
    values = validate(role, form, reply.values)
    saved = snap.setdefault("responses_by_role", {}).setdefault(role, {})
    saved.update(values)
    pins = snap["iftp2"]["pins"]
    for k, v in values.items():
        if k == "context":
            continue
        for path, x in (
            ((k + "." + i, n) for i, n in v.items()) if isinstance(v, dict) else [(k, v)]
        ):
            if type(x) in (str, int, float) and role != "A-05":
                full = role + "." + path
                if pins.get(full, x) != x:
                    raise InputProblem(409, "Значение уже закреплено в параметрах")
                pins[full] = x
    if "context" in saved or role not in a.ROLES:
        return
    obj = {k: v for k, v in form["fragment"]["fields"].items() if k in a.ROLES[role].model_fields}
    if (
        role == "A-10"
        and snap.get("method") == a.ECONOMIC_VERSION
        and any(not o.get("price_basis") for o in obj.get("offers", {}).values())
    ):
        return
    obj.update(saved)
    if role=="A-06":
        from .user_terms import prepare_plan
        prepare_plan(obj,snap)
    if role == "A-12":
        obj = funding({k:v for k,v in obj.items() if k in (*FUND,"residual") and v is not None})
    obj.setdefault("source", "Предварительные данные пользователя")
    obj.setdefault(
        "rationale", "Параметры заданы для моделирования. Договорные обязательства не подтверждены."
    )
    inputs = {k: s["result"] for k, s in records.items()}
    if not set(a.ROLES[role].model_json_schema()["required"]).issubset(obj):
        return
    try:
        answer, changes, lines = author_recovery.validate(role, obj, inputs)
    except author_recovery.Correction as exc:
        raise InputProblem(422, "Проверьте совместимость параметров этапа и календарь") from exc
    return dict(
        kind="user_parameters",
        role=role,
        answer=answer,
        profile={},
        research=dict(sent=[], normalized=changes, expense_lines=lines),
        request_hash=digest(obj),
    )
