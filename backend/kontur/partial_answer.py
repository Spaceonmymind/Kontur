"""Lossless provider receipts are separate from these untrusted, non-applied drafts."""

from copy import deepcopy
import json
from sqlalchemy import text
from pydantic import ValidationError
from . import agent_inputs as a
from .workflow_state import event


def layers(graph):
    # A full frontier at a time, retaining declaration order within each frontier.
    done, groups = set(), []
    while len(done) < len(graph.steps):
        names = [s.name for s in graph.steps if s.name not in done and done.issuperset(s.needs)]
        if not names:
            raise ValueError("unresolved workflow dependencies")
        groups.append(names)
        done.update(names)
    # For the staffed graph, prioritize the newly available market task before
    # the independent plan. No barrier: sync still admits any ready sibling.
    if any(s.name=="A-07" and "A-08" in s.needs for s in graph.steps) and "A-06" in groups[0] and len(groups)>1 and "A-05" in groups[1] and all("A-06" not in s.needs for s in graph.steps if s.name in groups[1]):
        groups[0].remove("A-06")
        groups.insert(2,["A-06"])
    return groups


def decode(raw):
    """Only keep complete members. Never synthesize a quote, delimiter or number."""
    s = (
        raw.strip()
        .removeprefix("```json")
        .removeprefix("```JSON")
        .removeprefix("```")
        .removesuffix("```")
        .strip()
    )
    if not s.startswith("{"):
        return {}, set(), "" if s.startswith("[") else s

    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("duplicate")
        return dict(items)

    def reject(_):
        raise ValueError("not finite")

    reader = json.JSONDecoder(
        object_pairs_hook=unique,
        parse_constant=reject,
        parse_float=lambda x: float(x) if abs(float(x)) < float("inf") else reject(x),
    )

    def skip(i):
        while i < len(s) and s[i].isspace():
            i += 1
        return i

    def prefix(i, depth):
        data = {}
        i = skip(i + 1)
        while i < len(s):
            try:
                key, i = reader.raw_decode(s, i)
                i = skip(i)
                if not isinstance(key, str) or key in data or s[i] != ":":
                    break
                i = skip(i + 1)
            except (ValueError, IndexError):
                break
            try:
                v, j = reader.raw_decode(s, i)
                j = skip(j)
                if (
                    isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and (j == len(s) or s[j] not in ",}")
                ):
                    return data, key
                if j < len(s) and s[j] not in ",}":
                    return data, key
                data[key] = v
                if j == len(s) or s[j] == "}":
                    break
                i = skip(j + 1)
            except ValueError:
                if depth == 0 and s[i : i + 1] == "[":
                    data[key] = []
                    j = skip(i + 1)
                    while j < len(s):
                        try:
                            entry, j = reader.raw_decode(s, j)
                        except ValueError:
                            break
                        j = skip(j)
                        if j == len(s) and type(entry) in (float, int):
                            break
                        if j < len(s) and s[j] not in ",]":
                            break
                        data[key].append(entry)
                        if j == len(s) or s[j] == "]":
                            break
                        j = skip(j + 1)
                if depth == 0 and s[i : i + 1] == "{":
                    data[key], _ = prefix(i, 1)
                return data, key
        return data, None

    try:
        return reader.decode(s), set(), ""
    except json.JSONDecodeError:
        obj, key = prefix(0, 0)
        return obj, ({key} if key else set()), ""
    except ValueError:
        return {}, set(), ""


def operands(fields):
    """Interaction metadata must never enter a strict proposal, even on old runs."""
    return {k:v for k,v in fields.items() if k not in ("question","questions")}

def merge(base, patch, missing=()):
    out = deepcopy(base)
    for k, v in patch.items():
        if k in missing and isinstance(v, list) and isinstance(out.get(k), list):
            out[k].extend(v)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        elif k not in out:
            out[k] = v
    return out


def adapt(role, obj):
    """Remove only empty annotation slots, never an unknown financial operand."""
    from .analysis_brief import schedules
    def empty_metadata(entry):
        for label in ("note","notes","comment","comments","explanation","citation","evidence_ids","bases"):
            if label in entry and (
                entry[label] in (None, "", [], {})
                or (label in ("note", "comment", "explanation")
                    and isinstance(entry[label], str) and entry[label]==entry.get("rationale"))
            ):
                entry.pop(label)
    empty_metadata(obj)
    for k in ("bases", "capacity", "study", "staffing", "demand", "expense_lines", "finding"):
        if obj.get(k) is None:
            obj.pop(k, None)
    # Do not strip arbitrary map keys, which may be product identifiers.
    for key in ("assets", "positions", "offers", "stages", "expense_lines", "capacity", "finding"):
        rows = [obj.get(key)] if key == "finding" else obj.get(key)
        for item in (
            rows.values() if isinstance(rows, dict) else rows if isinstance(rows, list) else []
        ):
            if not isinstance(item, dict):
                continue
            empty_metadata(item)
            if role=="A-08" and key=="positions" and "people" in item:
                item["people"]=schedules(item["people"])
            if role=="A-10" and key=="offers" and "volumes" in item:
                item["volumes"]=schedules(item["volumes"])
            volumes = item.get("volumes")
            if role == "A-10" and isinstance(volumes, dict):
                for month, counts in volumes.items():
                    if isinstance(counts, list) and len(counts) == 3:
                        volumes[month] = dict(zip(a.CASES, counts, strict=True))


