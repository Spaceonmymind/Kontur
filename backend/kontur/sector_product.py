"""Version-bound pilot assumptions for the existing sector schedule."""

from fastapi import HTTPException
from sqlalchemy import text
from .sector_finance import DEFAULTS, defaults, valid


def catalog(m):
    key = m["choice"]["key"]
    out = {
        "sf_" + k: (k, label.split(", ")[0], label.split(", ")[1])
        for k, (label, _) in DEFAULTS.items()
        if k in defaults(key)
    }
    for k, label, unit in [
        ("launch", "Месяц запуска", "мес."),
        ("clients", "Цель первого года", m["unit"]),
    ]:
        out["sf_" + k] = (k, label, unit)
    for k, f in m["fields"].items():
        if f["row"] >= 20:
            out["sf_r" + str(f["row"])] = (k, f["label"], f["unit"])
    return out


def checked(m, items):
    allowed = catalog(m)
    result = {}
    for row in items:
        if not isinstance(row, dict) or not isinstance(row.get("key"), str):
            continue
        if not all(
            type(row.get(x)) in (int, float) and 0 <= row[x] <= 1e10
            for x in ("low", "value", "high")
        ):
            continue
        if not isinstance(row.get("basis"), str) or not row["basis"].strip():
            continue
        alias = row.get("key")
        if (
            alias not in allowed
            or sum(isinstance(i, dict) and i.get("key") == alias for i in items) != 1
        ):
            continue
        k, label, u = allowed[alias]
        v = row["value"]
        if (
            row.get("unit") != u
            or not 0 <= row["low"] <= v <= row["high"]
            or row.get("origin") != "hypothesis"
        ):
            continue
        if u.startswith("%") and k in m["fields"] and v > 1:
            continue
        if k not in m["fields"] and not valid(m["choice"]["key"], {k: v}):
            continue
        result[k] = dict(value=v, label=label, unit=u, basis=row["basis"])
    return result


ROLES = {
    "arch": "Архитектор",
    "be": "Backend-разработчик",
    "fe": "Frontend-разработчик",
    "data": "Инженер данных",
    "ops": "DevOps",
    "qa": "Тестировщик",
    "ml": "Инженер ML",
    "pm": "Руководитель продукта",
    "sec": "Специалист безопасности",
    "edu": "Методист",
    "sales": "Менеджер продаж",
    "ba": "Бизнес-аналитик",
    "chain": "Разработчик смарт-контрактов",
}


def team_estimates(items):
    import re
    from .markets import Position

    staff = []
    for item in items:
        match = re.fullmatch(r"t:([a-z]+):([1-9][0-9]{0,3}):([1-9][0-9]?)", item["key"])
        if not match or match[1] not in ROLES or item["unit"] != "₽/чел./мес.":
            continue
        if not (
            item["origin"] == "hypothesis"
            and item["basis"].strip()
            and 0 < item["low"] <= item["value"] <= item["high"] <= 1e9
            and int(match[3]) <= 60
        ):
            continue
        if sum(i["key"] == item["key"] for i in items) != 1:
            continue
        staff.append(
            Position(
                role=ROLES[match[1]], count=int(match[2]), salary=item["value"], start=int(match[3])
            ).model_dump()
        )
    return staff


def refresh(m, suggestions, run, team=None):
    from .markets import build, Choice

    source = Choice.model_validate(m["choice"])
    choice = source.model_copy(deep=True)
    if team and not choice.staff and "payroll" not in choice.finance:
        from .markets import Position

        choice.staff = [Position.model_validate(t) for t in team]
    applied = {}
    rejected = {}
    for k, item in suggestions.items():
        dest = choice.overrides if k in m["fields"] else choice.finance
        if (
            k in dest
            or (k == "payroll" and choice.staff)
            or (k == m["mapping"]["driver"] and choice.annual)
        ):
            rejected[k] = "сохранено значение пользователя"
            continue
        dest[k] = item["value"]
        try:
            build(choice)
        except HTTPException as error:
            rejected[k] = {
                "Demand exceeds capacity": "цель превышает доступный рынок или мощность продаж и внедрения",
                "Forecast exceeds 100%": "доля в прогнозе превышает сто процентов",
                "Invalid capacity or stages": "нарушено соотношение мощности и этапов",
            }.get(error.detail, "несовместимо с условиями расчёта")
            del dest[k]
            continue
        applied[k] = item
    out = build(choice)
    out.update(
        choice=source.model_dump(), advice=applied, rejected_advice=rejected, analysis_run=str(run)
    )
    if team and not source.staff and "payroll" not in source.finance:
        out["proposed_staff"] = team
    return out


