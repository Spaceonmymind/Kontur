import './sectorProduct.css'
import { customerText } from './lib/customerText'
import type { Choice } from './lib/industry'
import { useState } from 'react'
import type { Market } from './lib/industry'
import type { Book } from './lib/analysisBook'

type Investment = {
  need: number
  npv: number
  pi: number | null
  roi: number | null
  pp: number | null
  xirr: number | null
  reason: string
  capex: number
  equity: number
  fcf: number
  gap: number
  notes: string[]
  factor: number
}
type Period = {
  cash: Record<string, number>
  units: number
  revenue: number
  cost: number
  profit: number
  income: Record<string, number>
  costs: Record<string, number>
  counts: Record<string, number>
}
type Scenario = {
  investment: Investment
  name: string
  timing: string
  months: Period[]
  years: Period[]
}
export type Sector = Market & {
  draft?: boolean
  proposed_staff?: Market['choice']['staff']
  demand_path?: string
  fixture?: boolean
  description?: string
  insights?: { partial: boolean; sections: string[][]; urls: string[] }
  advice?: Record<
    string,
    { label: string; value: number; unit: string; basis: string }
  >
  number: number
  project_name: string
  finance_preview?: boolean
  preview: boolean
  forecast: {
    labels: Record<string, string>
    assumptions: [string, number, string][]
    notice: string
    unit: string
    plans: { label: string; cases: Scenario[] }[]
  }
}
const fmt = (n: number) =>
  n.toLocaleString('ru-RU', { maximumFractionDigits: 2 })
const sum = (s: Scenario, k: 'revenue' | 'cost' | 'profit') =>
  s.years.reduce((a, r) => a + r[k], 0)
