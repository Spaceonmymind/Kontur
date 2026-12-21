"""Offline regression. The optional receipt archive stays outside the repository."""

import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from kontur import finance_adapter as fa, partial_answer, report_language as language
from kontur.ai_gateway import Call, Polza, pilot_route
from kontur.scenario_checks import assess, reconcile


def receive(body, index):
    class Chunks(httpx.SyncByteStream):
        def __iter__(self):
            yield body[:index]
            yield body[index:]

    def handle(request):
        assert json.loads(request.content)["stream"] is False
        return httpx.Response(200, stream=Chunks())

    gateway = Polza("local", httpx.MockTransport(handle))
    try:
        call = Call(key="test", model="test", system="", message="Проверка")
        return gateway.complete(call, pilot_route(call.model))
    finally:
        gateway.client.close()


def test_utf8_every_boundary():
    value = "Учтены расходы — 20 000 ₽ · № 5 ± 3% «данные» 📊"
    raw = json.dumps({"choices": [{"message": {"content": value}}]}, ensure_ascii=False).encode()
    for cut in range(1, len(raw)):
        result = receive(raw, cut)
        assert result["choices"][0]["message"]["content"] == value
        meta = result["_polza_diagnostics"]
        assert meta["received_bytes"] == len(raw) and meta["replacement_chars"] == 0
        assert meta["body_sha256"] == hashlib.sha256(raw).hexdigest()
    with pytest.raises(UnicodeDecodeError) as err:
        receive(raw.replace("₽".encode(), b"\xe2"), 9)
    assert err.value.received["http_status"] == 200
    assert (
        receive(raw.replace("₽".encode(), b"\\ufffd"), 7)["_polza_diagnostics"]["replacement_chars"]
        == 1
    )


def test_reading_does_not_invent_values():
    assert not language.readings(["ко��ка кошка корка"])
    assert "повреждённый" in language.render("1�0 ₽", {})
    assert language.prose("Почему нужен CLARIFY, а не CLEAR?", {}) == "Выявленные замечания"
    assert language.prose("Уч��ены", language.readings(["Уч��ены", "учтены"])) == "Учтены¹"


@pytest.mark.skipif(not os.getenv("KONTUR_FINAL_QUALITY"), reason="requires private captured run")
def test_last_receipts_and_unmodified_months():
    folder = Path(os.environ["KONTUR_FINAL_QUALITY"])

    def read(name):
        return json.loads((folder / name).read_text())

    steps = read("steps")
    receipts = read("raw")
    assert len(steps) == 21 and steps["A-14"] is None
    assert len([r for r in receipts.values() if r]) == 18
    assert partial_answer.decode(receipts["A-16"]["raw"])[1] == {"finding"}
    for role, step in steps.items():
        if step and "answer" in step:
            recovered = partial_answer.recover_author(
                role, receipts[role]["raw"], steps, "offline", "receipt"
            )
            assert recovered["answer"] == step["answer"]
    settings = SimpleNamespace(
        environment="test",
        research_experiments_enabled=True,
        research_bundle=Path(__file__).resolve().parents[2] / "private_reference/f064.json",
    )
    for result in read("models").values():
        snap = result["snapshot"]
        before = deepcopy(snap)
        fresh = fa.calculate(settings, snap)
        assert fresh["metrics"] == result["metrics"]
        trace = json.loads(fa.encode(fresh["trace"][-1]))
        assert trace["months"] == result["months"] and len(result["months"]) == 60
        tests = assess(settings, snap, trace, fresh["metrics"])
        assert snap == before and not tests["issues"]
        data = snap["synthetic_inputs"]["data"]
        if data["case"] != "base":
            continue
        assert [round(t["delta"], 2) for t in tests["sensitivity"]] == [
            4468860.58,
            2842032.94,
            -16562887.61,
            -2706327.79,
            -1095880.36,
            -640968.57,
            2995263.07,
        ]
        display = language.presentation(
            {k: {"result": v} for k, v in steps.items()}, data["proposals"]
        )
        assert "Учтены¹" in display["A-09"] and "данных¹" in display["A-11"]
        assert all(
            not any(code in v for code in ("�", "UNVERIFIED", "CLARIFY", "ai_hypothesis"))
            for v in display.values()
        )
        for field, value in (
            ("cost_unit", "USD"),
            ("cash_lag", 7),
            ("interval", 0),
            ("start", 1),
            ("price", 1),
        ):
            broken = deepcopy(data)
            next(iter(broken["proposals"]["A-10"]["offers"].values()))[field] = value
            assert reconcile(broken, trace)
        trace["months"][-1]["cash"] += 1
        assert reconcile(data, trace)


@pytest.mark.skipif(not os.getenv("KONTUR_FINAL_QUALITY"), reason="requires private captured run")
def test_previous_semantic_calendar():
    folder = Path(os.environ["KONTUR_FINAL_QUALITY"])
    archive = json.loads((folder / "historic").read_text())
    settings = SimpleNamespace(
        environment="test",
        research_experiments_enabled=True,
        research_bundle=Path(__file__).resolve().parents[2] / "private_reference/f064.json",
    )
    assert len(archive) == 3
    for result in archive.values():
        snap = result["snapshot"]
        fresh = fa.calculate(settings, snap)
        trace = json.loads(fa.encode(fresh["trace"][-1]))
        assert trace["months"] == result["months"] and fresh["metrics"] == result["metrics"]
        checks = assess(settings, snap, trace, fresh["metrics"])
        assert not checks["issues"]
        if snap["synthetic_inputs"]["data"]["case"] == "base":
            assert len([r for r in checks["sensitivity"] if "delta" in r]) == 7
