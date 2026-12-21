import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ReactNode } from 'react'
import { annualize, formatMoney, type ModelResult } from '../lib/iftpModel'
import { monthLabel } from '../lib/iftpChartData'

const colors = { amber: '#F5A623', orange: '#FF8C00', green: '#35C48D', red: '#FF5C5C', grid: '#2A323A', text: '#93A1AD', slate: '#728B9B', primary: '#E7ECEF' }

type MoneyTooltipItem = {
  dataKey?: string | number
  name?: string | number
  value?: string | number
  color?: string
  fill?: string
}

function MoneyTooltip({ active, payload, label }: { active?: boolean; payload?: MoneyTooltipItem[]; label?: ReactNode }) {
  if (!active || !payload?.length) return null
  return <div className="chart-tooltip"><strong>{label}</strong>{payload.map((item, index) => <div key={item.dataKey ?? index}><span style={{ color: item.color || item.fill }}>{item.name}</span><b>{formatMoney(Number(item.value))}</b></div>)}</div>
}

const axisTick = { fill: colors.text, fontSize: 10, fontFamily: 'IBM Plex Mono' }
const moneyTick = (value: number) => formatMoney(value).replace(' ₽', '')
const chartMargin = { top: 12, right: 10, left: 0, bottom: 0 }

export function RevenueProfitChart({ result }: { result: ModelResult }) {
  const data = annualize(result).map((row) => ({ name: row.year, revenue: row.revenue, profit: row.netProfit }))
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} /><ReferenceLine y={0} stroke={colors.text} />
    <Bar dataKey="revenue" name="Выручка без НДС" fill={colors.amber} maxBarSize={42} />
    <Line dataKey="profit" name="Чистая прибыль" stroke={colors.green} strokeWidth={2} dot={{ r: 3, fill: colors.green }} />
  </ComposedChart></ResponsiveContainer>
}

export function CashFlowChart({ result }: { result: ModelResult }) {
  const annual = annualize(result)
  const data = annual.map((row, index) => ({ name: row.year, fcf: row.fcf, cumulative: result.cashNoFinancingCumulative[Math.min((index + 1) * 12, result.dates.length) - 1] }))
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} /><ReferenceLine y={0} stroke={colors.text} />
    <Bar dataKey="fcf" name="FCF за год" maxBarSize={38}>{data.map((entry) => <Cell key={entry.name} fill={entry.fcf < 0 ? colors.red : colors.green} />)}</Bar>
    <Line dataKey="cumulative" name="FCF накопительно" stroke={colors.amber} strokeWidth={2} dot={{ r: 3, fill: colors.amber }} />
  </ComposedChart></ResponsiveContainer>
}

export function ExpenseStructureChart({ result }: { result: ModelResult }) {
  const data = Array.from({ length: Math.ceil(result.dates.length / 12) }, (_, yearIndex) => {
    const start = yearIndex * 12
    const end = Math.min(start + 12, result.dates.length)
    const sum = (series: number[]) => series.slice(start, end).reduce((total, value) => total + value, 0)
    return { name: result.dates[start].getUTCFullYear(), payroll: sum(result.payroll), variable: sum(result.marketing) + sum(result.api) + sum(result.fees), fixed: sum(result.fixed) + sum(result.insurance) + sum(result.licenses), depreciation: sum(result.depreciation) }
  })
  return <ResponsiveContainer width="100%" height="100%"><BarChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} />
    <Bar dataKey="payroll" name="ФОТ" stackId="cost" fill={colors.amber} maxBarSize={44} />
    <Bar dataKey="variable" name="Переменные" stackId="cost" fill={colors.orange} maxBarSize={44} />
    <Bar dataKey="fixed" name="Постоянные" stackId="cost" fill={colors.slate} maxBarSize={44} />
    <Bar dataKey="depreciation" name="Амортизация" stackId="cost" fill={colors.primary} maxBarSize={44} />
  </BarChart></ResponsiveContainer>
}

export function DebtChart({ result }: { result: ModelResult }) {
  const data = result.dates.map((date, index) => ({ name: monthLabel(date), debt: Math.max(0, result.debt[index]), payment: -result.debtPayment[index] }))
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} interval={11} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} />
    <Bar dataKey="payment" name="Погашение долга" fill={colors.slate} maxBarSize={12} />
    <Line dataKey="debt" name="Остаток долга" stroke={colors.orange} strokeWidth={2} dot={false} />
  </ComposedChart></ResponsiveContainer>
}

export function PayrollChart({ result }: { result: ModelResult }) {
  const data = result.dates.map((date, index) => ({ name: monthLabel(date), payroll: result.payroll[index] }))
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} interval={11} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} />
    <Line dataKey="payroll" name="ФОТ в месяц" stroke={colors.amber} strokeWidth={2} dot={false} />
  </ComposedChart></ResponsiveContainer>
}

export function MonthlyRevenueChart({ result }: { result: ModelResult }) {
  const data = result.dates.map((date, index) => ({ name: monthLabel(date), revenue: result.revenueGross[index], expenses: result.expenses[index] }))
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="name" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} interval={11} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} /><ReferenceLine y={0} stroke={colors.text} />
    <Line dataKey="revenue" name="Выручка с НДС" stroke={colors.green} strokeWidth={2} dot={false} />
    <Line dataKey="expenses" name="Расходы" stroke={colors.orange} strokeWidth={2} dot={false} />
  </ComposedChart></ResponsiveContainer>
}


export function SavedSeriesChart({ data, columns }: {
  data: Record<string, number | string | null>[]
  columns: [string, string][]
}) {
  const palette = [colors.amber, colors.green, colors.slate, colors.orange, colors.primary, colors.red, colors.text]
  return <ResponsiveContainer width="100%" height="100%"><ComposedChart data={data} margin={chartMargin}>
    <CartesianGrid stroke={colors.grid} vertical={false} strokeDasharray="2 3" />
    <XAxis dataKey="period" tick={axisTick} axisLine={{ stroke: colors.grid }} tickLine={false} />
    <YAxis tick={axisTick} tickFormatter={moneyTick} width={78} axisLine={false} tickLine={false} />
    <Tooltip content={<MoneyTooltip />} cursor={{ fill: '#ffffff08' }} />
    <ReferenceLine y={0} stroke={colors.text} />
    {columns.map(([key, title], index) => key === 'revenue'
      ? <Bar key={key} dataKey={key} name={title} fill={palette[index]} maxBarSize={42} />
      : <Line key={key} dataKey={key} name={title} stroke={palette[index]} strokeWidth={2} dot={false} />)}
  </ComposedChart></ResponsiveContainer>
}
