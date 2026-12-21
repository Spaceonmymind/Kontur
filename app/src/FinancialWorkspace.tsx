import { words } from './lib/analysisLabels'
import { useState, type ReactNode } from 'react'
import {
  ResponsiveContainer,
  ComposedChart,
  Bar,
  Line,
  Tooltip,
  XAxis,
  YAxis,
  CartesianGrid,
  ReferenceLine,
} from 'recharts'
import { AnalysisResultModal } from './AnalysisResultModal'
import type { Research } from './ResearchModel'
import './FinancialWorkspace.css'

type Values = Record<string, number | null>
type Point = Values & { period: string }
type Series = { months: Point[]; years: Point[]; total: Values }
type Offer = {
  kind: string
  name: string
  price_basis?: string
  unit: string
  interval: number
  price: number
  price_changes?: Record<string, number>
  start: number
  cash_lag: number
  description: string
  direct: number
  shares?: Record<string, number>
}
export type Workspace = Series & {
  sources: (Series & { key: string; term: number })[]
  staff: {
    title: string
    net: number
    full: number
    extra: number
    counts: number[]
    total: number
  }[]
  assets: {
    name: string
    quantity: number
    rub_per_unit: number
    total: number
    life_months: number
    purchase: number
    replacements: number[]
  }[]
  plan: { months: number; name: string }[]
  launch: number
  initial: number
  later: number
  peak: number
  peak_period: string | null
}
type Row = [string, string, boolean?]
const income: Row[] = [
  ['9', 'Выручка без НДС'],
  ['10', 'Себестоимость с ФОТ и амортизацией'],
  ['cost14', 'В т. ч. амортизация (расход)'],
  ['11', 'Коммерческие расходы'],
  ['12', 'Проценты'],
  ['13', 'Прибыль до налога', true],
  ['14', 'Налог'],
  ['16', 'Чистая прибыль', true],
]
const flow: Row[] = [
  ['21', 'Поступления от клиентов'],
  ['22', 'Текущие платежи'],
  ['23', '↳ Поставщики'],
  ['24', '↳ Персонал'],
  ['25', '↳ Проценты'],
  ['26', '↳ Налог на прибыль'],
  ['27', '↳ НДС'],
  ['28', '↳ Прочие платежи'],
  ['operating_cash', 'Текущие операции', true],
  ['31', 'Инвестиционные поступления'],
  ['32', 'Капитальные вложения'],
  ['investing', 'Инвестиционные операции', true],
  ['46', 'Свободный поток · FCF', true],
  ['47', 'Накопленный FCF'],
  ['35', 'Финансовые поступления'],
  ['36', '↳ Займы'],
  ['37', '↳ Вклады собственников'],
  ['38', '↳ Прочие'],
  ['39', 'Платежи по финансированию'],
  ['40', '↳ Погашение долга'],
  ['financing', 'Финансовые операции', true],
  ['44', 'Изменение денег', true],
  ['45', 'Остаток на конец', true],
]
const costs: Row[] = [
  ['cost9', 'Инфраструктура'],
  ['cost10', 'Коммунальные услуги'],
  ['cost11', 'Связь'],
  ['cost12', 'Лицензии'],
  ['cost13', 'Персонал'],
  ['cost14', 'Амортизация'],
  ['cost15', 'Страхование'],
  ['cost16', 'Сопровождение'],
  ['cost17', 'Управление'],
  ['cost18', 'Прочие квартальные'],
  ['cost19', 'Прочие годовые'],
  ['marketing', 'Маркетинг'],
  ['direct', 'Прямые затраты'],
]
const kinds: Record<string, string> = {
  ...words,
  SERVICE: 'Услуга',
  ONE_TIME_SALE: 'Разовая продажа',
  CUSTOM: 'Индивидуальные условия',
}
const fmt = (x?: number | null, suffix = ' ₽') =>
  x == null
    ? 'Нет данных'
    : (x === 0 ? 0 : x).toLocaleString('ru-RU', { maximumFractionDigits: 2 }) +
      suffix
