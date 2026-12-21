import {SectorForecast,type Sector} from './SectorForecast'
import { completion, computed, confidence, progress, unavailable as missingMetric } from './lib/scenarioStatus'
import {sectorOf} from './lib/sector'
import { customerText as clean } from './lib/customerText'
import { useState } from 'react'
import { SavedSeriesChart } from './components/IftpCharts'
import { usePortalQuery } from './lib/usePortalQuery'
import { caption, metric, keys } from './lib/metrics'
import type { Report } from './ProjectAnalysis'
import type { Book } from './lib/analysisBook'

const headings = [
  'Резюме', 'Рынок и конкуренты', 'Экономика продукта', 'Входы финансовой модели',
  'Команда и затраты на разработку', 'Три финансовых сценария', 'Анализ финансовых результатов',
  'Риски', 'Независимая проверка', 'Рекомендации и дальнейшие действия', 'Ограничения отчёта',
]
const labels: Record<string, string> = {
  launch_month: 'Месяц запуска',
  sales_volume: 'Продажи',
  unit_price: 'Цена',
  payroll: 'Фонд оплаты труда',
  operating_costs: 'Расходы',
  capex: 'Инвестиции',
}
type Period = Record<string, string | number | null>
export default function AnalysisReport({
  data,
  validate,
  base,
  onError,
  open,
}: {
  validate?: () => Promise<void>
  data: Report
  base: string
  onError: (e: unknown) => void
  open: () => void
}) {
  const catalog = usePortalQuery<{ fields: { key: string; label: string; unit: string }[] }>(
    data.scenario_batch ? base + '/calculations/experiments' : null,
    onError,
  )
  const marketVersion=data.scenario_batch?.version_id
  const industry=usePortalQuery<Sector>(marketVersion?base+'/versions/'+marketVersion+'/market':null,onError)
  const market=industry.data?.name?industry.data:null
  const lookup = (key: string) => catalog.data?.fields.find((f) => f.key === key)
  const scenarios = (data.scenario_batch?.scenarios ?? []).map(s=>computed(s)?s:{...s,metrics:{} as typeof s.metrics,license:undefined,assessment:undefined})
  const level=confidence(scenarios)
  const warnings=[...new Set(scenarios.flatMap(s=>s.assessment?.warnings??[]))]
  const valueOf=(s:typeof scenarios[number], k:string)=>s.metrics[k]?.value==null?missingMetric(s,k):metric(k,s.metrics[k].value)
  const findings=scenarios.flatMap(s=>{
    const a=s.assessment
    if(!a)return []
    const reasons=Object.entries(s.sensitivity??{}).filter(([,n])=>n!=null&&n>0)
      .sort((a,b)=>b[1]!-a[1]!).slice(0,3)
    return [
      ...(a.switches>1 && s.metrics.XIRR?.value==null?[s.name+' · поток меняет знак '+a.switches+' раз. Единственный XIRR не подтверждён.']:[]),
      ...(reasons.length?[s.name+' · NPV выше соседнего сценария. Вклад при замене одного входа за раз — '+reasons.map(([k,n])=>(lookup(k)?.label??'Вход')+' '+metric('NPV',n)).join(', ')+'. Эффекты не складываются.']:[]),
    ]
  })
  const sales = data.scenario_batch?.sales
  const fmt = (v:number|null) => v == null ? 'нет данных' : v.toLocaleString('ru-RU',{maximumFractionDigits:2})
  const conclusions = scenarios.flatMap(s=>{
    const a=s.assessment, c=a?.commercial
    if(!a||!c)return []
    const pct=(n:number|null)=>n==null?'—':fmt(n*100)+'%'
    return [s.name+' · '+fmt(c.units)+' лицензий за 60 мес., из них '+fmt(c.final_units)+' в последнем месяце. '+
      'При цене '+fmt(a.price)+' ₽ маржа лицензии '+pct(c.unit_margin)+', при гипотезе '+fmt(c.target)+' ₽ — '+pct(c.target_margin)+'. '+
      'Валовая маржа по ОФР '+pct(c.gross_margin)+', операционные затраты '+fmt(c.operating_cost)+' ₽. '+
      'NPV '+valueOf(s,'NPV')+'. '+a.warnings.filter(w=>!w.startsWith('Спрос по этой цене')).join(' ')]
  })
  const economics = sales ? [
    'Корпоративные закупки · разовая лицензия на устройство. Внедрение, поддержка и пресейл отдельно не рассчитаны.',
    ...conclusions,
    'Маржа лицензии учитывает полную расчётную себестоимость. Валовая маржа ОФР учитывает производственные и административные расходы. Операционные затраты включают также коммерческие расходы.',
    'Оценка · '+clean(sales.basis).slice(0,330),
    ...scenarios.flatMap(scenario=>{
      const index=['Пессимистичный','Базовый','Оптимистичный'].indexOf(scenario.name)
      const s=sales.cases[index], a=scenario.license
      if(!s||!a)return [scenario.name+' · нет расчёта']
      return [
        scenario.name+' · '+fmt(s.buyers)+' орг./мес. × '+fmt(s.devices)+' устройств = '+fmt(a.volume)+' лицензий/мес. на старте. Цикл сделки '+fmt(s.cycle_months)+' мес., запуск в месяце '+fmt(s.launch)+', тренд '+fmt(s.trend*100)+'% в месяц.',
        scenario.name+' · привлечение '+fmt(s.cac)+' ₽/организацию ÷ '+fmt(s.devices)+' = '+fmt(a.marketing)+' ₽/лицензию. На старте '+fmt(a.budget)+' ₽/мес. API '+fmt(s.api)+' ₽/лицензию.',
        scenario.name+' · гипотеза после скидок '+fmt(s.net_price)+' ₽. Себестоимость '+fmt(a.cost)+' ₽, наценка '+fmt(a.markup*100)+'%. Цена модели '+fmt(a.price)+' ₽. Отклонение '+fmt(a.price==null?null:a.price-s.net_price)+' ₽.',
        ...(a.cost && a.cost>0 ? [scenario.name+' · для гипотезы нужна наценка '+fmt((s.net_price/a.cost-1)*100)+'%.'+(s.net_price<a.cost?' Цена ниже полной себестоимости.':'')] : []),
      ]
    }),
    'Цена зависит от затрат и наценки. При малом объёме издержки на лицензию растут, а модель сохраняет заданный спрос даже при росте цены.'
  ] : []
  const main = scenarios.find((s) => s.name === 'Базовый')
  const [pick, setPick] = useState('')
  const selected = scenarios.find((s) => s.id === pick&&computed(s)) ?? (main&&computed(main)?main:scenarios.find(computed))
  const saved = usePortalQuery<{ periods: Period[] }>(
    selected ? base + '/calculations/experiments/' + selected.id + '/saved' : null,
    onError,
  )
  const [working, setWorking] = useState('')
  const [issue, setIssue] = useState(false)
  const inv = data.investment
  const observations = (k: string) =>
    data.sections[k]?.observations.map(
      (i) => (i.category === 'HYPOTHESIS' ? 'Гипотеза · ' : '') + clean(i.text),
    ) ?? []
  const preliminary = (section:string) => [...new Set((data.preliminary??[]).filter(n=>n.section===section)
    .map(n=>'Предварительное суждение · '+clean(n.text)))]
  const roles = data.diagnostics ?? []
  const unavailable = roles.filter(r => !r.sent && ['REVIEW_CONFIGURATION_OR_LIMIT','CIRCUIT_OPEN','INVALID_INVESTMENT_OPINION','INVESTMENT_CONFIGURATION_OR_LIMIT'].includes(r.outcome))
  const unknown = roles.filter(r => r.outcome === 'AI_UNKNOWN')
  const observed = Object.values(inv?.interpretations ?? {}).filter(i=>i.status==='OBSERVED')
  const review = data.review.conclusions.flatMap(c => c.opinion ? [clean(c.opinion.reason)] : [])
  const risks = inv?.interpretations['A-19']?.status === 'OBSERVED'
    ? inv.risks.filter(r=>!r.description.includes('оценка требует данных')).map(r=>'Контроль модели · '+clean(r.description+' '+(r.consequences ?? '')+' '+r.mitigation)) : []
  const diagnostics = [
    ...(unknown.length || unavailable.length ? ['Часть разделов недоступна. Сохранены только полученные результаты.'] : []),
  ]
  const origins = (data.origins ?? []).map(({name,counts}) => {
    const total = Object.values(counts).reduce((a,b)=>a+b,0)
    const share = (n=0) => total ? n+' ('+Math.round(100*n/total)+'%)' : '—'
    return name+' · исходные допущения '+share(counts.excel)+', пользовательские '+share(((counts.manual??0)+(counts.industry??0))+(counts.confirmed_ai??0))+
      (data.test_fixture?', тестовые оценки ':', AI ')+share(counts.ai_estimate)+', рыночные '+share(counts.market)+', гипотезы прототипа '+share(counts.planning)+', сценарные '+share(counts.scenario)
  })
  const baseline = data.origins?.find(o=>o.name==='Базовый')
  const formatInput = (key:string,value:number|string) => {
    const field=lookup(key)
    return field ? field.label+' · '+value.toLocaleString('ru-RU')+' '+field.unit : ''
  }
  const drivers = (data.origins ?? []).filter(o=>o!==baseline).map(o=>{
    const changed = Object.entries(o.inputs??{}).filter(([k,v])=>v!==baseline?.inputs?.[k])
    return o.name+' · '+changed.map(([k,v])=>formatInput(k,v)).filter(Boolean).join(', ')
  })
  const statement = Object.entries(baseline?.facts??{}).flatMap(([k,v])=>{
    const captions:Record<string,string>={'Капитальные затраты!F15':'Оборудование и лицензии, CAPEX','Финансирование и Налоги!D14':'Финансирование, по данным расчёта','ОФР + ОДДС!D24':'Выплаты персоналу в первом месяце','ОФР + ОДДС!AA9':'Выручка за месяц 24','ОФР + ОДДС!BK9':'Выручка за месяц 60'}
    return typeof v==='number' && captions[k] ? [captions[k]+' · '+metric('NPV',v)] : []
  })
  const narratives = observed.filter(i=>i.narrative?.reasoning)
  const npv = main?.metrics.NPV?.value
  const ranking = scenarios.map((s) => s.metrics.NPV?.value)
  const spread =
    ranking.length === 3 && ranking.every((v) => v != null)
      ? ranking[0]! <= ranking[1]! && ranking[1]! <= ranking[2]!
        ? 'NPV не снижается от пессимистичного сценария к оптимистичному.'
        : 'Порядок сценариев по NPV расходится с прогнозом спроса.'
      : 'Сопоставимых расчётов пока недостаточно.'
  const actions = inv?.interpretations['A-22']?.status === 'OBSERVED'
    ? inv.recommendations.map(r=>'По правилам модели · '+clean(r.action+' '+r.rationale)) : []
  if(narratives.length) {
    actions.splice(0,actions.length,...new Set(narratives.map(i=>clean(i.narrative!.recommendation)+' · Проверить: '+clean(i.narrative!.confirmation))))
  }
  if (!actions.length) actions.push('Рекомендации по результатам анализа не получены.')

  if (data.missing.length) actions.push('Можно дополнительно уточнить · '+data.missing.map(k=>labels[k] ?? 'параметр модели').join(', '))
  const facts = (data.description ?? '')
    .split('\n')
    .map(clean)
    .filter((line) =>
      /^(Проблема|Продукт|Целевая аудитория|Модель монетизации|Каналы привлечения):/.test(line),
    )
  const contracts = /contractflow/i.test(data.description ?? '')
  if (!facts.length && data.description) facts.push(clean(data.description).slice(0, 600))
  const changes = Object.entries(baseline?.comparisons??{}).filter(([k,v])=>v.significant && baseline?.inputs?.[k]!==v.reference)
  const domains = new Set(changes.filter(([k])=>baseline?.provenance?.[k]==='ai_estimate').map(([k])=>k.split('-')[1]))
  const summary = [
    facts.find(f=>f.startsWith('Продукт:')) ?? facts[0] ?? data.project_name,
    ...(sales&&main?.license ? ['Лицензии на устройства · '+fmt(main.license.volume)+' шт./мес. на старте. Гипотеза цены '+fmt(sales.cases[1].net_price)+' ₽, расчётная цена '+fmt(main.license.price)+' ₽.']:[]),
    ...(sectorOf(data.description??'')?['Сфера рынка · '+sectorOf(data.description??'')]:[]),
    ...(baseline ? [data.test_fixture ? 'Тестовые оценки. Изменения от 5% по выбранным статьям · '+domains.size+' разделов.' : domains.size>=2 ? 'Предварительная модель с оценками AI в нескольких разделах. Проверьте допущения.' : 'Расчёт по стартовым допущениям. Персонализация AI по нескольким разделам не подтверждена.'] : []),

    ...(data.research_state==='PARTIAL'?['Не удалось получить часть рыночных данных. Доступные источники сохранены.']:data.research_state==='FAILED'?['Рынок не подтверждён внешними источниками. Проверьте цены и спрос.']:[]),
    ...(data.scenario_error ? [data.scenario_error==='LICENSE_VOLUME_REQUIRED'?'Нет допустимой оценки закупок лицензий. Объём из шаблона не применён.':data.scenario_error==='PROTOTYPE_SCENARIOS_INPUTS_CHANGED' ? 'Параметры изменились во время анализа. Сравнение не построено.' :
      data.scenario_error==='CALCULATION_RATE_LIMIT'?'Достигнут лимит расчётов за минуту. Дождитесь завершения активных расчётов.':data.scenario_error==='CALCULATION_UNAVAILABLE'?'Один из расчётов не завершился. Сравнение недоступно.':'Не удалось подготовить три допустимых набора. Проверьте диапазоны, закрепления и доступность исходной версии.'] : []),
    ...(Object.values(data.sections).some(s=>s.validation_errors?.includes('unverified source')) ? ['В ответах найдены ссылки на неизвестный источник или несовпадающие цитаты.'] : []),
    ...(Object.values(data.sections).some(s => s.reason === 'EVIDENCE_VALIDATION_FAILED')
      ? ['Часть выводов не подтверждена источниками.'] : []),
    ...(Object.values(data.sections).some(s => s.reason === 'EVIDENCE_FILTERED')
      ? ['Часть ответа AI исключена при проверке данных. Сверьте допущения с первоисточниками.'] : []),
    ...(data.sections.market?.reason === 'NO_MARKET_EVIDENCE' ? ['Рынок не исследован. Цены и спрос требуют проверки.'] : []),
    ...(scenarios.length?[progress(scenarios), ...warnings,
      ...(level==='Предварительная оценка'?['Объём и цена требуют подтверждения сделками.']:[])]:[]),
    ...(npv==null?['Для оценки нужен расчёт базового сценария.']:npv<0?['Базовый сценарий не покрывает требуемую доходность.']:[]),
  ]
  const links = data.market_sources.filter((s) => s.url?.startsWith('https://') && URL.canParse(s.url))
  const citations = [
    ['Источник', 'Цитата · без проверки', 'Ориентир'],
    ...links.map((s) => [(s.category ? s.category+' · ' : '')+new URL(s.url!).hostname+(s.retrieved_at?' · '+new Date(s.retrieved_at).toLocaleDateString('ru-RU'):''), s.quote, s.tariff ? [s.tariff.rubles.toLocaleString('ru-RU')+' ₽',s.tariff.unit,s.tariff.period].filter(Boolean).join(' / ') : 'Без цены' ]),
  ]
  const rows = [
    ['Показатель', ...scenarios.map((s) => s.name)],
    ['Расчёт',...scenarios.map(completion)],
    ['Продажи на старте, шт./мес.',...scenarios.map(s=>fmt(s.assessment?.volume??null))],
    ...(sales?[['Гипотеза цены, ₽',...scenarios.map(s=>fmt(sales.cases[['Пессимистичный','Базовый','Оптимистичный'].indexOf(s.name)]?.net_price??null))]]:[]),
    ...(scenarios.some(s=>s.assessment?.commercial)?[
      ['Себестоимость, ₽',...scenarios.map(s=>fmt(s.assessment?.commercial?.cost??null))],
      ['Наценка, %',...scenarios.map(s=>metric('ROI',s.assessment?.commercial?.markup))],
      ['Валовая маржа ОФР',...scenarios.map(s=>metric('ROI',s.assessment?.commercial?.gross_margin))],
      ['Затраты за 60 мес., ₽',...scenarios.map(s=>fmt(s.assessment?.commercial?.operating_cost??null))],
    ]:[]),
    ['Цена модели, ₽',...scenarios.map(s=>fmt(s.assessment?.price??null))],
    ['Выручка за 60 мес., ₽',...scenarios.map(s=>fmt(s.assessment?.revenue??null))],
    ['Поток за 36 мес., ₽',...scenarios.map(s=>fmt(s.assessment?.early??null))],
    ...keys.map((k) => [caption(k), ...scenarios.map((s) => valueOf(s,k))]),
  ]
  const assumptions =
    data.scenario_batch?.applied_estimates?.map(
      (a) =>
        (data.test_fixture ? 'Тестовое значение · ' : 'Оценка AI · ') +
        (a.label ?? lookup(a.parameter)?.label ?? 'Параметр') +
        ' · ' +
        a.value.toLocaleString('ru-RU') + (baseline?.comparisons?.[a.parameter] ? ' (в книге '+String(baseline.comparisons[a.parameter].reference)+')' : '') +
        ' ' +
        (a.unit ?? lookup(a.parameter)?.unit ?? 'единица не указана') +
        ' · ' +
        a.rationale + (a.interval?.length===2 ? ' · диапазон оценки '+a.interval.map(n=>n.toLocaleString('ru-RU')).join('–')+
          ' · уверенность '+(a.confidence==='MEDIUM'?'средняя':'низкая') : ''),
    ) ?? []
  const commercial = sales ? [] : Object.values(data.sections).flatMap(section=>section.drivers??[])
  const ranges = [['Допущение', 'База', 'Диапазон', 'Основание'], ...commercial.map(d=>[
    d.label, d.base.toLocaleString('ru-RU')+' '+d.unit,
    d.low.toLocaleString('ru-RU')+'–'+d.high.toLocaleString('ru-RU'), clean(d.basis)])]
  const seen = new Set<string>()
  const distinct = (lines:string[])=>lines.filter(Boolean).map(clean).filter(line=>{
    const key=line.replace(/^(Гипотеза|Предварительное суждение) · /,'').toLowerCase().trim()
    if (!key || seen.has(key)) return false
    seen.add(key)
    return true
  })
  const inputs = Object.keys(baseline?.inputs??{})
  const personalized = inputs.filter(k=>['manual','industry','confirmed_ai','ai_estimate'].includes(baseline?.provenance?.[k]??'') && baseline?.comparisons?.[k]?.reference!==baseline?.inputs?.[k])
  const team = inputs.filter(k=>k.startsWith('P-3-D') && Number(baseline?.inputs?.[k])>0).sort((a,b)=>a.localeCompare(b,'ru',{numeric:true})).flatMap(k=>{
    const salary=k.replace('-D','-E')
    if(!lookup(k)||!lookup(salary))return []
    return [k,salary].map(key=>formatInput(key,baseline!.inputs![key])+' · '+(baseline?.provenance?.[key]==='excel'?'шаблон':personalized.includes(key)?'параметр проекта':'источник не указан')).join(' / ')
  })
  const book: Book = {
    name: data.project_name + (data.version ? ' · версия '+(data.calculation_version_number??data.version) : '') + (data.calculation_version_number?' · описание '+data.version:''),
    date: new Date(data.created_at).toLocaleDateString('ru-RU'),
    notice: [
      scenarios.length ? level+'.' : '',
      data.test_fixture ? 'Тестовая версия. Данные не подтверждены.' : '',
      data.stale ? 'Исторический снимок.' : '',
      inv
        ? 'Источники и допущения требуют проверки.'
        : 'Расчёт по допущениям. Актуального заключения AI нет. Проверки и рекомендации носят предварительный характер.',
    ].join(' '),
    sections: [
      summary.filter(Boolean),
      observations('market').concat(...preliminary('market'),
        ...(!links.some(s=>s.tariff) ? ['Сопоставимого тарифа в источниках нет. Зарплаты и стоимость серверов не определяют цену продукта.'] : []),
        contracts && links.some((s) => s.url?.includes('directum.ru/'))
          ? 'Directum — ориентир для сравнения автоматизации документов. Заголовок прайса не подтверждает стоимость лицензии. Сопоставьте хранение, интеграции и поддержку при одинаковом объёме пользователей.'
          : 'Сопоставьте цены по одинаковому периоду и единице продажи.',
      ),
      [
        ...[data.sections.business,data.sections.commercial].flatMap(section=>section?.analysis?[clean(section.analysis)]:[]),
        ...preliminary('business'), ...observations('business'), ...observations('commercial'),
        ...economics,
        sales ? '' : commercial.length ? 'Оценочные диапазоны вне ИФТП. Они не определяют выручку, NPV и окупаемость.' :
          'Тариф и динамика платящей базы не установлены.',
        sales ? '' : 'В книге цена первого товара зависит от себестоимости и маржи. Удержание, период оплаты и число организаций отдельно не моделируются.',
      ],
      [
        ...(inputs.length && baseline?.provenance ? ['Уточнено для проекта · '+personalized.length+' из '+inputs.length+' ('+Math.round(100*personalized.length/inputs.length)+'%). Оценки не подтверждены.'] : []),
        ...drivers, ...origins.filter(line=>line.startsWith("Базовый")), ...assumptions,
        ...changes.filter(([key])=>baseline?.provenance?.[key]==='planning').map(([key,v])=>'Гипотеза прототипа · '+v.reason+' · '+formatInput(key,v.reference)+' → '+formatInput(key,baseline!.inputs![key])) ,

        ...(data.assumptions??[]),
      ],
      [
        ...statement.filter(s=>s.includes('персоналу')||s.includes('CAPEX')),
        'Оклад не отражает полную стоимость участия. Отдельная смета разработки и сроки участия команды требуют проверки.',
        ...team.filter(line=>!line.includes('шаблон')||line.includes('параметр проекта')),
        'Остальные ставки и численность смотрите в таблице входов модели.',
      ],
      [
        spread, ...findings,
        ...(sales&&warnings.length?['Цена модели зависит от затрат на единицу и наценки. При малом объёме издержки на лицензию растут. Проверьте готовность клиентов платить расчётную цену.']:[]),
        ...(scenarios.some((s,i)=>i>0 && (s.metrics.PP?.value??0)>(scenarios[i-1].metrics.PP?.value??Infinity) &&
          (s.metrics.NPV?.value??-Infinity)>(scenarios[i-1].metrics.NPV?.value??Infinity))?
          ['Поздние поступления увеличивают NPV, но ранний дефицит откладывает окупаемость. Сравните поток первых 36 месяцев с итоговым FCF.']:[]),


        ...(baseline?.inputs && !sales ? ['Начальные продажи по позициям модели · '+['P-4-D36','P-4-E36','P-4-F36'].map(k=>baseline.inputs?.[k]?.toLocaleString('ru-RU')??'—').join(' / ')+' шт. в месяц. Объём требует проверки.',
          'Драйверы меняются совместно. Расход на привлечение влияет и на цену первого товара, поэтому рост затрат может сопровождаться ростом NPV.'] : []),
      ],
      [
        ...(conclusions.length?['Расчёт диагностический. Положительный NPV зависит от прогноза продаж. До подтверждения объёма по выбранной цене инвестиционный вывод заблокирован.']:[]),
        ...preliminary('investment'), ...(data.monthly??[]), ...statement.filter(s=>!s.includes('персоналу')&&!s.includes('CAPEX')),
        ...observed.flatMap(i=>i.narrative?.reasoning ? [
          clean(i.summary ?? '')+' '+clean(i.narrative.reasoning),
          'Допущение · '+clean(i.narrative.assumptions)
        ] : i.summary ? ['Методика · '+clean(i.summary)] : []),
      ],
      [
        ...narratives.map(i=>clean(i.narrative!.risk)+' · Неопределённость '+(i.narrative!.uncertainty==='HIGH'?'высокая':i.narrative!.uncertainty==='LOW'?'низкая':'средняя')),
        ...risks,
        ...(!risks.length&&!narratives.length?['Для этого расчёта риски отдельно не оценивались.']:[]),
      ],
      [
        ...preliminary('review'), ...review,
        ...(data.restored??[]).map(r=>(r.role==='A-17'?'Арбитраж на момент запуска, без повторной проверки':'Восстановленное замечание')+
          ' · '+({CLARIFY:'Нужно уточнение',CONFLICT:'Противоречие',REJECT:'Отклонено',CLEAR:'Без замечаний'}[r.verdict]??'Предварительно')+' · '+clean(r.reason)),
        ...(data.review.referee ? ['Арбитраж · '+clean(data.review.referee.reason)] : []),
        ...(!review.length && !data.restored?.length ? ['Независимые заключения не получены.'] : []),

      ],
      conclusions.length ? ['Проверьте конверсию пилотов в договоры, число устройств в сделке, скидки и бюджет привлечения. Сопоставьте итоговую цену с готовностью покупателей платить.', ...actions] : actions,
      [...diagnostics, ...(data.review.status==='TECHNICAL_ERROR'?['Проверка неполная. Восстановленные тексты не меняют исходное решение.']:[]),
       ...(data.stop_reason==='investment_context'?['Инвестиционный анализ не запущен из-за ограничения размера данных.']:[])],
    ].map((lines, i) => ({
      title: i===2 && sales ? 'Экономика продаж' : headings[i],
      lines:distinct(lines),
      table: i === 1 && links.length ? citations : i === 2 && commercial.length ? ranges : i === 5 && scenarios.length ? rows : undefined,
      urls: i === 1 ? [...new Set(links.map((s) => s.url!))] : [],
    })).filter((section,index)=>index<=5 || section.lines.length || section.table || section.urls.length),
    bars: scenarios.flatMap((s) =>
      s.metrics.NPV?.value == null ? [] : [{ label: s.name, value: s.metrics.NPV.value }],
    ),
  }
  if(industry.loading||industry.error)return <p role="status">{industry.error?'Не удалось сверить рынок отчёта.':'Сверяем рынок отчёта…'}</p>
  if(market?.forecast&&marketVersion)return <>
    <SectorForecast key={marketVersion} m={market} base={base} version={marketVersion}/>
    <div className="brief">{book.sections.filter(section=>section.title===headings[1]||section.title===headings[8]).map(section=><details key={section.title}><summary>{section.title} · материалы анализа</summary>
      {section.lines.map(l=><p key={l}>{l}</p>)}{section.urls.map(url=><a key={url} href={url} target="_blank" rel="noreferrer">{url}</a>)}</details>)}</div>
  </>
  async function download(kind: 'PDF' | 'DOCX' | 'TXT') {
    setWorking(kind)
    setIssue(false)
    try {
      await validate?.()
      await (await import('./lib/analysisBook')).downloadBook(book, kind)
    } catch {
      setIssue(true)
    } finally {
      setWorking('')
    }
  }
  if (!scenarios.some(s=>s.metrics?.NPV?.value!=null) && !links.length &&
      !data.preliminary?.length && !Object.values(data.sections).some(section=>section.analysis || section.observations.length || section.proposals.length || section.drivers?.length))
    return <p role="status">Для отчёта пока нет результатов. Проверьте ход анализа и доступные действия.</p>
  return (
    <div className="brief">
      <div className="portal-actions">
        <span>
          {book.date} · {book.name}
        </span>
        {(['DOCX', 'PDF', 'TXT'] as const).map((f) => (
          <button
            key={f}
            className="button secondary"
            disabled={!!working || catalog.loading || industry.loading || !!industry.error}
            onClick={() => download(f)}
          >
            {working === f ? 'Подготовка…' : 'Скачать ' + f}
          </button>
        ))}
      </div>
      {issue && <p role="alert">Документ не сформирован. Сохранённый отчёт доступен на странице.</p>}
      {!!scenarios.length && <div className="portal-actions"><strong className={level==='Требует пересмотра'?'quality-warning':''}>{level}</strong>
        <span>{data.stale?'Исторический снимок':'Базовый сценарий'} · версия {data.calculation_version_number??data.version}</span></div>}
      {book.sections.map(({ title, lines, table, urls }, i) => (
        <details key={title} open={i === 0 || i === 5}>
          <summary>
            <span>{String(i + 1).padStart(2,'0')}</span> {title}
          </summary>
          {i === 0 && main && computed(main) && (
            <div className="report-numbers">
              {keys.map((k) => (
                <div key={k}>
                  {caption(k)}
                  <strong>{valueOf(main,k)}</strong>
                </div>
              ))}
            </div>
          )}
          <div className={i === 0 || i === 7 ? 'brief-cards' : ''}>
            {lines.map((l, j) => l.length>280 ?
              <details key={j}><summary>{l.slice(0,105)}…</summary><p>{l}</p></details> : (
              <p key={j}>
                {i === 9 && <strong>{j + 1}. </strong>}
                {l}
              </p>
            ))}
          </div>
          {i === 3 && inputs.length>0 && baseline?.provenance && <details>
            <summary>Все входы и диапазоны сценариев · {inputs.length}</summary>
            <p>Разброс значений отражает три расчёта. Это не доверительный интервал. Применимость исходных допущений к проекту не подтверждена.</p>
            <div className="portal-table-scroll"><table className="portal-table"><thead><tr>
              <th>Статья</th><th>Базовое значение</th><th>Разброс</th><th>Основание</th>
            </tr></thead><tbody>{inputs.map(key=>{
              const field=lookup(key)
              if(!field)return null
              const values=(data.origins??[]).map(o=>o.inputs?.[key]).filter((n):n is number=>typeof n==='number')
              const display=(v:number|string)=>field.unit==='дата Excel'&&typeof v==='number'
                ?new Date((v-25569)*86400000).toLocaleDateString('ru-RU',{timeZone:'UTC'})
                :field.unit==='доля'&&typeof v==='number'?v.toLocaleString('ru-RU',{style:'percent',maximumFractionDigits:3}):v.toLocaleString('ru-RU')
              const sources:Record<string,string>={industry:'Годовой расход пользователя',planning:'Гипотеза прототипа',manual:'Ввод пользователя',confirmed_ai:'Принято пользователем',excel:'Исходное допущение',scenario:'Сценарное допущение',ai_estimate:data.test_fixture?'Тестовая оценка':'Предварительная оценка'}
              return <tr key={key}><td>{field.label} · {field.unit}</td><td>{display(baseline.inputs?.[key]??'—')}</td>
                <td>{new Set(values).size>1?display(Math.min(...values))+' – '+display(Math.max(...values)):'Без изменения'}</td>
                <td>{sources[baseline.provenance?.[key]??'']??'Не определено'}</td></tr>
            })}</tbody></table></div></details>}
          {table && (
            <div className="portal-table-scroll">
              <table className="portal-table">
                <thead>
                  <tr>
                    {table[0].map((t) => (
                      <th key={t}>{t}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {table.slice(1).map((r, j) => (
                    <tr key={j}>
                      {r.map((v, k) => (
                        <td key={k}>{v}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {urls.map((url) => (
            <a key={url} href={url} target="_blank" rel="noreferrer">
              {url}
            </a>
          ))}
          {i === 5 && selected && (
            <>
              <label>
                Динамика, ₽ ·{' '}
                <select value={selected.id} onChange={(e) => setPick(e.target.value)}>
                  {scenarios.filter(computed).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              {saved.data?.periods.length ? (
                <>
                  <p>Выручка · Себестоимость · Денежный поток</p>
                  <div style={{ height: 260 }}>
                    <SavedSeriesChart
                      data={saved.data.periods}
                      columns={[
                        ['revenue', 'Выручка'],
                        ['cost', 'Себестоимость'],
                        ['cash', 'Денежный поток'],
                      ]}
                    />
                  </div>
                </>
              ) : (
                <p>{saved.loading ? 'Загружаем график…' : 'Нет данных по месяцам'}</p>
              )}
            </>
          )}
          {title === headings[9] && (
            <button className="button primary" onClick={open}>
              Открыть финансовую модель
            </button>
          )}
        </details>
      ))}
    </div>
  )
}
