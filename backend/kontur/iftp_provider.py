"""Version-pinned Polza calls for the existing IFTP author and opinion steps."""

from sqlalchemy import text
from . import agent_inputs as a, workflow_live
from .ai_registry import Prompt, RolePolicy
from .ai_execution import selected
from .finance_adapter import encode, digest
from .pilot_policy import policy
from .calculation_service import enabled
from .project_analysis import stored
from .independent_review import Opinion
from . import investment_analysis as investment
from .workflow_executors import Blocked
from .ai_gateway import CircuitOpen
from . import assumption_review as research
from .analysis_brief import system as system_for, wire, compact, change_points


def available(s, owner):
    if getattr(s, "environment", None) == "production":
        return bool(owner and s.live_ai_pilot_budget_rub and s.workflow_enabled)
    return (
        getattr(s, "iftp_provider_enabled", False)
        and enabled(s)
        and str(owner) == s.research_owner
        and s.research_experiments_enabled
        and not s.replay_catalog
        and not s.reference_fixtures_enabled
        and s.live_ai_pilot_budget_rub is not None
    )


FINANCE_ROLES = frozenset(a.ROLES) - {"A-03", "A-05"}
PROMPT_VERSION = "17"
GUIDE = {
    "A-06": "first — начало горизонта, launch — месяц продаж от 1 до 60. Различай идею, разработку, прототип, MVP, действующий продукт и масштабирование. В stages только оставшаяся подготовка до продаж. Для готового продукта допустим пустой список, при launch=1 обязательно []. Сумма months строго меньше launch, launch до 60 включительно.",
    "A-07": "Учитывай только собственные капитальные активы со сроком службы. purchase=1. При полностью арендованной инфраструктуре допустим assets без позиций с объяснением. Аренду не капитализируй.",
    "A-08": "Предложи минимально обоснованный состав команды. net_rub_month — оклад на человека в месяц на руки. people с месяца 1 по точкам изменения численности, включая ноль до найма.",
    "A-09": "Отдели фиксированные расходы от затрат на единицу. Учитывай суффиксы month, quarter, year. Не включай повторно ФОТ, CAPEX, переменный API. Нули только для неприменимых статей с объяснением.",
    "A-10": "Ключи и kind из A-03. start≥launch, volumes со start до вычета пакета. price_unit и cost_unit = RUB/ плюс unit. Уникальные obligation. Для сверхлимита package = ключ подписки, одинаковый segment, included = лимит на подписку. Для остальных package=null и included=0.",
    "A-11": "Предложи один предварительный режим из перечисления и обоснуй условия применимости. Не утверждай налоговую квалификацию.",
    "A-12": "Предложи условия финансирования как оценку, не как заключённый договор. Различай ставку кредита и дисконтирования. Не рассчитывай потребность из будущего NPV.",
}


def financial_request(req, snap, role):
    context = req["context"]
    context["accept_hypotheses"] = snap["iftp2"].get("accept_hypotheses") is True
    if not context["accept_hypotheses"]:
        raise Blocked("HYPOTHESES_NOT_ACCEPTED")
    context["clarification"] = snap.get("financial_clarification", "")
    # Keep the offer keys, not other agents' uncertainty instructions or duplicated citations.
    parents = context["inputs"]
    context["inputs"] = (
        {"A-03": {"offers": parents["A-03"]["offers"]}} if parents.get("A-03") else {}
    )
    if parents.get("A-06"):
        context["inputs"]["A-06"] = {"launch": parents["A-06"]["launch"]}
    for key in ("A-07","A-08","A-09","A-10"):
        if not parents.get(key) or role=="A-10":
            continue
        parent=parents[key]
        if key=="A-08":
            context["team"]={k:[x["title"],x["net_rub_month"],x["people"]] for k,x in parent["positions"].items()}
        elif key=="A-07":
            context["assets"]=parent["assets"]
        elif key=="A-09":
            context["costs"]={k:v for k,v in parent.items() if isinstance(v,int)}
        elif key=="A-10":
            context["sales"]={k:{field:o[field] for field in ("start","price","unit","direct","interval","cash_lag","recognition","kind","price_changes","price_basis","monthly_churn","shares") if field in o}
                for k,o in parent["offers"].items()}
            for k,offer in parent["offers"].items():
                context["sales"][k]["base"]={m:counts["base"] for m,counts in offer["volumes"].items()}
    req["system"] = GUIDE[role]
    from .user_terms import plan_terms,own_contribution
    if role=="A-06":
        _,launch=plan_terms(snap)
        if launch:
            context["owner_launch"]=launch
            req["system"]+=" Сохрани owner_launch, уточнение имеет приоритет над описанием."
    if role=="A-12":
        own=own_contribution(snap)
        if own:
            context["owner_contribution"]=dict(equity_rub=own[0],equity_month=own[1])
        req["system"]+=" Собственные средства только в equity_rub и equity_month. investment — только отдельные внешние инвестиции, draw — кредит. Не дублируй взнос."
    if snap.get("method")==a.ECONOMIC_VERSION:
        if role=="A-10":
            offer = req["schema"]["$defs"]["Offer"]
            offer["required"].append("price_basis")
            offer["properties"]["price_basis"]={"type":"string","enum":["gross","net"]}
        if role == "A-11":
            req["schema"]["properties"].pop("jurisdiction", None)
        req["system"] += {
            "A-11":" Юрисдикция РФ задана платформой. Сопоставь режим с доходами, расходами и ограничениями проекта. Льготы не предполагай. Для новой компании без прошлых оборотов previous_income=0.",
            "A-12":" Дай обоснованную оценку discount в долях. Без источников equity_rub=0, equity_month=1, interest=0, other_flows=none, графики пустые. Без условий инвестора пропусти investor_discount. Не покрывай дефицит автоматически. Сохрани заданные месяцы и суммы притока инвестиций investment, выдачи займа draw, погашения repayment, выплат distribution. Это словари месяц:рубли. Без основания оставь их пустыми. Не выдумывай цену выхода. Не допускай погашения до выдачи.",
            "A-08":" salaries — необязательные замены чистого оклада в конкретных месяцах.",
            "A-10":" price_basis: gross с НДС, net без НДС. unit — единица спроса. В каждом offer direct — фиксированные ₽ за продажу, shares — выплаты от цены тарифа, например {\"автор\":0.4}. Не дублируй их в direct, OPEX или других offers. Не приписывай гипотезы пользователю.",
        }.get(role,"")
    if snap.get("method") in a.SEMANTIC_PROFILES:
        context["first"] = snap["iftp2"].get("pins", {}).get("A-06.first", snap["horizon"])
        if role == "A-10":
            req["system"] += (
                " Подписки и лицензии — действующие клиенты, цена и прямые затраты за срок recognition (месяцы), interval делит срок без остатка. Для других услуг interval=1. cash_lag от счёта, неотрицательный. Включённый расход уже в себестоимости пакета."
            )
    return req


