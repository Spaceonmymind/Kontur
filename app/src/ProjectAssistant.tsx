import { uuidV4 } from './lib/uuid'
import { MessageSquare, Sparkles } from 'lucide-react'
import { useRef, useState } from 'react'
import { api } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type Readiness = {
  fixture?:boolean
  live_launch_allowed: boolean
  reason: 'BILLING_RECONCILIATION_REQUIRED'
  route_verified: boolean
  price_verified: boolean
  consent_available: boolean
  orchestration_enabled: boolean
  research_configured: boolean
}

const fields:Record<string,string>={'P-1-H5':'Месяц запуска','P-4-D36':'Лицензий в месяц','P-4-D22':'Маркетинг, ₽ за лицензию'}
type Question = { suggestion?:string; parameter: string; question: string; unit: string }
type Observation = Question & { value: string; quote: string }
type Definition = { name: string; version: number }
type Quote = {
  roles: { step: string; role: string; state: string; upper_rub?: string; model?: string; route?: string }[]
  upper_rub: string | null; hard_limits_fit: boolean
  configuration: string | null; task_budget_rub: string; consent_available: boolean
}

const checks: Record<string, string> = {
  ESTIMATED: 'Верхняя оценка рассчитана', CIRCUIT_OPEN: 'Сервис временно недоступен',
  SYNTHETIC_ONLY: 'Доступен только пример', CONFIGURATION_UNAVAILABLE: 'Подключение не подтверждено',
  STEP_LIMIT_EXCEEDED: 'Превышен лимит этапа',
}

const activePilot = (job: { state: string }) => ['CREATED', 'QUEUED', 'RUNNING', 'WAITING_FOR_INPUT'].includes(job.state)

