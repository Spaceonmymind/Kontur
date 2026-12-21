"""Read persisted research versions and apply explicit, validated owner edits."""

import json
from uuid import uuid4, uuid5
from fastapi import HTTPException
from sqlalchemy import text
from . import agent_replay as ar, agent_inputs as a, markets
from .workflow_progress import read
from .workflow_state import steps, event, TERMINAL
from .finance_adapter import digest, bundle
from .auth import audit


def catalog(s, owner):
    if not ar.allowed(s, owner) or not s.replay_catalog:
        return {}
    return json.loads(s.replay_catalog.read_text())


def context(conn, p, v):
    return (
        conn.execute(
            text("""select w.*,coalesce((e.data->>'test_fixture')::boolean,true) as controlled,e.data->'snapshot' as snap from workflows w
    join workflow_events e on e.workflow_id=w.id and e.event='PROJECT_ANALYSIS_CONTEXT'
    where w.project_id=:p and e.data->'snapshot' ? 'iftp2' and
    (e.data#>>'{snapshot,calculation_version}'=:v or w.input_version::text=:v)
    order by w.created_at desc limit 1"""),
            dict(p=p, v=str(v)),
        )
        .mappings()
        .first()
    )


def saved(conn, p, row, workspace=None, settings=None):
    batch = steps(conn, row["id"]).get("scenarios",{}).get("result") or {}
    models = []
    for case in batch.get("scenarios", []):
        rec = conn.execute(
            text("""select r.series,r.trace,r.metrics,i.digest,j.scenario_id,i.snapshot from calculation_jobs j join
        calculation_inputs i on i.job_id=j.id join calculation_results r on r.job_id=j.id
        where j.project_id=:p and j.id=:j and j.version_id=:v"""),
            dict(p=p, j=case["id"], v=batch["version_id"]),
        ).one()
        if (
            rec.snapshot["workflow_provenance"]["run"]
            != row["snap"].get("calculated_by", str(row["id"]))
            or rec.metrics != case["metrics"]
            or rec.snapshot["contract"] != row["snap"].get("method", a.VERSION)
            or digest(rec.snapshot) != rec.digest
            or len(rec.series) != 60
        ):
            raise HTTPException(409)
        months = rec.trace[-1]["months"]
        from .agent_replay import finance_facts
        offers=rec.snapshot["synthetic_inputs"]["data"]["proposals"]["A-10"]["offers"]
        detail = dict(actuals=finance_facts(months),price_basis={k:o.get("price_basis") or "gross" for k,o in offers.items()})
        if settings and rec.snapshot["contract"] in a.SEMANTIC_PROFILES:
            from .scenario_checks import assess
            detail["diagnostics"]=case.get("diagnostics") or assess(settings,rec.snapshot,rec.trace[-1],rec.metrics)
        if workspace and rec.snapshot["contract"] in a.SEMANTIC_PROFILES:
            from .workspace_rows import project_rows

            data, sha = bundle(workspace)
            if sha == rec.snapshot["bundle"]:
                detail["workspace"] = project_rows(
                    data, rec.snapshot["synthetic_inputs"]["data"], rec.trace[-1]
                )
        if rec.snapshot["contract"]==a.ECONOMIC_VERSION:
            # Marginal increases in peak cash deficit. Never post these as receipts.
            need=0
            plan=[]
            for index,m in enumerate(months,1):
                target=max(0,-m["ledger"]["balance"])
                if target>need:
                    plan.append(dict(month=index,amount=target-need))
                    need=target
            detail["coverage_plan"]=plan
            from .scenario_checks import commerce,cash_facts
            detail["commercial"]={k:dict(facts,unit=offers[k]["unit"],lag=offers[k]["cash_lag"],period=offers[k]["interval"],recognition=offers[k]["recognition"]) for k,facts in commerce(rec.trace[-1]["sources"]).items()}
            from .review_evidence import recovery
            detail["payback"]=recovery(months,rec.snapshot["synthetic_inputs"]["data"])
            detail["balances"]=cash_facts(months)
        models.append(
            dict(
                name=case["name"],
                **detail,
                metrics=rec.metrics,
                funding_need=abs(rec.trace[-1]["need"]),
                job=case["id"],
                scenario=str(rec.scenario_id),
                months=[
                    dict(
                        month=t["period"],
                        profit=t["profit"],
                        net_sales=m["statement"]["9"],
                        expenses=m["statement"]["10"],
                        tax=m["statement"]["14"],
                        cash=t["cash"],
                        revenue=m["revenue"],
                        direct=m["direct"],
                        receipts=m["cash"],
                        payroll=m["statement"]["24"],
                        capex=m["statement"]["32"],
                    )
                    for t, m in zip(rec.series, months, strict=True)
                ],
            )
        )
    return models


