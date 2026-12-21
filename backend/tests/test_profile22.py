"""Independent controls for IFTP-2.2 (RUB; rates are fractions)."""

from datetime import date
import pytest
from financial_engine import profile22 as p


def run(inputs, **fixed):
    balances = {}
    result = []
    for i, values in enumerate(inputs):
        row = dict.fromkeys(
            (
                "own",
                "investment",
                "draw",
                "repayment",
                "distribution",
                "residual",
                "interest",
                "compound",
                "prior_input",
                "osn",
                "on_income",
                "people",
                "capex",
                "depreciation",
                "direct",
                "opex",
                "marketing",
                "payroll",
                "social",
                "injury",
                "gross_pay",
            ),
            0,
        )
        row.update(due=True, revenue=0, cash=0, advance=0, receivable=0)
        row.update(fixed)
        row.update(values)

        def post(k, v):
            row[k] = v
            return v

        def settle(rate):
            nonlocal balances
            prev = result[-1] if result else {}
            balances = p.settle(
                {
                    1: (
                        row["revenue"],
                        row["cash"],
                        prev.get("receivable", 0) - prev.get("advance", 0),
                    )
                },
                balances,
                rate,
            )
            return balances[1]

        p.monthly(
            row, result[-1] if result else {}, i % 12 + 1, p.rates(2026 + i // 12), post, settle
        )
        result.append(row)
    return result


dates = [date(2026 + i, 1, 1) for i in range(3)]


@pytest.mark.parametrize(
    "plan,need,gap",
    [
        ({}, 150, 150),
        ({"own": 100}, 150, 50),
        ({"investment": 150}, 150, 0),
        ({"draw": 100}, 150, 52),
    ],
)
def test_unfunded_and_funded(plan, need, gap):
    rows = run([dict(plan, capex=100), dict(cash=10, revenue=10), dict(opex=60)], interest=0.12)
    m = p.performance(rows, dates, dict(discount=0))
    assert m["NEED"]["value"] == need and m["GAP"]["value"] == gap
    assert m["NPV"]["value"] == -150
    assert rows[-1]["debt"] == plan.get("draw", 0)
    assert m["INV_NPV"]["value"] is None
    assert m["ROI"]["value"] == (-1 if "own" in plan or "investment" in plan else None)


@pytest.mark.parametrize("compound,paid", [(0, 2.5), (1, 2.51)])
def test_tranches_early_payment_and_interest(compound, paid):
    rows = run(
        [
            dict(draw=100, due=False),
            dict(draw=50, due=False),
            dict(repayment=130),
            dict(repayment=20),
        ],
        interest=0.12,
        compound=compound,
    )
    assert [r["debt"] for r in rows] == [100, 150, 20, 0]
    assert [r["paid"] for r in rows] == pytest.approx([0, 0, paid, 0.2])
    assert [r["unpaid"] for r in rows] == [0, 1, 0, 0]
    with pytest.raises(ValueError):
        p.validate({"draw": {"2": 100}, "repayment": {"1": 1}})
    with pytest.raises(ValueError):
        run([dict(repayment=1)])


def test_discount_anchor_recovery_and_investor():
    m = p.investment([-100, 60, 60], dates, 0.1)
    assert m["NPV"]["value"] == pytest.approx(-100 + 60 / 1.1 + 60 / 1.21)
    assert m["PI"]["value"] == pytest.approx((60 / 1.1 + 60 / 1.21) / 100)
    assert m["PP"]["value"] == m["DPP"]["value"] == 2
    assert m["XIRR"]["value"] == pytest.approx((60 + (3600 + 24000) ** 0.5) / 200 - 1)
    result = p.performance(
        run([dict(own=80, investment=20), dict(distribution=40), dict(residual=90)]),
        dates,
        dict(discount=0.1, investor_discount=0.2),
    )
    assert result["INV_NPV"]["value"] == pytest.approx(-100 + 40 / 1.2 + 90 / 1.44)
    assert result["ROI"]["value"] == 0.3
    assert result["NPV"]["value"] == 0 and result["PI"]["value"] is None
    assert p.investment([-10, 10, 1], dates, 0.2)["DPP"]["value"] is None
    assert p.investment([-1, -1, -1], dates, 0.2)["XIRR"]["value"] is None
    assert p.investment([-100, 230, -132], dates, 0.1)["XIRR"]["value"] is None


def test_interest_shield_and_vat_payments():
    rows = run([dict(draw=1000), dict(cash=122, revenue=122), {}, {}, {}, {}], osn=1, interest=0.12)
    assert rows[1]["gross_profit"] == 100 and rows[1]["profit"] == 67.5
    assert rows[2]["paid_tax"] == 22.5 and rows[2]["project_paid_tax"] == 25
    assert sum(r["vat_due"] for r in rows) == pytest.approx(22)
    assert rows[-1]["vat_balance"] == pytest.approx(0, abs=1e-10)
    assert all(r["fcf"] == 0 for r in run([dict(draw=1000), dict(repayment=1000)], interest=0.12))


def test_minimum_and_quarterly_advances():
    rows = run([dict(cash=10000, revenue=10000, opex=12000)] + [{}] * 14)
    assert rows[11]["tax"] == 100
    assert rows[14]["paid_tax"] == 100
    rows = run([dict(cash=10000, revenue=10000, social=400)] + [{}] * 3, on_income=1)
    assert rows[3]["paid_tax"] == 300
    assert sum(x["paid_tax"] for x in rows[:3]) == 0


def test_advance_and_deferred_payment_survive_rate_change():
    rows = run(
        [dict(cash=21000000, advance=21000000), dict(advance=21000000), dict(revenue=21000000)],
        on_income=1,
    )
    assert [x["vat_rate"] for x in rows] == [0, 0.05, 0.05]
    assert [x["vat"] for x in rows] == [0, 0, 1000000]
    rows = run([dict(revenue=22000000, cash=21000000, receivable=1000000), dict(cash=1000000)])
    assert rows[1]["tax_receipts"] == 1000000 and rows[1]["vat"] == 0
    advance = p.settle({1: (0, 105, 0)}, {}, 0.05)
    assert p.settle({1: (0, 0, -105)}, advance, 0.22)[1] == (5, 0)
    assert p.settle({1: (105, 0, -105)}, advance, 0.22)[1] == (0, 0)


def test_thresholds():
    rows = run(
        [dict(cash=280000000, revenue=280000000), dict(cash=300000000, revenue=300000000), {}]
    )
    assert [r["vat_rate"] for r in rows] == [0, 0.22, 0.22]
    assert run([{}], prior_input=280000000)[0]["vat_rate"] == 0.07
    assert run([dict(people=131)])[0]["general"] == 1
    assert run([dict(capex=220000000)])[0]["general"] == 1
    assert p.rates(2027)["ceiling"] == 3311000
    assert p.rates(2030)["exempt"] == 15000000 and p.rates(2031)["forecast"]


@pytest.mark.parametrize(
    "net,gross",
    [
        (2088000, 2400000),
        (4298000, 5000000),
        (16598000, 20000000),
        (40598000, 50000000),
        (41378000, 51000000),
    ],
)
def test_payroll(net, gross):
    assert p.gross(net) == pytest.approx(gross)
    item = p.payroll(
        [2, 1, 2], [2088000, 850000, 850000], 2979000, 0.30, 0.151, 0.002, lambda j, k, v: v
    )
    base = 1e6 + 850000 / 0.87
    assert item["gross_pay"] == pytest.approx(base)
    assert item["social"] == pytest.approx(151000 + 850000 / 0.87 * 0.30)
    assert item["payroll"] == pytest.approx(base * 1.002 + item["social"])
    assert item["net"] + item["pit"] == pytest.approx(base)


def test_snapshot_replay_and_privilege_control():
    """Private replay. The RU hypothesis belongs to the comparison only."""
    from pathlib import Path
    from types import SimpleNamespace
    import json
    import os
    from kontur import agent_inputs as a, finance_adapter as fa
    from kontur.workspace_rows import project_rows

    if not os.getenv("KONTUR_FINAL_QUALITY"):
        pytest.skip("private 2.1 / 2.1.1 archives")
    settings = SimpleNamespace(
        environment="test",
        research_experiments_enabled=True,
        research_bundle=Path("private_reference/f064.json"),
    )
    data, _ = fa.bundle(settings.research_bundle)
    for filename in ("models", "historic"):
        archive = json.loads((Path(os.environ["KONTUR_FINAL_QUALITY"]) / filename).read_text())
        for record in archive.values():
            raw = record["snapshot"]["synthetic_inputs"]["data"]
            proposal = {
                **raw["proposals"],
                "A-11": dict(raw["proposals"]["A-11"], jurisdiction="RU", it_tariff=1),
            }
            parsed, conflicts = a.resolve(proposal, {}, {}, True)
            assert not parsed["A-11"].it_tariff
            mapped = a.build(
                data,
                parsed,
                raw["case"],
                {},
                conflicts,
                horizon="2027-01-01",
                method=a.ECONOMIC_VERSION,
                live=True,
            )
            snap = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=mapped))
            snap["workflow_provenance"] = {"test_fixture": False, "market": "general"}
            result = json.loads(fa.encode(fa.calculate(settings, json.loads(fa.encode(snap)))))
            trace = result["trace"][-1]
            rows = project_rows(data, mapped, trace)
            total = rows["total"]
            assert total["46"] == pytest.approx(result["metrics"]["FCF"]["value"])
            assert total["debt"] == 0 and total["paid"] == 0
            assert total["45"] == pytest.approx(total["37"] + total["46"])
            assert total["payroll"] == pytest.approx(
                sum(position["total"] for position in rows["staff"])
            )
            assert result["metrics"]["NEED"]["value"] == pytest.approx(
                max(0, -min(m["47"] for m in rows["months"]))
            )
            assert result["metrics"]["NPV"]["value"] < 0
            assert total["16"] == pytest.approx(sum(m["profit"] for m in rows["years"]))
            for month in rows["months"]:
                assert month["gross_profit"] == pytest.approx(month["9"] - month["direct"])
                assert month["ebit"] == pytest.approx(month["ebitda"] - month["cost14"])


