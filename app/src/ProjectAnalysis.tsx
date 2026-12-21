import { uuidV4 } from './lib/uuid'
import {bodyOf} from "./lib/sector"
import AnalysisReport from './AnalysisReport'
import { customerText } from './lib/customerText'
import { useId, useEffect } from 'react'
import { ProductNotice, StatusPill } from './components/ProductFeedback'
import { useRef, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { api, ApiError } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type ResearchJob = { id: string; state: string }
type ResearchSource = { url: string; data: { status: string; error?: string } }
type Evidence = { category?:string; tariff?:{rubles:number;unit?:string;period?:string}|null; quote: string; status?: string; locator?: string | { element?: string; ordinal?: number; page?: number }; source?: string; retrieved_at?: string; url?: string }
type Section = { analysis?:string; drivers?:{label:string;unit:string;low:number;base:number;high:number;basis:string}[]; validation_errors?: string[]; status: string; reason?: string; observations: { text: string; category: string; sources: Evidence[] }[]
  proposals: { value: string; unit?: string; rationale: string; sources: Evidence[] }[] }
export type Report = {
  calculation_version_number?:number
  stop_reason?: string | null
  lead_only?:boolean
  continuation?: string[]
  diagnostics?: {role:string;sent:boolean;timed_out?:boolean;http:string|null;outcome:string}[]
  research_state?: string
  suggested_sector?:string
  restored?: {role:string; verdict:string; reason:string}[]
  preliminary?:{section:string;text:string}[]
  scenario_error?:string
  origins?: {comparisons?:Record<string,{reference:number|string;significant:boolean;reason:string}>;provenance?:Record<string,string>;name:string;counts:Record<string,number>;reasons?:Record<string,string>;inputs?:Record<string,number|string>;facts?:Record<string,number|null>}[]
 monthly?:string[];assumptions?:string[]; description?:string;created_at:string;project_name:string; test_fixture?: boolean; state: string; stale: boolean; version: number; summary: string; sections: Record<string, Section>
  review: { referee?: {reason:string}; status?: string; state?: string; conclusions: { opinion?: { reason: string }; error?: string }[]; issues: unknown[]; conflicts: unknown[]; next_actions: string[] }
  calculations: { state: string; metrics: Record<string, { value: number | null }> }[]
  investment_state?: string
  investment?: { overall_status: string; interpretations: Record<string, { status: string; summary?: string; error?: string; narrative?:Record<string,string>; references?:string[] }>
    risks: { description: string; consequences?:string; uncertainty?:string; mitigation: string }[]
    recommendations: { action: string; rationale: string }[]; unresolved_questions: string[] }
  scenario_state?: string
  scenario_batch?: { version_id:string; sales?: {model:string;basis:string;cases:{buyers:number;devices:number;cycle_months:number;launch:number;net_price:number;cac:number;trend:number;api:number}[]}; applied_estimates?: { interval?:number[]; confidence?:string; parameter: string; label?: string; unit?: string; value: number; rationale: string }[]; scenarios: { assessment?:{commercial?:{target:number;cost:number|null;markup:number;units:number;final_units:number;gross_margin:number|null;operating_cost:number;unit_margin:number|null;target_margin:number|null;investment_approved:false}|null;warnings:string[];switches:number;price:number|null;volume:number|null;marketing:number|null;early:number|null;revenue:number|null}; sensitivity?:Record<string,number|null>; license?:{price:number|null;cost:number|null;volume:number;marketing:number;markup:number;budget:number}; id:string; name: string; state: string; metrics: Record<string, { value: number | null }> }[] }
  market_sources: Evidence[]; document_titles: string[]; missing: string[] }

const titles: Record<string, string> = { business: 'Бизнес-модель и аудитория', commercial: 'Продукт и монетизация', capex: 'Капитальные затраты', team: 'Команда и ФОТ', operations: 'Операционные расходы', market: 'Рынок и конкуренты' }
const tones = { RUNNING: 'working', PRELIMINARY: 'success', NEEDS_DATA: 'warning', UNAVAILABLE: 'neutral' } as const
const states: Record<string, string> = { RUNNING: 'В работе', PRELIMINARY: 'Предварительно', NEEDS_DATA: 'Требует данных', UNAVAILABLE: 'Недоступно' }
const reviewStates: Record<string, string> = { APPROVED_FOR_USER_REVIEW: 'Готово к рассмотрению пользователем',
  TECHNICAL_ERROR: 'Проверка завершена частично', CONFLICTING_EVIDENCE: 'Найдены противоречия',
  REQUIRES_CLARIFICATION: 'Требуются уточнения', REJECTED_BY_VALIDATION: 'Проверка выявила существенные замечания' }
const questions: Record<string, string> = { launch_month: 'Месяц запуска', sales_volume: 'Объём продаж', unit_price: 'Цена продажи',
  payroll: 'Фонд оплаты труда', operating_costs: 'Операционные расходы', capex: 'Капитальные затраты' }
const reasons: Record<string, string> = {
  CIRCUIT_OPEN:'Обращения к провайдеру временно приостановлены.',  EVIDENCE_FILTERED: 'Непроверенные данные исключены из результата.', NO_MARKET_EVIDENCE: 'В проекте пока нет сохранённых рыночных источников.',
  EVIDENCE_VALIDATION_FAILED: 'Выводы не прошли проверку цитат и источников.',
  NO_APPLIED_ESTIMATES: 'Нет применённых предложений для проверки.', CONTEXT_LIMIT: 'Превышен допустимый объём контекста.', AI_UNKNOWN: 'Провайдер не подтвердил результат. Запрос не повторён.',
  AI_ERROR: 'Провайдер не вернул результат.', AI_INVALID: 'Нет структурированного заключения.',
  UPSTREAM: 'Предыдущий этап не завершился.', DEPENDENCY: 'Предыдущий этап не завершился.', DEADLINE: 'Истекло время выполнения.' }
const activeResearch = (items: ResearchJob[]) => items.some(item => ['WAITING', 'RUNNING'].includes(item.state))
const active = (report: Report) => !['SUCCEEDED', 'PARTIAL', 'FAILED', 'BLOCKED', 'CANCELLED'].includes(report.state)

function Source({ evidence }: { evidence: Evidence }) {
  const title = evidence.url ?? evidence.source
  const locator = evidence.status==='USER_PROVIDED'? undefined: typeof evidence.locator === 'string' ? evidence.locator :
    evidence.locator?.page != null ? `Страница ${evidence.locator.page}` :
    evidence.locator?.ordinal != null ? `Фрагмент ${evidence.locator.ordinal}` : undefined
  return <blockquote>{evidence.quote}
    {title && (/^https?:\/\//i.test(title) ? <p><a href={title} target="_blank" rel="noreferrer">Открыть источник</a></p> : <p>{title}</p>)}
    {evidence.status === 'UNVERIFIED' && <p>Извлечено из источника, достоверность требует проверки.</p>}
    {locator && <p>{locator}</p>}
    {evidence.retrieved_at && <time dateTime={evidence.retrieved_at}>{new Date(evidence.retrieved_at).toLocaleDateString('ru-RU')}</time>}
  </blockquote>
}

export default function ProjectAnalysis({ compact=false, canDiagnose, onCalculated, base, archived, description, onError,open,scopeVersion,scopeScenario }: {
  compact?:boolean;canDiagnose?:boolean; onCalculated:(version:string)=>void;scopeVersion?:string;scopeScenario:string;open:(version?:string)=>void; base: string; archived: boolean; description: string; onError: (error: unknown) => void
}) {
  const reportId = useId()
  const root = base + '/workflows/project-analysis'
  const readiness = usePortalQuery<{ budget_enforcement?:'enabled'|'disabled';budget_available?:boolean;model?:string;hold_per_call?:number;fixture:boolean;source?:{id:string;scenario:string|null;version_number:number}; live_launch_allowed: boolean; research_configured: boolean; prototype_scenarios_available: boolean }>(base + '/workflows/assistant-readiness', onError)
  const source = readiness.data?.source
  const history = usePortalQuery<{ id: string;test_fixture?:boolean }[]>(base + '/workflows?name=project_analysis&limit=20', onError)
  const [picked, setPicked] = useState('')

  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const key = useRef<string | null>(null)
  const id = picked || history.data?.find(item=>Boolean(item.test_fixture)===Boolean(readiness.data?.fixture))?.id
  const report = usePortalQuery<Report>(id ? root + '/' + id : null, onError, active)
  const [proposalNotice, setProposalNotice] = useState('')
  const researchUrls = useRef<HTMLTextAreaElement>(null)
  const researchRoot = base + '/web-research'
  const research = usePortalQuery<ResearchJob[]>(
    readiness.data?.research_configured ? researchRoot : null, onError, activeResearch)
  const researchJob = research.data?.[0]
  const researchBusy = Boolean(researchJob && ['WAITING', 'RUNNING'].includes(researchJob.state))
  const sources = usePortalQuery<ResearchSource[]>(researchJob && !researchBusy
    ? researchRoot + '/' + researchJob.id + '/sources' : null, onError)
  const [fetching, setFetching] = useState(false)
  const [researchError, setResearchError] = useState(false)
  const researchKey = useRef<{ payload: string; key: string } | null>(null)
  async function collect(form: HTMLFormElement) {
    if (fetching || researchBusy) return
    const values = new FormData(form)
    const urls = String(values.get('urls') ?? '').split(/\s+/).filter(Boolean)
    const input = { query: String(values.get('query') ?? ''), urls, region: 'Россия', cache: false }
    const payload = JSON.stringify(input)
    if (researchKey.current?.payload !== payload) researchKey.current = { payload, key: uuidV4() }
    setFetching(true); setResearchError(false)
    try {
      await api(researchRoot, 'POST', input, researchKey.current.key)
      researchKey.current = null
      research.refresh()
    } catch (error) {
      onError(error); setResearchError(true)
    } finally { setFetching(false) }
  }
  const [selectedProposals, setSelectedProposals] = useState<number[]>([])
  async function applyProposals(indices: number[]) {
    if (!id || !indices.length) return
    try {
      const result = await api<{ accepted: string[]; skipped: number[] }>(`${root}/${id}/prototype-inputs`, 'POST', { proposals: indices })
      setProposalNotice(`Принято: ${result.accepted.length}. Пропущено: ${result.skipped.length}. Сохранённые значения защищены.`)
      setSelectedProposals([])
      report.refresh()
    } catch (error) {
      onError(error)
      setProposalNotice('Предложения не сохранены. Проверьте доступность версии.')
    }
  }
  async function launch() {
    if (busy) return
    setBusy(true); setFailed('')
    key.current ??= uuidV4()
    try {
      const urls = (researchUrls.current?.value ?? '').split(/\s+/).filter(Boolean)
      const selected = !source && readiness.data?.prototype_scenarios_available && !readiness.data.fixture
        ? await api<{id:string;scenario:string|null}>(root+'/prepare','POST',{}) : source
      const current = await api<{ id: string }>(root, 'POST', { accepted: true, lead_only:false, source_version:selected?.id??scopeVersion,source_scenario:selected && selected.id!==scopeVersion ? selected.scenario : scopeScenario||null,research_urls: urls, calculate_prototype: readiness.data?.prototype_scenarios_available ?? false }, key.current)
      research.refresh()
      key.current = null
      launched.current=current.id
      setPicked(current.id);  history.refresh(); report.refresh()
    } catch (error) {
      onError(error)
      setFailed(error instanceof ApiError ? error.message : 'Нет связи с приложением. Проверьте историю перед повтором.')
      readiness.refresh()
    } finally { setBusy(false) }
  }
  const data = report.data
  const completed = useRef('')
  const launched = useRef('')
  useEffect(()=>{
    const next=data?.scenario_batch?.version_id
    if(!picked||launched.current!==picked||!data||!next||active(data)||data.stale||completed.current===picked)return
    completed.current=picked
    onCalculated(next)
    readiness.refresh()
  },[picked,data,onCalculated,readiness])
  const stage = !data ? 'Изучаем описание проекта' :
    researchBusy || ['QUEUED','RUNNING'].includes(data.research_state??'') ? 'Исследуем рынок' :
    data.scenario_batch ? (data.investment_state==='SUCCEEDED'?'Подготавливаем отчёт':'Проверяем результаты') :
    ['RUNNING','QUEUED','WAITING_FOR_INPUT'].includes(data.scenario_state??'') ? 'Рассчитываем сценарии' :
    Object.values(data.sections).some(s=>s.analysis||s.observations.length)?'Формируем финансовые предположения':'Изучаем описание проекта'
  return <section className="panel product-analysis">
    <header className="product-analysis-heading">
      <span className="product-ai-icon"><Sparkles size={22} aria-hidden="true" /></span>
      <div><h2>Финансовая модель с AI</h2><p>Бизнес-модель, источники и независимая проверка в одном отчёте.</p></div>
    </header>
    {!compact&&readiness.data?.research_configured && <section className="product-analysis-section">
      <h3>Источники рынка</h3><p>Поиск по описанию запустится вместе с бизнес-планом.</p><details><summary>Добавить ссылки или провести отдельное исследование</summary>
      {!archived && <form className="portal-form" onSubmit={event => {
        event.preventDefault(); void collect(event.currentTarget)
      }}>
        <label>Тема исследования<input name="query" maxLength={200} required
          defaultValue="Конкуренты, цены и затраты B2B SaaS в России" /></label>
        <label>Дополнительные источники · до трёх ссылок<textarea ref={researchUrls} name="urls" rows={2}
          placeholder="Для бизнес-плана источники подбираются автоматически" /></label>
        <button className="button secondary" disabled={fetching || researchBusy}>Получить публичные источники</button>
      </form>}
      {researchError && <ProductNotice tone="error">Задание не создано. Проверьте ссылки и доступность исследования.</ProductNotice>}
      {researchBusy && <ProductNotice tone="working">Получаем публичные источники…</ProductNotice>}
      {sources.data?.map(item => <p key={item.url}>{item.url} · {item.data.status === 'AVAILABLE' ? 'Получен' : 'Недоступен'}</p>)}
    </details></section>}
    {!archived && <form className="portal-form" onSubmit={event => { event.preventDefault(); void launch() }}>
      <p>Изучим описание и рынок, подготовим предположения. Доступные расчёты и ограничения войдут в отчёт.</p>
      {!bodyOf(description).trim()&&<ProductNotice>Сначала добавьте описание IT-продукта в параметрах проекта.</ProductNotice>}
      {readiness.data&&!readiness.data.fixture&&<>
        {source&&<ProductNotice>Основа расчёта · {source.id!==scopeVersion?'базовый сценарий':'сохранённые параметры'}. Закреплённые поля сохранятся.</ProductNotice>}
      </>}
      {readiness.data?.fixture ? <p>Тестовая обработка без оплаты.</p> : <>
        <p>Стоимость зависит от объёма данных и ответа. {readiness.data?.budget_enforcement==='disabled'&&<strong>В пилоте нет денежного потолка.</strong>}</p>
        <details><summary>Условия обработки и оплаты</summary>
          <p>Polza.ai передаёт данные исполнителю модели. Оплата по тарифу сервиса. Не включайте персональные данные и коммерческие секреты. Изменять входы и пересчитывать модель можно без повторного анализа.</p>
        </details></>}
      {readiness.data?.budget_available===false&&<ProductNotice tone="error">Недостаточно средств для анализа. Обратитесь к администратору.</ProductNotice>}
      <div className="product-analysis-launch"><button className="button primary" disabled={readiness.data?.budget_available===false || !bodyOf(description).trim() || busy || !!report.error ||
        !readiness.data?.live_launch_allowed || readiness.loading || fetching || researchBusy || Boolean(data && active(data))}>
        <Sparkles size={16} />{busy?'Изучаем описание проекта…':'Подготовить финансовую модель'}
      </button></div>
    </form>}
    {failed && <ProductNotice tone="error">{failed}</ProductNotice>}
    {readiness.data && !readiness.data.live_launch_allowed && <p>Платный анализ сейчас недоступен.</p>}
    {!!history.data?.length && <label className="product-select">История комплексного анализа
      <select value={id??''} onChange={event => { setPicked(event.target.value); setSelectedProposals([]) }}>
        {!id&&<option value="">Выберите сохранённый анализ</option>}
        {history.data.map((item, index, list) => <option key={item.id} value={item.id}>Анализ {list.length - index}{item.test_fixture?' · тест':''}</option>)}
      </select>
    </label>}
    {report.error && <><ProductNotice tone="error">Статус анализа не подтверждён. Обновите его без повторного запуска.</ProductNotice>
      <button type="button" className="button secondary" onClick={report.refresh}>Проверить статус</button></>}
    {report.loading && !data && <ProductNotice tone="working">Загружаем отчёт…</ProductNotice>}
    {compact&&data&&active(data)&&<section aria-label="Ход анализа" className="product-analysis-grid">
    {Object.entries(data.sections).map(([k,item])=><article key={k}><strong>{titles[k]}</strong>
    <p>{states[item.status]??'Ожидает данных'}</p><p>{customerText(item.analysis||item.observations[0]?.text||'').slice(0,320)}</p></article>)}
    <article><strong>Финансовые предложения</strong><p>{data.scenario_batch?'Рассчитаны сценарии':'Ожидаем оценки'}</p></article>
    <article><strong>Независимая проверка</strong><p>{data.review.status?'Получены результаты проверки':'Ожидает данных'}</p></article>
    <article><strong>Инвестиционное заключение</strong><p>{data.investment_state==='SUCCEEDED'?'Собраны материалы':'Ожидает результатов'}</p></article></section>}
    {compact&&data&&<p role="status">{active(data)?stage: data.scenario_batch?.version_id?<button type="button" className="button secondary" onClick={()=>open(data.scenario_batch?.version_id)}>Открыть расчёт анализа · версия {data.calculation_version_number}</button>:'Анализ завершён без нового расчёта. Доступны исходные предположения.'}</p>}
    {!compact&&data && <>
      <div className="product-analysis-report-head">
        <h3>Отчёт</h3>

        <div role="status"><StatusPill tone={active(data) ? 'working' : 'neutral'}>
          {active(data) ? stage : data.state === 'SUCCEEDED' ? 'Анализ готов' : data.state === 'PARTIAL' ? 'Доступен частичный отчёт' : data.state === 'CANCELLED' ? 'Анализ отменён' : 'Анализ не завершился'}</StatusPill><span>Описание · версия {data.version}{data.calculation_version_number ? " · расчёт "+data.calculation_version_number : ""}</span></div>
      </div>
      {data.stop_reason && <ProductNotice tone="warning">{data.stop_reason==='deadline'
        ? 'Время анализа истекло. Завершённые этапы сохранены.'
        : data.stop_reason==='investment_context'
          ? 'Инвестиционные заключения не подготовлены. Превышен лимит объёма данных. Сохранённые расчёты доступны.'
          : 'Объём данных превысил лимит этапа. Полученные результаты сохранены.'}</ProductNotice>}
      {!!data.continuation?.length && data.test_fixture===readiness.data?.fixture && !archived && <div>
        <p>Некоторые разделы не запускались. Сохранённые результаты останутся доступны. В живом режиме продолжение оплачивается по токенам Polza.ai.</p>
        <button className="button secondary" disabled={busy || data.stale} onClick={async()=>{
          setBusy(true)
          try {
            const next=await api<{id:string}>(root+'/'+id+'/continue','POST',{accepted:true,roles:data.continuation})
            setPicked(next.id)
            history.refresh()
            report.refresh()
          } catch { setProposalNotice('Продолжение недоступно. Проверьте режим запуска и дождитесь восстановления провайдера.') }
          finally {setBusy(false)}
        }}>Продолжить незавершённые этапы</button>
      </div>}
      {data.lead_only && <ProductNotice>Сокращённый анализ. Независимая проверка и инвестиционный анализ не запускались.</ProductNotice>}
      {data.test_fixture && <ProductNotice>Пример с тестовыми ответами AI. Не используйте для принятия решений.</ProductNotice>}
      {data.stale && <ProductNotice tone="warning">Исторический отчёт. После анализа данные проекта изменились.</ProductNotice>}
      {data.scenario_batch && !active(data) && <div className="portal-actions">
        <button type="button" className="button primary" onClick={()=>open(data.scenario_batch?.version_id)}>Открыть финансовую модель</button>

      </div>}
      {!active(data)&&<AnalysisReport key={id} base={base} data={data} onError={onError} open={()=>open(data.scenario_batch?.version_id)}/>}
      {canDiagnose && data.diagnostics && <details><summary>Диагностика администратора</summary>
        <p>{readiness.data?.model} · резерв за обращение {readiness.data?.hold_per_call} ₽</p>
        {data.diagnostics.map(item=><p key={item.role}>{item.role} · {item.http??'—'} · {item.outcome}</p>)}
      </details>}
      <details open={active(data)}><summary>Предложения, доказательства и ход проверки</summary>
      <nav className="product-analysis-progress" aria-label="Ход анализа">
        {Object.entries(data.sections).map(([name, section]) => <a key={name} href={`#${reportId}-${name}`}>
          <strong>{titles[name]}</strong>
          <StatusPill tone={tones[section.status as keyof typeof tones]}>{states[section.status]}</StatusPill>
        </a>)}
        <a href={`#${reportId}-review`}><strong>Независимая проверка</strong><StatusPill
          tone={data.review.status ? 'neutral' : active(data) ? 'working' : 'warning'}>
          {data.review.status==='TECHNICAL_ERROR' ? 'Проверка неполная' : data.review.status ? 'Заключения доступны' : active(data) ? 'Ожидает данных' : 'Недоступна'}
        </StatusPill></a>
      </nav>
      <section className="product-analysis-section"><h3>Резюме проекта</h3><p className="product-analysis-brief">{customerText(data.summary).slice(0, 340) || 'Содержательное резюме пока недоступно.'}{data.summary.replaceAll('**', '').length > 340 && '…'}</p></section>
      <div className="product-analysis-grid">{Object.entries(data.sections).map(([name, section]) => <article id={`${reportId}-${name}`} key={name}>
        <h3>{titles[name]}</h3><StatusPill tone={tones[section.status as keyof typeof tones]}>{states[section.status]}</StatusPill>
        {section.analysis && <p>Гипотеза · {customerText(section.analysis)}</p>}
        {section.reason && !section.analysis && <p>{reasons[section.reason] ?? 'Этап завершился без проверенного результата.'}</p>}
        {section.observations.map((item, index) => <div key={index}><p>{item.category === 'HYPOTHESIS' ? 'Гипотеза: ' : ''}{customerText(item.text)}</p>
          {item.sources.map((evidence, sourceIndex) => <Source key={sourceIndex} evidence={evidence} />)}
        </div>)}
        {section.proposals.map((item, index) => <div key={index}><p>Предложение: {item.value} {item.unit}</p><p>{customerText(item.rationale)}</p>
          {item.sources.map((evidence, sourceIndex) => <Source key={sourceIndex} evidence={evidence} />)}
          {name === 'commercial' && !archived && !data.test_fixture && !active(data) && <label>
            <input type="checkbox" checked={selectedProposals.includes(index)} onChange={event => {
              const checked = event.target.checked
              setSelectedProposals(previous => checked ? [...previous, index] : previous.filter(item => item !== index))
            }} /> Выбрать предложение {index + 1}
          </label>}
        </div>)}
        {name === 'commercial' && !archived && !data.test_fixture && !active(data) && !!section.proposals.length && <div className="portal-actions">
          <button className="button secondary" disabled={!selectedProposals.length}
            onClick={() => void applyProposals(selectedProposals)}>Принять выбранные</button>
          <button className="button secondary"
            onClick={() => void applyProposals(section.proposals.map((_, index) => index))}>Принять все предложения</button>
        </div>}
      </article>)}</div>
      {proposalNotice && <ProductNotice>{proposalNotice}</ProductNotice>}
      {!!data.scenario_batch?.applied_estimates?.length && <section className="product-analysis-section">
        <h3>Оценки AI, применённые в базовом сценарии</h3>
        <p>Проверьте значения в параметрах бизнеса. Эти оценки требуют подтверждения.</p>
        <ul>{data.scenario_batch.applied_estimates.map(item => <li key={item.parameter}>
          {item.label && <strong>{item.label} · </strong>}{item.value.toLocaleString('ru-RU')} {item.unit} · {customerText(item.rationale)}
        </li>)}</ul>
      </section>}
      <section id={`${reportId}-review`} className="product-analysis-section"><h3>Независимая проверка</h3>
      <p>{data.lead_only ? 'Не входило в этот анализ.' :
        data.review.conclusions.some(item=>item.error==='NO_APPLIED_ESTIMATES') ? reasons.NO_APPLIED_ESTIMATES : data.review.status ? reviewStates[data.review.status] ?? 'Требуется проверка' :
        active(data) ? 'Ожидает результатов анализа' : 'Проверка недоступна'}</p>
      {!!data.restored?.length && <p>Из сохранённых ответов восстановлено заключений — {data.restored.length}. Исходное решение не изменено.</p>}
      <p>Подробности доступны в разделе «Независимая проверка» отчёта.</p>
      <p>Замечаний: {data.review.issues.length}. Конфликтов: {data.review.conflicts.length}.</p>
      </section><section className="product-analysis-section"><h3>Источники и дальнейшие действия</h3>
      {!!data.document_titles.length && <p>Документы: {data.document_titles.join(', ')}.</p>}
      {data.market_sources.length ? data.market_sources.map((source, index) => <Source key={index} evidence={source} />) :
        <p>Не удалось получить рыночные данные. Оценки требуют проверки.</p>}
      {!!data.review.next_actions.length && <ul>{[...new Set(data.review.next_actions)].map(action => <li key={action}>{customerText(action)}</li>)}</ul>}
      {!!data.missing.length && <ul className="product-analysis-missing" aria-label="Вопросы для уточнения">{data.missing.map(item => <li key={item}>{questions[item] ?? 'Исходный параметр'}</li>)}</ul>}
      </section>
    </details></>}
  </section>
}
