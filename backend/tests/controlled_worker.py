import json
import httpx
import sys
from kontur.config import load_settings
from kontur import workflow_live, worker
from kontur.ai_gateway import Polza
from kontur.investment_analysis import CODES
from test_recovery023 import fixture


def handle(request):
    mode = sys.argv[2] if len(sys.argv) > 2 else "full"
    payload = json.loads(request.content)
    data = json.loads(payload["messages"][-1]["content"])
    assert payload["model"] == "openai/gpt-6.1-sol" and "provider" not in payload
    if "question" in data:
        role = "dialogue"
        result = dict(
            answer="Проверочный ответ по выбранному сценарию.",
            action="none",
            value=None,
            field="",
            unit="",
        )
    else:
        role = data["role"]
        if mode == "fail-" + role:
            return httpx.Response(429, json={"error": {"code": "rate_limit"}})
        if role == "A-16" and mode == "unknown16":
            raise httpx.RemoteProtocolError("connection closed")
        if mode == "transport_pair" and role in ("A-13", "A-14"):
            if role == "A-14":
                raise httpx.ConnectTimeout("connect timeout")

            class Cut(httpx.SyncByteStream):
                def __iter__(self):
                    yield b": heartbeat\n\n"
                    raise httpx.RemoteProtocolError("broken stream")

            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Cut())
        if role < "A-13":
            result = fixture("DataPulse")["responses"][role]
            if role == "A-05":
                result.update(competitors=[], limitations="Нет внешних цен")
            if role == "A-10":
                for offer in result["offers"].values():
                    offer.update(price_basis="net")
            if role == "A-12":
                result.update(investor_discount=0.35, draw={"1": 100000}, repayment={"12": 100000})
            if role == "A-09":
                result.update(
                    insurance_year="12000",
                    expense_lines=[
                        dict(
                            category="Техническая поддержка",
                            bucket="support_month",
                            rub=result["support_month"],
                        )
                    ],
                )
                if mode == "questions" or "Уточнение" in str(data):
                    result.pop("marketing_month")
                    result["questions"] = [
                        dict(
                            id="marketing_month",
                            question="Бюджет привлечения?",
                            recommendation=2000,
                        )
                    ]
        elif role < "A-18":
            result = dict(
                verdict="CLARIFY",
                reason="Уточните стоимость обработки.",
                source_ids=data["context"]["references"],
            )
        else:
            result = dict(
                status="OBSERVED",
                code=CODES[role][0],
                references=data["context"]["references"],
                summary=CODES[role][1],
            )
    print("CONTROL", role, flush=True)
    content = json.dumps(result, ensure_ascii=False)
    finish = "stop"
    if payload.get("stream"):
        assert payload["stream"] is True and payload["stream_options"] == {"include_usage": True}
        assert payload["model"] == "openai/gpt-6.1-sol"
        frames = [
            dict(
                id="controlled-" + role,
                model=payload["model"],
                choices=[dict(delta=dict(content=content[:10]))],
            ),
            dict(choices=[dict(delta=dict(content=content[10:]), finish_reason=finish)]),
            dict(choices=[], usage=dict(prompt_tokens=70, completion_tokens=22, cost_rub=0)),
        ]
        body = (
            "".join("data: " + json.dumps(frame) + "\n\n" for frame in frames) + "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=body)
    return httpx.Response(
        200,
        json=dict(
            model=payload["model"],
            id="controlled-" + role,
            choices=[dict(finish_reason=finish, message=dict(content=content))],
            usage=dict(prompt_tokens=70, completion_tokens=22, cost_rub=0),
        ),
    )


class LocalPolza(Polza):
    def __init__(self, key, *, proxy):
        assert key == "local-mock-transport"
        super().__init__(key, transport=httpx.MockTransport(handle))


if __name__ == "__main__":
    settings = load_settings()
    if (
        not settings.live_ai_polza_key
        or settings.live_ai_polza_key.get_secret_value() != "local-mock-transport"
    ):
        raise SystemExit("test credential required")
    workflow_live.Polza = LocalPolza
    worker.main()
