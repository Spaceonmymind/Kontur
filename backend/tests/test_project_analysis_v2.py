import pytest
from kontur.investment_analysis import reasoned
from kontur.prototype_inputs import checked_estimates
from kontur.workflow_api import continuation


def test_new_opinion_is_grounded():
    context = {"references": ["M-NPV"]}
    raw = dict(status="OBSERVED", references=["M-NPV"], code="METRIC_REVIEW",
               conclusion="Расходы до запуска", reasoning="Поступления отложены",
               assumptions="Продажи после запуска", risk="Срыв сроков", uncertainty="HIGH",
               recommendation="Проверить спрос", confirmation="Подписанные заявки")
    assert reasoned("A-18", raw, context).reasoning == raw["reasoning"]
    for change in (dict(references=["unknown"]), dict(reasoning="NPV 99"),
                   dict(risk="https://invalid"), dict(conclusion="")):
        with pytest.raises(ValueError):
            reasoned("A-18", {**raw, **change}, context)


def test_estimates_cannot_overwrite_unmapped_or_duplicate_fields():
    catalog = {"team": ["team", "чел.", 2]}
    item = dict(key="team", value=3, basis="Expert estimate")
    assert checked_estimates([item], catalog)[0]["hypothesis"]
    for change in [dict(value=2.5), dict(value=7), dict(key="price"), dict(basis=" ")]:
        assert not checked_estimates([{**item, **change}], catalog)
    assert not checked_estimates([item, item], catalog)


def test_continuation_excludes_all_attempted_calls():
    records = {name: {"result": {"kind": name}} for name in ("investment_inputs", "investment_report")}
    roles = [dict(role="A-13", sent=True, outcome="AI_UNKNOWN"),
             dict(role="A-18", sent=True, outcome="INVALID_INVESTMENT_OPINION"),
             dict(role="A-19", sent=True, outcome="OBSERVED"),
             dict(role="A-20", sent=False, outcome="CIRCUIT_OPEN")]
    assert continuation(records, roles) == ["A-20"]


def test_locked_inputs_and_bounds(monkeypatch):
    from kontur import prototype_inputs as profile

    key = "P-3-D22"
    monkeypatch.setattr(profile, "fields", lambda _: [
        dict(key=key, default=2, label="UX", unit="чел.")])
    item = dict(parameter_id=key, hypothesis=True, unit="чел.", value=1, rationale="Pilot design")
    for metadata in [dict(locked=True, source="excel"), dict(source="manual")]:
        values, origins = profile.apply_agent_proposals({}, {key: 2}, {key: metadata}, [item])
        assert values[key] == 2 and origins[key] == metadata


def test_market_continuation_does_not_repeat_unknown_or_revise_completed_review():
    records = {name: {"result": {"kind": name}} for name in ("investment_inputs", "investment_report")}
    roles = [dict(role="A-03", sent=True, outcome="AI_UNKNOWN"),
             dict(role="A-05", sent=False, outcome="CIRCUIT_OPEN"),
             dict(role="A-13", sent=False, outcome="CIRCUIT_OPEN")]
    assert continuation(records, roles) == ["A-05", "A-13"]
    roles[-1].update(sent=True, outcome="AI_UNKNOWN")
    assert not continuation(records, roles)


