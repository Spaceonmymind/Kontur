"""Closed adapters to existing KONTUR services."""

from hashlib import sha256
import json
from pathlib import Path
from typing import Protocol

from .ai_context import document_context
from .ai_execution import selected
from .workflow_live import execution
from .ai_gateway import Call, CircuitOpen, pilot_route, route_from_catalog
from .ai_registry import Prompt, RolePolicy
from .calculation_service import enabled as financial_enabled, start as financial_start
from .research_api import Specification, create_job, dataset, job
from .workflow_state import encode
from sqlalchemy import text


class StepExecutor(Protocol):
    def __call__(self, environment, config): ...


class Blocked(ValueError):
    pass


class Waiting(Exception):
    pass


class SyntheticProvider:
    def complete(self, call: Call, route):
        result = json.dumps({"value": 2}) if call.response_schema else "synthetic"
        return {
            "model": route.model,
            "usage": {"cost_rub": "0"},
            "choices": [{"finish_reason": "stop", "message": {"content": result}}],
        }


def mock(env, cfg):
    if cfg.fail:
        raise ValueError("synthetic failure")
    return {"kind": "synthetic", "value": cfg.value}


def document(env, cfg):
    with env.engine.connect() as conn:
        return document_context(
            conn,
            env.row["owner_id"],
            env.row["project_id"],
            cfg.document,
            cfg.version,
            0,
            min(2000, env.limit),
            require_scan=env.settings.document_scan_required,
        )


def research(env, cfg):
    with env.engine.connect() as conn:
        record = job(conn, env.row["project_id"], cfg.job)
        if record["state"] in ("WAITING", "RUNNING"):
            raise Waiting()
        if record["state"] == "FAILED":
            raise Blocked("RESEARCH_UNAVAILABLE")
        return {
            "kind": "research",
            "id": str(cfg.job),
            **dataset(env.row["project_id"], cfg.job, "context", limit=3, offset=0, conn=conn),
        }


def search(env, cfg):
    if not env.settings.web_research_allowed(env.row["owner_id"]):
        raise Blocked("RESEARCH_DISABLED")
    with env.engine.begin() as conn:
        from .projects import project, writable

        writable(project(conn, env.row["project_id"], env.row["owner_id"], lock=True))
        spec = Specification(query=cfg.query).model_dump(mode="json")
        child = create_job(conn, env.row["project_id"], env.token, spec)["id"]
    from .workflow_definition import Research

    return research(env, Research(kind="research", job=child))


def calculate(env, cfg):
    if (
        not financial_enabled(env.settings)
        or str(env.row["owner_id"]) != env.settings.research_owner
    ):
        raise Blocked("FINANCIAL_CONTRACT")
    with env.engine.begin() as conn:
        child = financial_start(
            conn,
            env.settings,
            env.row["owner_id"],
            env.row["project_id"],
            env.row["input_version"],
            env.row["scenario_id"],
            env.token,
            cfg.case,
        )
    return with_analysis(env, cfg, child)


def with_analysis(env, cfg, child):
    result = calculation_result(env, child)
    if cfg.analysis and result["state"] == "SUCCEEDED":
        from .workflow_analysis import prepare_analysis

        result["analysis"] = prepare_analysis(env, cfg.analysis, child)
    return result


def calculation_result(env, child):
    with env.engine.connect() as conn:
        state, metrics = conn.execute(
            text("""SELECT j.state,r.metrics FROM calculation_jobs j
            LEFT JOIN calculation_results r ON r.job_id=j.id WHERE j.id=:id"""),
            dict(id=child),
        ).one()
    if state in ("WAITING", "RUNNING"):
        raise Waiting()
    if state == "FAILED":
        raise Blocked("CALCULATION_UNAVAILABLE")
    return {
        "kind": "research_calculation",
        "id": str(child),
        "state": state,
        "metrics": metrics,
        "production_approved": False,
    }


def approved_experiment(env, cfg):
    from .research_inputs import CASE

    row = env.row
    if (not financial_enabled(env.settings) or not env.settings.research_experiments_enabled
        or not row["scenario_id"] or str(row["owner_id"]) != env.settings.research_owner):
        raise Blocked("FINANCIAL_CONTRACT")
    approval = next(iter(env.inputs.values()), {})
    if approval.get("action") != "approved" or not approval.get("snapshot_id"):
        raise Blocked("MANUAL_MAPPING_REQUIRED")
    with env.engine.begin() as conn:
        snap = conn.execute(text("""SELECT result FROM workflow_steps WHERE workflow_id=:id
            AND state='SUCCEEDED' AND result->>'kind'='review_snapshot'
            AND result->>'id'=:snapshot"""),
            dict(id=row["id"], snapshot=approval["snapshot_id"])).scalar_one_or_none()
        if not snap or len(snap["proposals"]) != 1:
            raise Blocked("MANUAL_MAPPING_REQUIRED")
        candidate = snap["proposals"][0]
        value = mapped_launch_month(candidate, approval)
        assumptions = cfg.assumptions.model_copy(update={"launch_month": value})
        provenance = dict(
            workflow=str(row["id"]), snapshot=snap["id"], proposal_digest=snap["proposal_digest"],
            decision=approval["action"], actor=approval["actor"],
            parameter="P-1-H5", address="План проекта!H5", unit="месяц", period="relative_launch_month",
            sources=candidate["sources"], proposal=candidate["value"],
        )
        child = financial_start(conn, env.settings, row["owner_id"], row["project_id"],
                                row["input_version"], row["scenario_id"], env.token, CASE,
                                assumptions, provenance)
    return with_analysis(env, cfg, child)