def view(conn, s, actor, p, v):
    row = context(conn, p, v)
    version = conn.execute(
        text(
            "select name,description,version_number from project_versions where project_id=:p and id=:v"
        ),
        dict(p=p, v=v),
    ).one_or_none()
    if not version:
        raise HTTPException(404)
    lab = catalog(s, actor)
    market = (markets.lookup(conn, p, v) or {}).get("choice", {}).get("key")
    from .iftp_provider import available

    pilot = (
        available(s, actor)
        and conn.execute(
            text("select created_at>=to_timestamp(:cut) from projects where id=:p"),
            dict(p=p, cut=s.iftp_new_projects_from),
        ).scalar()
        and (
            not row
            or (row["snap"].get("provider_path", False) and row["controlled"] == s.browser_mock_ai)
        )
    )
    sample = lab.get(version.name)
    latest = conn.execute(
        text("select max(version_number) from project_versions where project_id=:p"), dict(p=p)
    ).scalar()
    data = dict(
        market=markets.PROFILES[market][0] if market in markets.PROFILES else "По описанию продукта",
        lab=bool(lab) or pilot,
        provider_path=pilot,
        paid=pilot and not s.browser_mock_ai,
        available=(pilot and (market in markets.PROFILES or not market))
        or bool(sample and sample["market"] == market),
        latest=latest == version.version_number,
    )
    if pilot:
        from .analysis_scope import initial, plan
        data["plan"] = (row["snap"].get("analysis_plan") if row else None) or plan(initial(conn,p))
    if not row:
        return data
    run = row["id"]
    snap = row["snap"]
    raw = snap["iftp2"]
    slots = steps(conn, run)
    from .review_evidence import restore,coverage,compare
    if pilot:
        restore(conn,row,slots)
    progress = read(conn, row)
    progress["coverage"]=coverage(slots)
    from .workflow_state import graph
    from .partial_answer import layers, fragments
    progress["layers"] = layers(graph(conn,row))
    progress["fragments"] = fragments(conn,run)
    if pilot:
        from .iftp_provider import resumable

        if any(step["reason"] == "INSUFFICIENT_DATA" for step in progress["steps"]):
            empty = set(
                conn.execute(
                    text("""select s.name from workflow_steps s
                join ai_calls a on a.id=s.token::text and a.workflow=:run
                join review_call_results r on r.call_id=a.id
                where s.workflow_id=:wid and a.project_key=:project and a.user_key=:owner
                and s.error='INSUFFICIENT_DATA' and trim(r.opinion->>'_validated_plan')='{}'"""),
                    dict(run=str(run), wid=run, project=str(p), owner=str(actor)),
                ).scalars()
            )
            for step in progress["steps"]:
                if step["name"] in empty:
                    step["reason"] = "EMPTY_PROPOSAL"
        from .partial_answer import recover
        recovered=recover(conn,row,slots)
        remaining = [name for name in resumable(conn,row) if name not in recovered]
        for stage in progress["steps"]:
            name=stage["name"]
            if name in recovered:
                stage.update(state="PARTIAL",reason="RECOVERED_RECEIPT",cut_basis=recovered[name]["cut_basis"])
                proposal=recovered[name]["answer"]
                from .partial_answer import direct_label
                lines=[f"{item['name']} · {item['price']} ₽ за единицу ({item['unit']}) · {direct_label(item)} · старт в месяце {item['start']}"
                       for item in proposal.get("offers",{}).values() if isinstance(item,dict)]
                progress["fragments"][name]=[dict(note=proposal["rationale"],lines=lines,missing=[])]
            elif stage["state"]=="WAITING_FOR_INPUT" and slots[name]["state"] in {"BLOCKED","FAILED","SUCCEEDED"}:
                stage["state"]="PARTIAL" if progress["fragments"].get(name) else "FAILED"

        if remaining and slots.get("scenarios",{}).get("state") == "SUCCEEDED":
            for step in progress["steps"]:
                if (
                    step["name"] == "scenarios"
                    and step["reason"] == "PARTIAL_METRICS"
                    and step["state"] == "PARTIAL"
                ):
                    step.update(state="SUCCEEDED", reason=None)
                    progress["completed"] += 1
        if (
            snap.get("manual_revision")
            and len(snap.get("analysis_plan",{}).get("roles",[])) in (0,19)
            and snap.get("method") in a.SEMANTIC_PROFILES
            and row["state"] in TERMINAL
            and slots.get("scenarios",{}).get("state") == "SUCCEEDED"
            and len(progress["scenarios"]) == 3
            and all(c["technical"] == "COMPLETED" for c in progress["scenarios"])
        ):
            remaining = [f"A-{i}" for i in range(13, 23)]
        progress["explanations"]=dict(conn.execute(text("""select step,data->>'explanation'
            from workflow_events where workflow_id=:id and event='PROPOSAL_REJECTED' order by id"""),dict(id=run)).all())
        for key in recovered:
            progress["explanations"].pop(key,None)
        progress["can_resume_saved"] = bool(remaining or recovered)
        progress["remaining_calls"] = len(remaining)
        from .analysis_interaction import pending
        forms=pending(conn,row,slots)
        progress["questions"]={k:{i:v for i,v in form.items() if i!="fragment"} for k,form in forms.items() if k in remaining}
        from .analysis_interaction import expert_forms,affected,needs_russian_recovery
        from .iftp_provider import held_roles, replacement_options
        progress["new_attempts"] = replacement_options(conn, row, slots)
        dag=graph(conn,row)
        held=held_roles(conn,row,slots)
        restoring = bool(remaining) and needs_russian_recovery(row, slots)
        data["can_restore_ru"] = restoring
        if restoring:
            progress["remaining_calls"] -= 1
        progress["retry_roles"] = [] if restoring else list(recovered)+remaining
        batch = slots.get("scenarios",{}).get("result") or {}
        inputs = {step.name: step.needs for step in dag.steps}
        no_inputs = bool(batch.get("missing")) and not batch.get("scenarios")
        if held is not None and slots.get("scenarios",{}).get("state")=="SUCCEEDED":
            for k,form in expert_forms(row,slots).items():
                changed=affected(dag,k)
                if not held & changed:
                    progress["questions"][k]=dict(form,calls=len(changed))
        if held is not None and row["state"] in TERMINAL and not snap.get("manual_revision") and slots.get("scenarios",{}).get("state")=="SUCCEEDED":
            progress["supplements"]={k:len(affected(dag,k)) for k in progress["coverage"]
                if not held & affected(dag,k) and k not in progress["questions"]}
        progress["draft_scope"]=str(actor)
        for stage in progress["steps"]:
            k=stage["name"]
            if k in progress["questions"] and k in forms:
                stage.update(state="CLARIFICATION_REQUIRED",reason=None)
                progress["explanations"].pop(k,None)
                if "question" in forms[k]["fragment"]["fields"]:
                    progress["fragments"].pop(k,None)
            elif no_inputs and k == "scenarios":
                stage.update(state="DEPENDENCY_BLOCKED", reason=None)
            elif (slots[k]["state"] == "BLOCKED" and slots[k]["error"] in (None, "INSUFFICIENT_DATA")
                  and not progress["fragments"].get(k)
                  and any(slots[d]["state"] != "SUCCEEDED" or (d == "scenarios" and no_inputs)
                          for d in inputs[k])):
                stage.update(state="DEPENDENCY_BLOCKED", reason=None)
            elif stage["reason"]=="AWAITING_APPROVAL":
                ready = not no_inputs and all(slots[d]["state"] == "SUCCEEDED" for d in inputs[k])
                stage.update(state="AWAITING_APPROVAL" if ready else "DEPENDENCY_BLOCKED", reason=None)
    models = saved(conn, p, row, s.research_bundle, s)
    proposals = {
        k: (slots[k]["result"] or {}).get("answer")
        for k in a.ROLES
        if k in slots and (slots[k]["result"] or {}).get("answer")
    }
    if pilot:
        proposals.update({k:v["answer"] for k,v in recovered.items()})
    if (not models and snap.get("method")==a.ECONOMIC_VERSION and proposals.get("A-11")
        and proposals["A-11"].get("jurisdiction")!="RU"):
        data["local_tax_unavailable"]=True
        data["commercial_only"]=[]
        if set(a.ROLES)<=proposals.keys():
            try:
                parsed,_=a.resolve(proposals,raw["declared"],raw["pins"],True)
                plan=parsed["A-06"]
                if "A-06.first" not in raw["pins"]:
                    plan=plan.model_copy(update={"first":a.date.fromisoformat(snap["horizon"])})
                for case in a.CASES:
                    sources,terms=a.commercial_inputs(plan,parsed["A-10"],case,raw["pins"],True,snap["horizon"])
                    schedule=a.commercial_plan(plan.first,sources,terms=terms)
                    data["commercial_only"].append({k:sum(m[k] for src in schedule.values()
                        for m in src["months"])/100 for k in ("revenue","direct","cash")})
            except ValueError:
                data["commercial_only"]=[]
    if pilot and not models and snap.get("analysis_plan") and "scenarios" not in slots:
        from .partial_finance import project as sections
        valid = {k:v for k,v in proposals.items() if slots[k]["state"]=="SUCCEEDED"}
        try:
            values,data["sections"]=sections(valid,raw["pins"],snap["horizon"])
            proposals.update(values)
        except (ValueError,TypeError,KeyError,OverflowError):
            data["section_error"]="Не удалось согласовать параметры разделов. Проверьте сроки и единицы."
    if models:
        parsed, _ = a.resolve(proposals, raw["declared"], raw["pins"], True)
        proposals = {k: b.model_dump(mode="json") for k, b in parsed.items()}
        if snap.get("horizon") and "A-06.first" not in raw["pins"]:
            proposals["A-06"]["first"] = snap["horizon"]
    messages = (
        conn.execute(
            text("""select data from workflow_events where workflow_id=:id
        and event='RESEARCH_QUESTION' order by id"""),
            dict(id=run),
        )
        .scalars()
        .all()
    )
    from .assumption_review import inspect as inspect_assumptions
    data["market"] = markets.PROFILES.get(raw["market"], ("По описанию продукта",))[0]
    from .report_language import presentation
    data["reading"]=presentation(slots,proposals)
    from .research_jobs import research_relation
    material=(slots.get("sources",{}).get("result") or {}).get("items",[])
    data["citations"]=[]
    for item in [*snap.get("research",[]),*(x for x in material if x.get("kind")=="research")]:
        url=item.get("url") or item.get("source","")
        quote=item.get("quote") or item.get("text","")
        if not isinstance(url,str) or not url.startswith(("https://","http://")):
            continue
        if not any(x["url"]==url and x["quote"]==quote for x in data["citations"]):
            data["citations"].append(dict(url=url,quote=quote,date=item.get("retrieved_at"),
                relation=research_relation(snap["description"],url,quote)))
    if models:
        data["assumptions"] = inspect_assumptions(proposals,raw["pins"],slots,description=snap.get("description") or "")
        from .report_language import prose, readings, reconcile_commentary
        for role,content in data["reading"].items():
            if "A-13"<=role<="A-22":
                data["reading"][role]=reconcile_commentary(content,models)
        corrections = readings([v["rationale"] for v in proposals.values()] + [
            s["result"]["summary"] for s in slots.values() if (s["result"] or {}).get("summary")
        ])
        from .user_terms import allocation
        data["capital_correction"]=allocation(snap,proposals["A-12"])
        notes = data["assumptions"]
        for case,model in zip(a.CASES,models):
            if model.get("commercial"):
                model["consistency"]=compare(proposals,model["commercial"],notes["demand"].get(case,""))
        for finding in notes["findings"].values():
            for field, value in finding.items():
                if isinstance(value, str):
                    finding[field] = prose(value, corrections)
        for group in ("study", "demand", "staffing"):
            notes[group] = {k:prose(v, corrections) for k,v in notes[group].items()}
        for detail in notes["fields"].values():
            if detail.get("basis"):
                detail["basis"] = prose(detail["basis"], corrections)
    return dict(
        **data,
        method=snap.get("method", a.VERSION),
        id=run,
        chat_mode=(
            "mock"
            if s.environment == "test" and s.browser_mock_ai
            else "live"
            if not row.get("controlled", True)
            else "unavailable"
        )
        if s.live_ai_pilot_budget_rub is not None and str(actor) == s.research_owner
        else "unavailable",
        progress=progress,
        models=models,
        proposals=proposals,
        version=snap["calculation_version"],
        pins=list(raw["pins"]),
        messages=messages,
        assessments={
            k: opinion.get("verdict") or opinion.get("status")
            for k, r in slots.items()
            if isinstance(opinion := (r["result"] or {}).get("opinion"), dict)
            and (r["result"] or {}).get("kind") in {"controlled_opinion", "provider_opinion"}
        },
        opinions={
            k: r["result"]["summary"]
            for k, r in slots.items()
            if (r["result"] or {}).get("kind") in {"controlled_opinion", "provider_opinion"}
        },
    )