def split(role, obj, opened, inputs):
    from .author_recovery import normalize
    from .independent_review import Opinion
    from .investment_analysis import Opinion as Investment

    model = a.ROLES.get(role) or (Opinion if role <= "A-17" else Investment)
    adapt(role, obj)
    if role == "A-11":
        obj.pop("jurisdiction", None)
        opened = set(opened) - {"jurisdiction"}
    fields = model.model_fields
    core = {k: v for k, v in obj.items() if k in fields}
    missing = set(opened) & fields.keys()
    good = deepcopy(obj)
    try:
        normalize(model, core)
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            loc = error["loc"]
            if not loc:
                continue
            k = loc[0]
            if len(loc) > 1 and isinstance(core.get(k), dict) and isinstance(loc[1], str):
                missing.add(k + "." + loc[1])
                good[k].pop(loc[1], None)
            else:
                missing.add(k)
                good.pop(k, None)
    if (
        role == "A-09"
        and isinstance(good.get("expense_lines"), list)
        and "expense_lines" not in opened
    ):
        from .author_recovery import categories, Correction

        try:
            derived = deepcopy(good)
            categories(derived)
            for k in list(missing):
                if k not in obj and k in derived:
                    good[k] = derived[k]
                    missing.remove(k)
        except Correction:
            pass
    if role == "A-10":
        expected = inputs["A-03"]["answer"]["offers"]
        for key in expected:
            if key not in good.get("offers", {}):
                missing.add("offers." + key)
        if any(m.startswith("offers.") for m in missing):
            missing.discard("offers")
    if role > "A-17" and not isinstance(obj.get("summary"), str):
        missing.add("summary")
        good.pop("summary", None)
    # Never carry an incomplete scalar into the next request.
    for k in missing:
        if k in good and not isinstance(good[k], (list, dict)):
            good.pop(k)
    return good, sorted(missing)


def record(env, role, valid, missing, note, **metadata):
    with env.engine.begin() as conn:
        event(
            conn,
            env.row["id"],
            "ANSWER_FRAGMENT",
            role,
            data=dict(fields=valid, missing=missing, note=note, **metadata),
        )


LABELS = dict(
    offers="Источники дохода",
    rationale="Обоснование",
    source="Основание",
    audience="Аудитория",
    competitors="Конкуренты",
    limitations="Ограничения",
    first="Начало",
    launch="Запуск",
    stages="Этапы",
    positions="Команда",
    assets="Оборудование",
    marketing_month="Маркетинг за месяц",
    insurance_year="Страхование за год",
    utilities_month="Коммунальные расходы за месяц",
    support_month="Поддержка за месяц",
    telecom_month="Связь за месяц",
    administration_month="Управление за месяц",
    licenses_year="Лицензии за год",
    other_quarter="Прочие расходы за квартал",
    other_year="Прочие расходы за год",
    infrastructure_month="Инфраструктура за месяц",
    variable_basis="Переменные расходы",
    unit="Единица",
    equity_rub="Взнос",
    equity_month="Месяц вложения",
    other_flows="Иные потоки",
    discount="Дисконтирование",
    interest="Ставка",
    regime="Налоговый режим",
    summary="Вывод",
    reason="Обоснование",
    verdict="Решение",
    references="Ссылки",
    source_ids="Источники",
    code="Предмет заключения",
    status="Оценка",
    price="Цена",
    price_changes="Изменения цены",
    direct="Прямые затраты",
    net_rub_month="Оклад на руки",
    quantity="Количество",
    start="Начало продаж",
)


def direct_label(item):
    if not item.get("shares"):
        return f"Прямые затраты — {item['direct']} ₽"
    parts = [f"{item['direct']} ₽ за единицу"]
    for name, rate in item["shares"].items():
        percent = f"{float(rate) * 100:.4f}".rstrip("0").rstrip(".").replace(".", ",")
        parts.append(f"{name} {percent}% тарифа")
    return "Прямые затраты — " + " + ".join(parts)


