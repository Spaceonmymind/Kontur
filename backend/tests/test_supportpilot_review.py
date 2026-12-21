"""Private archive replay is opt-in. No provider or customer data in the repository."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from kontur import assumption_review, iftp_provider as live
from kontur.agent_replay import complete_metrics
from kontur.finance_adapter import encode
from kontur.independent_review import Opinion, system_prompt


def test_partial_is_not_a_blanket_permission():
    metrics = {k: dict(value=1, error=None) for k in ("ROI", "PI", "FCF", "NPV", "PP", "XIRR")}
    case = dict(id="control", state="PARTIAL", metrics=metrics)
    metrics["XIRR"] = dict(value=None, error="MULTIPLE_ROOTS")
    errors = [dict(address="ОФР + ОДДС!D54", code="MULTIPLE_ROOTS")]
    assert complete_metrics(case, errors, 60)
    assert not complete_metrics(case, errors, 59)
    assert not complete_metrics(case, [], 60)
    assert not complete_metrics(case, errors + [dict(address="N35", code="ERROR")], 60)
    assert not complete_metrics(dict(case, state="FAILED"), errors, 60)
    for key in ("ROI", "PI", "FCF", "NPV"):
        assert not complete_metrics(
            dict(case, metrics={n: v for n, v in metrics.items() if n != key}), errors, 60
        )
    metrics["PP"] = dict(value=None, error="NO_SOLUTION")
    errors.append(dict(address="ОФР + ОДДС!D55", code="NO_SOLUTION"))
    assert complete_metrics(case, errors, 60)
    metrics["NPV"]["value"] = float("nan")
    assert not complete_metrics(case, errors, 60)


def test_supportpilot_limits(monkeypatch):
    folder = os.getenv("KONTUR_SUPPORTPILOT_RESULTS")
    if not folder:
        pytest.skip("Private SupportPilot results not mounted")
    path = Path(folder)
    rows = {r["id"]: r for r in map(json.loads, (path / "rows").read_text().splitlines())}
    cases = json.loads((path / "batch").read_text())["scenarios"]
    for case in cases:
        row = rows[case["id"]]
        assert case["metrics"] == row["metrics"]
        assert complete_metrics(case, row["errors"], row["months"])
    raw = rows[cases[1]["id"]]["snapshot"]["synthetic_inputs"]["data"]
    refs = [c["id"] for c in cases]
    context = dict(
        references=refs,
        metrics=[c["metrics"] for c in cases],
        inputs=raw["proposals"],
        review=None,
        description=json.loads((path / "meta").read_text())["snapshot"]["description"],
    )

    def size(role, instruction, schema, context):
        return len(encode(dict(role=role, instruction=instruction, schema=schema, context=context)))

    for i in range(13, 17):
        role = f"A-{i}"
        assert (
            size(
                role,
                system_prompt(role) + " source_ids только из references.",
                Opinion.model_json_schema(),
                context,
            )
            > 8000
        )
    notes = assumption_review.inspect(
        raw["proposals"], raw["pins"], {}, description=context["description"]
    )
    assert notes["issues"]
    reviews = {
        f"A-{i}": dict(opinion=dict(verdict="CLARIFY", reason="я" * 6000, source_ids=refs))
        for i in range(13, 18)
    }
    seen = []

    def inspect(env, role, c, instruction, schema):
        assert c["metrics"] == context["metrics"] and c["references"] == refs
        limit = live.role_policy(role)["context_chars"]
        assert limit == 16_384
        packet = live.wire(role, instruction, schema, c, limit)
        assert len(encode(packet)) <= limit
        sent = packet["context"]
        assert sent["checks"] == checks and not sent.get("omitted_checks")
        metrics = sent["metrics"]
        if isinstance(metrics, dict):
            assert list(metrics["rows"]) == list(range(len(cases)))
            metrics = [
                dict(zip(metrics["columns"], row, strict=True))
                for row in metrics["rows"].values()
            ]
        assert metrics == context["metrics"] and sent["references"] == refs
        seen.append(role)
        if role in reviews:
            return reviews[role]["opinion"]
        return dict(
            status="OBSERVED",
            references=refs,
            code=live.investment.CODES[role][0],
            summary="Проверка формата",
        )

    monkeypatch.setattr(live, "ask", inspect)
    context["review"] = reviews["A-17"]
    for i in range(13, 23):
        checks = list(notes["issues"])
        if i in (15, 16):
            checks.extend(f"{k}: {v}" for k, v in notes["staffing"].items())
        checks.extend(f"{k}: {v}" for k, v in notes["demand"].items())
        if i >= 17:
            checks.extend(f'{v["issue"]} {v["effect"]}' for v in notes["findings"].values())
        if i == 13:
            checks = assumption_review.citations(notes["fields"]) + checks
        checks = list(dict.fromkeys(checks))
        context["checks"] = checks.copy()
        live.opinion(
            SimpleNamespace(token=1, inputs={k: v for k, v in reviews.items() if k != "A-17"}),
            f"A-{i}",
            context.copy(),
            raw["pins"],
        )
    assert seen == [f"A-{i}" for i in range(13, 23)]
