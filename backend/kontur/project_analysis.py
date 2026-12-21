"""Compose existing author and review roles over a frozen, owner-scoped project snapshot."""

from .pilot_policy import HOLD, MODEL as MODEL, policy

from fastapi import HTTPException
from sqlalchemy import text

from . import financial_agents, independent_review
from .ai_context import document_context
from .ai_registry import Prompt
from .pilot_project import QUESTIONS
from .project_inputs import read, scope_params
from .research_api import dataset
from .workflow_definition import Definition, INVESTMENT_ROLES, REVIEW_ROLES
from .workflow_state import encode

NAME = "project_analysis"



def capture(conn, project, owner, version, settings):
    p = project["id"]
    row = conn.execute(text("""SELECT description,version_number FROM project_versions
        WHERE id=:v AND project_id=:p"""), dict(v=version, p=p)).mappings().one()
    answers = read(conn, scope_params(conn, p, version, "assistant"))
    drafts = conn.execute(text("""SELECT scope,revision,data FROM project_input_drafts
        WHERE project_id=:p AND version_id=:v AND section='finance' AND scope<>'industry:v1' ORDER BY scope LIMIT 12"""),
        dict(p=p, v=version)).mappings().all()
    calculations = conn.execute(text("""SELECT j.id,j.scenario_id,j.state,r.metrics
        FROM calculation_jobs j JOIN calculation_results r ON r.job_id=j.id
        WHERE j.project_id=:p AND j.version_id=:v AND j.state IN ('SUCCEEDED','PARTIAL')
        ORDER BY j.created_at DESC,j.id LIMIT 8"""), dict(p=p, v=version)).mappings().all()
    documents = []
    candidates = conn.execute(text("""SELECT d.id,d.original_name,max(r.version) AS version
        FROM documents d JOIN document_runs r ON r.document_id=d.id
        WHERE d.project_id=:p AND d.archived_at IS NULL AND d.scan='CLEAN'
        AND r.state IN ('PROCESSED','PARTIAL') GROUP BY d.id ORDER BY d.id LIMIT 3"""), dict(p=p))
    for doc in candidates:
        try:
            extracted = document_context(conn, owner, p, doc.id, doc.version, 0, 800, require_scan=True)
        except HTTPException as error:
            if error.status_code not in {404, 409}:
                raise
            continue
        documents.append({**extracted, "title": doc.original_name})
    job = conn.execute(text("""SELECT id FROM web_research_jobs
        WHERE project_id=:p AND state IN ('COMPLETE','PARTIAL')
        ORDER BY finished_at DESC,id LIMIT 1"""), dict(p=p)).scalar()
    market = market_evidence(conn, p, job) if job else []
    # Serialize database values before hashing and persisting so replay uses identical types.
    from json import loads

    from .markets import lookup, brief
    industry=lookup(conn,p,version)
    return loads(encode(dict(
        **({"industry":brief(industry)} if industry else {}),
        project_revision=project["revision"], version=str(version), version_number=row["version_number"],
        description=row["description"], answers=answers, documents=documents, research=market,
        drafts=[dict(d) for d in drafts], calculations=[dict(c) for c in calculations],
        public_search=settings.web_research_allowed(owner),
    )))


def market_item(url, quote, description=None):
    from urllib.parse import urlsplit

    host = urlsplit(url).hostname
    if host == "career.habr.com":
        return dict(category="Зарплаты", tariff=None)
    if host in {"selectel.ru", "vds.selectel.ru", "yandex.cloud", "cloud.yandex.ru"}:
        return dict(category="Инфраструктура", tariff=None)
    if any(term in quote.casefold() for term in ("лицензирование данных","право использования данных","передача третьим лицам")):
        return dict(category="Лицензионные ограничения", tariff=None)
    if host in {"dadata.ru","checko.ru","api-fns.ru"}:
        return dict(category="Поставщик данных · условия API требуют сверки",tariff=None)
    price = tariff(quote)
    if description is not None:
        from .research_jobs import market_query
        import re
        sector = market_query(description)
        relevant = ((host in {"amocrm.ru", "www.amocrm.ru"} and "CRM" in sector)
                    or (host in {"potok.io", "www.potok.io"} and "HRM" in sector)
                    or (host in {"directum.ru", "www.directum.ru"} and "ЭДО" in sector))
        if not relevant or re.search(r"USD|EUR|[$€]|доллар", quote, re.I):
            return dict(category="Сопоставимость не установлена", tariff=None)
    if price and price["comparable"] and price["unit"] != "сервер":
        return dict(category="Тариф продукта", tariff=price)
    return dict(category="Без сопоставимого тарифа", tariff=None)