def fragments(conn, run):
    out = {}
    for role, part in conn.execute(
        text("""select step,data from workflow_events where workflow_id=:id
              and event='ANSWER_FRAGMENT' order by id"""),
        dict(id=run),
    ):
        fields = part["fields"]
        lines = []
        for k, v in fields.items():
            if k in LABELS and type(v) in (float, int):
                lines.append(f"{LABELS[k]} — {v}")
            if k == "stages" and isinstance(v, list):
                lines.extend(
                    f"{item['name']} — {item['months']} мес."
                    for item in v
                    if isinstance(item, dict) and "name" in item and "months" in item
                )
            if k == "competitors" and isinstance(v, list):
                lines.extend(x for x in v if isinstance(x, str))
            if k in ("offers", "assets", "positions") and isinstance(v, dict):
                for item in v.values():
                    if isinstance(item, str):
                        lines.append(
                            {
                                "LICENSE": "Лицензия",
                                "SUBSCRIPTION": "Подписка",
                                "USAGE_BASED": "Оплата за использование",
                                "IMPLEMENTATION": "Внедрение",
                                "ONE_TIME_SALE": "Разовая продажа",
                                "SERVICE": "Услуга",
                                "CUSTOM": "Индивидуальный тариф",
                            }.get(item, "Предложение")
                        )
                    if isinstance(item, dict):
                        lines.append(
                            " · ".join(
                                [str(item.get("name") or item.get("title") or LABELS[k])]
                                + [
                                    direct_label(item) if f == "direct" and item.get("shares")
                                    else f"{LABELS[f]} — {item[f]}"
                                    for f in (
                                        "price",
                                        "direct",
                                        "start",
                                        "net_rub_month",
                                        "quantity",
                                    )
                                    if f in item
                                ]
                            )
                        )
        note = "\n\n".join(
            x
            for x in [
                part["note"],
                *(
                    fields.get(k)
                    for k in (
                        "reason",
                        "summary",
                        "rationale",
                        "audience",
                        "limitations",
                        "question",
                    )
                ),
            ]
            if isinstance(x, str)
        )
        missing = list(
            dict.fromkeys(LABELS.get(k.split(".")[0], "Структура ответа") for k in part["missing"])
        )
        out.setdefault(role, []).append(dict(note=note, lines=lines, missing=missing))
    return out


def recover_author(role, raw, inputs, call, fingerprint, *, apply_policy=False):
    from . import assumption_review, author_recovery

    obj, opened, note = decode(raw)
    if not isinstance(obj, dict) or note:
        return None
    recorded_country = "jurisdiction" in obj
    _, missing = split(role, obj, opened, inputs)
    if missing:
        return None
    research = assumption_review.extract(role, obj)
    answer, changes, lines = author_recovery.validate(role, obj, inputs)
    # Platform policy is an input to a current calculation, not part of a historic reply.
    if role=="A-11" and not apply_policy and not recorded_country:
        answer.pop("jurisdiction",None)
    # The receipt proves the answer but not the exact set of transmitted excerpts.
    research.update(sent=[], normalized=changes, expense_lines=lines)
    return dict(
        kind="provider_response",
        role=role,
        answer=answer,
        profile={},
        research=research,
        request_hash=fingerprint,
        call=call,
        recovered=True,
        incomplete_notes=bool(opened),
    )


def recover(conn, row, slots):
    """Read only successful, original, uncorrected receipts in this exact scope."""
    from .ai_gateway import analysis_hash

    restored = {}
    if row["state"] not in {"PARTIAL", "BLOCKED", "FAILED"}:
        return restored
    from .user_terms import saved_plan
    if plan:=saved_plan(conn,row,slots):
        restored["A-06"]=plan
    records = conn.execute(
        text("""select s.name,a.id,a.fingerprint,r.opinion,a.details->>'analysis_hash'
        from workflow_steps s join ai_calls a on a.id=s.token::text and a.workflow=s.workflow_id::text
        join review_call_results r on r.call_id=a.id
        where s.workflow_id=:id and s.state='BLOCKED' and s.error='INSUFFICIENT_DATA'
        and a.status='SUCCEEDED' and a.user_key=:owner and a.project_key=:project
        and r.opinion->>'input_version'=:v and r.opinion->>'role'=s.name
        and r.opinion->>'model'=a.model and r.opinion->>'finish' in ('stop','length')
        and not exists(select 1 from workflow_events e where e.workflow_id=s.workflow_id
         and e.step=s.name and e.event='AUTHOR_CORRECTION')"""),
        dict(
            id=row["id"],
            owner=str(row["owner_id"]),
            project=str(row["project_id"]),
            v=str(row["input_version"]),
        ),
    )
    for role, call, fingerprint, receipt, checksum in records:
        raw = receipt.get("raw")
        if (
            role not in a.ROLES or role in restored
            or not isinstance(raw, str)
            or analysis_hash(raw) != checksum
            or receipt.get("refusal")
        ):
            continue
        try:
            result = recover_author(
                role, raw, {k: s["result"] for k, s in slots.items()}, call, fingerprint, apply_policy=True
            )
        except (ValueError, TypeError, KeyError, RecursionError):
            continue
        if result:
            result["cut_basis"] = receipt["finish"] == "length" and "bases" in decode(raw)[1]
            if (role=="A-10" and row["snap"].get("financial_prompt") in ("10","11")
                and any(not o.get("price_basis") for o in result["answer"]["offers"].values())):
                continue
            restored[role] = result
    return restored
