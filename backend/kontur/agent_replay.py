"""Versioned project-analysis DAG, saved author reuse and validated scenario inputs."""

from uuid import UUID, uuid4, uuid5
import time
import re

from fastapi import HTTPException
from sqlalchemy import text
from . import agent_inputs as a
from .calculation_service import enabled, start
from .finance_adapter import digest, bundle, encode
from .project_analysis import NAME, capture, stored
from .workflow_definition import Definition
from .workflow_state import event, lock, steps
from .projects import project

PROMPT = "iftp2_saved_response"


def allowed(settings, owner):
    return (
        settings.environment == "test" and enabled(settings)
        and settings.research_experiments_enabled
        and not settings.live_ai_polza_key
        and str(owner) == settings.research_owner
        and not settings.prototype_finance_enabled
    )


def graph():
    authors = []
    for role in a.ROLES:
        needs = ["sources"]
        if role != "A-05":
            needs.append("A-05")
        if role not in ("A-05", "A-03"):
            needs.append("A-03")
        authors.append(
            dict(
                name=role,
                needs=needs,
                executor=dict(
                    kind="financial_agent",
                    role=role,
                    prompt=PROMPT,
                    policy_revision=1,
                    prompt_revision=1,
                ),
            )
        )
    return Definition.model_validate(
        dict(
            steps=[
                dict(name="sources", executor=dict(kind="project_evidence")),
                *authors,
                dict(
                    name="scenarios",
                    needs=list(a.ROLES)[2:],
                    executor=dict(kind="prototype_scenario_batch"),
                ),
                *[
                    dict(
                        name=f"A-{i}",
                        needs=["scenarios"]
                        if i < 17
                        else ["scenarios", "A-13", "A-14", "A-15", "A-16"]
                        if i == 17
                        else ["scenarios", "A-17"],
                        executor=dict(kind="controlled_opinion", role=f"A-{i}"),
                    )
                    for i in range(13, 23)
                ],
            ],
            parallelism=4,
            retries=0,
            context_bytes=64000,
        )
    )


def provider_graph():
    dag = graph()
    for step in dag.steps:
        if step.name in a.ROLES:
            step.executor.prompt = "iftp2_provider"
        if step.name in {"A-03", "A-06"}:
            step.needs = []
        # Planning precedes staffing. Operations inform tariffs and capital needs.
        step.needs.extend({
            "A-08": ["A-06"],
            "A-07": ["A-06","A-08"],
            "A-09": ["A-06","A-08"],
            "A-10": ["A-06","A-08","A-09"],
            "A-11": ["A-09","A-10"],
            "A-12": ["A-06","A-07","A-08","A-09","A-10"],
        }.get(step.name, []))
    dag.seconds = 3000
    return dag