def insights(conn, p, v, m):
    row = conn.execute(
        text("""SELECT w.id,w.state FROM workflows w
      LEFT JOIN workflow_steps s ON s.workflow_id=w.id AND s.name='scenarios'
      WHERE w.project_id=:p AND w.name='project_analysis' AND
      (s.result->>'version_id'=:v OR w.id::text=:run OR (w.input_version::text=:v AND s.result IS NULL))
      ORDER BY w.created_at DESC LIMIT 1"""),
        dict(p=p, v=str(v), run=m.get("analysis_run", "")),
    ).first()
    if not row:
        return None
    data = {
        n: r or {}
        for n, r in conn.execute(
            text("SELECT name,result FROM workflow_steps WHERE workflow_id=:w"), dict(w=row.id)
        )
    }
    from .analysis_content import commentary, unpack

    sections = []
    preliminary = []
    refused = []
    allowed = catalog(m)
    for role, status, mode, finish, archive in conn.execute(
        text("""SELECT a.details->'configuration'->>'role',a.status,a.details->>'content_mode',
        a.details->>'finish',r.opinion FROM ai_calls a JOIN review_call_results r ON r.call_id=a.id
        WHERE a.project_key=:p AND a.workflow=:w
        AND (NOT (r.opinion ? 'receipt_version') OR r.opinion->>'model'=a.model) ORDER BY a.created_at"""),
        dict(p=str(p), w=str(row.id)),
    ):
        if not archive.get("raw") or archive.get("refusal") or finish not in ("stop", "length"):
            continue
        if role not in {
            "A-03",
            "A-05",
            "A-10",
            "A-13",
            "A-14",
            "A-15",
            "A-16",
            "A-17",
        } and not data.get("scenarios", {}).get("sector"):
            continue
        value, prose, _ = unpack(archive["raw"])
        if (
            status != "SUCCEEDED"
            or mode != "json"
            or finish == "length"
            or data.get(role, {}).get("validation_errors")
            or data.get(role, {}).get("technical_error")
            or data.get(role, {}).get("error")
        ):
            note = commentary(value, prose)
            if note:
                preliminary.extend(note.splitlines())
        if (
            role in ("A-03", "A-10")
            and isinstance(value, dict)
            and isinstance(value.get("estimates"), list)
        ):
            for item in value["estimates"]:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                    refused.append("Не удалось определить параметр предложения.")
                    continue
                alias = item["key"]
                if alias.startswith("t:"):
                    if not m.get("proposed_staff"):
                        refused.append(
                            "Штатная гипотеза не применена. Проверьте параметры найма и ручной ввод."
                        )
                    continue
                if alias not in allowed:
                    refused.append("Показатель вне отраслевого справочника. Нужно сопоставление.")
                    continue
                key, label, unit = allowed[alias]
                proposal = data.get(role, {}).get("sector_items", {}).get(key)
                if item.get("unit") != unit:
                    reason = f"ожидаемая единица — {unit}"
                elif key == "payroll" and m.get("proposed_staff"):
                    reason = "оклады и график найма заменяют общий ФОТ"
                elif not proposal:
                    reason = "проверьте тип, период, диапазон, обоснование и повторяющиеся значения"
                elif key in m.get("advice", {}):
                    if m["advice"][key]["value"] == proposal["value"]:
                        continue
                    reason = "выбрана другая оценка"
                else:
                    reason = m.get("rejected_advice", {}).get(key)
                    if not reason:
                        if key in m["choice"].get("finance", {}) or key in m["choice"].get(
                            "overrides", {}
                        ):
                            reason = "сохранено значение пользователя"
                        elif key == "clients" and m.get("analysis_run"):
                            reason = (
                                "проверьте размер доступного рынка и мощность продаж и внедрения"
                            )
                        else:
                            reason = "значение не вошло в эту версию расчёта"
                amount = item.get("value")
                number = (
                    f" ({amount:,.4f}".rstrip("0").rstrip(".").replace(",", " ") + ")"
                    if type(amount) in (float, int) and abs(amount) <= 1e10
                    else ""
                )
                refused.append(f"{label}{number} — {reason.rstrip('.')}.")
    for role, label in [
        ("A-03", "Бизнес-модель"),
        ("A-05", "Рынок и конкуренты"),
        ("A-10", "Монетизация"),
    ]:
        r = data.get(role, {})
        lines = [r.get("analysis")] + [o.get("text") for o in r.get("observations", [])]
        lines = list(dict.fromkeys(t for t in lines if t))
        if not lines and role == "A-10":
            lines = [
                "Отдельного мнения о монетизации нет. В расчёте рассматривается "
                + " или ".join(z["label"] for z in m["forecast"]["plans"])
                + "."
            ]
        if not lines:
            lines = [
                "Ответ не прошёл проверку формата."
                if r.get("technical_error") == "AI_INVALID"
                else "Содержательный ответ не получен."
            ]
        sections.append([label, *lines])
    estimates = [
        f"{e['label']} — {e['value']} {e['unit']}. {e['rationale']}"
        for k in ("A-03", "A-10")
        for e in data.get(k, {}).get("estimates", [])
    ]
    if estimates and not m.get("analysis_run"):
        sections.append(
            ["Другие гипотезы · не включены из-за различия единиц или методики", *estimates]
        )
    opinions = []
    for role in ("A-13", "A-14", "A-15", "A-16", "A-17"):
        record = data.get(role, {})
        opinion = record.get("opinion") or {}
        if isinstance(opinion, dict) and opinion.get("reason"):
            opinions.append(opinion["reason"])
        elif record.get("technical_error"):
            opinions.append("Часть проверяющих не дала полного заключения.")
    if not data.get("scenarios", {}).get("sector") or not any(
        data.get(k, {}).get("status") == "OBSERVED" for k in ("A-18", "A-19", "A-22")
    ):
        sections.append(
            [
                "Инвестиционная оценка AI",
                "Независимый инвестиционный комментарий не получен. Ниже приведены результаты расчёта.",
            ]
        )
    if opinions:
        sections.append(["Независимая проверка на момент анализа", *dict.fromkeys(opinions)])
    risks = [data.get(k, {}).get("risk") for k in ("A-18", "A-19", "A-22")]
    if (data.get("scenarios") or {}).get("sector") and m.get("analysis_run") == str(row.id):
        for role in ("A-18", "A-19", "A-22"):
            r = data.get(role, {})
            if r.get("status") == "OBSERVED":
                lines = [
                    r.get(k)
                    for k in ("conclusion", "reasoning", "recommendation", "uncertainty")
                    if r.get(k)
                ]
                if lines:
                    sections.append(
                        [
                            {
                                "A-18": "Интерпретация",
                                "A-19": "Оценка рисков",
                                "A-22": "Рекомендации",
                            }[role]
                            + " на момент анализа",
                            *lines,
                        ]
                    )
    if any(risks) and not data.get("scenarios", {}).get("sector"):
        sections.append(
            [
                "Замечания предыдущего анализа · требуют сверки с текущими входами",
                *dict.fromkeys(x for x in risks if x),
            ]
        )
    from .project_analysis import market_item

    evidence = data.get("sources", {}).get("items", [])
    categories = list(
        dict.fromkeys(
            market_item(x["source"], x.get("text", ""))["category"]
            + " · "
            + x["source"].split("/")[2]
            for x in evidence
            if x.get("kind") == "research" and x.get("source", "").startswith("https://")
        )
    )
    sections.append(
        [
            "Проверка рынка",
            *categories,
            "Спрос и сопоставимость цен требуют проверки. Зарплаты и облачные ресурсы относятся к расходам.",
        ]
    )
    shown = {line for group in sections for line in group[1:]}
    extra = list(dict.fromkeys(t for t in preliminary if t not in shown))
    if extra:
        sections.append(["Предварительные наблюдения · требуют проверки", *extra])
    if refused:
        sections.append(["Не применено к расчёту", *dict.fromkeys(refused)])
    urls = list(
        dict.fromkeys(
            x["source"]
            for x in data.get("sources", {}).get("items", [])
            if x.get("kind") == "research" and x.get("source", "").startswith("https://")
        )
    )
    return dict(
        sections=sections,
        urls=urls,
        partial=bool(preliminary or refused) or row.state not in ("COMPLETED", "SUCCEEDED"),
    )


