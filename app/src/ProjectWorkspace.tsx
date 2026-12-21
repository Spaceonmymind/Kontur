import { uuidV4 } from './lib/uuid'
import {running} from './lib/modelRunning'
import {ResearchModel,type Research} from './ResearchModel'
import {SectorForecast,type Sector} from './SectorForecast'
import {MarketPanel} from './Market'
import { customerText } from './lib/customerText'
import ModelResults from './ModelResults'
import Dialogue from './Dialogue'
import { ProductNotice, StatusPill } from './components/ProductFeedback'
import { bodyOf, sectorOf, describe } from './lib/sector'
import ProjectAnalysis from './ProjectAnalysis'
import { confirmNavigation } from './lib/unsaved'
import ProjectAssistant from './ProjectAssistant'
import { ChartPanel } from './components/TerminalCharts'
import { SavedSeriesChart } from './components/IftpCharts'
import { ArrowRight, ChartNoAxesCombined, Clock3, FileText, LayoutDashboard, Settings2, Sparkles } from 'lucide-react'
import { navItems, parameterCategories } from './lib/iftpNavigation'
import { iftpTitles } from './lib/iftpNavigation'
import type { ScreenKey } from './lib/iftpNavigation'
import FinanceExperiment from './FinanceExperiment'
import ExportPanel from './ExportPanel'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type IssueHandler = (error: unknown) => void
type Job = { id: string; created_at?: string; state: string; live_launch_released?: boolean; name?: string; version?: number; failure?: string | null; error?: string | null }
type Version = { test_fixture?:boolean; id: string; name: string; version_number: number }
type Doc = { id: string; original_name: string; kind: string; scan: string; latest: Job }
type Step = { role?: string; name: string; state: string; error?: string | null; result?: Data; proposal?: Data; review?: Data; agent_results?: Data[] }
type Definition = { name: string; version: number }
type Review = { snapshots: Data[]; conclusions: Data[]; arbitrations: Data[]; decisions: Data[] }
type Metric = { value: number | null; error: string | null; unit: string; period: string; address: string }
type Analysis = {
  overall_status: string; financial_metrics: Record<string, Metric>; project_summary: Data
  sensitivity: Data[]; risks: Data[]; recommendations: Data[]; scenarios: Data[]
  evidence: Data; unresolved_questions: string[]; methodology_limitations: string[]
}
type Data = { [name: string]: unknown }

const pending = (state: string) => ['UPLOADED', 'QUEUED', 'RUNNING', 'WAITING', 'WAITING_FOR_INPUT'].includes(state)
const activeJobs = (items: Job[]) => items.some(item => pending(item.state))
const activeSteps = (items: Step[]) => items.some(item => pending(item.state))
const activeDocs = (items: Doc[]) => items.some(item => pending(item.latest.state))
const activeJob = (item: Job) => pending(item.state)
const labels: Record<string, string> = {
  WAITING: 'Ожидает обработки', RUNNING: 'Выполняется', QUEUED: 'В очереди', PROCESSED: 'Обработан',
  COMPLETE: 'Завершено', SUCCEEDED: 'Завершено', PARTIAL: 'Частичный результат', FAILED: 'Ошибка',
  BLOCKED: 'Заблокировано', WAITING_FOR_APPROVAL: 'Ожидает решения', CREATED: 'Создан',
  UNSUPPORTED_DRAWING: 'Рисунки и графики не извлечены', CACHE_UNAVAILABLE: 'У формулы нет сохранённого значения',
  UNSUPPORTED_CELL: 'Некоторые типы ячеек не извлечены', ENCODING_INFERRED: 'Кодировка определена автоматически',
  CLEAN: 'Проверен антивирусом', REJECTED: 'Отклонён',
  NOT_SCANNED: 'Антивирусная проверка не проводилась', OCR_REQUIRED: 'Требуется распознавание текста',
  UNVERIFIED: 'Не подтверждено', INSUFFICIENT_DATA: 'Недостаточно данных', RESEARCH_ONLY: 'Предварительный результат',
  mock: 'Тестовый режим', synthetic: 'Пример',
  quote: 'Цитата', source: 'Источник', locator: 'Место в источнике', version: 'Версия', value: 'Значение',
  unit: 'Единица', status: 'Статус', original: 'Исходное значение', proposed: 'Предложение',
  uncertainty: 'Неопределённость', applicable_on: 'Дата применимости', rationale: 'Обоснование',
  issues: 'Замечания', conflicts: 'Конфликты', recommendations: 'Рекомендации',
  description: 'Описание', category: 'Категория', basis: 'Основание', sources: 'Источники',
  metrics: 'Показатели', consequences: 'Последствия', mitigation: 'Как снизить риск',
  action: 'Действие', goal: 'Цель', applicability: 'Применимость', confirmations: 'Что подтвердить',
  reason: 'Обоснование', verdict: 'Заключение', observations: 'Наблюдения', proposals: 'Предложения',
  currency: 'Валюта', region: 'Регион', text: 'Текст', url: 'Ссылка', title: 'Название',
  approved: 'Подтверждено', rejected: 'Отклонено', corrected: 'Уточнено',
  CLEAR: 'Замечаний нет', CLARIFY: 'Требует уточнения', CONFLICT: 'Есть противоречия', REJECT: 'Отклонено',
  HIGH: 'Высокая', MEDIUM: 'Средняя', LOW: 'Низкая', REQUIRES_REVIEW: 'Требует проверки',
  MARKET: 'Рынок', OPERATIONS: 'Операции', FINANCIAL: 'Финансы', PERSONNEL: 'Персонал',
  TECHNOLOGY: 'Технологии', REGULATORY: 'Регулирование', METHODOLOGY: 'Методология', INPUT_DATA: 'Исходные данные',
  CALCULATED: 'Расчёт', HYPOTHESIS: 'Гипотеза', REQUIRES_RESEARCH: 'Требуется исследование', USER_DECISION: 'Решение пользователя',
}