def validate_author(role, value):
    if not value:
        raise Blocked("EMPTY_PROPOSAL")
    if set(value) == {"question"}:
        raise Blocked("INSUFFICIENT_DATA")
    try:
        return a.ROLES[role].model_validate(value).model_dump(mode="json")
    except ValueError:
        raise Blocked("INVALID_PROPOSAL") from None


def role_policy(role):
    return policy(
        {
            "A-10": 12288,
            "A-09": 8192,
            "A-08": 8192,
            "A-05": 8192,
            "A-07": 6144,
            **{f"A-{n}": 6144 for n in range(13,18)},
            "A-03": 3072,
            "A-06": 3072,
            "A-11": 3072,
            "A-12": 3072,
            **{f"A-{n}": 3072 for n in range(18,23)},
        }.get(role, 4096), role
    )


def pin(conn, role):
    conn.execute(text("select pg_advisory_xact_lock(803111)"))
    prompt = Prompt(
        id="iftp2_" + role.replace("-", "_"),
        role=role,
        version=PROMPT_VERSION,
        purpose="IFTP-2.0-research",
        inputs={},
        system=system_for(role),
    )
    revisions = []
    for kind, name, obj in [
        (
            "role",
            role,
            role_policy(role),
        ),
        ("prompt", prompt.id, prompt.model_dump(mode="json")),
    ]:
        params = dict(k=kind, n=name, b=encode(obj))
        rev = conn.execute(
            text(
                "select max(version) from ai_configuration where kind=:k and name=:n and body=cast(:b as jsonb)"
            ),
            params,
        ).scalar()
        if not rev:
            rev = conn.execute(
                text("""insert into ai_configuration(kind,name,version,body)
            select cast(:k as varchar),cast(:n as varchar),coalesce(max(version),0)+1,cast(:b as jsonb)
            from ai_configuration where kind=:k and name=:n returning version"""),
                params,
            ).scalar_one()
        revisions.append(rev)
    return [prompt.id, *revisions]