export default function ProjectAssistant({ canDiagnose, base, archived, description, onCalculated, versions, onError, onPrepared, onParameters }: { canDiagnose?:boolean;
  base: string; archived: boolean; description: string; saveDescription: (value: string) => Promise<void>
  onCalculated:(v:string)=>Promise<void>; onPrepared: () => void; onParameters: () => void
  versions: { test_fixture?:boolean; id: string; version_number: number }[]; onError: (error: unknown) => void
}) {
  const readiness = usePortalQuery<Readiness>(base + '/workflows/assistant-readiness', onError)
  const inputVersion = versions[0]?.id??''

  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failed, setFailed] = useState(false)
  const definitions = usePortalQuery<Definition[]>(base + '/workflows/definitions', onError)
  const [pickedGraph, setGraph] = useState('')
  
  const [scenario, setScenario] = useState('')
  const [requested, setRequested] = useState('')
  const version = versions[0]?.id
  const scenarios = usePortalQuery<{ scenarios: { scenario_id: string; name: string }[] }>(
    version ? base + '/versions/' + version : null, onError)
  const graph = definitions.data?.find(item => item.name === pickedGraph) ?? definitions.data?.[0]
  const quote = usePortalQuery<Quote>(requested || null, onError)
  const token = useRef<{ payload: string; key: string } | null>(null)
  const [pilotId, setPilotId] = useState('')
  const [historyId, setHistoryId] = useState('')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [ignored, setIgnored] = useState<string[]>([])
  const history = usePortalQuery<{ id: string; name: string; state: string }[]>(
    base + '/workflows?name=pilot_project_intake&limit=20', onError)
  const latest = historyId || pilotId || history.data?.find(item => item.name === 'pilot_project_intake')?.id
  const pilot = usePortalQuery<{ state: string; input_version: string }>(
    latest ? base + '/workflows/' + latest : null, onError, activePilot)
  const output = usePortalQuery<{ result?: { parameter_preparation?: Question[]; observations?: Observation[]; provider_response_id?: string } }[]>(
    latest && pilot.data?.state === 'SUCCEEDED' ? base + '/workflows/' + latest + '/results' : null, onError)
  const analyzed = usePortalQuery<{ name:string; description: string; version_number: number }>(
    pilot.data?.input_version ? base + '/versions/' + pilot.data.input_version : null, onError)
  const questions = output.data?.flatMap(item => item.result?.parameter_preparation ?? []) ?? []
  const answerPath = pilot.data?.input_version ? base + '/workflows/assistant-answers?version_id=' + pilot.data.input_version : null
  const savedAnswers = usePortalQuery<{ revision: number; data: Record<string, string>; questions: Question[]; history:{revision:number;data:Record<string,string>}[]; summary:{license_sale:boolean;changes:Record<string,number>;notes:string[];errors:string[]} }>(answerPath, onError)
  const observations = output.data?.flatMap(item => item.result?.observations ?? []) ?? []
  const reviewItems = [...observations, ...questions]
  const displayQuestions = [...reviewItems, ...(savedAnswers.data?.questions ?? []).filter(
    item => !reviewItems.some(question => question.parameter === item.parameter))]
  const testOnly=!readiness.data?.fixture && versions.some(v=>v.id===pilot.data?.input_version && v.test_fixture)
  const summary=savedAnswers.data?.summary
  const draft=usePortalQuery<{revision:number;data:Record<string,string|number>}>(pilot.data?.input_version?base+'/calculations/experiment-draft?version_id='+pilot.data.input_version:null,onError)
  const applyKey=useRef({payload:'',key:''})
  async function recalculate(){
    if(!draft.data||!savedAnswers.data||!pilot.data||busy)return
    const input={version_id:pilot.data.input_version,draft_revision:draft.data.revision,answer_revision:savedAnswers.data.revision,accepted:true}
    const payload=JSON.stringify(input)
    if(applyKey.current.payload!==payload)applyKey.current={payload,key:uuidV4()}
    setBusy(true);setFailed(false)
    try{
      const data=await api<{version_id:string}>(base+'/calculations/experiments/automatic-scenarios','POST',input,applyKey.current.key)
      setNotice('Уточнения применены. Прежние результаты сохранены.')
      await onCalculated(data.version_id)
    }catch(error){onError(error);setFailed(true);setNotice('Не удалось подтвердить пересчёт. Проверьте описание, закреплённые поля и диапазоны.')}
    finally{setBusy(false)}
  }
  const dirtyAnswers = Object.keys(answers).length > 0
  async function saveAnswers(event: React.FormEvent) {
    event.preventDefault()
    if (busy || !answerPath || !savedAnswers.data) return
    const data = { ...savedAnswers.data.data }
    for (const [parameter, value] of Object.entries(answers)) {
      if (ignored.includes(parameter)) continue
      if (value.trim()) data[parameter] = value.trim()
      else delete data[parameter]
    }
    setNotice(''); setFailed(false); setBusy(true)
    try {
      await api(answerPath, 'PUT', { revision: savedAnswers.data.revision, answers: data })
      savedAnswers.refresh(); setAnswers({})
      setNotice('Ответы сохранены.')
    } catch { setNotice('Не удалось сохранить ответы.'); setFailed(true) }
    finally { setBusy(false) }
  }
  async function launchPilot() {
    if (busy) return
    const payload = base + '/workflows/assistant-start'
    if (token.current?.payload !== payload + inputVersion) token.current = { payload: payload + inputVersion, key: uuidV4() }
    setBusy(true); setFailed(false); setNotice('')
    try {
      const job = await api<{ id: string }>(payload, 'POST', { input_version: inputVersion || null }, token.current.key)
      setHistoryId(''); setAnswers({}); setIgnored([]); setPilotId(job.id); token.current = null; pilot.refresh(); history.refresh(); onPrepared()
    } catch (error) {
      onError(error); setFailed(true); setNotice('Не удалось запустить анализ проекта.')
    } finally { setBusy(false) }
  }
  async function saveConsent(estimate: Quote) {
    if (!requested || !estimate.consent_available || busy) return
    const params = new URLSearchParams(requested.split('?')[1])
    const body = {
      name: params.get('name'), version: Number(params.get('version')),
      input_version: params.get('input_version'), scenario_id: params.get('scenario_id'),
      configuration: estimate.configuration, upper_rub: estimate.upper_rub, accepted: true,
    }
    const payload = JSON.stringify(body)
    if (token.current?.payload !== payload) token.current = { payload, key: uuidV4() }
    setBusy(true); setFailed(false); setNotice('')
    try {
      await api(base + '/workflows/assistant-consent', 'POST', body, token.current.key)
      setNotice('Согласие сохранено. Для начала анализа нужно разрешение владельца.')
      onPrepared()
    } catch (error) {
      onError(error)
      setFailed(true); setNotice(error instanceof Error ? error.message : 'Не удалось сохранить согласие.')
    } finally { setBusy(false) }
  }
  return <section className="product-ai-grid">
    <article className="panel product-conversation">
      <div className="product-conversation-head"><span className="product-ai-icon"><Sparkles size={21} /></span><div>
        <h2>Анализ описания</h2></div>
        {!!history.data?.length && <label className="product-select">История анализа
          <select value={latest ?? ''} onChange={event => { if (dirtyAnswers && !window.confirm('Перейти без сохранения ответов?')) return; setHistoryId(event.target.value); setAnswers({}); setIgnored([]) }}>
            {history.data.map((job, index) => <option key={job.id} value={job.id}>Анализ {history.data!.length - index}</option>)}
          </select>
        </label>}
      </div>
      <div className="product-thread">
        <p><strong>{analyzed.data?.name ?? 'Сохранённое описание'}</strong> · {(analyzed.data?.description || description).replaceAll('**','').slice(0,125)}…</p>
        <div className="product-message assistant"><strong><Sparkles size={16} /> Помощник</strong>
          <p role="status">{pilot.data ? activePilot(pilot.data) ? 'Анализ выполняется' :
            pilot.data.state === 'SUCCEEDED' ? 'Анализ проекта готов' : 'Не удалось выполнить анализ' :
            'Здесь можно уточнить детали продукта. Этот шаг необязателен.'}</p>
          {output.data?.some(item => item.result?.provider_response_id === 'test-browser-intake') &&
            <p>Проверочный анализ с тестовым ответом.</p>}
          {output.data && <p>{questions.length ? `Вопросов по исходным данным: ${questions.length}.` :
            'Помощник не выделил дополнительных вопросов в пределах анализа.'}</p>}
        </div>
      </div>
      {!archived && <div className="portal-form product-composer">
        
        <div className="portal-actions">
          <button type="button" className="button primary"
            disabled={!readiness.data?.live_launch_allowed || busy || dirtyAnswers || !description.trim() || Boolean(pilot.data && activePilot(pilot.data))}
            onClick={() => void launchPilot()}><Sparkles size={16} />Запустить AI-помощника</button>
        </div>

        {readiness.data?.live_launch_allowed && <small>Запуск отправляет сохранённое описание на платный анализ.</small>}
      </div>}
      {notice && <p role={failed ? 'alert' : 'status'}>{notice}</p>}
      {readiness.loading && <p role="status">Проверяем доступность анализа…</p>}
      {readiness.error && <p role="alert">Не удалось проверить доступность анализа.</p>}
      {(pilot.error || output.error) && <p role="alert">Не удалось загрузить результат. Откройте помощника повторно.</p>}
    </article>
    <aside className="panel product-questions">
      <h2><MessageSquare size={19} /> Вопросы о недостающих данных</h2>
      {!displayQuestions.length && <p>{output.data ? 'Дополнительных вопросов нет.' : 'Вопросы появятся после анализа проекта.'}</p>}
      {savedAnswers.data && <p>Сохранено ответов · {Object.keys(savedAnswers.data.data).length} из {displayQuestions.length}. Для расчёта введите целое число без единиц. Неизвестные значения можно пропустить.</p>}
      {savedAnswers.error && <p role="alert">Не удалось загрузить сохранённые ответы.</p>}
      {!!displayQuestions.length && <form className="portal-form" data-unsaved={dirtyAnswers || undefined} onSubmit={saveAnswers}>
        {displayQuestions.map(item => <article key={item.parameter} className="product-question">
          {observations.filter(found => found.parameter === item.parameter).map(found => <div key={found.parameter}>
            <strong>В описании указано {found.value}</strong>
            <p>Источник — сохранённое описание</p>
            <blockquote>{found.quote}</blockquote>
            {!archived && <button type="button" className="portal-link"
              disabled={busy || !savedAnswers.data || ignored.includes(item.parameter)}
              onClick={() => setAnswers(current => ({ ...current, [item.parameter]: found.value }))}>
              Использовать как ответ
            </button>}
          </div>)}
          <label>{item.question}
            <small>{item.unit} · {savedAnswers.data?.data[item.parameter] ? 'Из ваших ответов' : 'Требует уточнения'}</small>
            <input maxLength={160} value={answers[item.parameter] ?? savedAnswers.data?.data[item.parameter] ?? ''} disabled={testOnly || archived || busy || !savedAnswers.data || ignored.includes(item.parameter)}
              placeholder="Значение или не знаю" onChange={event => setAnswers(current => ({ ...current, [item.parameter]: event.target.value }))} />
          </label>
          <small>{item.parameter==='launch_month'?'Определяет начало выручки.':['buyers','devices','sales_volume','cac'].includes(item.parameter)?'Уточняет объём или расходы на разовую продажу.':'Контекст для анализа, без автоматической замены формул.'}</small>
          {item.suggestion && <p>Оценка · {item.suggestion.replace(/[.]$/, '')}. Не применяется без вашего подтверждения.</p>}
          {!archived && <button type="button" className="portal-link" onClick={()=>setAnswers(current=>({...current,[item.parameter]:'не знаю'}))}>Не знаю</button>}
          {!archived && <button type="button" className="portal-link" onClick={() => setIgnored(current =>
            current.includes(item.parameter) ? current.filter(key => key !== item.parameter) : [...current, item.parameter])}>
            {ignored.includes(item.parameter) ? 'Вернуть вопрос' : 'Пропустить'}
          </button>}
        </article>)}
        {!archived && <button className="button secondary" disabled={testOnly || busy || !savedAnswers.data || !displayQuestions.some(item =>
          Object.hasOwn(answers, item.parameter) && !ignored.includes(item.parameter))}>Сохранить ответы</button>}
        {dirtyAnswers && <small role="status">Есть несохранённые изменения</small>}
      </form>}
      {summary && savedAnswers.data && !!savedAnswers.data.revision && <>
        {testOnly&&<p>Исторический тестовый анализ. Для работы выберите текущую редакцию проекта.</p>}
        <h3>Что мы узнали</h3>
        <p>{summary.license_sale?'Разовая продажа · лицензия на устройство':'Единицу продажи нужно проверить'}, редакция ответов {savedAnswers.data.revision}</p>
        {savedAnswers.data.questions.map(q=><p key={q.parameter}>{q.question} · {savedAnswers.data?.data[q.parameter]}</p>)}
        <h3>Что изменится</h3>
        {Object.entries(summary.changes).map(([k,v])=><p key={k}>{fields[k]} · {draft.data?.data[k]??'исходное значение'} → {v.toLocaleString('ru-RU')}</p>)}
        {!Object.keys(summary.changes).length&&<p>Нет однозначного соответствия финансовым входам. Ответы сохранены для анализа.</p>}
        {[...new Set([...summary.notes,...summary.errors])].map(s=><p key={s}>{s}</p>)}
        <p>До пересчёта прежние отчёты отражают данные на момент запуска. Прочие входы останутся предварительными.</p>
        {!archived&&<button className="button primary" disabled={testOnly||busy||dirtyAnswers||!draft.data||savedAnswers.loading||!!summary.errors.length||!Object.keys(summary.changes).length} onClick={()=>void recalculate()}>Применить данные и пересчитать модель</button>}
        {!!savedAnswers.data.history.length&&<details><summary>Предыдущие ответы</summary>{savedAnswers.data.history.map(h=><p key={h.revision}>Редакция {h.revision} · {Object.entries(h.data).map(([key,v])=>(displayQuestions.find(q=>q.parameter===key)?.question??'Ответ')+' '+v).join(' · ')}</p>)}</details>}
      </>}
      <button className="portal-link" onClick={onParameters}>Открыть параметры бизнеса</button>
    </aside>
    {canDiagnose && readiness.data && !readiness.data.live_launch_allowed && <details className="product-context product-ai-preflight">
      <summary>Доступность анализа и согласие на запуск</summary>
      <p role="status">Платный анализ пока недоступен.</p>
      {graph && version ? <form className="portal-form" onSubmit={event => {
        event.preventDefault()
        const query = new URLSearchParams({ name: graph.name, version: String(graph.version), input_version: version, details: 'true' })
        if (scenario) query.set('scenario_id', scenario)
        setRequested(base + '/workflows/assistant-preflight?' + query)
        quote.refresh()
      }}>
        <label>Сохранённый процесс<select value={graph.name} onChange={event => { setGraph(event.target.value); setRequested('') }}>
          {definitions.data?.map((item, index) => <option key={item.name} value={item.name}>Процесс {index + 1}</option>)}
        </select></label>
        
        <label>Сценарий<select value={scenario} onChange={event => { setScenario(event.target.value); setRequested('') }}>
          <option value="">Базовый</option>{scenarios.data?.scenarios.map(item =>
            <option key={item.scenario_id} value={item.scenario_id}>{item.name}</option>)}
        </select></label>
        <button className="button secondary">Оценить стоимость запуска</button>
      </form> : <p>Для оценки нужен сохранённый анализ.</p>}
      {quote.loading && <p role="status">Проверяем сохранённую конфигурацию…</p>}
      {quote.error && <p role="alert">{quote.error.message}</p>}
      {quote.data && <>
        <p>Верхняя оценка: {quote.data.upper_rub == null ? 'не установлена' : quote.data.upper_rub + ' ₽'}.
          {quote.data.hard_limits_fit ? ' Базовые лимиты соблюдены.' : ' Допуск по лимитам не подтверждён.'}</p>
        <p>Помощник может получить описание проекта и данные источников, указанных в процессе.</p>
        <p>Лимит процесса: {quote.data.task_budget_rub} ₽. </p>
        <ul>{quote.data.roles.map((item,index) => <li key={item.step}>Этап {index+1} · {checks[item.state] ?? 'Недоступно'}
          {item.upper_rub && ` · до ${item.upper_rub} ₽`}</li>)}</ul>
        <form key={requested} className="portal-form" onSubmit={event => {
          event.preventDefault()
          if (quote.data) void saveConsent(quote.data)
        }}>
          <button className="button secondary" disabled={archived || busy || quote.loading || !quote.data.consent_available}>
            Сохранить согласие</button>
        </form>
      </>}
    </details>}
  </section>
}