const processTitle=(name:string)=>({project_analysis:'Анализ IT-продукта',project_dialogue:'Вопрос по модели',pilot_project_intake:'Разбор описания'} as Record<string,string>)[name]??customerText(name)
const format = new Intl.NumberFormat('ru-RU', { maximumSignificantDigits: 15 })
function Value({ value }: { value: unknown }): ReactNode {
  if (value === null || value === undefined) return 'Нет данных'
  if (typeof value === 'number') return format.format(value)
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет'
  if (typeof value === 'string') {
    if (/^(?:[a-f0-9]{64}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(value)) return 'Сохранённая запись'
    if (/^https?:\/\//i.test(value)) return <a href={value} target="_blank" rel="noreferrer">{value}</a>
    return labels[value] ?? (/^[A-Z][A-Z_]{3,}$/.test(value) && value.includes('_') ? 'Требует проверки' : customerText(value))
  }
  if (Array.isArray(value)) return value.length ? <ul className="portal-data-list">{value.map((item, index) => <li key={index}><Value value={item} /></li>)}</ul> : 'Нет записей'
  if (typeof value === 'object') return <dl className="portal-data">{Object.entries(value).filter(([key]) => !/(^id$|_id$|^sha|digest|^address$|^provenance$)/i.test(key)).map(([key, item]) =>
    <div key={key}>{labels[key] && <dt>{labels[key]}</dt>}<dd><Value value={item} /></dd></div>)}</dl>
  return 'Нет данных'
}

function Detail({ title, data }: { title: string; data: unknown }) {
  return <details className="portal-detail"><summary>{title}</summary><Value value={data} /></details>
}

function useAction(onError: IssueHandler) {
  const locked = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function run(action: () => Promise<void>, conflict?: () => void) {
    if (locked.current) return
    locked.current = true
    setBusy(true); setError('')
    try { await action() } catch (reason) {
      onError(reason)
      if (reason instanceof ApiError && reason.status === 409) conflict?.()
      setError(reason instanceof ApiError ? reason.message : 'Запрос не выполнен.')
    } finally { locked.current = false; setBusy(false) }
  }
  return { busy, error, run }
}

function Feedback({ loading, error, refresh }: { loading?: boolean; error?: Error | string; refresh?: () => void }) {
  return <>
    {loading && <ProductNotice tone="working">Загрузка…</ProductNotice>}
    {error && <ProductNotice tone="error">{typeof error === 'string' ? error : error.message}</ProductNotice>}
    {refresh && <button className="portal-link" onClick={refresh}>Обновить</button>}
  </>
}

type PanelProps = { base: string; onError: IssueHandler; archived: boolean }

function Documents({ base, onError, archived }: PanelProps) {
  const docs = usePortalQuery<Doc[]>(`${base}/documents`, onError, activeDocs)
  const [fileNames, setFileNames] = useState<string[]>([])
  const [uploadNotice, setUploadNotice] = useState('')
  const [selected, setSelected] = useState<string>()
  const [version, setVersion] = useState<number>()
  const doc = docs.data?.find(item => item.id === selected)
  const root = doc ? `${base}/documents/${doc.id}` : null
  const history = usePortalQuery<Job[]>(root ? `${root}/history` : null, onError)
  const currentVersion = version ?? doc?.latest.version
  const ready = doc && (currentVersion !== doc.latest.version || ['PROCESSED', 'PARTIAL'].includes(doc.latest.state))
  const content = usePortalQuery<Data>(root && ready ? `${root}/content?version=${currentVersion}` : null, onError)
  const action = useAction(onError)
  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const body = new FormData(form)
    setUploadNotice('')
    void action.run(async () => {
      const uploaded = await api<Doc[]>(`${base}/documents`, 'POST', body, uuidV4())
      setSelected(uploaded[0]?.id); setVersion(undefined); setFileNames([]); form.reset(); docs.refresh()
      setUploadNotice('Файлы приняты. Обработка выполняется отдельно.')
    })
  }
  return <>
    <h3 className="product-panel-title"><FileText size={18} aria-hidden="true" />Документы</h3>
    {!archived && <form className="portal-form" onSubmit={upload}><label>Файлы<input type="file" name="files" multiple required onChange={event => setFileNames(Array.from(event.target.files ?? [], file => file.name))} /></label>{!!fileNames.length && <p>{fileNames.join(', ')}</p>}
      <button className="button primary" disabled={action.busy}>Загрузить документы</button></form>}
    {action.busy && <p role="status">Передаём файлы и проверяем их безопасность…</p>}
    {uploadNotice && <p role="status">{uploadNotice}</p>}

    <Feedback error={action.error} />
    <Feedback {...docs} />
    {docs.data?.length === 0 && <p>Документов пока нет.</p>}
    {docs.data?.map(item => <button key={item.id} className="portal-project" aria-pressed={selected === item.id} onClick={() => { setSelected(item.id); setVersion(undefined) }}>
      <strong>{item.original_name} <small>{item.kind.toUpperCase()}</small></strong><StatusPill tone={item.latest.state === "PROCESSED" ? "success" : pending(item.latest.state) ? "working" : "neutral"}><Value value={item.latest.state} /></StatusPill>
    </button>)}
    {doc && <div>
      <p role="status"><Value value={doc.scan} /> · <Value value={doc.latest.state} /></p>
      {doc.latest.error && <p role="alert"><Value value={doc.latest.error} /></p>}
      <Feedback {...history} />
      <label>Версия обработки <select value={currentVersion ?? ''} onChange={event => setVersion(Number(event.target.value))}>
        <option value={doc.latest.version}>Последняя ({doc.latest.version})</option>
        {history.data?.filter(item => item.version !== doc.latest.version).map(item =>
          <option value={item.version} key={item.id}>Версия {item.version}</option>)}
      </select></label>
      <Feedback {...content} />
      {content.data && <Detail title="Извлечённые сведения и локаторы" data={content.data} />}
    </div>}
  </>
}

function Research({ base, onError, archived }: PanelProps) {
  const path = `${base}/web-research`
  const jobs = usePortalQuery<Job[]>(path, onError, activeJobs)
  const [selected, setSelected] = useState<string>()
  const job = jobs.data?.find(item => item.id === selected)
  const root = selected ? `${path}/${selected}` : null
  const detail = usePortalQuery<Job>(root, onError, activeJob)
  const terminal = detail.data && !pending(detail.data.state)
  const evidence = usePortalQuery<Data>(root && terminal ? `${root}/context` : null, onError)
  const sources = usePortalQuery<Data[]>(root && terminal ? `${root}/sources` : null, onError)
  const action = useAction(onError)
  function launch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const input = new FormData(form)
    void action.run(async () => {
      const created = await api<Job>(path, 'POST', { query: input.get('query') }, uuidV4())
      setSelected(created.id); jobs.refresh(); form.reset()
    })
  }
  return <>
    <h3>Исследования</h3>
    <p>Запуск зависит от настроек сервера. Полученные свидетельства требуют проверки.</p>
    {!archived && <form className="portal-form" onSubmit={launch}><label>Исследовательский запрос<input name="query" maxLength={200} required /></label><button className="button primary" disabled={action.busy}>Создать задание</button></form>}
    <Feedback error={action.error} />
    <Feedback {...jobs} />
    {jobs.data?.length === 0 && <p>Исследований пока нет.</p>}
    {jobs.data?.map((item, index) => <button key={item.id} className="portal-project" aria-pressed={selected === item.id} onClick={() => setSelected(item.id)}>Запрос {index + 1} <Value value={item.state} /></button>)}
    <Feedback {...detail} />
    {(detail.data ?? job) && <Detail title="Статус и результат задания" data={detail.data ?? job} />}
    <Feedback {...evidence} /><Feedback {...sources} />
    {sources.data && <Detail title="Источники" data={sources.data} />}
    {evidence.data && <Detail title="Цитаты и локаторы" data={evidence.data} />}
  </>
}