def quoted(entries, net_keys):
    """Feed the production monthly register independent invoice/collection cohorts."""
    prior, vat, rows = {}, {}, []
    for i, (rate, transactions) in enumerate(entries):
        x = run([{}])[0]
        x.update(
            osn=1,
            on_income=0,
            revenue=0,
            cash=0,
            advance=0,
            receivable=0,
            net_tariff_sales=0,
            net_tariff_cash=0,
        )
        events = {}
        for key, (sale, receipt) in transactions.items():
            events[key, 0] = (sale, receipt, prior.get(key, 0))
            prior[key] = prior.get(key, 0) + sale - receipt
            x["revenue"] += sale
            x["cash"] += receipt
            x["advance"] += max(0, -prior[key])
            x["receivable"] += max(0, prior[key])
            if key in net_keys:
                x["net_tariff_sales"] += sale
                x["net_tariff_cash"] += receipt
        vat = p.settle(events, vat, rate, net_keys)

        def post(k, v):
            x[k] = v
            return v

        totals = [
            sum(pair[j] for (key, _), pair in vat.items() if not net_only or key in net_keys)
            for net_only in (False, True)
            for j in (0, 1)
        ]
        p.monthly(
            x,
            rows[-1] if rows else {},
            i + 1,
            dict(p.rates(2026), vat=rate),
            post,
            lambda _: totals,
        )
        rows.append(x)
    return rows


@pytest.mark.parametrize("price,basis", [(122, "gross"), (100, "net")])
def test_buyer_price_and_vat_are_explicit(price, basis):
    x = quoted([(0.22, {"service": (price, price)})], {"service"} if basis == "net" else set())[0]
    assert [x[k] for k in ("revenue", "cash", "net_sales", "vat", "tax_receipts")] == pytest.approx(
        [122, 122, 100, 22, 100]
    )


def test_rate_transition_mixed_quotes_advance_and_receivable():
    before, after = quoted(
        [
            (0.05, {"early": (0, 100), "late": (100, 0), "fixed": (105, 105)}),
            (0.22, {"early": (100, 0), "late": (0, 100), "fixed": (122, 122)}),
        ],
        {"early", "late"},
    )
    assert [
        before[k] for k in ("advance", "receivable", "cash", "vat", "net_sales")
    ] == pytest.approx([105, 105, 210, 15, 200])
    # Collect 105 on the old sale, 17 VAT difference on the advance, 122 gross.
    assert [
        after[k] for k in ("advance", "receivable", "cash", "vat", "net_sales")
    ] == pytest.approx([0, 0, 244, 39, 200])
    assert before["cash"] + after["cash"] == before["revenue"] + after["revenue"]