const cell = (k: string, x: number | null) =>
  k === 'margin' && x != null
    ? x.toLocaleString('ru-RU', { style: 'percent', maximumFractionDigits: 2 })
    : fmt(
        x,
        [
          'people',
          'volume',
          'billable',
          'active_clients',
          'active_contracts',
          'new_clients',
          'renewals', 'expired', 'lost', 'contraction_lost',
        ].includes(k)
          ? ''
          : ' ₽',
      )
const palette = ['#f6a442', '#5ccebd', '#9ea9ff', '#eb8878']
function Chart({
  title,
  data,
  rows,
  unit = '₽',
}: {
  title: string
  data: Record<string, string | number | null>[]
  rows: Row[]
  unit?: string
}) {
  return (
    <section className="fw-box">
      <h3>
        {title} · {unit}
      </h3>
      <div className="fw-legend">
        {rows.map(([k, label], i) => (
          <span key={k} style={{ color: palette[i] }}>
            {label}
          </span>
        ))}
      </div>
      <div style={{ height: 216 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={data}
            margin={{ top: 12, right: 10, bottom: 0, left: 0 }}
          >
            <CartesianGrid stroke="#32353b" vertical={false} />
            <XAxis
              dataKey="period"
              fontSize={10}
              stroke="#a1abb9"
              minTickGap={20}
            />
            <YAxis
              width={67}
              stroke="#a1abb9"
              fontSize={10}
              tickFormatter={(x) =>
                x.toLocaleString('ru-RU', { notation: 'compact' })
              }
            />
            <ReferenceLine y={0} stroke="#727884" />
            <Tooltip
              contentStyle={{
                background: '#191d23',
                border: '1px solid #494d51',
                borderRadius: 8,
                fontSize: 12,
              }}
              formatter={(v) => fmt(Number(v), ' ' + unit)}
            />
            {rows.map(([k, l], i) =>
              i === 0 ? (
                <Bar
                  key={k}
                  dataKey={k}
                  fill={palette[i]}
                  name={l}
                  maxBarSize={40}
                  isAnimationActive={false}
                />
              ) : (
                <Line
                  key={k}
                  dataKey={k}
                  name={l}
                  stroke={palette[i]}
                  dot={false}
                  strokeWidth={2}
                  isAnimationActive={false}
                />
              ),
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </section>
  )
}
function Table({ heads, children }: { heads: string[]; children: ReactNode }) {
  return (
    <div className="fw-scroll" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {heads.map((h, i) => (
              <th key={i}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}
function Statement({
  title,
  series,
  annual,
  rows,
}: {
  title: string
  series: Series
  annual: boolean
  rows: Row[]
}) {
  const data = annual ? series.years : series.months
  return (
    <section>
      <h2>{title}</h2>
      <Table
        heads={['Статья', ...data.map((r) => String(r.period)), 'За горизонт']}
      >
        {rows.map(([k, name, total]) => (
          <tr key={k} className={total ? 'fw-total' : ''}>
            <th>{name}</th>
            {[...data, series.total].map((r, i) => (
              <td key={i} className={(r[k] ?? 0) < 0 ? 'fw-negative' : ''}>
                {cell(k, r[k])}
              </td>
            ))}
          </tr>
        ))}
      </Table>
    </section>
  )
}
function Stats({ list }: { list: [string, string, string?][] }) {
  return (
    <div className="fw-stats">
      {list.map(([name, value, hint]) => (
        <div className="fw-box" key={name}>
          <small>{name}</small>
          <strong>{value}</strong>
          {hint && <small>{hint}</small>}
        </div>
      ))}
    </div>
  )
}
export function LinkedPayments({ offer, unitCost }: {
  offer: Pick<Offer, 'direct' | 'shares'>
  unitCost: string
}) {
  if (!offer.shares) return <>{unitCost}</>
  return (
    <>
      {unitCost} за единицу
      {Object.entries(offer.shares).map(([name, rate]) => (
        <span key={name}>
          {' + '}{name} · {rate.toLocaleString('ru-RU', { style: 'percent', maximumFractionDigits: 4 })} тарифа
        </span>
      ))}
    </>
  )
}

export function FinancialWorkspace({
  d,
  index,
  w,
  tab,
  annual,
}: {
  d: Research
  index: number
  w: Workspace
  tab: string
  annual: boolean
}) {
  const [selected, choose] = useState('')
  const m = d.models[index],
    t = w.total,
    modern = 'ebitda' in t,
    period = annual ? 'years' : 'months',
    data = w[period]
  const date = (n: number) => String(w.months[n - 1]?.period ?? 'За горизонтом')
  const offers = (d.proposals['A-10'] as { offers: Record<string, Offer> })
    .offers
  const sales: Row[] = [
    ['volume', 'Объём по плану'],
    ['billable', 'К оплате'],
    ['revenue', 'Начислено покупателю'],
    ...(d.method === 'IFTP-2.2-research'
      ? [['recognized', 'Выручка без НДС'] as Row]
      : []),
    ['cash', 'Поступления'],
    ['direct', 'Прямые затраты'],
    ['gross', 'Валовая прибыль источника'],
    ['margin', 'Валовая маржа'],
    ['advance', 'Авансы на конец'],
    ['receivable', 'Дебиторская задолженность'],
  ]
  if (tab === 'overview')
    return (
      <>
        <Stats
          list={[
            ['Выручка без НДС', fmt(t['9']), 'За весь горизонт'],
            [
              'Валовая прибыль',
              modern ? fmt(t.gross_profit) : 'Нет отдельной строки',
              modern
                ? 'Выручка за вычетом прямых затрат'
                : 'Себестоимость включает управление',
            ],
            ['EBITDA', modern ? fmt(t.ebitda) : 'Не рассчитана'],
            [
              modern ? 'Операционная прибыль' : 'Прибыль до налога',
              fmt(modern ? t.ebit : t['13']),
            ],
            ['Чистая прибыль', fmt(t['16'])],
            [
              'Свободный поток',
              fmt(m.metrics.FCF.value),
              modern
                ? 'Без финансирования и процентов'
                : 'До финансирования, с процентами',
            ],
            [
              'Потребность',
              fmt(m.funding_need),
              modern
                ? 'Максимальный разрыв по FCF'
                : 'До первого положительного месяца',
            ],
          ]}
        />
        <div className="fw-charts">
          <Chart
            title="Экономика продаж"
            data={data}
            rows={[
              ['9', 'Выручка'],
              ['expense', 'Себестоимость и сбыт'],
            ]}
          />
          <Chart
            title="Чистая прибыль"
            data={data}
            rows={[['16', 'Прибыль']]}
          />
          <Chart title="Свободный поток" data={data} rows={[['46', 'FCF']]} />
          <Chart
            title="Накопленный поток"
            data={data}
            rows={[['47', 'До финансирования']]}
          />
          <Chart
            title="Структура затрат за горизонт"
            data={costs.map(([k, name]) => ({ period: name, value: t[k] }))}
            rows={[['value', 'Статьи без повторного суммирования']]}
          />
          <Chart
            title="Сценарии · чистая прибыль"
            data={data.map((r, i) => ({
              ...r,
              ...Object.fromEntries(
                d.models.map((x, j) => [
                  'case' + j,
                  x.workspace?.[period][i]['16'] ?? null,
                ]),
              ),
            }))}
            rows={d.models.map((x, j) => ['case' + j, x.name])}
          />
        </div>
      </>
    )
  if (tab === 'statements')
    return (
      <>
        <p>
          Остатки и накопленные значения показаны на конец периода. Амортизация
          включена в себестоимость.{' '}
          {modern
            ? 'Прибыль по начислению. Взносы выплачиваются в следующем месяце.'
            : 'Отдельных строк валовой и операционной прибыли нет.'}
        </p>
        <Statement
          title="ОФР"
          series={w}
          annual={annual}
          rows={
            modern
              ? [
                  income[0],
                  ['direct', 'Прямые затраты'],
                  ['gross_profit', 'Валовая прибыль', true],
                  ...income.slice(1, 4),
                  ['ebitda', 'EBITDA', true],
                  ['ebit', 'Операционная прибыль', true],
                  ...income.slice(4),
                ]
              : income
          }
        />
        <Statement
          title="ОДДС"
          series={w}
          annual={annual}
          rows={
            modern
              ? [
                  ...flow,
                  ['after_debt', 'После обслуживания долга'],
                  ['investor', 'Поток инвесторов'],
                  ['vat_balance', 'Остаток НДС'],
                  ['liability', 'Сальдо налога на прибыль / УСН'],
                ]
              : flow
          }
        />
        <p>
          {modern
            ? 'FCF проекта рассчитан без процентов, с налогом до финансирования. Денежный остаток учитывает фактический график финансирования.'
            : 'FCF включает операционные и инвестиционные потоки. Остаток учитывает также финансовые операции.'}
        </p>
      </>
    )
  if (tab === 'plan') {
    return (
      <>
        <h2>План реализации</h2>
        <section className="fw-box">
          {w.plan.map((stage, i) => {
            const first = w.plan
              .slice(0, i)
              .reduce((n, part) => n + part.months, 1)
            return (
              <div className="fw-gantt" key={i}>
                <b>
                  {stage.name}
                  <small>
                    {date(first)} — {date(first + stage.months - 1)} ·{' '}
                    {stage.months} мес.
                  </small>
                </b>
                <div>
                  <span
                    style={{
                      marginLeft: (first - 1) / 0.6 + '%',
                      width: stage.months / 0.6 + '%',
                    }}
                  />
                  <i style={{ left: (w.launch - 1) / 0.6 + '%' }} />
                </div>
              </div>
            )
          })}
          <b className="fw-accent">Старт продаж · {date(w.launch)}</b>
        </section>
        <h2>Капитальные затраты</h2>
        <Stats
          list={[
            ['При запуске', fmt(w.initial)],
            ['Последующие вложения', fmt(w.later)],
          ]}
        />
        <Table
          heads={[
            'Актив',
            'Кол-во',
            'Цена',
            'Всего',
            'Срок, мес.',
            'Покупка',
            'Замены в горизонте',
          ]}
        >
          {w.assets.map((a, i) => (
            <tr key={i}>
              <th>{a.name}</th>
              <td>{a.quantity}</td>
              <td>{fmt(a.rub_per_unit)}</td>
              <td>{fmt(a.total)}</td>
              <td>{a.life_months}</td>
              <td>{date(a.purchase)}</td>
              <td>{a.replacements.map(date).join(', ') || 'Нет'}</td>
            </tr>
          ))}
        </Table>
        <small>
          Покупка в первом месяце. Замена после полного срока службы.
        </small>
        <Chart
          title="Инвестиции и амортизация"
          data={data}
          rows={[
            ['capex', 'CAPEX'],
            ['cost14', 'Амортизация'],
          ]}
        />
      </>
    )
  }
  if (tab === 'team')
    return (
      <>
        {modern && (
          <>
            <p>На сотрудника показаны средние суммы за отработанные месяцы.</p>
            <Statement
              title="Стоимость команды"
              series={w}
              annual={annual}
              rows={[
                ['gross_pay', 'Начислено'],
                ['pit', 'Удержано НДФЛ'],
                ['net', 'На руки'],
                ['social', 'Страховые взносы'],
                ['injury', 'Травматизм'],
                ['payroll', 'Полная стоимость', true],
              ]}
            />
          </>
        )}
        <Stats
          list={[
            ['Команда на конец', fmt(t.people, ' чел.')],
            ['ФОТ · последний месяц', fmt(w.months[59].payroll)],
            ['ФОТ · последний год', fmt(w.years[4].payroll)],
            ['ФОТ за горизонт', fmt(t.payroll)],
          ]}
        />
        <Table
          heads={[
            'Должность',
            'Изменения численности',
            'Оклад на руки',
            'Сверх оклада¹',
            'Работодатель / мес.',
            'Итого за 60 мес.',
          ]}
        >
          {w.staff.map((s, i) => (
            <tr key={i}>
              <th>{words[s.title] || s.title.replaceAll('_', ' ')}</th>
              <td>
                {s.counts
                  .map((v, j) =>
                    v !== s.counts[j - 1] ? date(j + 1) + ' · ' + v : null,
                  )
                  .filter(Boolean)
                  .join(' → ')}
              </td>
              <td>{fmt(s.net)}</td>
              <td>{fmt(s.extra)}</td>
              <td>{fmt(s.full)}</td>
              <td>{fmt(s.total)}</td>
            </tr>
          ))}
        </Table>
        <small>
          ¹ Разница полной стоимости сотрудника и оклада на руки, включая
          удержания и начисления. Ставки на человека, итог учитывает график
          найма.
        </small>
        <div className="fw-charts">
          <Chart
            title="Команда"
            data={data}
            rows={[['people', 'На конец периода']]}
            unit="чел."
          />
          <Chart
            title="Персонал"
            data={data}
            rows={[['payroll', 'Полная стоимость']]}
          />
        </div>
        <Statement
          title="Штат и расходы"
          series={w}
          annual={annual}
          rows={[
            ['people', 'Сотрудников'],
            ['payroll', 'ФОТ с начислениями'],
          ]}
        />
      </>
    )
  if (tab === 'funding')
    return (
      <>
        <Stats
          list={[
            [
              'Собственные средства',
              fmt(t['37']),
              'Параметр модели, обязательство не подтверждено',
            ],
            ['Получено займов по модели', fmt(t['36'])],
            [
              modern
                ? 'Потребность до финансирования'
                : 'Потребность до положительного месяца',
              fmt(m.funding_need),
            ],
            [
              'Максимальный дефицит',
              fmt(w.peak),
              w.peak_period || 'Разрыва нет',
            ],
            ['Остаток на конец', fmt(t['45'])],
            ['Непокрытый дефицит на конец', fmt(w.months[59].gap)],
          ]}
        />
        {modern ? (
          <>
            <p>
              Дефицит остаётся непокрытым до ввода источника средств. Проценты
              начисляются на начальный долг.
            </p>
            <Statement
              title="Долг и капитал"
              series={w}
              annual={annual}
              rows={[
                ['38', 'Привлечённый капитал'],
                ['debt', 'Основной долг на конец'],
                ['accrued', 'Начислено процентов'],
                ['paid', 'Уплачено процентов'],
                ['unpaid', 'Проценты к уплате'],
                ['distribution', 'Выплаты собственникам'],
                ['after_debt', 'После обслуживания долга'],
                ['investor', 'Поток инвесторов'],
              ]}
            />
          </>
        ) : (
          <p>
            Потребность рассчитана до первого положительного месяца. Кассовый
            разрыв учитывает заданное и расчётное финансирование. Остаток
            основного долга отдельно не сохранён.
          </p>
        )}
        <div className="fw-charts">
          <Chart
            title="Ликвидность"
            data={data}
            rows={[
              ['45', 'Остаток'],
              ['gap', 'Дефицит на конец'],
            ]}
          />
          <Chart
            title="Финансирование"
            data={data}
            rows={[
              ['35', 'Приток'],
              ['service', 'Погашение и проценты'],
            ]}
          />
        </div>
        <Statement
          title="Источники и платежи"
          series={w}
          annual={annual}
          rows={flow.filter(([k]) =>
            ['36', '37', '38', '40', '25', '45'].includes(k),
          )}
        />
      </>
    )
  return (
    <>
      <h2>Источники выручки</h2>
      <small>
        Суммы для покупателя с применимым НДС. Прибыль источника учитывает
        только прямые затраты. Отдельные единицы объёма не складываются.
      </small>
      <div className="fw-charts">
        {w.sources.map((s) => {
          const o = offers[s.key],
            v = s.total,
            contract = ['LICENSE', 'SUBSCRIPTION'].includes(o.kind)
          return (
            <section className="fw-box" key={s.key}>
              <small>
                {kinds[o.kind]} · с {date(o.start)}
              </small>
              <h3>{o.name}</h3>
              <p>
                {o.price_changes && 'Стартовая цена '}
                {fmt(o.price)} {o.price_basis === 'net' ? 'без НДС' : 'с НДС'} /{' '}
                {o.unit} ·{' '}
                {contract ? 'Активных единиц на конец' : 'Объём за период'}{' '}
                {fmt(contract ? v.active_clients : v.volume, '')}
              </p>
              {o.shares && <p>Прямые затраты · <LinkedPayments offer={o} unitCost={fmt(o.direct)} /></p>}
              {o.kind === 'SUBSCRIPTION' && o.interval === 1 && s.term === 1 && (
                <p>
                  Месячный отток — {m.commercial?.[s.key]?.monthly_churn?.toLocaleString('ru-RU', { style: 'percent', maximumFractionDigits: 4 }) ?? 'не задан'}.
                  {v.lost != null && <> За период выбыло {fmt(v.lost, '')}, новых подключений {fmt(v.new_clients, '')}.</>}
                </p>
              )}
              <dl>
                {sales.slice(2, sales.length - 2).map(([k, label]) => (
                  <div key={k}>
                    <dt>{label}</dt>
                    <dd>{cell(k, v[k])}</dd>
                  </div>
                ))}
              </dl>
              <button
                className="button secondary"
                onClick={() => choose(s.key)}
              >
                Подробнее
              </button>
              {selected === s.key && (
                <AnalysisResultModal
                  title={o.name}
                  status={kinds[o.kind]}
                  close={() => choose('')}
                >
                  <p>{o.description}</p>
                  <p>
                    {o.price_changes ? 'Стартовая цена' : 'Цена'} {fmt(o.price)}{' '}
                    / {o.unit} · прямые затраты <LinkedPayments offer={o} unitCost={fmt(o.direct)} />{!o.shares && " / ед."} · сдвиг
                    оплаты {o.cash_lag} мес.
                  </p>
                  {o.price_changes && (
                    <ul>
                      {Object.entries(o.price_changes).map(([m, price]) => (
                        <li key={m}>
                          Новые продажи с {date(Number(m))} · {fmt(price)} /{' '}
                          {o.unit}
                        </li>
                      ))}
                    </ul>
                  )}
                  {contract && (
                    <p>
                      Срок договора {s.term} мес. · интервал выставления счетов{' '}
                      {o.interval} мес.
                    </p>
                  )}
                  <Chart
                    title="Объём по месяцам"
                    unit={o.unit}
                    data={s.months}
                    rows={[['volume', 'Объём']]}
                  />
                  <Statement
                    title="По месяцам"
                    series={s}
                    annual={false}
                    rows={[
                      ...(d.method==='IFTP-2.2-research' ? [['buyer_price','Тариф новой продажи с НДС'] as Row] : []),
                      ...sales,
                      ...(contract
                        ? ([
                            ['active_clients', o.unit],
                            ...(s.months[0]?.expired != null ? [
                              ['expired', 'Истекающие подписки'],
                              ['lost', 'Выбывшие клиенты'],
                              ['contraction_lost', 'Из них сверх ставки'],
                            ] : []),
                            ['new_clients', 'Новые единицы'],
                            ['renewals', 'Продления'],
                          ] as Row[])
                        : []),
                    ]}
                  />
                </AnalysisResultModal>
              )}
            </section>
          )
        })}
      </div>
      <Chart
        title="Продажи и поступления"
        data={data}
        rows={[
          ['revenue', 'Начислено покупателю'],
          ...(d.method === 'IFTP-2.2-research'
            ? [['9', 'Выручка без НДС'] as Row]
            : []),
          ['21', 'Поступило'],
          ['direct', 'Прямые затраты'],
        ]}
      />
      <h2>Признанная выручка по источникам</h2>
      <Table
        heads={['Источник', ...data.map((x) => String(x.period)), 'Всего']}
      >
        {w.sources.map((s) => (
          <tr key={s.key}>
            <th>{offers[s.key].name}</th>
            {[...s[period], s.total].map((x, i) => (
              <td key={i}>{fmt(x.recognized ?? x.revenue)}</td>
            ))}
          </tr>
        ))}
      </Table>
      <Statement
        title="Затраты по категориям"
        series={w}
        annual={annual}
        rows={costs}
      />
      <small>
        Суммы до выделения НДС. Если строка страхования пропущена в исходном
        календаре, итог за этот период недоступен. Статьи уже учтены в модели.
      </small>
    </>
  )
}
