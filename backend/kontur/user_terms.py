"""Conservative projection of explicit owner statements. No document or provider prose."""

import re
from datetime import date
from decimal import Decimal
from sqlalchemy import text

ORDINAL = (
    "перв",
    "втор",
    "треть",
    "четверт",
    "пят",
    "шест",
    "седьм",
    "восьм",
    "девят",
    "десят",
    "одиннадцат",
    "двенадцат",
)
MONTHS = "январ феврал март апрел ма июн июл август сентябр октябр ноябр декабр".split()


def month_number(token):
    if token.isascii() and token.isdigit() and len(token) <= 2:
        return int(token)
    if not re.fullmatch(r"[а-я]+", token):
        return None
    return next(
        (
            i
            for i, prefix in enumerate(ORDINAL, 1)
            if re.fullmatch(prefix + r"(?:ом|ем|его|ого|ый|ой|ий|ьем|ьего|ей|й)", token)
        ),
        None,
    )


def launch_month(sentence, first):
    values = set()
    for part in re.split(r"[.!?;\n]", sentence.casefold().replace("ё", "е")):
        if not re.search(
            r"коммерческий запуск\b|продажи (?:начинаются|стартуют|начнутся|с )|старт продаж|начало продаж",
            part,
        ):
            continue
        if re.search(r"\b(если|возможно|не|или|после|через)\b", part):
            continue
        for word in re.findall(r"\b(?:с|со|в|на)\s+(\w+)(?:-?(?:го|й|м))?\s+месяц", part):
            if n := month_number(word):
                values.add(n)
        if first:
            for word, year in re.findall(r"\b([а-я]+) (20\d\d)\b", part):
                for i, prefix in enumerate(MONTHS, 1):
                    if word.startswith(prefix) and (
                        prefix != "ма" or word in ("мая", "май", "мае")
                    ):
                        start = date.fromisoformat(first)
                        values.add(12 * (int(year) - start.year) + i - start.month + 1)
            for year, month in re.findall(r"\b(20\d\d)-(0[1-9]|1[0-2])(?:-01)?(?![-\d])", part):
                start = date.fromisoformat(first)
                values.add(12 * (int(year) - start.year) + int(month) - start.month + 1)
    if len(values) == 1 and 1 <= min(values) <= 60:
        return min(values)


def plan_terms(snap):
    pins = snap.get("iftp2", {}).get("pins", {})
    answers = snap.get("responses_by_role", {}).get("A-06", {})
    first = pins.get("A-06.first", snap.get("horizon"))
    text = answers.get("context", "") or ""
    launch = (
        pins.get("A-06.launch")
        or answers.get("launch")
        or launch_month(text, first)
        or (
            None
            if re.search("продаж|запуск", text, re.I)
            else launch_month(snap.get("description") or "", first)
        )
    )
    return first, launch


def prepare_plan(obj, snap):
    first, launch = plan_terms(snap)
    if first:
        obj["first"] = first
    if launch:
        obj["launch"] = launch
    if obj.get("launch") == 1 and launch == 1 and obj.get("stages") is None:
        obj["stages"] = []


def own_contribution(snap):
    """Only one explicitly labelled RUB amount with a dated contribution is actionable."""
    if any(k.startswith(("A-12.equity", "A-12.investment")) for k in snap["iftp2"].get("pins", {})):
        return None
    description = (snap.get("description") or "").casefold().replace("ё", "е")
    rows = re.findall(
        r"(?m)^[ \t•*–—-]*собственные средства\s*[:–—-]\s*([\d \u00a0\u202f]+(?:[.,]\d+)?)\s*(млн|тыс\.?)?\s*(?:рублей|рубля|рубль|руб\.?|₽)\s+в\s+(\w+)(?:-м)?\s+месяце[.;,]?\s*$",
        description,
    )
    if len(rows) != 1 or len(rows[0][0]) > 30:
        return None
    raw, scale, word = rows[0]
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?:[.,]\d+)?", raw.strip()):
        return None
    amount = Decimal("".join(raw.split()).replace(",", ".")) * (
        1000000 if scale == "млн" else 1000 if scale else 1
    )
    month = month_number(word)
    if month and month <= 60 and 0 < amount <= 10**10 and amount == int(amount):
        return int(amount), month


def allocation(snap, terms):
    own = own_contribution(snap)
    if not own:
        return {}
    amount, month = own
    if (
        terms.get("equity_rub") == 0
        and (terms.get("investment") or {}).get(str(month)) == amount
        and not re.search(
            r"внешн\w+ инвест|привлеченн\w+ капитал|вклад инвестор", snap["description"], re.I
        )
    ):
        return {
            "A-12.equity_rub": amount,
            "A-12.equity_month": month,
            "A-12.investment." + str(month): 0,
        }
    return {}


def saved_plan(conn, row, slots):
    """Revalidate the latest complete stage list with the owner's more recent launch date."""
    from . import author_recovery
    from .partial_answer import decode
    from .ai_gateway import analysis_hash

    snap = row["snap"]
    if not snap.get("provider_path") or slots.get("A-06", {}).get("error") not in (
        "INVALID_PROPOSAL",
        "CLARIFICATION_REQUIRED",
        "INSUFFICIENT_DATA",
    ):
        return
    first, launch = plan_terms(snap)
    if not first or not launch:
        return
    receipt = conn.execute(
        text("""select a.id,a.fingerprint,r.opinion,a.details->>'analysis_hash' as checksum from workflow_steps s
     join ai_calls a on a.id=s.token::text and a.workflow=s.workflow_id::text
     join review_call_results r on r.call_id=a.id where s.workflow_id=:id and s.name='A-06'
     and s.state='BLOCKED' and not exists(select 1 from workflow_events e
        where e.workflow_id=s.workflow_id and e.step=s.name and e.event='AUTHOR_CORRECTION')
     and a.status='SUCCEEDED' and a.project_key=:p and a.user_key=:u
     and r.opinion->>'role'=s.name and r.opinion->>'finish'='stop'
     and r.opinion->>'model'=a.model and r.opinion->>'input_version'=:v"""),
        dict(
            id=row["id"],
            p=str(row["project_id"]),
            u=str(row["owner_id"]),
            v=str(row["input_version"]),
        ),
    ).first()
    if (
        not receipt
        or receipt.opinion.get("refusal")
        or not isinstance(receipt.opinion.get("raw"), str)
        or analysis_hash(receipt.opinion["raw"]) != receipt.checksum
    ):
        return
    obj, opened, note = decode(receipt.opinion["raw"])
    if not isinstance(obj, dict) or not obj or opened or note:
        return
    plan = dict(
        first=first,
        launch=launch,
        stages=obj.get("stages", []),
        source="Описание продукта и уточнения пользователя",
        rationale="Начало продаж задано пользователем. Учтена только подготовка до запуска.",
    )
    if launch != 1 and "stages" not in obj:
        return
    try:
        answer, _, _ = author_recovery.validate("A-06", plan, {})
    except ValueError:
        return
    return dict(
        kind="provider_response",
        role="A-06",
        call=receipt.id,
        answer=answer,
        request_hash=receipt.fingerprint,
        profile={},
        recovered=True,
        cut_basis=False,
        research=dict(sent=[], normalized=["launch"], expense_lines=[]),
    )