def edit(conn, s, actor, p, v, data):
    from .iftp_provider import available

    if not catalog(s, actor) and not available(s, actor):
        raise HTTPException(403)
    ar.project(conn, p, actor, lock=True)
    row = context(conn, p, v)
    if not row or row["id"] != data.run or row["state"] not in TERMINAL:
        raise HTTPException(409)
    key = uuid5(row["id"], "edit:" + digest(data.changes))
    prior = conn.execute(
        text("select id,input_version from workflows where project_id=:p and request_key=:k"),
        dict(p=p, k=key),
    ).first()
    if prior:
        return dict(id=prior.id, version=prior.input_version)
    current = conn.execute(
        text(
            "select id from project_versions where project_id=:p order by version_number desc limit 1"
        ),
        dict(p=p),
    ).scalar_one()
    plan=row["snap"].get("analysis_plan")
    subset=plan and len(plan["roles"])<19
    partial=subset and "scenarios" not in plan["nodes"]
    if subset and (row["state"]!="SUCCEEDED" or getattr(data,"review_after_edit",False)):
        raise HTTPException(409)
    if current != v or (not partial and not saved(conn, p, row)):
        raise HTTPException(409)
    raw = row["snap"]["iftp2"]
    provider = row["snap"].get("provider_path", False)
    if provider:
        if not available(s, actor) or row["controlled"] != s.browser_mock_ai:
            raise HTTPException(403)
        items = steps(conn, row["id"])
        raw["responses"] = {role: items[role]["result"]["answer"] for role in a.ROLES if role in items}
        raw["declared"] = raw["responses"].get("A-03",{}).get("offers",{})
    raw["pins"].update(data.changes)
    try:
        for path in data.changes:
            if row["snap"].get("method")==a.ECONOMIC_VERSION and a.optional_pin(raw["responses"],path):
                continue
            cursor = raw["responses"]
            for keypart in path.split("."):
                cursor = cursor[int(keypart) if isinstance(cursor, list) else keypart]
            if type(cursor) not in (int, float) and not path.endswith((".regime", ".first", ".price_basis")):
                raise ValueError()
            if path.endswith(".purchase"):
                raise ValueError()
        if partial:
            from .partial_finance import project as sections
            sections(raw["responses"],raw["pins"],row["snap"]["horizon"])
        else:
            parsed, conflicts = a.resolve(raw["responses"], raw["declared"], raw["pins"], True)
            source = bundle(s.research_bundle)[0]
        for case in (() if partial else a.CASES):
            a.build(
                source, parsed, case, raw["pins"], conflicts, horizon=row["snap"].get("horizon"),method=row["snap"].get("method",a.VERSION)
            )
    except (ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise HTTPException(422, "Incompatible economics or calendar") from None
    target = uuid4()
    conn.execute(
        text("select create_project_version(:p,:owner,:v)"), dict(p=p, owner=actor, v=target)
    )
    audit(conn, "version.created", actor, "version", target)
    selection=None
    if subset:
        from .analysis_scope import plan as make_plan, Intent
        from .analysis_interaction import affected
        from .workflow_state import graph
        dag=graph(conn,row)
        selection=make_plan(Intent(mode="selective",blocks=[k for k in plan["included"]
            if k not in ("review","investment","risks","advice","sensitivity")]))
        selection["reuse"]=[k for k in selection["nodes"] if k!="scenarios"]
        if partial:
            dirty={k.split(".")[0] for k in data.changes}
            selection["stale"]=sorted(set(plan.get("stale",[])) | (set.union(*(affected(dag,r) for r in dirty))-dirty))
    ticket = ar.launch(
        (conn, actor),
        s,
        p,
        target,
        key,
        a.ProviderRequest.model_validate(raw) if partial else a.RequestData.model_validate(raw),
        selection=selection,
        provider=provider,
        revision=provider,
        review_revision=provider and getattr(data,"review_after_edit",False),
        parent=row["id"] if provider else None,
    )
    return dict(id=ticket["id"], version=target)


def ask(conn, s, actor, p, v, data, key):
    if not catalog(s, actor):
        raise HTTPException(403)
    ar.project(conn, p, actor, lock=True)
    row = context(conn, p, v)
    if not row or row["id"] != data.run:
        raise HTTPException(409)
    state = view(conn, s, actor, p, v)
    for m in state["messages"]:
        if m["key"] == str(key):
            return m
    if not state["models"]:
        raise HTTPException(409)
    case = state["models"][data.index]

    def rub(n):
        return f"{n:,.0f} ₽".replace(",", " ") if n is not None else "нет данных"

    q = data.question.lower()
    snap = row["snap"]
    turn = dict(
        project=snap["description"],
        market=state["market"],
        version=state["version"],
        economics=state["proposals"],
        scenarios=[(x["name"], x["metrics"]) for x in state["models"]],
        pins=state["pins"],
        sources=snap["research"],
        answers=snap["answers"],
        previous=state["messages"][-3:],
    )
    offers = turn["economics"]["A-10"]["offers"]
    names = {
        "subscription": "Подписка",
        "documents": "Обработка документов",
        "integrations": "Интеграции",
        "license": "Корпоративные лицензии",
        "tasks": "Задачи",
        "deployment": "Внедрение",
        "dataset": "Наборы данных",
        "requests": "Запросы",
    }
    prefix = turn["market"] + " · " + case["name"] + ". "

    if any(w in q for w in ("срав", "различ", "отлич", "сценар")):
        answer = (
            "NPV по вариантам. "
            + " · ".join(
                m["name"] + " " + rub(m["metrics"]["NPV"]["value"]) for m in state["models"]
            )
            + ". Сравните объёмы продаж по каждому тарифу."
        )
    elif any(w in q for w in ("цен", "источник", "тариф", "предпос", "откуда")):
        answer = "Тарифы по источникам. " + " · ".join(
            names.get(k, o["name"])
            + " "
            + rub(o["price"])
            + "".join(f" · с мес. {m} — {rub(v)}" for m, v in sorted(o.get("price_changes", {}).items(), key=lambda p: int(p[0])))
            + (
                " (закреплено)"
                if f"A-10.offers.{k}.price" in state["pins"]
                else " (тестовая гипотеза)"
            )
            for k, o in offers.items()
        )
    else:
        metrics = case["metrics"]
        answer = (
            "NPV " + rub(metrics["NPV"]["value"]) + ", FCF " + rub(metrics["FCF"]["value"]) + ". "
        )
        if metrics["PP"]["error"] == "NO_SOLUTION":
            answer += "За 60 месяцев окупаемость не достигнута. "
        answer += "Проверьте объёмы продаж и прямые затраты. Сопоставьте поступления и расходы на команду в ОДДС."
    if any(w in q for w in ("рынок", "исслед", "источник")):
        answer += f" Фрагментов исследования: {len(turn['sources'])}. Рыночное подтверждение цен не установлено."
    msg = dict(
        key=str(key),
        context_digest=digest(turn),
        question=data.question,
        answer=prefix + answer,
        scenario=case["name"],
    )
    event(conn, row["id"], "RESEARCH_QUESTION", actor=actor, data=msg)
    return msg
