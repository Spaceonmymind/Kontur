import { useState, type FormEvent, type ReactNode } from 'react'
import { api } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type ErrorHandler = (error: unknown) => void
type User = { id: string; email: string; role: string; is_active: boolean }
type Role = { id: string; label: string; execution: string
  prompts: { id: string; version: number; declared_version: string; active: boolean }[]
  last_failure: { status: string; http_status: number | null; created_at: string } | null }
type Config = { name: string; version: number; body: unknown; audit_object_id: string }
type Observation = {
  checked_at: string
  services: { service: string; status: string; version: string | null; signal: string }[]
  queues: { name: string; waiting: number; started: number; failed: number; workers: number }[]
}
type Ledger = { attempts: number; reserved_or_charged_rub: string; unknown: number
  unknown_reserved_rub: string; confirmed_rub: string; running_reserved_rub: string }

const sections = ['Обзор системы', 'Пользователи', 'AI-модели и маршрутизация', 'Промпты и агентные роли',
  'Лимиты и бюджеты', 'Очереди и задания', 'Журналы и аудит', 'Состояние сервисов'] as const
const pageSize = 25

function Table({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  if (!rows.length) return <p>Данных нет.</p>
  return <div className="portal-table-scroll" tabIndex={0} role="region" aria-label="Таблица результатов">
    <table className="portal-table"><thead><tr>{headers.map(header => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
    </table>
  </div>
}

function Feedback({ loading, error }: { loading: boolean; error?: Error }) {
  return <>{loading && <p role="status">Загрузка…</p>}{error && <p role="alert" className="portal-error">{error.message}</p>}</>
}

function Field({ name, label, options }: { name: string; label: string; options?: string[] }) {
  return options ? <label>{label}<select name={name}><option value="">Все</option>{options.map(value => <option key={value}>{value}</option>)}</select></label>
    : <label>{label}<input name={name} /></label>
}

function Listing<T>({ path, onError, filters, render }: {
  path: string; onError: ErrorHandler; filters?: ReactNode
  render: (rows: T[], refresh: () => void) => ReactNode
}) {
  const [offset, setOffset] = useState(0)
  const [query, setQuery] = useState('')
  const separator = path.includes('?') ? '&' : '?'
  const state = usePortalQuery<T[]>(`${path}${separator}limit=${pageSize}&limit_count=${pageSize}&offset=${offset}&${query}`, onError)
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const params = new URLSearchParams()
    for (const [key, value] of new FormData(event.currentTarget)) {
      if (typeof value === 'string' && value.trim()) {
        params.set(key, key === 'since' || key === 'until' ? `${value}T00:00:00Z` : value.trim())
      }
    }
    setOffset(0); setQuery(params.toString())
  }
  return <>{filters && <form className="portal-toolbar" onSubmit={apply}>{filters}
    <button className="button secondary">Применить фильтры</button></form>}
    <Feedback {...state} />
    {state.data && render(state.data, state.refresh)}
    <div className="portal-actions">
      <button className="button secondary" onClick={state.refresh}>Обновить</button>
      <button className="button secondary" disabled={!offset || state.loading} onClick={() => setOffset(offset - pageSize)}>Назад</button>
      <button className="button secondary" disabled={state.data?.length !== pageSize || state.loading} onClick={() => setOffset(offset + pageSize)}>Далее</button>
    </div>
  </>
}

function useMutation(onError: ErrorHandler) {
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  async function mutate(action: () => Promise<unknown>, refresh: () => void) {
    setPending(true); setMessage(''); setError('')
    try { await action(); refresh(); setMessage('Изменение подтверждено сервером.') }
    catch (err) { onError(err); setError(err instanceof Error ? err.message : 'Изменение отклонено.') }
    finally { setPending(false) }
  }
  return { pending, mutate, feedback: <><p role="status">{message}</p>{error && <p className="portal-error" role="alert">{error}</p>}</> }
}

function Users({ actor, onError }: { actor: string; onError: ErrorHandler }) {
  const change = useMutation(onError)
  return <><Listing<User> path="/admin/users" onError={onError} filters={<>
    <Field name="search" label="Поиск по email" /><Field name="role" label="Роль" options={['USER', 'ADMIN']} />
    <label>Состояние<select name="active"><option value="">Все</option><option value="true">Активные</option><option value="false">Заблокированные</option></select></label>
  </>} render={(rows, refresh) => <Table headers={['Email', 'Роль', 'Состояние', 'Действия']} rows={rows.map(row => [
    row.email, row.role, row.is_active ? 'Активен' : 'Заблокирован',
    <div className="portal-actions">
      <button className="button secondary" disabled={row.id === actor || change.pending} onClick={() => {
        if (window.confirm(`Изменить состояние аккаунта ${row.email}?`)) void change.mutate(
          () => api(`/admin/users/${row.id}`, 'PATCH', { is_active: !row.is_active }), refresh)
      }}>{row.is_active ? 'Заблокировать' : 'Разблокировать'}</button>
      <button className="button secondary" disabled={row.id === actor || change.pending} onClick={() => {
        if (window.confirm(`Завершить все сессии аккаунта ${row.email}?`)) void change.mutate(
          () => api(`/admin/users/${row.id}/revoke-sessions`, 'POST'), refresh)
      }}>Отозвать сессии</button>
    </div>,
  ])} />} />{change.feedback}<p>Роль администратора назначается штатным механизмом и отображается здесь для проверки.</p></>
}

function System({ onError, detail }: { onError: ErrorHandler; detail: boolean }) {
  const state = usePortalQuery<Observation>('/admin/operations', onError)
  return <><Feedback {...state} />{state.data && <>
    <p>Проверено {new Date(state.data.checked_at).toLocaleString('ru-RU')}.</p>
    <Table headers={['Сервис', 'Состояние', 'Версия', 'Сигнал']} rows={state.data.services.map(row =>
      [row.service, row.status, row.version ?? '—', row.signal])} />
    {detail && <Queues observation={state.data} />}
  </>}
    <p>Публичный HTTPS Web Research и реальная генерация Polza.ai остаются неподтверждёнными.</p>
    <button className="button secondary" onClick={state.refresh}>Проверить снова</button></>
}

function Queues({ observation }: { observation: Observation }) {
  return <Table headers={['Очередь', 'Ожидают', 'Запущены', 'Ошибки RQ', 'Активные worker']}
    rows={observation.queues.map(row => [row.name, row.waiting, row.started, row.failed, row.workers])} />
}

type Job = { id: string; kind: string; state: string; workflow_id: string | null
  has_error: boolean; expired: boolean; created_at: string; elapsed_seconds: number | null }
function Jobs({ onError }: { onError: ErrorHandler }) {
  const state = usePortalQuery<Observation>('/admin/operations', onError)
  return <><Feedback {...state} />{state.data && <Queues observation={state.data} />}
    <Listing<Job> path="/admin/jobs" onError={onError} filters={<>
      <Field name="kind" label="Тип задания" options={['document', 'research', 'calculation', 'workflow', 'workflow_step']} />
      <Field name="state" label="Статус" />
    </>} render={rows => <Table headers={['Тип и ID', 'Workflow', 'Статус', 'Создано', 'Длительность', 'Сигнал']}
      rows={rows.map(row => [`${row.kind} · ${row.id}`, row.workflow_id ?? '—', row.state,
        new Date(row.created_at).toLocaleString('ru-RU'), row.elapsed_seconds === null ? '—' : `${row.elapsed_seconds} с`,
        [row.expired && 'Срок доставки истёк', row.has_error && 'Ошибка'].filter(Boolean).join(' · ') || '—'])} />} />
    <p>Повторный запуск и удаление из операционного обзора недоступны.</p></>
}

type Audit = { id: string; actor_id: string | null; event_type: string; category: string
  outcome: string; created_at: string; object_type: string | null; object_id: string | null }
function AuditLog({ onError }: { onError: ErrorHandler }) {
  return <Listing<Audit> path="/admin/audit" onError={onError} filters={<>
    <Field name="category" label="Категория" options={['security', 'accounts', 'gateway', 'budgets']} />
    <Field name="actor_id" label="ID субъекта" /><Field name="action" label="Действие" />
    <Field name="outcome" label="Результат" options={['SUCCESS', 'DENIED']} />
    <label>С даты UTC<input type="date" name="since" /></label>
    <label>До даты UTC (исключая)<input type="date" name="until" /></label>
  </>} render={rows => <Table headers={['Дата', 'Категория', 'Действие', 'Результат', 'Запись']}
    rows={rows.map(row => [new Date(row.created_at).toLocaleString('ru-RU'), row.category, row.event_type, row.outcome,
      <details><summary>Подробности</summary><dl className="portal-data"><dt>ID события</dt><dd>{row.id}</dd>
        <dt>Субъект</dt><dd>{row.actor_id ?? '—'}</dd><dt>Объект</dt><dd>{row.object_type ?? '—'} {row.object_id}</dd></dl></details>])} />} />
}

function VersionForm({ title, path, example, onError, refresh }: {
  title: string; path: string | ((body: Record<string, unknown>) => string); example: object
  onError: ErrorHandler; refresh: () => void
}) {
  const change = useMutation(onError)
  const [invalid, setInvalid] = useState(false)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const raw = new FormData(event.currentTarget).get('configuration')
    let body: Record<string, unknown>
    try {
      body = JSON.parse(String(raw))
      if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error()
    } catch { setInvalid(true); return }
    setInvalid(false)
    if (window.confirm(`${title}?`)) void change.mutate(
      () => api(typeof path === 'string' ? path : path(body), 'POST', body), refresh)
  }
  return <details><summary>{title}</summary><form className="portal-form" onSubmit={submit}>
    <label>Конфигурация JSON<textarea name="configuration" rows={12} required defaultValue={JSON.stringify(example, null, 2)} /></label>
    <button className="button secondary" disabled={change.pending}>Сохранить версию</button>
    {invalid && <p role="alert" className="portal-error">Введите корректный объект JSON.</p>}
    {change.feedback}</form></details>
}

function Configuration({ kind, onError, title }: { kind: string; onError: ErrorHandler; title: string }) {
  return <><h3>{title}</h3><Listing<Config> path={`/admin/ai/configuration/${kind}`} onError={onError}
    render={rows => <Table headers={['Имя', 'Версия', 'Настройки']}
      rows={rows.map(row => [row.name, row.version, <details><summary>Настройки</summary>
        <pre className="admin-config">{JSON.stringify(row.body, null, 2)}</pre><p>ID в аудите {row.audit_object_id}</p></details>])} />} /></>
}

function Models({ onError }: { onError: ErrorHandler }) {
  const [revision, update] = useState(0)
  return <><p>Импорт проверенного каталога создаёт новый снимок. Его маршруты доступны для назначения на роли.</p>
    <VersionForm title="Добавить снимок каталога" path="/admin/ai/catalogs" example={{ name: '', models: [
      { id: '', endpoints: ['/api/v1/chat/completions'], providers: [
        { name: '', context_length: 0, pricing: { currency: 'RUB', prompt_per_million: '', completion_per_million: '' } },
      ] },
    ] }} onError={onError} refresh={() => update(revision + 1)} />
    <Configuration key={revision} title="Снимки моделей и маршрутов" kind="catalog" onError={onError} /></>
}

function Agents({ onError }: { onError: ErrorHandler }) {
  const registry = usePortalQuery<Role[]>('/admin/ai/roles', onError)
  const policies = usePortalQuery<Config[]>('/admin/ai/configuration/role?latest=true&limit=100', onError)
  const [role, setRole] = useState('A-01')
  const [revision, update] = useState(0)
  return <><Feedback {...registry} /><Feedback {...policies} />
    {registry.data && <Table headers={['Роль', 'Назначение', 'Исполнение', 'Текущая конфигурация', 'Промпты', 'Последняя техническая ошибка']}
      rows={registry.data.map(row => {
        const policy = policies.data?.find(item => item.name === row.id)
        return [row.id, row.label, row.execution, policy ? <details><summary>Версия {policy.version}</summary>
          <pre className="admin-config">{JSON.stringify(policy.body, null, 2)}</pre></details> : 'Маршрут не назначен',
          row.prompts.length ? <ul>{row.prompts.map(prompt => <li key={prompt.id}>{prompt.id} · рев. {prompt.version} · версия {prompt.declared_version} · {prompt.active ? 'Активен' : 'Отключён'}</li>)}</ul> : '—',
          row.last_failure ? `${row.last_failure.status}${row.last_failure.http_status ? ` · HTTP ${row.last_failure.http_status}` : ''} · ${new Date(row.last_failure.created_at).toLocaleString('ru-RU')}` : '—']
      })} />}
    <label>Роль для настройки <select value={role} onChange={event => setRole(event.target.value)}>
      {(registry.data ?? []).map(row => <option key={row.id}>{row.id}</option>)}</select></label>
    <VersionForm key={role} title="Создать версию политики роли" path={`/admin/ai/roles/${role}`}
      example={{ model: '', provider: '', catalog_version: '', context_chars: 2000, output_tokens: 32 }}
      onError={onError} refresh={policies.refresh} />
    <VersionForm title="Создать версию промпта" path="/admin/ai/prompts"
      example={{ id: '', version: '1', role: 'A-01', purpose: '', system: '', inputs: {}, active: true }}
      onError={onError} refresh={() => { update(revision + 1); registry.refresh() }} />
    <Configuration key={revision} title="Версии промптов" kind="prompt" onError={onError} /></>
}

function BudgetForm({ onError, refresh }: { onError: ErrorHandler; refresh: () => void }) {
  const change = useMutation(onError)
  const [scope, setScope] = useState('system')
  const global = scope === 'system' || scope === 'call'
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input = new FormData(event.currentTarget)
    const rub = String(input.get('rub')).replace(',', '.')
    if (window.confirm('Сохранить новую версию бюджетного лимита?')) void change.mutate(
      () => api('/admin/ai/budget', 'POST', {
        scope, target: global ? 'all' : input.get('target'), seconds: Number(input.get('seconds')), rub,
      }), refresh)
  }
  return <details><summary>Установить лимит</summary><form className="portal-form" onSubmit={submit}>
    <label>Область лимита<select value={scope} onChange={event => setScope(event.target.value)}>
      <option value="system">Система</option><option value="call">Вызов</option><option value="project">Проект</option>
      <option value="user">Пользователь</option><option value="workflow">Workflow</option>
    </select></label>
    {!global && <label>Идентификатор области<input name="target" required maxLength={100} /></label>}
    <label>Период, секунды<input type="number" name="seconds" min={60} max={31536000} defaultValue={86400} required /></label>
    <label>Лимит, ₽<input name="rub" inputMode="decimal" pattern="[0-9]+([.,][0-9]+)?" required maxLength={50} /></label>
    <button className="button secondary" disabled={change.pending}>Сохранить версию</button>
    {change.feedback}
  </form></details>
}