def market_evidence(conn, project, job):
    by_url = {}
    offset = 0
    while offset is not None:
        page = dataset(project, job, "context", limit=30, offset=offset, conn=conn)
        for item in page["items"]:
            if item["quote"].strip().lower().startswith("картинка"):
                continue
            by_url.setdefault(item["url"], []).append(item)
        offset = page.get("next_offset")
    import re

    seen = set()
    def priority(item):
        fragment=item["quote"][:500]
        commercial=bool(re.search(r"запрос|пакет|лиценз|тариф|транзакц|контракт|внедр|курс|подписк",fragment,re.I))
        price=bool(re.search(r"\d[\d\s.,]*(?:₽|руб)",fragment,re.I))
        return (not commercial,not price)
    for items in by_url.values():
        items.sort(key=priority)
    def expenses(url):
        return market_item(url,"")["category"] in {"Зарплаты","Инфраструктура"}
    selected = []
    for index in range(2):
        for url in sorted(by_url,key=expenses):
            items=by_url[url]
            if len(items) <= index:
                continue
            item = items[index]
            key = " ".join(item["quote"][:500].casefold().split())
            if key not in seen:
                selected.append(item)
                seen.add(key)
    return selected[:5]


def tariff(quote):
    import re
    text = " ".join(quote.lower().split())
    match = re.search(r"(?<![\d.,])([1-9]\d*(?:[ ,]\d{3})*)\s*(?:₽|руб)", text)
    if not match:
        return None
    around = text[match.end():match.end()+45].split("₽")[0]
    period = next((p for p in ("месяц", "год", "час") if re.search(r"(?:в |за |/)"+p, around)), None)
    unit = next((u for u in ("рекрутер", "пользовател", "сотрудник", "сервер") if u in around), None)
    return dict(rubles=int(re.sub(r"\D", "", match[1])), period=period,
                unit="пользователь" if unit == "пользовател" else unit,
                comparable=bool(period and unit))


def evidence(snapshot):
    items = []
    for key, value in (("description", snapshot["description"]), *snapshot["answers"]["data"].items()):
        if value:
            items.append(dict(id=key, text=value[:2000], locator=key,
                              kind="project", version=snapshot["version_number"],
                              source="Описание проекта" if key == "description" else "Ответ пользователя",
                              status="USER_PROVIDED"))
    scope = snapshot.get("source_scenario") or ""
    drafts = {item["scope"]: item["data"] for item in snapshot.get("drafts", [])}
    values = drafts.get("prototype:" + scope, {})
    origins = drafts.get("prototype-origin:" + scope, {})
    confirmed = [f"{key} = {values[key]}" for key, origin in origins.items()
                 if key in values and not origin.get("test_fixture")
                 and origin["source"] in {"manual", "confirmed_ai"}]
    if confirmed:
        items.append(dict(id="confirmed_inputs", text="; ".join(confirmed)[:650],
                          kind="project", locator="confirmed_inputs", version=snapshot["version_number"],
                          source="Параметры пользователя", status="USER_PROVIDED"))
    for doc in snapshot["documents"]:
        for item in doc["fragments"][:1]:
            items.append(dict(id=item["id"], text=item["body"][:500], locator=item["locator"], kind="document",
                              version=doc["version"], source=doc["title"], status="UNVERIFIED"))
    for item in snapshot["research"]:
        items.append(dict(id=str(item["id"]), text=item["quote"][:500], locator=item["locator"], kind="research",
                          version=item["version"], source=item["url"], retrieved_at=item.get("retrieved_at"),
                          **({"publication_date":item["publication_date"]} if item.get("publication_date") not in (None,"UNKNOWN") else {}),
                          **({"title":item["title"]} if item.get("title") else {}),
                          status="UNVERIFIED"))
    return {"kind": "project_evidence", "items": items,
            "engine_metrics": [{"scenario": "alternative" if run["scenario_id"] else "baseline",
                                "state": run["state"], "metrics": run["metrics"]}
                               for run in snapshot["calculations"][:2]]}


