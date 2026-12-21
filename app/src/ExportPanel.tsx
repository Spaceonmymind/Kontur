import { Download, FileSpreadsheet } from 'lucide-react'
import { ProductNotice } from './components/ProductFeedback'
import { useState, type FormEvent } from 'react'
import { api } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type Version = { id: string; version_number: number; name: string }
type Options = { templates: { format: string; version: string; available: boolean }[] }
type Source = { calculations: { id: string; scenario_id: string | null; case: string; state: string }[]
  analyses: { id: string; calculation_id: string }[] }
type Export = { id: string; version_id: string; template: string; format: string; state: string; source_status: string
  created_at: string; sha256: string | null; warnings: string[]; error: string | null }
const status: Record<string, string> = { WAITING: 'В очереди', RUNNING: 'Готовится', READY: 'Готов', FAILED: 'Не удалось создать' }
const active = (jobs: Export[]) => jobs.some(job => job.state === 'WAITING' || job.state === 'RUNNING')

export default function ExportPanel({ base, versions, archived, onError }: {
  base: string; versions: Version[]; archived: boolean; onError: (error: unknown) => void
}) {
  const root = `${base}/exports`
  const templates = usePortalQuery<Options>(`${root}/templates`, onError)
  const enabled = templates.data?.templates.some(template => template.available)
  const [pickedVersion, setVersion] = useState('')
  const version = versions.find(item => item.id === pickedVersion)?.id ?? versions[0]?.id
  const scenarioNames = usePortalQuery<{ scenarios: { scenario_id: string; name: string }[] }>(
    enabled && version ? `${base}/versions/${version}` : null, onError)
  const source = usePortalQuery<Source>(enabled && version ? `${root}/inputs?version_id=${version}` : null, onError)
  const [calculation, setCalculation] = useState('')
  const calc = source.data?.calculations.find(item => item.id === calculation) ?? source.data?.calculations[0]
  const [offset, setOffset] = useState(0)
  const history = usePortalQuery<Export[]>(enabled ? `${root}?offset=${offset}` : null, onError, active)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  async function downloadTemplate() {
    setError(''); setMessage('')
    try {
      const file = await fetch(`/api/v1${root}/excel-template`, { credentials: 'same-origin', cache: 'no-store' })
      if (!file.ok) throw new Error('Шаблон Excel недоступен.')
      const url = URL.createObjectURL(await file.blob())
      const link = document.createElement('a')
      link.href = url; link.download = 'Kontur-template.xlsx'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch { setError('Не удалось скачать шаблон финансовой модели Excel.') }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!calc || !version) return
    const values = new FormData(event.currentTarget)
    setBusy(true); setMessage(''); setError('')
    try {
      const job = await api<Export>(root, 'POST', { version_id: version, calculation_id: calc.id,
        format: values.get('format'), analysis_id: values.get('analysis') || null })
      setMessage(job.state === 'READY' ? 'Готовый экспорт уже есть в истории.' : 'Отчёт добавлен в очередь.')
      setOffset(0); history.refresh()
    } catch (reason) {
      onError(reason); setError(reason instanceof Error ? reason.message : 'Экспорт недоступен.')
    } finally { setBusy(false) }
  }
  return <section><h3 className="product-panel-title"><Download size={18} aria-hidden="true" />Экспорт</h3>
    <p>Рассчитанные книги с показателями проекта — в разделе «Результат». Выберите Excel с названием сценария.</p>
    <details><summary>Исходный шаблон без данных проекта</summary>
    <div className="portal-actions"><button type="button" className="button secondary" onClick={() => void downloadTemplate()}><FileSpreadsheet size={16} aria-hidden="true" />Скачать шаблон финансовой модели Excel</button></div>
    <p>Пустой шаблон содержит исходные формулы и настройки. Значения проекта в него не подставляются.</p></details>
    <p>Аналитический отчёт и Excel с вашими значениями доступны в разделе «Результат».</p><details><summary>Дополнительные выгрузки для проверки</summary>
    <p>Отчёт содержит показатели и графики сохранённого расчёта.</p>
    {templates.data && !enabled && <p>Экспорт финансовых результатов сейчас недоступен для этого проекта.</p>}
    {(templates.loading || source.loading || history.loading) && <ProductNotice tone="working">Загрузка экспорта…</ProductNotice>}
    {(error || templates.error || source.error || history.error) && <p role="alert" className="portal-error">
      {error || templates.error?.message || source.error?.message || history.error?.message}</p>}
    {enabled && !archived && version && <form className="portal-form" onSubmit={submit}>
      <label>Версия для экспорта<select aria-label="Версия для экспорта" value={version} onChange={event => { setVersion(event.target.value); setCalculation('') }}>
        {versions.map(item => <option key={item.id} value={item.id}>{item.version_number} · {item.name}</option>)}</select></label>
      <label>Расчёт и сценарий<select aria-label="Расчёт и сценарий" value={calc?.id ?? ''} disabled={!calc} onChange={event => setCalculation(event.target.value)}>
        {!calc && <option value="">Нет завершённых расчётов</option>}
        {source.data?.calculations.map((item, index) => <option key={item.id} value={item.id}>
          Расчёт {index + 1} · {scenarioNames.data?.scenarios.find(scenario => scenario.scenario_id === item.scenario_id)?.name ?? (item.scenario_id ? 'Альтернатива' : 'Базовый')}</option>)}</select></label>
      <label>Инвестиционная аналитика<select key={calc?.id} name="analysis">
        <option value="">Только расчёт</option>{source.data?.analyses.filter(item => item.calculation_id === calc?.id)
          .map((item, index) => <option key={item.id} value={item.id}>Отчёт {index + 1}</option>)}</select></label>
      <label>Формат<select aria-label="Формат" name="format">
        {templates.data?.templates.filter(item => item.available).map(item => <option key={item.format} value={item.format}>
          {item.format === 'xlsx' ? 'Финансовый отчёт Excel' : item.format.toUpperCase()}</option>)}</select></label>
      {calc?.case === 'iftp_prototype_v1' && <a className="button secondary"
        href={`/api/v1${root}/excel-model?calculation_id=${calc.id}`}>Скачать персонализированную модель Excel</a>}
      <button className="button primary" disabled={!calc || busy}>Создать экспорт</button>
    </form>}
    {message && <ProductNotice tone="success">{message}</ProductNotice>}
    {enabled && <><h4>История экспорта</h4>{history.data?.length === 0 && <p>Экспортов пока нет.</p>}
      <ul>{history.data?.map(job => <li key={job.id} className="portal-detail">
        <strong>{job.format.toUpperCase()} · {status[job.state] ?? 'Статус недоступен'}</strong> · {new Date(job.created_at).toLocaleString('ru-RU')}
        {job.error && <p role="alert">Не удалось подготовить файл. Выберите сохранённый расчёт и попробуйте снова.</p>}
        {job.state === 'READY' && <p><a href={`/api/v1${root}/${job.id}/file`}>Скачать {job.format.toUpperCase()}</a></p>}

      </li>)}</ul>
      <div className="portal-actions">
        <button className="button secondary" disabled={!offset} onClick={() => setOffset(offset - 25)}>Назад</button>
        <button className="button secondary" disabled={history.data?.length !== 25} onClick={() => setOffset(offset + 25)}>Далее</button>
      </div></>}
  </details></section>
}
