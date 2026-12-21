import { uuidV4 } from './lib/uuid'
import {completion,computed,confidence,progress,unavailable} from './lib/scenarioStatus'
import { customerText } from './lib/customerText'
import {metric as showMetric} from './lib/metrics'
import { ProductNotice } from './components/ProductFeedback'
import { parameterCategories } from './lib/iftpNavigation'
import { createPortal } from 'react-dom'
import { useRef, useState, useId, type FormEvent } from 'react'
import { ChartPanel } from './components/TerminalCharts'
import { SavedSeriesChart } from './components/IftpCharts'
import type { ScreenKey } from './lib/iftpNavigation'
import { api } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

import { originOf, originFilters, type Origin, type Filter } from './lib/parameterOrigin'
type Field = { key: string; group: string; label: string; unit: string; address: string; minimum: number; maximum: number; choices?: string[] | null; default?: number | string; integer?: boolean }
type Version = { test_fixture?:boolean; id: string; name: string; version_number: number }
type Job = { id: string; state: string; failure?: string | null; scenario_id: string | null; version_id: string }
type Metric = { value: number | null; error: string | null }
type Saved = { job: Job; draft_revision?: number | null; digest: string; assumptions: Record<string, number | string>; funding?: number | null; metrics: Record<string, Metric> | null
  provenance?: { address: string; unit: string; period: string; proposal: string } | null
  errors: { address: string; code: string }[] | null; periods: Record<string, number | string | null>[] }
type Trio = { assessment?:Parameters<typeof confidence>[0][number]["assessment"]; stale?:boolean;id: string; name: string; state: string; metrics: Record<string, Metric> | null }
type Comparison = Record<string, { delta: number | null; base_error: string | null; alternative_error: string | null }>
const labels: Record<string, string> = { NPV: 'NPV', XIRR: 'XIRR', PP: 'Окупаемость (мес.)',
  ROI: 'ROI', PI: 'PI', FCF: 'FCF' }
const monthly: [string, string][] = [['period', 'Месяц'], ['revenue', 'Выручка'], ['cost', 'Себестоимость'],
  ['marketing', 'Коммерческие расходы'], ['payroll_paid', 'Выплаты персоналу'], ['investment_paid', 'Инвестиционные платежи'],
  ['profit', 'Чистая прибыль'], ['cash', 'Денежный поток без финансирования']]
const statementSections: [string, [string, string][]][] = [
  ['Отчёт о финансовых результатах', [['revenue', 'Выручка'], ['cost', 'Себестоимость'], ['marketing', 'Коммерческие расходы'],
    ['interest', 'Проценты к уплате'], ['pre_tax', 'Прибыль до налога'], ['tax', 'Налог на прибыль'], ['profit', 'Чистая прибыль']]],
  ['Отчёт о движении денежных средств', [['operating_receipts', 'Текущие поступления'], ['operating_payments', 'Текущие платежи'],
    ['payroll_paid', 'Выплаты персоналу'], ['investment_receipts', 'Инвестиционные поступления'], ['investment_paid', 'Инвестиционные платежи'],
    ['funding_receipts', 'Поступления от финансирования'], ['funding_payments', 'Платежи по финансированию'],
    ['net_cash', 'Сальдо за период'], ['cumulative_cash', 'Накопленное сальдо'], ['cash', 'Сальдо без финансирования']]],
]
const excelEpoch = Date.UTC(1899, 11, 30)
const dayMs = 86400000
function dateInput(value: number | string | undefined) {
  return typeof value === 'number' ? new Date(excelEpoch + value * dayMs).toISOString().slice(0, 10) : undefined
}
const inputCategories: Record<string, (typeof parameterCategories)[number]> = {
  'Общие параметры': parameterCategories[0], 'Инвестиции и оборудование': parameterCategories[1],
  'Персонал и зарплаты': parameterCategories[2], 'Продажи и выручка': parameterCategories[3],
  'Финансирование и налоги': parameterCategories[5],
  'Постоянные расходы': parameterCategories[4], 'Переменные расходы': parameterCategories[4],
}
const series: Partial<Record<ScreenKey, string[]>> = {
  plan: ['investment_paid'], team: ['payroll_paid'], commercial: ['revenue', 'cost', 'marketing'],
  statements: ['revenue', 'cost', 'marketing', 'payroll_paid', 'investment_paid', 'profit', 'cash'],
  overview: ['revenue', 'profit', 'cash'],
}
const activeTrio = (items: Trio[]) => items.some(item => ['WAITING', 'RUNNING'].includes(item.state))
const active = (saved: Saved) => ['WAITING', 'RUNNING'].includes(saved.job.state)
function display(value: number | string | null | undefined) {
  return value == null || value === '' ? 'Нет данных' : typeof value === 'number' ? value.toLocaleString('ru-RU', { maximumFractionDigits: 2 }) : value
}