def launch(
    context,
    settings,
    pid,
    vid,
    key,
    data,
    *,
    parent=None,
    provider=False,
    revision=False,
    review_revision=False,
    upgrade=False,
    corrections=0,
    selection=None,
):
    from .workflow_api import Create, create, queue_run
    from .calculations import SCENARIO_NAMES
    from .markets import PROFILES

    conn, actor = context
    from .iftp_provider import available, pin

    if not (available(settings, actor) if provider else allowed(settings, actor)):
        raise HTTPException(403)
    selected = project(conn, pid, actor, lock=True)
    reuse_names = set((selection or {}).get("reuse", []))
    expanding = bool(selection and parent and not revision and not upgrade)
    signature = digest(dict(selection=selection,version=str(vid), data=data.model_dump(mode="json"), **({"corrections":corrections} if corrections else {})))
    prior = (
        conn.execute(
            text("SELECT id,state FROM workflows WHERE project_id=:p AND request_key=:k"),
            dict(p=pid, k=key),
        )
        .mappings()
        .first()
    )
    if prior:
        if (
            conn.execute(
                text(
                    "SELECT data->>'signature' FROM workflow_events WHERE workflow_id=:id AND event='PROJECT_ANALYSIS_CONTEXT'"
                ),
                dict(id=prior["id"]),
            ).scalar()
            != signature
        ):
            raise HTTPException(409)
        return dict(prior)
    if (
        (data.market not in PROFILES and not (provider and data.market=="general"))
        or corrections not in (0,2) or (corrections and (not provider or upgrade or revision))
        or set(data.responses) - a.ROLES.keys()
        or len(encode(data.model_dump(mode="json")).encode()) > 44000
    ):
        raise HTTPException(422)
    version = conn.execute(
        text(
            "SELECT name,description,project_revision FROM project_versions WHERE id=:v AND project_id=:p"
        ),
        dict(p=pid, v=vid),
    ).first()
    if not version:
        raise HTTPException(404)
    if not version.description.strip() or version.project_revision != selected["revision"]:
        raise HTTPException(409, "Description or version changed")
    snap = capture(conn, selected, actor, vid, settings)
    if provider:
        horizon = conn.execute(
            text(
                "select (date_trunc('month',created_at at time zone 'UTC')+interval '1 month')::date from projects where id=:p"
            ),
            dict(p=pid),
        ).scalar_one()
        snap.update(method=a.ECONOMIC_VERSION, horizon=horizon.isoformat())
        if parent and (revision or upgrade):
            previous_snapshot = stored(conn, parent)["snapshot"]
            if previous_snapshot.get("method",a.VERSION)==a.VERSION:
                # The explicit legacy 2.0 upgrade has no taxpayer declaration.
                snap.update(method=a.CALENDAR_VERSION)
            if previous_snapshot.get("method") in a.SEMANTIC_PROFILES:
                snap.update(method=previous_snapshot["method"], horizon=previous_snapshot["horizon"])
    previous = conn.execute(
        text("""SELECT e.data->'snapshot'->'iftp2' FROM workflows w JOIN workflow_events e ON w.id=e.workflow_id
        WHERE w.project_id=:p AND w.input_version=:v AND e.event='PROJECT_ANALYSIS_CONTEXT' AND e.data->'snapshot'->'iftp2' IS NOT NULL
        ORDER BY e.id DESC LIMIT 1"""),
        dict(p=pid, v=vid),
    ).scalar()
    replay = data.model_dump(mode="json")
    if provider:
        from .workflow_api import fixture_versions

        if not settings.browser_mock_ai and vid in fixture_versions(conn, pid):
            raise HTTPException(409)
        from .iftp_provider import PROMPT_VERSION

        snap.update(provider_path=True, manual_revision=revision and not review_revision and (not selection or len(selection["roles"])==19), financial_prompt=PROMPT_VERSION)
        if selection:
            snap["analysis_plan"] = dict(selection)
            if expanding:
                snap["analysis_plan"].pop("stale", None)
                snap["analysis_plan"]["refreshed"] = selection["stale"]
            if parent:
                prior_snap = stored(conn,parent)["snapshot"]
                for field in ("responses_by_role","estimate_requested","financial_clarification"):
                    if field in prior_snap:
                        snap[field] = prior_snap[field]
                if "scenarios" in reuse_names:
                    snap["calculated_by"] = prior_snap.get("calculated_by",str(parent))
        if not revision and not upgrade:
            if (not selection or "A-05" in selection["roles"] and "A-05" not in reuse_names) and snap["public_search"] and not settings.browser_mock_ai:
                from .research_api import Specification, create_job
                from .research_jobs import market_query
                # No project free text leaves the site. Fetcher applies its existing policies.
                query=market_query(snap["description"])
                if data.market in PROFILES:
                    query=PROFILES[data.market][1][:80]+" "+query
                spec = Specification(query=query[:200],
                                     category="business_plan", region="Россия",cache=True)
                try:
                    with conn.begin_nested():
                        job=create_job(conn,pid,uuid5(key,"market"),spec.model_dump(mode="json"))
                        snap["research_job"]=str(job["id"])
                except HTTPException as error:
                    if error.status_code!=429:
                        raise
                    snap["research_limit"]=True
            replay["declared"] = {}
            replay["responses"] = {}
    if previous and not provider:
        if previous["market"] != data.market or previous["declared"] != replay["declared"]:
            raise HTTPException(409, "New product declaration requires a new version")
        replay["pins"] = previous["pins"] | replay["pins"]
    from .auth import audit

    target = uuid4() if expanding and "scenarios" in selection["new_nodes"] else vid
    ids = []
    calculate = not selection or "scenarios" in selection["nodes"]
    for name in SCENARIO_NAMES if calculate else ():
        sid = conn.execute(
            text("SELECT scenario_id FROM version_scenarios WHERE version_id=:v AND name=:n"),
            dict(v=vid, n=name),
        ).scalar()
        if not sid:
            sid = conn.execute(
                text("SELECT id FROM project_scenarios WHERE project_id=:p AND name=:n"),
                dict(p=pid, n=name),
            ).scalar()
            if not sid:
                sid = uuid4()
                conn.execute(
                    text(
                        "INSERT INTO project_scenarios(id,project_id,name,description) VALUES(:s,:p,:n,'IFTP research')"
                    ),
                    dict(s=sid, p=pid, n=name),
                )
                audit(conn, "scenario.created", actor, "scenario", sid)
            if target == vid:
                target = uuid4()
        ids.append(str(sid))
    if target != vid:
        conn.execute(
            text("SELECT create_project_version(:p,:owner,:v)"), dict(p=pid, owner=actor, v=target)
        )
        audit(conn, "version.created", actor, "version", target)
    snap.update(
        calculation_version=str(target),
        iftp2=replay,
        product=version.name,
        case_ids=ids,
        calculate_prototype=calculate,
    )
    dag = provider_graph() if provider else graph()
    fixture = not provider or settings.browser_mock_ai
    if provider:
        if review_revision and not revision:
            raise HTTPException(409)
        if revision and not review_revision:
            dag.steps = [s for s in dag.steps if s.executor.kind != "controlled_opinion"]
        if selection:
            from .analysis_scope import restrict
            restrict(dag, selection)
        dag.max_ai_calls = 10 if review_revision else 0 if revision else 10 if upgrade else 19 + corrections
        if selection:
            dag.max_ai_calls = sum(s.name.startswith("A-") and s.name not in reuse_names for s in dag.steps) + corrections
        dag = Definition.model_validate(dag.model_dump())
        if not revision or review_revision:
            bindings = {
                s.name: pin(conn, s.name)
                for s in dag.steps
                if s.name.startswith("A-") and s.name not in reuse_names and (not (upgrade or review_revision) or s.name not in a.ROLES)
            }
            if expanding and set(bindings) != set(selection["new"]):
                raise HTTPException(409, "Изменился план дополнительных обращений.")
        if upgrade:
            prior = stored(conn, parent)["snapshot"]
            if (
                not prior.get("manual_revision")
                or prior.get("method") not in a.SEMANTIC_PROFILES
                or prior["calculation_version"] != str(vid)
            ):
                raise HTTPException(409)
            checked_inputs(
                conn, steps(conn, parent)["scenarios"]["result"]["scenarios"], pid, prior, parent
            )
            snap.update(
                calculated_by=str(parent), case_ids=prior["case_ids"], horizon=prior["horizon"]
            )
            dag.max_ai_calls = 10
    dag.parallelism = min(dag.parallelism, settings.workflow_provider_slots)
    rev = conn.execute(
        text("""INSERT INTO workflow_definitions
        SELECT :p,CAST(:name AS varchar),coalesce(max(version),0)+1,CAST(:graph AS jsonb)
        FROM workflow_definitions WHERE project_id=:p AND name=CAST(:name AS varchar) RETURNING version"""),
        dict(p=pid, name=NAME, graph=dag.model_dump_json()),
    ).scalar_one()
    ticket = create(pid, Create(name=NAME, version=rev, input_version=vid), key, context)
    event(
        conn,
        ticket["id"],
        "PROJECT_ANALYSIS_CONTEXT",
        actor=actor,
        data=dict(signature=signature, snapshot=snap, test_fixture=fixture),
    )
    if provider:
        if revision or upgrade or expanding:
            from .workflow_state import transition

            prior_meta = stored(conn, parent)
            if (
                not prior_meta["snapshot"].get("provider_path")
                or prior_meta["test_fixture"] != fixture
            ):
                raise HTTPException(409)
            old = steps(conn, parent)
            for name in (sorted(reuse_names) if selection else ("sources", *a.ROLES, *(["scenarios"] if upgrade else []))):
                if old[name]["state"] != "SUCCEEDED":
                    raise HTTPException(409)
                transition(conn, ticket["id"], name, "SUCCEEDED", result=old[name]["result"])
                event(conn, ticket["id"], "REUSED", name, data={"parent": str(parent)})
        if not revision or review_revision:
            event(
                conn,
                ticket["id"],
                "LIVE_COST_ACCEPTED",
                actor=actor,
                data=dict(
                    iftp_provider=True,
                    max_calls=dag.max_ai_calls,
                    universal=True, correction_calls=corrections,
                    bindings=bindings,
                    remaining_roles=[k for k in bindings if not upgrade or k not in a.ROLES],
                    test_fixture=fixture,
                ),
            )
    elif parent:
        reuse(conn, parent, ticket["id"], snap, dag)
    queue_run(conn, lock(conn, ticket["id"]), dag)
    event(conn, ticket["id"], "START", actor=actor)
    return dict(id=ticket["id"], state="QUEUED",version=target) if provider else dict(id=ticket["id"],state="QUEUED")