const table = (rows: Period[], unit: string, kind: string) => [
  [kind, unit, 'Выручка, ₽', 'Затраты, ₽', 'Валовая прибыль, ₽'],
  ...rows.map((r, i) => [
    String(i + 1),
    ...[r.units, r.revenue, r.cost, r.profit].map(fmt),
  ]),
]
function breakdown(rows: Period[]) {
  return (['income', 'costs', 'counts'] as const).flatMap((group) =>
    Object.keys(rows[0][group]).map((k) => [
      { income: 'Выручка · ', costs: 'Расход · ', counts: '' }[group] + k,
      ...rows.map((r) => fmt(r[group][k])),
    ]),
  )
}
const header = ['Показатель', 'Год 1', 'Год 2', 'Год 3', 'Год 4', 'Год 5']
function Grid({ rows }: { rows: string[][] }) {
  return (
    <div className="portal-table-scroll" tabIndex={0}>
      <table className="portal-table">
        <thead>
          <tr>
            {rows[0].map((c, i) => (
              <th key={i}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(1).map(([label, ...cells], i) => (
            <tr key={i}>
              <th scope="row">{label}</th>
              {cells.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
type Workspace = {
  tab: number
  setTab: (i: number) => void
  editable: boolean
  save: (m: Choice) => Promise<void>
}
const tabs = [
  'Обзор',
  'План и CAPEX',
  'Команда и ФОТ',
  'Выручка и расходы',
  'Финансирование',
  'ОФР и ОДДС',
  'ИИ-исследование',
]
const keys = [
  'payroll',
  'charges',
  'marketing',
  'admin',
  'infra',
  'implementation',
  'capex',
  'equity',
  'tax',
  'discount',
  'lag',
  'launch',
  'equipment',
]
function Chart({
  rows,
  series,
}: {
  rows: Period[]
  series: [string, (r: Period) => number][]
}) {
  const all = series.flatMap(([, f]) => rows.map(f))
  const low = Math.min(0, ...all),
    high = Math.max(1, ...all)
  const y = (n: number) => 134 - (120 * (n - low)) / (high - low)
  const colors = ['#ff944c', '#56cbbc', '#a6afff']
  return (
    <figure className="sector-chart">
      <figcaption>
        {series.map(([name], i) => (
          <span key={name} style={{ color: colors[i] }}>
            {name} · ₽{' '}
          </span>
        ))}
      </figcaption>
      <svg
        role="img"
        aria-label={series.map((a) => a[0]).join(', ')}
        viewBox="0 0 760 160"
      >
        <path d={'M90 ' + y(0) + 'H745'} stroke="#76818b" />
        {[high, low].map((n, i) => (
          <text key={i} x="2" y={y(n) + 4} fontSize={11} fill="currentColor">
            {fmt(Math.round(n))}
          </text>
        ))}
        {series.map(([label, f], k) => (
          <polyline
            key={label}
            stroke={colors[k]}
            strokeWidth={2.2}
            fill="none"
            points={rows.map((r, j) => 90 + j * 11 + ',' + y(f(r))).join(' ')}
          />
        ))}
        {[1, 12, 24, 36, 48, 60].map((j) => (
          <text
            key={j}
            x={85 + (j - 1) * 11}
            y="155"
            fontSize="11"
            fill="currentColor"
          >
            {j} мес.
          </text>
        ))}
      </svg>
    </figure>
  )
}
export function SectorForecast({
  m,
  base,
  version,
  workspace,
}: {
  workspace?: Workspace
  m: Sector
  base: string
  version: string
}) {
  const [index, select] = useState(1)
  const [mode, choose] = useState(0)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState(false)
  const plan = m.forecast.plans[mode] ?? m.forecast.plans[0]
  const s = plan.cases[index]
  const flow = ['edtech', 'govtech_finance'].includes(m.choice.key)
  const unit = flow ? m.unit : m.unit + ' на конец периода'
  const notice =
    (m.fixture ? 'Тестовый ответ AI, без платного вызова. ' : '') +
    m.forecast.notice
      .replace('SF-1.0 · ', '')
      .replace(', отдельно от ИФТП', '') +
    (m.preview || m.finance_preview
      ? ' Предпросмотр по сохранённым допущениям. История не изменена.'
      : '')
  const basis = [
    'Годовой охват — оценка доступного объёма. Дробные величины обозначают ожидания.',
    'Стресс задерживает запуск на квартал, инвестиции и общие расходы выше на 10%. Ускорение предполагает набор за срок до девяти месяцев и снижение этих затрат на 10%.',
    m.choice.key === 'ai_agents'
      ? 'Обработка всех задач, оплата только платных. Внедрения по приросту клиентов без замены выбывших. Себестоимость внедрения учтена по допущению.'
      : m.choice.key === 'edtech'
        ? 'В годовом охвате учтены продления предыдущей когорты. Возвраты только по новым курсам. Преподаватели и платформа рассчитаны на весь год.'
        : m.choice.key === 'govtech_finance'
          ? 'Все суммы вероятностные. Показаны равномерно распределённые оценки приёмки равноценных этапов и сопровождения. Сроки оплат заданы предположительно.'
          : m.choice.key === 'data_api'
            ? 'Подписка и оплата запросов взаимоисключающие. Обработка оплачивается для всех запросов.'
            : 'Выручка предполагает получение комиссии и платы за узлы. Аудит распределён на год.',
    m.risk,
  ]
  const tab = workspace?.tab ?? 0
  const [draft, setDraft] = useState(m.choice)
  const [issue, setIssue] = useState('')
  const params: Record<string, number> = {
    launch: 1,
    equipment: 60,
    ...Object.fromEntries(
      m.forecast.assumptions.map(([label, value]) => [
        keys.find((k) => labels[k] === label) ?? label,
        value,
      ]),
    ),
  }
  const advice = m.advice ?? {}
  const sources = m.insights?.urls ?? []
  const story = (m.insights?.sections ?? []).map(([label, ...lines]) => ({
    title: label,
    lines: lines.map((t) =>
      customerText(t)
        .replace(/\bCLARIFY\b/g, 'требует уточнения')
        .replace(/\bHIGH\b/g, 'высокая')
        .replace(/\bLOW\b/g, 'низкая')
        .replace(/\bMEDIUM\b/g, 'средняя')
        .replace(/\b(?:PROTOTYPE_ONLY|DRAFT_UNCONFIRMED)\b/g, 'предварительно'),
    ),
    urls: [] as string[],
  }))
  const hypotheses = Object.entries(advice).map(
    ([key, a]) =>
      a.label +
      ' · ' +
      fmt(a.value * (m.fields[key]?.unit.startsWith('%') ? 100 : 1)) +
      ' ' +
      a.unit +
      ' — ' +
      customerText(a.basis),
  )
  const savedStaff = m.choice.staff?.length
    ? m.choice.staff
    : (m.proposed_staff ?? [])
  const staff = draft.staff?.length ? draft.staff : savedStaff
  const staffing = [
    ['Роль', 'Человек', 'Оклад, ₽', 'С месяца'],
    ...savedStaff.map((t) => [
      t.role,
      String(t.count),
      fmt(t.salary),
      String(t.start),
    ]),
  ]
  const teamSource = m.choice.staff?.length
    ? 'План найма пользователя.'
    : m.proposed_staff?.length
      ? 'План найма предложен AI. Проверьте сроки и оклады.'
      : 'Учтён только общий ФОТ. Состав команды из текста не включён в расчёт численности.'
  const planText =
    'Запуск продаж в базовом сценарии в месяце ' +
    params.launch +
    '. На оборудование отнесено ' +
    fmt(params.equipment) +
    '% стартовых вложений, остаток — лицензии.'

  const setStaff = (next: typeof staff) => {
    const finance = { ...draft.finance }
    delete finance.payroll
    setDraft({ ...draft, finance, staff: next })
  }
  const monthly = (names: string[], fn: (r: Period) => number[]) => [
    ['Месяц', ...names],
    ...s.months.map((r, i) => [String(i + 1), ...fn(r).map(fmt)]),
  ]
  const fields = (names: string[]) =>
    names.map((k) => {
      const field = m.fields[k],
        fixed = m.mapping.driver === k && m.choice.annual != null
      const area = field ? 'overrides' : 'finance'
      const value = fixed
        ? draft.annual
        : (draft[area]?.[k] ??
          advice[k]?.value ??
          (field
            ? m.cases[1].years[0].inputs[k]
            : k === 'clients'
              ? m.cases[1].years[0].units[3]
              : params[k]))
      if (value == null) return null
      return (
        <label key={k}>
          {field
            ? field.label +
              ' · ' +
              field.unit +
              (field.unit.startsWith('%') ? ' (0–1)' : '')
            : k === 'clients'
              ? 'Цель первого года · ' + m.unit
              : labels[k]}
          <input
            type="number"
            step={['launch', 'lag'].includes(k) ? 1 : 'any'}
            min={k === 'launch' ? 1 : 0}
            max={
              k === 'launch'
                ? 9
                : k === 'lag'
                  ? 12
                  : field?.unit.startsWith('%')
                    ? 1
                    : undefined
            }
            required
            value={Number.isNaN(value) ? '' : value}
            onChange={(e) =>
              setDraft(
                fixed
                  ? { ...draft, annual: e.target.valueAsNumber }
                  : {
                      ...draft,
                      [area]: { ...draft[area], [k]: e.target.valueAsNumber },
                    },
              )
            }
          />
          <small>
            {field && (
              <>
                В сценарии, год 1 ·{' '}
                {fmt(
                  m.cases[index].years[0].inputs[k] *
                    (field.unit.startsWith('%') ? 100 : 1),
                )}{' '}
                {field.unit}.{' '}
              </>
            )}
            {fixed || draft[area]?.[k] != null
              ? 'Ввод пользователя'
              : advice[k]
                ? 'Предварительная оценка'
                : k === 'clients'
                  ? 'Расчёт из охвата рынка'
                  : 'Предварительное допущение'}
          </small>
        </label>
      )
    })
  const investments = [
    ['Показатель', ...plan.cases.map((c) => c.name)],
    ...Object.entries({
      'CAPEX на старте, ₽': (v: Investment) => fmt(v.capex),
      'Взнос на старте, ₽': (v: Investment) => fmt(v.equity),
      'Свободный поток со стартом, ₽': (v: Investment) => fmt(v.fcf),
      'NPV, ₽': (v: Investment) => fmt(v.npv),
      XIRR: (v: Investment) =>
        v.xirr === null ? v.reason : fmt(v.xirr * 100) + ' %',
      PI: (v: Investment) => (v.pi === null ? 'Нет CAPEX' : fmt(v.pi)),
      ROI: (v: Investment) =>
        v.roi === null ? 'Нет CAPEX' : fmt(v.roi * 100) + ' %',
      Окупаемость: (v: Investment) =>
        !v.capex
          ? 'Нет CAPEX'
          : v.pp === null
            ? 'За 5 лет не достигнута'
            : v.pp + ' мес.',
      'Дефицит средств, ₽': (v: Investment) => fmt(v.gap),
      'Множитель затрат': (v: Investment) => fmt(v.factor),
    }).map(([label, render]) => [
      label,
      ...plan.cases.map((c) => render(c.investment)),
    ]),
  ]
  const policy = [
    'На старте FCF равен минус CAPEX. Взнос влияет только на остаток. Дисконтирование по фактическим дням / 365. PI — приведённые потоки месяцев 1–60 / CAPEX. ROI — суммарный FCF включая старт / CAPEX. Окупаемость — устойчивый выход в плюс без дисконта.',
    'Множитель применяется к CAPEX, общим расходам и затратам внедрения. Амортизация за 60 месяцев. Налог на положительную месячную прибыль без зачёта убытков. Кредит и стоимость после пятого года исключены. Дебиторская задолженность за пределами горизонта не поступает в прогноз.',
  ]
  const budget = [
    ['Статья', 'Базовое значение', 'Источник'],
    ...m.forecast.assumptions.map(([label, value, source]) => [
      label,
      fmt(value),
      source,
    ]),
  ]
  const annual = (c: Scenario) => [
    header,
    ...Object.entries(m.forecast.labels).map(([k, label]) => [
      label,
      ...c.years.map((r) => fmt(r.cash[k])),
    ]),
  ]
  const cash = (c: Scenario) => [
    ['Месяц', 'Получено, ₽', 'Выплаты, ₽', 'FCF, ₽', 'Остаток, ₽'],
    ...c.months.map((r, i) => [
      String(i + 1),
      ...['receipts', 'payments', 'fcf', 'balance'].map((k) => fmt(r.cash[k])),
    ]),
  ]
  const compare = [
    ['За 5 лет', 'Выручка, ₽', 'Затраты, ₽', 'Валовая прибыль, ₽'],
    ...plan.cases.map((c) => [
      c.name,
      fmt(sum(c, 'revenue')),
      fmt(sum(c, 'cost')),
      fmt(sum(c, 'profit')),
    ]),
  ]
  const assumptions = (i: number) =>
    Object.entries(m.fields)
      .filter(([, f]) => f.row >= 20)
      .sort((a, b) => a[1].row - b[1].row)
      .map(([k, f]) => [
        f.label +
          ' · ' +
          f.unit +
          (k in m.choice.overrides ||
          (m.method === 2 && m.mapping.annual && m.mapping.driver === k)
            ? ' · пользователь'
            : advice[k]
              ? ' · гипотеза AI'
              : ' · пример'),
        ...m.cases[i].years.map((y) =>
          fmt(y.inputs[k] * (f.unit.startsWith('%') ? 100 : 1)),
        ),
      ])
  const baseCase = plan.cases[1]
  const decision = plan.cases.map(
    (c) =>
      c.name +
      ' · NPV ' +
      fmt(c.investment.npv ?? 0) +
      ' ₽. ' +
      (c.investment.pp
        ? 'Устойчивая окупаемость с месяца ' + c.investment.pp
        : 'Нет устойчивой окупаемости за пять лет') +
      '. Нужно дополнительно ' +
      fmt(c.investment.gap) +
      ' ₽.',
  )
  const differences = plan.cases
    .filter((c) => c !== baseCase)
    .map(
      (c) =>
        c.name +
        ' относительно базы за пять лет. Выручка ' +
        fmt(sum(c, 'revenue') - sum(baseCase, 'revenue')) +
        ' ₽, прямые затраты ' +
        fmt(sum(c, 'cost') - sum(baseCase, 'cost')) +
        ' ₽, свободный поток со стартом ' +
        fmt(c.investment.fcf - baseCase.investment.fcf) +
        ' ₽.',
    )
  const demandNote = m.demand_path
    ? 'Цель первого года общая. При ускорении спрос со второго по четвёртый год учитывает половину следующего годового шага, в пятом действует предел прогноза. Стресс использует более ранние ориентиры.'
    : 'Сохранённый расчёт по прежней траектории спроса. Опережающий сдвиг мог повторить последний год и занизить объём. Сверьте прогноз перед принятием решения.'
  const conclusion = [
    ...decision,
    ...differences,
    demandNote,
    m.risk,
    'До инвестирования подтвердите спрос, тариф и доступную мощность. Сверьте ФОТ и сроки поступлений с договорами. Положительный NPV зависит от этих условий.',
  ]
  const seen = new Set<string>()
  const analysis = story
    .map((x, i) => {
      const lines = x.lines.filter((line) => {
        if (!line || seen.has(line)) return false
        seen.add(line)
        return true
      })
      if (i === 2 && !lines.length)
        lines.push(
          'В расчёте выбран вариант «' +
            plan.label +
            '». Дополнительных выводов по монетизации нет.',
        )
      if (i === 1 && !lines.length)
        lines.push('Независимые рыночные данные требуют проверки.')
      return { ...x, lines }
    })
    .filter((x) => x.lines.length)
  async function download(kind: 'PDF' | 'DOCX') {
    setWorking(true)
    setError(false)
    try {
      const book: Book = {
        title: 'Инвестиционный отчёт',
        name: m.project_name + ' · версия ' + m.number,
        date: new Date().toLocaleDateString('ru-RU'),
        notice,
        bars: [],
        sections: [
          {
            title: m.name,
            lines: [
              plan.label,
              m.description?.replaceAll('**', '').slice(0, 1000) ?? '',
              'Предварительные оценки. ' +
                (m.insights
                  ? m.insights.partial
                    ? 'Анализ выполнен частично. См. замечания.'
                    : 'См. замечания анализа.'
                  : 'Анализ AI отсутствует.'),
              ...basis,
            ],
            urls: sources,
            table: compare,
          },
          ...analysis.slice(0, 3).map((x) => ({ ...x, urls: [] })),
          {
            title: 'Коммерческие и финансовые гипотезы',
            lines: hypotheses.length
              ? hypotheses
              : ['Применимых оценок AI нет. Проверьте исходные допущения.'],
            urls: [],
          },
          {
            title: 'Команда и инвестиции',
            lines: [teamSource, planText],
            urls: [],
            ...(savedStaff.length ? { table: staffing } : {}),
          },
          {
            title: 'Три сценария',
            lines: decision,
            urls: [],
            table: investments,
          },
          {
            title: 'Денежные потоки и потребность в капитале',
            lines: [...differences, demandNote],
            urls: [],
            table: [
              header,
              ...plan.cases.map((c) => [
                c.name + ' · FCF, ₽',
                ...c.years.map((y) => fmt(y.cash.fcf)),
              ]),
            ],
          },
          ...analysis.slice(3).map((x) => ({ ...x, urls: [] })),
          {
            title: 'Управленческий вывод по расчёту',
            lines: [
              baseCase.investment.npv > 0
                ? 'Базовый прогноз покрывает дисконтированные вложения только при реализации планового спроса.'
                : 'Базовый прогноз не покрывает дисконтированные вложения. До финансирования пересмотрите цену и затраты.',
              conclusion[conclusion.length - 1],
              'Полный помесячный план доступен в Excel.',
            ],
            urls: [],
          },
          {
            title: 'Приложение · бюджет',
            lines: policy,
            urls: [],
            table: budget,
          },
          ...plan.cases.map((c, i) => ({
            title: 'Приложение · ' + c.name,
            lines: c.investment.notes,
            urls: [],
            table: [header, ...breakdown(c.years), ...assumptions(i)],
          })),
        ],
      }
      await (await import('./lib/analysisBook')).downloadBook(book, kind)
    } catch {
      setError(true)
    } finally {
      setWorking(false)
    }
  }
  return (
    <section className="panel brief" aria-label="Экономика продукта">
      <h2>
        {m.name} · версия {m.number}
      </h2>
      {m.forecast.plans.length > 1 ? (
        <label>
          Выберите тариф для сравнения и отчёта
          <select value={mode} onChange={(e) => choose(Number(e.target.value))}>
            {m.forecast.plans.map((p, i) => (
              <option key={i} value={i}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <strong>{plan.label}</strong>
      )}
      <p>{notice}</p>
      {m.insights?.partial && (
        <p role="status">
          Анализ частичный. Подробности и замечания — в разделе
          «ИИ-исследование».
        </p>
      )}
      {workspace && (
        <nav className="sector-tabs" aria-label="Финансовая модель">
          {tabs.map((name, i) => (
            <button
              type="button"
              className={'button ' + (tab === i ? 'primary' : 'secondary')}
              aria-pressed={tab === i}
              key={i}
              onClick={() => workspace.setTab(i)}
            >
              {name}
            </button>
          ))}
        </nav>
      )}
      <label>
        Сценарий
        <select
          aria-label="Сценарий"
          value={index}
          onChange={(e) => select(+e.target.value)}
        >
          {plan.cases.map((c, i) => (
            <option value={i} key={i}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      <p>
        {m.forecast.assumptions.some((x) => x[0] === labels.launch)
          ? s.timing
          : 'План продаж на пять лет'}{' '}
        ·{' '}
        {s.months.length === 60 ? 'Рассчитано 60 месяцев' : 'Неполный прогноз'}
      </p>
      {workspace?.editable && tab !== 6 && (
        <form
          className="sector-form"
          data-unsaved={draft !== m.choice || undefined}
          onSubmit={async (e) => {
            e.preventDefault()
            if (working) return
            setWorking(true)
            setIssue('')
            try {
              await workspace.save(draft)
            } catch {
              setIssue(
                'Изменения не сохранены. Проверьте доли, ёмкость рынка и сроки. При конфликте версий обновите страницу.',
              )
            } finally {
              setWorking(false)
            }
          }}
        >
          <h3>Изменить базовые допущения</h3>
          <p>
            Сохранение обновит все три сценария в новой версии. Сейчас выбран
            сценарий «{s.name}». {s.timing}. CAPEX {fmt(s.investment.capex)} ₽,
            оборудование {fmt(params.equipment)} %. Множитель общих затрат{' '}
            {fmt(s.investment.factor)}.
          </p>
          {tab === 3 && (
            <p>
              Вводите значения первого года. Доли вводятся от 0 до 1. Цель не
              должна превышать доступный рынок и мощности продаж и поставки.
            </p>
          )}
          <div className="sector-fields">
            {fields(
              [
                ['discount', 'tax'],
                ['launch', 'capex', 'equipment'],
                staff.length ? ['charges'] : ['charges', 'payroll'],
                [
                  'clients',
                  'implementation',
                  'marketing',
                  'admin',
                  'infra',
                  ...Object.keys(m.fields),
                ],
                ['equity', 'lag'],
                ['tax', 'lag'],
              ][tab],
            )}
          </div>
          {tab === 2 && (
            <>
              <p>
                {draft.staff?.length
                  ? 'План найма · введён пользователем'
                  : teamSource}
              </p>
              {staff.map((a, i) => (
                <div className="sector-fields" key={i}>
                  {(['role', 'count', 'salary', 'start'] as const).map(
                    (field, j) => (
                      <label key={field}>
                        {['Роль', 'Численность', 'Оклад, ₽', 'Месяц найма'][j]}
                        <input
                          required
                          type={j ? 'number' : 'text'}
                          step={j === 2 ? 'any' : 1}
                          min={j === 2 ? 0 : 1}
                          max={j === 3 ? 60 : undefined}
                          value={Number.isNaN(a[field]) ? '' : a[field]}
                          onChange={(e) =>
                            setStaff(
                              staff.map((b, n) =>
                                i === n
                                  ? {
                                      ...b,
                                      [field]: j
                                        ? e.target.valueAsNumber
                                        : e.target.value,
                                    }
                                  : b,
                              ),
                            )
                          }
                        />
                      </label>
                    ),
                  )}
                  {staff.length > 1 && (
                    <button
                      type="button"
                      className="button secondary"
                      onClick={() => setStaff(staff.filter((_, k) => k !== i))}
                    >
                      Убрать роль
                    </button>
                  )}
                </div>
              ))}
              <button
                type="button"
                className="button secondary"
                onClick={() =>
                  setStaff([
                    ...staff,
                    { role: '', count: 1, start: 1, salary: 0 },
                  ])
                }
              >
                Добавить роль
              </button>
            </>
          )}
          <button
            type="submit"
            className="button primary"
            disabled={working || draft === m.choice}
          >
            Сохранить и пересчитать
          </button>
          {draft !== m.choice && (
            <span> До сохранения показана прежняя версия.</span>
          )}
          {issue && <p role="alert">{issue}</p>}
        </form>
      )}
      {tab === 0 && (
        <>
          <div className="sector-stats">
            {[
              ['Выручка за 5 лет', fmt(sum(s, 'revenue')) + ' ₽'],
              ['NPV', fmt(s.investment.npv) + ' ₽'],
              [
                'Окупаемость',
                s.investment.pp ? s.investment.pp + ' мес.' : 'Нет за 5 лет',
              ],
              ['Потребность', fmt(s.investment.need) + ' ₽'],
            ].map(([label, value]) => (
              <div key={label}>
                <small>{label}</small>
                <strong>{value}</strong>
              </div>
            ))}
          </div>
          <Grid rows={compare} />
          <h3>Экономика проекта</h3>
          <p>{demandNote}</p>
          {differences.map((t) => (
            <p key={t}>{t}</p>
          ))}
          {m.insights && (
            <>
              <button
                type="button"
                className="button secondary"
                onClick={() => workspace?.setTab(6)}
              >
                Открыть анализ и рекомендации
              </button>
              {analysis.slice(0, 3).map((block) => (
                <p key={block.title}>
                  <strong>{block.title}</strong> ·{' '}
                  {block.lines[0].slice(0, 210)}
                </p>
              ))}
            </>
          )}
          <h3>Инвестиции и потребность в деньгах</h3>
          <Grid rows={investments} />
          <Chart
            rows={s.months}
            series={[
              ['Выручка', (r) => r.revenue],
              ['Расходы', (r) => r.cost + r.cash.opex],
              ['FCF', (r) => r.cash.fcf],
            ]}
          />
          <p>{basis[1]}</p>
          <ul>
            {s.investment.notes.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <Grid rows={table(s.years, unit, 'Год')} />
          <details>
            <summary>Бюджет и правила расчёта</summary>
            <Grid rows={budget} />
            {policy.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </details>
          <details>
            <summary>Драйверы и источники</summary>
            {basis.map((l) => (
              <p key={l}>{l}</p>
            ))}
            <Grid rows={[header, ...assumptions(index)]} />
          </details>
        </>
      )}
      {tab === 1 && (
        <>
          <h3>План запуска · гипотеза</h3>
          <p>{planText}</p>
          <p>
            Разработка и закупка с 01.01.2027. Начало продаж по плану —{' '}
            {String(params.launch + (index === 0 ? 3 : 0)).padStart(2, '0')}
            .2027. До запуска команда готовит продукт, далее — внедрение и
            сопровождение.
          </p>
          <Grid
            rows={[
              ['Инвестиции на старте', '₽'],
              [
                'Оборудование',
                fmt((s.investment.capex * params.equipment) / 100),
              ],
              [
                'Лицензии',
                fmt(s.investment.capex * (1 - params.equipment / 100)),
              ],
              ['Всего', fmt(s.investment.capex)],
            ]}
          />
          <Chart
            rows={s.months}
            series={[
              ['Амортизация', (r) => r.cash.depreciation],
              ['Затраты', (r) => r.cost + r.cash.opex],
            ]}
          />
          <Grid
            rows={monthly(
              ['Амортизация, ₽', 'Расходы без амортизации, ₽'],
              (r) => [r.cash.depreciation, r.cash.opex + r.cost],
            )}
          />
        </>
      )}
      {tab === 2 && (
        <>
          <h3>Команда · затраты с первого месяца найма</h3>
          <p>{teamSource}</p>
          {savedStaff.length > 0 && <Grid rows={staffing} />}
          <Chart
            rows={s.months}
            series={[
              ['ФОТ', (r) => r.cash.payroll],
              ['Начисления', (r) => r.cash.charges],
            ]}
          />
          <Grid
            rows={monthly(['ФОТ, ₽', 'Начисления, ₽', 'Всего, ₽'], (r) => [
              r.cash.payroll,
              r.cash.charges,
              r.cash.charges + r.cash.payroll,
            ])}
          />
        </>
      )}
      {tab === 3 && (
        <>
          <p>{basis[2]}</p>
          <Chart
            rows={s.months}
            series={[
              ['Выручка', (r) => r.revenue],
              ['Прямые', (r) => r.cost],
              ['OPEX', (r) => r.cash.opex],
            ]}
          />
          <Grid rows={[header, ...breakdown(s.years), ...assumptions(index)]} />
          <Grid
            rows={monthly(
              [m.unit, 'Выручка', 'Прямые', 'Валовая прибыль', 'OPEX', 'EBIT'],
              (r) => [
                r.units,
                r.revenue,
                r.cost,
                r.profit,
                r.cash.opex,
                r.cash.ebit,
              ],
            )}
          />
        </>
      )}
      {tab === 4 && (
        <>
          <p>
            Собственный взнос {fmt(s.investment.equity)} ₽. Потребность{' '}
            {fmt(s.investment.need)} ₽. Дефицит {fmt(s.investment.gap)} ₽.
            Кредит не предполагается.
          </p>
          <Chart
            rows={s.months}
            series={[
              ['Остаток', (r) => r.cash.balance],
              ['Поступления', (r) => r.cash.receipts],
            ]}
          />
          <Grid rows={cash(s)} />
        </>
      )}
      {tab === 5 && (
        <>
          <Chart
            rows={s.months}
            series={[
              ['Прибыль после налога', (r) => r.cash.ebit - r.cash.tax],
              ['FCF', (r) => r.cash.fcf],
            ]}
          />
          <Grid rows={annual(s)} />
          <h3>ОФР · ₽</h3>
          <Grid
            rows={monthly(
              [
                'Выручка',
                'Себестоимость',
                'Валовая прибыль',
                'OPEX',
                'Амортизация',
                'EBIT',
                'Налог',
                'Прибыль',
              ],
              (r) => [
                r.revenue,
                r.cost,
                r.profit,
                r.cash.opex,
                r.cash.depreciation,
                r.cash.ebit,
                r.cash.tax,
                r.cash.ebit - r.cash.tax,
              ],
            )}
          />
          <h3>ОДДС · ₽</h3>
          <p>
            На старте взнос {fmt(s.investment.equity)} ₽ и инвестиции{' '}
            {fmt(s.investment.capex)} ₽.
          </p>
          <Grid rows={cash(s)} />
        </>
      )}
      {tab === 6 && (
        <>
          <h3>Описание продукта</h3>
          <details>
            <summary>
              {m.description?.replaceAll('**', '').slice(0, 220)}…
            </summary>
            <p style={{ whiteSpace: 'pre-line' }}>
              {m.description?.replaceAll('**', '')}
            </p>
          </details>
          <p>
            {!m.insights
              ? 'Сохранённого анализа этой версии нет.'
              : m.insights.partial
                ? 'Анализ выполнен частично.'
                : 'По результатам анализа'}
          </p>
          <p>
            {hypotheses.length
              ? `Модель рассчитана с учётом гипотез AI (${hypotheses.length}). Их нужно подтвердить.`
              : 'Модель рассчитана без персональных оценок AI. Проверьте отраслевые допущения и введённые значения.'}
          </p>
          {analysis.map((s) => (
            <article key={s.title + s.lines[0]}>
              <h3>{s.title}</h3>
              {s.lines.map((l, i) =>
                l.length > 380 || i > 1 ? (
                  <details key={i}>
                    <summary>
                      {l.slice(0, 125)}
                      {l.length > 125 ? '…' : ''}
                    </summary>
                    <p>{l}</p>
                  </details>
                ) : (
                  <p key={i}>{l}</p>
                ),
              )}
            </article>
          ))}
          <h3>Инвестиционное заключение по расчёту</h3>
          {conclusion.map((t) => (
            <p key={t}>{t}</p>
          ))}
          <h3>Финансовые предложения · гипотезы AI</h3>
          {hypotheses.length ? (
            hypotheses.map((t) => <p key={t}>{t}</p>)
          ) : (
            <p>
              Применимых оценок AI нет. Используются исходные допущения и ваши
              уточнения.
            </p>
          )}
          <h3>Источники · требуют проверки</h3>
          {sources.length ? (
            sources.map((u) => (
              <p key={u}>
                <a href={u} target="_blank" rel="noreferrer">
                  {u}
                </a>
              </p>
            ))
          ) : (
            <p>Рыночных источников нет.</p>
          )}
          <h3>Предварительный вывод по расчёту</h3>
          <Grid rows={investments} />
          {s.investment.notes.map((n) => (
            <p key={n}>{n}</p>
          ))}
        </>
      )}
      <div className="portal-actions">
        <a
          className="button secondary"
          href={'/api/v1' + base + '/versions/' + version + '/sector.xlsx'}
          download
        >
          Прогноз XLSX
        </a>
        {(['PDF', 'DOCX'] as const).map((f) => (
          <button
            key={f}
            disabled={working}
            className="button secondary"
            onClick={() => void download(f)}
          >
            Прогноз {f}
          </button>
        ))}
      </div>
      {error && <p role="alert">Не удалось сформировать отчёт.</p>}
    </section>
  )
}

const labels: Record<string, string> = {
  launch: 'Первый месяц продаж, мес.',
  equipment: 'Доля оборудования, %',
  payroll: 'ФОТ, ₽/мес.',
  charges: 'Начисления, %',
  marketing: 'Маркетинг, ₽/мес.',
  admin: 'Управление, ₽/мес.',
  infra: 'Доп. инфраструктура, ₽/мес.',
  implementation: 'Затраты на внедрение, ₽/клиент',
  capex: 'CAPEX на старте, ₽',
  equity: 'Взнос на старте, ₽',
  tax: 'Условный налог на прибыль, %',
  discount: 'Дисконт за год, %',
  lag: 'Срок оплаты, мес.',
}
