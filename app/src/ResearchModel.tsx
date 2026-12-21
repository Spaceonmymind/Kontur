import { uuidV4 } from './lib/uuid'
import { Expansion, ScopeSummary, SectionResults, type Plan, type Section } from './AnalysisScope'
import { StageQuestions, type StageForm } from './StageQuestions'
import { analysisSection } from './lib/analysisSections'
import { Basis, type Assumptions } from './AssumptionDetails'
import { words } from './lib/analysisLabels'
import { FinancialWorkspace, LinkedPayments, type Workspace } from './FinancialWorkspace'
import { AnalysisCards, Content } from './AnalysisResultModal'
import { ResearchDialogue } from './ResearchDialogue'
import type { Book } from './lib/analysisBook'
import { SavedSeriesChart } from './components/IftpCharts'
import { running } from './lib/modelRunning'
import { useState, useEffect } from 'react'
import { LoaderCircle } from 'lucide-react'
import { api } from './lib/portalApi'
import { keys, metric, caption, type Metrics } from './lib/metrics'
import { navItems } from './lib/iftpNavigation'
import './ResearchModel.css'

function cashDate(workspace: Workspace|undefined, month: number|null) {
  if (!month) return 'нет'
  const stamp=workspace?.months[month-1]?.period
  return stamp ? stamp+' (месяц '+month+')' : 'месяц '+month
}

