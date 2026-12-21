"""Bind the 2.2 posting graph to editable Excel cells on the cohort workbook."""

from datetime import date
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter as col
from financial_engine import profile22 as fe


class X:
    def __init__(self, formula):
        self.formula = formula

    def __str__(self):
        return self.formula

    def __add__(self, b):
        return X(f"({self}+{b})")

    __radd__ = __add__

    def __sub__(self, b):
        return X(f"({self}-{b})")

    def __rsub__(self, b):
        return X(f"({b}-{self})")

    def __neg__(self):
        return X(f"(-{self})")

    def __mul__(self, b):
        return X(f"({self}*{b})")

    __rmul__ = __mul__

    def __truediv__(self, b):
        return X(f"({self}/{b})")

    def __gt__(self, b):
        return X(f"(--({self}>{b}))")

    def select(self, a, b):
        return X(f"IF({self},{a},{b})")

    def pos(self):
        return X(f"MAX(0,{self})")


def link(sheet, key):
    return X(f"'{sheet.title}'!{key}")


def write(sheet, addr, value):
    sheet[addr] = "=" + str(value) if isinstance(value, X) else value
    return link(sheet, addr)


LABELS = {
    "investment": "Внешний капитал",
    "draw": "Транши",
    "repayment": "Основной долг · погашение",
    "distribution": "Выплаты инвесторам",
    "interest": "Ставка займа",
    "own": "Взнос собственников",
    "residual": "Остаточная стоимость",
    "debt": "Долг на конец",
    "accrued": "Начисленные проценты",
    "paid": "Выплаченные проценты",
    "unpaid": "Проценты к уплате",
    "payroll": "Полная стоимость команды",
    "gross_pay": "Начисленная зарплата",
    "pit": "НДФЛ",
    "social": "Страховые взносы",
    "net": "На руки",
    "injury": "Травматизм",
    "pay_cash": "Выплаты по ФОТ",
    "people": "Численность",
    "ebitda": "EBITDA",
    "ebit": "Операционная прибыль",
    "gross_profit": "Валовая прибыль",
    "net_sales": "Без НДС",
    "revenue": "Продажи с НДС",
    "cash": "Оплаты клиентов",
    "advance": "Авансы",
    "opex": "Операционные расходы",
    "direct": "Прямые затраты",
    "capex": "Капитальные затраты",
    "depreciation": "Амортизация",
    "marketing": "Маркетинг",
    "vat": "НДС начислено",
    "vat_rate": "Ставка НДС",
    "vat_due": "НДС уплата",
    "tax": "Налог начислен",
    "paid_tax": "Налог уплачен",
    "project_paid_tax": "Налог проекта уплачен",
    "tax_income": "Доход для порогов с января",
    "basis": "База с начала периода",
    "profit": "Чистая прибыль",
    "fcf": "FCF проекта",
    "cum_project": "Накопленный FCF",
    "after_debt": "Поток после обслуживания",
    "investor": "Поток инвесторов",
    "change_cash": "Изменение денег",
    "balance": "Денежный остаток",
    "pv": "PV проекта",
    "ipv": "PV инвесторов",
    "cum_pv": "Накопленный PV",
    "general": "ОСН · 1 да",
    "book": "Остаток ОС",
    "prior": "Доход прошлого года",
    "vat_balance": "НДС к уплате",
    "liability": "Налог к уплате",
}