def author(env, cfg):
    from .workflow_executors import Blocked

    if env.row["name"] != NAME or not allowed(env.settings, env.row["owner_id"]):
        raise Blocked("REPLAY_FORBIDDEN")
    with env.engine.connect() as conn:
        record = stored(conn, env.row["id"])
    snap = record["snapshot"]
    replay = snap.get("iftp2")
    if not record.get("test_fixture") or not replay or cfg.role not in a.ROLES:
        raise Blocked("REPLAY_FORBIDDEN")
    started = time.perf_counter()
    request, profile = request_for(snap, env.inputs, cfg.role)
    profile["context_ms"] = round((time.perf_counter() - started) * 1000, 3)
    if env.settings.replay_delay_ms:
        time.sleep(env.settings.replay_delay_ms / 1000)
    profile["mock_ms"] = env.settings.replay_delay_ms
    response = replay["responses"].get(cfg.role)
    return dict(
        kind="saved_response",
        role=cfg.role,
        request_hash=digest(request),
        profile=profile,
        status="REPLAY" if response else "UNAVAILABLE",
        answer=response,
    )


def batch(env):
    from .workflow_executors import Blocked, calculation_result
    from .calculations import SCENARIO_NAMES

    row = env.row
    from .iftp_provider import available

    with env.engine.begin() as conn:
        record = stored(conn, row["id"])
        snap = record["snapshot"]
        provider = snap.get("provider_path")
        if not (
            available(env.settings, row["owner_id"])
            and record["test_fixture"] == env.settings.browser_mock_ai
            if provider
            else allowed(env.settings, row["owner_id"])
        ):
            raise Blocked("REPLAY_FORBIDDEN")
        raw = snap["iftp2"]
        target = UUID(snap["calculation_version"])
        slots = steps(conn, row["id"])
        responses = {role: slots[role]["result"]["answer"] for role in a.ROLES}
        if provider and not raw["declared"]:
            raw["declared"] = responses["A-03"]["offers"]
        try:
            parsed, conflicts = a.resolve(
                responses, raw["declared"], raw["pins"], raw["accept_hypotheses"]
            )
            data, _ = bundle(env.settings.research_bundle)
            payloads = [
                a.build(
                    data,
                    parsed,
                    case,
                    raw["pins"],
                    conflicts,
                    horizon=snap.get("horizon"),method=snap.get("method",a.VERSION),
                    live=not record["test_fixture"],
                )
                for case in a.CASES
            ]
        except ValueError as exc:
            return dict(
                kind="prototype_scenario_batch",
                technical_error="INSUFFICIENT_DATA",
                missing=getattr(exc, "missing", [str(exc)[:180]]),
                scenarios=[],
            )
        jobs = []
        for sid, payload in zip(snap["case_ids"], payloads, strict=True):
            info = dict(
                run=str(row["id"]),
                input_version=str(row["input_version"]),
                market=raw["market"],
                case=payload["case"],
                consent=raw["accept_hypotheses"],
                declared=raw["declared"],
                test_fixture=record["test_fixture"],
                request_hashes={role: slots[role]["result"]["request_hash"] for role in a.ROLES},
            )
            try:
                jobs.append(
                    start(
                        conn,
                        env.settings,
                        row["owner_id"],
                        row["project_id"],
                        target,
                        UUID(sid),
                        uuid5(env.token, sid),
                        a.CASE,
                        a.Mapped(data=payload),
                        info,
                    )
                )
            except HTTPException as error:
                if error.status_code != 429 or not snap.get("analysis_plan"):
                    raise
                # Roll back the batch and defer only the local calculation to the scheduler.
                from .workflow_executors import Waiting
                raise Waiting() from error
    scenarios = [
        dict(name=name, **calculation_result(env, j))
        for name, j in zip(SCENARIO_NAMES, jobs, strict=True)
    ]
    if provider:
        with env.engine.connect() as conn:
            checked_inputs(conn, scenarios, row["project_id"], snap, row["id"])
            if snap.get("method") in a.SEMANTIC_PROFILES:
                from .scenario_checks import assess
                for item in scenarios:
                    source=conn.execute(text("""select i.snapshot,r.trace->-1 as detail
                        from calculation_inputs i join calculation_results r on r.job_id=i.job_id
                        where i.job_id=:id"""),dict(id=item["id"])).one()
                    item["diagnostics"]=assess(env.settings,source.snapshot,source.detail,item["metrics"])
    return dict(
        kind="prototype_scenario_batch",
        version_id=str(target),
        scenarios=scenarios,
        conflicts=conflicts,
        applied=[
            dict(parameter=k, unit=o.price_unit, label=o.name, value=o.price, rationale=o.rationale)
            for k, o in parsed["A-10"].offers.items()
        ],
        technical_error="PARTIAL_METRICS"
        if not provider and any(s["state"] != "SUCCEEDED" for s in scenarios)
        else None,
    )