def ask(env, role, context, instruction, schema, *, correction=None):
    from . import partial_answer as partial

    row = env.row
    previous = None
    with env.engine.connect() as conn:
        if correction or (workflow_live.consent(conn, row["id"]) or {}).get("resume_only"):
            previous = conn.execute(
                text("""select data from workflow_events where workflow_id=:id
                and step=:role and event='ANSWER_FRAGMENT' order by id desc limit 1"""),
                dict(id=row["id"], role=role),
            ).scalar()
            if previous:
                previous["fields"]=partial.operands(previous["fields"])
            if previous and previous["fields"] and previous["missing"]:
                keep = previous["fields"]
                if role=="A-06":
                    from .user_terms import prepare_plan
                    prepare_plan(keep,stored(conn,row["id"])["snapshot"])
                instruction = (
                    "Верни только недостающие или ошибочные поля JSON по исходным типам. "
                    "Для вложенного пути верни объект с указанным ключом. Для массивов верни только продолжение. Не повторяй готовые позиции. "
                    "Поля: " + ", ".join(previous["missing"])
                )
                context = dict(
                    context,
                    retained={
                        k: list(v) if isinstance(v, dict) else v
                        for k, v in keep.items()
                        if k in ("offers", "launch", "first", "positions", "assets")
                    },
                )

        meta = stored(conn, row["id"])
        answers=meta["snapshot"].get("responses_by_role",{}).get(role,{})
        if meta["snapshot"].get("supplement_role")==role:
            instruction+=" Заверши проверку кратко по переданным фактам. Отдели вывод от ограничений."
        if answers:
            context=dict(context,user_inputs=answers)
        if role in meta["snapshot"].get("estimate_requested",[]):
            instruction+=" Используй обоснованные предварительные оценки, отметь их источник и неопределённость."
        ticket = workflow_live.consent(conn, row["id"])
        if (
            not available(env.settings, row["owner_id"])
            or not ticket
            or not meta["snapshot"].get("provider_path")
            or ticket["test_fixture"] != meta["test_fixture"]
            or role not in ticket["bindings"]
            or role not in ticket.get("remaining_roles", ticket["bindings"])
        ):
            raise Blocked("LIVE_CONSENT_REQUIRED")
        name, rev, pr = ticket["bindings"][role]
        config = RolePolicy.model_validate(selected(conn, "role", role, rev)[1])
        packet = wire(role,instruction,schema,context,config.context_chars)
        message = encode(packet)
        env.request_profile = dict(context_chars=len(encode(packet["context"])),schema_chars=len(encode(packet["schema"])),
            instruction_chars=len(instruction), message_chars=len(message), omitted_checks=packet["context"].get("omitted_checks",0))
        sent = packet["context"]
        env.request_profile.update(
            provided_checks=len(sent.get("checks", [])),
            missing_reviews=len(sent.get("unavailable", [])) if role == "A-17" else 0,
            context_limit=config.context_chars,
            incomplete_context=bool(sent.get("not_in_context") or sent.get("market_notes_incomplete")
                                    or sent.get("evidence_incomplete") or sent.get("evidence_claims_incomplete")
                                    or sent.get("reviews_incomplete")),
        )
        if len(message) > config.context_chars:
            from .workflow_state import event
            with env.engine.begin() as store:
                event(store,row["id"],"CONTEXT_REJECTED",role,data={**env.request_profile,"limit":config.context_chars})
            raise Blocked("CONTEXT_LIMIT")
        with workflow_live.execution(conn, env, config, None, preserve_review=True) as gateway:
            try:
                result = gateway.invoke(
                    role=role,
                    prompt_id=name,
                    message=message,
                    key=str(correction or env.token),
                    project=str(row["project_id"]),
                    user=str(row["owner_id"]),
                    workflow=str(row["id"]),
                    policy_version=rev,
                    prompt_version=pr,
                )
            except ValueError as exc:
                if "budget exhausted" in str(exc):
                    raise Blocked("BUDGET_EXHAUSTED") from None
                raise
    if result["status"] != "SUCCEEDED":
        raise Blocked("AI_" + result["status"])
    if result.get("finish")=="length":
        env.request_profile["cut"]=True
    value = result["result"]
    opened, note = set(), ""
    if isinstance(value, str):
        value, opened, note = partial.decode(value)
    if not isinstance(value, dict):
        value = {}
    if previous and previous["missing"]:
        patch_keys = set(value)
        value = partial.merge(previous["fields"], value, previous["missing"])
        opened.update(
            k for k in previous["missing"] if k in previous["fields"] and k not in patch_keys
        )
    if role=="A-06" and value:
        from .user_terms import prepare_plan
        prepare_plan(value,meta["snapshot"])
    questions=value.pop("questions",[])
    question=value.pop("question",None)
    value.update({k:v for k,v in answers.items() if k!="context"})
    if role=="A-12" and meta["snapshot"].get("method")==a.ECONOMIC_VERSION and not opened and result.get("finish")!="length":
        from .analysis_interaction import preliminary
        value=preliminary(value,meta["snapshot"],question,questions)
    good, missing = partial.split(role, value, opened, env.inputs)
    if missing and (questions or question):
        partial.record(env,role,good,missing,note,questions=questions,question=question)
        raise Blocked("CLARIFICATION_REQUIRED")
    if missing or note or result.get("finish") == "length":
        partial.record(env, role, good, missing, note)
    if missing and (value or note or opened):
        raise Blocked("INSUFFICIENT_DATA")
    return value


