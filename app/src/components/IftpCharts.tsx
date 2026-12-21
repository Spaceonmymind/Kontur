import { Bar, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ReactNode } from 'react'

function formatMoney(value: number, compact = true) {
  if (!Number.isFinite(value)) return '—'
  const absolute = Math.abs(value)
  if (compact && absolute >= 1e9) return `${(value / 1e9).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} млрд ₽`
  if (compact && absolute >= 1e6) return `${(value / 1e6).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} млн ₽`
  return `${Math.round(value).toLocaleString('ru-RU')} ₽`
}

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