function Decisions({ base, items, onError, refresh }: { base: string; items: Step[]; onError: IssueHandler; refresh: () => void }) {
  const action = useAction(onError)
  return <>
    <Feedback error={action.error} />
    {items.map(item => <div key={item.name} className="portal-detail">
      <h4>{processTitle(item.name??"Анализ проекта")}</h4>
      <Detail title="Значения, предложения и основания" data={{ proposal: item.proposal, review: item.review, proposals: item.agent_results }} />
      <form className="portal-form" onSubmit={event => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        const decision = fields.get('decision')
        if (!window.confirm('Сохранить решение пользователя?')) return
        void action.run(async () => {
          await api(`${base}/decisions/${encodeURIComponent(item.name)}`, 'POST', {
            decision, ...(decision === 'corrected' ? { corrected: fields.get('corrected') } : {}),
          })
          refresh()
        }, refresh)
      }}>
        <label>Решение<select name="decision"><option value="approved">Подтвердить</option><option value="rejected">Отклонить</option><option value="corrected">Скорректировать</option>{item.review && <option value="clarification">Запросить уточнение</option>}</select></label>
        <label>Скорректированное значение<input name="corrected" maxLength={200} /></label>
        <button className="button secondary" disabled={action.busy}>Сохранить решение</button>
      </form>
    </div>)}
  </>
}

