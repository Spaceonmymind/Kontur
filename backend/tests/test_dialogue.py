from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from kontur import dialogue, workflow_live
from kontur.pilot_project import template
from kontur.workflow_state import encode


def test_conversation_policy():
    graph = template(1, 2, dialogue.PROMPT)
    assert graph.max_ai_calls == 1 and graph.retries == 0
    assert graph.steps[0].executor.prompt == dialogue.NAME
    assert dialogue.PROMPT.response["additionalProperties"] is False
    assert "calculate" in dialogue.PROMPT.response["properties"]["action"]["enum"]


def test_explicit_consent_required(monkeypatch):
    with pytest.raises(ValidationError):
        dialogue.Turn(version_id=uuid4(), question="План", accepted=False)
    monkeypatch.setattr(workflow_live, "consent", lambda *args: None)
    with pytest.raises(ValueError, match="CONSENT_REQUIRED"):
        workflow_live.authorize(None, SimpleNamespace(live_ai_pilot_budget_rub=100),
                                dict(name=dialogue.NAME, id=uuid4()), template(1, 2, dialogue.PROMPT))


def test_context_retains_selected_scenario_and_prioritizes_inputs():
    turn = dict(question="Почему изменился NPV?", scenario="Базовый",
                inputs={**{str(i): "я"*180 for i in range(90)}, "P-4-E36": 800},
                history=[["Что проверить?", "Объём продаж"]], saved_calculations=[dict(NPV=0)])
    result = dialogue.bounded("ф"*2000, turn)
    assert len(encode(result)) <= 8000 and len(turn["inputs"]) == 91
    assert result["inputs"]["P-4-E36"] == 800
    assert result["saved_calculations"][0]["NPV"] == 0
    assert result["history"] and result["scenario"] == "Базовый"


def test_it_dialogue_fits_the_gateway_call():
    from kontur.ai_gateway import Call
    call = Call(key="test", model="test", system=dialogue.PROMPT.system,
                message="Оцени команду для MVP", response_schema=dialogue.PROMPT.response)
    assert "IT-продуктов" in call.system and "salary20" in call.system