def request_for(snap, inputs, role):
    from .financial_agents import system_prompt

    replay = snap["iftp2"]
    raw = dict(
        product=snap["product"],
        description=snap["description"],
        market=replay["market"],
        declared=replay["declared"],
        pins=replay["pins"],
        inputs=inputs,
    )
    schema = a.ROLES[role].model_json_schema()
    base = system_prompt(role)
    old = (
        base
        + " Не назначай монетизацию по рынку. Сохрани заявленные источники. Объёмы трёх сценариев абсолютные. Источники цен без проверенного фрагмента — гипотезы."
    )
    extra = {
        "A-03": " Сохрани все заявленные источники независимо от отрасли.",
        "A-05": " Отдели прямых и косвенных конкурентов, поставщиков и альтернативы. Заголовок не подтверждает цену.",
        "A-07": " Приобретение возможно только в месяце 1. Другие даты не переноси.",
        "A-10": " Сохрани источники, абсолютный спрос по трём сценариям и включённые объёмы. Цены без проверенного фрагмента — гипотезы.",
    }
    context = {
        **raw,
        "pins": {k: v for k, v in raw["pins"].items() if k.startswith(role + ".")},
        "inputs": {k: v.get("answer") for k, v in inputs.items() if k != "sources" and v},
    }
    items = inputs.get("sources", {}).get("items", [])
    context["evidence"] = []
    for item in items:
        if item["id"] == "description":
            context["description_source"] = {k: v for k, v in item.items() if k != "text"}
            continue
        if item["kind"] == "research":
            from .project_analysis import market_item

            from .research_jobs import research_relation

            item = {
                **item,
                "relation": research_relation(snap["description"], item["source"], item["text"]),
            }
            category = market_item(item["source"], item["text"])["category"]
            item["category"]=category
            if category == "Зарплаты" and role not in ("A-05", "A-08", "A-09"):
                continue
            if category == "Инфраструктура" and role not in ("A-05", "A-07", "A-09", "A-10"):
                continue
        if item not in context["evidence"]:
            context["evidence"].append(item)
    system = base + extra.get(role, "")
    request = dict(context=context, system=system, schema=schema)

    def tokens(x):
        return len(re.findall(r"\w+|[^\w\s]", encode(x)))

    return request, dict(
        system_chars=len(system),
        context_chars=len(encode(context)),
        before=tokens(dict(context=raw, system=old, schema=schema)),
        after=tokens(request),
    )