def proposed_inputs(m, slots, run):
    """Build candidates only. A proposal is not an approved workbook operand."""
    suggestions = {
        k: item
        for role in ("A-10", "A-03")
        for k, item in (
            (slots.get(role, {}).get("result") or {}).get("sector_items") or {}
        ).items()
    }
    team = next(
        (
            r["team"]
            for role in ("A-10", "A-03")
            if (r := slots.get(role, {}).get("result") or {}).get("team")
        ),
        None,
    )
    out = refresh(m, suggestions, run, team)
    return out


def batch_for_market(conn, env, m, slots):
    from uuid import uuid5, UUID
    from .projects import project, writable
    from .markets import lookup
    from .workflow_executors import Blocked

    p = env.row["project_id"]
    owner = env.row["owner_id"]
    run = str(env.row["id"])
    v = uuid5(UUID(run), "market-forecast")
    current = project(conn, p, owner, lock=True)
    writable(current)
    if conn.execute(
        text("SELECT 1 FROM project_versions WHERE project_id=:p AND id=:v"), dict(p=p, v=v)
    ).scalar():
        out = lookup(conn, p, v)
        if out.get("analysis_run") != run:
            raise ValueError("version mismatch")
    else:
        latest = conn.execute(
            text(
                "SELECT id,project_revision FROM project_versions WHERE project_id=:p ORDER BY version_number DESC LIMIT 1"
            ),
            dict(p=p),
        ).first()
        if latest.id != env.row["input_version"] or latest.project_revision != current["revision"]:
            raise Blocked("PROTOTYPE_SCENARIOS_INPUTS_CHANGED")
        # Existing author steps retain their proposals. Do not manufacture
        # scenario ids or attach SF profitability to a new workflow.
        raise Blocked("IFTP_MAPPING_REQUIRED")
    if not out.get("forecast", {}).get("profile"):
        raise Blocked("IFTP_MAPPING_REQUIRED")
    estimates = [
        dict(
            parameter=k,
            unit=e["unit"],
            label=e["label"],
            value=e["value"],
            rationale=e["basis"],
            confidence="LOW",
        )
        for k, e in out["advice"].items()
    ]
    for t in out.get("proposed_staff", []):
        estimates.append(
            dict(
                parameter="staff_" + str(len(estimates)),
                unit="₽/мес.",
                label=t["role"],
                value=t["count"] * t["salary"],
                rationale=f"{t['count']} чел., с месяца {t['start']}",
                confidence="LOW",
            )
        )
    plan = out["forecast"]["plans"][0]
    scenarios = []
    for i, c in enumerate(plan["cases"]):
        a = c["investment"]
        metrics = {
            k.upper(): dict(
                value=a[k],
                error=None
                if a[k] is not None
                else (a["reason"] if k == "xirr" else "Не определено"),
            )
            for k in ("npv", "xirr", "roi", "pp", "pi", "fcf")
        }
        scenarios.append(
            dict(
                id=str(uuid5(v, str(i))),
                state="SUCCEEDED",
                name=c["name"],
                metrics=metrics,
                production_approved=False,
            )
        )
    return dict(
        kind="prototype_scenario_batch",
        sector=True,
        version_id=str(v),
        scenarios=scenarios,
        applied_estimates=estimates,
        drivers=[],
        technical_error=None if estimates else "NO_APPLIED_ESTIMATES",
    )


