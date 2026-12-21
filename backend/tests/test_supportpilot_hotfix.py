"""Private replay test. Only hashes and the exact non-sensitive empty response are tracked."""

import hashlib
import json
import os
from pathlib import Path
import pytest
from kontur import agent_inputs as a, iftp_provider as provider
from kontur.agent_replay import request_for
from kontur.clean_inputs import Incomplete
from kontur.workflow_executors import Blocked
from kontur.finance_adapter import encode

FAILED = ("A-06", "A-07", "A-08", "A-09", "A-11", "A-12")


@pytest.mark.parametrize("role", FAILED)
def test_empty_supportpilot_response(role):
    with pytest.raises(Blocked, match="EMPTY_PROPOSAL"):
        provider.validate_author(role, json.loads("{}"))
    with pytest.raises(Blocked, match="HYPOTHESES_NOT_ACCEPTED"):
        provider.financial_request({"context": {}}, {"iftp2": {"accept_hypotheses": False}}, role)
    slots = {role: {"error": "EMPTY_PROPOSAL"}}
    assert not provider.needs_clarification({}, slots)
    assert provider.needs_clarification({"financial_prompt": provider.PROMPT_VERSION}, slots)


def test_supportpilot_archive():
    directory = os.getenv("KONTUR_SUPPORTPILOT_ARCHIVE")
    if not directory:
        pytest.skip("Private SupportPilot receipts and original description required")
    root = Path(directory)
    rows = list(map(json.loads, (root / "answers").read_text().splitlines()))
    snap = json.loads((root / "snap").read_text())
    assert len(rows) == 14 and snap["product"] == "SupportPilot"
    assert [hashlib.sha256(r["answer"].encode()).hexdigest() for r in rows[:2]] == [
        "448412b8406b39041a327925362b684f7801b216d7731944bb220185b06f0461",
        "0098921591d0c2685f50b4be7f573b068658e683345d2812a38c897b41ce0efe",
    ]
    valid = {
        r["role"]: provider.validate_author(r["role"], json.loads(r["answer"])) for r in rows[:2]
    }
    assert len(valid["A-03"]["offers"]) == 4
    for attempt in (rows[2:8], rows[8:]):
        assert tuple(r["role"] for r in attempt) == FAILED
        for r in attempt:
            role = r["role"]
            assert (r["http"], r["finish"], r["answer"]) == (200, "stop", "{}")
            req, _ = request_for(snap, {k: dict(answer=v) for k, v in valid.items()}, role)
            assert "accept_hypotheses" not in req["context"]
            req = provider.financial_request(req, snap, role)
            assert req["context"]["accept_hypotheses"] is True
            assert req["context"]["inputs"]["A-03"]["offers"] == valid["A-03"]["offers"]
            assert "INSUFFICIENT_DATA" not in encode(req)
            assert len(encode(req)) < 8000
            with pytest.raises(Blocked, match="EMPTY_PROPOSAL"):
                provider.validate_author(role, json.loads(r["answer"]))
        with pytest.raises(Incomplete) as exc:
            a.resolve(valid, valid["A-03"]["offers"], {}, True)
        assert set(exc.value.missing) == set(FAILED) | {"A-10"}
