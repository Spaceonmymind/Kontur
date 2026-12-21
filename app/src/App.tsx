import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Calculator, Check, CheckCircle2, Download, FileSpreadsheet, FileText, LoaderCircle, Presentation, RotateCcw } from 'lucide-react'
import { TerminalDialog, Toast } from './components/Common'
import {
  CommercialScreen, FundingScreen, OverviewScreen, PlanScreen, ResearchScreen,
  StatementsScreen, TeamScreen, type ScreenKey,
} from './screens/IftpScreens'
import {
  calculateIftpModel, defaultInputs, formatMoney, scenarioMeta, validateInputs,
  type ModelInputs, type ModelResult, type ScenarioId,
} from './lib/iftpModel'
import { navItems } from './lib/iftpNavigation'
import './App.css'

const exportOptions = [
  { id: 'excel', name: 'Финансовая модель', format: 'XLSX', description: 'Допущения, помесячный расчёт, ОФР, ОДДС и KPI', icon: FileSpreadsheet },
  { id: 'slides', name: 'Инвестиционная презентация', format: 'PPTX', description: 'Сценарий, ключевые показатели, графики и выводы', icon: Presentation },
  { id: 'summary', name: 'Аналитическая записка', format: 'DOCX', description: 'Допущения, налоговые оговорки и интерпретация результата', icon: FileText },
] as const

type ExportId = typeof exportOptions[number]['id']

function ModelStatus({ calculating, dirty }: { calculating: boolean; dirty: boolean }) {
  const status = calculating ? 'calculating' : dirty ? 'draft' : 'ready'
  const label = calculating ? 'Расчёт выполняется' : dirty ? 'Требуется пересчёт' : 'Рассчитано'
  return <span className={`status-badge status-${status}`}><span className="status-dot" />{label}</span>
}

