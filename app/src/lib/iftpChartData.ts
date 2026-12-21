import { annualize, formatMoney, type ModelResult } from './iftpModel'

const monthNames = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

export function monthLabel(date: Date) {
  return `${monthNames[date.getUTCMonth()]} ${String(date.getUTCFullYear()).slice(2)}`
}

export function chartTableRows(result: ModelResult) {
  return annualize(result).map((row) => [row.year, formatMoney(row.revenue), formatMoney(row.netProfit), formatMoney(row.fcf)])
}

export function expenseTableRows(result: ModelResult) {
  return Array.from({ length: Math.ceil(result.dates.length / 12) }, (_, yearIndex) => {
    const start = yearIndex * 12
    const end = Math.min(start + 12, result.dates.length)
    const sum = (series: number[]) => series.slice(start, end).reduce((total, value) => total + value, 0)
    return [
      result.dates[start].getUTCFullYear(),
      formatMoney(sum(result.payroll)),
      formatMoney(sum(result.marketing) + sum(result.api) + sum(result.fees)),
      formatMoney(sum(result.fixed) + sum(result.insurance) + sum(result.licenses)),
      formatMoney(sum(result.depreciation)),
    ]
  })
}

export function debtTableRows(result: ModelResult) {
  return result.dates.map((date, index) => [
    monthLabel(date),
    formatMoney(Math.max(0, result.debt[index])),
    formatMoney(result.debtPayment[index]),
    formatMoney(result.interestPL[index]),
  ])
}