def author(env, cfg):
    from .agent_replay import request_for

    with env.engine.connect() as conn:
        snap = stored(conn, env.row["id"])["snapshot"]
    if cfg.role in ("A-03", "A-06", "A-11") and "sources" not in env.inputs:
        # Project statements and local documents need not wait for public web research.
        from .project_analysis import evidence

        env.inputs["sources"] = evidence({**snap, "research": []})
    if snap.get("analysis_plan") and snap["iftp2"].get("pins"):
        parents = {k: a.ROLES[k].model_validate(v["answer"]) for k, v in env.inputs.items()
                   if k in a.ROLES and v and v.get("answer")}
        pins = {k: v for k, v in snap["iftp2"]["pins"].items() if k.split(".")[0] in parents}
        if pins:
            effective, _ = a.pinned(parents, pins)
            for key, answer in effective.items():
                env.inputs[key] = {**env.inputs[key], "answer": answer}
    req, profile = request_for(snap, env.inputs, cfg.role)
    if cfg.role == "A-03":
        req["context"]["clarification"] = snap.get("financial_clarification", "")
    evidence = list(req["context"]["evidence"])
    if cfg.role in FINANCE_ROLES:
        req = financial_request(req, snap, cfg.role)
    req["context"]["evidence"] = evidence
    research.prepare(req, cfg.role, env.inputs)
    from . import author_recovery as recovery

    correction = None
    role = cfg.role
    failure = "INVALID_PROPOSAL"
    reason = ""
    for attempt in range(2):
        try:
            value = ask(
                env, role, req["context"], req["system"], req["schema"], correction=correction
            )
            detail = research.extract(role, value)
            detail["sent"] = [i["id"] for i in req["context"]["evidence"]]
            answer, changes, lines = recovery.validate(role, value, env.inputs)
            if role=="A-12" and snap.get("method")==a.ECONOMIC_VERSION:
                from .partial_answer import record
                try:
                    a.profile22.validate(answer)
                except ValueError as exc:
                    record(env,role,answer,["draw","repayment"],"",questions=[
                        dict(id="draw",question="Какие суммы займа получены до погашения и в какие месяцы?"),
                        dict(id="repayment",question="Какие суммы возвращаются по месяцам? Погашение превысило остаток долга."),
                    ])
                    raise Blocked("CLARIFICATION_REQUIRED") from exc
                from .user_terms import allocation,own_contribution
                correction_fields=allocation(snap,answer)
                own=own_contribution(snap)
                if correction_fields:
                    answer.update(equity_rub=own[0],equity_month=own[1])
                    answer["investment"].pop(str(own[1]))
                    if not answer["investment"]:
                        del answer["investment"]
                    answer["source"]="Собственный взнос из описания проекта. Остальные условия — предложение аналитика."
                    answer["rationale"]="Взнос собственника отделён от внешних инвестиций и кредита."
                    answer,_,_=recovery.validate(role,answer,env.inputs)
                    changes.extend(correction_fields)
                elif own and ((answer["equity_rub"],answer["equity_month"])!=own
                             or answer.get("investment",{}).get(str(own[1]))==own[0]):
                    record(env,role,answer,["equity_rub","equity_month","investment"],"",questions=[
                        dict(id="equity_rub",question="Какая часть взноса принадлежит собственнику? Суммы расходятся с описанием."),
                        dict(id="equity_month",question="В каком месяце поступают собственные деньги?"),
                        dict(id="investment",question="Какие отдельные внешние инвестиции поступают сверх собственных средств?"),
                    ])
                    raise Blocked("CLARIFICATION_REQUIRED")
            if (role=="A-10" and snap.get("method")==a.ECONOMIC_VERSION
                and snap.get("financial_prompt") in ("12", "13", "14", "15", PROMPT_VERSION)
                and any(not o.get("price_basis") for o in answer["offers"].values())):
                raise recovery.Correction("offers.price_basis: gross или net для каждого тарифа")
            detail.update(normalized=changes, expense_lines=lines)
            return dict(
                kind="provider_response",
                research=detail,
                role=role,
                answer=answer,
                profile=getattr(env,"request_profile",profile),
                request_hash=digest(req),
                call=str(correction or env.token),
            )
        except CircuitOpen:
            if role != "A-05":
                raise Blocked("CIRCUIT_OPEN") from None
            failure = "CIRCUIT_OPEN"
            break
        except recovery.Correction as exc:
            reason = str(exc)
            failure = "EMPTY_PROPOSAL" if not value else "INVALID_PROPOSAL"
        except Blocked as exc:
            failure = str(exc)
            if failure != "INSUFFICIENT_DATA":
                if role == "A-05" and failure in {
                    "AI_UNKNOWN",
                    "AI_INVALID",
                    "CLARIFICATION_REQUIRED",
                    "BUDGET_EXHAUSTED",
                    "AI_ERROR",
                    "CONTEXT_LIMIT",
                }:
                    break
                raise
            reason = "Нужен один объект JSON"
        if attempt:
            break
        instruction = " Исправь ответ по полной схеме. Ошибка: " + reason
        if (
            len(
                encode(
                    dict(
                        role=role,
                        instruction=req["system"] + instruction,
                        context=req["context"],
                        schema=req["schema"],
                    )
                )
            )
            > 8000
        ):
            break
        correction = recovery.reserve(env, role, reason)
        if not correction:
            break
        req["system"] += instruction
    if role == "A-05":
        # Explicit absence of market evidence. No financial operands supplied.
        return dict(
            kind="market_unavailable",
            role=role,
            technical_error=failure,
            request_hash=digest(req),
            answer=dict(
                competitors=[],
                limitations="Исследование рынка недоступно",
                rationale="Рыночные ориентиры не подтверждены",
                source="Нет заключения",
            ),
        )
    if failure == "INVALID_PROPOSAL":
        from .author_recovery import explain
        from .workflow_state import event

        with env.engine.begin() as conn:
            event(
                conn,
                env.row["id"],
                "PROPOSAL_REJECTED",
                role,
                data={"explanation": explain(role, reason)},
            )
    raise Blocked(failure)


