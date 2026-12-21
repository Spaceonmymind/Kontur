import json

import httpx
from jsonschema import Draft202012Validator

from kontur.ai_gateway import Call, Polza, pilot_route
from kontur.financial_agents import evaluate_analysis, plan_schema, recover_plan
from kontur.pilot_policy import HOLD, MODEL, policy
from kontur.prototype_inputs import checked_estimates


def test_opus_without_web_and_partial_format():
    schema = plan_schema()
    estimate = dict(key="P-1-H5", value=15, low=12, high=18, unit="месяц",
                    origin="hypothesis", basis="Срок пилота с интеграцией CRM", confidence="LOW")
    raw = dict(status="INSUFFICIENT_DATA", analysis="Гипотеза о сроках пилота",
               observations=[], drivers=[], estimates=[estimate, {"key": "other"}])
    sent = []

    def respond(request):
        payload = json.loads(request.content)
        assert payload["model"] == MODEL and payload["max_tokens"] == 1536
        assert payload["response_format"]["json_schema"]["strict"]
        assert "provider" not in payload
        sent.append(request.url.path)
        return httpx.Response(200, json=dict(model=MODEL, choices=[dict(
            finish_reason="stop", message=dict(content=json.dumps(raw)))]))

    client = Polza("fixture", transport=httpx.MockTransport(respond))
    call = Call(key="test", model=MODEL, message="CRM", system="IT", role="A-03",
                response_schema=schema, max_tokens=policy(1536)["output_tokens"])
    assert pilot_route(MODEL).reserve(call) == HOLD
    response = client.complete(call, pilot_route(MODEL))
    client.client.close()
    assert sent == ["/api/v1/chat/completions"]
    recovered = recover_plan(json.loads(response["choices"][0]["message"]["content"]), schema)
    Draft202012Validator(schema).validate(recovered)
    assert recovered["analysis"] == raw["analysis"]
    assert recovered["estimates"] == [estimate]
    assert checked_estimates(recovered["estimates"], {"P-1-H5": ["Срок", "месяц", 18]})[0]["value"] == 15
    assert evaluate_analysis("A-03", dict(status="INSUFFICIENT_DATA", observations=[], proposals=[]), {})["status"] == "INSUFFICIENT_DATA"


def test_bad_citation_does_not_invalidate_an_unverified_hypothesis():
    from kontur.financial_agents import business_drivers
    schema = plan_schema("A-10")
    raw = dict(status="PROPOSED", analysis="Гипотеза для пилота", proposals=[],
               observations=[dict(text="Отклонить", category="SOURCE",
                                  sources=[dict(id="description", quote="Придуманная цитата")])],
               drivers=[dict(key="clients", low=1, base=2, high=3, basis="Два пилотных клиента")], estimates=[])
    Draft202012Validator(schema).validate(raw)
    plan = recover_plan(raw, schema)
    facts = evaluate_analysis("A-10", {k: plan[k] for k in ("observations", "status", "proposals")},
                              {"description": {"text": "CRM"}})
    assert not facts["observations"] and "unverified source" in facts["validation_errors"]
    assert plan["analysis"] and business_drivers(plan["drivers"])[0]["base"] == 2


def test_analysis_assigns_one_policy_and_funds_review():
    from kontur.project_analysis import definition

    class Registry:
        def execute(self, query, values):
            if values["kind"] == "role":
                assert json.loads(values["body"])["model"] == MODEL
            return self

        def scalar(self):
            return 1

    dag = definition(Registry(), dict(research=[], research_job="job", investment_pipeline=5,
                                      calculate_prototype=True))
    checks = [s.executor for s in dag.steps if s.executor.kind == "financial_review"]
    assert len(checks) == 5 and all(c.max_reserve_rub >= HOLD for c in checks)
    assert dag.budget_rub == HOLD * dag.max_ai_calls and dag.max_ai_calls == 13
    assert dag.retries == 0