def mapped_launch_month(candidate, approval):
    # This field is the ordinal month of launch, never a duration or calendar date.
    if (
        candidate.get("parameter_id") != "P-1-H5" or candidate.get("unit") != "месяц"
        or candidate.get("value_type") != "numeric" or candidate.get("currency") is not None
        or candidate.get("applicable_on") is not None
        or candidate.get("review") != "MAPPED_UNCONFIRMED" or not candidate.get("sources")
        or approval.get("proposal", {}).get("parameter") != "P-1-H5"
        or approval.get("proposal", {}).get("proposed") != candidate.get("value")
    ):
        raise Blocked("MANUAL_MAPPING_REQUIRED")
    raw = candidate.get("value")
    if not isinstance(raw, str) or raw not in {str(month) for month in range(1, 37)}:
        raise Blocked("MANUAL_MAPPING_REQUIRED")
    return int(raw)


def project_prototype_units(env):
    if (getattr(env, "row", {}).get("name") != "project_analysis" or not env.settings.prototype_finance_enabled or
            not any(step.executor.kind == "prototype_scenario_batch" for step in env.definition.steps)):
        return None
    from .finance_adapter import bundle
    from .financial_agents import contract, in_scope
    from .prototype_inputs import fields

    commercial = {item["parameter_id"] for item in contract()["PARAMETER_REGISTRY.json"]["parameters"]
                  if in_scope("A-10", item)}
    return {f["key"]: f["unit"] for f in fields(bundle(env.settings.research_bundle)[0])
            if f["key"] in commercial}


def pilot_accounting(env):
    from .pilot_policy import accounting_only
    return accounting_only(env.settings, env.row.get("owner_id"), env.row.get("name"))


def workflow_capacity(conn, env, workflow, bound):
    inflight = conn.execute(
        text("""SELECT coalesce(sum(reserved),0),count(*) FROM ai_calls
        WHERE workflow=:run"""),
        dict(run=workflow),
    ).one()
    if inflight[1] >= env.definition.max_ai_calls or (
        inflight[0] + bound > env.definition.budget_rub and not pilot_accounting(env)
    ):
        raise Blocked("WORKFLOW_BUDGET")


def two_cycle_budget(env, route):
    return (
        env.settings.environment == "test"
        and env.settings.review_synthetic_two_cycles
        and route.provider == "mock"
        and any(s.executor.kind == "review_snapshot" for s in env.definition.steps)
    )


def ai(env, cfg):
    if cfg.kind == "financial_agent" and cfg.prompt == "iftp2_provider":
        from .iftp_provider import author
        return author(env,cfg)
    if cfg.kind == "financial_agent" and cfg.prompt == "iftp2_saved_response":
        from .agent_replay import author
        return author(env, cfg)
    try:
        return execute_ai(env, cfg)
    except (CircuitOpen, Blocked) as exc:
        if (env.row["name"] != "project_analysis" or cfg.kind != "financial_agent"
                or (not isinstance(exc, CircuitOpen) and str(exc) not in {"AI_UNKNOWN", "AI_FAILED", "AI_ERROR", "AI_INVALID"})):
            raise
        from .financial_agents import evaluate
        empty = evaluate(cfg.role, dict(status="INSUFFICIENT_DATA", observations=[], proposals=[]), {})
        return {**empty, "technical_error": "CIRCUIT_OPEN" if isinstance(exc, CircuitOpen) else str(exc)}