def review_context(role, context, pins):
    """Project the validated inputs for the reviewer's remit. Never truncate numbers."""
    data = context["inputs"]
    report = dict(
        references=context["references"],
        metrics=context["metrics"],
        order=list(a.CASES),
        method=context.get("method", a.VERSION),
        pins=pins,
        notice="Предложения предварительны. Суммы в рублях, ставки в долях, сроки в месяцах. null с кодом ошибки не равен нулю.",
    )

    if context.get("method") in a.SEMANTIC_PROFILES:
        report["funding_need_D14_rub"] = context["funding_need_rub"]
        if context["method"]==a.ECONOMIC_VERSION:
            if context.get("actuals"):
                report["actuals"]=context["actuals"]
                report["units"]={k:[o["unit"],o.get("price_basis") or "gross"] for k,o in data["A-10"]["offers"].items()}
                if any(not o.get("price_basis") for o in data["A-10"]["offers"].values()):
                    report["notice"]+=" Исторические тарифы без признака НДС рассчитаны как gross, даже если описание предполагает иное."
                report["notice"]+=" actuals: итог 60 мес., profit чистая прибыль, levies взносы, change_cash изменение денег. Первый неубыточный месяц продаж не окупаемость. Не называй единицы спроса договорами. gross включает НДС, net нет. При нулевых выплатах и выходе ROI не доказывает потерю капитала."
            report["metrics"]=[{key:item.get("error") or item["value"] for key,item in group.items()} for group in context["metrics"]]
            report["notice"]+=" NPV до финансирования, INV_NPV инвестора, ROI по выплатам и заданной цене выхода, PI по дисконтированным потокам. NEED потребность, GAP непокрытый разрыв."
        else:
            report["notice"] += (
            " Активные клиенты с продлением, квота в пакете. recognition — длительность услуги. PI и ROI специфичны для ИФТП. Не утверждай множественность корней по сменам знака."
        )


    if context.get("method")==a.ECONOMIC_VERSION and context.get("actuals"):
        report["notice"]="Рубли, ставки в долях, месяцы 1–60. Гипотезы. gross с НДС, net без. profit чистая прибыль, levies взносы, change_cash изменение денег. Первый прибыльный месяц не окупаемость. NPV проекта до финансирования, INV_NPV инвестора, ROI по выплатам и выходу, NEED потребность, GAP непокрытый разрыв."
        if any(not o.get("price_basis") for o in data["A-10"]["offers"].values()):
            report["notice"]+=" Без признака цены принят gross."
        if all("NEED" in m for m in report["metrics"]):
            report.pop("funding_need_D14_rub",None)
    if context.get("balances") and context["balances"][1] and role not in ("A-13","A-17"):
        report["base_cash"]=context["balances"][1]
        tax=data["A-11"]
        report["payroll_tariff"]="IT" if tax.get("it_tariff") else "общий"
    if role == "A-17":
        report["reviews"] = {
            key: v for key, v in context["reviews"].items()
        }
        return report
    if role > "A-17":
        review = (context.get("review") or {}).get("opinion")
        report["review"] = (
            review
            if review
            else {"unavailable": True}
        )
    report["product"] = dict(audience=data["A-03"]["audience"], model=data["A-03"]["offers"])
    if role == "A-13":
        report["evidence_claims"] = {
            k: dict(source=v["source"], basis=v["rationale"]) for k, v in data.items()
        }
        report["limits"] = data["A-05"]["limitations"]
        return report

    def numeric(v):
        return {k: x for k, x in v.items() if k not in ("rationale", "source", "description")}

    offers = data["A-10"]["offers"]
    # Keep every driver for reconciliation. Other reviewers receive only their remit.
    report["offers"]={}
    for key,item in offers.items():
        rec=numeric(item)
        rec["volumes"]=change_points({m:[q[case] for case in a.CASES] for m,q in item["volumes"].items()})
        if role>"A-17":
            rec={k:v for k,v in rec.items() if k not in ("name","kind","price_unit","cost_unit","obligation")}
        observed=context.get("recorded",[])
        if observed and all(key in obj for obj in observed):
            cases=[obj[key] for obj in observed]
            if "new" in cases[1]:
                if any("monthly_churn" in x for x in cases):
                    rec["cohorts_by_case"] = [
                        {k:x.get(k) for k in ("monthly_churn","expired","renewed","lost","new","end","contraction_lost")}
                        for x in cases
                    ]
                rec["base_units"]={k:cases[1][k] for k in ("new","renewed","lost","expired","end")}
            else:
                rec["total"]=[x["total"] for x in cases]
            rec["last_active"]=[x["last"] for x in cases]
        report["offers"][key]=rec
    # Identical customer segments are common for packages and overage fees.
    # Reference the first occurrence only when the reference is shorter.
    segments = {}
    for key, rec in report["offers"].items():
        segment = rec["segment"]
        previous = segments.setdefault(segment, key)
        if previous != key and len(previous) + 10 < len(segment):
            del rec["segment"]
            rec["segment_of"] = previous
    report["volume_order"]=report["order"]
    scopes={"A-14":("A-06","A-07","A-08","A-09","A-11","A-12"),
            "A-15":("A-06","A-07","A-08","A-09"),
            "A-16":("A-06","A-07","A-08","A-09","A-11","A-12")}
    if role=="A-14" and "formal_checks" in context:
        report["contract_issues_by_case"]=context["formal_checks"]
        report["launch"]=data["A-06"]["launch"]
        report["costs"]=numeric(data["A-09"])
        return report
    if role in scopes:
        report["inputs"]={k:numeric(data[k]) for k in scopes[role]}
        if role in ("A-15","A-16"):
            # Keep each asset quantity, useful life, cost and timing. IDs link back to full descriptions.
            report["inputs"]["A-07"]["assets"]={k:{field:v for field,v in asset.items() if field!="name"}
                for k,asset in data["A-07"]["assets"].items()}
    else:
        report["financing"]=numeric(data["A-12"])
        report["tax"]=data["A-11"]["regime"]
        report["limitations"]=data["A-05"]["limitations"]
        if role in ("A-18","A-19","A-22"):
            report["expenses"]=numeric(data["A-09"])
        if role=="A-21":
            results=context.get("sensitivity",[])
            report["single_factor_experiment"]=any("delta" in t for t in results)
            report["base_delta_npv_rub"]={t["label"]:t.get("delta",t.get("reason")) for t in results}
    return report


def opinion(env, role, context, pins):
    from .author_recovery import reserve
    from copy import deepcopy

    correction = None
    for attempt in range(2):
        try:
            return _opinion(env, role, deepcopy(context), pins, correction)
        except Blocked as exc:
            if str(exc) not in {"INVALID_REFERENCE", "INSUFFICIENT_DATA"}:
                raise
            reason = str(exc)
        except CircuitOpen:
            raise Blocked("CIRCUIT_OPEN") from None
        except ValueError:
            reason = "INVALID_OPINION"
        if attempt or not (correction := reserve(env, role, reason)):
            raise Blocked(reason)