def reuse(conn, parent, child, snap, dag):
    from .workflow_state import transition
    from .project_analysis import evidence

    old = steps(conn, parent)
    ready = {}
    event(conn, child, "CHECKPOINT", data={"parent": str(parent)})
    from graphlib import TopologicalSorter

    by_name = {s.name: s for s in dag.steps}
    for k in TopologicalSorter({s.name: s.needs for s in dag.steps}).static_order():
        step = by_name[k]
        if (
            k not in {"sources", *a.ROLES}
            or k not in old
            or old[k]["state"] != "SUCCEEDED"
            or not all(n in ready for n in step.needs)
        ):
            continue
        result = old[k]["result"] or {}
        if k == "sources":
            if result != {**evidence(snap), "research_state": None}:
                continue
        else:
            req, _ = request_for(snap, {n: ready[n] for n in step.needs}, k)
            if result.get("request_hash") != digest(req) or result.get("answer") != snap["iftp2"][
                "responses"
            ].get(k):
                continue
            try:
                a.ROLES[k].model_validate(result["answer"])
            except ValueError:
                continue
        transition(conn, child, k, "SUCCEEDED", result=result)
        event(conn, child, "REUSED", k)
        ready[k] = result


def complete_metrics(case, errors, months):
    from math import isfinite
    from .workflow_progress import outcome

    metrics = case.get("metrics") or {}
    if months != 60 or not {"NPV", "PI", "ROI", "FCF", "PP", "XIRR"} <= metrics.keys():
        return False
    extended="INV_XIRR" in metrics
    if extended and set(metrics)!=set(a.profile22.NAMES):
        return False
    for name, item in metrics.items():
        if not isinstance(item, dict) or "value" not in item:
            return False
        value = item["value"]
        if item.get("error"):
            if value is not None or name not in (("PP","XIRR","DPP","INV_XIRR","ROI","PI","INV_NPV") if extended else ("PP", "XIRR")):
                return False
        elif type(value) not in (int, float) or not isfinite(value):
            return False
        elif name in ("PP","DPP") and (not 1 <= value <= 60 or value != int(value)):
            return False
        elif name in ("XIRR","INV_XIRR") and value <= -1:
            return False
    view = outcome(case)
    missing = view["unavailable"]
    addresses = {k:"ОФР + ОДДС!D"+str(i) for i,k in enumerate(a.profile22.NAMES,53)}
    return (
        view["technical"] == "COMPLETED"
        and bool(missing) == (case["state"] == "PARTIAL")
        and isinstance(errors, list)
        and len(errors) == len(missing)
        and all(
            any(
                isinstance(e, dict) and e.get("address") == addresses[key] and e.get("code") == code
                for e in errors
            )
            for key, code in missing.items()
        )
    )