def execute_ai(env, cfg):
    from .financial_agents import evaluate, evidence_from, response_schema, system_prompt, historical_system_prompt

    specialist = cfg.kind == "financial_agent"
    evidence = evidence_from(env.inputs) if specialist else {}
    image = Path(__file__).resolve().parents[1] / "agent_registry.json"
    registry = (
        image
        if image.is_file()
        else Path(__file__).resolve().parents[2] / "docs/architecture/AGENT_REGISTRY.json"
    )
    roles = {a["id"] for a in json.loads(registry.read_text())["agents"]}
    if cfg.role not in roles:
        raise Blocked("UNKNOWN_ROLE")
    workflow = str(env.row["id"])
    with env.engine.begin() as conn:
        # Count only the workflow's selected steps and the Gateway's durable attempts.
        conn.execute(
            text("SELECT id FROM workflows WHERE id=:id FOR UPDATE"), dict(id=env.row["id"])
        )
        _, body = selected(conn, "role", cfg.role, cfg.policy_revision)
        policy = RolePolicy.model_validate(body)
        _, body = selected(conn, "prompt", cfg.prompt, cfg.prompt_revision)
        prompt = Prompt.model_validate(body)
        if specialist and cfg.role == "A-03" and env.row["name"] == "project_analysis" and not env.inputs:
            from .project_analysis import evidence as project_facts, stored
            evidence = evidence_from({"brief": project_facts(stored(conn, env.row["id"])["snapshot"])})
        from .financial_agents import prototype_schema, business_schema, business_drivers
        from .prototype_inputs import estimate_catalog, checked_estimates
        from .finance_adapter import bundle as finance_bundle

        catalog_fields = {}
        enhanced = specialist and env.row["name"] == "project_analysis" and prompt.version in {"2", "3", "4", "5", "6", "7"}
        business = enhanced and prompt.version in ("3", "4", "5", "6", "7")
        from .financial_agents import plan_schema
        planning = business and prompt.version in ("4","5","6","7")
        if enhanced:
            workbook = finance_bundle(env.settings.research_bundle)[0]
            catalog_fields = estimate_catalog(workbook, cfg.role)
            if planning and cfg.role == "A-03":
                catalog_fields.update(estimate_catalog(workbook, "A-10"))
        if specialist and (
            prompt.system not in (system_prompt(cfg.role), historical_system_prompt(cfg.role)) or prompt.response != (plan_schema(cfg.role, suggest=cfg.role=="A-03" and prompt.version in ("5","6","7"), commercial=prompt.version in ("6","7"), sales=prompt.version=="7") if planning else business_schema() if business else prototype_schema() if enhanced else response_schema())
        ):
            raise Blocked("AGENT_PROMPT_REQUIRED")
        if env.settings.live_ai_pilot_budget_rub is not None and policy.provider != "mock":
            route = pilot_route(policy.model)
        else:
            _, catalog = selected(conn, "catalog", policy.catalog_version, 1)
            model = next(m for m in catalog if m["id"] == policy.model)
            provider = next(p for p in model["providers"] if p["name"] == policy.provider)
            route = route_from_catalog(model, provider)
        bound = route.reserve(
            Call(
                key=str(env.token),
                model=route.model,
                system=prompt.system,
                message="",
                max_tokens=policy.output_tokens,
                response_schema=prompt.response,
            )
        )
        # Reserve capacity for all concurrent AI steps before running the provider.
        workflow_capacity(conn, env, workflow, bound)
        # This lock stays held across the local synthetic execution. Gateway stores
        # its reservation on a separate connection and never acquires this row lock.
        context = {
            "classification": "UNTRUSTED_DATA", "inputs": evidence if specialist else env.inputs
        }
        if env.row["name"] == "project_analysis":
            context["prototype_financial_engine"] = env.inputs.get("sources", {}).get("engine_metrics", [])
            context["instruction"] = (
                "В sources.id копируй ключ inputs (например description), в quote — дословный непрерывный фрагмент inputs[id].text до 400 символов. Не используй URL вместо ключа. Без подтверждения верни INSUFFICIENT_DATA и пустые proposals. Дай до двух коротких наблюдений с точными цитатами; числа только из источника. "
                "Без рыночных источников не делай выводов о рынке. Не давай инвестиционного заключения. "
                "Если есть прототипные показатели, объясни их ограничения и предложи, что проверить дальше."
            )
            if cfg.role == "A-05":
                context["instruction"] += (
                    " Различай прямые продукты, косвенные решения, поставщиков и ручные альтернативы. Заголовок не подтверждает числа. Зарплаты и инфраструктура не являются тарифами конкурентов. Фрагменты без единицы и периода не переноси в оценки. Гипотезы обозначай явно. Сравни конкурирующие IT-продукты, тарифы, состав услуг и период по выдержкам research. Не сравнивай месячную плату с годовой без оговорки. "
                    "Не повторяй описание проекта. Не переноси цены конкурентов на проект."
                )
            elif cfg.role == "A-03":
                context["instruction"] += " Объясни связь аудитории с монетизацией и ограничение модели вместо пересказа."
        if cfg.role == "A-10" and (units := project_prototype_units(env)):
            context["prototype_units"] = units
            context["instruction"] += (
                " Предлагай только совпадающие по экономическому смыслу и периоду входы."
                " E/F36 — начальные продажи второго/третьего товара, E/F40 — цена одной продажи."
                " Не преобразуй месячную подписку в разовую цену без доказанного соответствия."
            )
        if enhanced:
            context["estimate_catalog"] = catalog_fields
            context["instruction"] += (
                " В estimates предложи до четырёх оценок прототипа по описанию, по одному ключу из estimate_catalog"
                " [статья,единица,эталон]. От половины до двух эталонов. Для людей, месяцев и штук целые."
                " basis — краткое обоснование применимости к продукту. Не выдавай за факты. "
                "Одно наблюдение. Разовую цену и продажи в proposals только с прямой цитатой."
            )
        if business:
            context["instruction"] = (
                ("Ты ведущий аналитик продукта. " if cfg.role == "A-03" else
                 "Учитывай гипотезы ведущего аналитика lead при оценке затрат. ")
                + "Сначала факты проекта и документов, затем сопоставимые ориентиры. UNVERIFIED не доказательство. "
                "При пробелах оставь proposals пустыми, обязательно оцени estimates и drivers по аналогам или логике MVP. Объясни выбор через специфику продукта. "
                "Оценки estimates: key из estimate_catalog [статья,единица,эталон], 0.5–2 эталона, численность и сроки целые. "
                "drivers: гипотезы вне Excel, low/base/high, basis — почему такой диапазон. "
                "Приоритет 2 estimates и 2 drivers. Кратко, до 240 токенов. Без вымышленных ссылок. "
                "Не пиши технические коды и адреса в текстах. Если наблюдение, sources.id = ключ inputs, quote дословно. "
                + ("Опиши аудиторию IT-продукта и монетизацию. Оцени срок запуска, команду MVP и оклады с учётом требуемых интеграций. Для подписки subscription ₽/организация/мес, clients на старте, retention и growth %/мес."
                   if cfg.role == "A-03" else
                   "Раздели покупку сервера, маркетинг на продажу и ежемесячную эксплуатацию. Оцени затраты с учётом нагрузки IT-продукта. conversion пилота в договор %, cac ₽/клиент, storage ГБ/клиент, runway мес. Не приравнивай подписку разовой продаже.")
            )
            if planning:
                context["instruction"] = context["instruction"].replace("Приоритет 2 estimates и 2 drivers. Кратко, до 240 токенов.", "Дай 4–8 применимых estimates с единицей каталога, диапазоном и уверенностью, до 4 drivers. В analysis — краткая гипотеза о продукте, рисках и действиях, без ссылок и неподтверждённых фактов.").replace("оставь proposals пустыми,", "")
                if cfg.role == "A-03" and prompt.version in ("5","6","7"):
                    context["instruction"] = (
                        "Ты ведущий экономист IT-проекта. Верни сначала estimates, 4–8 разных применимых ключей "
                        "из estimate_catalog [статья, единица, ориентир]. Нужны сроки, команда и оклады, "
                        "инвестиции в оборудование, инфраструктура, эксплуатация и маркетинг. Укажи для каждого "
                        "значение в пределах 0.5–2 ориентира, единицу дословно, low <= value <= high, целые "
                        "месяцы, штуки и люди, basis по особенностям продукта. Допустимы гипотезы без цитат. "
                        "Цены подписки, клиентов, удержание и рост оцени только в drivers вне Excel. "
                        "Товарные продажи не подписки. В analysis объясни базу затрат и риски. Не выдумывай факты."
                    )
                    context["instruction"] += " В sector предложи сферу при отсутствии выбора. Уважай выбор пользователя. Сначала analysis и estimates, затем прочее. Кратко."
                if prompt.version == "7":
                    from .license_sales import INSTRUCTION
                    context["instruction"] = INSTRUCTION + (
                        "Затем 4–7 estimates из estimate_catalog, сроки, ФОТ, оборудование. "
                        "Целые штуки и месяцы, точные единицы, low <= value <= high, basis до 110 знаков. "
                        "Не дублируй маркетинг, API и срок запуска из sales. Вне разовых лицензий опусти sales. "
                        "Кратко опиши риски в analysis, предложи sector."
                    )
                if prompt.version == "6":
                    context["instruction"] += (
                        " В search_topics выбери из схемы поисковые запросы по продукту и сфере для сравнения "
                        "конкурентов, зарплат, облака и API. В drivers оцени clients (платящие организации), "
                        "subscription (средняя плата за организацию в месяц в рублях), paid_units на организацию, "
                        "billing_months, рост и отток за месяц в процентах (growth, churn), unit_cost в рублях "
                        "за единицу в месяц. Все эти гипотезы вне расчёта. Не копируй ориентиры как оценки. "
                        "D12 лицензии за год, D22 и D23 за товарную продажу, D9 за месяц."
                    )
                if cfg.role == "A-10":
                    context["instruction"] += " Сначала estimates. До 4 оценок, basis до 100 знаков, analysis до 450 знаков. Не дублируй их в observations. proposals только для прямо подтверждённых разовых цен и продаж с точной цитатой. Иначе пустой список."
            if cfg.role == "A-10" and "A-03" in env.inputs:
                lead = env.inputs["A-03"] or {}
                for item in lead.get("estimates", []):
                    catalog_fields.pop(item["parameter_id"], None)
                if lead.get("sales"):
                    context["instruction"] += " Проверь сопоставимость разовых лицензий на устройство, сроки, скидки и услуги. Не оценивай подписки."
                    context["license_base"] = lead["sales"]["cases"][1]
                context["lead"] = {
                    "mvp": {item["parameter_id"]: item["value"] for item in lead.get("estimates", [])},
                    "hypotheses": {item["key"]: item["base"] for item in lead.get("drivers", [])},
                }
        if not specialist and policy.provider != "mock":
            context["project_description"] = conn.execute(
                text("""SELECT description FROM project_versions
                    WHERE id=:version AND project_id=:project"""),
                dict(version=env.row["input_version"], project=env.row["project_id"]),
            ).scalar_one()
        from .pilot_project import PROMPT as INTAKE_PROMPT, observations, preparation

        confirmed = []
        if prompt.id == INTAKE_PROMPT.id:
            confirmed = conn.execute(text("SELECT confirmed_keys FROM intake_run_context WHERE workflow_id=:id"),
                                     dict(id=env.row["id"])).scalar() or []
            if confirmed:
                context["confirmed_parameters"] = confirmed
        if specialist:
            feedback = [
                value for value in env.inputs.values()
                if value.get("kind") == "review_revision_feedback"
            ]
            if feedback:
                context["feedback"] = feedback
        if prompt.id == "project_dialogue":
            from .dialogue import bounded
            frozen=conn.execute(text("SELECT data FROM workflow_events WHERE workflow_id=:id AND event='DIALOGUE'"),dict(id=env.row["id"])).scalar()
            if not frozen or frozen["fixture"] != (env.settings.environment=="test" and env.settings.browser_mock_ai):
                raise Blocked("DIALOGUE_UNAVAILABLE")
            context=frozen["turn"] if frozen["turn"].get("method") in ("IFTP-2.0-research","IFTP-2.1-research","IFTP-2.1.1-research","IFTP-2.2-research") else bounded(context["project_description"],frozen["turn"])
        if planning and cfg.role == "A-03":
            # Use project facts first. Market extracts belong to the market role.
            context["inputs"] = {key: item for key, item in evidence.items() if item["kind"] != "research"}
            context.pop("prototype_financial_engine", None)
        if context.get("method") not in ("IFTP-2.0-research","IFTP-2.1-research","IFTP-2.1.1-research","IFTP-2.2-research") and (env.row["name"]=="project_analysis" or prompt.id=="project_dialogue" or prompt.id==INTAKE_PROMPT.id):
            from .markets import lookup,brief
            market=brief(lookup(conn,env.row["project_id"],env.row["input_version"]))
            if market:
                context["industry"]=market
                if planning:
                    from .sector_product import catalog
                    context["sector_inputs"]={k:[label,u] for k,(_,label,u) in catalog(lookup(conn,env.row["project_id"],env.row["input_version"])).items()}
                    context["instruction"]="Ты экономист IT-проекта. Верни analysis о продукте и монетизации. Не заполняй sales, не моделируй разовую продажу лицензий. Дай 4–8 разных гипотез с обоснованием и low <= value <= high. Сроки в целых месяцах. Используй search_topics из схемы. Период задан названием и единицей входа. Привяжи estimates к описанию, плательщику и частоте использования. Включи цель первого года и отраслевой тариф из sector_inputs. Используй их вместо estimate_catalog. Единицы строго по списку, отраслевые доли 0–1, финансовые ставки в процентах. Дай обоснование. Оцени команду, сроки и инвестиции, цену, объём и прямые затраты."
                    if cfg.role=="A-10":
                        context["instruction"]="Монетизация и затраты продукта. В estimates дай до 8 гипотез с интервалом. Для команды key=t:роль:численность:месяцНайма (например t:be:2:1), value оклад, unit ₽/чел./мес. Роли arch,be,fe,data,ops,qa,ml,pm,sec,edu,sales,ba,chain. Остальные статьи по sector_inputs: CAPEX, маркетинг, управление, инфраструктура, вклад. Не дублируй ФОТ. Без sales."
                context["instruction"]=context.get("instruction","")+" Учитывай отрасль и риск industry. Задай профильный вопрос. Сравни цены в указанных единицах. Не смешивай альтернативные тарифы."
        if context.get("sector_inputs"):
            # Avoid competing legacy Excel units in industry estimation.
            context.pop("estimate_catalog", None)
            for field in ("first_year","missing_finance","drivers","illustrative_som"):
                if len(encode(context))<=min(policy.context_chars,8000):
                    break
                context["industry"].pop(field,None)
        from .finance_adapter import encode as wire_json
        message = wire_json(context) if prompt.id == "project_dialogue" else encode(context)
        with execution(
            conn, env, policy,
            AgentSyntheticProvider(
                fixtures=env.settings.financial_agent_fixture
                and env.settings.environment == "test"
                and env.settings.database_url.get_secret_value()
                .rsplit("/", 1)[-1]
                .startswith("kontur_test_f11_")
            )
            if specialist
            else SyntheticProvider(),
            preserve_review=(env.row["name"] == "project_analysis" and specialist) or prompt.id=="project_dialogue",
            synthetic_two_cycles=specialist and two_cycle_budget(env, route),
        ) as gateway:
            result = gateway.invoke(
                role=cfg.role,
                prompt_id=cfg.prompt,
                message=message,
                key=str(env.token),
                project=str(env.row["project_id"]),
                user=str(env.row["owner_id"]),
                workflow=workflow,
                policy_version=cfg.policy_revision,
                prompt_version=cfg.prompt_revision,
            )
    if result["status"] != "SUCCEEDED":
        raise Blocked("AI_" + result["status"])
    if specialist:
        from .financial_agents import evaluate_analysis

        validator = evaluate_analysis if env.row["name"] == "project_analysis" else evaluate
        raw = dict(result["result"])
        sales = raw.pop("sales", None)
        topics = raw.pop("search_topics", []) if prompt.version in ("6","7") else []
        sector = raw.pop("sector", "") if planning else ""
        analysis = raw.pop("analysis", "") if planning else ""
        sector_items={}
        team=[]
        if planning:
            if context.get("sector_inputs"):
                from .sector_product import checked,team_estimates
                team=team_estimates(raw["estimates"])
                with env.engine.connect() as current:
                    sector_items=checked(lookup(current,env.row["project_id"],env.row["input_version"]),raw["estimates"])
            from collections import Counter
            keys = Counter(i["key"] for i in raw["estimates"])
            raw.setdefault("proposals", [])
            raw["estimates"] = [i for i in raw["estimates"] if keys[i["key"]] == 1 and i["key"] in catalog_fields
                                and i["unit"] == catalog_fields[i["key"]][1]
                                and 0 <= i["low"] <= i["value"] <= i["high"]]
        drivers = business_drivers(raw.pop("drivers")) if business else []
        estimates = checked_estimates(raw.pop("estimates"), catalog_fields) if enhanced else []
        evaluated = validator(cfg.role, raw, evidence, prototype_units=project_prototype_units(env))
        if planning:
            if sales:
                evaluated["sales"] = sales
                drivers = []
            if team:
                evaluated["team"]=team
            if sector_items:
                evaluated["sector_items"]=sector_items
            evaluated["sector"] = sector
            if topics:
                evaluated["search_topics"] = topics
            evaluated["analysis"] = analysis
            for estimate in estimates:
                original = next(i for i in result["result"]["estimates"] if i["key"] == estimate["parameter_id"])
                estimate.update(interval=[original["low"], original["high"]], confidence=original["confidence"])
        if enhanced and raw["status"] in ("PROPOSED", "INSUFFICIENT_DATA"):
            evaluated["estimates"] = estimates
            if business:
                evaluated["drivers"] = drivers
        return {**evaluated, "configuration": result["configuration"], "provider": policy.provider}
    if prompt.id == INTAKE_PROMPT.id:
        found = observations(result["result"], context.get("project_description", ""), confirmed)
        answered = set(confirmed) | {item["parameter"] for item in found}
        result["observations"] = found
        result["parameter_preparation"] = [
            item for item in preparation(result["result"]) if item["parameter"] not in answered
        ]
    return {"kind": "ai_proposal", "provider": policy.provider, **result}


