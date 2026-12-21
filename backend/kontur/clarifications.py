"""Conservative intake mapping for the research profile only."""

import re
from .license_sales import device_project


def summarize(description, answers):
    license_sale = device_project(description)
    changes, notes, errors = {}, [], []

    def number(key):
        text = answers.get(key, "").strip()
        if not text or text.casefold() in {"не знаю", "неизвестно", "нет данных"}:
            return None
        if not re.fullmatch(r"[0-9]{1,9}", text) or int(text) < 1:
            errors.append("Укажите одно положительное целое число без единиц или «не знаю».")
            return None
        return int(text)

    launch = number("launch_month")
    if launch:
        if launch > 60:
            errors.append("Месяц запуска должен быть от 1 до 60.")
        else:
            changes["P-1-H5"] = launch
    if license_sale and not re.search(
        "подпис|ежемесяч|аренд", answers.get("license_term", ""), re.I
    ):
        sales, buyers, devices, cac = map(number, ("sales_volume", "buyers", "devices", "cac"))
        if buyers and devices:
            if sales and sales != buyers * devices:
                errors.append("Продажи не совпадают с числом организаций × размер закупки.")
            sales = buyers * devices
        if sales:
            changes["P-4-D36"] = sales
            if cac and devices:
                changes["P-4-D22"] = cac / devices
            elif cac:
                notes.append("Для распределения CAC нужен размер одной закупки.")
        else:
            errors.append(
                "Нужны продажи лицензий в месяц или число покупателей и устройств на сделку. Объём шаблона не используется."
            )
    else:
        notes.append(
            "Единица разовой продажи не подтверждена. Подписку нельзя записать в продажи лицензий."
        )
        if answers.get("sales_volume") or answers.get("license_term"):
            errors.append("Проверьте совместимость монетизации с разовыми продажами.")
    if answers.get("unit_price"):
        notes.append(
            "Цена — ориентир для анализа. Цена первого продукта вычисляется из себестоимости и наценки."
        )
    if any(answers.get(k) for k in ("payroll", "operating_costs", "capex", "team", "channel")):
        notes.append(
            "Команда, каналы и суммарные расходы остаются в анализе до разбивки по статьям."
        )
    return dict(changes=changes, notes=notes, errors=errors, license_sale=license_sale)
