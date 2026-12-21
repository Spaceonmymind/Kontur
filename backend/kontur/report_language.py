"""Presentation only. Never change an archived receipt, an operand or a quotation."""

import re
from collections import defaultdict

WORD = re.compile(r"(?<![\w])[А-Яа-яЁё\uFFFD]{5,}(?![\w])")
CODES = {
    "NEED": "потребность в финансировании",
    "GAP": "непокрытый дефицит",
    "INV_XIRR": "XIRR инвесторов",
    "INV_NPV": "NPV инвесторов",
    "UNVERIFIED": "без независимой проверки",
    "USER_PROVIDED": "сведения пользователя",
    "ai_hypothesis": "оценка",
    "NO_SOLUTION": "нет решения",
    "CLARIFY": "уточнить условия",
    "CLEAR": "без замечаний",
    "CONFLICT": "противоречие",
    "REJECT": "отклонение",
    "funding_need_D14_rub": "потребность в финансировании",
    "omitted_checks": "пропущенные проверки",
    "variable_basis": "состав переменных расходов",
    "other_flows": "прочие потоки",
    "direct_including_api_ai": "прямые расходы с учётом обработки запросов",
    "infrastructure_month": "расходы на инфраструктуру за месяц",
    "net_rub_month": "месячный оклад на руки",
    "accept_hypotheses": "допущения разрешены",
    "description": "описание проекта",
    "source_ids": "ссылки на расчёты",
    "evidence": "источники",
    "pins": "закрепления",
    "assumption": "допущение",
    "context": "материалы проекта",
    "references": "расчёты",
    "rationale": "обоснование",
    "source": "источник",
    "base": "базовый сценарий",
    "pessimistic": "пессимистичный сценарий",
    "optimistic": "оптимистичный сценарий",
}


def readings(texts):
    """Offer one possible reading only for damaged Cyrillic words. Never infer numbers."""
    dictionary = defaultdict(set)
    damaged = set()
    for text in texts:
        for word in WORD.findall(text):
            if "\ufffd" in word:
                damaged.add(word)
            else:
                dictionary[len(word)].add(word.lower())
    replacements = {}
    for word in sorted(damaged):
        if word.count("\ufffd") != 2 or "\ufffd\ufffd" not in word:
            continue
        left, right = word.lower().split("\ufffd\ufffd")
        options = [v for v in dictionary[len(word) - 1] if v.startswith(left) and v.endswith(right)]
        if len(options) == 1 and left and right:
            replacements[word] = (
                left + options[0][len(left)] + right
                if word.islower()
                else word.replace("\ufffd\ufffd", options[0][len(left)])
            )
    return replacements


def render(text, corrections):
    def fix(m):
        word = m[0]
        if word in corrections:
            return corrections[word] + "¹"
        return word

    return re.sub(r"\ufffd+", "[повреждённый фрагмент]", WORD.sub(fix, text))


def prose(text, corrections):
    if "\ufffd" in text:
        text = " ".join(
            sentence
            for sentence in re.split(r"(?<=[.!?])\s+|\n", text)
            if "\ufffd" not in sentence
            or "[повреждённый фрагмент]" not in render(sentence, corrections)
        )
    t = render(text, corrections)
    # Normalize labels as phrases before any individual code substitutions.
    t = re.sub(r"(?i)в evidence нет", "в источниках нет", t)
    t = re.sub(
        r"(?i)(указывает|называет) «?evidence пуст(?:ым)?»?", "не приводит внешних источников", t
    )
    t = re.sub(r"(?i)не закреплены: pins пустые,?", "требуют подтверждения.", t)
    t = re.sub(r"(?i)часть пояснений не прошла проверку структуры[.] ?", "", t)
    t = re.sub(r"(?i)other_flows\s*=\s*none", "других поступлений не предусмотрено", t)
    t = re.sub(r"(?:равны null с кодом|возвращают) NO_SOLUTION", "не определены", t)
    t = t.replace("требуют подтверждения. проверка", "требуют подтверждения. Проверка")
    t = t.replace("оправдывало бы CONFLICT или REJECT", "давало бы основание отклонить оценку")
    t = re.sub(r"(A-\d+) пуст[.]", r"В разделе \1 нет записей.", t)
    t = re.sub(
        r"(?im)^\s*(?:#+\s*)?Почему нужен (?:CLARIFY|Требует уточнений),? а не (?:CLEAR|Без замечаний)\s*[:?]?",
        "Выявленные замечания",
        t,
    )
    t = re.sub(
        r"(?i)(?:^|(?<=\s))(?:предварительная гипотеза(?: AI)?|гипотеза AI|доказательства пусты|взято из контекста|данные не подтверждены|входы не закреплены)[.:·]\s*",
        "",
        t,
    )
    t = re.sub(r"\s*\(accept_hypotheses\s*=\s*true\)", "", t, flags=re.I)
    t = re.sub(r"\s*\(omitted_checks(?:\s*=\s*\d+)?\)", "", t)
    t = (
        t.replace("ставят CLARIFY", "рекомендуют уточнить условия")
        .replace("итог CLARIFY", "вывод о необходимости уточнений")
        .replace("со статусом UNVERIFIED", "без независимой проверки")
        .replace("имеет статус UNVERIFIED", "не проверен независимо")
        .replace("на D14", "по расчёту")
    )
    t = re.sub(
        r"\b(из|по|с|в) (A-\d\d)\b",
        lambda m: m[1]
        + " "
        + {"из": "раздела", "по": "разделу", "с": "разделом", "в": "разделе"}[m[1]]
        + " "
        + m[2],
        t,
    )
    t = re.sub(
        r"\bA-([0-9]{2})\b", lambda m: "«" + ROLES.get(int(m[1]), "эксперт").capitalize() + "»", t
    )
    t = re.sub(r"\b(?:D14|D5[3-8])\b", lambda m: CELLS[m[0]], t)
    return re.sub(
        r"(?<![\w/])([A-Za-z][A-Za-z_0-9]*)(?![\w/])", lambda m: CODES.get(m[0], m[0]), t
    ).strip()