function Workflows({ base, versions, archived, onError, researchView, diagnostic }: PanelProps & { versions: Version[]; researchView?: boolean; diagnostic?: boolean }) {
  const root = `${base}/workflows`
  const jobs = usePortalQuery<Job[]>(root, onError, activeJobs)
  const definitions = usePortalQuery<Definition[]>(`${root}/definitions`, onError)
  const [selected, setSelected] = useState(() => new URLSearchParams(location.search).get('workflow') ?? '')
  function choose(id: string) {
    setSelected(id)
    const url = new URL(location.href)
    url.searchParams.set('workflow', id)
    history.replaceState(null, '', url)
  }
  const path = selected ? `${root}/${encodeURIComponent(selected)}` : null
  const job = usePortalQuery<Job>(path, onError, activeJob)
  const steps = usePortalQuery<Step[]>(path && job.data ? `${path}/steps` : null, onError, job.data && pending(job.data.state) ? activeSteps : undefined, job.data?.state)
  const audit = usePortalQuery<Data[]>(diagnostic && path && job.data ? `${path}/audit` : null, onError, undefined, job.data?.state)
  const approvals = usePortalQuery<Step[]>(path && job.data?.state === 'WAITING_FOR_APPROVAL' ? `${path}/approvals` : null, onError)
  const [showReview, setShowReview] = useState(false)
  const review = usePortalQuery<Review>(path && job.data && showReview ? `${path}/review` : null, onError)
  const action = useAction(onError)
  const versionId = versions[0]?.id
  const scenarios = usePortalQuery<{ scenarios: { scenario_id: string; name: string }[] }>(
    !researchView && versionId ? `${base}/versions/${versionId}` : null, onError)
  const pendingLaunch = useRef<{ definition: string; version: string; scenario: string; key: string } | null>(null)
  function refresh() { jobs.refresh(); job.refresh(); steps.refresh(); audit.refresh(); approvals.refresh(); review.refresh() }
  function launch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const name = String(data.get('definition'))
    const definition = definitions.data?.find(item => item.name === name)
    const version = String(data.get('version'))
    const scenario = String(data.get('scenario') ?? '')
    if (!definition || !version) return
    void action.run(async () => {
      const previous = pendingLaunch.current
      const request = previous?.definition === name && previous.version === version && previous.scenario === scenario
        ? previous : { definition: name, version, scenario, key: uuidV4() }
      pendingLaunch.current = request
      const created = await api<Job>(root, 'POST', { name, version: definition.version, input_version: version, scenario_id: scenario || null }, request.key)
      choose(created.id); setShowReview(false); jobs.refresh()
      await api(`${root}/${created.id}/start`, 'POST', {})
      pendingLaunch.current = null
      refresh()
    }, refresh)
  }
  return <>
    <h3>История анализа</h3>
    {definitions.data?.length === 0 && <p>Для проекта пока нет сохранённых анализов.</p>}
    <Feedback {...definitions} />
    {!researchView && !archived && !!definitions.data?.length && !!versions.length && <form className="portal-form" onSubmit={launch}>
      <label>Тип анализа<select name="definition">{definitions.data.map(item => <option key={item.name} value={item.name}>{processTitle(item.name??"Анализ проекта")}</option>)}</select></label>
      <input type="hidden" name="version" value={versionId}/>
      <label>Сценарий<select name="scenario" key={versionId}>
        <option value="">Базовый</option>{scenarios.data?.scenarios.map(item =>
          <option key={item.scenario_id} value={item.scenario_id}>{item.name}</option>)}
      </select></label>
      <p>Тестовые результаты отмечены отдельно.</p>
      <button className="button primary" disabled={action.busy}>Запустить процесс</button>
    </form>}
    <Feedback error={action.error} />
    <Feedback {...jobs} />
    {jobs.data?.length === 0 && <p>Процессов пока нет.</p>}
    {jobs.data?.map(item => <button className="portal-project" key={item.id} aria-pressed={selected === item.id} onClick={() => { choose(item.id); setShowReview(false) }}>
      <strong>{processTitle(item.name??"Анализ проекта")}</strong><Value value={item.state} />
    </button>)}
    <Feedback {...job} refresh={refresh} />
    {job.data && <><p role="status"><Value value={job.data.state} /></p>
      {job.data.state === 'CREATED' && !archived && (!researchView || job.data.live_launch_released) && <button className="button secondary" disabled={action.busy} onClick={() => void action.run(async () => { await api(`${path}/start`, 'POST', {}); refresh() }, refresh)}>Начать сохранённый процесс</button>}
      <Feedback {...steps} />
      {steps.data?.map(item => <Detail key={item.name} title={`Шаг процесса · ${labels[item.state] ?? "Состояние недоступно"}`} data={labels[item.state]} />)}
      {diagnostic && audit.data && <details><summary>Диагностика для разработчика</summary><Detail title="История событий" data={audit.data} /><Detail title="Подробности" data={steps.data} /></details>}
      <Feedback {...approvals} />
      {!archived && path && approvals.data && <Decisions base={path} items={approvals.data} onError={onError} refresh={refresh} />}
      <button className="portal-link" onClick={() => setShowReview(value => !value)}>{showReview ? 'Скрыть независимую проверку' : 'Открыть независимую проверку'}</button>
      {showReview && <><Feedback {...review} />{review.data && <>
        <Detail title="Исходные предложения и источники" data={review.data.snapshots} />
        <Detail title="Независимые заключения" data={review.data.conclusions} />
        <Detail title="Итог, замечания и конфликты" data={review.data.arbitrations} />
        <Detail title="История решений" data={review.data.decisions} />
      </>}</>}
    </>}
  </>
}

const activeCalculations = (page: { items: Job[] }) => page.items.some(item => item.state === "WAITING" || item.state === "RUNNING")

function formatMetric(key: string, value: number) {
  const format: Intl.NumberFormatOptions = ['ROI', 'XIRR'].includes(key)
    ? { style: 'percent', maximumFractionDigits: 2 }
    : ['NPV', 'FCF'].includes(key) ? { style: 'currency', currency: 'RUB', maximumFractionDigits: 2 }
      : { maximumFractionDigits: 2 }
  return value.toLocaleString('ru-RU', format) + (key === 'PP' ? ' мес.' : '')
}

