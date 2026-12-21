"""No inference. Optionally replay local read-only copies of real project snapshots."""

import json
import os
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pytest
from pydantic import ValidationError

from kontur import analysis_brief, iftp_provider, review_evidence
from kontur.ai_gateway import Call
from kontur.ai_registry import RolePolicy
from kontur.finance_adapter import encode
from kontur.pilot_policy import EXPERTS, EXPERT_CHARS


def test_role_envelopes_and_coverage():
    checks = [str(n) + "проверка" * 50 for n in range(24)]
    for role in sorted(EXPERTS):
        policy = RolePolicy(**iftp_provider.role_policy(role))
        msg = analysis_brief.wire(role, "", {}, dict(checks=checks), policy.context_chars)
        call = Call(role=role, key="local", model=policy.model, system="", message=encode(msg))
        assert 8000 < len(call.message) <= EXPERT_CHARS
        assert msg["context"]["checks"] == checks
        with pytest.raises(ValidationError):
            Call(**{**call.model_dump(), "role": "A-10"})
    assert iftp_provider.role_policy("A-10")["context_chars"] == 8000
    too_many = analysis_brief.wire("A-13", "", {}, {"checks": checks, "pins": {"zero": 0}}, 900)[
        "context"
    ]
    assert too_many["pins"]["zero"] == 0
    assert len(too_many["checks"]) + too_many["omitted_checks"] == len(checks)
    result = dict(opinion={"verdict": "CLARIFY"}, profile={})
    assert not review_evidence.coverage({"A-13": dict(result=result)})
    slots = {"A-17": dict(result=result), "A-16": dict(state="BLOCKED")}
    assert "не все независимые" in review_evidence.coverage(slots)["A-17"]
    result["profile"] = too_many
    assert (
        str(too_many["omitted_checks"])
        in review_evidence.coverage({"A-13": dict(result=result)})["A-13"]
    )


def test_reserve_rows_and_live_zero():
    from openpyxl import Workbook
    from kontur.excel_presentation import CAP, PAY, COUNT, polish

    w = Workbook()
    w.active.title = CAP
    w.create_sheet(PAY)
    w[CAP]["C7"] = w[CAP]["C8"] = w[PAY]["H8"] = 0
    w[PAY]["H9"] = "='Капитальные затраты'!C7"
    raw = {
        "proposals": {"A-06": {"first": "2026-03-01"}},
        "lineage": {
            f"{CAP}!C7": ["A-07.assets.device"],
            f"{CAP}!C8": ["A-07.assets.unused"],
            "ФОТ!E9": ["A-08.positions.manager.net_rub_month"],
            "ФОТ!E11": ["A-08.positions.unused.net_rub_month"],
        },
    }
    polish(w, raw)
    assert w[CAP].row_dimensions[8].hidden and not w[CAP].row_dimensions[7].hidden
    assert w[PAY].row_dimensions[10].hidden and w[PAY].row_dimensions[11].hidden
    assert not w[PAY].row_dimensions[8].hidden and w[PAY]["H8"].number_format == COUNT
    assert w[PAY]["H9"].value == "='Капитальные затраты'!C7"
    assert w[CAP]["C7"].value == 0


def test_partial_export_units():
    from openpyxl import load_workbook
    from kontur.partial_finance import spreadsheet

    data = dict(name="=name", title="Отчёт", notice="Состав", date="Сегодня", sections=[])
    section = dict(
        title="Состав",
        columns=["Месяц", "Выбыло", "Отток, %", "Итог, ₽"],
        rows=[["12.2026", 0, 1, -1.23], ["01.2027", 1, 1, 1]],
    )
    sheet = load_workbook(BytesIO(spreadsheet(data, [section]))).worksheets[1]
    assert sheet["A3"].value.year == 2027 and sheet["A3"].border.top.style == "medium"
    assert sheet["B2"].value == 0 and sheet["C2"].value == 1
    assert '"%"' in sheet["C2"].number_format and "[Red]" in sheet["D2"].number_format


@pytest.mark.skipif(not os.getenv("KONTUR_POLISH_SNAPSHOTS"), reason="Local project copies only")
def test_expert_payloads_without_provider():
    from test_churn_expert_context import capture

    count = 0
    for line in Path(os.environ["KONTUR_POLISH_SNAPSHOTS"]).read_text().splitlines():
        r = json.loads(line)
        if "cases" not in r:
            continue
        for role in sorted(EXPERTS):

            def packet(limit):
                with pytest.MonkeyPatch.context() as mp:
                    return capture(
                        mp,
                        role,
                        r["snap"],
                        deepcopy(r["steps"]),
                        deepcopy(r["rows"]),
                        deepcopy(r["cases"]),
                        limit,
                    )

            full = packet(100000)
            actual = packet(iftp_provider.role_policy(role)["context_chars"])
            assert actual == full and actual["context"]["checks"]
            assert actual["context"]["metrics"] and not actual["context"].get("omitted_checks")
            count += 1
    assert count >= 20


def test_dynamic_ledger_rows_and_source_reserves():
    from openpyxl import Workbook
    from kontur.excel_presentation import CAP, COUNT, MONEY, RATE, polish

    book = Workbook()
    ledger = book.active
    ledger.title = "Регистр"
    book.create_sheet(CAP)
    origin = book.create_sheet("Источники")
    for title in ("Вход", f"{CAP}!C7", f"{CAP}!C8"):
        origin.append([title, 0])
    keys = {"special": 2, "cap_share": 3, "general": 4, "vat_rate": 5}
    for key, r in keys.items():
        ledger.cell(r, 1, key)
        ledger.cell(r, 2, 0)
    polish(
        book,
        {
            "proposals": {"A-06": {"first": "2027-01-01"}},
            "lineage": {f"{CAP}!C7": ["A-07.assets.device"], f"{CAP}!C8": ["A-07.assets.unused"]},
        },
        keys,
    )
    assert [ledger.cell(r, 2).number_format for r in keys.values()] == [RATE, MONEY, COUNT, RATE]
    assert not origin.row_dimensions[2].hidden and origin.row_dimensions[3].hidden
    assert origin["B3"].value == 0 and origin["B2"].value == 0
