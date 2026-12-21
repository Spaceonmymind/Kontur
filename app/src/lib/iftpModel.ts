import baseline from '../data/iftpBaseline.json'

export type ScenarioId = 'negative' | 'base' | 'positive'
export type TaxMode = 'USN' | 'OSN'
export type CapexInput = { id: string; name: string; count: number; price: number; life: number }
export type RoleInput = { id: string; name: string; count: number; netSalary: number }

export type ModelInputs = {
  projectName: string
  startDate: string
  horizon: number
  launchMonth: number
  startSales: number
  monthlyGrowth: number
  margin: number
  marketingPerSale: number
  apiPerSale: number
  feePerSale: number
  rent: number
  utilities: number
  telecom: number
  annualLicenses: number
  annualInsurance: number
  interestRate: number
  discountRate: number
  taxMode: TaxMode
  capex: CapexInput[]
  roles: RoleInput[]
}

export type ModelResult = ReturnType<typeof calculateIftpModel>

export const scenarioMeta: Record<ScenarioId, { name: string; short: string; description: string }> = {
  negative: { name: 'Негативный', short: 'NEG', description: 'Продажи −20 %, темп −0,5 п.п., переменные расходы +10 %, ФОТ +5 %' },
  base: { name: 'Базовый', short: 'BASE', description: 'Допущения и налоговые правила загруженной книги' },
  positive: { name: 'Позитивный', short: 'POS', description: 'Продажи +20 %, темп +0,5 п.п., переменные расходы −5 %, ФОТ −2 %' },
}

export const defaultInputs: ModelInputs = {
  projectName: 'Цифровой продукт ИФТП',
  startDate: '2027-01-01',
  horizon: 60,
  launchMonth: 18,
  startSales: 70000,
  monthlyGrowth: 0.01,
  margin: 1.5,
  marketingPerSale: 100,
  apiPerSale: 25,
  feePerSale: 5,
  rent: 100000,
  utilities: 10000,
  telecom: 50000,
  annualLicenses: 1500000,
  annualInsurance: 1500000,
  interestRate: 0.2,
  discountRate: 0.35,
  taxMode: 'USN',
  capex: [
    { id: 'server', name: 'Сервер', count: 10, price: 1000000, life: 61 },
    { id: 'laptop', name: 'Ноутбук', count: 20, price: 200000, life: 36 },
    { id: 'software', name: 'Лицензия ПО', count: 20, price: 20000, life: 61 },
  ],
  roles: baseline.roles.map((role) => ({ id: role.id, name: role.name, count: role.count, netSalary: role.netSalary })),
}

function addMonths(start: string, amount: number) {
  const [year, month] = start.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1 + amount, 1))
}

function npv(rate: number, values: number[]) {
  return values.reduce((sum, value, index) => sum + value / Math.pow(1 + rate, index + 1), 0)
}

function xnpv(rate: number, values: number[], dates: Date[]) {
  const start = dates[0].getTime()
  return values.reduce((sum, value, index) => {
    const years = (dates[index].getTime() - start) / (365 * 24 * 60 * 60 * 1000)
    return sum + value / Math.pow(1 + rate, years)
  }, 0)
}

function xirr(values: number[], dates: Date[]) {
  if (!values.some((value) => value > 0) || !values.some((value) => value < 0)) return 0
  let low = -0.9999
  let high = 10
  let lowValue = xnpv(low, values, dates)
  let highValue = xnpv(high, values, dates)
  if (lowValue * highValue > 0) return 0
  for (let iteration = 0; iteration < 160; iteration += 1) {
    const middle = (low + high) / 2
    const middleValue = xnpv(middle, values, dates)
    if (Math.abs(middleValue) < 0.01) return middle
    if (lowValue * middleValue <= 0) {
      high = middle
      highValue = middleValue
    } else {
      low = middle
      lowValue = middleValue
    }
  }
  return (low + high) / 2
}

