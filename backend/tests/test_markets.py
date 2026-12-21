import json
import httpx
import pytest
from fastapi import HTTPException
from kontur.ai_gateway import Call, Polza, pilot_route
from kontur.markets import CAT, PROFILES, Choice, apply_cost, brief, build
from kontur.pilot_policy import MODEL


@pytest.mark.parametrize(
    "key,count,unit",
    zip(
        PROFILES,
        [17, 18, 17, 19, 19],
        ["клиентов", "клиентов", "участников", "обучающихся", "инициатив"],
        strict=True,
    ),
)
def test_market(key, count, unit):
    m = build(Choice(key=key))
    assert m["unit"] == unit and len(m["fields"]) == count
    assert len(m["cases"]) == 3
    for case in m["cases"]:
        assert len(case["years"]) == 5
        for year in case["years"]:
            assert len(year["inputs"]) == count
            for vector in [year["units"], year["rubles"]]:
                assert vector == sorted(vector, reverse=True) and vector[-1] >= 0
            x = year["inputs"]
            assert year["units"][3] <= min(x["SALES_CAPACITY"], x["DELIVERY_CAPACITY"])
    for f in CAT["markets"][key]["fields"].values():
        assert f["status"] == "illustrative" and len(f["formulas"]) == 4
    first = m["cases"][1]["years"][0]
    assert first["units"][0] == m["fields"]["PAM_UNITS_INPUT"]["base"]
    assert m["cases"][0]["years"][2]["units"][3] < m["cases"][2]["years"][2]["units"][3]
    assert first["drivers"]
    sent = []

    def respond(request):
        industry = json.loads(json.loads(request.content)["messages"][-1]["content"])["industry"]
        assert industry["question"] == m["question"] and industry["query"] == m["query"]
        sent.append(industry["name"])
        return httpx.Response(
            200,
            json=dict(
                model=MODEL,
                choices=[dict(message=dict(content=industry["question"]), finish_reason="stop")],
            ),
        )

    provider = Polza("test", transport=httpx.MockTransport(respond))
    try:
        provider.complete(
            Call(
                key="test",
                model=MODEL,
                role="A-03",
                system="Test",
                message=json.dumps({"industry": brief(m)}),
                max_tokens=80,
            ),
            pilot_route(MODEL),
        )
    finally:
        provider.client.close()
    assert sent == [m["name"]]


def test_options():
    assert len({build(Choice(key=k))["query"] for k in PROFILES}) == 5

    def first(key, **args):
        return build(Choice(key=key, **args))["cases"][1]["years"][0]

    for mode in ["usage", "subscription"]:
        d = first("data_api", tariff=mode)["drivers"]
        assert len([k for k in d if k.startswith("Доход")]) == 1
    assert first("edtech")["drivers"]["Продления"] == 0
    assert first("ai_agents")["drivers"]["Задачи за год"] == 33.6 * 2 * 2000 * 12
    assert (
        first("govtech_finance")["drivers"]["Ожидание контрактования, ₽"]
        < first("govtech_finance")["drivers"]["Потенциал контрактов, ₽"]
    )
    for kwargs in [
        dict(key="data_api", annual=10),
        dict(key="govtech_finance", overrides={"GOV_TOTAL_STAGES": 2}),
        dict(key="edtech", overrides={"EDU_REFUND_RATE": 1.1}),
        dict(key="edtech", overrides={"EDU_TEACHER_CAPACITY": 0}),
    ]:
        with pytest.raises(HTTPException):
            build(Choice(**kwargs))


def test_mapping():
    for key in PROFILES:
        m = build(Choice(key=key))
        cases = [({"P-4-D19": 0}, {"P-4-D19": {"source": "excel"}}) for _ in range(3)]
        apply_cost(m, cases)
        assert not m["mapping"]["applied"]
        if key in ("blockchain", "edtech"):
            m = build(Choice(key=key, annual=123456))
            cases[-1][1]["P-4-D19"]["locked"] = True
            apply_cost(m, cases)
            assert all(not x["P-4-D19"] for x, _ in cases)
            cases[-1][1]["P-4-D19"].pop("locked")
            apply_cost(m, cases)
            assert all(x["P-4-D19"] == 123456 for x, _ in cases)


def test_preserve_source_and_level_only_explicit_cost():
    m = build(Choice(key="edtech", annual=2350000))
    k = m["mapping"]["driver"]
    assert m["fields"][k]["base"] == 3000000
    assert all(
        year["inputs"][k] == 2350000 and year["drivers"]["Контент, ₽"] == 2350000
        for case in m["cases"]
        for year in case["years"]
    )
    base = build(Choice(key="edtech"))
    assert base["cases"][1]["years"][4]["inputs"][k] > 3000000
    assert base["mapping"]["applied"] is False