class AgentSyntheticProvider(SyntheticProvider):
    def __init__(self, *, fixtures=False):
        self.fixtures = fixtures

    def complete(self, call, route):
        result = super().complete(call, route)
        payload = {"status": "INSUFFICIENT_DATA", "observations": [], "proposals": []}
        if self.fixtures:
            evidence = json.loads(call.message)["inputs"]
            for value in ("12", "13"):
                quote = f"Тестовый горизонт — {value} месяцев."
                match = next(
                    (key for key, source in evidence.items() if quote in source["text"]), None
                )
                if match is None:
                    continue
                reference = dict(id=match, quote=quote)
                payload["status"] = "PROPOSED"
                payload["observations"].append(
                    dict(text=quote, category="SOURCE", sources=[reference])
                )
                if call.role == "A-06":
                    payload["proposals"].append(
                        dict(
                            parameter_id="P-1-H4",
                            value=value,
                            value_type="numeric",
                            unit="месяц",
                            currency=None,
                            region="RU" if "confirmed_applicability" in evidence[match] else None,
                            applicable_on="2026-01-01" if "confirmed_applicability" in evidence[match] else None,
                            rationale="Синтетический тест",
                            sources=[reference],
                            uncertainty="HIGH",
                        )
                    )
        result["choices"][0]["message"]["content"] = encode(payload)
        return result


