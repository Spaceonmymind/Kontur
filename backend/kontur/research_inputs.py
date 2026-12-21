"""Small, separately versioned synthetic experiment over exact Excel operands."""

from pydantic import Field

from .auth import StrictModel

CASE = "synthetic_user_v1"
VERSION = "synthetic-inputs/1"


class Assumptions(StrictModel):
    launch_month: int = Field(strict=True, ge=1, le=36)
    server_quantity: int = Field(strict=True, ge=0, le=20)
    server_unit_cost: int = Field(strict=True, ge=0, le=2_000_000)
    employees: int = Field(strict=True, ge=0, le=25)
    salary: int = Field(strict=True, ge=0, le=300_000)
    server_rent: int = Field(strict=True, ge=0, le=500_000)
    marketing_per_sale: int = Field(strict=True, ge=0, le=1_000)
    stock_2_volume: int = Field(strict=True, ge=0, le=10_000)
    stock_2_price: int = Field(strict=True, ge=1, le=5_000)


# The labels follow the book. D40 is a formula and remains untouched.
FIELDS = (
    ("launch_month", "План проекта!H5", "Общие параметры", "Номер месяца запуска", "месяц"),
    ("server_quantity", "Капитальные затраты!C7", "Инвестиции и оборудование", "Серверы: количество", "шт."),
    ("server_unit_cost", "Капитальные затраты!D7", "Инвестиции и оборудование", "Сервер: цена за единицу", "руб."),
    ("employees", "ФОТ!D18", "Персонал и зарплаты", "Численность по строке «Архитектор»", "чел."),
    ("salary", "ФОТ!E18", "Персонал и зарплаты", "Оклад по строке «Архитектор»", "руб./мес."),
    ("server_rent", "Расходы и Выручка!D9", "Постоянные расходы", "Аренда серверной", "руб./мес."),
    ("marketing_per_sale", "Расходы и Выручка!D22", "Переменные расходы", "Маркетинг на продажу товара 1", "руб./шт."),
    ("stock_2_volume", "Расходы и Выручка!E36", "Продажи и выручка", "Начальный объём товара 2", "шт./мес."),
    ("stock_2_price", "Расходы и Выручка!E40", "Продажи и выручка", "Цена товара 2", "руб./шт."),
)


def public_fields():
    properties = Assumptions.model_json_schema()["properties"]
    return [
        dict(key=key, group=group, label=label, unit=unit, address=address,
             minimum=properties[key]["minimum"], maximum=properties[key]["maximum"])
        for key, address, group, label, unit in FIELDS
    ]


def apply(bundle, inputs):
    params = bundle["cases"]["baseline"]["parameters"].copy()
    for key, address, *_ in FIELDS:
        if address not in params or address in bundle["records"]:
            raise ValueError("unapproved synthetic operand")
        params[address] = getattr(inputs, key)
    return params