export function calculateIftpModel(inputs: ModelInputs, scenarioId: ScenarioId) {
  const count = Math.max(1, Math.min(60, Math.round(inputs.horizon)))
  const launch = Math.max(1, Math.min(count, Math.round(inputs.launchMonth)))
  const salesMultiplier = scenarioId === 'negative' ? 0.8 : scenarioId === 'positive' ? 1.2 : 1
  const variableMultiplier = scenarioId === 'negative' ? 1.1 : scenarioId === 'positive' ? 0.95 : 1
  const payrollMultiplier = scenarioId === 'negative' ? 1.05 : scenarioId === 'positive' ? 0.98 : 1
  const fixedMultiplier = scenarioId === 'negative' ? 1.05 : scenarioId === 'positive' ? 0.98 : 1
  const growthDelta = scenarioId === 'negative' ? -0.005 : scenarioId === 'positive' ? 0.005 : 0
  const growth = Math.max(-0.99, inputs.monthlyGrowth + growthDelta)

  const dates = Array.from({ length: count }, (_, index) => addMonths(inputs.startDate, index))
  const sales: number[] = []
  const payroll: number[] = []
  const capex: number[] = []
  const depreciation: number[] = []
  const marketing: number[] = []
  const api: number[] = []
  const fees: number[] = []
  const fixed: number[] = []
  const insurance: number[] = []
  const licenses: number[] = []
  const expenses: number[] = []

  const depreciationPerMonth = inputs.capex.reduce((sum, item) => {
    return sum + (item.life > 0 ? item.count * item.price / item.life : 0)
  }, 0)

  for (let index = 0; index < count; index += 1) {
    const month = index + 1
    const previousSales = index > 0 ? sales[index - 1] : 0
    const monthSales = month < launch ? 0 : month === launch || previousSales === 0
      ? inputs.startSales * salesMultiplier
      : previousSales * (1 + growth)
    sales.push(monthSales)

    const monthPayroll = inputs.roles.reduce((sum, role) => {
      const source = baseline.roles.find((item) => item.id === role.id)
      const baselineCount = source?.count || 1
      const baselineHeadcount = source?.headcount[index] || 0
      const actualHeadcount = baselineHeadcount / baselineCount * role.count
      return sum + role.netSalary / 0.87 * 1.302 * actualHeadcount * payrollMultiplier
    }, 0)
    payroll.push(monthPayroll)

    const monthCapex = inputs.capex.reduce((sum, item) => {
      const scheduled = month === 1 || (item.life > 0 && month % item.life === 0)
      return sum + (scheduled ? item.count * item.price : 0)
    }, 0)
    capex.push(monthCapex)
    depreciation.push(depreciationPerMonth)
    marketing.push(monthSales * inputs.marketingPerSale * variableMultiplier)
    api.push(monthSales * inputs.apiPerSale * variableMultiplier)
    fees.push(monthSales * inputs.feePerSale * variableMultiplier)
    fixed.push((inputs.rent + inputs.utilities + inputs.telecom) * fixedMultiplier)
    // В исходной книге ячейка страхования месяца 60 пуста; сохраняем это правило для точной сверки.
    insurance.push(month % 12 === 0 && month < 60 ? inputs.annualInsurance * fixedMultiplier : 0)
    const monthLicenses = month % 12 === 0 ? inputs.annualLicenses * fixedMultiplier : 0
    licenses.push(monthLicenses)
    expenses.push(fixed[index] + monthLicenses + insurance[index] + payroll[index] + depreciation[index] + marketing[index] + api[index] + fees[index])
  }

  const positiveSales = sales.filter((value) => value > 0)
  const averageSales = positiveSales.length ? positiveSales.reduce((sum, value) => sum + value, 0) / positiveSales.length : 0
  const averageExpenses = expenses.reduce((sum, value) => sum + value, 0) / count
  const price = averageSales > 0 ? averageExpenses / averageSales * (1 + inputs.margin) : 0
  const revenueGross = sales.map((value) => value * price)
  const cashBeforeFinancing = revenueGross.map((revenue, index) => {
    const operatingCashExpenses = expenses[index] - depreciation[index]
    return revenue - operatingCashExpenses - capex[index]
  })

  const firstPositive = cashBeforeFinancing.findIndex((value) => value > 0)
  const financingAmount = firstPositive === 0 ? 0 : Math.abs(
    cashBeforeFinancing.slice(0, firstPositive < 0 ? count : firstPositive).reduce((sum, value) => sum + value, 0),
  )
  const debtPeriods = Math.max(1, count - launch + 1)
  const monthlyPrincipal = financingAmount / debtPeriods
  const debt: number[] = []
  const interest: number[] = []
  const interestCapitalized: number[] = []
  for (let index = 0; index < count; index += 1) {
    const hasPositive = cashBeforeFinancing.slice(0, index + 1).some((value) => value > 0)
    const openingDebt = index === 0 ? 0 : debt[index - 1]
    debt.push(hasPositive ? openingDebt - monthlyPrincipal : -cashBeforeFinancing.slice(0, index + 1).reduce((sum, value) => sum + value, 0))
    interest.push(debt[index] * inputs.interestRate / 12)
    if (index === 0) interestCapitalized.push(interest[index])
    else if (index + 1 < launch) interestCapitalized.push(interestCapitalized[index - 1] * (1 + inputs.interestRate / 12) + interest[index])
    else interestCapitalized.push(interestCapitalized[index - 1] + interest[index])
  }
  const monthlyInterest = Math.max(...interestCapitalized) / debtPeriods
  const interestPL = dates.map((_, index) => index + 1 < launch ? 0 : -monthlyInterest)
  const debtPayment = dates.map((_, index) => index + 1 < launch ? 0 : -monthlyPrincipal)
  const financingInflow = cashBeforeFinancing.map((value) => Math.max(0, -value))

  const revenueNet: number[] = []
  const cogs: number[] = []
  const commercial: number[] = []
  const pbt: number[] = []
  const incomeTax: number[] = []
  const netProfit: number[] = []
  const vatRate: number[] = []
  const vatPaid: number[] = []
  const regimes: string[] = []
  const cashPayments: number[] = []
  const netCash: number[] = []
  const cashNoFinancing: number[] = []
  const cashCumulative: number[] = []
  const cashNoFinancingCumulative: number[] = []

  for (let index = 0; index < count; index += 1) {
    const year = dates[index].getUTCFullYear()
    const annualRevenue = revenueGross.reduce((sum, value, candidate) => {
      return dates[candidate].getUTCFullYear() === year && candidate <= index ? sum + value : sum
    }, 0)
    const regime = inputs.taxMode === 'OSN' || annualRevenue > 518850000 ? 'ОСН' : 'УСН доходы минус расходы'
    const vat = inputs.taxMode === 'OSN' || annualRevenue > 518850000 ? 0.22 : annualRevenue > 28825000 ? 0.07 : annualRevenue > 20000000 ? 0.05 : 0
    regimes.push(regime)
    vatRate.push(vat)
    const month = index + 1
    const licenses = month % 12 === 0 ? inputs.annualLicenses * fixedMultiplier : 0
    const nonMarketingVariable = api[index] + fees[index]
    const denominator = 1 + (regime === 'ОСН' ? 0.22 : 0)
    revenueNet.push(revenueGross[index] / (1 + vat))
    cogs.push(-((fixed[index] + licenses + nonMarketingVariable) / denominator + payroll[index] + depreciation[index] + insurance[index]))
    commercial.push(-marketing[index] / denominator)
    pbt.push(revenueNet[index] + cogs[index] + commercial[index] + interestPL[index])
    const tax = regime === 'ОСН' ? Math.max(0, pbt[index]) * 0.25 : Math.max(0, pbt[index]) * 0.15
    incomeTax.push(tax)
    netProfit.push(pbt[index] - tax)
    const vatCostBase = fixed[index] + licenses + marketing[index] + nonMarketingVariable + capex[index]
    const vatBase = revenueGross[index] - vatCostBase
    const monthVat = vatBase < 0 ? 0 : (vat === 0.05 || vat === 0.07)
      ? revenueGross[index] / (1 + vat) * vat
      : vatBase / (1 + vat) * vat
    vatPaid.push(monthVat)
    const supplierPayments = fixed[index] + licenses + insurance[index] + marketing[index] + nonMarketingVariable
    cashPayments.push(-supplierPayments - payroll[index] + interestPL[index] - tax - monthVat)
    cashNoFinancing.push(revenueGross[index] + cashPayments[index] - capex[index])
    netCash.push(cashNoFinancing[index] + financingInflow[index] + debtPayment[index])
    cashCumulative.push(netCash[index] + (index ? cashCumulative[index - 1] : 0))
    cashNoFinancingCumulative.push(cashNoFinancing[index] + (index ? cashNoFinancingCumulative[index - 1] : 0))
  }

  const paybackIndex = cashNoFinancingCumulative.findIndex((value) => value > 1)
  const totalFinancingInflow = financingInflow.reduce((sum, value) => sum + value, 0)
  const totalReceipts = revenueGross.reduce((sum, value) => sum + value, 0)
  const fcf = cashNoFinancing.reduce((sum, value) => sum + value, 0)
  const kpis = {
    npv: npv(inputs.discountRate / 12, cashNoFinancing),
    irr: xirr(cashNoFinancing, dates),
    payback: paybackIndex < 0 ? 0 : paybackIndex + 1,
    roi: totalFinancingInflow ? ((totalReceipts - totalFinancingInflow) / totalFinancingInflow) / 12 : 0,
    pi: totalFinancingInflow ? netProfit.reduce((sum, value) => sum + value, 0) / totalFinancingInflow : 0,
    fcf,
  }

  return {
    inputs, scenarioId, dates, sales, price, revenueGross, revenueNet, expenses, payroll, depreciation,
    marketing, api, fees, fixed, insurance, licenses, capex, cashBeforeFinancing, financingAmount,
    monthlyPrincipal, monthlyInterest, debt, interest, interestCapitalized, interestPL, debtPayment,
    financingInflow, vatRate, vatPaid, regimes, cogs, commercial, pbt, incomeTax, netProfit,
    cashPayments, netCash, cashCumulative, cashNoFinancing, cashNoFinancingCumulative, kpis,
  }
}