def test_calculated_review_uses_only_applied_inputs():
    import json
    from types import SimpleNamespace

    from kontur.independent_review import review_inputs, snapshot

    batch = dict(kind="prototype_scenario_batch", applied_estimates=[
        dict(parameter="P-1-H5", label="Месяц реализации", unit="месяц", value=15,
             rationale="Интеграции до запуска")],
        scenarios=[dict(id=str(n), name=str(n), state="SUCCEEDED", metrics={"NPV": {"value": n}})
                   for n in (-1, 0, 1)])
    author = dict(kind="financial_agent_result", role="A-03", proposals=[],
                  estimates=[dict(parameter_id="locked", value=100)])
    env = SimpleNamespace(token="snapshot", inputs={"A-03": author, "scenarios": batch})
    snap = snapshot(env, SimpleNamespace(previous_run=None))
    env.inputs = {"review": snap}
    for role in ("A-13", "A-14", "A-15", "A-16"):
        context = json.loads(review_inputs(env, role)[2])
        assert [p["parameter_id"] for p in context["proposals"]] == ["P-1-H5"]
        assert context["proposals"][0]["review"] == "PROTOTYPE_ONLY"
        assert [s["metrics"]["NPV"] for s in context["calculated_scenarios"]] == [-1, 0, 1]
        assert "unconfirmed_prototype_estimates" not in context


def test_empty_calculated_review_skips_gateway():
    from types import SimpleNamespace

    from kontur.workflow_executors import financial_review

    snap = dict(kind="review_snapshot", id="s", proposals=[], issues=[], conflicts=[], calculated_scenarios=[])
    env = SimpleNamespace(inputs={"review": snap}, token="test", row={"id": "test"})
    result = financial_review(env, SimpleNamespace(role="A-13", policy_revision=1, prompt_revision=1))
    assert result["opinion"] is None and result["technical_error"] == "NO_APPLIED_ESTIMATES"


def test_subscription_economics_are_bounded_and_outside_excel():
    from kontur.financial_agents import business_drivers, plan_schema
    from kontur.prototype_inputs import ESTIMATE_KEYS

    schema = plan_schema(suggest=True, commercial=True)
    keys = schema["properties"]["drivers"]["items"]["properties"]["key"]["enum"]
    assert {"churn", "billing_months", "paid_units", "unit_cost", "subscription", "clients"} <= set(keys)
    assert not set(keys).intersection(set().union(*ESTIMATE_KEYS.values()))
    for name, value in [("churn", 101), ("paid_units", 1.5), ("billing_months", 0)]:
        assert not business_drivers([dict(key=name, low=value, base=value, high=value, basis="Гипотеза")])
    assert not checked_estimates([dict(key="server", value=100, basis="Как в книге")],
                                 {"server": ["Сервер", "₽", 100]})


def test_public_search_plan_and_comparability():
    from kontur.research_jobs import planned_query
    from kontur.project_analysis import market_item

    query = planned_query("Секретный клиент, защита облака", ["стоимость API лицензии", "https://private"])
    assert "CSPM" in query and "стоимость API лицензии" in query
    assert "Секретный" not in query and "private" not in query
    price = "72000 ₽ в год за рекрутера"
    url = "https://potok.io/tariffs_potok/"
    assert market_item(url, price, "подбор персонала")["tariff"]["rubles"] == 72000
    for quote, product in [(price, "CRM"), (price + " USD", "HR"), ("100 ₽", "HR")]:
        assert market_item(url, quote, product)["tariff"] is None


def test_planning_seed_yields_to_valid_estimate_only(monkeypatch):
    from kontur import prototype_inputs as profile

    key = "P-2-C7"
    monkeypatch.setattr(profile, "fields", lambda _: [dict(key=key, default=10, label="Сервер", unit="шт.")])
    monkeypatch.setattr(profile, "apply", lambda *_: None)
    item = dict(parameter_id=key, hypothesis=True, unit="шт.", value=12, rationale="Объём событий")
    seed = dict(source="planning", confirmed=False, applicability="PROTOTYPE_ONLY", rationale="Пилот")
    values, origins = profile.apply_agent_proposals({}, {key: 5}, {key: seed}, [item])
    assert values[key] == 12 and origins[key]["replaced_planning"]["value"] == 5
    for change in (dict(locked=True), dict(confirmed=True), dict(source="manual"), dict(source="confirmed_ai")):
        values, _ = profile.apply_agent_proposals({}, {key: 5}, {key: {**seed, **change}}, [item])
        assert values[key] == 5