function Finance({ finish,calculated,version, scenario,choose, base, versions, archived, onError, screen, editing, controls, category, refreshVersions }: PanelProps & {
  finish:()=>void;calculated:()=>void;version?:string;scenario:string;choose:(v:string,s:string)=>void;versions: Version[]; refreshVersions: () => Promise<void>; screen: ScreenKey | null; category: (typeof parameterCategories)[number]; editing: boolean; controls: HTMLDivElement | null
}) {
  const jobs = usePortalQuery<{ items: (Job & {scenario_id: string | null; version_id: string})[]; next_cursor: string | null }>(`${base}/calculations`, onError, activeCalculations)
  const [selected, setSelected] = useState('')
  const ready = jobs.data?.items.filter(job => ['PARTIAL', 'SUCCEEDED'].includes(job.state) &&
    job.version_id === version && (job.scenario_id ?? '') === scenario) ?? []
  const current = ready.find(job => job.id === selected) ?? ready[0]
  const resultPath = current ? `${base}/calculations/${current.id}` : null
  const result = usePortalQuery<Data & { metrics: Record<string, { value: number | null; error: string | null }> }>(
    resultPath ? resultPath + '/result' : null, onError)
  const series = usePortalQuery<{ items: Record<string, number | string | null>[] }>(
    resultPath && (screen === 'overview' || screen === 'statements') ? resultPath + '/series?limit=60' : null, onError)
  const columns: [string, string][] = [['profit', 'Чистая прибыль'], ['cash', 'Денежный поток без финансирования']]
  return <>
    {!editing&&screen==='overview'&&!!current&&<div className="portal-actions"><button className="button primary" onClick={finish}>Перейти к результату →</button><small>Показатели выбранного сценария · ₽</small></div>}
    {!editing && screen === 'overview' && result.data && <div className="kpi-grid">
      {Object.entries(result.data.metrics).map(([key, metric]) => <div key={key} className="kpi-card">
        <span>{({NPV: 'Чистая приведённая стоимость', XIRR: 'Доходность XIRR', PP: 'Окупаемость', ROI: 'Рентабельность', PI: 'Индекс прибыльности', FCF: 'Свободный денежный поток'} as Record<string, string>)[key] ?? key}</span>
        <strong>{metric.error || metric.value == null ? 'Нет данных' : formatMetric(key, metric.value)}</strong>
      </div>)}
    </div>}
    {!editing && (screen === 'overview' || screen === 'statements') && series.data?.items.length ? <ChartPanel
      title="Чистая прибыль и денежный поток" subtitle="По месяцам · ₽"
      columns={['Месяц', ...columns.map(([, label]) => label)]}
      rows={series.data.items.map(row => [row.period ?? '—', ...columns.map(([key]) => row[key] ?? '—')])}>
      <SavedSeriesChart data={series.data.items} columns={columns} />
    </ChartPanel> : null}
    <FinanceExperiment finish={finish} calculated={calculated} base={base} versions={versions} archived={archived} onError={onError} jobs={jobs.data?.items ?? []}
      refresh={jobs.refresh} refreshVersions={refreshVersions} resultId={editing ? selected : current?.id ?? ''} select={setSelected} screen={screen} editing={editing} controls={controls} category={category}
      version={version} scenario={scenario} onScopeChange={(version, scenario) => { choose(version,scenario); setSelected('') }} />
    {!editing && <>
      <Feedback loading={jobs.loading} error={jobs.error} />
      {jobs.data && !ready.length && <p className="product-empty">Финансовая модель ещё не рассчитана. {jobs.data.items.find(j=>j.version_id===version&&j.state==='SUCCEEDED')&&<button className="portal-link" onClick={()=>choose(version!,jobs.data!.items.find(j=>j.version_id===version&&j.state==='SUCCEEDED')?.scenario_id??'')}>Открыть рассчитанный сценарий</button>}</p>}
      {!!ready.length && <details><summary>Предыдущие расчёты</summary><label className="product-select">Сохранённый расчёт
        <select value={current?.id ?? ''} onChange={event => setSelected(event.target.value)}>
          {ready.map((job, index) => <option key={job.id} value={job.id}>
            {job.created_at ? new Date(job.created_at).toLocaleString('ru-RU') : `Расчёт ${ready.length - index}`}
            {''}
          </option>)}
        </select>
      </label></details>}
      <Feedback loading={result.loading} error={result.error} />
    </>}
  </>
}