export default function App() {
  const initialResult = useMemo(() => calculateIftpModel(defaultInputs, 'base'), [])
  const [screen, setScreen] = useState<ScreenKey>('overview')
  const [inputs, setInputs] = useState<ModelInputs>(defaultInputs)
  const [scenario, setScenario] = useState<ScenarioId>('base')
  const [result, setResult] = useState<ModelResult>(initialResult)
  const [pendingResult, setPendingResult] = useState<ModelResult>(initialResult)
  const [dirty, setDirty] = useState(false)
  const [calculating, setCalculating] = useState(false)
  const [calculationVisible, setCalculationVisible] = useState(false)
  const [calcStep, setCalcStep] = useState(0)
  const [showErrors, setShowErrors] = useState(false)
  const [calcConfirmOpen, setCalcConfirmOpen] = useState(false)
  const [resetOpen, setResetOpen] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [exportId, setExportId] = useState<ExportId>('excel')
  const [exportState, setExportState] = useState<'idle' | 'working' | 'done'>('idle')
  const [toast, setToast] = useState('')

  const errors = useMemo(() => validateInputs(inputs), [inputs])
  const activeScenario = scenarioMeta[scenario]
  const resultScenario = scenarioMeta[result.scenarioId]
  const [calculatedAt, setCalculatedAt] = useState(() => new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(new Date()))

  useEffect(() => {
    if (!calculating) return
    const timers = [
      window.setTimeout(() => setCalcStep(1), 550),
      window.setTimeout(() => setCalcStep(2), 1100),
      window.setTimeout(() => setCalcStep(3), 1650),
      window.setTimeout(() => {
        setResult(pendingResult)
        setCalculatedAt(new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date()))
        setInputs(pendingResult.inputs)
        setScenario(pendingResult.scenarioId)
        setCalculating(false)
        setCalculationVisible(false)
        setDirty(false)
        setScreen('overview')
        setToast(`Расчёт обновлён: сценарий «${scenarioMeta[pendingResult.scenarioId].name}»`)
      }, 2100),
    ]
    return () => timers.forEach(window.clearTimeout)
  }, [calculating, pendingResult])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(''), 4200)
    return () => window.clearTimeout(timer)
  }, [toast])

  useEffect(() => {
    if (exportState !== 'working') return
    const timer = window.setTimeout(() => setExportState('done'), 1100)
    return () => window.clearTimeout(timer)
  }, [exportState])

  const updateInputs = (next: ModelInputs) => {
    setInputs(next)
    setDirty(true)
    setShowErrors(false)
  }

  const changeScenario = (next: ScenarioId) => {
    setScenario(next)
    setDirty(true)
    setShowErrors(false)
  }

  const requestCalculation = () => {
    if (errors.length) {
      setShowErrors(true)
      setToast('Исправьте отмеченные допущения перед расчётом')
      return
    }
    setCalcConfirmOpen(true)
  }

  const startCalculation = () => {
    setPendingResult(calculateIftpModel(inputs, scenario))
    setCalcStep(0)
    setCalcConfirmOpen(false)
    setCalculating(true)
    setCalculationVisible(true)
    setShowErrors(false)
  }

  const resetModel = () => {
    const next = calculateIftpModel(defaultInputs, 'base')
    setInputs(defaultInputs)
    setScenario('base')
    setResult(next)
    setPendingResult(next)
    setDirty(false)
    setShowErrors(false)
    setScreen('overview')
    setResetOpen(false)
    setToast('Восстановлены допущения и базовый результат книги')
  }

  const openExport = () => {
    setExportState('idle')
    setExportOpen(true)
  }

  const navigate = (target: ScreenKey) => {
    setScreen(target)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const screenProps = { inputs, result, onInputs: updateInputs, onNavigate: navigate }
  const selectedExport = exportOptions.find((option) => option.id === exportId)!

  return <div className="terminal-app">
    <header className="app-header">
      <div className="brand-row">
        <button className="brand" onClick={() => navigate('overview')} aria-label="Открыть инвестиционный обзор"><span>КОНТУР</span><small>IFTP / PROJECT FINANCE</small></button>
        <div className="header-meta"><span>VISUAL PROTOTYPE</span><span>EXCEL-BASED MODEL</span></div>
        <button className="button ghost prototype-button" onClick={() => setResetOpen(true)}><RotateCcw size={14} />Сбросить к книге</button>
      </div>
      <nav className="top-navigation" aria-label="Разделы финансовой модели">{navItems.map((item) => <button key={item.id} className={screen === item.id ? 'active' : ''} onClick={() => navigate(item.id)} aria-current={screen === item.id ? 'page' : undefined}><small>{item.code}</small>{item.label}</button>)}</nav>
      <div className="service-bar">
        <div className="service-project"><strong>{inputs.projectName || 'Без названия'}</strong><code>{inputs.startDate.slice(0, 7)} · {inputs.horizon} МЕСЯЦЕВ · ЗАПУСК M{inputs.launchMonth}</code></div>
        <label>Сценарий<select value={scenario} onChange={(event) => changeScenario(event.target.value as ScenarioId)} disabled={calculating}>{Object.entries(scenarioMeta).map(([id, meta]) => <option key={id} value={id}>{meta.name}</option>)}</select></label>
        <ModelStatus calculating={calculating} dirty={dirty} />
        <button className="button secondary export-service" onClick={openExport} disabled={dirty || calculating} title={dirty ? 'Сначала пересчитайте модель' : undefined}><Download size={14} />Экспорт</button>
        <button className="button primary recalculate-button" onClick={requestCalculation} disabled={calculating}><Calculator size={15} />{dirty ? 'Пересчитать модель' : 'Запустить расчёт'}</button>
      </div>
    </header>

    {dirty && !calculating && <div className="previous-result-banner draft"><AlertTriangle size={15} /><span>На экране показан последний расчёт «{resultScenario.name}». Изменённые допущения вступят в результат после пересчёта.</span><button className="text-button" onClick={requestCalculation}>Пересчитать сейчас</button></div>}
    {calculating && !calculationVisible && <div className="previous-result-banner"><LoaderCircle size={15} className="spin" /><span>Новый расчёт выполняется. До завершения доступен предыдущий результат.</span><button className="text-button" onClick={() => setCalculationVisible(true)}>Показать прогресс</button></div>}

    <div className="app-main">
      {calculationVisible ? <main className="page-content calculation-page"><div className="calculation-box">
        <span className="eyebrow">R-00 / MODEL ENGINE</span><h1>Пересчёт финансовой модели</h1><p>{inputs.projectName} · сценарий <code>{activeScenario.name}</code></p>
        <div className="progress-track"><div style={{ width: `${Math.max(8, calcStep / 3 * 100)}%` }} /></div><div className="progress-meta"><span>ОБЩИЙ РАСЧЁТ</span><span>{Math.min(100, Math.round(calcStep / 3 * 100))}%</span></div>
        <ol className="calculation-stages">{[
          ['01', 'План, CAPEX и команда', 'Расписание, амортизация и ФОТ'],
          ['02', 'Выручка, расходы и налоги', 'Продажи, цена, НДС и ОФР'],
          ['03', 'Долг и инвестиционные KPI', 'ОДДС, NPV, IRR и окупаемость'],
        ].map(([code, title, note], index) => <li key={code} className={calcStep > index + 1 ? 'done' : calcStep === index + 1 ? 'active' : ''}><span>{code}</span><div><strong>{title}</strong><small>{note}</small></div><code>{calcStep > index + 1 ? 'ГОТОВО' : calcStep === index + 1 ? 'РАСЧЁТ' : 'ОЖИДАНИЕ'}</code></li>)}</ol>
        <p className="calculation-note">Задержка показывает состояние интерфейса. Вычисления выполняются локально в прототипе.</p>
        <button className="back-link" onClick={() => setCalculationVisible(false)}>Вернуться к предыдущему результату</button>
      </div></main> : <main className="page-content iftp-page">
        {showErrors && errors.length > 0 && <div className="validation-summary" role="alert"><div className="validation-title"><AlertTriangle size={17} /><strong>Расчёт остановлен: проверьте допущения</strong></div><ul>{errors.map((error) => <li key={error}>{error}</li>)}</ul></div>}
        {screen === 'overview' && <OverviewScreen {...screenProps} />}
        {screen === 'plan' && <PlanScreen {...screenProps} />}
        {screen === 'team' && <TeamScreen {...screenProps} />}
        {screen === 'commercial' && <CommercialScreen {...screenProps} />}
        {screen === 'funding' && <FundingScreen {...screenProps} />}
        {screen === 'statements' && <StatementsScreen {...screenProps} />}
        {screen === 'research' && <ResearchScreen />}
        <footer className="model-footnote"><span>Локальный учебный прототип. Соответствие расчётов Excel не подтверждено; серверный проект не содержит финансовых результатов.</span><span>Последний расчёт: {calculatedAt}</span></footer>
      </main>}
    </div>

    <TerminalDialog open={calcConfirmOpen} onOpenChange={setCalcConfirmOpen} title="Запустить общий расчёт?" description="Все разделы получат один согласованный результат">
      <div className="calc-confirm"><dl><div><dt>Проект</dt><dd>{inputs.projectName}</dd></div><div><dt>Сценарий</dt><dd>{activeScenario.name}</dd></div><div><dt>Горизонт</dt><dd>{inputs.horizon} месяцев</dd></div><div><dt>Запуск продаж</dt><dd>Месяц {inputs.launchMonth}</dd></div></dl><p>{activeScenario.description}. Обновятся цена, выручка, ФОТ, налоги, долг, ОФР, ОДДС и инвестиционные показатели.</p><div className="dialog-actions"><button className="button secondary" onClick={() => setCalcConfirmOpen(false)}>Отмена</button><button className="button primary" onClick={startCalculation}><Calculator size={15} />Подтвердить и запустить</button></div></div>
    </TerminalDialog>

    <TerminalDialog open={resetOpen} onOpenChange={setResetOpen} title="Вернуть исходную книгу?" description="Все внесённые в прототип изменения будут удалены">
      <div className="calc-confirm"><p>Будут восстановлены 60 месяцев, запуск в месяце 18, исходные CAPEX, команда, расходы, ставки и базовый сценарий.</p><div className="dialog-actions"><button className="button secondary" onClick={() => setResetOpen(false)}>Отмена</button><button className="button primary" onClick={resetModel}>Восстановить книгу</button></div></div>
    </TerminalDialog>

    <TerminalDialog open={exportOpen} onOpenChange={(open) => { setExportOpen(open); if (!open) setExportState('idle') }} title="Демонстрационный экспорт" description="Визуальный сценарий передачи согласованного результата" wide>
      {exportState === 'done' ? <div className="export-status success"><CheckCircle2 size={36} /><h3>Демонстрация завершена</h3><p>{selectedExport.format} / {activeScenario.short}</p><span>Файл не создан: этот макет показывает будущий пользовательский путь. В рабочей версии выгрузка должна использовать тот же серверный результат, что и интерфейс.</span><button className="button primary" onClick={() => setExportOpen(false)}>Закрыть</button></div> : <div className="export-body">
        <div className="export-options">{exportOptions.map((option) => { const Icon = option.icon; return <label key={option.id} className={`export-option ${exportId === option.id ? 'selected' : ''}`}><input type="radio" name="export" value={option.id} checked={exportId === option.id} onChange={() => setExportId(option.id)} disabled={exportState === 'working'} /><Icon size={19} /><span><strong>{option.name}</strong><small>{option.description}</small></span><code>{option.format}</code></label> })}</div>
        <div className="export-confirmation"><div className="panel-caption">ПАРАМЕТРЫ ВЫГРУЗКИ</div><dl><div><dt>Проект</dt><dd>{result.inputs.projectName}</dd></div><div><dt>Сценарий</dt><dd>{resultScenario.name}</dd></div><div><dt>NPV</dt><dd>{formatMoney(result.kpis.npv)}</dd></div><div><dt>Период</dt><dd>{result.inputs.horizon} месяцев</dd></div></dl></div>
        {exportState === 'working' && <div className="export-progress" aria-label="Формируется демонстрационный экспорт"><div /></div>}
        <div className="dialog-actions"><button className="button secondary" onClick={() => setExportOpen(false)} disabled={exportState === 'working'}>Отмена</button><button className="button primary" onClick={() => setExportState('working')} disabled={exportState === 'working'}>{exportState === 'working' ? <LoaderCircle size={15} className="spin" /> : <Check size={15} />}{exportState === 'working' ? 'Формирование…' : 'Показать экспорт'}</button></div>
        <p className="dialog-note">Демонстрационный режим: реальные XLSX, PPTX и DOCX не создаются.</p>
      </div>}
    </TerminalDialog>
    {toast && <Toast message={toast} onClose={() => setToast('')} />}
  </div>
}