type Attempt = { id: string; model: string; route: string; status: string; reserved: string
  charged: string | null; http_status: number | null; duration_ms: number | null }
function Budgets({ onError }: { onError: ErrorHandler }) {
  const ledger = usePortalQuery<Ledger>('/admin/ai/budget', onError)
  const [revision, update] = useState(0)
  return <><Feedback {...ledger} />{ledger.data && <dl className="portal-data">
    <dt>Попытки</dt><dd>{ledger.data.attempts}</dd>
    <dt>Зарезервировано или списано</dt><dd>{ledger.data.reserved_or_charged_rub} ₽</dd>
    <dt>Подтверждённое списание</dt><dd>{ledger.data.confirmed_rub} ₽</dd>
    <dt>Резерв активных вызовов</dt><dd>{ledger.data.running_reserved_rub} ₽</dd>
    <dt>Неизвестный исход (UNKNOWN)</dt><dd>{ledger.data.unknown} · удержано {ledger.data.unknown_reserved_rub} ₽</dd>
  </dl>}
    <p>Фактические списания для UNKNOWN не установлены. Резерв сохраняется до подтверждённой сверки.</p>
    <BudgetForm onError={onError} refresh={() => { update(revision + 1); ledger.refresh() }} />
    <Configuration key={revision} title="История лимитов" kind="budget" onError={onError} />
    <h3>Попытки Gateway</h3>
    <Listing<Attempt> path="/admin/ai/calls" onError={onError}
      filters={<Field name="status" label="Статус вызова" options={['UNKNOWN', 'RUNNING', 'ERROR', 'INVALID', 'SUCCEEDED']} />}
      render={rows => <Table headers={['ID', 'Модель и маршрут', 'Статус', 'Резерв', 'Списание', 'HTTP', 'Длительность']}
        rows={rows.map(row => [row.id, `${row.model} · ${row.route}`, row.status, `${row.reserved} ₽`,
          row.charged === null ? 'Неизвестно' : `${row.charged} ₽`, row.http_status ?? '—',
          row.duration_ms === null ? '—' : `${row.duration_ms} мс`])} />} />
  </>
}

export default function AdminPanel({ actor, onError }: { actor: string; onError: ErrorHandler }) {
  const [section, setSection] = useState(0)
  return <section className="portal-workspace admin-panel"><h1>Администрирование</h1>
    <nav aria-label="Разделы администрирования" className="portal-actions">
      {sections.map((label, index) => <button key={label} className="button secondary"
        aria-current={section === index ? 'page' : undefined} onClick={() => setSection(index)}>{label}</button>)}
    </nav>
    <h2>{sections[section]}</h2>
    {section === 0 && <System key={section} onError={onError} detail={false} />}
    {section === 1 && <Users actor={actor} onError={onError} />}
    {section === 2 && <Models onError={onError} />}
    {section === 3 && <Agents onError={onError} />}
    {section === 4 && <Budgets onError={onError} />}
    {section === 5 && <Jobs onError={onError} />}
    {section === 6 && <AuditLog onError={onError} />}
    {section === 7 && <System key={section} onError={onError} detail />}
  </section>
}