class ReviewSyntheticProvider(SyntheticProvider):
    def complete(self, call, route):
        result = super().complete(call, route)
        result["choices"][0]["message"]["content"] = encode(
            dict(verdict="CLEAR", reason="Синтетическое заключение.")
        )
        return result


def review_snapshot(env, cfg):
    from .independent_review import snapshot

    return snapshot(env, cfg)


def review_feedback(env, cfg):
    from .independent_review import revision_feedback

    return revision_feedback(env, cfg)


def financial_review(env, cfg):
    from .independent_review import VERSION, Opinion, arbitration, response_schema, review_inputs
    from .independent_review import system_prompt

    snap, reviews, message = review_inputs(env, cfg.role)
    workflow = str(env.row["id"])
    opinion, failure, configuration = None, None, None
    try:
        if "calculated_scenarios" in snap and not snap["proposals"]:
            raise Blocked("NO_APPLIED_ESTIMATES")
        with env.engine.begin() as conn:
            conn.execute(
                text("SELECT id FROM workflows WHERE id=:id FOR UPDATE"), dict(id=workflow)
            )
            previous = conn.execute(
                text("SELECT reserved FROM ai_calls WHERE id=:key"), dict(key=str(env.token))
            ).scalar_one_or_none()
            _, body = selected(conn, "role", cfg.role, cfg.policy_revision)
            policy = RolePolicy.model_validate(body)
            _, body = selected(conn, "prompt", cfg.prompt, cfg.prompt_revision)
            prompt = Prompt.model_validate(body)
            if (prompt.system != system_prompt(cfg.role) or prompt.version != VERSION
                or prompt.response != response_schema()):
                raise Blocked("REVIEW_PROMPT_REQUIRED")
            if env.settings.live_ai_pilot_budget_rub is not None and policy.provider != "mock":
                route = pilot_route(policy.model)
            else:
                _, catalog = selected(conn, "catalog", policy.catalog_version, 1)
                model = next((value for value in catalog if value["id"] == policy.model), None)
                provider = next(
                    (p for p in (model or {}).get("providers", []) if p["name"] == policy.provider),
                    None,
                )
                if provider is None:
                    raise Blocked("REVIEW_ROUTE_REQUIRED")
                route = route_from_catalog(model, provider)
            bound = route.reserve(Call(
                key=str(env.token), model=route.model, system=prompt.system, message=message,
                max_tokens=policy.output_tokens, response_schema=prompt.response,
            ))
            if bound > cfg.max_reserve_rub and not pilot_accounting(env):
                raise Blocked("REVIEW_ROLE_BUDGET")
            if previous is None:
                workflow_capacity(conn, env, workflow, bound)
            with execution(
                conn, env, policy, ReviewSyntheticProvider(), preserve_review=True,
                synthetic_two_cycles=two_cycle_budget(env, route),
            ) as gateway:
                result = gateway.invoke(
                    role=cfg.role, prompt_id=cfg.prompt, message=message, key=str(env.token),
                    project=str(env.row["project_id"]), user=str(env.row["owner_id"]), workflow=workflow,
                    policy_version=cfg.policy_revision, prompt_version=cfg.prompt_revision,
                )
            if result["status"] == "SUCCEEDED":
                candidate = Opinion.model_validate(result["result"])
                if set(candidate.source_ids) - snap["evidence"].keys():
                    raise Blocked("REVIEW_UNKNOWN_SOURCE")
                if candidate.verdict != "CLEAR" and candidate.field is None:
                    raise Blocked("REVIEW_MISSING_FIELD")
                opinion = candidate.model_dump(mode="json")
                configuration = result["configuration"]
            else:
                failure = "AI_" + result["status"]
    except CircuitOpen:
        failure = "CIRCUIT_OPEN"
    except Blocked as exc:
        failure = str(exc)
    except ValueError:
        failure = "REVIEW_CONFIGURATION_OR_LIMIT"
    audit = dict(
        id=str(env.token), role=cfg.role, version=VERSION,
        policy_revision=cfg.policy_revision, prompt_revision=cfg.prompt_revision,
        configuration=configuration, technical_error=failure,
    )
    if cfg.role == "A-17":
        return {**arbitration(snap, reviews, opinion, review_id=audit["id"]), "referee": audit}
    return dict(
        kind="review_opinion", snapshot_id=snap["id"], opinion=opinion, **audit
    )