function Investment({ base, onError }: PanelProps) {
  const root = `${base}/workflows`
  const [offset, setOffset] = useState(0)
  const history = usePortalQuery<{ workflow_ids: string[]; next_offset: number | null }>(`${root}/investment-history?offset=${offset}`, onError)
  const [selected, setSelected] = useState('')
  const report = usePortalQuery<Analysis[]>(selected ? `${root}/${selected}/investment` : null, onError)
  return <>
    <h3>Инвестиционная аналитика</h3>
    <p>Здесь доступны предварительные отчёты.</p>
    <Feedback {...history} />
    {history.data?.workflow_ids.length === 0 && <p>Анализов пока нет.</p>}
    {history.data?.workflow_ids.map((id, index) => <button className="portal-project" aria-pressed={selected === id} key={id} onClick={() => setSelected(id)}>Отчёт {offset + index + 1}</button>)}
    <div className="portal-actions">
      {offset > 0 && <button className="portal-link" onClick={() => setOffset(Math.max(0, offset - 20))}>Назад</button>}
      {history.data?.next_offset != null && <button className="portal-link" onClick={() => setOffset(history.data?.next_offset ?? 0)}>Далее</button>}
    </div>
    <Feedback {...report} />
    {report.data?.map((analysis, index) => <div key={index}>
      <p role="status"><Value value={analysis.overall_status} /></p>
      <div className="portal-table-scroll"><table className="portal-table">
        <caption>Финансовые показатели</caption><thead><tr><th>Метрика</th><th>Значение</th><th>Единица</th><th>Период</th><th>Состояние</th></tr></thead>
        <tbody>{Object.entries(analysis.financial_metrics).map(([name, metric]) => <tr key={name}>
          <th scope="row">{name}</th><td><Value value={metric.value} /></td><td>{metric.unit}</td><td>{metric.period}</td><td>{metric.error ? 'Требует проверки' : '—'}</td>
        </tr>)}</tbody>
      </table></div>
      <Detail title="Сценарные сравнения" data={analysis.scenarios} /><Detail title="Чувствительность" data={analysis.sensitivity} />
      <Detail title="Риски" data={analysis.risks} /><Detail title="Предварительные рекомендации" data={analysis.recommendations} />
      <Detail title="Ограничения и открытые вопросы" data={[...analysis.methodology_limitations, ...analysis.unresolved_questions]} />
      <Detail title="Источники" data={analysis.evidence} />
    </div>)}
  </>
}

const projectEvents: Record<string, string> = {
  'project.created': 'Проект создан', 'project.updated': 'Описание или название изменено',
  'project.archived': 'Проект архивирован', 'project.restored': 'Проект восстановлен',
  'project.copied': 'Создана копия проекта', 'version.created': 'Сохранены изменения',
  'scenario.created': 'Создан сценарий', 'scenario.updated': 'Сценарий изменён',
}

function ProjectHistory({ base, onError }: PanelProps) {
  const events = usePortalQuery<{ id: string; created_at: string; event_type: string }[]>(`${base}/history`, onError)
  return <>
    <h2>События проекта</h2>
    <Feedback {...events} />
    {events.data?.length === 0 && <p>Событий пока нет.</p>}
    {!!events.data?.length && <ul className="product-event-list">{events.data.map(event => <li key={event.id}>
      <strong>{projectEvents[event.event_type] ?? 'Изменение проекта'}</strong>
      <time dateTime={event.created_at}>{new Date(event.created_at).toLocaleString('ru-RU')}</time>
    </li>)}</ul>}
  </>
}

const sections = [
  ['overview', 'Мой IT-продукт', LayoutDashboard], ['research', 'AI-анализ', Sparkles], ['assistant','AI-помощник',Sparkles],
  ['finance', 'Финансовая модель', ChartNoAxesCombined],
  ['parameters','Параметры',Settings2],
] as const
type Section = typeof sections[number][0] | 'results' | 'history' | 'documents' | 'parameters'

