import {computed,completion,progress} from './lib/scenarioStatus'
import { useState } from 'react'
import { FileSpreadsheet } from 'lucide-react'
import AnalysisReport from './AnalysisReport'
import type { Report } from './ProjectAnalysis'
import { usePortalQuery } from './lib/usePortalQuery'
import { api } from './lib/portalApi'
import { metric, type Metrics } from './lib/metrics'

type Item = {
  sensitivity?:Record<string,number|null>
  pricing?:Record<string,number|null>
  clarification_revision?:string
  name: string
  id: string
  state: string
  scenario_id: string
  created_at: string
  metrics: Metrics
  inputs: Record<string, string | number>
  stale: boolean
}
type Field = { key: string; label: string; default: number | string; unit: string }
type Props = {
  base: string
  version: string
  name: string
  description: string
  onError: (e: unknown) => void
  open: () => void
  edit: () => void
}
const pending = (items: Item[]) => items.some((i) => ['WAITING', 'RUNNING'].includes(i.state))
export default function ModelResults({ base, version, name, description, onError, open, edit }: Props) {
  const path = base + '/calculations/experiments/three-scenarios?version_id=' + version
  const results = usePortalQuery<Item[]>(path, onError, pending)
  const catalog = usePortalQuery<{ fields: Field[] }>(base + '/calculations/experiments', onError)
  const runs = usePortalQuery<{ id: string; calculation_version?:string }[]>(base + '/workflows?name=project_analysis&limit=20', onError)
  const linkedRun = runs.data?.find(r=>r.calculation_version===version)
  const report = usePortalQuery<Report>(
    linkedRun ? base + '/workflows/project-analysis/' + linkedRun.id : null,
    onError,
  )
  const current = results.data?.find((i) => i.name === 'Базовый')
  const saved = usePortalQuery<{ periods: Record<string, number | null>[] }>(
    current?.metrics ? base + '/calculations/experiments/' + current.id + '/saved' : null,
    onError,
  )
  const inputs = usePortalQuery<{ test_fixture?:boolean; origins: Record<string, { source: string; locked?: boolean }> }>(
    current
      ? base + '/calculations/experiment-draft?version_id=' + version + '&scenario_id=' + current.scenario_id
      : null,
    onError,
  )
  const snapshot = usePortalQuery<{ name: string; description: string; version_number:number }>(
    base + '/versions/' + version,
    onError,
  )
  const [error, setError] = useState('')
  const items = results.data ?? []
  if (!results.data)
    return (
      <p role="status">
        {results.error ? 'Не удалось получить расчёты.' : 'Загружаем результаты сценариев…'}
      </p>
    )
  if (items.length && !items.some(s=>s.stale) && (items.length!==3 || items.some(s=>!computed(s))))
    return <section className="panel" role="status"><h2>{progress(items)}</h2>
      {['Пессимистичный','Базовый','Оптимистичный'].map(name=>{
        const item=items.find(r=>r.name===name)
        return <p key={name}>{name} · {item?completion(item):'Нет задания'} {item&&computed(item)?' · NPV '+metric('NPV',item.metrics.NPV?.value):''}</p>
      })}
      <p>{pending(items)?'Ожидаем оставшиеся расчёты.':'Готовые показатели сохранены. Для сравнения нужны три результата.'}</p>
      <button className="button secondary" onClick={open}>К расчёту</button></section>
  if (items.length !== 3 || items.some((s) => s.stale || !s.metrics))
    return (
      <section className="panel">
        <h2>
          {items.some((i) => i.stale)
            ? 'Данные изменились. Обновите расчёты'
            : 'Финансовая модель ещё не рассчитана'}
        </h2>
        <button className="button primary" onClick={open}>
          К расчёту
        </button>
      </section>
    )
  const main = items[1]
  const history = report.data
  const linked =
    history?.scenario_batch?.version_id === version &&
    history.scenario_batch.scenarios.length===items.length && history.scenario_batch.scenarios.every((s, i) => s.id === items[i]?.id) &&
    !history.stale
  const verified = linked ? history : undefined
  if (!catalog.data || !saved.data || !inputs.data || !snapshot.data || runs.loading || report.loading)
    return (
      <p role="status">
        {catalog.error || saved.error || inputs.error || snapshot.error
          ? 'Не удалось получить данные расчёта. Откройте раздел повторно.'
          : 'Собираем результаты…'}
      </p>
    )
  const assumptions = catalog.data.fields.flatMap((f) => {
    const value = main.inputs[f.key] ?? f.default
    const origin = inputs.data?.origins?.[f.key]
    if (value === f.default && !origin?.locked) return []
    const source =
      inputs.data?.test_fixture ? 'Тестовый расчёт' : origin?.source === 'excel' ? 'Исходное допущение' : origin?.source === 'ai_estimate'
        ? 'Оценка AI, проверьте'
        : origin?.source === 'industry' ? 'Годовой расход пользователя' : origin?.source === 'manual'
          ? 'Сохранено пользователем'
          : origin?.source === 'confirmed_ai'
            ? 'Подтверждено'
            : 'Допущение сценария'
    const formatted =
      f.unit === 'дата Excel'
        ? new Date((Number(value) - 25569) * 86400000).toLocaleDateString('ru-RU', { timeZone: 'UTC' })
        : typeof value === 'number'
          ? metric('', value) + ' ' + f.unit
          : value
    return [f.label + ' · ' + formatted + ' · ' + source + (origin?.locked ? ' · закреплено' : '')]
  })
  const periods = saved.data.periods
  const examples = periods.filter(
    (_, i) => i === 0 || i === periods.findIndex((r) => Number(r.revenue) > 0) || i === periods.length - 1,
  )
  const monthly = examples.map(
    (m) =>
      'Месяц ' +
      m.period +
      ' · выручка ' +
      metric('NPV', m.revenue) +
      ', себестоимость ' +
      metric('NPV', m.cost) +
      ', денежный поток без финансирования ' +
      metric('NPV', m.cash) +
      '.',
  )
  const data: Report = {
    project_name: snapshot.data.name,
    description: verified?.description ?? snapshot.data.description,
    monthly,
    created_at: verified?.created_at ?? items
      .map((i) => i.created_at)
      .sort()
      .at(-1)!,
    state: verified?.state ?? 'SUCCEEDED',
    research_state: verified?.research_state, diagnostics: verified?.diagnostics, origins: verified?.origins,
    version: verified?.version??snapshot.data.version_number,
    calculation_version_number: verified?snapshot.data.version_number:undefined,
    stale: false,
    summary: '',
    missing: [],
    document_titles: [],
    calculations: [],
    sections: verified?.sections ?? { commercial: { status: '', observations: [], proposals: [] } },
    review: verified?.review ?? { conclusions: [], issues: [], conflicts: [], next_actions: [] },
    investment: verified?.investment,
    test_fixture: inputs.data?.test_fixture || verified?.test_fixture || (history?.test_fixture && history.scenario_batch?.version_id===version),
    market_sources: verified?.market_sources ?? [],
    scenario_batch: { ...verified?.scenario_batch, version_id: version, scenarios: items.map((item,i)=>({...verified?.scenario_batch?.scenarios[i],...item})) },
    assumptions: verified?.assumptions ?? (assumptions.length ? assumptions : [
      'Базовые входы совпадают с исходными значениями книги. Объём продаж не подтверждён рынком. Сценарии показывают чувствительность модели.',
    ]),
  }
  async function excel(item: Item) {
    try {
      const current = await api<Item[]>(path)
      if (current.some((i) => i.stale) || !current.some((i) => i.id === item.id)) throw Error()
      const res = await fetch('/api/v1' + base + '/exports/excel-model?calculation_id=' + item.id, {
        cache: 'no-store',
      })
      if (!res.ok) throw Error()
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await res.blob())
      link.download = decodeURIComponent(
        res.headers.get('Content-Disposition')?.split("UTF-8''")[1] ?? 'Kontur.xlsx',
      )
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 30000)
    } catch {
      setError('Проверьте актуальность расчёта перед выгрузкой.')
      results.refresh()
    }
  }
  return (
    <div className="panel product-analysis">
      <h2>{snapshot.data.name}</h2>
      {data.test_fixture&&<p>Тестовая версия. Не используйте её показатели для инвестиционных решений.</p>}
      {(snapshot.data.name !== name || snapshot.data.description !== description) && (
        <p>Проект изменился после расчёта. Здесь сохранено описание на дату расчёта.</p>
      )}
      {main.clarification_revision && <p>Модель пересчитана по сохранённым уточнениям · редакция {main.clarification_revision}. Предыдущие расчёты доступны в истории версий.</p>}
      <div className="portal-actions">
        {items.map((i) => (
          <button key={i.id} className="button secondary" onClick={() => excel(i)}>
            <FileSpreadsheet size={16} /> Excel · {i.name}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {!verified && (
        <p>
          {history ? 'Выводы прошлого анализа не привязаны к этим расчётам.' : 'AI-анализ ещё не выполнен.'}{' '}
          Показаны расчёты и практические проверки допущений.
        </p>
      )}
      <button className="portal-link" onClick={edit}>
        Изменить исходные данные
      </button>
      <AnalysisReport
        key={main.id}
        data={data}
        base={base}
        validate={async () => {
          const fresh = await api<Item[]>(path)
          if (fresh.length !== items.length || fresh.some((s, i) => s.stale || s.id !== items[i].id || s.state !== items[i].state)) {
            results.refresh()
            throw Error()
          }
        }}
        open={open}
        onError={onError}
      />
    </div>
  )
}