def investment_input(env, cfg):
    from .investment_analysis import snapshot

    return snapshot(env, cfg)


class InvestmentSyntheticProvider(SyntheticProvider):
    def complete(self, call, route):
        from .investment_analysis import CODES

        result = super().complete(call, route)
        references = json.loads(call.message)["references"]
        result["choices"][0]["message"]["content"] = encode(
            dict(
                status="OBSERVED" if references else "INSUFFICIENT_DATA",
                code=CODES[call.role][0] if references else None,
                references=references,
            )
        )
        return result


def investment_role(env, cfg):
    from .investment_analysis import Opinion, VERSION, role_context, system_prompt, validate_opinion

    snapshot = next(iter(env.inputs.values()))
    workflow = str(env.row["id"])
    audit = dict(kind="investment_opinion", id=str(env.token), role=cfg.role,
                 snapshot_id=snapshot["id"], version=VERSION,
                 context_digest=None)
    try:
        with env.engine.begin() as conn:
            conn.execute(text("SELECT id FROM workflows WHERE id=:id FOR UPDATE"), dict(id=workflow))
            policy = RolePolicy.model_validate(selected(conn, "role", cfg.role, cfg.policy_revision)[1])
            context = role_context(snapshot, cfg.role, include_calculation=policy.provider != "mock")
            if env.row["name"]=="project_analysis":
                from .markets import lookup,brief
                industry=brief(lookup(conn,env.row["project_id"],env.row["input_version"]))
                if industry:
                    context["industry"]={k:industry[k] for k in ("name","tariff","question","risk","unit")}
                    for optional in ("market_sources","hypotheses_not_in_calculations","industry"):
                        if len(encode(context))<=min(policy.context_chars,8000):
                            break
                        context.pop(optional,None)
            message = encode(context)
            audit["context_digest"] = sha256(message.encode()).hexdigest()
            prompt = Prompt.model_validate(selected(conn, "prompt", cfg.prompt, cfg.prompt_revision)[1])
            from .investment_analysis import analyst_prompt, ReasonedOpinion, reasoned
            enhanced = snapshot.get("prototype") and prompt.version == "2"
            if enhanced:
                if prompt.system != analyst_prompt(cfg.role) or prompt.response != ReasonedOpinion.model_json_schema():
                    raise ValueError("unapproved analyst prompt")
            elif (prompt.system != system_prompt(cfg.role) or prompt.version != VERSION
                or prompt.response != Opinion.model_json_schema()):
                raise ValueError("investment requires pinned configuration")
            if env.settings.live_ai_pilot_budget_rub is not None and policy.provider != "mock":
                route = pilot_route(policy.model)
            else:
                _, catalog = selected(conn, "catalog", policy.catalog_version, 1)
                model = next((item for item in catalog if item["id"] == policy.model), None)
                provider = next((p for p in (model or {}).get("providers", []) if p["name"] == policy.provider), None)
                if provider is None:
                    raise ValueError("investment route unavailable")
                route = route_from_catalog(model, provider)
            bound = route.reserve(Call(
                key=str(env.token), model=route.model, system=prompt.system, message=message,
                max_tokens=policy.output_tokens, response_schema=prompt.response,
            ))
            if not conn.execute(text("SELECT 1 FROM ai_calls WHERE id=:id"), {"id": str(env.token)}).scalar():
                workflow_capacity(conn, env, workflow, bound)
            with execution(conn, env, policy, InvestmentSyntheticProvider(), preserve_review=True) as gateway:
                call = gateway.invoke(
                    role=cfg.role, prompt_id=cfg.prompt, message=message, key=str(env.token),
                    project=str(env.row["project_id"]), user=str(env.row["owner_id"]), workflow=workflow,
                    policy_version=cfg.policy_revision, prompt_version=cfg.prompt_revision,
                )
            if call["status"] != "SUCCEEDED":
                return {**audit, "status": "TECHNICAL_ERROR", "error": "AI_" + call["status"]}
            try:
                opinion = (reasoned if enhanced else validate_opinion)(cfg.role, call["result"], context)
            except ValueError:
                return {**audit, "status": "TECHNICAL_ERROR", "error": "INVALID_INVESTMENT_OPINION"}
            return {**audit, **opinion.model_dump(mode="json"), "model": call["model"],
                    "configuration": call["configuration"]}
    except Blocked as exc:
        return {**audit, "status": "TECHNICAL_ERROR", "error": str(exc)}
    except CircuitOpen:
        return {**audit, "status": "TECHNICAL_ERROR", "error": "CIRCUIT_OPEN"}
    except ValueError:
        return {**audit, "status": "TECHNICAL_ERROR", "error": "INVESTMENT_CONFIGURATION_OR_LIMIT"}