def build(book, raw, edit):
    f = raw["proposals"]["A-12"]
    tax = raw["proposals"]["A-11"]
    pos = raw["proposals"]["A-08"]["positions"]
    report = book["ОФР + ОДДС"]
    fund = book["Финансирование и Налоги"]
    summary = book["Обзор"]
    staff = book["ФОТ"]
    sales = book["Расходы и Выручка"]
    ledger = book.create_sheet("Регистр")
    inputs = book.create_sheet("Условия")
    cohort = book.create_sheet("Базы ФОТ")
    cohort.append(
        [
            "Должность",
            "Месяц",
            "С месяца",
            "Осталось",
            "Нанято",
            "Gross с января",
            "До месяца",
            "Начислено",
            "Взносы",
            "Травматизм",
            "База",
            "Сверх базы",
        ]
    )
    inputs.append(["Условия · доли и рубли", "Значение"])
    for i, (label, v) in enumerate(
        [
            ("Доход за предыдущий год", tax.get("previous_income", 0)),
            ("Тариф ИТ · 1 при наличии права", tax.get("it_tariff", 0)),
            ("Травматизм", tax.get("injury_rate", 0.002)),
            ("Ставка инвестора · пусто без оценки", f.get("investor_discount")),
            ("Период уплаты процентов, мес.", f.get("pay_every", 1)),
            ("Сложные проценты · 1 да", f.get("capitalize", 0)),
            ("Стоимость выхода, если задана", f.get("residual", 0)),
        ],
        2,
    ):
        inputs["A" + str(i)] = label
        edit(inputs["B" + str(i)], v)
    inputs["A10"] = "РФ · " + raw["policy"]["version"]
    names = [
        "Год",
        "Прогноз",
        "Освобождение",
        "5% до",
        "УСН до",
        "ОС до",
        "Штат до",
        "НДС ОСН",
        "НДС 5%",
        "НДС 7%",
        "Прибыль",
        "Доходы",
        "Разница",
        "Минимум",
        "База взносов",
        "Основной",
        "Сверх",
        "ИТ",
        "ИТ сверх",
    ]
    inputs.append(names)
    rules = {}
    for row in raw["policy"]["years"]:
        # PostgreSQL JSONB does not preserve insertion order. Bind headings explicitly.
        keys = (
            "year",
            "forecast",
            "exempt",
            "five_limit",
            "limit",
            "assets",
            "staff",
            "vat",
            "low",
            "high",
            "profit",
            "income",
            "margin",
            "minimum",
            "ceiling",
            "normal",
            "extra",
            "it",
            "it_extra",
        )
        year = {key: row[key] for key in keys}
        i = inputs.max_row + 1
        inputs.append(list(year.values()))
        rules[year["year"]] = {k: link(inputs, col(j) + str(i)) for j, k in enumerate(year, 1)}
        for j, v in enumerate(year.values(), 1):
            if j > 2:
                edit(inputs.cell(i, j), v)
    inputs["A19"] = "Оклад на руки по месяцам · ₽"
    first = date.fromisoformat(raw["proposals"]["A-06"]["first"])
    staff_ids = sorted(
        int(k.split("!D")[1]) for k in raw["inputs"]["operands"] if k.startswith("ФОТ!D")
    )
    for j, r in enumerate(staff_ids):
        staff[f"F{r}"] = f"=IFERROR(SUM(H{r}:BO{r})/SUM(H{r - 1}:BO{r - 1}),0)"
        if j >= len(pos):
            for m in range(60):
                staff.cell(r, 8 + m, 0)
    staff["F6"] = "Средняя полная"
    for r in (17, 18, 19, 21, 22, 23, 30, 31, 32):
        for j in range(4, 64):
            fund.cell(r, j).value = None
    fund["B10"] = "Выплаты без налога на прибыль / УСН и процентов"
    fund["B34"] = "НДС начислено"
    report["B23"] = "Поставщики и маркетинг"
    report["B25"] = "Проценты уплачены"
    report["B26"] = "Налог на прибыль / УСН"
    report["B27"] = "НДС уплачен"
    report["B28"] = "Прочие расходы"
    fund["B14"] = "Потребность проекта"
    fund["B12"] = "До финансирования"
    summary["A1"] = "КОНТУР • ИФТП 2.2"
    summary["A16"] = (
        "NPV и XIRR от даты первого потока, факт/365. Несколько смен знака — ставка не подтверждена."
    )
    summary["E6"] = "ROI инвесторов"
    summary["A17"] = (
        "ROI по заданным потокам. Без выплат и цены выхода −100% не означает установленную потерю капитала."
    )
    report["B56"] = "ROI инвесторов"
    report["B24"] = "Выплаты по ФОТ"
    report["B38"] = "Привлечённый капитал"
    report["B41"] = "Выплаты владельцам"
    # Preserve the original calendar and cohort links, replace all financing formulas.
    obligations = book["Когорты"]
    obligations["O1"] = "НДС в авансах"
    obligations["P1"] = "НДС в дебиторах"
    quotes, flow = book["Монетизация"], book["Продажи"]
    quotes["R1"] = "Тариф без НДС = 1, с НДС = 0"
    quotes.column_dimensions["R"].width = 32
    flow["N1"] = "Тариф новой продажи с НДС"
    flow["G1"] = "Начислено в базе тарифа"
    flow["H1"] = "Оплата в базе тарифа"
    for letter in ("G", "H", "N"):
        flow.column_dimensions[letter].width = 28
    flow["D1"] = "Оплачиваемые единицы"
    flow["E1"] = "По тарифу, ₽"
    flags = []
    for r, key in enumerate(sorted(raw["terms"]), 2):
        edit(
            quotes[f"R{r}"],
            int(raw["proposals"]["A-10"]["offers"][key].get("price_basis") == "net"),
        )
        flag = link(quotes, f"R{r}")
        flags.append(X(f"IF(OR({flag}=1,{flag}=0),{flag},NA())"))
    addresses = {}
    matrices = []
    ledger["A1"] = "Месяц · ₽"
    for i in range(60):
        when = fe.add_months(first, i)
        c, s, h = col(i + 4), col(i + 5), col(i + 8)
        letter_col = col(i + 2)
        rule = rules[when.year]
        x = {}

        def post(k, v):
            row = addresses.setdefault(k, len(addresses) + 2)
            ledger[f"A{row}"] = LABELS.get(k, k)
            x[k] = write(ledger, letter_col + str(row), v)
            return x[k]

        def inp(j):
            return link(inputs, "B" + str(j))

        def cell(r):
            return link(report, c + str(r))

        write(
            ledger,
            letter_col + "1",
            X(f"IF({cell(4)}=DATE({when.year},{when.month},1),{cell(4)},NA())"),
        )
        ledger[letter_col + "1"].number_format = "mm.yyyy"
        for k in fe.SCHEDULES:
            post(k, 0)
            addr = letter_col + str(addresses[k])
            edit(ledger[addr], f.get(k, {}).get(str(i + 1), 0))

        def quoted(letter, exclusive=False):
            return sum(
                link(flow, letter + str(2 + 60 * j + i)) * (flag if exclusive else 1)
                for j, flag in enumerate(flags)
            )

        for k, v in dict(
            revenue=quoted("G"),
            cash=quoted("H"),
            advance=quoted("M"),
            receivable=quoted("L"),
            net_tariff_sales=quoted("G", True),
            net_tariff_cash=quoted("H", True),
            direct=link(sales, s + "23"),
            capex=link(fund, c + "9"),
            depreciation=link(sales, s + "14"),
            marketing=link(sales, s + "22"),
            opex=sum(link(sales, s + str(r)) for r in [9, 10, 11, 12, 15, 16, 17, 18, 19]),
            own=cell(37),
            interest=link(fund, "D15"),
            residual=inp(8) if i == 59 else 0,
            due=X(f"OR(MOD({i + 1},{inp(6)})=0,{int(i == 59)})"),
            compound=inp(7),
            prior_input=inp(2),
            osn=X(f"""--({link(fund, "D27")}="ОСН")"""),
            on_income=X(f"""--({link(fund, "D27")}="УСН доходы")"""),
        ).items():
            post(k, v)
        totals = dict.fromkeys(
            ["net", "gross_pay", "pit", "social", "injury", "payroll", "people"], 0
        )
        for j, key in enumerate(sorted(pos)):
            r = staff_ids[j]
            item = pos[key]
            if i == 0:
                inputs.cell(20 + j, 1).value = item["title"]
                inputs.cell(20 + j, 1).data_type = "s"
            write(inputs, letter_col + "19", cell(4))
            inputs[letter_col + "19"].number_format = "mm.yyyy"
            salary = inputs.cell(20 + j, 2 + i)
            salary.value = f"='ФОТ'!E{r}"
            if str(i + 1) in item.get("salaries", {}):
                edit(salary, item["salaries"][str(i + 1)])
            start = max(0, i + 1 - when.month)
            counts = [link(staff, col(m + 8) + str(r - 1)) for m in range(start, i + 1)]
            pay = [link(inputs, col(m + 2) + str(20 + j)) for m in range(start, i + 1)]
            offset = cohort.max_row + 1

            def save(n, k, v):
                row = offset + n
                if k == 1:
                    cohort.cell(row, 1, j + 1)
                    cohort.cell(row, 2, i + 1)
                    cohort.cell(row, 3, start + n + 1)
                return write(cohort, col(4 + k) + str(row), v)

            values = fe.payroll(
                counts,
                pay,
                rule["ceiling"],
                fe.choose(inp(3) > 0, rule["it"], rule["normal"]),
                fe.choose(inp(3) > 0, rule["it_extra"], rule["extra"]),
                inp(4),
                save,
            )
            # Sum the compact cohort columns instead of nesting the month expressions.
            vals = [
                X(f"SUM('Базы ФОТ'!{letter}{offset}:{letter}{offset + len(pay) - 1})")
                for letter in "HIJ"
            ]
            pay_g, social, accident = vals
            cost = write(staff, h + str(r), pay_g + social + accident)
            for k, v in dict(
                gross_pay=pay_g,
                net=values["net"],
                social=social,
                injury=accident,
                payroll=cost,
                people=counts[-1],
            ).items():
                totals[k] += v
        totals["pit"] = totals["gross_pay"] - totals["net"]
        for k, v in totals.items():
            post(k, v)
        write(sales, s + "13", x["payroll"])
        prev = matrices[-1] if matrices else {}

        def settle_tax(rate):
            sums = [[], [], [], []]
            for source in range(len(raw["terms"])):
                flag = flags[source]
                row = 2 + 60 * source + i
                tariff = (
                    link(flow, f"O{row}")
                    if flow[f"O{row}"].value is not None
                    else link(quotes, f"D{source + 2}")
                )
                write(flow, f"N{row}", tariff * (1 + rate * flag))
                start = 2 + 1830 * source + i * (i + 1) // 2
                for r in range(start, start + i + 1):
                    last = r - i
                    for j, (balance, used, credit) in enumerate([("N", "I", "O"), ("M", "L", "P")]):
                        carry = 0
                        if r < start + i:
                            carry = f"IF({balance}{last}>0,{credit}{last}*MAX(0,{balance}{last}-{used}{r}+{used}{last})/{balance}{last},0)"
                        fresh = (
                            f"MAX(0,{balance}{r}-MAX(0,{balance}{last}-{used}{r}+{used}{last}))"
                            if r < start + i
                            else f"{balance}{r}"
                        )
                        obligations[f"{credit}{r}"] = (
                            f"={carry}+{fresh}*{rate}/(1+{rate}*(1-{flag}))"
                        )
                        if r == start:
                            sums[j].append(X(f"SUM('Когорты'!{credit}{start}:{credit}{start + i})"))
                            sums[j + 2].append(sums[j][-1] * flag)
            return [sum(seq) for seq in sums]

        fe.monthly(x, prev, when.month, rule, post, settle_tax)
        write(sales, s + "51", x["revenue"])
        write(fund, c + "11", x["revenue"])
        for r, k in [(21, "cash"), (64, "receivable"), (65, "advance")]:
            write(report, c + str(r), x[k])
        # Reject impossible schedules after local edits, rather than inventing a draw.
        debt_addr = letter_col + str(addresses["debt"])
        debt_formula = ledger[debt_addr].value[1:]
        ledger[debt_addr] = (
            f"=IF(OR({debt_formula}<0,{x['draw']}<0,{x['repayment']}<0),NA(),{debt_formula})"
        )
        for row, v in fe.statements(x, cell(4)).items():
            if row not in (4, 21, 37):
                write(report, c + str(row), v)
        for row, v in {
            10: x["operating"],
            12: x["fcf"],
            34: x["vat"],
            35: x["tax"],
            37: fe.choose(x["general"] > 0, X('"ОСН"'), link(fund, "D27")),
            38: x["vat_rate"],
        }.items():
            write(fund, c + str(row), v)
        post("pv", X(f"{x['fcf']}/(1+'ОФР + ОДДС'!D51)^(({letter_col}1-B1)/365)"))
        post("ipv", X(f"{x['investor']}/(1+{inp(5)})^(({letter_col}1-B1)/365)"))
        post("cum_pv", prev.get("cum_pv", 0) + x["pv"])
        post("positive", x["pv"].pos())
        post("negative", (-x["pv"]).pos())
        for k in ("cum_project", "cum_pv"):
            post(
                k + "_hit",
                X(f"IF(AND(MIN(B{addresses[k]}:{letter_col}{addresses[k]})<0,{x[k]}>=0),{i},99)"),
            )
        for k in ("fcf", "investor"):
            prior = prev.get(k + "_sign", 0)
            post(k + "_sign", X(f"IF({x[k]}=0,{prior},SIGN({x[k]}))"))
            post(k + "_flip", X(f"--({prior}*{x[k + '_sign']}<0)"))
        matrices.append(x)

    def span(k):
        n = addresses[k]
        return f"'Регистр'!B{n}:BI{n}"

    # Excel XIRR may return near-zero with a material residual on loss-making
    # projects. For one sign change bracket the dated zero as the engine does.
    roots = book.create_sheet("Корни")
    roots.append(["Поток", "Низ ln(1+r)", "Верх ln(1+r)", "ln(1+r)", "Невязка, ₽"])

    def irr(k):
        start = roots.max_row + 1
        end = start + 83
        for r in range(start, end + 1):
            t = r - 1
            lo = -32 if r == start else f"=IF(SIGN(E{t})=SIGN(E{start}),D{t},B{t})"
            hi = 32 if r == start else f"=IF(SIGN(E{t})=SIGN(E{start}),C{t},D{t})"
            roots.append(
                [
                    k,
                    lo,
                    hi,
                    f"=(B{r}+C{r})/2",
                    f"=SUMPRODUCT({span(k)}*EXP(-D{r}*('Регистр'!B1:BI1-'Регистр'!B1)/365))",
                ]
            )
        # Endpoints must retain their own sign, independent of the midpoint.
        roots[f"D{start}"] = f"=B{start}"
        return (
            f'IF(SUM({span(k + "_flip")})>1,"Не подтверждён",'
            f"IF(OR(SUM({span(k + '_flip')})=0,ABS(Корни!E{end})>1E-8*SUMPRODUCT(ABS({span(k)}))),"
            f'"Нет решения",EXP(Корни!D{end})-1))'
        )

    capital = f"SUM({span('own')})+SUM({span('investment')})"

    def pp(k):
        low = f"MIN({span(k + '_hit')})"
        return f'IF({low}=99,"Нет окупаемости",{low})'

    formulas = [
        f"SUM({span('pv')})",
        irr("fcf"),
        pp("cum_project"),
        f'IFERROR(SUM({span("investor")})/({capital}),"Нет вложений")',
        f'IFERROR(SUM({span("positive")})/SUM({span("negative")}),"Нет оттока")',
        f"SUM({span('fcf')})",
        pp("cum_pv"),
        f"IF(OR(ISBLANK('Условия'!B5),({capital})=0),\"Нет оценки\",SUM({span('ipv')}))",
        f'IF(({capital})=0,"Нет вложений",{irr("investor")})',
        f"MAX(0,-MIN({span('cum_project')}))",
        f"MAX(0,-MIN({span('balance')}))",
    ]
    for i, formula in enumerate(formulas, 53):
        report[f"D{i}"] = "=" + formula
    # A non-negative last balance alone does not establish payback.
    # Last negative zero-based month + 1 gives the first lasting crossing.
    for i,(k,label) in enumerate((("cum_project","PP"),("cum_pv","DPP"))):
        values=span(k)
        stable=f'IF(OR(MIN({values})>=0,Регистр!BI{addresses[k]}<0),"Не достигнута",LOOKUP(2,1/({values}<0),COLUMN({values}))-1)'
        summary[f"A{28+i*2}"]=label+" · первое достижение, мес."
        summary[f"B{28+i*2}"]="="+pp(k)
        summary[f"A{29+i*2}"]=label+" · устойчиво до конца, мес."
        summary[f"B{29+i*2}"]="="+stable
    fund["D14"] = "='ОФР + ОДДС'!D62"
    for r, label in enumerate(
        [
            "Дисконтированный срок, мес.",
            "NPV инвесторов",
            "XIRR инвесторов",
            "Потребность",
            "Максимальный дефицит",
        ],
        59,
    ):
        report[f"B{r}"] = label
        summary[f"A{r - 40}"] = label
        summary[f"B{r - 40}"] = f"='ОФР + ОДДС'!D{r}"
    for i in range(5, 64):
        for r in [60, 61]:
            report.cell(r, i).value = None
    for i, key in enumerate(
        [
            "gross_profit",
            "ebitda",
            "ebit",
            "after_debt",
            "investor",
            "accrued",
            "debt",
            "unpaid",
            "project_paid_tax",
        ],
        66,
    ):
        report[f"B{i}"] = LABELS[key]
        for j, mat in enumerate(matrices):
            write(report, col(4 + j) + str(i), mat[key])
    for sh in (ledger, inputs, cohort):
        sh.column_dimensions["A"].width = 42
        for cell in sh[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="19344C")
        sh.freeze_panes = "B2"
    summary["A25"] = (
        "Ставки и ФОТ — «Условия». Транши, взносы и выплаты — первые четыре строки «Регистр»."
    )
    summary["A26"] = (
        "Прогнозные ставки с 2028 года. Чтобы перенести начало горизонта, выгрузите новую версию."
    )
    return addresses