def _opinion(env, role, context, pins, correction):
    from functools import partial

    request = partial(ask, correction=correction) if correction else ask

    refs = context["references"]
    if role == "A-17":
        context["reviews"] = {
            k: v["opinion"]
            for k, v in env.inputs.items()
            if k.startswith("A-") and v and v.get("opinion")
        }
    checks = [f"{k} — {reason}" for k, reason in context.get("incomplete_reviews", {}).items()] + context.get("checks", [])
    context = review_context(role, context, pins)
    if role == "A-17":
        context["unavailable"] = [k for k in ("A-13", "A-14", "A-15", "A-16") if k not in context["reviews"]]
    if role >= "A-13" and context.get("actuals"):
        context["notice"]+=" PP/DPP — первое достижение. stable — устойчивое до конца горизонта, null — нет. Сроки от первой даты."
    if checks:
        context["checks"] = list(dict.fromkeys(checks))
    if correction:
        context["correction"] = (
            "Исправь структуру ответа. Верни все обязательные поля, используй только ссылки из references и допустимые значения схемы."
        )
    finding = None
    if role <= "A-17":
        schema = Opinion.model_json_schema()
        schema["properties"]["finding"] = {
            "type": "object",
            "description": "parameter, issue, basis, severity, effect, question — строки",
        }
        value = request(
            env,
            role,
            context,
            "source_ids только из references. При пробелах CLARIFY. Кратко: reason до 350 знаков, каждое поле finding до 240. Начни finding с question — один конкретный вопрос пользователю. Без повторов. Не меняй предложения.",
            compact(schema),
        )
        detail = value.pop("finding", None)
        if isinstance(detail, dict):
            try:
                finding = research.Finding.model_validate(detail).model_dump()
            except ValueError:
                finding = None
        result = Opinion.model_validate(value)
        if set(result.source_ids) - set(refs):
            raise Blocked("INVALID_REFERENCE")
        summary = result.reason
    else:
        schema = investment.Opinion.model_json_schema()
        schema["properties"]["summary"] = {"type": "string", "maxLength": 1600}
        schema["required"].append("summary")
        value = request(
            env,
            role,
            context,
            "Для OBSERVED code="+investment.CODES[role][0]+", references из входа. Без основания INSUFFICIENT_DATA, code=null, references=[]. В summary дай качественный вывод, условие проверки и действие. Без служебных кодов и новых чисел.",
            compact(schema),
        )
        summary = value.pop("summary", None)
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 1600:
            raise Blocked("INSUFFICIENT_DATA")
        result = investment.validate_opinion(role, value, context)
    return dict(
        kind="provider_opinion",
        profile=getattr(env,"request_profile",{}),
        finding=finding,
        review_incomplete=role <= "A-17" and result.verdict != "CLEAR" and not finding,
        role=role,
        opinion=result.model_dump(mode="json"),
        summary=summary,
        references=refs,
        call=str(correction or env.token),
    )


def held_roles(conn, row, slots):
    """Reservations stay on their original calls, including across continuations."""
    held = set(row["snap"].get("held_roles", []))
    for status, role in conn.execute(
        text("""select status, details#>>'{configuration,role}' from ai_calls
                where workflow=:w and status in ('RUNNING','UNKNOWN')"""),
        dict(w=str(row["id"])),
    ):
        if status == "RUNNING" or role not in slots or not role.startswith("A-"):
            return None
        held.add(role)
    return held


def replacement_options(conn, row, slots):
    """Offer only a fresh call for a failed step, never redelivery of an old key."""
    if (row["state"] not in {"PARTIAL", "FAILED", "BLOCKED"}
            or row["snap"].get("manual_revision") or not row["snap"].get("provider_path")
            or held_roles(conn, row, slots) is None):
        return {}
    from .workflow_state import graph
    dependencies = {step.name: step.needs for step in graph(conn, row).steps}
    options = {k:v for k,v in row["snap"].get("unresolved_calls",{}).items()
               if k in slots and slots[k]["state"] in ("BLOCKED","FAILED") and slots[k]["error"]=="AI_UNKNOWN"}
    checks=dict(conn.execute(text("""select data->>'call',data from workflow_events
        where workflow_id=:id and event='PROVIDER_HISTORY' order by id"""),dict(id=row["id"])).all())
    for call in conn.execute(
        text("""SELECT a.id, a.details#>>'{configuration,role}' AS role,
                       a.details->>'error' AS error, a.status
                FROM ai_calls a WHERE a.workflow=:run AND a.project_key=:project
                  AND a.user_key=:owner AND a.status IN ('UNKNOWN','ERROR')
                  AND (a.status='UNKNOWN' OR NOT EXISTS (SELECT 1 FROM review_call_results r WHERE r.call_id=a.id))
                ORDER BY a.attempt_order"""),
        dict(run=str(row["id"]), project=str(row["project_id"]), owner=str(row["owner_id"])),
    ):
        role = call.role
        slot = slots.get(role)
        if (not slot or slot["state"] not in ("BLOCKED", "FAILED")
                or slot["error"] not in ("AI_" + call.status,"ATTEMPT_LIMIT","DEADLINE","EXECUTOR_FAILED")
                or any(slots[d]["state"] not in ("SUCCEEDED", "SKIPPED") for d in dependencies[role])):
            continue
        options[role] = dict(call_id=call.id, uncertain=call.status == "UNKNOWN",
                             timeout=call.error == "ReadTimeout")
        if call.id in checks:
            options[role]["history"]=checks[call.id]
    return options


