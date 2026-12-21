"""Contract checks against the actual Office packages."""
from io import BytesIO

import pytest
from openpyxl import load_workbook

from kontur.export_templates import TEMPLATES, render


@pytest.fixture
def snapshot():
    return dict(project=dict(id="id", version="v1", name="Кириллица", description="=cmd(1)"),
                scenario=None, analysis=None, analysis_id=None, warnings=["Draft"], calculation=dict(
                    id="calculation", digest="hash", engine="engine", contract="0.1.0-draft",
                    state="PARTIAL", confirmation="ALL_UNCONFIRMED",
                    parameters={"A1": '=HYPERLINK("https://example.test")', "B2": "@SUM(1)"},
                    metrics={"NPV": dict(value=-0.12345678901234567, error=None, unit="RUB", period="P", address="D53"),
                             "FCF": dict(value=0, error=None, unit="RUB", period="P", address="G53"),
                             "XIRR": dict(value=None, error="NO_SOLUTION", unit="ratio", period="P", address="D54")},
                    errors=[dict(address="D54", code="NO_SOLUTION")], series=[]))


@pytest.mark.parametrize("kind", list(TEMPLATES))
def test_office_packages_are_reproducible(kind, snapshot):
    assert render(kind, snapshot) == render(kind, snapshot)


def test_xlsx_preserves_decimal_text_and_disables_formulas(snapshot):
    book = load_workbook(BytesIO(render("xlsx", snapshot)))
    assert book["Входы"]["B1"].data_type == book["Входы"]["B2"].data_type == "s"
    assert book["Входы"]["B1"].value.startswith("=")
    rows = list(book["Показатели"].values)
    assert rows[1][1] == "-0.12345678901234566"
    assert rows[2][1] == "0"
    assert rows[3][1:3] == ("Нет данных", "NO_SOLUTION")


def test_financial_report_uses_typed_values_dates_and_safe_text(snapshot):
    snapshot["template"] = TEMPLATES["xlsx"]
    snapshot["calculation"]["series"] = [
        {"period": 1, "date_serial": 46023, "revenue": 123.45, "cash": -50, "payroll_paid": 20}
    ]
    book = load_workbook(BytesIO(render("xlsx", snapshot)))
    assert book.sheetnames == ["Обзор", "Выручка и расходы", "CAPEX и ФОТ", "Денежные потоки",
                               "Допущения и ограничения"]
    assert book["Обзор"]["B6"].data_type == "n"
    assert book["Обзор"]["B6"].number_format.endswith('[$₽-419]')
    assert book["Денежные потоки"]["B2"].value.year == 2026
    assert book["Денежные потоки"]["C2"].value == -50
    assert len(book["Выручка и расходы"]._charts) == 1
    assert not any(cell.data_type == "f" for sheet in book for row in sheet for cell in row)


def test_dated_report_keeps_project_sources_and_safe_literals(snapshot):
    snapshot.update(template=TEMPLATES["xlsx"],generated="2026-12-18T10:00:00+00:00")
    snapshot["calculation"].update(bundle="approved",series=[dict(period=1,cash=0)])
    book=load_workbook(BytesIO(render("xlsx",snapshot)))
    assert book["Проект"]["B6"].value=="PARTIAL"
    assert book["Проект"]["B11"].value==snapshot["generated"]
    assert any(row[0].value=="A1" and row[1].data_type=="s" and row[2].value=="Не указана"
               and row[4].value=="ALL_UNCONFIRMED" for row in book["Источники"])