export default function ProjectWorkspace({ revision,project, name, versions, archived, onError, description, saveDescription, hidden, canDiagnose, refreshVersions }: {
  revision?:number;project: string; name: string; versions: Version[]; refreshVersions: () => Promise<void>; archived: boolean; onError: IssueHandler
  description: string; saveDescription: (value: string) => Promise<void>; hidden: boolean; canDiagnose: boolean
}) {
  const hasWorkflowLink = new URLSearchParams(location.search).has('workflow')
  const [section, changeSection] = useState<Section>(hasWorkflowLink ? 'history' : sections.find(([key])=>key===sessionStorage.getItem('section:'+project))?.[0]??'overview')
  function setSection(next: Section) {
    if (next !== section && confirmNavigation()) {sessionStorage.setItem("section:"+project,next);changeSection(next)}
  }
  const [workflowRefresh, refreshWorkflows] = useState(0)
  const [screen, setScreen] = useState<ScreenKey>('overview')
  const [category, setCategory] = useState<(typeof parameterCategories)[number]>(parameterCategories[0])
  const [controls, setControls] = useState<HTMLDivElement | null>(null)
  const props = { base: `/projects/${project}`, onError, archived }
  const [scope, setScope] = useState({ version: '', scenario: 'auto' })
  const version = versions[0]?.id
  const options=usePortalQuery<{scenarios:{scenario_id:string;name:string}[]}>(version?props.base+'/versions/'+version:null,onError)
  const scenario = version === scope.version && scope.scenario!=='auto' ? scope.scenario : options.data?.scenarios.find(item=>item.name==='Базовый')?.scenario_id??''
  const [refreshId,update]=useState(0)
  const choose=(version:string,scenario:string)=>{setScope({version,scenario})}

  const sector=usePortalQuery<Sector>(version?props.base+'/versions/'+version+'/market':null,onError)
  const [tab,setTab]=useState(0)
  const modelUrl=props.base+'/workflows/model/'+version
  const model=usePortalQuery<Research>(version?modelUrl+'/view':null,onError,running)
  const ready = !!model.data && !!sector.data
  const research = ready && !!(model.data?.lab || model.data?.id) && !sector.data?.forecast
  const legacyView = ready && !research
  const modelKey = version + ':' + (model.data?.id ?? '')
  const reconnecting = model.reconnecting || sector.reconnecting
  const problem = model.error ?? sector.error
  const insideFinance=research&&!!model.data?.models?.length&&['finance','results'].includes(section)
  const updateModel=async(v?:string)=>{await refreshVersions();choose(v??'','auto');model.refresh()}

  const forecast=ready&&sector.data?.forecast?<SectorForecast key={version} m={sector.data} version={version} base={props.base} workspace={{tab,setTab,editable:false,save:async market=>{
    await api(props.base,'PATCH',{revision,name,description,market})
    await refreshVersions()
    choose('','auto')
  }}}/>:null
  const legacy = (content: React.ReactNode) => forecast ? null : content
  const editing = section === 'parameters'
  const financeVisible = editing || section === 'finance'
  const readiness = usePortalQuery<{ research_configured: boolean }>(
    section === 'documents' ? props.base + '/workflows/assistant-readiness' : null, onError)
  useEffect(() => { window.scrollTo(0, 0) }, [section, screen, category])

  const denied = [model.error, sector.error, options.error].find(
    error => error instanceof ApiError && [401, 403, 404, 410].includes(error.status),
  )
  if (denied) return <div className="product-workspace" hidden={hidden}>
    <ProductNotice tone="error">{denied.message}</ProductNotice>
  </div>

  return <div className="product-workspace" hidden={hidden}>
    <aside className="product-sidebar">
      <nav aria-label="Рабочая область проекта">
        {sections.map(([key, title, Icon]) => <button key={key} aria-current={section === key || (key==='overview' && ['history','documents','results'].includes(section)) ? 'page' : undefined}
          onClick={() => setSection(key)}><Icon size={19} aria-hidden="true" /><span>{title}</span></button>)}
      </nav>
    </aside>
    <main className="product-content">
      {!!versions.length&&!insideFinance&&!(research&&section==="assistant"&&model.data?.models?.length)&&<div className="product-page-header"><strong>{name}</strong></div>}
      {reconnecting ? <ProductNotice>Связь с сервером потеряна. Восстанавливаем соединение</ProductNotice>
        : problem ? <ProductNotice tone="warning">{problem.message}{' '}
          <button className="portal-link" onClick={model.error ? model.refresh : sector.refresh}>Обновить статус</button>
        </ProductNotice>
        : !ready && section !== 'overview' && section !== 'documents' && section !== 'history'
          && <p role="status">{version ? 'Загрузка…' : 'Для начала сохраните описание проекта.'}</p>}
      {forecast&&<p className="panel">SF-1.0 · исторический расчёт. Показатели не пересчитываются.</p>}
      {research&&model.data&&['research','finance','assistant','parameters','results'].includes(section)&&<ResearchModel key={modelKey} data={model.data} archived={archived} section={section} url={modelUrl} refresh={updateModel} open={setSection}/>}

      {section==='results'&&legacyView&&<><h1>Результаты и отчёты</h1>{forecast}{version?legacy(<ModelResults key={version} {...props} version={version} name={name} description={description} open={()=>{setScreen('overview');setSection('finance')}} edit={()=>setSection('parameters')}/>):<p>Для начала сохраните описание проекта.</p>}</>}
      {section === 'overview' && <>
        <ol className="journey">{[sections[0],sections[1],sections[3]].map(([key,label],i)=><li key={label}><button onClick={()=>setSection(key)}><span>0{i+1}</span>{label}</button></li>)}</ol>
        <div className="product-overview">
          <StatusPill tone={archived ? "neutral" : "success"}>{archived ? "В архиве" : "Активный проект"}</StatusPill>
          <h1>{name}</h1>
          <p>{description.replaceAll('**', '').slice(0, 340) || 'Опишите свой IT-продукт в настройках проекта.'}{description.replaceAll('**', '').length > 340 && '…'}</p>
          {description.replaceAll('**', '').length > 340 && <details><summary>Читать описание целиком</summary><p>{description.replaceAll('**', '')}</p></details>}
        <div className="portal-actions">
            {research && model.data?.provider_path && !model.data.id && model.data.latest && description.trim()
              ? <ResearchModel key={modelKey} data={model.data} archived={archived} section="overview" url={modelUrl} refresh={updateModel} open={setSection}/>
              : <button className="button primary" onClick={() => setSection('research')}><Sparkles size={17} />{model.data?.id?'Открыть анализ':'Перейти к подготовке модели'}</button>}
            <button className="button secondary" onClick={() => setSection('parameters')}>Изменить параметры</button>
          </div>
        </div>
        {legacyView&&<MarketPanel base={props.base} version={version} onError={onError}/>}
        <div className="product-overview-links">
          <button onClick={() => { setScreen('overview'); setSection('finance') }}><ChartNoAxesCombined size={20} /><span><strong>Финансовая модель</strong><small>Показатели, графики и сравнение сценариев</small></span><ArrowRight size={18} /></button>
          <button onClick={() => setSection('results')}><FileText size={20} /><span><strong>Результаты и отчёты</strong><small>Файлы проекта и выгрузки расчётов</small></span><ArrowRight size={18} /></button>
          <button onClick={()=>setSection('documents')}><FileText size={20}/><span><strong>Материалы проекта</strong><small>Документы, источники и экспорт</small></span><ArrowRight size={18}/></button>
          <button onClick={()=>setSection('history')}><Clock3 size={20}/><span><strong>Журнал операций</strong><small>История, анализы и решения</small></span><ArrowRight size={18}/></button>
        </div>
      </>}
      {editing&&forecast&&<p className="panel">Исторические параметры доступны только для просмотра в разделе «Финансовая модель».</p>}
      {section==='finance'&&forecast}
      <div hidden={!financeVisible||research}>{legacyView&&legacy(<><div className="product-page-header" hidden={!financeVisible}>
        <div><h1>{editing ? 'Параметры бизнеса' : 'Финансовая модель'}</h1>
          <p>{editing ? 'Сохраните параметры сценария.' : 'Сохранённые показатели и динамика сценариев.'}</p></div>
        <details><summary>Выбор расчёта</summary><div className="product-scope" ref={setControls} /></details>
      </div>
      <div className="product-finance" hidden={!financeVisible}>
        {editing && <div className="product-mode"><strong>Самостоятельно</strong><button className="portal-link" onClick={() => setSection('research')}>Подготовить финансовую модель</button></div>}
        {editing ? <nav className="product-tabs" aria-label="Категории параметров">
          {parameterCategories.map(item => <button key={item} aria-current={category === item ? 'page' : undefined}
            onClick={() => setCategory(item)}>{item}</button>)}
        </nav> : <nav className="product-tabs" aria-label="Разделы финансовой модели">
          {navItems.map(item => <button key={item.id} aria-current={screen === item.id ? 'page' : undefined} onClick={() => {
            if (item.id === 'research') setSection('research')
            else setScreen(item.id)
          }}>{item.label}</button>)}
        </nav>}
        {!editing && <h2 className="product-section-title">{iftpTitles[screen]}</h2>}
        <Finance finish={()=>setSection('results')} calculated={()=>{setScreen('overview');changeSection('finance')}} key={refreshId} version={version} scenario={scenario} choose={choose} {...props} versions={versions} refreshVersions={refreshVersions} screen={financeVisible ? screen : null} category={category} editing={editing} controls={controls} />
        {!editing && screen === 'overview' && <details className="product-context"><summary>Инвестиционные выводы</summary><Investment {...props} /></details>}
      </div></>)}</div>
      {section === 'research' && legacyView && <>
        <div className="product-page-header"><div><h1>Подготовка данных</h1><p>Для первого расчёта достаточно описания продукта. Вы сможете уточнить оценки после анализа.</p><div className="portal-actions"><button className="button secondary" onClick={()=>setSection('parameters')}><Settings2 size={16}/>Изменить параметры</button>{version&&!archived&&<button className="portal-link" onClick={()=>document.getElementById('model-question')?.focus()}>Обсудить модель</button>}<button className="portal-link" onClick={()=>{setScreen('overview');setSection('finance')}}>К расчёту →</button></div></div></div>
        <MarketPanel base={props.base} version={version} onError={onError}/><ProjectAnalysis canDiagnose={canDiagnose} onCalculated={v=>{choose(v,'auto');void refreshVersions();update(i=>i+1)}} scopeVersion={version} scopeScenario={scenario} open={v=>{if(v)choose(v,'auto');setSection('finance');setScreen('overview');void refreshVersions()}} {...props} description={description} />
        <details className="product-context"><summary>Уточнить исходные данные</summary><ProjectAssistant canDiagnose={canDiagnose} {...props} onCalculated={async v=>{await refreshVersions();choose(v,'auto');update(i=>i+1);setSection('results')}} description={bodyOf(description)} saveDescription={value=>saveDescription(describe(sectorOf(description),value))} versions={versions}
          onParameters={() => setSection('parameters')} onPrepared={() => refreshWorkflows(value => value + 1)} /></details>
      </>}
      {section==='assistant'&&legacyView&&<>        {version&&!archived&&<><div className="rq-scope">          <label>Сценарий диалога <select value={scenario} onChange={e=>choose(version,e.target.value)}><option value="">Исходные параметры</option>
          {options.data?.scenarios.map(t=><option key={t.scenario_id} value={t.scenario_id}>{t.name}</option>)}</select></label></div>
          <Dialogue baseline={options.data?.scenarios.find(item=>item.name==='Базовый')?.scenario_id} key={version+scenario} base={props.base} version={version} scenario={scenario} onError={onError} refresh={()=>update(i=>i+1)} open={()=>{update(i=>i+1);setSection('finance')}} analysis={()=>document.querySelector('.product-analysis')?.scrollIntoView()} /></>}
      </>}
      {section === 'documents' && <>
        <div className="product-page-header"><div><h1>Документы и отчёты</h1><p>Материалы проекта и выгрузки сохранённых расчётов.</p></div></div>
        {readiness.data?.research_configured && <Research {...props}/>}
        <div className="product-document-grid"><section className="panel"><Documents {...props} /></section>
          <div className="panel"><ExportPanel {...props} versions={versions} /></div></div>
      </>}
      {section === 'history' && <>
        <div className="product-page-header"><h1>История проекта</h1></div>
        <section className="panel"><ProjectHistory {...props} /></section>
        <details className="product-context" open={hasWorkflowLink || undefined}><summary>Анализы и решения</summary>
          <Workflows {...props} versions={versions} key={workflowRefresh} diagnostic={canDiagnose} />
        </details>
      </>}
    </main>
  </div>
}