const roles: Record<string, string> = {
  sources: 'Исходные материалы',
  scenarios: 'Три финансовых расчёта',
}
;[
  'Бизнес и аудитория',
  '',
  'Аналоги и конкуренты',
  'План запуска',
  'Капитальные затраты',
  'Команда и ФОТ',
  'Операционные расходы',
  'Монетизация',
  'Налоги',
  'Финансирование',
  'Источники',
  'Единицы и сроки',
  'Проверка согласованности',
  'Экономический смысл',
  'Итог проверки',
  'Инвестиционные показатели',
  'Риски',
  'Сравнение сценариев',
  'Чувствительность',
  'Рекомендации',
].forEach((v, i) => (roles['A-' + String(i + 3).padStart(2, '0')] = v))
const titles: Record<string, string> = {
  it_tariff: 'Льготный тариф взносов ИТ при наличии права (1 — да, 0 — нет)',
  injury_rate: 'Взносы на травматизм',
  previous_income: 'Доход предыдущего года, ₽',
  investor_discount: 'Ставка инвестора',
  capitalize: 'Проценты на неоплаченные проценты (1 — да, 0 — нет)',
  pay_every: 'Период уплаты процентов, мес.',
  residual: 'Стоимость выхода инвесторов в конце срока, ₽',
  draw: 'Получение займа',
  repayment: 'Погашение долга',
  distribution: 'Выплаты собственникам',
  investment: 'Вложения инвесторов',
  salaries: 'Оклад на руки',

  subscription: 'Подписка',
  documents: 'Обработка документов',
  license: 'Корпоративные лицензии',
  integrations: 'Интеграции',
  requests: 'Дополнительные запросы',
  dataset: 'Наборы данных',
  tasks: 'Задачи',
  deployment: 'Внедрение',
  engineer: 'Инженер',
  analyst: 'Аналитик',
  server: 'Сервер',
  first: 'Старт проекта',
  launch: 'Месяц запуска',
  stages: 'Этапы',
  assets: 'Оборудование',
  positions: 'Должности',
  people: 'Сотрудников с месяца',
  quantity: 'Количество',
  rub_per_unit: 'Цена единицы, ₽',
  life_months: 'Срок службы, мес.',
  net_rub_month: 'Оклад на руки, ₽/мес.',
  months: 'Длительность, мес.',
  offers: 'Источники',
  price: 'Цена, ₽',
  price_basis: 'НДС в тарифе',
  direct: 'Прямые затраты на единицу, ₽',
  shares: 'Выплаты от цены',
  start: 'Первый месяц',
  included: 'Включено в пакет',
  interval: 'Интервал, мес.',
  recognition: 'Отсрочка признания, мес.',
  cash_lag: 'Сдвиг оплаты, мес.',
  volumes: 'Объём с месяца',
  base: 'Базовый',
  optimistic: 'Оптимистичный',
  pessimistic: 'Пессимистичный',
  jurisdiction: 'Налоговая юрисдикция модели',
  regime: 'Налоговый режим',
  interest: 'Годовая ставка займа',
  discount: 'Годовая ставка дисконтирования',
  equity_rub: 'Собственные средства, ₽',
  equity_month: 'Месяц взноса',
  infrastructure_month: 'Инфраструктура, ₽/мес.',
  utilities_month: 'Коммунальные услуги, ₽/мес.',
  telecom_month: 'Связь, ₽/мес.',
  licenses_year: 'Лицензии, ₽/год',
  insurance_year: 'Страхование, ₽/год',
  support_month: 'Сопровождение, ₽/мес.',
  administration_month: 'Управление, ₽/мес.',
  other_quarter: 'Прочие расходы, ₽/квартал',
  other_year: 'Прочие расходы, ₽/год',
  marketing_month: 'Маркетинг, ₽/мес.',
}
const labels: Record<string, string> = {
  CREATED: 'Ждёт предыдущих этапов',
  AWAITING_APPROVAL: 'Ожидает запуска',
  QUEUED: 'В очереди',
  RUNNING: 'В работе',
  WAITING_FOR_INPUT: 'Нужно уточнение',
  SUCCEEDED: 'Готово',
  PARTIAL: 'Есть ограничения',
  RETRY_REQUIRED: 'Ответ не получен',
  FAILED: 'Ошибка',
  DEPENDENCY_BLOCKED: 'Ждёт результата',
  BLOCKED: 'Недостаточно данных',
  CANCELLED: 'Отменено',
  SKIPPED: 'Пропущено',
}
type Step = {
  name: string
  state: string
  reason: string
  queue_limit?: number | null
  queue_s?: number | null
  duration_s: number | null
  started?: string | null
  finished?: string | null
  cut_basis?: boolean
  reused: boolean
}
type Month = {
  month: number
  cash: number
  profit: number
  revenue: number
  direct: number
  payroll: number
  capex: number
  receipts: number
}
type Model = {
  consistency?: string[]
  payback?: Record<string,{first:number|null;stable:number|null;lost:number|null;end:number}>
  actuals?: Record<string, number | null>
  diagnostics?: {
    issues: string[]
    sensitivity?: {
      label: string
      npv?: number
      delta?: number
      reason?: string
    }[]
  }
  workspace?: Workspace
  scenario: string
  name: string
  commercial?: Record<string,{unit:string;series:Record<string,number>;last:number;end:number;total?:number;new?:number;expired?:number;renewed?:number;lost?:number;monthly_churn?:number;contraction_lost?:number;period:number;recognition:number;lag:number}>
  balances?:{first_gap:number|null;peak_gap:number|null;end_balance:number;vat_rates:number[]}
  coverage_plan?: { month: number; amount: number }[]
  funding_need?: number
  metrics: Metrics
  months: Month[]
}
type Field = { path: string; label: string; value: string | number }
export type Research = {
  plan?:Plan; sections?:Section[]; section_error?:string
  assumptions?: Assumptions
  chat_mode: 'live' | 'mock' | 'unavailable'
  method?: string
  capital_correction?: Record<string,number>
  provider_path?: boolean
  paid?: boolean
  lab: boolean
  available: boolean
  latest: boolean
  id?: string
  version: string
  market: string
  progress?: {
    state: string
    layers: string[][]
    fragments?: Record<
      string,
      { note: string; lines: string[]; missing: string[] }[]
    >
    steps: Step[]
    total: number
    completed: number
    duration_s: number
    unknown: number
    coverage?: Record<string,string>
    supplements?: Record<string,number>
    new_attempts?: Record<string, Attempt>
    explanations?: Record<string, string>
    missing: string[]
    can_resume_saved: boolean
    retry_roles?: string[]
    questions?: Record<string, StageForm>
    draft_scope?: string
    remaining_calls?: number

    scenarios: { technical: string; unavailable?: Record<string, string> }[]
  }
  can_restore_ru?: boolean
  local_tax_unavailable?: boolean
  commercial_only?: { revenue: number; direct: number; cash: number }[]
  models: Model[]
  assessments?: Record<string, string>
  reading?: Record<string, string>
  opinions: Record<string, string>
  messages: { question: string; answer: string; scenario: string }[]
  pins: string[]
  citations?: { url: string; quote: string; date?:string; relation?:string }[]
  proposals: Record<string, unknown>
}
function fields(data: unknown, path: string, label = ''): Field[] {
  if (!data || typeof data !== 'object') return []
  return Object.entries(data).flatMap(([k, v]) => {
    const title =
      titles[k] ??
      (/^\d+$/.test(k)
        ? String(Number(k) + (path.endsWith('.stages') ? 1 : 0))
        : k)
    const name = [label, title].filter(Boolean).join(' · ')
    if (typeof v === 'object') return fields(v, path + '.' + k, name)
    if (
      k === 'purchase' ||
      (typeof v !== 'number' && !['first', 'regime'].includes(k))
    )
      return []
    return [{ path: path + '.' + k, label: name, value: v }]
  })
}
const extraMetrics: Record<string, string> = {
  NPV: 'NPV проекта',
  XIRR: 'XIRR проекта',
  ROI: 'ROI инвесторов',
  PP: 'Первое достижение окупаемости',
  DPP: 'Первое достижение дисконтированной окупаемости',
  INV_XIRR: 'XIRR инвесторов',
  INV_NPV: 'NPV инвесторов',
  NEED: 'Потребность в финансировании',
  GAP: 'Максимальный дефицит',
}
function scenarioFields(
  data: unknown,
  role: string,
  modern: boolean,
  month: number,
) {
  if (!modern) return fields(data, role)
  const raw = data as Record<string, unknown>
  const defaults =
    role === 'A-11'
      ? { previous_income: 0, it_tariff: 0, injury_rate: 0.002 }
      : role === 'A-12'
        ? { investor_discount: '', residual: 0, pay_every: 1, capitalize: 0 }
        : {}
  const out = fields({ ...defaults, ...raw }, role).filter(
    (f) =>
      !/[.](draw|investment|distribution|repayment|salaries|monthly_churn)[.]/.test(f.path),
  )
  if (role === 'A-10')
    for (const [k, v] of Object.entries(
      (raw.offers ?? {}) as Record<
        string,
        { name: string; price_basis?: string; kind: string; interval: number; recognition: number; monthly_churn?: Record<string,number> }
      >,
    )) {
      if (v.kind === 'SUBSCRIPTION' && v.interval === 1 && v.recognition === 1)
        for (const [scenario, title] of Object.entries({
          pessimistic: 'Пессимистичный', base: 'Базовый', optimistic: 'Оптимистичный',
        }))
          out.push({
            label: 'Источник · ' + v.name + ' · Месячный отток · ' + title,
            path: 'A-10.offers.' + k + '.monthly_churn.' + scenario,
            value: v.monthly_churn?.[scenario] ?? '',
          })
      out.push({
        label: v.name + ' · НДС в тарифе',
        path: 'A-10.offers.' + k + '.price_basis',
        value: v.price_basis ?? 'gross',
      })
    }
  if (role === 'A-12') {
    if (!out.some((x) => x.path === 'A-12.investor_discount'))
      out.push({
        label: titles.investor_discount + ' (не задана)',
        value: '',
        path: 'A-12.investor_discount',
      })
    for (const k of ['investment', 'draw', 'repayment', 'distribution']) {
      const schedule = raw[k] as Record<string, number> | undefined
      out.push({
        label: titles[k] + ' · месяц ' + month + ' · ₽',
        value: schedule?.[month] ?? 0,
        path: role + '.' + k + '.' + month,
      })
    }
  }
  if (role === 'A-08')
    for (const [id, p] of Object.entries(
      raw.positions as Record<
        string,
        {
          title?: string
          net_rub_month: number
          salaries?: Record<string, number>
        }
      >,
    )) {
      out.push({
        label: (p.title || id) + ' · на руки только за месяц ' + month + ' · ₽',
        value: p.salaries?.[month] ?? p.net_rub_month,
        path: 'A-08.positions.' + id + '.salaries.' + month,
      })
    }
  return out
}
function show(m: Metrics, k: string) {
  const item = m[k]
  if (item?.error === 'NOT_APPLICABLE') return 'Не применимо'
  if (['DPP', 'PP'].includes(k) && item?.error === 'NO_SOLUTION')
    return 'Не достигнута за 60 мес.'
  if (['INV_XIRR', 'XIRR'].includes(k) && item?.error)
    return item.error === 'MULTIPLE_ROOTS'
      ? 'Несколько решений'
      : item.error === 'NO_SOLUTION'
        ? 'Нет решения'
        : item.error === 'UNCONFIRMED_METHODOLOGY'
          ? 'Однозначность не подтверждена'
          : 'Ошибка определения ставки'
  return metric(
    k === 'DPP'
      ? 'PP'
      : k === 'INV_XIRR'
        ? 'XIRR'
        : ['INV_NPV', 'GAP', 'NEED'].includes(k)
          ? 'NPV'
          : k,
    item?.value,
  )
}
type Attempt = { history?: {match:string;status?:string;cost?:string}; call_id: string; uncertain: boolean; timeout: boolean }

function NewAttempt({ attempt, disabled, submit }: {
  attempt: Attempt
  disabled: boolean
  submit: (follow: boolean) => void
}) {
  const [follow, setFollow]=useState(false)
  const [accepted, confirm] = useState(false)
  return (
    <div className="portal-actions">
      {attempt.history && <p>Сверка с провайдером · {attempt.history.match!=='exact'
        ? 'точного совпадения нет, резерв сохранён'
        : (attempt.history.status==='completed'?'генерация завершена':attempt.history.status==='failed'?'ошибка генерации':'ожидается результат')
          +(attempt.history.cost!=null?' · '+attempt.history.cost+' ₽':'')}</p>}
      <p role="alert">
        {attempt.uncertain
          ? 'Предыдущий запрос мог быть оплачен. Новый запрос оплачивается отдельно. Возможны два списания.'
          : 'Провайдер отклонил предыдущий запрос. Новая попытка может быть платной.'}
        {' '}Будет отправлен один запрос по этому этапу. Уже полученные результаты сохранятся. Готовые заключения не пересматриваются автоматически.
      </p>
      <label>
        <input type="checkbox" checked={accepted} disabled={disabled}
          onChange={event => confirm(event.currentTarget.checked)} />
        {' '}Согласен на один новый платный запрос
      </label>
      <button type="button" className="button primary" disabled={disabled || !accepted}
        onClick={() => { confirm(false); submit(follow) }}>
        Отправить новый запрос
      </button>
      <label><input type="checkbox" checked={follow} disabled={disabled}
        onChange={e=>setFollow(e.target.checked)} /> После восстановления разрешаю платные зависимые этапы в пределах бюджета анализа</label>
    </div>
  )
}