export function validateInputs(inputs: ModelInputs) {
  const errors: string[] = []
  if (!inputs.projectName.trim()) errors.push('Укажите название проекта')
  if (!/^\d{4}-\d{2}-01$/.test(inputs.startDate) || Number.isNaN(addMonths(inputs.startDate, 0).getTime())) errors.push('Укажите корректный месяц начала модели')
  if (inputs.launchMonth < 1 || inputs.launchMonth > inputs.horizon) errors.push('Месяц запуска должен входить в горизонт')
  const numeric = [inputs.startSales, inputs.monthlyGrowth, inputs.margin, inputs.marketingPerSale,
    inputs.apiPerSale, inputs.feePerSale, inputs.rent, inputs.utilities, inputs.telecom,
    inputs.annualLicenses, inputs.annualInsurance, inputs.interestRate, inputs.discountRate]
  if (numeric.some((value) => !Number.isFinite(value))) errors.push('Проверьте числовые допущения')
  if (inputs.startSales < 0) errors.push('Стартовые продажи не могут быть отрицательными')
  if (inputs.monthlyGrowth <= -1) errors.push('Месячный темп должен быть больше −100 %')
  if (inputs.margin <= -1) errors.push('Маржа должна быть больше −100 %')
  const nonNegative = [inputs.marketingPerSale, inputs.apiPerSale, inputs.feePerSale, inputs.rent, inputs.utilities, inputs.telecom, inputs.annualLicenses, inputs.annualInsurance, inputs.interestRate, inputs.discountRate]
  if (nonNegative.some((value) => value < 0)) errors.push('Расходы и ставки не могут быть отрицательными')
  if (inputs.capex.some((item) => item.count < 0 || item.price < 0 || item.life <= 0)) errors.push('Проверьте CAPEX: количество и цена ≥ 0, срок службы > 0')
  if (inputs.roles.some((role) => role.count < 0 || role.netSalary < 0)) errors.push('Численность и зарплата не могут быть отрицательными')
  return errors
}