def finance_facts(months):
    """Only recorded ledger values. A profitable month is not payback."""
    rows = [m["ledger"] for m in months if "ledger" in m]
    if len(rows) != 60:
        return {}
    def first(k):
        return next((i for i,r in enumerate(rows,1) if r["net_sales"]>0 and r[k]>=0), None)
    return {**{k:round(sum(r[k] for r in rows),2)
               for k in ("profit","ebit","levies","change_cash","distribution","residual")},
            "profitable_months": sum(r["profit"]>0 for r in rows),
            "first_nonnegative_ebit_month": first("ebit"),
            "first_nonnegative_profit_month": first("profit")}


def checked_inputs(conn, cases, project, snap, run):
    from .workflow_executors import Blocked

    if len(cases) != 3 or len(set(snap["case_ids"])) != 3:
        raise Blocked("INVALID_CALCULATION")
    from .scenario_checks import commerce,cash_facts
    inputs = []
    for case, sid, label in zip(cases, snap["case_ids"], a.CASES, strict=True):
        row = conn.execute(
            text("""select i.snapshot,i.digest,j.state,r.metrics,r.errors,r.trace->-1->>'need' AS need,r.trace->-1->'months' AS ledger_rows,r.trace->-1->'sources' AS commercial,json_array_length(r.series) as months
              from calculation_jobs j join calculation_inputs i on i.job_id=j.id
              join calculation_results r on r.job_id=j.id where j.id=:j and j.project_id=:p and j.version_id=:v and j.scenario_id=:s"""),
            dict(j=case["id"], p=project, v=snap["calculation_version"], s=sid),
        ).first()
        if (
            not row
            or row.state != case["state"]
            or row.metrics != case["metrics"]
            or not complete_metrics(case, row.errors, row.months)
            or digest(row.snapshot) != row.digest
            or row.snapshot["workflow_provenance"]["run"] != snap.get("calculated_by", str(run))
            or row.snapshot["contract"] != snap.get("method", a.VERSION)
            or row.snapshot["synthetic_inputs"]["data"]["case"] != label
        ):
            raise Blocked("INVALID_CALCULATION")
        facts=finance_facts(getattr(row,"ledger_rows",None) or [])
        if getattr(row,"ledger_rows",None) and snap.get("method")==a.ECONOMIC_VERSION:
            from .review_evidence import recovery
            pay=recovery(row.ledger_rows,row.snapshot["synthetic_inputs"]["data"])
            facts["stable"]={k:v["stable"] for k,v in pay.items()}
        inputs.append(
            dict(
                row.snapshot["synthetic_inputs"]["data"],
                facts=facts,
                schedule=commerce(row.commercial) if getattr(row,"commercial",None) and snap.get("method")==a.ECONOMIC_VERSION else {},
                balances=cash_facts(row.ledger_rows) if getattr(row,"ledger_rows",None) and snap.get("method")==a.ECONOMIC_VERSION else {},
                funding_need=abs(float(row.need)) if row.need is not None else None,
            )
        )
    return inputs