ROLES = dict(
    enumerate(
        (
            "бизнес-модель",
            "план исследования",
            "рынок",
            "план запуска",
            "капитальные затраты",
            "команда",
            "расходы",
            "продажи",
            "налоги",
            "финансирование",
            "проверка источников",
            "проверка условий",
            "сверка параметров",
            "финансовая экспертиза",
            "арбитраж",
            "инвестиционный анализ",
            "риски",
            "сравнение сценариев",
            "чувствительность",
            "рекомендации",
        ),
        3,
    )
)
CELLS = dict(
    zip(
        ("D14", "D53", "D54", "D55", "D56", "D57", "D58"),
        ("потребность в финансировании", "NPV", "XIRR", "окупаемость", "ROI", "PI", "FCF"),
        strict=True,
    )
)


def presentation(slots, proposals):
    texts = {
        k: r["summary"]
        for k, slot in slots.items()
        if (r := slot.get("result")) and isinstance(r.get("summary"), str)
    }
    texts.update({k: v["rationale"] for k, v in proposals.items() if v.get("rationale")})
    corrections = readings(texts.values())
    return {k: prose(v, corrections) for k, v in texts.items()}


def reconcile_commentary(text, models):
    """Quarantine direct contradictions only. Never infer inputs from generated text."""
    if len(models) != 3 or not all(m.get("actuals") for m in models):
        return text
    parts = []
    statements = re.split(r"(?<=[.!?])\s+|\n+", text)
    for statement in statements:
        claim = statement.casefold()
        # A change in the rate is not the last month of execution. Consult recorded volumes only.
        if "внедрен" in claim and re.search(r"(?:только до|прекращ|после .{0,16}нул)",claim):
            cases=[m for m in models if m["name"].casefold()[:6] in claim] or models
            if all(any(o.get("last")==60 and "внедрен" in o["unit"].casefold()
                       for o in m.get("commercial",{}).values()) for m in cases):
                continue
        if re.search(r"\b(?:если|возможно|неверно|ошибочно|допустим|гипотеза)\b|[?«»]", claim):
            parts.append(statement)
            continue
        cases = [m for m in models if m["name"].casefold()[:6] in claim] or models
        facts = [m["actuals"] for m in cases]

        def every(key, predicate):
            return all(f.get(key) is not None and predicate(f[key]) for f in facts)

        def values(key):
            return [m["metrics"].get(key, {}).get("value") for m in cases]

        conflict = (
            (
                all(m["metrics"].get("PP", {}).get("error") == "NO_SOLUTION" for m in cases)
                and re.search(
                    r"\b(?:проект окупается|окупаемость (?:достигнута|наступает)|срок окупаемости\s*[—:=]\s*\d)",
                    claim,
                )
            )
            or (
                every("profit", lambda v: v < 0)
                and re.search(
                    r"(?:суммарная чистая прибыль положительна|за 60 месяцев получена чистая прибыль)",
                    claim,
                )
            )
            or (
                every("levies", lambda v: v > 0)
                and re.search(
                    r"(?:взносы не (?:начислены|учтены)|страховые взносы отсутствуют)", claim
                )
            )
            or (
                all(v and v > 0 for v in values("GAP"))
                and re.search(
                    r"(?:дефицита нет|дополнительное финансирование не требуется|кассовый разрыв отсутствует)",
                    claim,
                )
            )
            or (
                all(v and v < 0 for v in values("FCF"))
                and re.search(
                    r"(?:суммарный|итоговый) (?:fcf|свободный денежный поток) положител", claim
                )
            )
            or (
                all(f.get("first_nonnegative_ebit_month") is None for f in facts)
                and re.search(r"операционная безубыточность (?:достигнута|наступает)", claim)
            )
            or (
                every("distribution", lambda v: v == 0)
                and every("residual", lambda v: v == 0)
                and re.search(r"(?:полная потеря инвестиций|инвесторы теряют весь капитал)", claim)
            )
        )
        if not conflict:
            parts.append(statement)
            if "окупаем" in claim or "окупает" in claim:
                key="DPP" if "дисконт" in claim else "PP"
                for m in cases:
                    record=m.get("payback",{}).get(key)
                    if record and record["lost"] is not None:
                        stable=record["stable"]
                        final=f"{stable} мес." if stable is not None else "не достигнута"
                        note=f'{m["name"]} · {key}. Первое достижение через {record["first"]} мес., устойчивая окупаемость до конца горизонта — {final}'
                        if note not in parts:
                            parts.append(note)
    return "\n".join(parts) if len(parts) != len(statements) else text