def resumable(conn, row, expert=False):
    from .workflow_state import steps

    if (row["state"] not in {"PARTIAL", "FAILED", "BLOCKED"} and not (expert and row["state"]=="SUCCEEDED")) or row["snap"].get("manual_revision"):
        return []
    slots = steps(conn, row["id"])
    held = held_roles(conn, row, slots)
    if held is None or any(k in FINANCE_ROLES and slots[k]["state"] != "SUCCEEDED" for k in held):
        return []
    from .analysis_interaction import needs_russian_recovery
    tax_input = needs_russian_recovery(row, slots)
    if "scenarios" in slots and (
        (tax_input or slots["scenarios"]["state"] != "SUCCEEDED")
        and conn.execute(
            text(
                "select exists(select 1 from calculation_inputs where snapshot#>>'{workflow_provenance,run}'=:w)"
            ),
            dict(w=str(row["id"])),
        ).scalar()
    ):
        return []
    if tax_input:
        # A-11 is resolved locally. Never schedule an author or supersede a receipt.
        if held or any(slots[r]["state"] != "SUCCEEDED" for r in a.ROLES):
            return []
        reviewers = [f"A-{i}" for i in range(13, 23) if f"A-{i}" in slots]
        if any(slots[r]["state"] != "BLOCKED" or slots[r]["error"] not in
               (None, "INSUFFICIENT_DATA") for r in reviewers):
            return []
        return ["A-11", *reviewers]
    if (slots.get("scenarios",{}).get("result") or {}).get("missing"):
        return []
    if slots.get("scenarios",{}).get("state") == "SUCCEEDED":
        from .agent_replay import checked_inputs

        try:
            checked_inputs(
                conn,
                slots["scenarios"]["result"]["scenarios"],
                row["project_id"],
                row["snap"],
                row["id"],
            )
        except Blocked:
            return []
    names = [k for k,s in slots.items() if k.startswith("A-") and k not in held and s["state"]!="SUCCEEDED"]
    if "A-17" in names and not any(s["state"]=="SUCCEEDED" or r in names
                                    for r,s in slots.items() if "A-13"<=r<"A-17"):
        names.remove("A-17")
    return names


def needs_clarification(snap, slots):
    return snap.get("financial_prompt") in ("2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", PROMPT_VERSION) and any(
        k in FINANCE_ROLES | {"A-03"}
        and item["error"] in {"EMPTY_PROPOSAL", "INVALID_PROPOSAL", "INSUFFICIENT_DATA"}
        for k, item in slots.items()
    )


