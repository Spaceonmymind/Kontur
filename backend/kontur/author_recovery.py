"""Bounded local normalization and corrective requests in the existing IFTP workflow."""

from copy import deepcopy
from uuid import uuid5
import re
from pydantic import ValidationError
from sqlalchemy import text
from . import agent_inputs as a
from .workflow_state import event, lock, steps
from .workflow_live import consent


class Correction(ValueError):
    """Only field paths and standard validation codes, never raw inputs."""


def normalize(model, value):
    data = deepcopy(value)
    try:
        return model.model_validate(data), []
    except ValidationError as exc:
        changes = []
        for e in exc.errors(include_input=False, include_url=False):
            loc = e["loc"]
            if not loc or e["type"] not in ("int_type", "float_type"):
                continue
            parent = data
            for key in loc[:-1]:
                parent = parent[key]
            old = parent[loc[-1]]
            if not isinstance(old, str):
                continue
            token = old.strip()
            if e["type"] == "int_type" and re.fullmatch(r"-?(0|[1-9][0-9]{0,11})", token):
                parent[loc[-1]] = int(token)
            elif e["type"] == "float_type" and re.fullmatch(r"-?[0-9]{1,3}[.,][0-9]{1,12}", token):
                parent[loc[-1]] = float(token.replace(",", "."))
            else:
                continue
            changes.append(".".join(map(str, loc)))
    return model.model_validate(data), changes


def categories(value):
    """Custom subcategories must explicitly reconcile to the existing periodic totals."""
    lines = value.pop("expense_lines", [])
    if not isinstance(lines, list) or len(lines) > 80:
        raise Correction("expense_lines")
    ids = set()
    totals = {}
    for line in lines:
        if not isinstance(line, dict) or set(line) != {"category", "bucket", "rub"}:
            raise Correction("expense_lines.category/bucket/rub")
        label, bucket, n = line["category"], line["bucket"], line["rub"]
        if (
            not isinstance(label, str)
            or not 1 <= len(label.strip()) <= 100
            or label.strip().casefold() in ids
            or not isinstance(bucket, str)
            or bucket not in a.Expenses.model_fields
            or not bucket.endswith(("_month", "_year", "_quarter"))
            or type(n) is not int
            or not 0 <= n <= 10**10
        ):
            raise Correction("expense_lines: уникальное название, период и целые рубли")
        ids.add(label.strip().casefold())
        totals[bucket] = totals.get(bucket, 0) + n
    for key, n in totals.items():
        if key in value and value[key] != n:
            raise Correction("expense_lines: сумма не совпадает с " + key)
        value[key] = n
    return lines


def validate(role, value, inputs):
    if not value or set(value) == {"question"}:
        raise Correction("Нет обязательного предложения")
    if role == "A-11" and isinstance(value, dict):
        # The modelling jurisdiction belongs to the platform, never to the market or the LLM.
        value = dict(value, jurisdiction="RU")
    lines = categories(value) if role == "A-09" else []
    try:
        parsed, changes = normalize(a.ROLES[role], value)
    except ValidationError as exc:
        paths = [
            ".".join(map(str, e["loc"])) + " " + e["type"] for e in exc.errors(include_input=False)
        ]
        raise Correction(", ".join(paths[:5])[:220]) from None
    if role == "A-06" and (
        parsed.first.day != 1
        or not 2000 <= parsed.first.year <= 2099
        or sum(s.months for s in parsed.stages) >= parsed.launch
    ):
        raise Correction("first, launch, stages.months")
    if role == "A-08" and any(min(p.people) != 1 for p in parsed.positions.values()):
        raise Correction("people: первая точка в месяце 1")
    if role == "A-10":
        plan = a.Plan.model_validate(inputs["A-06"]["answer"])
        business = a.Business.model_validate(inputs["A-03"]["answer"])
        if business.offers != {k: v.kind for k, v in parsed.offers.items()}:
            raise Correction("offers: ключи и способы монетизации должны совпасть с бизнес-моделью")
        # Only gate newly submitted proposals. Historical snapshots remain reproducible.
        # A free, independent product is not a royalty. Do not infer a rate or a target.
        for key, line in parsed.offers.items():
            if (line.kind != a.Kind.CUSTOM or line.price or line.price_changes
                    or not line.direct or line.package):
                continue
            if any(parent.price and not parent.package and parent.unit == line.unit
                   and parent.segment == line.segment and parent.start == line.start
                   and parent.volumes == line.volumes for parent in parsed.offers.values()):
                raise Correction(
                    f"offers.{key}: нулевая цена и копия спроса платной продажи. "
                    "Проверьте состав продаж. Расход укажите в direct или shares исходной продажи."
                )
        try:
            for case in a.CASES:
                a.commercial_inputs(plan, parsed, case, {}, True, True)
        except ValueError as exc:
            raise Correction(str(exc)[:160]) from None
    return parsed.model_dump(mode="json"), changes, lines