def investment_result(env, cfg):
    from .investment_analysis import assemble

    return assemble(env)


def project_evidence(env, cfg):
    from .project_analysis import NAME, evidence, market_evidence, stored

    if env.row["name"] != NAME:
        raise Blocked("PROJECT_ANALYSIS_REQUIRED")
    with env.engine.connect() as conn:
        snapshot = stored(conn, env.row["id"])["snapshot"]
        research_state = None
    if snapshot.get("planned_search") and "A-03" in env.inputs:
        from .research_jobs import planned_query
        from fastapi import HTTPException

        project_id = env.row["project_id"]
        if not env.settings.web_research_allowed(env.row["owner_id"]):
            return {**evidence(snapshot), "research_state": "FAILED"}
        query = planned_query(snapshot["description"], env.inputs["A-03"].get("search_topics", []))
        if not query.startswith("CLM "):
            query = snapshot.get("industry",{}).get("query") or query
        spec = Specification(query=query, category="business_plan", region="Россия",
                             urls=snapshot.get("research_urls", []), cache=True)
        try:
            with env.engine.begin() as conn:
                snapshot["research_job"] = create_job(conn, project_id, env.token, spec.model_dump(mode="json"))["id"]
        except HTTPException as error:
            if error.status_code != 429:
                raise
            return {**evidence(snapshot), "research_state": "FAILED"}
    with env.engine.connect() as conn:
        if snapshot.get("research_job"):
            project = env.row["project_id"]
            research = job(conn, project, snapshot["research_job"])
            research_state = research["state"]
            if research_state in ("WAITING", "RUNNING"):
                raise Waiting()
            snapshot["research"] = (
                market_evidence(conn, project, research["id"])
                if research_state in ("COMPLETE", "PARTIAL") else []
            )
        return {**evidence(snapshot), "research_state": research_state}


