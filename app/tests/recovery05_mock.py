"""Isolated test worker. No real API key or outbound HTTP."""

import json
import os
import httpx
from kontur import workflow_live, worker
from kontur.ai_gateway import Polza


def handle(request):
    payload = json.loads(request.content)
    data = json.loads(payload["messages"][-1]["content"])
    if data.get("role", "").startswith("A-"):
        import sys

        sys.path.insert(0, "/srv/kontur/tests")
        from test_recovery023 import fixture
        from kontur.investment_analysis import CODES

        role = data["role"]
        if role < "A-13":
            result = fixture("TaskBot")["responses"][role]
        elif role < "A-18":
            result = dict(
                verdict="CLARIFY",
                reason="Уточните спрос у первых клиентов.",
                source_ids=data["context"]["references"],
            )
        else:
            result = dict(
                status="OBSERVED",
                code=CODES[role][0],
                references=data["context"]["references"],
                summary=CODES[role][1],
            )
        return httpx.Response(
            200,
            json=dict(
                model=payload["model"],
                id="controlled-" + role,
                choices=[
                    dict(finish_reason="stop", message=dict(content=json.dumps(result)))
                ],
                usage=dict(prompt_tokens=70, completion_tokens=22, cost_rub=0),
            ),
        )
    assert data["method"] == "IFTP-2.0-research" and data["version"]
    assert len(data["saved_calculations"]) == 3 and data["inputs"]
    selected = next(
        t for t in data["saved_calculations"] if t["name"] == data["scenario"]
    )
    answer = f"По сохранённой модели NPV ({data['scenario']}) составляет {selected['metrics']['NPV']['value']:,.2f} ₽. Сопоставьте цену и прямые затраты. Изменения не применены."
    result = dict(answer=answer, action="none", value=None, field="", unit="")
    return httpx.Response(
        200,
        json=dict(
            model=payload["model"],
            id="controlled-dialogue",
            choices=[
                dict(finish_reason="stop", message=dict(content=json.dumps(result)))
            ],
            usage=dict(prompt_tokens=70, completion_tokens=22, cost_rub=0),
        ),
    )


class LocalPolza(Polza):
    def __init__(self, key, *, proxy):
        assert key == "local-mock-transport"
        super().__init__(key, transport=httpx.MockTransport(handle))


if __name__ == "__main__":
    assert os.environ["KONTUR_ENVIRONMENT"] == "test"
    assert os.environ["KONTUR_BROWSER_MOCK_AI"] == "true"
    assert os.environ["KONTUR_LIVE_AI_POLZA_KEY"] == "local-mock-transport"
    workflow_live.Polza = LocalPolza
    worker.main()