export default function FinanceExperiment({ finish,calculated,base, archived, onError, jobs, refresh, refreshVersions, resultId, select, screen, editing, controls, version, scenario, onScopeChange, category }: {
  finish:()=>void;calculated:()=>void; base: string; versions: Version[]; archived: boolean; onError: (error: unknown) => void; jobs: Job[]
  refresh: () => void; refreshVersions: () => Promise<void>; resultId: string; select: (id: string) => void; screen: ScreenKey | null; editing: boolean; controls: HTMLDivElement | null; version: string | undefined; scenario: string
  category: (typeof parameterCategories)[number]
  onScopeChange: (version: string, scenario: string) => void
}) {
  const root = `${base}/calculations/experiments`
  const info = usePortalQuery<{ available: boolean; contract: string; fields: Field[] }>(root, onError)
  const prototype = info.data?.contract === 'prototype / IFTP baseline'
  const scenarios = usePortalQuery<{ scenarios: { scenario_id: string; name: string }[] }>(
    info.data?.available && version ? `${base}/versions/${version}` : null, onError)
  const [savedId, setSavedId] = useState('')
  const [invalidField, setInvalidField] = useState('')
  const [problem, setProblem] = useState('')
  const [pending, setPending] = useState(false)
  const [copy, setCopy] = useState<Record<string, string | number>>({})
  const [draftMessage, setDraftMessage] = useState('')
  const [formKey, setFormKey] = useState(0)
  const [comparison, setComparison] = useState<Comparison | null>(null)
  const [baseId, setBaseId] = useState('')
  const [altId, setAltId] = useState('')
  const idempotency = useRef<{ payload: string; key: string } | null>(null)
  const currentId = editing ? resultId || savedId : resultId
  const saved = usePortalQuery<Saved>(info.data?.available && currentId ? `${root}/${currentId}/saved` : null, onError, active)
  const onFailure = (error: unknown) => {
    onError(error)
    setProblem(error instanceof Error && 'status' in error && error.status===409?'Сохранённые параметры изменились. Скопируйте свои правки и заново откройте сценарий.':error instanceof Error ? error.message : 'Операция недоступна.')
  }
  const draftRoot = base + '/calculations/experiment-draft'
  const draftPath = version ? draftRoot + '?' + new URLSearchParams({
    version_id: version, ...(scenario ? { scenario_id: scenario } : {}),
  }) : null
  const draft = usePortalQuery<{ revision: number; data: Record<string, number | string>; test_fixture?:boolean; fixture_editable?:boolean; origins?: Record<string, Origin> }>(info.data?.available ? draftPath : null, onError)
  const formId=useId()
  const [filter,setFilter]=useState<Filter|'category'>('category')
  const [search,setSearch]=useState('')
  const [dirty, setDirty] = useState(false)
  function changeScope(nextVersion: string, nextScenario: string) {
    if (dirty && !window.confirm('Перейти без сохранения параметров?')) return
    setDirty(false); setCopy({}); setDraftMessage(''); setProblem(''); onScopeChange(nextVersion, nextScenario)
  }
  async function saveDraft(form: HTMLFormElement | null) {
    if (!form || !version || !info.data || !draft.data || pending) return
    const values = new FormData(form)
    const assumptions: Record<string, number | string> = {}
    for (const field of info.data.fields) {
      const raw = values.get(field.key)
      if (raw === '' || raw === null) {
        if (!prototype) continue
        setInvalidField(field.key); setProblem(`Заполните поле «${field.label}».`); return
      }
      const value = field.choices ? String(raw) : field.unit === "дата Excel" ?
        (Date.parse(String(raw) + "T00:00:00Z") - excelEpoch) / dayMs : Number(raw)
      const valid = typeof value === 'string' ? field.choices?.includes(value) :
        Number.isFinite(value) && (prototype && !field.integer || Number.isInteger(value)) &&
        value >= field.minimum && value <= field.maximum
      if (!valid) {
        setInvalidField(field.key)
        setProblem(`Проверьте поле «${field.label}» · ${field.unit}, от ${field.minimum.toLocaleString("ru-RU")} до ${field.maximum.toLocaleString("ru-RU")}.`)
        return
      }
      assumptions[field.key] = value
    }
    if(Number(assumptions['P-1-H5'])>Number(assumptions['P-1-H4'])){
      setInvalidField('P-1-H5');setProblem('Месяц запуска продаж не может быть позже последнего месяца проекта. Проверьте общие параметры.');return
    }
    setPending(true); setProblem(''); setDraftMessage('')
    try {
      await api(draftRoot, 'PUT', { version_id: version, scenario_id: scenario || null,
        revision: draft.data.revision, assumptions, ...(prototype ? { locked: values.getAll('locked') } : {}) })
      setDirty(false); setCopy({}); setDraftMessage('Сохранено'); draft.refresh();trio.refresh()
    } catch (error) { onFailure(error) } finally { setPending(false) }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!version || !info.data || pending || dirty || !draft.data || (!prototype && !draft.data.revision)) return
    const invalid = !prototype && info.data.fields.find(field => draft.data?.data[field.key] === undefined)
    if (invalid) {
      setInvalidField(invalid.key)
      setProblem(`Заполните и сохраните поле «${invalid.label}» в разделе «${invalid.group}».`)
      return
    }
    const input = {
      version_id: version,
      scenario_id: scenario || null,
      draft_revision: draft.data.revision,
    }
    const payload = JSON.stringify(input)
    if (idempotency.current?.payload !== payload) idempotency.current = { payload, key: uuidV4() }
    setPending(true); setProblem('')
    try {
      const job = await api<{ id: string }>(prototype ? base + '/calculations' : root + '/from-draft', 'POST', input, idempotency.current.key)
      idempotency.current = null
      setSavedId(job.id); select(job.id); refresh()
    } catch (error) { onFailure(error) } finally { setPending(false) }
  }
  const trioPath = root + '/three-scenarios'
  const trio = usePortalQuery<Trio[]>(prototype && version && screen === 'overview'
    ? trioPath + '?' + new URLSearchParams({ version_id: version }) : null,
    onError, activeTrio)
  const trioKey = useRef<{ payload: string; key: string } | null>(null)
  async function launchTrio(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!version || !draft.data || pending || dirty) return
    const values = new FormData(event.currentTarget)
    const input = {
      version_id: version, draft_revision: draft.data.revision, parameter: values.get('parameter'),
      sales: ['low', 'middle', 'high'].map(key => Number(values.get(key))),
    }
    const payload = JSON.stringify(input)
    if (trioKey.current?.payload !== payload) trioKey.current = { payload, key: uuidV4() }
    setPending(true); setProblem('')
    try {
      const result = await api<{ version_id: string }>(trioPath, 'POST', input, trioKey.current.key)
      await refreshVersions()
      onScopeChange(result.version_id, 'auto');calculated()
      trioKey.current = null
      refresh()
    } catch (error) { onFailure(error) } finally { setPending(false) }
  }
  async function launchAutomatic() {
    if (!version || !draft.data || pending || dirty) return

    const input = { version_id: version, draft_revision: draft.data.revision,scenario_id:scenario||null, accepted: true }
    const payload = JSON.stringify(input)
    if (trioKey.current?.payload !== payload) trioKey.current = { payload, key: uuidV4() }
    setPending(true); setProblem('')
    try {
      const result = await api<{ version_id: string }>(root + '/automatic-scenarios', 'POST', input, trioKey.current.key)
      await refreshVersions()
      onScopeChange(result.version_id, 'auto');calculated()
      trioKey.current = null
      refresh()
    } catch (error) { onFailure(error) } finally { setPending(false) }
  }
  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setProblem(''); setComparison(null)
    try { setComparison(await api<Comparison>(root + '/compare', 'POST', { base: baseId, alternative: altId })) }
    catch (error) { onFailure(error) }
  }
  if (!info.data?.available) return null
  const fixture = Boolean(draft.data?.test_fixture)
  const readOnly = fixture && !draft.data?.fixture_editable
  const origin=(f:Field)=>originOf(draft.data?.origins?.[f.key],fixture,(draft.data?.data[f.key]??f.default)===f.default)
  const matches=(f:Field)=>{
    const group=origin(f).group
    return (filter==='category'||filter==='all'||(filter==='review'?group!=='mine':group===filter))&&
      (!search.trim()||f.label.toLowerCase().includes(search.trim().toLowerCase()))
  }
  const count=(group:string)=>info.data?.fields.filter(f=>origin(f).group===group).length??0
  const changed=info.data.fields.filter(f=>(draft.data?.data[f.key]??f.default)!==f.default)
  const groups = [...new Set(info.data.fields.map(field => field.group))]
  const record = saved.data
  const lines = screen ? series[screen] ?? [] : []
  const columns = monthly.filter(([key]) => key === 'period' || lines.includes(key))
  const completed = jobs.filter(j => ['PARTIAL', 'SUCCEEDED'].includes(j.state) && j.version_id === version)
  return <section className="panel product-calculation"><div className="panel-head"><h3>{prototype ? "Параметры расчёта" : "Пример расчёта"}</h3></div>
    <p>{prototype ? "Если вы не указали значение, используем допущение из исходной модели. Проверьте его перед принятием решений." : "Значения приведены для примера."}</p>
    {readOnly&&<ProductNotice tone="warning">Тестовый пример доступен только для чтения.</ProductNotice>}
    {editing&&prototype&&draft.data&&<section className="origin-summary">
      <strong>Ваши данные · {count('mine')} из {info.data.fields.length}</strong>
      <p>Предложено AI · {count('ai')} · Исходные допущения · {count('template')} · Сценарные · {count('scenario')} {fixture&&' · тестовые '+count('test')}</p>
      <small>Показаны сохранённые значения. Пропуски заполнены исходными допущениями. Закрепление защищает поле от замены.</small>
      <div role="group" aria-label="Источник параметров" className="origin-filters">
        {(Object.keys(originFilters) as Filter[]).map(k=><button type="button" className="button secondary" key={k} aria-pressed={filter===k} onClick={()=>setFilter(k)}>{originFilters[k]}</button>)}
        <button type="button" className="button secondary" aria-pressed={filter==='category'} onClick={()=>setFilter('category')}>Текущий раздел</button>
      </div>
    </section>}
    {editing&&<><details><summary>Изменено относительно исходной модели · {changed.length} из {info.data.fields.length}</summary>
    {changed.map(f=><p key={f.key}>{f.label} · {draft.data?.data[f.key]?.toLocaleString('ru-RU')} {f.unit}</p>)}</details>
    <label>Поиск параметра<input type="search" value={search} placeholder="Например, сервер" onChange={e=>setSearch(e.target.value)}/></label>{!info.data.fields.some(matches)&&<p>Параметр не найден. Попробуйте другое название.</p>}</>}
    {prototype&&!readOnly&&!archived&&draft.data&&version&&(editing||screen==='overview')&&<div className="portal-actions">
      {editing&&<button className="button secondary" disabled={!dirty||pending} onClick={()=>void saveDraft(document.getElementById(formId) as HTMLFormElement)}>Сохранить изменения</button>}
      {editing&&<span role="status">{dirty?'Есть несохранённые изменения':draftMessage||'Данные загружены'}</span>}
      <button className="button primary" disabled={pending||dirty||draft.loading||!!trio.data?.some(i=>['WAITING','RUNNING'].includes(i.state))} onClick={launchAutomatic}>Рассчитать финансовую модель</button>
      {!editing&&trio.data?.length===3&&trio.data.every(i=>i.metrics&&!i.stale)&&<button className="button secondary" onClick={finish}>Получить результат →</button>}
      <small>Три сценария на основе выбранных данных. Закреплённые значения сохраняются.</small>
    </div>}
    {problem && <ProductNotice tone="error">{problem}</ProductNotice>}
    {controls && version && createPortal(<>
      <label>Сценарий<select aria-label="Сценарий расчёта" value={scenario} onChange={event => {
        changeScope(version, event.target.value)
      }}><option value="">Исходные параметры</option>{scenarios.data?.scenarios.map(item => <option key={item.scenario_id} value={item.scenario_id}>{item.name}</option>)}</select></label>
    </>, controls)}
    {!version && <p>Для первого расчёта откройте «Подготовка данных».</p>}
    {editing && draft.loading && <ProductNotice tone="working">Загружаем сохранённые значения…</ProductNotice>}
    {editing && draft.error && <ProductNotice tone="error">Не удалось загрузить сохранённые параметры.</ProductNotice>}
    {!archived && version && draft.data && <form id={formId} className="portal-form" hidden={!editing || !screen} onSubmit={submit} noValidate
      data-unsaved={dirty || undefined} onChange={() => { setDirty(true); setDraftMessage(''); setInvalidField(''); setProblem('') }}
      key={`${draftPath}:${draft.data.revision}:${formKey}`}>
      {groups.map(group => <fieldset disabled={readOnly} key={group} hidden={search||filter!=='category'? !info.data?.fields.some(f=>f.group===group&&matches(f)):inputCategories[group] !== category}><legend>{group}</legend><div className="form-grid four">
        {info.data?.fields.filter(field => field.group === group).map(field => <div key={field.key} hidden={!matches(field)}><label className="field">
          <span>{field.label}{field.unit !== "дата Excel" && ` (${field.unit})`}</span>
          {field.choices ? <select name={field.key} defaultValue={copy[field.key] ?? draft.data?.data[field.key] ?? field.default}>
            {field.choices.map(choice => <option key={choice}>{choice}</option>)}
          </select> : field.unit === 'дата Excel' ? <input type="date" name={field.key}
            min={dateInput(field.minimum)} max={dateInput(field.maximum)}
            defaultValue={dateInput(copy[field.key] ?? draft.data?.data[field.key] ?? field.default)}
            aria-invalid={invalidField === field.key || undefined} aria-describedby={`bounds-${field.key}`} /> :
            <input name={field.key} type="number" step={prototype && !field.integer ? "any" : 1}
            min={field.minimum} max={field.maximum} defaultValue={copy[field.key] ?? draft.data?.data[field.key] ?? field.default}
            aria-invalid={invalidField === field.key || undefined} aria-describedby={`bounds-${field.key}`} />}
          <small id={`bounds-${field.key}`}>{field.choices ? "Режим налогообложения" : field.unit === "дата Excel" ? "Календарная дата начала проекта" : field.maximum===1e12?'От 0':`От ${field.minimum} до ${field.maximum}`}</small>
          <small className="input-origin" data-source={origin(field).group}>{origin(field).label}</small>
          {draft.data?.origins?.[field.key]?.rationale && <small>{customerText(draft.data.origins[field.key].rationale??'')}</small>}
        </label>
          {prototype && <div className="portal-actions">
            <label><input type="checkbox" name="locked" value={field.key}
              defaultChecked={draft.data?.origins?.[field.key]?.locked} /> Закрепить</label>
            <button type="button" className="portal-link" onClick={event => {
              const input = event.currentTarget.form?.elements.namedItem(field.key)
              if ((input instanceof HTMLInputElement || input instanceof HTMLSelectElement) && field.default != null) {
                input.value = field.unit === 'дата Excel' ? dateInput(field.default) ?? '' : String(field.default)
                setDirty(true); setDraftMessage(''); setInvalidField(''); setProblem('')
              }
            }}>Вернуть исходное</button>
          </div>}
        </div>)}
      </div></fieldset>)}
      {!prototype && <fieldset hidden={category !== parameterCategories[5]}><legend>Налоги и финансирование</legend><p>Используются закреплённые условия исходного набора. Изменение требует утверждения.</p></fieldset>}
      {!prototype&&<button type="button" className="button secondary" disabled={!dirty||pending} onClick={e=>void saveDraft(e.currentTarget.form)}>Сохранить изменения</button>}
      <fieldset disabled={readOnly} hidden={category !== parameterCategories[0]}><legend>Проверка заполнения и расчёт</legend><button className="button primary" disabled={pending || dirty || (!prototype && !draft.data.revision)}>
        {prototype ? "Пересчитать только этот сценарий" : "Рассчитать пример"}</button></fieldset>
    </form>}
    {record && <div>
      {draft.data&&record.assumptions&&info.data.fields.some(f=>(draft.data?.data[f.key]??f.default)!==(record.assumptions[f.key]??f.default))&&<ProductNotice tone="warning">Данные изменились. На экране предыдущий расчёт.</ProductNotice>}
      <p role="status">{record.funding !== undefined && prototype ? "Предварительный расчёт" : "Пример расчёта"} · {({ WAITING: 'в очереди', RUNNING: 'выполняется', FAILED: 'не завершён',
        PARTIAL: 'частичный результат', SUCCEEDED: 'готов' } as Record<string, string>)[record.job.state] ?? 'статус недоступен'}</p>
      {prototype && screen === 'funding' && <p>Показатель финансирования по модели: {record.funding == null ?
        'Нет значения' : record.funding.toLocaleString('ru-RU', { style: 'currency', currency: 'RUB' })}</p>}
      {prototype && screen === 'statements' && record.periods.length > 0 && statementSections.map(([title, rows]) =>
        <details key={title}><summary>{title}</summary><div className="portal-table-scroll" tabIndex={0} role="region" aria-label={title}>
          <table className="portal-table"><thead><tr><th scope="col">Месяц</th>{rows.map(([key, label]) => <th scope="col" key={key}>{label}, ₽</th>)}</tr></thead>
          <tbody>{record.periods.map(month => <tr key={month.period}><th scope="row">{month.period}</th>
            {rows.map(([key]) => <td key={key}>{display(month[key])}</td>)}</tr>)}</tbody></table>
        </div></details>)}
      {record.job.failure && <p role="alert">Расчёт завершился ошибкой. Проверьте параметры или выберите другой результат.</p>}
      {record.provenance?.unit && <details><summary>Подтверждённое допущение</summary>
        <p>Источник: подтверждённое предложение. Единица: {record.provenance.unit}.</p>
      </details>}
      {editing && <button className="button secondary" onClick={() => { setCopy(record.assumptions); setDirty(true); setDraftMessage(''); setFormKey(key => key + 1) }}>Скопировать значения в форму</button>}
      {!editing && record.periods.length > 0 && lines.length > 0 && <ChartPanel title="Динамика расчёта"
        subtitle="Показатели по месяцам" columns={columns.map(([, title]) => title)}
        rows={record.periods.map(month => columns.map(([key]) => display(month[key])))}>
        <SavedSeriesChart data={record.periods} columns={columns.slice(1)} />
      </ChartPanel>}
      {!!record.errors?.length && <p>Некоторые показатели недоступны для выбранных входов.</p>}
    </div>}
    {prototype && screen === 'overview' && !editing && <section>
      <h3>Сравнение сценариев</h3>
      {!!trio.data?.length&&<p>{progress(trio.data)} · {confidence(trio.data)}</p>}
      {trio.data?.some(s=>s.stale)&&<p role="status">Изменения сохранены. Сравнение ниже относится к предыдущим данным. Пересчитайте модель.</p>}
      <details><summary>Настроить чувствительность к продажам</summary>
      {!archived && version && draft.data && <form className="portal-toolbar" onSubmit={launchTrio}>
        <label>Позиция продаж<select name="parameter" required>
          {info.data.fields.filter(field => field.unit === 'шт./мес.').map(field =>
            <option key={field.key} value={field.key}>{field.label}</option>)}
        </select></label>
        {([['low', 'Пессимистичный'], ['middle', 'Базовый'], ['high', 'Оптимистичный']]).map(([key, title]) =>
          <label key={key}>{title}, шт./мес.<input name={key} type="number" min={0} step={1} required /></label>)}
        <button className="button primary" disabled={pending || dirty}>Сохранить и рассчитать</button>
      </form>}
      </details>
      {trio.data?.length === 3 && trio.data.every(item => item.metrics?.NPV?.value != null) &&
        (trio.data[0].metrics!.NPV.value! > trio.data[1].metrics!.NPV.value! ||
         trio.data[1].metrics!.NPV.value! > trio.data[2].metrics!.NPV.value!) &&
        <ProductNotice tone="warning">Названия описывают допущения сценариев. По результату расчёта NPV отличается от ожидаемого порядка. Проверьте стоимость инфраструктуры, маркетинг и продажи перед интерпретацией.</ProductNotice>}
      {!!trio.data?.length && <div className="portal-table-scroll" tabIndex={0} role="region" aria-label="Сравнение трёх сценариев">
        <table className="portal-table"><thead><tr><th scope="col">Показатель</th>
          {trio.data.map(item => <th key={item.id} scope="col">{item.name}</th>)}</tr></thead>
          <tbody><tr><th scope="row">Расчёт</th>{trio.data.map(item => <td key={item.id}>
            {completion(item)}
          </td>)}</tr>{Object.entries(labels).map(([metric, label]) => <tr key={metric}>
            <th scope="row">{label}</th>{trio.data?.map(item => <td key={item.id}>{computed(item)&&item.metrics?.[metric]?.value!=null?showMetric(metric,item.metrics[metric].value):unavailable(item,metric)}</td>)}
          </tr>)}</tbody></table>
      </div>}
    </section>}
    <details hidden={editing||screen!=='overview'}><summary>Сравнить отдельные расчёты</summary><form className="portal-toolbar" onSubmit={compare}>
      <label>Базовый расчёт для сравнения<select value={baseId} required onChange={event => setBaseId(event.target.value)}>
        <option value="">Выберите</option>{completed.filter(job => !job.scenario_id).map((job, index) => <option key={job.id} value={job.id}>Результат {index + 1}</option>)}
      </select></label>
      <label>Альтернатива для сравнения<select value={altId} required onChange={event => setAltId(event.target.value)}>
        <option value="">Выберите</option>{completed.filter(job => job.scenario_id).map((job, index) => <option key={job.id} value={job.id}>Результат {index + 1}</option>)}
      </select></label>
      <button className="button secondary">{prototype ? "Сравнить сценарии" : "Сравнить примеры"}</button>
    </form>
    {comparison && <dl className="portal-data">{Object.entries(comparison).map(([metric, value]) => <div key={metric}>
      <dt>Изменение {labels[metric] ?? metric}</dt><dd>{showMetric(metric,value.delta)} {(value.base_error || value.alternative_error) && ' · сравнение недоступно'}</dd>
    </div>)}</dl>}
    </details>
  </section>
}
