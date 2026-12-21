import {ScopePicker, type Intent} from './AnalysisScope'
import {Selector} from './Market'
import {blank,type Choice} from './lib/industry'
import { sectorOf,bodyOf,describe } from './lib/sector'
import { ProductNotice, StatusPill } from './components/ProductFeedback'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { Eye, EyeOff, Archive, ArrowUpRight, FolderOpen, LogOut, Plus, Search, Settings, Shield, UserRound } from 'lucide-react'
import './App.css'
import AdminPanel from './AdminPanel'
import ProjectWorkspace from './ProjectWorkspace'
import { api, ApiError } from './lib/portalApi'
import './Portal.css'
import './Product.css'
import { confirmNavigation, hasUnsavedChanges } from './lib/unsaved'


type User = { id: string; email: string; role: 'USER' | 'ADMIN'; is_active?: boolean }
type Project = { market?:Choice|null; id: string; name: string; description: string; revision: number; archived_at: string | null; updated_at: string }
type Scenario = { id: string; name: string; description: string; revision: number }
type Version = { id: string; version_number: number; name: string; created_at: string }

const initial: Intent = {mode:"investment",blocks:[]}

export default function Portal() {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [registering, setRegistering] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [projects, setProjects] = useState<Project[]>([])
  const [archived, setArchived] = useState(false)
  const [offset, setOffset] = useState(0)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<Project | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [market,setMarket]=useState(blank())
  const edited=selected && !market.key?describe(sectorOf(selected.description),description):description
  const changed=selected && (name!==selected.name||edited!==selected.description||JSON.stringify(market)!==JSON.stringify({...blank(),...selected.market}))
  const [scenarioName, setScenarioName] = useState('')
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [versions, setVersions] = useState<Version[]>([])
  const [section, setSection] = useState<'projects' | 'admin' | 'profile'>('projects')
  const [settingsNotice, setSettingsNotice] = useState('')
  const [intent,setIntent]=useState<Intent>(initial)
  const [previewReady,setPreviewReady]=useState(false)
  const [creating, setCreating] = useState(false)
  const marketField=<><Selector value={market} change={setMarket}/>{!creating&&selected&&sectorOf(selected.description)&&<small>Прежняя категория · {sectorOf(selected.description)}. Для смены выберите рынок.</small>}</>
  const [settings, setSettings] = useState(false)
  const toTop = () => window.scrollTo(0, 0)
  function directory() {
    if (!confirmNavigation()) return
    detailRequest.current++
    setSection('projects'); setSelected(null); setCreating(false); setSettings(false)
    history.replaceState(null, '', location.pathname); toTop()
  }
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')

  const sessionGeneration = useRef(0)
  const projectRequest = useRef(0)
  const detailRequest = useRef(0)
  const clearSession = useCallback(() => {
    sessionGeneration.current++
    detailRequest.current++
    setUser(null); setSelected(null); setProjects([]); setScenarios([]); setVersions([])
    setCreating(false); setSettings(false)
  }, [])
  const failure = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) { clearSession(); setError('Сессия истекла или учётные данные неверны. Войдите снова.') }
    else if (err instanceof ApiError && err.status === 403) setError('Доступ запрещён.')
    else if (err instanceof ApiError && err.status === 409) setError('Данные изменились или запись уже существует. Обновите страницу и повторите.')
    else if (err instanceof ApiError && err.status === 429) setError('Слишком много попыток. Повторите позже.')
    else setError(err instanceof ApiError ? err.message : 'Не удалось выполнить запрос. Попробуйте ещё раз.')
  }, [clearSession])
  const queryFailure = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) failure(err)
  }, [failure])
  const run = useCallback(async (action: () => Promise<void>) => {
    setError(''); setBusy(true)
    try { await action() } catch (err) { failure(err) } finally { setBusy(false) }
  }, [failure])
  const loadProjects = useCallback(async () => {
    const request = ++projectRequest.current
    const generation = sessionGeneration.current
    const result = await api<{ items: Project[] }>(`/projects?archived=${archived}&search=${encodeURIComponent(search)}&offset=${offset}`)
    if (generation === sessionGeneration.current && request === projectRequest.current) setProjects(result.items)
  }, [archived, search, offset])
  const loadDetail = useCallback(async (id: string) => {
    const request = ++detailRequest.current
    const [p, s, v] = await Promise.all([api<Project>(`/projects/${id}`), api<Scenario[]>(`/projects/${id}/scenarios`), api<Version[]>(`/projects/${id}/versions`)])
    if (request !== detailRequest.current) return
    const url = new URL(location.href)
    if (url.searchParams.get('project') !== id) {
      url.searchParams.delete('workflow')
      url.searchParams.set('project', id)
      history.replaceState(null, '', url)
      window.scrollTo(0, 0)
    }
    setSection('projects'); setCreating(false); setSelected(p); setName(p.name); setDescription(bodyOf(p.description)); setMarket({...blank(),...p.market}); setScenarios(s); setVersions(v)
  }, [])
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (hasUnsavedChanges()) event.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])
  useEffect(() => { api<User>('/users/me').then(setUser).catch(() => setUser(null)).finally(() => setLoading(false)) }, [])
  useEffect(() => { if (user && section === 'projects') void run(loadProjects) }, [user, section, loadProjects, run])
  useEffect(() => {
    const id = new URLSearchParams(location.search).get('project')
    if (user && id && /^[0-9a-f-]{36}$/i.test(id)) void run(() => loadDetail(id))
  }, [user, loadDetail, run])


  const authenticate = (event: FormEvent) => { event.preventDefault(); void run(async () => {
    if (registering) await api('/auth/register', 'POST', { email, password })
    const result = await api<User>('/auth/login', 'POST', { email, password })
    setPassword(''); setUser(result); setSection('projects')
  }) }
  const logout = () => confirmNavigation() && void run(async () => { await api('/auth/logout', 'POST'); clearSession(); history.replaceState(null, '', location.pathname); setRegistering(false); setSection('projects') })
  if (loading) return <div className="portal-loading" role="status">Загрузка…</div>
  if (!user) return <div className="portal-shell product-auth-shell"><header className="product-auth-brand"><span className="product-mark" aria-hidden="true" />КОНТУР</header><main className="product-auth-layout">
    <div className="product-auth-intro"><span className="product-mark" aria-hidden="true" />
      <h2>Финансовая модель IT-продукта</h2><p>Исходные данные, сценарии и анализ в единой рабочей области.</p></div>
    <section className="portal-auth">
    <h1>{registering ? 'Создать аккаунт' : 'Вход в систему'}</h1>
    <p>{registering ? "Укажите адрес и придумайте пароль." : "Войдите, чтобы открыть свои проекты."}</p>{error && <ProductNotice tone="error">{error}</ProductNotice>}
    <form onSubmit={authenticate}><label>Электронная почта<input type="email" value={email} onChange={e => setEmail(e.target.value)} required autoComplete="username" /></label>
      <div className="product-password">
        <label>Пароль<input type={showPassword ? 'text' : 'password'} value={password} onChange={e => setPassword(e.target.value)} minLength={12} required autoComplete={registering ? 'new-password' : 'current-password'} /></label>
        <button type="button" className="icon-button" aria-label={showPassword ? 'Скрыть символы' : 'Показать символы'} onClick={() => setShowPassword(value => !value)}>
          {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
      <button className="button primary" disabled={busy}>{registering ? 'Зарегистрироваться' : 'Войти'}</button></form>
    <button className="portal-link" onClick={() => { setRegistering(!registering); setShowPassword(false); setError('') }}>{registering ? 'Уже есть аккаунт? Войти' : 'Регистрация'}</button>
  </section></main></div>
  return <div className="portal-shell product-shell">
    <header className="product-bar">
      <button className="product-brand" onClick={directory}><span className="product-mark" aria-hidden="true" />КОНТУР</button>
      <div className="product-crumb"><button onClick={directory}><FolderOpen size={16} /> Проекты</button>
        {selected && section === 'projects' && <strong title={selected.name}>{selected.name}</strong>}
      </div>
      <nav className="product-account" aria-label="Аккаунт">
        {section === 'projects' && selected && <button aria-pressed={settings} onClick={() => { if (confirmNavigation()) { setSettings(value => !value); toTop() } }}><Settings size={17} /> <span>Параметры проекта</span></button>}
        <button onClick={() => { if (confirmNavigation()) { setSection('profile'); toTop() } }} title={user.email}><UserRound size={17} /> <span>Профиль</span></button>
        {user.role === 'ADMIN' && <button onClick={() => { if (confirmNavigation()) { setSection('admin'); toTop() } }}><Shield size={17} /> <span>Администрирование</span></button>}
        <button onClick={logout}><LogOut size={17} /> <span>Выйти</span></button>
      </nav>
    </header>
    {error && <div className="portal-alert"><ProductNotice tone="error">{error}</ProductNotice></div>}
    {section === 'projects' && selected &&
      <ProjectWorkspace key={selected.id} revision={selected.revision} name={selected.name} project={selected.id} versions={versions} refreshVersions={() => loadDetail(selected.id)}
        hidden={settings} canDiagnose={user.role === 'ADMIN'}
        archived={!!selected.archived_at} onError={queryFailure}
        description={selected.description} saveDescription={async value => {
          try {
            await api(`/projects/${selected.id}`, 'PATCH', { name: selected.name, description: value, revision: selected.revision })
            await loadDetail(selected.id)
          } catch (error) {
            queryFailure(error)
            throw error
          }
        }} />}
    <main className="portal-main product-directory" id="project-directory" hidden={section === 'projects' && !!selected && !settings}>
      {section === 'profile' && <><h1>Профиль</h1><details className="fw-method"><summary>Тарификация AI</summary><p>Полный анализ использует до 19 запросов и до двух исправлений. Polza.ai тарифицирует входные и выходные токены. Суммы списаний и резервов учитываются отдельно в журнале расходов.</p></details><p>{user.email} · {user.role}</p><form className="portal-form" onSubmit={e => { e.preventDefault(); void run(async () => { await api('/auth/password', 'POST', { current_password: oldPassword, new_password: newPassword }); setOldPassword(''); setNewPassword(''); clearSession(); setError('Пароль изменён. Войдите снова.') }) }}>
        <label>Текущий пароль<input type="password" value={oldPassword} onChange={e => setOldPassword(e.target.value)} required /></label><label>Новый пароль<input type="password" minLength={12} value={newPassword} onChange={e => setNewPassword(e.target.value)} required /></label><button className="button secondary">Изменить пароль</button></form>
        <button className="button secondary" onClick={() => void run(async () => { await api('/auth/sessions/revoke-others', 'POST'); setError('Остальные сессии завершены.') })}>Завершить остальные сессии</button></>}
      {section === 'admin' && user.role === 'ADMIN' && <AdminPanel actor={user.id} onError={queryFailure} />}
      {section === 'projects' && !selected && (creating ?
        <section className="product-editor"><button className="portal-link" onClick={directory}>Все проекты</button>
          <h1>Новый проект</h1>
          <form className="portal-form" onSubmit={e => {
            e.preventDefault()
            const input = new FormData(e.currentTarget)
            void run(async () => {
              const project = await api<Project>('/projects', 'POST', { name: input.get('projectName'), description:String(input.get('description')), market:market.key?market:null, analysis:intent })
              setSettings(false); await loadDetail(project.id); toTop()
            })
          }}>
            <label>Название нового проекта<input name="projectName" required maxLength={200} /></label>
            {marketField}<label>Описание IT-продукта <textarea required placeholder="Что делает продукт, кто им пользуется и за что платит?" name="description" rows={4} maxLength={2000} /></label>
            <ScopePicker value={intent} change={setIntent} onPreview={setPreviewReady}/>
            <button className="button primary" disabled={busy||!previewReady}>Создать проект</button>
          </form>
        </section> :
        <>
          <div className="product-page-header"><div><h1>Мои проекты</h1><p>Финансовые модели и анализ IT-продуктов.</p></div>
            <button className="button primary" onClick={() => { setMarket(blank()); setIntent(initial); setPreviewReady(false); setCreating(true); toTop() }}><Plus size={18} /> Новый проект</button>
          </div>
          <div className="product-filters"><label><Search size={17} /><input aria-label="Поиск проектов" placeholder="Поиск по названию" value={search} onChange={e => { setOffset(0); setSearch(e.target.value) }} /></label>
            <button className="button secondary" onClick={() => { setArchived(!archived); setOffset(0) }}><Archive size={16} />{archived ? 'Активные проекты' : 'Архив проектов'}</button>
          </div>
          {busy && <p role="status">Загрузка проектов…</p>}
          {!busy && projects.length === 0 && <p className="product-empty">{search ? 'По запросу ничего не найдено.' : archived ? 'Архив пуст.' : 'Создайте первый проект, чтобы начать работу.'}</p>}
          <div className="product-cards">{projects.map(project => <button className="product-card" key={project.id} onClick={() => void run(async () => {
            setSettings(false); await loadDetail(project.id); toTop()
          })}>
            <span className="product-card-top"><FolderOpen size={22} /><StatusPill tone={project.archived_at ? "neutral" : "success"}>{project.archived_at ? "В архиве" : "Активный"}</StatusPill></span>
            <strong>{project.name}</strong><span className="product-description">{project.description || 'Описание ещё не добавлено'}</span>
            <span className="product-card-bottom"><time dateTime={project.updated_at}>{new Date(project.updated_at).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })}</time><ArrowUpRight size={18} aria-label="Открыть проект" /></span>
          </button>)}</div>
          {(offset > 0 || projects.length >= 25) && <div className="portal-actions">
            <button className="button secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Назад</button>
            <button className="button secondary" disabled={projects.length < 25} onClick={() => setOffset(offset + 25)}>Далее</button>
          </div>}
        </>)}
      {section === 'projects' && selected && settings && <section className="product-editor" id="project-settings">
        <details className="product-context"><summary>Тарификация AI-помощника</summary>Отправка сообщения в живом режиме оплачивается по тарифу Polza.ai за входные и выходные токены. Просмотр истории бесплатный.</details>
        <button className="portal-link" onClick={() => { if (confirmNavigation()) { setSettings(false); toTop() } }}>К рабочей области</button><h2>Проект: {selected.name}</h2><form data-unsaved={(changed) || undefined} className="portal-form" onSubmit={e => { e.preventDefault(); void run(async () => { await api(`/projects/${selected.id}`, 'PATCH', { name, description:edited,market:market.key?market:null, revision: selected.revision }); await loadDetail(selected.id); setSettingsNotice('Сохранено'); await loadProjects() }) }}><label>Название<input value={name} onChange={e => setName(e.target.value)} required /></label>{marketField}<label>Описание<textarea value={description} onChange={e => setDescription(e.target.value)} maxLength={2000} /></label><button className="button primary" disabled={!!selected.archived_at || busy}>Сохранить изменения</button>
          <p role="status">{changed ? 'Есть несохранённые изменения' : settingsNotice}</p></form>
          <div className="portal-actions"><button className="button secondary" onClick={() => { if (!selected.archived_at && !window.confirm("Архивировать проект?")) return; void run(async () => { await api(`/projects/${selected.id}/${selected.archived_at ? 'restore' : 'archive'}`, 'POST', { revision: selected.revision }); directory(); await loadProjects() }) }}>{selected.archived_at ? 'Восстановить' : 'Архивировать'}</button>
          <button className="button secondary" onClick={() => void run(async () => { const p = await api<Project>(`/projects/${selected.id}/copy`, 'POST', { revision: selected.revision }); await loadProjects(); setSettings(false); await loadDetail(p.id) })}>Копировать</button></div>
          <h3>Сценарии</h3>{scenarios.length === 0 && <p>Сценариев пока нет.</p>}{scenarios.map(s => <form className="portal-row" key={s.id}
            onChange={event => {
              const form = event.currentTarget
              const dirty = new FormData(form).get('scenario') !== s.name
              form.dataset.unsaved = String(dirty)
              const status = form.querySelector('output')
              if (status) status.textContent = dirty ? 'Есть несохранённые изменения' : ''
            }}
            onSubmit={event => {
              event.preventDefault()
              const form = event.currentTarget
              const value = new FormData(form).get('scenario')
              void run(async () => {
                await api(`/projects/${selected.id}/scenarios/${s.id}`, 'PATCH', { name: value, description: s.description, revision: s.revision })
                delete form.dataset.unsaved
                const status = form.querySelector('output')
                if (status) status.textContent = 'Сохранено'
                await loadDetail(selected.id)
              })
            }}>
            <input name="scenario" aria-label="Название существующего сценария" defaultValue={s.name} required />
            <button className="button secondary" disabled={!!selected.archived_at || busy}>Сохранить изменения</button>
            <output />
          </form>)}
          <form className="portal-form" onSubmit={e => { e.preventDefault(); void run(async () => { await api(`/projects/${selected.id}/scenarios`, 'POST', { name: scenarioName, description: '' }); setScenarioName(''); await loadDetail(selected.id) }) }}><label>Название сценария<input value={scenarioName} onChange={e => setScenarioName(e.target.value)} required /></label><button className="button secondary" disabled={!!selected.archived_at}>Создать сценарий</button></form>
        </section>}
      </main>
  </div>
}