def assignment(conn, role, *, enhanced=False):
    review = role in REVIEW_ROLES or role == "A-17"
    from . import investment_analysis

    investment = role in INVESTMENT_ROLES
    module = investment_analysis if investment else independent_review if review else financial_agents
    response = investment_analysis.Opinion.model_json_schema() if investment else module.response_schema()
    enhanced = enhanced and (investment or role in {"A-03", "A-10"})
    if enhanced:
        response = investment_analysis.ReasonedOpinion.model_json_schema() if investment else financial_agents.plan_schema(role, suggest=role=="A-03", commercial=role=="A-03", sales=role=="A-03")
    kind = "investment_role" if investment else "financial_review" if review else "financial_agent"
    prompt = Prompt(id="project_analysis_" + role, role=role, version=("2" if investment else "7" if role=="A-03" else "5") if enhanced else module.VERSION,
                    purpose="Project analysis", system=investment_analysis.analyst_prompt(role) if enhanced and investment else module.system_prompt(role),
                    inputs={"sources": "untrusted"}, response=response)

    def register(kind, name, data):
        params = dict(kind=kind, label=name, body=encode(data))
        existing = conn.execute(text("""SELECT version FROM ai_configuration
            WHERE kind=:kind AND name=:label AND body=CAST(:body AS jsonb) ORDER BY version DESC LIMIT 1"""),
            params).scalar()
        if existing is not None:
            return existing
        return conn.execute(text("""INSERT INTO ai_configuration(kind,name,version,body)
            SELECT CAST(:kind AS varchar),CAST(:label AS varchar),coalesce(max(version),0)+1,CAST(:body AS jsonb)
            FROM ai_configuration WHERE kind=CAST(:kind AS varchar) AND name=CAST(:label AS varchar)
            RETURNING version"""), params).scalar_one()

    return dict(kind=kind, role=role, prompt=prompt.id,
                **({"max_reserve_rub": HOLD} if review else {}),
                policy_revision=register("role", role, policy(3072 if role == "A-16" else 4096 if enhanced and not investment else 2048 if investment or role == "A-05" else 1024)),
                prompt_revision=register("prompt", prompt.id, prompt.model_dump(mode="json")))


def plan(snapshot):
    return ["A-03", "A-10", *(["A-05"] if snapshot["research"] or snapshot.get("research_job") or snapshot.get("planned_search") else [])]


def definition(conn, snapshot):
    if snapshot.get("lead_only"):
        return Definition.model_validate(dict(steps=[
            dict(name="sources", executor=dict(kind="project_evidence")),
            dict(name="A-03", needs=["sources"], executor=assignment(conn, "A-03", enhanced=True)),
            dict(name="scenarios", needs=["A-03"], executor=dict(kind="prototype_scenario_batch")),
            dict(name="review", needs=["sources", "A-03", "scenarios"], executor=dict(kind="review_snapshot")),
        ], max_ai_calls=1, parallelism=1, retries=0, context_bytes=64000, budget_rub=HOLD))
    planned = snapshot.get("planned_search")
    calculated_first = snapshot.get("investment_pipeline") in (7, 8)
    authors = plan(snapshot)
    reviewers = sorted(REVIEW_ROLES)
    investors = sorted(INVESTMENT_ROLES) if snapshot.get("investment_pipeline") else []
    roles = [*authors, *reviewers, "A-17", *investors]
    return Definition.model_validate(dict(
        steps=[
            dict(name="sources", needs=["A-03"] if planned else [], executor=dict(kind="project_evidence")),
            *(dict(name=role, needs=[] if planned and role == "A-03" else
                   ["sources", "A-03"] if role == "A-10" and snapshot.get("investment_pipeline") in (4, 5, 6, 7, 8) else ["sources"],
                   executor=assignment(conn, role, enhanced=bool(investors))) for role in authors),
            *([dict(name="scenarios", needs=["A-03", "A-10"], executor=dict(kind="prototype_scenario_batch"))]
              if calculated_first else []),
            dict(name="review", needs=["sources", *authors, *(["scenarios"] if calculated_first else [])], executor=dict(kind="review_snapshot")),
            *(dict(name=role, needs=["review"], executor=assignment(conn, role)) for role in reviewers),
            dict(name="A-17", needs=["review", *reviewers], executor=assignment(conn, "A-17")),
            *([dict(name="scenarios", needs=["A-17"], executor=dict(kind="prototype_scenario_batch"))]
              if snapshot.get("calculate_prototype") and not calculated_first else []),
            *([
                dict(name="investment_inputs", needs=["sources", "A-10", "A-17", "scenarios"],
                     executor=dict(kind="investment_input", prototype_batch=True)),
                *(dict(name=role, needs=["investment_inputs"], executor=assignment(conn, role, enhanced=True)) for role in investors),
                dict(name="investment_report", needs=["investment_inputs", *investors],
                     executor=dict(kind="investment_result")),
            ] if investors else []),
        ], seconds=3000 if investors else 900, max_ai_calls=len(roles), parallelism=2, retries=0, context_bytes=64000 if investors else 32000,
        budget_rub=HOLD * len(roles),
    ))