def investment_inputs(conn, env, batch):
    from uuid import UUID
    from .markets import lookup
    from .finance_adapter import digest

    p = env.row["project_id"]
    v = UUID(batch["version_id"])
    m = lookup(conn, p, v)
    if m.get("analysis_run") != str(env.row["id"]):
        raise ValueError("invalid industry snapshot")
    plan = m["forecast"]["plans"][0]
    out = []
    for c, item in zip(plan["cases"], batch["scenarios"], strict=True):
        a = c["investment"]
        metrics = {}
        for k, r in item["metrics"].items():
            if r["value"] != a[k.lower()] or item["name"] != c["name"]:
                raise ValueError("sector snapshot mismatch")
            metrics["M-" + k] = dict(
                **r,
                address=plan["label"],
                period="PROJECT",
                unit="₽" if k in ("FCF", "NPV") else "месяц" if k == "PP" else "отношение",
            )
        out.append(
            dict(
                id=item["id"],
                case=m["name"],
                state="SUCCEEDED",
                metrics=metrics,
                project_version=str(v),
                error_count=sum(bool(t["error"]) for t in metrics.values()),
                failure=None,
                series=[
                    dict(
                        period=i + 1,
                        cash=mo["cash"]["fcf"],
                        profit=mo["cash"]["ebit"] - mo["cash"]["tax"],
                    )
                    for i, mo in enumerate(c["months"])
                ],
                assumptions=dict(
                    capex=a["capex"],
                    need=a["need"],
                    revenue=sum(y["revenue"] for y in c["years"]),
                    direct=sum(y["cost"] for y in c["years"]),
                    opex=sum(y["cash"]["opex"] for y in c["years"]),
                ),
                input_snapshot_hash=digest(c),
                provenance=dict(scenario_name=item["name"], analysis_run=m["analysis_run"]),
            )
        )
    return out, plan["label"]
