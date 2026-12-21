"""Public pilot taxonomy, unrelated to IFTP calculation cells."""
from .markets import PROFILES

SECTORS = {v[0]:v[1] for v in PROFILES.values()}
LEGACY = {
    "Продажи и CRM": "CRM автоматизация продаж",
    "Управление персоналом": "HR HRM HCM ATS подбор персонала",
    "Документооборот": "ЭДО документооборот",
    "Онлайн-образование": "LMS онлайн обучение",
    "Электронная коммерция": "eCommerce интернет-магазины",
}


def sector(description):
    head = description.partition("\n")[0]
    name = head.removeprefix("Сфера рынка: ")
    return name if head != name and name in {**LEGACY,**SECTORS} else None
