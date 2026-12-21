import { useState, type ReactNode } from 'react'
import { ArrowUpRight, BookOpen, Check, Database, ExternalLink, FileSpreadsheet, Search, ShieldCheck } from 'lucide-react'
import { ChartPanel } from '../components/TerminalCharts'
import { CashFlowChart, DebtChart, ExpenseStructureChart, MonthlyRevenueChart, PayrollChart, RevenueProfitChart } from '../components/IftpCharts'
import { chartTableRows, debtTableRows, expenseTableRows } from '../lib/iftpChartData'
import { annualize, formatMoney, formatPercent, type ModelInputs, type ModelResult } from '../lib/iftpModel'

export type ScreenKey = 'overview' | 'plan' | 'team' | 'commercial' | 'funding' | 'statements' | 'research'
export type ScreenProps = {
  inputs: ModelInputs
  result: ModelResult
  onInputs: (inputs: ModelInputs) => void
  onNavigate: (screen: ScreenKey) => void
}

function PageHead({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) {
  return <div className="page-head"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>{action}</div>
}

function Panel({ title, subtitle, children, className = '' }: { title: string; subtitle?: string; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div></div>{children}</section>
}

export function NumberField({ label, value, onChange, step = 1, suffix, min }: { label: string; value: number; onChange: (value: number) => void; step?: number; suffix?: string; min?: number }) {
  return <label className="field"><span>{label}</span><div className="input-with-unit"><input type="number" value={Number.isFinite(value) ? value : ''} step={step} min={min} onChange={(event) => onChange(event.target.value === '' ? 0 : Number(event.target.value))} />{suffix && <em>{suffix}</em>}</div></label>
}

function PercentField({ label, value, onChange, step = 0.1 }: { label: string; value: number; onChange: (value: number) => void; step?: number }) {
  return <NumberField label={label} value={value * 100} onChange={(next) => onChange(next / 100)} step={step} suffix="%" />
}

function MiniMetric({ label, value, note, tone = '' }: { label: string; value: string; note?: string; tone?: string }) {
  return <div className={`mini-metric ${tone}`}><span>{label}</span><strong>{value}</strong>{note && <small>{note}</small>}</div>
}

const money = (value: number) => formatMoney(value)

export function OverviewScreen({ result, onNavigate }: ScreenProps) {
  const { kpis } = result
  const cards = [
    { label: 'NPV / 60 МЕСЯЦЕВ', value: money(kpis.npv), note: `Ставка ${formatPercent(result.inputs.discountRate, 0)}`, target: 'statements' as ScreenKey },
    { label: 'IRR / XIRR', value: formatPercent(kpis.irr, 0), note: 'Потоки без финансовых операций', target: 'statements' as ScreenKey },
    { label: 'СРОК ОКУПАЕМОСТИ', value: kpis.payback ? `${kpis.payback} мес.` : 'Вне горизонта', note: 'Накопленный FCF становится положительным', target: 'statements' as ScreenKey },
    { label: 'ПИК ФИНАНСИРОВАНИЯ', value: money(result.financingAmount), note: `Кредитная ставка ${formatPercent(result.inputs.interestRate, 0)}`, target: 'funding' as ScreenKey },
    { label: 'PI / ИНДЕКС ДОХОДНОСТИ', value: `${kpis.pi.toLocaleString('ru-RU', { maximumFractionDigits: 2 })}×`, note: 'Чистая прибыль / финансовые поступления', target: 'statements' as ScreenKey },
    { label: 'FCF / НАКОПЛЕННО', value: money(kpis.fcf), note: 'Без финансовых операций', target: 'statements' as ScreenKey },
  ]
  const annual = annualize(result)
  const lastYear = annual[annual.length - 1]
  return <>
    <PageHead eyebrow="D-01 / INVESTMENT OVERVIEW" title="Инвестиционный обзор" description="Помесячная модель цифрового продукта: от этапов разработки до свободного денежного потока." action={<div className="source-stamp"><FileSpreadsheet size={16} /><span>Источник: загруженная книга<br /><b>60 месяцев · 6 листов</b></span></div>} />
    <div className="kpi-grid">{cards.map((card) => <button className="kpi-card" key={card.label} onClick={() => onNavigate(card.target)}><span>{card.label}</span><strong>{card.value}</strong><small>{card.note}</small><em>Открыть расчёт <ArrowUpRight size={13} /></em></button>)}</div>
    <div className="context-strip"><div><span>Запуск продаж</span><b>{result.dates[result.inputs.launchMonth - 1].toLocaleDateString('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' })}</b></div><div><span>Цена продажи</span><b>{money(result.price)}</b></div><div><span>Выручка последнего года</span><b>{money(lastYear.revenue)}</b></div><div><span>Чистая прибыль последнего года</span><b className={lastYear.netProfit >= 0 ? 'positive-text' : 'negative-text'}>{money(lastYear.netProfit)}</b></div></div>
    <div className="charts-grid">
      <ChartPanel title="Выручка и чистая прибыль" subtitle="Годовая агрегация помесячной модели" columns={['Год', 'Выручка', 'Чистая прибыль', 'FCF']} rows={chartTableRows(result)}><RevenueProfitChart result={result} /></ChartPanel>
      <ChartPanel title="Свободный денежный поток" subtitle="FCF за год и накопительным итогом" columns={['Год', 'Выручка', 'Чистая прибыль', 'FCF']} rows={chartTableRows(result)}><CashFlowChart result={result} /></ChartPanel>
      <ChartPanel title="Структура расходов" subtitle="ФОТ, переменные, постоянные и амортизация" columns={['Год', 'ФОТ', 'Переменные', 'Постоянные', 'Амортизация']} rows={expenseTableRows(result)}><ExpenseStructureChart result={result} /></ChartPanel>
      <ChartPanel title="Долг и погашение" subtitle="Остаток долга и ежемесячный платёж" columns={['Месяц', 'Остаток долга', 'Погашение', 'Проценты']} rows={debtTableRows(result)}><DebtChart result={result} /></ChartPanel>
    </div>
  </>
}

export function PlanScreen({ inputs, result, onInputs }: ScreenProps) {
  const update = <K extends keyof ModelInputs>(key: K, value: ModelInputs[K]) => onInputs({ ...inputs, [key]: value })
  const initialCapex = inputs.capex.reduce((sum, item) => sum + item.count * item.price, 0)
  const stageNames = ['Планирование и анализ требований', 'Определение требований', 'Проектирование архитектуры', 'Разработка продукта', 'Тестирование и интеграция продукта', 'Развёртывание и обслуживание продуктов']
  const launch = inputs.launchMonth
  const developmentEnd = Math.max(1, launch - 1)
  const stageBoundary = (fraction: number) => Math.max(1, Math.min(developmentEnd, Math.round(developmentEnd * fraction)))
  const ranges = [[1, stageBoundary(.12)], [stageBoundary(.12), stageBoundary(.25)], [stageBoundary(.25), stageBoundary(.38)], [stageBoundary(.38), stageBoundary(.72)], [stageBoundary(.72), developmentEnd], [launch, inputs.horizon]]
  return <>
    <PageHead eyebrow="P-01 / PROJECT PLAN" title="План проекта и капитальные затраты" description="Горизонт, месяц коммерческого запуска, этапы SDLC и график приобретения активов." />
    <div className="form-grid four">
      <label className="field span-two"><span>Название проекта</span><input value={inputs.projectName} onChange={(event) => update('projectName', event.target.value)} /></label>
      <label className="field"><span>Начало модели</span><input type="month" value={inputs.startDate.slice(0, 7)} onChange={(event) => update('startDate', `${event.target.value}-01`)} /></label>
      <label className="field"><span>Горизонт</span><select value={inputs.horizon} onChange={(event) => update('horizon', Number(event.target.value))}><option value={36}>36 месяцев</option><option value={48}>48 месяцев</option><option value={60}>60 месяцев</option></select></label>
      <NumberField label="Месяц запуска продаж" value={inputs.launchMonth} onChange={(value) => update('launchMonth', value)} min={1} />
    </div>
    <Panel title="Этапы SDLC" subtitle="Демонстрационная декомпозиция этапов из книги; границы зависят от месяца запуска">
      <div className="gantt-scale">{[0, 12, 24, 36, 48, 60].filter((month) => month <= inputs.horizon).map((month) => <span key={month} style={{ left: `${month / inputs.horizon * 100}%` }}>{month} мес.</span>)}</div>
      <div className="gantt">{stageNames.map((name, index) => {
        const [start, end] = ranges[index]
        return <div className="gantt-row" key={name}><span>{String(index + 1).padStart(2, '0')}</span><b>{name}</b><div className="gantt-track"><i className={index === 5 ? 'live' : ''} style={{ left: `${(start - 1) / inputs.horizon * 100}%`, width: `${Math.max(1, end - start + 1) / inputs.horizon * 100}%` }} /></div><em>{start}–{end}</em></div>
      })}</div>
    </Panel>
    <Panel title="CAPEX и амортизация" subtitle="Повторная закупка происходит в месяц, кратный сроку службы, как в исходной книге">
      <div className="metric-row"><MiniMetric label="Первоначальный CAPEX" value={money(initialCapex)} /><MiniMetric label="Амортизация в месяц" value={money(result.depreciation[0])} /><MiniMetric label="CAPEX за горизонт" value={money(result.capex.reduce((sum, value) => sum + value, 0))} /></div>
      <div className="table-scroll"><table className="data-table editable-table"><thead><tr><th>Актив</th><th>Количество</th><th>Цена за единицу</th><th>Срок службы, мес.</th><th>Первоначальная сумма</th><th>Амортизация / мес.</th></tr></thead><tbody>{inputs.capex.map((item, index) => <tr key={item.id}><td>{item.name}</td><td><input aria-label={`Количество: ${item.name}`} type="number" min="0" value={item.count} onChange={(event) => {
        const capex = [...inputs.capex]; capex[index] = { ...item, count: Number(event.target.value) }; update('capex', capex)
      }} /></td><td><input aria-label={`Цена: ${item.name}`} type="number" min="0" value={item.price} onChange={(event) => {
        const capex = [...inputs.capex]; capex[index] = { ...item, price: Number(event.target.value) }; update('capex', capex)
      }} /></td><td><input aria-label={`Срок службы: ${item.name}`} type="number" min="1" value={item.life} onChange={(event) => {
        const capex = [...inputs.capex]; capex[index] = { ...item, life: Number(event.target.value) }; update('capex', capex)
      }} /></td><td className="number-cell">{money(item.count * item.price)}</td><td className="number-cell">{money(item.life > 0 ? item.count * item.price / item.life : 0)}</td></tr>)}</tbody></table></div>
    </Panel>
  </>
}

export function TeamScreen({ inputs, result, onInputs }: ScreenProps) {
  const [query, setQuery] = useState('')
  const visibleRoles = inputs.roles.filter((role) => role.name.toLowerCase().includes(query.toLowerCase()))
  const totalCount = inputs.roles.reduce((sum, role) => sum + role.count, 0)
  const monthlyAtLaunch = result.payroll[inputs.launchMonth - 1] || 0
  const updateRole = (id: string, field: 'count' | 'netSalary', value: number) => {
    onInputs({ ...inputs, roles: inputs.roles.map((role) => role.id === id ? { ...role, [field]: value } : role) })
  }
  return <>
    <PageHead eyebrow="H-01 / PAYROLL" title="Команда и фонд оплаты труда" description="Численность, зарплата на руки и график выхода сотрудников из исходной книги. Налоги и взносы воспроизводят коэффициенты модели." action={<label className="search-field"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Найти должность" /></label>} />
    <div className="metric-row four"><MiniMetric label="Штат по справочнику" value={`${totalCount.toLocaleString('ru-RU')} чел.`} /><MiniMetric label="ФОТ в месяц запуска" value={money(monthlyAtLaunch)} /><MiniMetric label="ФОТ последнего месяца" value={money(result.payroll[result.payroll.length - 1])} /><MiniMetric label="ФОТ за горизонт" value={money(result.payroll.reduce((sum, value) => sum + value, 0))} /></div>
    <div className="two-columns wide-left">
      <Panel title="Штатное расписание" subtitle={`${visibleRoles.length} из ${inputs.roles.length} позиций · редактируемые поля отмечены цветом`}>
        <div className="table-scroll team-table"><table className="data-table editable-table"><thead><tr><th>Должность</th><th>Количество</th><th>На руки сотруднику / мес.</th><th>Полный ФОТ на сотрудника</th><th>Источник</th></tr></thead><tbody>{visibleRoles.map((role) => <tr key={role.id}><td>{role.name}</td><td><input aria-label={`Численность: ${role.name}`} type="number" min="0" value={role.count} onChange={(event) => updateRole(role.id, 'count', Number(event.target.value))} /></td><td><input aria-label={`Зарплата: ${role.name}`} type="number" min="0" step="10000" value={role.netSalary} onChange={(event) => updateRole(role.id, 'netSalary', Number(event.target.value))} /></td><td className="number-cell">{money(role.netSalary / 0.87 * 1.302)}</td><td><span className="source-badge">EXCEL</span></td></tr>)}</tbody></table></div>
      </Panel>
      <div className="side-stack"><Panel title="ФОТ по месяцам" subtitle="Учитывается график фактического выхода сотрудников"><div className="side-chart"><PayrollChart result={result} /></div></Panel><Panel title="Формула начисления"><div className="formula-block"><code>ФОТ = зарплата на руки / 0,87 × 1,302 × численность</code><p>Коэффициенты взяты из книги. Для рабочего расчёта налоговые правила и состав взносов должны пройти отдельную проверку.</p></div></Panel></div>
    </div>
  </>
}

export function CommercialScreen({ inputs, result, onInputs }: ScreenProps) {
  const update = <K extends keyof ModelInputs>(key: K, value: ModelInputs[K]) => onInputs({ ...inputs, [key]: value })
  const launchRevenue = result.revenueGross[inputs.launchMonth - 1] || 0
  const averageSales = result.sales.filter((value) => value > 0).reduce((sum, value, _, array) => sum + value / array.length, 0)
  return <>
    <PageHead eyebrow="C-01 / REVENUE & COSTS" title="Выручка и операционные расходы" description="Продажи, ценообразование через полную себестоимость, переменные затраты на продажу и постоянные расходы." />
    <div className="two-columns wide-left">
      <div className="side-stack">
        <Panel title="Драйверы продаж и цены" subtitle="Цена пересчитывается от средней полной себестоимости и целевой маржи">
          <div className="form-grid three">
            <NumberField label="Продажи на старте" value={inputs.startSales} onChange={(value) => update('startSales', value)} suffix="шт / мес." min={0} />
            <PercentField label="Рост продаж в месяц" value={inputs.monthlyGrowth} onChange={(value) => update('monthlyGrowth', value)} />
            <PercentField label="Наценка на себестоимость" value={inputs.margin} onChange={(value) => update('margin', value)} step={5} />
          </div>
          <div className="metric-row three compact-metrics"><MiniMetric label="Расчётная цена" value={money(result.price)} /><MiniMetric label="Средние продажи" value={`${Math.round(averageSales).toLocaleString('ru-RU')} шт.`} /><MiniMetric label="Выручка месяца запуска" value={money(launchRevenue)} /></div>
        </Panel>
        <Panel title="Переменные расходы на одну продажу">
          <div className="form-grid three"><NumberField label="Маркетинг" value={inputs.marketingPerSale} onChange={(value) => update('marketingPerSale', value)} suffix="₽" min={0} /><NumberField label="API" value={inputs.apiPerSale} onChange={(value) => update('apiPerSale', value)} suffix="₽" min={0} /><NumberField label="Платёжная комиссия" value={inputs.feePerSale} onChange={(value) => update('feePerSale', value)} suffix="₽" min={0} /></div>
        </Panel>
        <Panel title="Постоянные и периодические расходы">
          <div className="form-grid three"><NumberField label="Аренда серверной / мес." value={inputs.rent} onChange={(value) => update('rent', value)} suffix="₽" min={0} /><NumberField label="Коммунальные услуги / мес." value={inputs.utilities} onChange={(value) => update('utilities', value)} suffix="₽" min={0} /><NumberField label="Телекоммуникации / мес." value={inputs.telecom} onChange={(value) => update('telecom', value)} suffix="₽" min={0} /><NumberField label="Лицензии / год" value={inputs.annualLicenses} onChange={(value) => update('annualLicenses', value)} suffix="₽" min={0} /><NumberField label="Страхование / год" value={inputs.annualInsurance} onChange={(value) => update('annualInsurance', value)} suffix="₽" min={0} /></div>
        </Panel>
      </div>
      <div className="side-stack sticky-side"><Panel title="Помесячная динамика" subtitle="Выручка с НДС и полные расходы"><div className="tall-chart"><MonthlyRevenueChart result={result} /></div></Panel><Panel title="Логика ценообразования"><div className="formula-block"><code>Цена = средняя полная себестоимость / средние продажи × (1 + маржа)</code><p>Расходы включают ФОТ, амортизацию, постоянные и переменные компоненты. Изменения вступают в результат после запуска пересчёта.</p></div></Panel></div>
    </div>
  </>
}

export function FundingScreen({ inputs, result, onInputs }: ScreenProps) {
  const update = <K extends keyof ModelInputs>(key: K, value: ModelInputs[K]) => onInputs({ ...inputs, [key]: value })
  return <>
    <PageHead eyebrow="F-01 / FUNDING & TAX" title="Финансирование, долг и налоги" description="Потребность в финансировании, капитализация процентов до запуска и равномерное погашение после начала продаж." />
    <div className="form-grid four"><PercentField label="Годовая ставка кредита" value={inputs.interestRate} onChange={(value) => update('interestRate', value)} /><PercentField label="Ставка дисконтирования" value={inputs.discountRate} onChange={(value) => update('discountRate', value)} step={1} /><label className="field"><span>Исходный налоговый режим</span><select value={inputs.taxMode} onChange={(event) => update('taxMode', event.target.value as ModelInputs['taxMode'])}><option value="USN">УСН доходы минус расходы</option><option value="OSN">ОСН</option></select></label><div className="field readonly-field"><span>Режим последнего месяца</span><strong>{result.regimes[result.regimes.length - 1]}</strong></div></div>
    <div className="metric-row four"><MiniMetric label="Сумма финансирования" value={money(result.financingAmount)} /><MiniMetric label="Основной долг / мес." value={money(result.monthlyPrincipal)} /><MiniMetric label="Проценты / мес. после запуска" value={money(result.monthlyInterest)} /><MiniMetric label="Остаток долга в конце" value={money(Math.abs(result.debt[result.debt.length - 1]))} tone="positive" /></div>
    <div className="two-columns wide-left"><ChartPanel title="График долга" subtitle="Остаток основного долга и погашение по месяцам" columns={['Месяц', 'Остаток долга', 'Погашение', 'Проценты']} rows={debtTableRows(result)}><DebtChart result={result} /></ChartPanel><Panel title="Налоговая логика книги"><div className="rule-list"><div><span>01</span><p>Для УСН учитываются переходы НДС 0 %, 5 % и 7 % по годовой выручке.</p></div><div><span>02</span><p>При превышении заданного в книге порога применяется переход на ОСН.</p></div><div><span>03</span><p>Налог УСН составляет 15 % положительной прибыли до налогообложения, на ОСН используется 25 %.</p></div></div><div className="warning-note"><ShieldCheck size={16} /><span>Ставки и пороги воспроизведены из пользовательского файла. Перед реальным расчётом их актуальность проверяется по официальным источникам.</span></div></Panel></div>
  </>
}

export function StatementsScreen({ result }: ScreenProps) {
  const [month, setMonth] = useState(Math.min(result.inputs.launchMonth - 1, result.dates.length - 1))
  const annual = annualize(result)
  const annualPL = Array.from({ length: Math.ceil(result.dates.length / 12) }, (_, yearIndex) => {
    const start = yearIndex * 12
    const end = Math.min(start + 12, result.dates.length)
    const sum = (series: number[]) => series.slice(start, end).reduce((total, value) => total + value, 0)
    return { year: result.dates[start].getUTCFullYear(), revenue: sum(result.revenueNet), cogs: sum(result.cogs), commercial: sum(result.commercial), interest: sum(result.interestPL), pbt: sum(result.pbt), tax: sum(result.incomeTax), profit: sum(result.netProfit) }
  })
  const index = Math.min(month, result.dates.length - 1)
  return <>
    <PageHead eyebrow="R-01 / P&L + CASH FLOW" title="ОФР и отчёт о движении денежных средств" description="Годовая агрегация помесячного расчёта и детализация выбранного месяца." action={<label className="month-selector"><span>Месяц</span><select value={index} onChange={(event) => setMonth(Number(event.target.value))}>{result.dates.map((date, dateIndex) => <option key={dateIndex} value={dateIndex}>{date.toLocaleDateString('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' })}</option>)}</select></label>} />
    <div className="metric-row four"><MiniMetric label="Выручка месяца без НДС" value={money(result.revenueNet[index])} /><MiniMetric label="Чистая прибыль месяца" value={money(result.netProfit[index])} tone={result.netProfit[index] >= 0 ? 'positive' : 'negative'} /><MiniMetric label="FCF месяца" value={money(result.cashNoFinancing[index])} tone={result.cashNoFinancing[index] >= 0 ? 'positive' : 'negative'} /><MiniMetric label="ДДС накопительно" value={money(result.cashCumulative[index])} /></div>
    <Panel title="Годовая инвестиционная таблица" subtitle="Денежные потоки без финансовых операций используются для NPV, IRR и окупаемости"><div className="table-scroll"><table className="data-table"><thead><tr><th>Год</th><th>Выручка без НДС</th><th>Расходы</th><th>Чистая прибыль</th><th>FCF</th><th>Финансирование</th><th>Погашение долга</th><th>ДДС накопительно</th></tr></thead><tbody>{annual.map((row) => <tr key={row.year}><td className="number-cell">{row.year}</td><td>{money(row.revenue)}</td><td>{money(row.expenses)}</td><td className={row.netProfit < 0 ? 'negative-text' : 'positive-text'}>{money(row.netProfit)}</td><td className={row.fcf < 0 ? 'negative-text' : 'positive-text'}>{money(row.fcf)}</td><td>{money(row.financing)}</td><td>{money(row.debtPayment)}</td><td>{money(row.closingCash)}</td></tr>)}</tbody></table></div></Panel>
    <Panel title="Отчёт о финансовых результатах" subtitle="Знаки расходов соответствуют представлению в исходной книге"><div className="table-scroll"><table className="data-table"><thead><tr><th>Год</th><th>Выручка</th><th>Себестоимость</th><th>Коммерческие расходы</th><th>Проценты</th><th>Прибыль до налога</th><th>Налог</th><th>Чистая прибыль</th></tr></thead><tbody>{annualPL.map((row) => <tr key={row.year}><td className="number-cell">{row.year}</td><td>{money(row.revenue)}</td><td>{money(row.cogs)}</td><td>{money(row.commercial)}</td><td>{money(row.interest)}</td><td>{money(row.pbt)}</td><td>{money(row.tax)}</td><td className={row.profit < 0 ? 'negative-text' : 'positive-text'}>{money(row.profit)}</td></tr>)}</tbody></table></div></Panel>
  </>
}

const researchTasks = [
  { id: '01', title: 'Оплата труда и состав команды', field: 'Команда и ФОТ', query: 'зарплаты IT-специалистов, регион проекта, текущий период', source: 'Официальная статистика и открытые отраслевые обзоры' },
  { id: '02', title: 'Стоимость инфраструктуры', field: 'API, маркетинг, комиссии', query: 'публичные тарифы поставщиков и условия использования', source: 'Официальные тарифные страницы поставщиков' },
  { id: '03', title: 'Динамика спроса', field: 'Продажи и темп роста', query: 'объём рынка, темп роста, сегмент и география продукта', source: 'Статистика, отчётность компаний и исследования рынка' },
]

export function ResearchScreen() {
  const [query, setQuery] = useState('Проверить допущения цифрового продукта: зарплаты команды, стоимость API и темп роста продаж')
  const [planned, setPlanned] = useState(false)
  const [status, setStatus] = useState<'idle' | 'running' | 'done'>('idle')
  const [sources, setSources] = useState({ official: true, reports: true, industry: true })
  const plan = () => { setPlanned(true); setStatus('idle') }
  const run = () => {
    setStatus('running')
    window.setTimeout(() => setStatus('done'), 1200)
  }
  return <>
    <PageHead eyebrow="AI-01 / OPEN SOURCE RESEARCH" title="ИИ-исследование допущений" description="Визуальный контур поиска, извлечения и подтверждения внешних данных. Реальные сетевые запросы в прототипе не выполняются." action={<span className="demo-badge">DEMO / БЕЗ ПОДКЛЮЧЕНИЯ</span>} />
    <div className="two-columns research-layout">
      <div className="side-stack">
        <Panel title="Исследовательская задача" subtitle="LLM получает только разрешённый контекст и не меняет подтверждённые значения самостоятельно">
          <label className="field"><span>Что нужно проверить</span><textarea rows={4} value={query} onChange={(event) => setQuery(event.target.value)} /></label>
          <div className="source-options">{([['official', 'Официальная статистика'], ['reports', 'Отчётность и тарифы'], ['industry', 'Отраслевые исследования']] as const).map(([key, label]) => <label key={key}><input type="checkbox" checked={sources[key]} onChange={(event) => setSources({ ...sources, [key]: event.target.checked })} /><span>{label}</span></label>)}</div>
          <button className="button primary" onClick={plan} disabled={!query.trim() || !Object.values(sources).some(Boolean)}><BookOpen size={15} />Сформировать план поиска</button>
        </Panel>
        {planned && <Panel title="План исследования" subtitle="Три направления связаны с конкретными полями Excel-модели"><div className="research-actions"><span>{status === 'running' ? 'Выполняется демонстрация поиска…' : status === 'done' ? 'Демонстрация завершена. Допущения не изменены.' : 'План готов к показу пользовательского сценария.'}</span><button className="button secondary" onClick={run} disabled={status === 'running'}>{status === 'running' ? 'Поиск…' : 'Запустить демо-поиск'}</button></div></Panel>}
      </div>
      <Panel title="Карточки проверки" subtitle={planned ? 'Состояние каждого направления и будущая карточка источника' : 'Сначала сформируйте план поиска'}>
        <div className="research-list">{researchTasks.map((task) => <article className={`research-card ${status === 'running' ? 'is-running' : ''}`} key={task.id}><div className="research-card-top"><span>{task.id}</span><em>{!planned ? 'НЕ ЗАПЛАНИРОВАНО' : status === 'running' ? 'ПОИСК' : status === 'done' ? 'ДЕМО-РЕЗУЛЬТАТ' : 'ГОТОВО К ПОИСКУ'}</em></div><h3>{task.title}</h3><dl><div><dt>Поле модели</dt><dd>{task.field}</dd></div><div><dt>Запрос</dt><dd>{task.query}</dd></div><div><dt>Источники</dt><dd>{task.source}</dd></div></dl>{status === 'done' && <div className="source-placeholder"><Database size={16} /><span>В рабочей версии здесь появятся издатель, дата, период, ссылка, цитата и предлагаемый диапазон.</span></div>}</article>)}</div>
      </Panel>
    </div>
    <div className="control-flow"><div><Check size={15} /><span>Факт из источника</span></div><div><Check size={15} /><span>Гипотеза LLM</span></div><div><Check size={15} /><span>Значение пользователя</span></div><div><ExternalLink size={15} /><span>Источник открывается отдельно</span></div></div>
  </>
}