def resume(context, pid, row, reply=None, approved=True, new_attempt=None, finish_review=None):
    from uuid import uuid5
    from fastapi import HTTPException
    from .workflow_api import Create, create, queue_run
    from .workflow_state import graph, steps, transition, event, lock
    from .projects import project, writable

    conn, actor = context
    current = project(conn, pid, actor, lock=True)
    writable(current)
    parent = row["id"]
    from .analysis_interaction import expert_forms, affected
    records = steps(conn,parent)
    from .review_evidence import restore
    restore(conn,row,records)
    experts=expert_forms(row,records)
    from .review_evidence import coverage
    if finish_review and (row["state"] not in ("SUCCEEDED","PARTIAL","BLOCKED","FAILED")
            or finish_review not in coverage(records) or reply or new_attempt
            or row["snap"].get("manual_revision") or not approved):
        raise HTTPException(409)
    expert=bool(finish_review or (reply and reply.role in experts))
    if new_attempt:
        option = replacement_options(conn, row, records).get(new_attempt.role)
        if (not approved or reply or not option or option["call_id"] != str(new_attempt.call_id)
                or not new_attempt.acknowledge_possible_charge):
            raise HTTPException(409, "Состояние этапа изменилось. Обновите результаты анализа.")
        names = [new_attempt.role]
    else:
        names = resumable(conn, row, expert)
    if (not names and not expert) or row["snap"]["project_revision"] != current["revision"]:
        raise HTTPException(409)
    from .partial_answer import recover
    held = held_roles(conn, row, records)
    if held is None:
        raise HTTPException(409)
    if new_attempt:
        # Keep the original reservation in ai_calls. Clear only the scheduling
        # veto for this role on the new child, whose token is distinct.
        held.discard(new_attempt.role)
    recovered = {} if new_attempt else {
        k:v for k,v in recover(conn,row,records).items() if k not in held
    }
    names = [name for name in names if name not in recovered]
    from .analysis_interaction import pending,prepare,needs_russian_recovery
    forms=pending(conn,row,records)
    for key in recovered:
        forms.pop(key,None)
    meta=stored(conn,parent)
    snapshot=meta["snapshot"]
    snapshot.pop("financial_clarification",None)
    snapshot.pop("supplement_role",None)
    local={}
    changed=set()
    restoring = needs_russian_recovery(row, records)
    follow=bool(new_attempt and getattr(new_attempt,"follow_up",False))
    if new_attempt:
        forms.pop(new_attempt.role, None)
        if follow:
            downstream=affected(graph(conn,row),new_attempt.role)-{new_attempt.role}
            names+=sorted(k for k in downstream if k.startswith("A-") and k not in held
                          and records[k]["state"] not in ("SUCCEEDED","SKIPPED")
                          and records[k]["error"] in (None,"AWAITING_APPROVAL","INSUFFICIENT_DATA","DEADLINE")
                          and not conn.execute(text("""select exists(select 1 from ai_calls
                            where workflow=:w and details#>>'{configuration,role}'=:role)"""),
                            dict(w=str(parent),role=k)).scalar())
    elif restoring:
        if approved or reply or not names or forms:
            raise HTTPException(409, "Сначала восстановите расчёты без обращения к AI")
        changed = affected(graph(conn, row), "scenarios")
        snapshot.pop("calculated_by", None)
    elif expert:
        changed=affected(graph(conn,row),finish_review or reply.role)
        if changed & held or not approved or records["scenarios"]["state"]!="SUCCEEDED":
            raise HTTPException(409,"Нельзя заменить результат до сверки зависимых обращений")
        from .agent_replay import checked_inputs
        checked_inputs(conn,records["scenarios"]["result"]["scenarios"],pid,row["snap"],parent)
        if reply:
            prepare(reply,experts[reply.role],records,snapshot)
        else:
            snapshot["supplement_role"]=finish_review
        names=sorted(changed)
    elif reply:
        if reply.role not in forms or reply.role not in names:
            raise HTTPException(409,"Этап больше не ожидает ответа")
        result=prepare(reply,forms.pop(reply.role),records,snapshot)
        if result:
            local[reply.role]=result
        elif not approved:
            raise HTTPException(403,"Нужно разрешение на продолжение анализа")
    elif not approved or forms:
        raise HTTPException(409,"Откройте этап, требующий уточнений")
    # Older workflows can also have a valid tax answer before another author finishes.
    # Only project the platform policy into an uncalculated continuation.
    original = records.get("A-11",{}).get("result") or {}
    reuse_tax = (
        snapshot.get("method") == a.ECONOMIC_VERSION
        and "scenarios" in records and "A-11" in records
        and (restoring or records["scenarios"]["state"] != "SUCCEEDED")
        and records["A-11"]["state"] == "SUCCEEDED"
        and original["answer"].get("jurisdiction") != "RU"
    )
    if reuse_tax:
        from .author_recovery import validate
        answer, _, _ = validate("A-11", original["answer"], {})
        local["A-11"] = dict(original, answer=answer)
    names=[k for k in names if k not in local and k not in forms and approved]
    ticket = create(
        pid,
        Create(name=row["name"], version=row["version"], input_version=row["input_version"]),
        uuid5(parent, "continue-iftp-provider"),
        context,
    )
    if ticket["state"] != "CREATED":
        return dict(ticket)
    child = ticket["id"]
    meta["snapshot"]["held_roles"] = sorted(held)
    meta["snapshot"]["unresolved_calls"]={k:v for k,v in replacement_options(conn,row,records).items() if k in held}
    meta["snapshot"]["financial_prompt"] = PROMPT_VERSION
    if new_attempt:
        event(conn, child, "NEW_CALL_AUTHORIZED", new_attempt.role, actor=actor,
              data=dict(parent=str(parent), **new_attempt.model_dump(mode="json")))
    if finish_review:
        event(conn,child,"SUPPLEMENT_REQUESTED",finish_review,actor=actor,data=dict(parent=str(parent)))
    if reply:
        event(conn,child,"PARAMETER_REPLY",reply.role,actor=actor,data=reply.model_dump(mode="json"))
    if records.get("scenarios",{}).get("state") == "SUCCEEDED" and "scenarios" not in changed:
        meta["snapshot"].setdefault("calculated_by", str(parent))
    event(
        conn, child, "PROJECT_ANALYSIS_CONTEXT", actor=actor, data={**meta, "parent": str(parent)}
    )
    accepted = workflow_live.consent(conn, parent)
    if not accepted or not set(names) <= accepted["bindings"].keys():
        raise HTTPException(409, "Новый состав этапов требует отдельного согласования.")
    accepted["resume_only"] = True
    for role in sorted(set(names)):
        # Only the explicitly resumed roles may receive the new allowances.
        name, policy_revision, revision = pin(conn, role)
        old_policy = selected(conn, "role", role, accepted["bindings"][role][1])[1]
        new_policy = selected(conn, "role", role, policy_revision)[1]
        flexible = {"output_tokens"}
        if (role_policy(role) == new_policy and old_policy.get("context_chars") == 8000
                and new_policy["context_chars"] > 8000):
            flexible.add("context_chars")
        if {k: v for k, v in old_policy.items() if k not in flexible} == {
            k: v for k, v in new_policy.items() if k not in flexible
        }:
            accepted["bindings"][role][1] = policy_revision
        if name != accepted["bindings"][role][0]:
            raise HTTPException(409)
        accepted["bindings"][role][2] = revision
    event(
        conn, child, "LIVE_COST_ACCEPTED", actor=actor, data={**accepted, "remaining_roles": names,"local_only":not approved}
    )
    for step, part in conn.execute(
        text("""select distinct on(step) step,data from workflow_events
        where workflow_id=:id and event='ANSWER_FRAGMENT' order by step,id desc"""),
        dict(id=parent),
    ):
        if step in forms or (step in names and (not reply or step!=reply.role or bool(part.get("fields")) and "question" not in part["fields"])):
            event(conn, child, "ANSWER_FRAGMENT", step, data=part)
    for k, item in records.items():
        if k in local:
            transition(conn,child,k,"SUCCEEDED",result=local[k])
            if reuse_tax and k == "A-11":
                event(conn, child, "REUSED", k, data={"parent": str(parent),
                      "platform_policy": {"jurisdiction": "RU"}})
        elif k in forms:
            transition(conn,child,k,"BLOCKED",error="CLARIFICATION_REQUIRED")
        elif k in recovered:
            transition(conn,child,k,"SUCCEEDED",result=recovered[k])
            event(conn,child,"REUSED",k,data={"parent":str(parent),"receipt":recovered[k]["call"]})
        elif k in changed and (approved or k == "scenarios"):
            continue
        elif item["state"] == "SUCCEEDED":
            result = item["result"]
            if k == "A-17" and new_attempt and "A-13" <= new_attempt.role < "A-17":
                # Keep the original opinion and receipt. Its author never saw the new review.
                result = {**result, "predates_review": True}
            if k == "scenarios" and result.get("technical_error") == "PARTIAL_METRICS":
                result = {**result, "technical_error": None}
            transition(conn, child, k, "SUCCEEDED", result=result)
            event(conn, child, "REUSED", k, data={"parent": str(parent)})
        elif k in held:
            transition(conn, child, k, "BLOCKED", error="AI_UNKNOWN")
            event(conn, child, "RESERVATION_HELD", k, data={"parent": str(parent)})
        elif (not approved or (new_attempt and k not in names)) and k.startswith("A-"):
            transition(conn,child,k,"BLOCKED",error="AWAITING_APPROVAL")
    queue_run(conn, lock(conn, child), graph(conn, row))
    event(conn, child, "START", actor=actor)
    return dict(id=child, state="QUEUED")
