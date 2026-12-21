import json
import os
import httpx
from kontur import workflow_live, worker
from kontur.ai_gateway import Polza

def handle(request):
    payload = json.loads(request.content)
    assert request.method == "POST" and "provider" not in payload
    assert payload["model"] == "anthropic/claude-opus-5.5"
    context = json.loads(payload["messages"][-1]["content"])
    if "context" in context:
        raise AssertionError("Unexpected provider context")
    if "question" in context:
        assert any(label in context["project_description"] for label in ("ContractFlow","TeamPulse","SalesPilot","CloudGuard"))
        change="690" in context["question"] or "800" in context["question"]
        if "после корректировки" in context["question"]:
            assert context["history"] and context["saved_calculations"][0]["selected"]
            assert context["saved_calculations"][0]["values"]["NPV"] is not None
        result={"answer":"**Продажи** требуют проверки. Сравните объём со спросом." if change else
                "NPV зависит от денежных потоков. Проверьте прогноз продаж и ставку дисконтирования.",
                "action":"change" if change else "none","field":"P-4-E36" if change else "",
                "unit":context["inputs"]["P-4-E36"][1],"value":(800 if "800" in context["question"] else 690) if change else None}
        if "оклад" in context["question"] and "365000" in context["question"]:
            result=dict(answer="Проверьте новый оклад разработчика перед пересчётом.", action="change",
                        field="P-3-E28",unit="₽/мес.",value=365000)
    elif "scenarios" in context and context.get("role") in {"A-18", "A-19", "A-20", "A-21", "A-22"}:
        from kontur.investment_analysis import CODES
        scenarios = context["scenarios"]
        assert len(scenarios) == 3 and all(item["metrics"]["M-NPV"] is not None for item in scenarios)
        assert len({item["metrics"]["M-NPV"] for item in scenarios}) == 3
        role = context["role"]
        if (role == "A-19" and not os.getenv("KONTUR_TEST_ALL_INVESTORS")) or (
            os.getenv("KONTUR_TEST_OUTAGE") == "1" and "TeamPulse" in context.get("description", "")
            and role in {"A-19", "A-20"}
        ):
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        refs = context["references"]
        result = {"status": "OBSERVED" if refs else "INSUFFICIENT_DATA",
                  "code": CODES[role][0] if refs else None, "references": refs[:2]}
        if "conclusion" in payload["response_format"]["json_schema"]["schema"]["properties"]:
            claim, basis, risk, action = {
                "A-18": ("Окупаемость зависит от темпа продаж", "До запуска оклады оплачиваются без подписок", "Задержка продаж", "Сверить помесячный поток"),
                "A-19": ("Цена лицензии не подтверждает выручку", "Тариф найма относится к рекрутеру", "Перенос чужой цены", "Запросить пилотный тариф"),
                "A-20": ("Меняются сроки и инфраструктура", "Сервер закупается до масштабирования продаж", "Избыточные мощности", "Проверить срок закупки"),
                "A-21": ("Вклад факторов не изолирован", "Меняются несколько входов", "Смешение эффектов", "Изолировать один параметр"),
                "A-22": ("Приоритетом остаётся проверка спроса", "Платформа зависит от корпоративных договоров", "Длинный цикл сделки", "Зафиксировать намерения клиентов")
            }[role]
            result.update(conclusion=claim, reasoning=basis, assumptions="Продажи после запуска",
                          risk=risk, uncertainty="HIGH", recommendation=action, confirmation="План запуска")
    elif "role" in context and "proposals" in context:
        if "calculated_scenarios" in context:
            assert context["proposals"] and all(item["review"] == "PROTOTYPE_ONLY" for item in context["proposals"])
            assert len(context["calculated_scenarios"]) == 3
            assert all(i["metrics"]["NPV"] is not None for i in context["calculated_scenarios"])
        if os.getenv("KONTUR_TEST_TEXT_REVIEW")=="1" and context["role"]=="A-13":
            return httpx.Response(200,json={"model":payload["model"],"id":"mock-free",
                "choices":[{"finish_reason":"stop","message":{"content":"Проверьте длительность внедрения у первого клиента."}}],
                "usage":{"prompt_tokens":70,"completion_tokens":12,"cost_rub":0}})
        result = {"verdict": "CLEAR", "reason": "Проверочная оценка.", "field": None, "source_ids": []}
    elif context.get("instruction"):
        description = context["inputs"]["description"]["text"]
        if "Сбой автора" in description and "P-1-H5" in context.get("estimate_catalog", {}):
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        if "KONTUR_PARTIAL_TEST" in description and "Разбирай продукт" in payload["messages"][0]["content"]:
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        result = {"status": "PROPOSED", "observations": [
            {"text": "Описание доступно для предварительного анализа.", "category": "SOURCE",
             "sources": [{"id": "description", "quote": description[:20]}]}], "proposals": []}
        if "PeopleLab" in description:
            result["observations"].append({"text": "Отбраковать", "category": "SOURCE",
                "sources": [{"id": "description", "quote": "Несуществующая цитата"}]})
        if "estimate_catalog" in context:
            if "drivers" in payload["response_format"]["json_schema"]["schema"]["properties"]:
                result["drivers"] = [dict(key="subscription",low=2000,base=3500,high=5000,basis="Проверка месячной цены команды")] if "P-1-H5" in context["estimate_catalog"] else [dict(key="conversion",low=5,base=10,high=20,basis="Пилот с кадровой службой")]
            options = {"P-1-H5": (15, "Пилот после интеграции кадровых модулей"),
                       "P-3-E20": (350000, "Оклад ведущего разработчика прототипа"),
                       "P-3-D22": (1, "Один дизайнер для первой версии кабинета"),
                       "P-2-D7": (880000, "Один узел для тестовых нагрузок"),
                       "P-4-D9": (75000, "Аренда стойки для первого внедрения"),
                       "P-4-D22": (None, "Продажи компаниям через пилоты")}
            if "CloudGuard" in description:
                options.update({"P-1-H5": (16, "Проверка изоляции облачных окружений"),
                                "P-2-D7": (1150000, "Хранение событий безопасности"),
                                "P-4-D12": (1700000, "Лицензии сканера облачных активов")})
            if "SalesPilot" in description:
                options.update({"P-1-H5": (12, "Пилот воронки одной CRM"), "P-2-D7": (720000, "Лёгкие события продаж")})
            if "ContractFlow" in description:
                options.update({"P-1-H5": (17, "Согласование интеграций документооборота"), "P-2-D7": (1250000, "Хранение версий документов")})
            result["estimates"] = [dict(key=k,value=v or context["estimate_catalog"][k][2]*1.1,basis=b)
                                   for k,(v,b) in options.items() if k in context["estimate_catalog"]] if any(n in description for n in ("TeamPulse","SalesPilot","ContractFlow","CloudGuard")) else []
            if "analysis" in payload["response_format"]["json_schema"]["schema"]["properties"]:
                if "proposals" not in payload["response_format"]["json_schema"]["schema"]["properties"]:
                    result.pop("proposals")
                if "sector" in payload["response_format"]["json_schema"]["schema"]["properties"]:
                    result["sector"]="Управление персоналом" if "TeamPulse" in description else ""
                    if "search_topics" in payload["response_format"]["json_schema"]["schema"]["properties"]:
                        result["search_topics"] = ["облачная безопасность CSPM" if "CloudGuard" in description else
                                                   "CRM для B2B" if "SalesPilot" in description else "HRM подбор персонала",
                                                   "конкуренты тарифы за организацию", "стоимость API лицензии"]
                        result["drivers"] += [dict(key=k,low=v,base=v,high=v,basis="Тестовая гипотеза пилота")
                                              for k,v in [("clients",12),("paid_units",4),("billing_months",1),
                                                          ("growth",5),("churn",2),("unit_cost",100)]]
                result["analysis"] = "Оценить длительность интеграции при пилоте у первого клиента."
                for item in result["estimates"]:
                    item.update(unit=context["estimate_catalog"][item["key"]][1],low=item["value"]*.8,
                                high=item["value"]*1.2,confidence="LOW",origin="hypothesis")
        if context.get("sector_inputs") and "Проверка отраслевых входов" in description:
            result["estimates"]=[dict(key=k,value=v,unit=context["sector_inputs"][k][1],low=v*.8,high=v*1.2,confidence="LOW",origin="hypothesis",basis="Проверочная оценка затрат на сервис обработки обращений") for k,v in [("sf_marketing",67000),("sf_capex",1740000),("sf_payroll",380000),("sf_launch",3)]]
            result["analysis"]="Тестовая гипотеза. Заказчик оплачивает обработку обращений. Перед масштабированием измерьте долю платных задач."
        if context.get("sector_inputs") and "Проверка экономики" in description:
            import re
            inputs=context["sector_inputs"]
            customers=int(re.search(r"Цель: (\d+)",description)[1])
            price=int(re.search(r"Цена: (\d+)",description)[1])
            key=next(k for k,(_,u) in inputs.items() if u in {"₽/задачу","₽/запрос","₽/транзакцию","₽/курс","₽/контракт"})
            pairs=[("sf_clients",customers),(key,price),("sf_capex",1200000+customers*100),
                   ("sf_payroll",260000+customers*50),("sf_launch",3),("sf_marketing",55000)]
            result["estimates"]=[dict(key=k,value=v,unit=inputs[k][1],low=v*.8,high=v*1.2,
                confidence="LOW",origin="hypothesis",basis="Проверить предположение на пилотных сделках. "*8) for k,v in pairs]
            result["estimates"][-1]["unit"]="тонн"
            result["analysis"]="Предварительная гипотеза. "+description.split("Цель:")[0]
            result["additional_notes"]=["Проверьте спрос до наращивания постоянных расходов."]
            if "t:роль:" in context["instruction"]:
                specialist={"₽/задачу":"ml","₽/запрос":"data","₽/транзакцию":"chain","₽/курс":"edu","₽/контракт":"ba"}[inputs[key][1]]
                result["estimates"]=[dict(key=k,value=v,unit="₽/чел./мес." if k.startswith("t:") else inputs[k][1],
                    low=v*.8,high=v*1.2,confidence="LOW",origin="hypothesis",basis="Проверить бюджет команды перед началом проекта")
                    for k,v in [("t:be:1:1",165000+customers*10),("t:"+specialist+":2:2",155000+customers*100),
                     ("sf_admin",36000),("sf_infra",22000),("sf_equity",1000000)]]
        test_quote = "Разовая продажа третьей позиции оценивается в 900 ₽ за единицу."
        test_source = next((name for name, item in context["inputs"].items()
                            if test_quote in item["text"]), None)
        if context.get("prototype_units") and test_source:
            result["proposals"] = [{
                "parameter_id": "P-4-F40", "value": "900", "value_type": "numeric",
                "unit": "₽/шт.", "currency": None, "region": None, "applicable_on": None,
                "rationale": "Проверочное допущение для третьей позиции.",
                "sources": [{"id": test_source, "quote": test_quote}], "uncertainty": "HIGH",
            }]
    else:
        assert "B2B" in context["project_description"] or "лицензия на устройство" in context["project_description"]
        result = {"missing": ["launch_month", "sales_volume"], "known": []}
        if "лицензия на устройство" in context["project_description"]:
            result = dict(missing=["buyers","devices","launch_month","cac","license_term"], known=[],
                          hypotheses=[dict(key="cac",suggestion="Для теста 250000 ₽ за организацию, требуется проверка пилотом.")])
        claim = "Цена одной продажи 250 ₽"
        if claim in context["project_description"]:
            result["known"] = [{"key": "unit_price", "value": "250 ₽", "quote": claim}]
    if "Проверка обрыва" in context.get("inputs",{}).get("description",{}).get("text","") and ("P-1-H5" in context.get("estimate_catalog",{}) or context.get("sector_inputs") and "t:роль:" not in context["instruction"]):
        content = json.dumps(result,ensure_ascii=False)[:-1]+', "unfinished":"'
        return httpx.Response(200,json={"model":payload["model"],"id":"mock-cut",
            "choices":[{"finish_reason":"length","message":{"content":content}}],
            "usage":{"prompt_tokens":70,"completion_tokens":1536,"cost_rub":0}})
    return httpx.Response(200, json={"model": payload["model"], "id": "test-browser-intake",
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}],
        "usage": {"prompt_tokens": 70, "completion_tokens": 22, "cost_rub": 0}})

class LocalPolza(Polza):
    def __init__(self, key, *, proxy):
        super().__init__(key, transport=httpx.MockTransport(handle))

assert os.environ["KONTUR_LIVE_AI_POLZA_KEY"] == "local-mock-transport"
workflow_live.Polza = LocalPolza
worker.main()