def reserve(env, role, reason):
    """One correction per failed author. Atomic admission before any new provider I/O."""
    run = env.row["id"]
    with env.engine.begin() as conn:
        row = lock(conn, run)
        ticket = consent(conn, run) or {}
        if (
            ticket.get("resume_only")
            or not ticket.get("universal")
            or ticket.get("correction_calls") != 2
            or ticket.get("max_calls") != 21
            or role not in ticket["remaining_roles"]
            or row["state"] not in ("RUNNING", "QUEUED")
        ):
            return None
        slot = steps(conn, run)[role]
        if slot["state"] != "RUNNING" or slot["token"] != env.token:
            return None
        if not conn.execute(
            text("""select clock_timestamp()<:deadline and exists(
            select 1 from ai_calls where workflow=:w and id=:token and status='SUCCEEDED'
            and details->>'finish' in ('stop','length') and project_key=:pid and user_key=:owner)"""),
            dict(
                w=str(run),
                deadline=row["deadline"],
                token=str(env.token),
                pid=str(row["project_id"]),
                owner=str(row["owner_id"]),
            ),
        ).scalar():
            return None
        used = (
            conn.execute(
                text(
                    "select step from workflow_events where workflow_id=:id and event='AUTHOR_CORRECTION'"
                ),
                dict(id=run),
            )
            .scalars()
            .all()
        )
        if len(used) >= 2 or role in used:
            return None
        key = uuid5(env.token, "correct-invalid-answer")
        event(conn, run, "AUTHOR_CORRECTION", role, data=dict(key=str(key), reason=reason))
        return key


def explain(role, reason):
    for token, label in (
        (
            "units_or_start",
            "Цена и себестоимость должны относиться к одной единице, продажи не могут начаться до запуска",
        ),
        (
            "expense_lines",
            "Статьи затрат должны быть уникальны и совпадать с суммами за свой период",
        ),
        ("calendar.start", "В графике нет начального объёма на месяц запуска"),
        (
            "unresolved commercial terms",
            "Срок договора несовместим с периодом платежа или признания выручки",
        ),
        ("settlement", "Досрочное прекращение договора требует явного графика расчётов"),
        ("duplicate billing", "Два тарифа предъявляют оплату за одно обязательство"),
        ("package", "Не согласованы пакет, сегмент клиента и объём сверх тарифа"),
        ("too_long", "Предложение превышает вместимость расчётной формы"),
        ("people", "В графике численности нужна исходная точка с первого месяца"),
        ("launch", "Этапы подготовки должны завершиться до начала продаж"),
        ("offers", "Нужно согласовать виды продаж, цены и объёмы с бизнес-моделью"),
        ("equity", "В предложении отсутствуют корректные сумма или дата взноса"),
        ("regime", "Налоговый режим не поддерживается текущей методикой"),
    ):
        if token in reason:
            return label
    return {
        "A-07": "Проверьте сроки использования, цену и количество активов",
        "A-08": "Проверьте состав команды, графики и оклады",
        "A-09": "Не удалось согласовать состав расходов и периодичность",
        "A-12": "Не согласованы ставки и источники финансирования",
    }.get(role, "Ответ не соответствует формату предложения")