export function ResearchModel({
  data: d,
  url,
  section,
  refresh,
  archived,
  open,
}: {
  data: Research
  url: string
  section: string
  archived: boolean
  refresh: (version?: string) => Promise<void>
  open: (key: 'finance' | 'research' | 'assistant' | 'parameters') => void
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [tab, setTab] = useState('overview'),
    [index, select] = useState(1)
  const [reviewEdit, setReviewEdit]=useState(false)
  const [changes, change] = useState<Record<string, string | number>>({})
  const [month, setMonth] = useState(1)
  const modern = d.method === 'IFTP-2.2-research'
  const p = d.progress,
    m = d.models?.[index],
    active = running(d)
  const [annual, setAnnual] = useState(true)
  const dirty = Object.keys(changes).length > 0
  useEffect(() => {
    if (!dirty) return
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault()
      e.returnValue = true
    }
    function leave(e: Event) {
      if (!(e.target instanceof Element)) return
      if (
        !e.target.closest('.research-model') &&
        e.target.closest(e.type === 'change' ? 'select' : 'button,a')
      ) {
        if (!window.confirm('Выйти без сохранения изменений модели?')) {
          e.preventDefault()
          if (e.target instanceof HTMLSelectElement)
            e.target.value = url.split('/').pop() || ''
          e.stopPropagation()
        } else change({})
      }
    }
    window.addEventListener('beforeunload', warn)
    document.addEventListener('click', leave, true)
    document.addEventListener('change', leave, true)
    return () => {
      window.removeEventListener('beforeunload', warn)
      document.removeEventListener('click', leave, true)
      document.removeEventListener('change', leave, true)
    }
  }, [dirty, url])
  const needsReply = Object.values(p?.questions ?? {}).some(q=>!q.expert)
  const layers = (p?.layers ?? []).map(list=>list.filter(k=>k!=='sources')).filter(list=>list.length)
  const retryStep = p?.can_resume_saved && !needsReply && !active && !(m && d.provider_path && d.method==='IFTP-2.0-research')
    ? layers.flat().find(k=>p.retry_roles?.includes(k) || (!p.retry_roles && p.steps.some(s=>s.name===k && s.state!=='SUCCEEDED')))
    : undefined
  const atVersion = d.version === url.split('/').pop()
  const chat = atVersion && d.chat_mode !== 'unavailable'
  const download = async (kind: 'PDF' | 'DOCX' | 'XLSX') => {
    if (busy || !atVersion) return
    setBusy(true)
    setError('')
    try {
      const path =
        url + '/document/' + d.id + '/' + index + '/' + kind.toLowerCase()
      if (kind === 'XLSX') {
        const response = await fetch('/api/v1' + path, {
          cache: 'no-store',
          credentials: 'same-origin',
        })
        if (
          !response.ok ||
          !response.headers.get('Content-Type')?.includes('spreadsheetml')
        )
          throw new Error()
        const link = document.createElement('a')
        link.href = URL.createObjectURL(await response.blob())
        link.download = m?'KONTUR-IFTP2-' + m.name + '.xlsx':'KONTUR-sections.xlsx'
        link.click()
        setTimeout(() => URL.revokeObjectURL(link.href), 30000)
      } else {
        const { downloadBook } = await import('./lib/analysisBook')
        await downloadBook(await api<Book>(path), kind)
      }
    } catch {
      setError(
        m ? 'Не удалось выгрузить расчёт. Проверьте доступность всех трёх расчётов.' : 'Не удалось выгрузить выбранные разделы. Проверьте версию анализа.',
      )
    } finally {
      setBusy(false)
    }
  }
  const setCase = (i: number) => {
    select(i)
  }
  async function action(op: string, body: object) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const r = await api<{ version?: string }>(
        url + '/' + op,
        'POST',
        body,
        uuidV4(),
      )
      await refresh(r.version)
      change({})

      if (op === 'edit' || section === 'overview') open('research')
    } catch {
      setError(
        op === 'prepare'
          ? 'Запуск не подтверждён. Обновите страницу и проверьте текущий расчёт, незавершённые обращения и новые уточнения.'
          : 'Не удалось сохранить. Проверьте согласованность сроков, объёмов и единиц. Обновите страницу перед повтором.',
      )
    } finally {
      setBusy(false)
    }
  }
  const groups: Record<string, string[]> = {
    plan: ['A-06', 'A-07'],
    team: ['A-08'],
    commercial: ['A-10', 'A-09'],
    funding: ['A-11', 'A-12'],
  }
  const offers =
    (
      d.proposals?.['A-10'] as {
        offers?: Record<
          string,
          {
            name: string
            price_basis?: string
            price: number
            direct: number
            shares?: Record<string, number>
            unit: string
            volumes: Record<string, Record<string, number>>
          }
        >
      }
    )?.offers ?? {}
  const units: Record<string, string> = {
    client: 'клиент',
    document: 'документ',
    license: 'лицензия',
    project: 'проект',
    request: 'запрос',
    task: 'задача',
    dataset: 'набор',
  }
  const edit = section === 'parameters'
  const chosen = edit
    ? Object.values(groups).flat()
    : m?.workspace
      ? []
      : groups[tab] || []
  const disabled = busy || active || archived || !d.latest || !d.lab
  const subset=!!d.plan && d.plan.roles.length<19
  const partial=!!d.plan && !d.plan.nodes.includes('scenarios')
  const finished=p?.completed ?? 0
  const gaps=Object.entries(p?.coverage ?? {})
  const questions=Object.values(p?.questions ?? {})
  const reviews=questions.filter(q=>q.expert).length
  const complete=p?.state==='SUCCEEDED' && p.completed===p.total
  const startButton = (
    <div>
      {d.plan && <ScopeSummary plan={d.plan}/>}
      {d.paid && <p className="rm-note">Запуск разрешает оплату по расходу токенов{!subset?' и до двух корректирующих запросов':''}.</p>}
      <button
        className="button primary"
        disabled={!d.available || disabled}
        onClick={() => {
          void action('prepare', {
            accepted: true,
            correction_calls: d.provider_path && !subset ? 2 : 0,
            approve_provider: !!d.provider_path,
          })
        }}
      >
        {busy ? 'Запускаем анализ…' : 'Запустить AI-анализ'}
      </button>
    </div>
  )
  if (section === 'overview')
    return (
      <>
        {startButton}
        {error && <span role="alert">{error}</span>}
      </>
    )
  return (
    <div className="research-model">
      <div className="product-page-header">
        <div>
          <h1>
            {section === 'research'
              ? 'AI-анализ'
              : section === 'assistant'
                ? 'AI-помощник'
                : edit
                  ? 'Параметры модели'
                  : 'Финансовая модель'}
          </h1>
          {
            <p>
              {d.chat_mode === 'mock' && 'Контролируемая проверка · '}
              {d.market} · 60 месяцев
            </p>
          }
        </div>
      </div>
      {!d.lab && (
        <p className="rm-note">
          Финансовые входы доступны только для просмотра.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {!p && (
        <section className="panel">
          <h2>Подготовка модели</h2>
          <p>
            {d.available
              ? d.plan ? null : d.provider_path
                ? 'По описанию продукта изучим рынок, оценим спрос и расходы, рассчитаем три сценария и проверим результат.'
                : 'Используем описание и контрольные предположения. Сначала проверим источники выручки, затем рассчитаем три сценария.'
              : 'Для этого проекта нет согласованного набора ответов. Шаблонные расчёты не применены.'}
          </p>
          {startButton}
        </section>
      )}
      {p && section === 'research' && (
        <>
          <div className="rm-title" role="status">
            {active && <LoaderCircle className="rm-spin" />}
            <strong>
              {active
                ? 'Идёт анализ · ' + Math.round(p.duration_s) + ' с'
                : needsReply
                  ? 'Требуются уточнения'
                  : p.state === 'SUCCEEDED' && p.completed === p.total && (m || (partial && !d.section_error)) && !Object.keys(p.coverage??{}).length
                    ? 'Анализ завершён'
                    : m && retryStep && p.steps.some(s => s.state === 'AWAITING_APPROVAL')
                      ? 'Модель рассчитана · проверка ожидает запуска'
                      : m ? 'Модель рассчитана · проверка частичная' : partial && p.completed ? 'Частичный результат' : 'Анализ приостановлен'}
            </strong>
          </div>
          {d.plan && <div>
            <strong>Готово {finished} из {p.total} · AI-этапов {p.steps.filter(s=>d.plan!.roles.includes(s.name)).length}</strong>
            {d.plan.nodes.includes('sources') && <small> · Подготовка материалов {p.steps.find(s=>s.name==='sources')?.state==='SUCCEEDED'?'завершена':'в плане'}</small>}
            {subset && m && !d.plan.included.review && <p>Экспертная проверка не выбрана. Выводы предварительные.</p>}
          </div>}
          <progress
            className="ar-progress"
            aria-label="Успешные этапы"
            max={p.total}
            value={finished}
          />
          <div className="rm-note" aria-live="polite">
            {active ? 'Выполнение продолжается' : complete ? 'Все этапы выполнены' : 'Выполнение остановлено'}
            {' · '}Требуют ответа — {questions.length-reviews}
            {' · '}Уточнения экспертов — {reviews}
            {' · '}Неполные заключения — {gaps.length}
            {!!gaps.length && <details>
              <summary>Почему проверка частичная</summary>
              <ul>{gaps.map(([key,reason])=><li key={key}>{roles[key]} — {reason}</li>)}</ul>
            </details>}
          </div>
          {active && (
            <div aria-live="polite">
              {layers
                .flat()
                .filter((name) =>
                  p.steps.some((x) => x.name === name && x.state === 'RUNNING'),
                )
                .map((name) => roles[name])
                .join(' · ') || (p.steps.some(x=>x.state==='QUEUED' && x.queue_limit)
                  ? 'В очереди · '+Math.floor(Math.max(0,...p.steps.filter(x=>x.state==='QUEUED' && x.queue_limit).map(x=>x.queue_s??0)))+' с из '+p.steps.find(x=>x.queue_limit)?.queue_limit+' с'
                  : 'Подготовка следующего этапа')}
            </div>
          )}
          {!!p.unknown && (
            <p role="alert">
              Не получен ответ на запросы ({p.unknown}). Автоматического повтора не будет.
              {Object.entries(p.new_attempts ?? {}).filter(([, a]) => a.uncertain).map(([key]) =>
                <span key={key}> Для нового запроса откройте «{roles[key]}» → «Подробнее».</span>
              )}
            </p>
          )}
          {!active && retryStep && p.steps.some(s => s.state === 'AWAITING_APPROVAL') && (
            <p>Чтобы продолжить, откройте «{roles[retryStep]}» и нажмите «Возобновить с этого этапа».</p>
          )}
          {!active && !m && d.can_restore_ru && (
            <section className="panel" role="status">
              <p>Юрисдикция модели — Россия. Можно рассчитать три сценария по сохранённым данным без новых обращений к AI.</p>
              <button type="button" className="button primary" disabled={disabled}
                onClick={() => void action('prepare', { accepted: true, resume: d.id, approve_provider: false })}>
                Восстановить расчёты
              </button>
            </section>
          )}
          {subset && complete && d.plan && d.id && !disabled && atVersion && !d.section_error &&
            <Expansion key={d.id} plan={d.plan} parent={d.id} url={url} busy={busy} paid={!!d.paid} roles={roles} submit={v=>void action('extend',v)}/>}
          {!!d.plan?.stale?.length && <p role="status">Изменились входы для заключений «{d.plan.stale.map(k=>roles[k]).join('», «')}». При расширении потребуется их обновить.</p>}
          {partial && complete && <div className="portal-actions">
            <button className="button secondary" onClick={()=>open('finance')}>Открыть доступные разделы</button>
          </div>}
          {!active && !partial && !m && !d.can_restore_ru && d.provider_path && !needsReply &&
            !Object.keys(p.new_attempts ?? {}).length && !p.steps.some(s => s.state === 'AWAITING_APPROVAL') && (
            <section className="panel" role="status">
              <h2>
                {d.local_tax_unavailable
                  ? 'Сохранён коммерческий план'
                  : 'Расчёты не сформированы'}
              </h2>
              {d.local_tax_unavailable && (
                <>
                  <p>
                    В этой версии расчёты с российскими налогами не выполнены.
                  </p>
                  {d.commercial_only?.length === 3 && (
                    <div className="rm-scroll">
                      <table>
                        <caption>
                          Коммерческий план за 60 месяцев до выделения налогов
                        </caption>
                        <thead>
                          <tr>
                            <th>Сценарий</th>
                            <th>Реализация</th>
                            <th>Прямые расходы</th>
                            <th>Поступления</th>
                          </tr>
                        </thead>
                        <tbody>
                          {d.commercial_only.map((v, i) => (
                            <tr key={i}>
                              <th>
                                {
                                  [
                                    'Пессимистичный',
                                    'Базовый',
                                    'Оптимистичный',
                                  ][i]
                                }
                              </th>
                              <td>{metric('FCF', v.revenue)}</td>
                              <td>{metric('FCF', v.direct)}</td>
                              <td>{metric('FCF', v.cash)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
              {
                <p>
                  {p.steps.some((s) => s.reason === 'RECOVERED_RECEIPT')
                    ? 'Данные восстановлены из сохранённого ответа. Продолжите анализ, чтобы использовать их без повторной оплаты этого этапа.'
                    : p.missing.length
                      ? 'Проверьте сроки, единицы и совместимость источников дохода. Неприменимые условия не заменяются автоматически.'
                      : 'Причина остановки указана в карточке этапа.'}
                </p>
              }
            </section>
          )}
          {(d.method === 'IFTP-2.1-research' ||
            modern ||
            d.method === 'IFTP-2.1.1-research') &&
            m && (
              <p>
                Потребность в финансировании по ИФТП для сценария «{m.name}» —{' '}
                {metric('FCF', m.funding_need)}.{' '}
                {modern
                  ? 'По минимальному накопленному FCF за весь горизонт.'
                  : 'До первого положительного потока.'}
              </p>
            )}
          {m &&
            p.scenarios.length === 3 &&
            p.scenarios.every((s) => s.technical === 'COMPLETED') && (
              <section className="panel" role="status">
                <strong>Три сценария рассчитаны</strong>
                {p.scenarios.some((s) => s.unavailable?.XIRR) && (
                  <p>
                    Нет подтверждённой ставки XIRR в сценариях —{' '}
                    {p.scenarios.filter((s) => s.unavailable?.XIRR).length} из
                    3. При сменах знака потока возможны разные корни.
                  </p>
                )}
                {p.scenarios.some(
                  (s) => s.unavailable?.PP === 'NO_SOLUTION',
                ) && (
                  <p>
                    За 60 месяцев не достигнута окупаемость. Число таких
                    сценариев —{' '}
                    {
                      p.scenarios.filter(
                        (s) => s.unavailable?.PP === 'NO_SOLUTION',
                      ).length
                    }
                    .
                  </p>
                )}
                {p.steps.some(
                  (s) =>
                    s.reason === 'CONTEXT_LIMIT' && /^A-1[3-6]$/.test(s.name),
                ) && (
                  <p>
                    Размер сообщения превысил лимит до отправки на независимую
                    проверку. Ответы финансовых агентов сохранены.
                  </p>
                )}
              </section>
            )}
          {m &&
            d.provider_path &&
            d.method === 'IFTP-2.0-research' &&
            !active &&
            !p.unknown &&
            d.latest && (
              <section className="panel">
                <h2>Переход на ИФТП 2.1</h2>
                <p>
                  Пересчёт использует сохранённые предложения и закрепления. Без
                  закреплённой даты горизонт начнётся в месяце после создания
                  проекта. Лицензии и подписки считаются по активным клиентам с
                  продлением, квота включена в стоимость пакета. Внедрения
                  учитываются как дополнительные затраты.
                </p>
                <button
                  disabled={disabled}
                  className="button primary"
                  onClick={() =>
                    void action('prepare', {
                      accepted: true,
                      upgrade_method: true,
                      resume: d.id,
                    })
                  }
                >
                  Пересчитать в ИФТП 2.1 без оплаты AI
                </button>
              </section>
            )}
          {m && (
            <button className="button primary" onClick={() => open('finance')}>
              Открыть финансовую модель
            </button>
          )}
          {p.steps.some((s) => s.reason === 'BUDGET_EXHAUSTED') && (
            <p role="alert">
              Лимит расходов исчерпан. Доступные результаты сохранены.
            </p>
          )}
          {layers.map((list) => (
            <section key={list.join(':')}>
              <h2>{analysisSection(list)}</h2>
              <AnalysisCards
                key={d.id}
                data={d}
                names={list as string[]}
                renderQuestion={(name) =>
                  p.questions?.[name] && d.id ? (
                    <StageQuestions
                      key={d.id + name}
                      form={{calls:p.remaining_calls,...p.questions[name]}}
                      run={d.id}
                      role={name}
                      scope={p.draft_scope ?? ''}
                      paid={!!d.paid}
                      url={url}
                      refresh={refresh}
                      disabled={disabled}
                    />
                  ) : p.supplements?.[name] && d.id && !active ? (
                    <button className="button secondary" disabled={disabled} onClick={()=>{
                      if(window.confirm('Дополнить проверку и обновить зависимые выводы? Платных запросов до '+p.supplements?.[name]+'.'))
                        void action('prepare',{accepted:true,resume:d.id,approve_provider:true,finish_review:name})
                    }}>Дополнить проверку</button>
                  ) : p.new_attempts?.[name] && d.id && !active ? (
                    <NewAttempt key={p.new_attempts[name].call_id} attempt={p.new_attempts[name]}
                      disabled={disabled}
                      submit={follow => void action('prepare', {
                        accepted: true, resume: d.id, approve_provider: true,
                        new_attempt: {
                          role: name, call_id: p.new_attempts?.[name].call_id,
                          acknowledge_possible_charge: true, follow_up: follow,
                        },
                      })} />
                  ) : name===retryStep ? (
                    <div className="portal-actions">
                      {d.paid && <small>Будут запущены только незавершённые этапы. Платных этапов до {p.remaining_calls}.</small>}
                      <button type="button" className="button primary" disabled={disabled}
                        onClick={()=>void action('prepare',{accepted:true,resume:d.id,approve_provider:!!d.provider_path})}>
                        Возобновить с этого этапа
                      </button>
                    </div>
                  ) : null
                }
                roles={roles}
                labels={labels}
                titles={titles}
                show={show}
              />
            </section>
          ))}
        </>
      )}
      {d.section_error && <p role="alert">{d.section_error}</p>}
      {partial && d.sections && !active && section==='assistant' && chat &&
        <ResearchDialogue key={url} url={url} scenario="" mock={d.chat_mode==='mock'} archived={archived}/>}
      {partial && d.sections && !active && section==='finance' && <>
        <div className="portal-actions">
          {d.sections.length>0 && complete && <button className="button primary" onClick={()=>open('parameters')}>Параметры разделов</button>}
          {atVersion && (['XLSX','PDF','DOCX'] as const).map(kind=><button type="button" className="button secondary" disabled={busy} key={kind} onClick={()=>void download(kind)}>{kind}</button>)}
        </div>
        <SectionResults sections={d.sections}/>
        {d.plan && <p className="rm-note">Не выбраны и не рассчитаны · {Object.entries(d.plan.labels).filter(([k])=>!d.plan!.included[k]).map(([,label])=>label).join(' · ')}</p>}
      </>}
      {p && !m && section !== 'research' && section!=='assistant' && (
        <button className="button secondary" onClick={() => open('research')}>
          Перейти к этапам анализа
        </button>
      )}
      {m && section === 'assistant' && (
        <>
          {!chat &&
            d.messages.map((msg, i) => (
              <div className="panel" key={i}>
                <small>{msg.scenario}</small>
                <h3>{msg.question}</h3>
                <p>{msg.answer}</p>
              </div>
            ))}
          {!chat && (
            <p>
              Провайдер недоступен. Доступна только справка по сохранённым
              данным без обращения к языковой модели.
            </p>
          )}
          <form
            className={chat ? 'rq-scope' : 'panel'}
            onSubmit={async (e) => {
              e.preventDefault()
              if (chat) return
              const f = e.currentTarget
              await action('question', {
                run: d.id,
                index,
                question: new FormData(f).get('question'),
              })
              f.reset()
            }}
          >
            <label>
              Сценарий
              <select value={index} onChange={(e) => setCase(+e.target.value)}>
                {d.models.map((x, i) => (
                  <option value={i} key={i}>
                    {x.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {!chat && (
                <>
                  Вопрос по расчёту
                  <textarea
                    required
                    name="question"
                    maxLength={800}
                    placeholder="Чем отличаются сценарии?"
                  />
                </>
              )}
            </label>
            {!chat && (
              <button
                className="button primary"
                disabled={busy || archived || !d.lab}
              >
                Задать вопрос
              </button>
            )}
          </form>
          {chat && (
            <ResearchDialogue
              key={url + ':' + m.scenario}
              url={url}
              scenario={m.scenario}
              mock={d.chat_mode === 'mock'}
              archived={archived}
            />
          )}
        </>
      )}
      {((m && ['finance', 'parameters', 'results'].includes(section)) || (partial && edit && d.sections && complete)) && (
        <>
          {!edit && m && (
            <>
              <div className="fw-control">
                <div>
                  <select
                    aria-label="Сценарий"
                    value={index}
                    onChange={(e) => setCase(Number(e.target.value))}
                  >
                    {d.models.map((x, i) => (
                      <option value={i} key={x.scenario}>
                        {x.name}
                      </option>
                    ))}
                  </select>
                  {m.workspace && (
                    <select
                      aria-label="Периодичность"
                      value={annual ? 'year' : 'month'}
                      onChange={(e) => setAnnual(e.target.value === 'year')}
                    >
                      <option value="year">По годам</option>
                      <option value="month">По месяцам</option>
                    </select>
                  )}
                  <button
                    className="button primary"
                    onClick={() => open('parameters')}
                  >
                    {disabled
                      ? 'Просмотреть параметры'
                      : 'Редактировать параметры'}
                  </button>
                </div>
                {atVersion ? (
                  <div>
                    {' '}
                    {(['XLSX', 'PDF', 'DOCX'] as const).map((kind) => (
                      <button
                        type="button"
                        className="button secondary"
                        disabled={busy}
                        key={kind}
                        onClick={() => void download(kind)}
                      >
                        {kind}
                      </button>
                    ))}
                  </div>
                ) : (
                  <small>Дождитесь загрузки текущего расчёта.</small>
                )}
                <p role="status">
                  Прогноз на 60 месяцев ·{' '}
                  {p?.scenarios[index]?.technical === 'COMPLETED'
                    ? 'Расчёт выполнен'
                    : 'Проверьте состояние расчёта'}{' '}
                  ·{' '}
                  {m.metrics.NPV?.value != null && m.metrics.NPV.value < 0
                    ? 'NPV отрицательный. Пересмотрите спрос и затраты.'
                    : 'NPV сам по себе не подтверждает привлекательность проекта.'}
                </p>
              </div>
              <nav className="product-tabs">
                {navItems.map((t) => (
                  <button
                    key={t.id}
                    aria-current={tab === t.id ? 'page' : undefined}
                    onClick={() =>
                      t.id === 'research' ? open('research') : setTab(t.id)
                    }
                  >
                    {t.label}
                  </button>
                ))}
              </nav>
              {m.workspace && (
                <FinancialWorkspace
                  key={m.scenario}
                  w={m.workspace}
                  d={d}
                  index={index}
                  tab={tab}
                  annual={annual}
                />
              )}
              {!m.workspace && tab === 'commercial' && (
                <>
                  <h2>Источники выручки</h2>
                  <div className="rm-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>Источник</th>
                          <th>Единица</th>
                          <th>Цена</th>
                          <th>Прямые затраты / ед.</th>
                          <th>С месяца → объём</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(offers).map(([k, o]) => (
                          <tr key={k}>
                            <th>{titles[k] ?? o.name}</th>
                            <td>{units[o.unit] ?? o.unit}</td>
                            <td>
                              {metric('FCF', o.price)}{' '}
                              {modern &&
                                (o.price_basis === 'net' ? 'без НДС' : 'с НДС')}
                              {d.pins.includes('A-10.offers.' + k + '.price')
                                ? ' · закреплено'
                                : ''}
                            </td>
                            <td><LinkedPayments offer={o} unitCost={metric('FCF', o.direct)} /></td>
                            <td>
                              {Object.entries(o.volumes)
                                .map(
                                  ([month, values]) =>
                                    month +
                                    ' → ' +
                                    values[
                                      ['pessimistic', 'base', 'optimistic'][
                                        index
                                      ]
                                    ].toLocaleString('ru-RU'),
                                )
                                .join(' · ')}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <small>
                    Показаны исходные объёмы до учёта включённых в пакет единиц.
                    Ниже можно изменить предпосылки сразу для трёх сценариев.
                  </small>
                </>
              )}
              {tab === 'overview' && (
                <>
                  {d.capital_correction && Object.keys(d.capital_correction).length>0 && (
                    <section role="status">
                      <p>В описании указаны собственные средства, а расчёт учитывает их как внешние инвестиции.
                        {' '}Сумма {metric('FCF',d.capital_correction['A-12.equity_rub'])}, месяц {d.capital_correction['A-12.equity_month']}.</p>
                      {d.latest && !archived && <button disabled={disabled} onClick={()=>void action('edit',{run:d.id,changes:d.capital_correction,accepted:true})}>
                        Создать версию с собственными средствами и пересчитать без AI
                      </button>}
                    </section>
                  )}
                  <h2>Инвестиционные показатели</h2>
                  {!!m.consistency?.length && <details open><summary>Сверка допущений</summary>
                    <ul>{m.consistency.map(x=><li key={x}>{x}</li>)}</ul></details>}
                  <div className="product-cards">
                    {(modern
                      ? [...keys, 'DPP', 'INV_NPV', 'INV_XIRR', 'GAP']
                      : keys
                    )
                      .filter((k) => !m.workspace || k !== 'FCF')
                      .map((k) => (
                        <div key={k} className="product-card">
                          <span>
                            {modern
                              ? (extraMetrics[k] ?? caption(k))
                              : caption(k)}
                          </span>
                          <strong>{show(m.metrics, k)}</strong>
                          {m.payback?.[k] && <small>
                            Устойчивая до конца горизонта — {m.payback[k].stable == null ? 'не достигнута' : m.payback[k].stable+' мес.'}
                            {m.payback[k].lost != null && ' · Возврат в минус через '+m.payback[k].lost+' мес. от начала'}
                            {' · Итог '+(k==='DPP'?'дисконтированного ':'')+'FCF '+m.payback[k].end.toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽'}
                          </small>}
                          {modern &&
                            k === 'ROI' &&
                            m.metrics.ROI?.value === -1 &&
                            m.actuals?.distribution === 0 &&
                            m.actuals?.residual === 0 && (
                              <small>
                                По заданным потокам, без выплат и оценки
                                стоимости выхода
                              </small>
                            )}
                        </div>
                      ))}
                  </div>
                  {m.commercial && <details className="fw-method">
                    <summary>Объёмы, продления и сроки оплаты</summary>
                    <p>Объём действует с указанного месяца до следующего изменения. Продление истекающих лицензий в первую очередь — допущение модели.</p>
                    {Object.entries(m.commercial).map(([id,f])=><div key={id}>
                      <strong>{offers[id]?.name || f.unit}</strong>
                      <p>{Object.entries(f.series).map(([i,v])=>'М'+i+' · '+v.toLocaleString('ru-RU')).join(' → ')}. Последний активный месяц — {f.last||'нет'}.</p>
                      <p>{f.total!=null?'За период — '+f.total.toLocaleString('ru-RU'):'Новых единиц — '+f.new+', истекло — '+f.expired+', продлено — '+f.renewed+', выбыло — '+f.lost+', в конце периода — '+f.end}.</p>
                      {f.monthly_churn != null && <p>Месячный отток — {f.monthly_churn.toLocaleString('ru-RU',{style:'percent',maximumFractionDigits:4})}. Новые подключения включают замещение ушедших клиентов.{!!f.contraction_lost && ' Выбытий сверх ставки при сокращении базы — '+f.contraction_lost+'.'}</p>}
                      <p>Интервал начисления — {f.period} мес. Признание — {f.recognition || 1} мес. {f.lag<0?'Предоплата за '+Math.abs(f.lag)+' мес.':f.lag?'Отсрочка — '+f.lag+' мес.':'Оплата в том же месяце.'}</p>
                    </div>)}
                    {m.balances && <p>Первый дефицит — {cashDate(m.workspace,m.balances.first_gap)}. Максимум — {cashDate(m.workspace,m.balances.peak_gap)}. Остаток в конце — {metric('FCF',m.balances.end_balance)}. НДС в модели — {m.balances.vat_rates.map(r=>(r*100).toLocaleString('ru-RU')+'%').join(', ')}.</p>}
                  </details>}
                  {!!m.coverage_plan?.length && (
                    <details className="fw-method">
                      <summary>
                        Вариант покрытия дефицита ·{' '}
                        {metric('FCF', m.metrics.GAP?.value)}
                      </summary>
                      <p>
                        Дополнительные средства к началу указанных месяцев.
                        Оценка по росту непокрытого разрыва. В расчёт
                        поступлений не включена.
                      </p>
                      <table>
                        <thead>
                          <tr>
                            <th>Месяц</th>
                            <th>Сумма</th>
                          </tr>
                        </thead>
                        <tbody>
                          {m.coverage_plan.map((x) => (
                            <tr key={x.month}>
                              <td>{x.month}</td>
                              <td>{metric('FCF', x.amount)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </details>
                  )}
                  {modern && m.metrics.INV_NPV?.error === 'NOT_APPLICABLE' && (
                    <small>
                      NPV инвесторов не рассчитан — нет вложений или не задана
                      ставка инвестора.
                    </small>
                  )}
                  <details className="fw-method">
                    <summary>Методика и ограничения</summary>
                    <p>
                      ИФТП {d.method?.split('-')[1]}. Расчёт предварительный.
                    </p>
                    {modern ? (
                      <>
                        <p>
                          Потоки проекта исключают проценты и финансирование.
                          NPV и XIRR используют даты начала месяцев, первая дата
                          — точка отсчёта, год — 365 дней. PI сравнивает
                          дисконтированные притоки и оттоки чистого потока.
                        </p>
                        <p>
                          Окупаемость — число интервалов до покрытия дефицита.
                          ROI всех инвесторов учитывает взносы, выплаты и
                          заданную стоимость выхода. Без выплат и цены выхода
                          −100% отражает только заданные потоки без оценки
                          остаточной стоимости и не означает установленную
                          потерю капитала. Без отдельной ставки инвесторов их
                          NPV не определяется.
                        </p>
                        <p>
                          Россия · НДС согласно условию каждого тарифа, входные
                          вычеты не предполагаются. Параметры после 2027 года
                          прогнозные. Налоги и взносы, подлежащие уплате после
                          горизонта, остаются в обязательствах.
                        </p>
                      </>
                    ) : (
                      <>
                        <p>
                          NPV — сумма месячных FCF с дисконтированием по годовой
                          ставке, делённой на 12. Первый поток дисконтирован на
                          месяц. XIRR — годовая ставка по календарным датам,
                          отсчёт с первой даты.
                        </p>
                        <p>
                          ROI ИФТП — отношение поступлений за вычетом
                          финансирования к финансированию, делённое на 12. PI —
                          чистая прибыль к поступлениям финансирования. Это
                          определения исходной модели.
                        </p>
                        <p>
                          Окупаемость — первый месяц, когда накопленный FCF выше
                          1 ₽. FCF — текущие и инвестиционные потоки до
                          финансирования, после процентов. Выручка и прибыль
                          показаны по ОФР, наличие гипотез не означает
                          подтверждения рынка.
                        </p>
                      </>
                    )}
                  </details>
                  <h2>Сравнение сценариев</h2>
                  <div className="rm-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>Сценарий</th>
                          <th>NPV</th>
                          <th>FCF</th>
                          <th>Окупаемость</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.models.map((x) => (
                          <tr key={x.name}>
                            <th>{x.name}</th>
                            {['NPV', 'FCF', 'PP'].map((k) => (
                              <td key={k}>{show(x.metrics, k)}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {!m.workspace && (
                    <>
                      {' '}
                      <h2>Выручка и денежный поток по месяцам, ₽</h2>
                      <div style={{ height: 260, minWidth: 0 }}>
                        <SavedSeriesChart
                          data={m.months.map((x) => ({
                            ...x,
                            period: x.month,
                          }))}
                          columns={[
                            ['revenue', 'Выручка'],
                            ['cash', 'Денежный поток'],
                          ]}
                        />
                      </div>
                    </>
                  )}
                  <h2>Заключение</h2>
                  <AnalysisCards
                    key={d.id}
                    data={d}
                    overview
                    names={
                      p?.layers
                        .flat()
                        .filter((name) => /^A-(1[7-9]|2[0-2])$/.test(name)) ??
                      []
                    }
                    roles={roles}
                    labels={labels}
                    titles={titles}
                    show={show}
                  />
                  <button
                    className="button secondary"
                    onClick={() => open('assistant')}
                  >
                    Обсудить с помощником
                  </button>
                </>
              )}
              {!m.workspace && tab === 'statements' && (
                <div className="rm-scroll">
                  <table>
                    <thead>
                      <tr>
                        {[
                          'Месяц',
                          'Выручка',
                          'Прямые затраты',
                          'Прибыль',
                          'Поступления',
                          'ФОТ',
                          'CAPEX',
                          'Денежный поток',
                        ].map((h) => (
                          <th key={h}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {m.months.map((x) => (
                        <tr key={x.month}>
                          <th>{x.month}</th>
                          {[
                            x.revenue,
                            x.direct,
                            x.profit,
                            x.receipts,
                            x.payroll,
                            x.capex,
                            x.cash,
                          ].map((n, i) => (
                            <td key={i}>{metric('FCF', n)}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
          {edit && (
            <div className="portal-actions">
              <button
                className="button secondary"
                onClick={() => {
                  if (!dirty || confirm('Отменить несохранённые изменения?')) {
                    change({})
                    open('finance')
                  }
                }}
              >
                К обзору модели
              </button>
              <small>Пересчёт не запускает платный анализ.</small>
            </div>
          )}
          {chosen.filter(k=>!!d.proposals?.[k]).map((k) => (
            <details
              key={k}
              open={!edit || groups[tab]?.includes(k)}
              className="panel"
            >
              <summary>{roles[k]}</summary>
              <details className="fw-method">
                <summary>Источник и обоснование исходных параметров</summary>
                <Content
                  dict={{ ...titles, ...words, ...roles }}
                  text={String(d.reading?.[k] || (d.proposals[k] as Record<string, unknown>).rationale || 'Не указано')}
                />
                {/* Free-form source text can attribute a predecessor's estimate to the owner. */}
                <small>
                  {Array.from(new Set(Object.entries(d.assumptions?.fields ?? {})
                    .filter(([path]) => path.startsWith(k + '.'))
                    .map(([, info]) => info.origin))).join(' · ') || 'Источник не подтверждён'}
                </small>
              </details>
              {k === 'A-07' && (
                <p>Покупка только в первом месяце. Перенос не выполняется.</p>
              )}
              {k === 'A-06' && (
                <p>
                  {(d.proposals[k] as { stages: { name: string }[] }).stages
                    .map((x, i) => i + 1 + '. ' + x.name)
                    .join(' → ')}
                </p>
              )}
              {modern && ['A-08', 'A-12'].includes(k) && (
                <label>
                  Месяц графика
                  <select
                    value={month}
                    onChange={(e) => setMonth(Number(e.target.value))}
                  >
                    {Array.from({ length: 60 }, (_, i) => (
                      <option key={i} value={i + 1}>
                        {i + 1}
                      </option>
                    ))}
                  </select>
                  <small>
                    Значения выбранного месяца действуют во всех сценариях.
                    Изменения сохраняются вместе.
                  </small>
                </label>
              )}
              <div className="product-cards">
                {scenarioFields(d.proposals[k], k, modern, month).map(
                  ({ path, label, value }) => {
                    if (
                      d.method === 'IFTP-2.1-research' ||
                      modern ||
                      d.method === 'IFTP-2.1.1-research'
                    )
                      label = label.replace(
                        'Отсрочка признания',
                        'Срок услуги (0 — сразу)',
                      )
                    const entry = path.split('.')
                    if (['assets', 'positions', 'offers'].includes(entry[1])) {
                      const items = (
                        d.proposals[k] as Record<
                          string,
                          Record<string, { name?: string; title?: string }>
                        >
                      )[entry[1]]
                      const obj = items[entry[2]]
                      label = label
                        .split(' · ')
                        .map((part, i) =>
                          i === 1
                            ? obj.name ||
                              obj.title ||
                              words[entry[2]] ||
                              'Позиция'
                            : part,
                        )
                        .join(' · ')
                      if (entry.includes('volumes'))
                        label += ' · ' + (offers[entry[2]]?.unit || 'ед.')
                      if (entry.includes('people')) label += ' · чел.'
                    }
                    if (entry[1] === 'stages')
                      label +=
                        ' · ' +
                        (d.proposals[k] as { stages: { name: string }[] })
                          .stages[+entry[2]].name
                    const churn = path.includes('.monthly_churn.')
                    const share = entry[3] === 'shares'
                    if (entry[3] === 'direct' && offers[entry[2]]?.shares)
                      label = label.replace(titles.direct, 'Фиксированная часть на единицу, ₽')
                    const fraction = churn || share
                    const rate = fraction || /interest|discount|injury_rate/.test(path),
                      n = changes[path] ?? value
                    return (
                      <div key={path}>
                        <label>
                          {label}
                          {rate ? ' (%)' : ''}
                          <small>
                            {share ? 'От цены продажи · все сценарии' : churn ? 'Доля истекающих подписок в выбранном сценарии' : path.includes('.volumes.')
                              ? 'Объём выбранного в подписи сценария'
                              : 'Все сценарии'}
                          </small>
                          {path.endsWith('.price_basis') ? (
                            <select
                              disabled={disabled}
                              value={n}
                              onChange={(e) =>
                                change({ ...changes, [path]: e.target.value })
                              }
                            >
                              <option value="gross">Включает НДС</option>
                              <option value="net">Не включает НДС</option>
                            </select>
                          ) : path.endsWith('.regime') ? (
                            <select
                              disabled={disabled}
                              value={n}
                              onChange={(e) =>
                                change({ ...changes, [path]: e.target.value })
                              }
                            >
                              {[
                                'ОСН',
                                'УСН доходы',
                                'УСН доходы минус расходы',
                              ].map((x) => (
                                <option key={x}>{x}</option>
                              ))}
                            </select>
                          ) : (
                            <input
                              disabled={disabled}
                              type={
                                rate || typeof value === 'number'
                                  ? 'number'
                                  : 'date'
                              }
                              required={!(churn && value === '') && !path.endsWith('.investor_discount')}
                              placeholder={churn ? 'Не задан' : undefined}
                              min={
                                fraction ? 0 : typeof value === 'number' &&
                                !path.endsWith('.cash_lag')
                                  ? 0
                                  : undefined
                              }
                              step={
                                fraction ? 0.0001 : typeof value === 'number' && !rate ? 1 : 'any'
                              }
                              max={fraction ? 100 : rate ? 1000 : undefined}
                              value={fraction && n !== '' ? Number((Number(n) * 100).toFixed(4)) : rate && n !== '' ? Number(n) * 100 : n}
                              onChange={(e) => {
                                if (fraction) {
                                  const next = { ...changes }
                                  if (!e.target.value && value === '') delete next[path]
                                  else if (e.target.validity.valid || !e.target.value) next[path] = e.target.value ? Number((Number(e.target.value) / 100).toFixed(6)) : ''
                                  else return
                                  change(next)
                                  return
                                }
                                change({
                                  ...changes,
                                  [path]:
                                    (!rate && typeof value === 'string') ||
                                    !e.target.value
                                      ? e.target.value
                                      : Number(e.target.value) /
                                        (rate ? 100 : 1),
                                })
                              }}
                            />
                          )}
                          {d.pins.includes(path) && <small>Закреплено</small>}
                        </label>
                        <Basis
                          dict={{ ...titles, ...words, ...roles }}
                          info={d.assumptions?.fields[path]}
                          staff={
                            k === 'A-08'
                              ? d.assumptions?.staffing[entry[2]]
                              : undefined
                          }
                        />
                      </div>
                    )
                  },
                )}
              </div>
            </details>
          ))}
          {!!Object.keys(changes).length && (
            <div className="portal-actions">
              {d.provider_path && !subset && <label><input type="checkbox" checked={reviewEdit}
                onChange={e=>setReviewEdit(e.target.checked)} /> После пересчёта обновить проверку и выводы (до 10 платных запросов)</label>}
              <button
                className="button primary"
                disabled={disabled || Object.values(changes).includes('')}
                onClick={(e) => {
                  const bad = e.currentTarget
                    .closest('.research-model')
                    ?.querySelector<HTMLInputElement>('input:invalid')
                  if (bad) {
                    const panel = bad.closest('details')
                    if (panel) panel.open = true
                    bad.reportValidity()
                    return
                  }
                  void action('edit', { run: d.id, changes, accepted: true, review_after_edit: d.provider_path && reviewEdit })
                }}
              >
                Сохранить и пересчитать
              </button>
              <button className="button secondary" onClick={() => change({})}>
                Отменить
              </button>
            </div>
          )}
        </>
      )}
    </div>
  )
}