export function formatMoney(value: number, compact = true) {
  if (!Number.isFinite(value)) return '—'
  const absolute = Math.abs(value)
  if (compact && absolute >= 1e9) return `${(value / 1e9).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} млрд ₽`
  if (compact && absolute >= 1e6) return `${(value / 1e6).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} млн ₽`
  return `${Math.round(value).toLocaleString('ru-RU')} ₽`
}

export function formatPercent(value: number, digits = 1) {
  return Number.isFinite(value) ? `${(value * 100).toLocaleString('ru-RU', { maximumFractionDigits: digits })}%` : '—'
}

export function annualize(result: ModelResult) {
  return Array.from({ length: Math.ceil(result.dates.length / 12) }, (_, yearIndex) => {
    const start = yearIndex * 12
    const end = Math.min(start + 12, result.dates.length)
    const sum = (series: number[]) => series.slice(start, end).reduce((total, value) => total + value, 0)
    return {
      year: result.dates[start].getUTCFullYear(),
      revenue: sum(result.revenueNet),
      expenses: sum(result.expenses),
      netProfit: sum(result.netProfit),
      fcf: sum(result.cashNoFinancing),
      financing: sum(result.financingInflow),
      debtPayment: sum(result.debtPayment),
      closingCash: result.cashCumulative[end - 1],
    }
  })
}
