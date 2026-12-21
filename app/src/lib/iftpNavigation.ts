export type ScreenKey = 'overview' | 'plan' | 'team' | 'commercial' | 'funding' | 'statements' | 'research'

export const navItems: { id: ScreenKey; label: string; code: string }[] = [
  { id: 'overview', label: 'Обзор', code: 'D-01' },
  { id: 'plan', label: 'План и CAPEX', code: 'P-01' },
  { id: 'team', label: 'Команда и ФОТ', code: 'H-01' },
  { id: 'commercial', label: 'Выручка и расходы', code: 'C-01' },
  { id: 'funding', label: 'Финансирование', code: 'F-01' },
  { id: 'statements', label: 'ОФР и ОДДС', code: 'R-01' },
  { id: 'research', label: 'ИИ-исследование', code: 'AI-01' },
]

export const iftpTitles: Record<ScreenKey, string> = {
  overview: 'Инвестиционный обзор',
  plan: 'План проекта и капитальные затраты',
  team: 'Команда и фонд оплаты труда',
  commercial: 'Выручка и расходы',
  funding: 'Финансирование',
  statements: 'ОФР и ОДДС',
  research: 'ИИ-исследование допущений',
}


export const parameterCategories = [
  'Общие сведения и сроки', 'Инвестиции и оборудование', 'Команда и ФОТ',
  'Продукты, продажи и выручка', 'Постоянные и переменные расходы', 'Финансирование и налоги',
] as const