def prototype_scenario_batch(env, cfg):
    from fastapi import HTTPException

    from .calculations import AutomaticPrototypeScenarios, SCENARIO_NAMES, scenario_batch
    from .project_analysis import NAME, stored

    owner = env.row["owner_id"]
    if env.row["name"] != NAME or str(owner) != env.settings.research_owner:
        raise Blocked("PROTOTYPE_SCENARIOS_NOT_AUTHORIZED")
    with env.engine.begin() as conn:
        snapshot = stored(conn, env.row["id"])["snapshot"]
        if snapshot.get("iftp2"):
            from .agent_replay import batch as replay_batch
            return replay_batch(env)
        if not snapshot.get("calculate_prototype"):
            raise Blocked("PROTOTYPE_SCENARIOS_NOT_AUTHORIZED")
        source = snapshot.get("source_scenario")
        revision = next((item["revision"] for item in snapshot["drafts"]
                         if item["scope"] == "prototype:" + (source or "")), 0)
        data = AutomaticPrototypeScenarios(version_id=env.row["input_version"], scenario_id=source, draft_revision=revision, accepted=True)
        from .workflow_state import steps

        slots = steps(conn, env.row["id"])
        from .markets import lookup
        industry=lookup(conn,env.row["project_id"],env.row["input_version"])
        if industry and env.settings.prototype_finance_enabled:
            from .sector_product import batch_for_market
            return batch_for_market(conn,env,industry,slots)
        commercial = slots.get("A-10", {}).get("result") or {}
        review = slots.get("A-17", {}).get("result") or {}
        estimation_gaps = {"NO_PROPOSAL", "MISSING_APPLICABILITY", "CURRENCY_UNCONFIRMED"}
        estimation_allowed = review.get("status") == "REQUIRES_CLARIFICATION" and all(
            item["problem"] in estimation_gaps for item in review.get("feedback", [])
        )
        proposals = commercial.get("proposals", []) if (
            commercial.get("status") == "PROPOSED" and
            (review.get("status") == "APPROVED_FOR_USER_REVIEW" or estimation_allowed)
        ) else []
        # Missing reviewer prose is not a veto on independently typed prototype hypotheses.
        if snapshot.get("investment_pipeline") in (7, 8):
            # Only typed hypotheses enter this unapproved prototype. Evidence proposals stay gated.
            proposals = [item for role in ("A-03", "A-10")
                         for item in (slots.get(role, {}).get("result") or {}).get("estimates", [])]
        elif review.get("status") in {"APPROVED_FOR_USER_REVIEW", "REQUIRES_CLARIFICATION"} or (
            snapshot.get("investment_pipeline") == 6 and review.get("status") == "TECHNICAL_ERROR"
            and not review.get("conflicts") and not any(
                item.get("problem") in {"REJECT", "CONFLICT"} or item.get("basis") == "CRITICAL"
                for item in review.get("feedback", []))
        ):
            proposals = [*proposals, *(item for role in ("A-03", "A-10")
                         for item in (slots[role]["result"] or {}).get("estimates", []))]
        from .license_sales import device_project
        sales = (slots.get("A-03", {}).get("result") or {}).get("sales")
        if device_project(snapshot["description"]):
            if not sales:
                raise Blocked("LICENSE_VOLUME_REQUIRED")
            proposals = [p for p in proposals if p.get("parameter_id") not in
                         {"P-4-D22", "P-4-D23", "P-1-H5"}]
        else:
            sales = None
        try:
            batch = scenario_batch(env.row["project_id"], data, env.settings, env.token, conn,
                                   proposals=proposals, analysis_run=env.row["id"],
                                   plan_description=snapshot["description"], sales=sales)
        except HTTPException as error:
            if sales and error.status_code == 422:
                raise Blocked("LICENSE_VOLUME_REQUIRED") from error
            raise Blocked("CALCULATION_RATE_LIMIT" if error.status_code == 429 else
                          "PROTOTYPE_SCENARIOS_INPUTS_CHANGED" if error.status_code == 409 else
                          "PROTOTYPE_SCENARIOS_UNAVAILABLE") from error
    scenarios = [dict(name=name, **calculation_result(env, calculation))
                 for name, calculation in zip(SCENARIO_NAMES, batch["jobs"], strict=True)]
    with env.engine.connect() as conn:
        baseline = conn.execute(text("SELECT snapshot FROM calculation_inputs WHERE job_id=:id"),
                                {"id": batch["jobs"][1]}).scalar_one()
    from .finance_adapter import bundle
    from .prototype_inputs import fields

    catalog = {field["key"]: field for field in fields(bundle(env.settings.research_bundle)[0])}
    origins = baseline["workflow_provenance"].get("input_origins", {})
    applied = [dict(parameter=key, label=catalog[key]["label"], unit=catalog[key]["unit"],
                    value=baseline["prototype_inputs"][key], rationale=origin["rationale"],
                    interval=origin.get("interval"), confidence=origin.get("confidence"))
               for key, origin in origins.items() if origin["source"] == "ai_estimate"
               and (snapshot.get("investment_pipeline") not in (7, 8) or origin.get("analysis_run") == str(env.row["id"]))]
    missing = snapshot.get("investment_pipeline") in (7, 8) and not applied
    profile = baseline["workflow_provenance"].get("sales")
    if profile:
        from .license_sales import actual
        with env.engine.connect() as conn:
            for scenario, job in zip(scenarios, batch["jobs"], strict=True):
                inputs, trace = conn.execute(text("""
                    SELECT i.snapshot->'prototype_inputs', r.trace FROM calculation_inputs i
                    JOIN calculation_results r ON r.job_id=i.job_id WHERE i.job_id=:job
                """), dict(job=job)).one()
                scenario["license"] = actual(inputs, trace)
    return dict(kind="prototype_scenario_batch", sales=profile, technical_error="NO_APPLIED_ESTIMATES" if missing else None,
                version_id=str(batch["version_id"]),
                scenarios=scenarios, applied_estimates=applied,
                drivers=[driver for role in ("A-03", "A-10")
                         for driver in (slots.get(role, {}).get("result") or {}).get("drivers", [])])


def verify(env, cfg):
    return {
        "kind": "technical_check",
        "inputs": list(env.inputs),
        "complete": all(v is not None for v in env.inputs.values()),
    }


def controlled_opinion(env, cfg):
    from .agent_replay import evaluate
    return evaluate(env, cfg)


EXECUTORS: dict[str, StepExecutor] = {
    "controlled_opinion": controlled_opinion,
    "mock": mock,
    "project_evidence": project_evidence,
    "prototype_scenario_batch": prototype_scenario_batch,
    "document": document,
    "research": research,
    "search": search,
    "calculate": calculate,
    "approved_experiment": approved_experiment,
    "ai": ai,
    "financial_agent": ai,
    "verify": verify,
    "investment_input": investment_input,
    "investment_role": investment_role,
    "investment_result": investment_result,
    "review_snapshot": review_snapshot,
    "review_feedback": review_feedback,
    "financial_review": financial_review,
}