def stored(conn, run):
    return conn.execute(text("""SELECT data FROM workflow_events
        WHERE workflow_id=:id AND event='PROJECT_ANALYSIS_CONTEXT' ORDER BY id LIMIT 1"""),
        dict(id=run)).scalar_one()


def report(row, steps, snapshot, stale):
    def section(role):
        step = steps.get(role)
        if not step:
            return dict(status="NEEDS_DATA", reason="NO_MARKET_EVIDENCE", observations=[], proposals=[])
        result = step["result"] or {}
        state = step["state"]
        status = "RUNNING"
        if result.get("technical_error"):
            status = "UNAVAILABLE"
        elif state == "SUCCEEDED":
            status = "PRELIMINARY" if result.get("status") in {"PROPOSED", "CONFLICTING_EVIDENCE"} else "NEEDS_DATA"
        elif state in {"FAILED", "CANCELLED", "BLOCKED", "SKIPPED"}:
            status = "UNAVAILABLE"
        if state == "SUCCEEDED" and (result.get("analysis") or result.get("estimates")):
            status = "PRELIMINARY"
        return dict(status=status, analysis=result.get("analysis", ""), drivers=result.get("drivers", []), reason=result.get("technical_error") or step["error"] or (
            "EVIDENCE_FILTERED" if result.get("validation_errors") else None), observations=result.get("observations", []),
                    validation_errors=result.get("validation_errors", []), proposals=result.get("proposals", []))

    review = (steps.get("A-17") or {}).get("result") or {}
    review_snapshot = (steps.get("review") or {}).get("result") or {}
    review_state = (steps.get("A-17") or {}).get("state")
    conclusions = []
    for role in sorted(REVIEW_ROLES):
        result = (steps.get(role) or {}).get("result")
        if result:
            conclusions.append(dict(role=role, opinion=result.get("opinion"), error=result.get("technical_error")))
    sources = (steps.get("sources") or {}).get("result") or {}
    research_items = [dict(**market_item(item["source"], item["text"], snapshot["description"]), url=item["source"], quote=item["text"], retrieved_at=item.get("retrieved_at"),
                           locator=item["locator"], status=item["status"])
                      for item in sources.get("items", []) if item["kind"] == "research"]
    return dict(
        lead_only=bool(snapshot.get("lead_only")),
        suggested_sector=((steps.get("A-03") or {}).get("result") or {}).get("sector"),
        investment_state=steps.get("investment_report", {}).get("state"),
        investment=steps.get("investment_report", {}).get("result"),
        research_state=sources.get("research_state"),
        scenario_batch=steps.get("scenarios", {}).get("result"),
        scenario_state=steps.get("scenarios", {}).get("state"),
        scenario_error=steps.get("scenarios", {}).get("error"),
        state=row["state"], stale=stale, version=snapshot["version_number"],
        summary=section("A-03").get("analysis") or " ".join(item["text"] for item in section("A-03")["observations"][:2]), sections=dict(business=section("A-03"), market=section("A-05"),
                                                       commercial=section("A-10")),
        review=dict(referee=review.get("opinion"), state=review_state, status=review.get("status"), conclusions=conclusions,
                    issues=review_snapshot.get("issues", []), conflicts=review_snapshot.get("conflicts", []),
                    next_actions=[item["requested"] for item in review.get("feedback", []) if item.get("requested")]),
        calculations=[dict(state=item["state"], metrics=item["metrics"]) for item in snapshot["calculations"]],
        market_sources=research_items,
        document_titles=[item["title"] for item in snapshot["documents"]],
        missing=[key for key in QUESTIONS if key not in snapshot["answers"]["data"]],
    )
