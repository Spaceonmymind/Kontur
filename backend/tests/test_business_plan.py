from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from jsonschema import Draft202012Validator

from kontur.financial_agents import business_drivers, business_schema
from kontur.project_analysis import tariff
from kontur.research_jobs import SearchPage, market_query


def test_discovery_only_sends_public_terms_and_filters_results():
    query = market_query("Закрытая идея secret@example.org SaaS для подбора персонала")
    assert "HRM" in query and "SaaS" in query and "secret" not in query
    urls = []

    def fetch(url):
        urls.append(url)
        body = b"""<a href="https://public.test/new">a</a>
           <a href="https://public.test/new">b</a>
           <a href="http://public.test/t">c</a>
           <a href="https://other.test/x">d</a>"""
        return SimpleNamespace(body=body, url=url)

    search = SearchPage("https://index.test/search", ["public.test", "index.test"],
                        SimpleNamespace(fetch=fetch))
    assert search.search(query) == ["https://public.test/new"]
    assert parse_qs(urlsplit(urls[0]).query) == {"q": [query]}
    search.hosts = ["public.test"]
    assert not search.search(query) and len(urls) == 1


def test_indicative_prices_never_infer_a_period_for_a_salary():
    assert tariff("30 900 ₽ за 1 рекрутера в год") == dict(
        rubles=30900, unit="рекрутер", period="год", comparable=True)
    assert not tariff("180 833 ₽ зарплата")["comparable"]
    assert tariff("200 ₽/месяц - 0,2976 ₽/час")["period"] == "месяц"
    assert tariff("100 сотрудников") is None


def test_business_hypothesis_has_no_workbook_address():
    d = dict(key="clients", low=1, base=3, high=8, basis="Пилотный диапазон")
    valid = dict(status="INSUFFICIENT_DATA", drivers=[d], estimates=[], proposals=[], observations=[])
    validator = Draft202012Validator(business_schema())
    validator.validate(valid)
    assert not validator.is_valid(dict(valid, drivers=[dict(d, address="D36")]))
    assert "parameter_id" not in business_drivers([d])[0]
    assert not business_drivers([d, d])
    for change in (dict(low=5), dict(base=2.5), dict(key="conversion", high=130)):
        assert not business_drivers([dict(d, **change)])