def evaluate(env, cfg):
    """Controlled independent reads. No provider, edits or calculation of financial totals."""
    from .workflow_executors import Blocked
    from .independent_review import Opinion, system_prompt
    from .investment_analysis import validate_opinion, CODES, analyst_prompt

    started = time.perf_counter()
    if env.row["name"] != NAME:
        raise Blocked("REPLAY_FORBIDDEN")
    cases = (env.inputs.get("scenarios") or {}).get("scenarios", [])
    if len(cases) != 3:
        raise Blocked("INSUFFICIENT_DATA")
    role = cfg.role
    with env.engine.connect() as conn:
        meta = stored(conn, env.row["id"])
        provider = meta["snapshot"].get("provider_path")
        if not provider and (
            not allowed(env.settings, env.row["owner_id"])
            or not meta.get("test_fixture")
            or not meta["snapshot"].get("iftp2")
        ):
            raise Blocked("REPLAY_FORBIDDEN")
        inputs = checked_inputs(conn, cases, env.row["project_id"], meta["snapshot"], env.row["id"])
    raw = inputs[1]
    declared = meta["snapshot"]["iftp2"]["declared"]
    parsed, _ = a.resolve(
        raw["proposals"], declared or raw["proposals"]["A-03"]["offers"], raw["pins"], True
    )
    sales = parsed["A-10"].offers
    refs = [c["id"] for c in cases]
    npvs = [c["metrics"]["NPV"]["value"] for c in cases]
    context = dict(
        references=refs,
        metrics=[c["metrics"] for c in cases],
        inputs=raw["proposals"],
        review=env.inputs.get("A-17"),
    )
    if provider:
        from .iftp_provider import opinion

        context["actuals"] = [x["facts"] for x in inputs]
        context["recorded"] = [x.get("schedule",{}) for x in inputs]
        context["balances"] = [x.get("balances",{}) for x in inputs]
        context["funding_need_rub"] = [x["funding_need"] for x in inputs]
        context["method"] = raw.get("method", a.VERSION)
        if role in ("A-14","A-21") and context["method"] in a.SEMANTIC_PROFILES:
            # Older partial runs have no diagnostics. Reuse their verified job snapshots.
            for case in cases:
                if "diagnostics" not in case:
                    from .scenario_checks import assess
                    with env.engine.connect() as conn:
                        source=conn.execute(text("""select i.snapshot,r.trace->-1 as detail
                            from calculation_inputs i join calculation_results r on r.job_id=i.job_id
                            where i.job_id=:id"""),dict(id=case["id"])).one()
                    case["diagnostics"]=assess(env.settings,source.snapshot,source.detail,case["metrics"])
            context["formal_checks"]=[c["diagnostics"]["issues"] for c in cases]
            context["sensitivity"]=cases[1]["diagnostics"].get("sensitivity",[])
        context["description"] = meta["snapshot"]["description"]
        from .assumption_review import inspect as inspect_assumptions
        with env.engine.connect() as conn:
            from .review_evidence import restore,compare,coverage
            slots=steps(conn,env.row["id"])
            restore(conn,env.row,slots)
            notes = inspect_assumptions(
                raw["proposals"], raw["pins"], slots, description=context["description"]
            )
            if role>="A-17":
                context["incomplete_reviews"]={k:v for k,v in coverage(slots).items() if k<role and k<="A-17"}
        context["checks"] = list(notes["issues"])
        if role in ("A-15","A-16"):
            for k,v in notes["staffing"].items():
                context["checks"].append(k+": "+v)
        for k,v in notes["demand"].items():
            context["checks"].append(k+": "+v)
        if role >= "A-17":
            context["checks"].extend(v["issue"]+" "+v["effect"] for v in notes["findings"].values())
        if role=="A-13":
            from .assumption_review import citations
            context["checks"] = citations(notes["fields"]) + context["checks"]
        if context["recorded"][1]:
            context["checks"]=compare(raw["proposals"],context["recorded"][1],notes["demand"].get("base",""))+context["checks"]
        return opinion(env, role, context, raw["pins"])
    if role <= "A-17":
        if any(set(v["proposals"]["A-10"]["offers"]) != set(sales) for v in inputs):
            raise Blocked("INCOMPLETE_OFFERS")
        if role == "A-17":
            reviews = [env.inputs[f"A-{i}"]["opinion"] for i in range(13, 17)]
            context["reviews"] = reviews
            if any(r["verdict"] in ("CONFLICT", "REJECT") for r in reviews):
                raise Blocked("REVIEW_CONFLICT")
        message = {
            "A-13": f"У {sum(not k.startswith('A-10.') for k in raw['pins'])} закреплений вне продаж. Цены без внешнего подтверждения требуют сверки.",
            "A-14": f"Проверены единицы тарификации {len(sales)} источников и горизонт 60 месяцев.",
            "A-15": f"Состав источников во всех трёх вариантах совпадает. Запуск в месяце {parsed['A-06'].launch}.",
            "A-16": f"Источники с ценой ниже прямых затрат — {sum(a.below_cost(o.price, o.price_changes, o.direct, o.shares) for o in sales.values())}. Проверить покрытие постоянных затрат.",
            "A-17": "Четыре проверки выполнены. Подтвердите цены и прогноз объёмов до инвестиционного решения.",
        }[role]
        opinion = Opinion(
            verdict="CLARIFY" if role in ("A-13", "A-17") else "CLEAR", reason=message
        ).model_dump()
        system = system_prompt(role)
    else:
        if not context["review"]:
            raise Blocked("REVIEW_REQUIRED")
        available = role != "A-21" and None not in npvs
        opinion = validate_opinion(
            role,
            dict(
                status="OBSERVED" if available else "INSUFFICIENT_DATA",
                code=CODES[role][0] if available else None,
                references=refs if available else [],
            ),
            context,
        ).model_dump()
        message = {
            "A-18": "Базовый NPV отрицательный."
            if npvs[1] is not None and npvs[1] < 0
            else "Проверьте базовый NPV вместе с ограничениями.",
            "A-19": "Изменение знака NPV указывает на риск спроса."
            if available and min(npvs) < 0 < max(npvs)
            else "Оценки спроса предварительны.",
            "A-20": "Сравнение основано на трёх абсолютных прогнозах объёма.",
            "A-21": "Однофакторный эксперимент не проводился.",
            "A-22": "Сверьте объёмы с воронкой продаж и подтвердите тарифы. Инвестиционное решение преждевременно.",
        }[role]
        system = analyst_prompt(role)
    profile = dict(
        system_chars=len(system),
        context_chars=len(encode(context)),
        context_ms=round((time.perf_counter() - started) * 1000, 3),
        mock_ms=env.settings.replay_delay_ms,
    )
    time.sleep(env.settings.replay_delay_ms / 1000)
    return dict(
        kind="controlled_opinion",
        role=role,
        opinion=opinion,
        summary=message,
        references=refs,
        profile=profile,
        request_hash=digest(context),
    )
