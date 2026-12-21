import { SupportingNotes } from './AssumptionDetails'
import { preview } from './lib/analysisSections'
import { words } from './lib/analysisLabels'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import math from 'remark-math'
import katex from 'rehype-katex'
import 'katex/dist/katex.min.css'
import { LoaderCircle, X } from 'lucide-react'
import type { Research } from './ResearchModel'
import { keys, caption, type Metrics } from './lib/metrics'
import './AnalysisResultModal.css'

type Step = NonNullable<Research['progress']>['steps'][number]
type Props = {
  renderQuestion?:(name:string)=>ReactNode
  data: Research
  names: string[]
  overview?: boolean
  roles: Record<string, string>
  labels: Record<string, string>
  titles: Record<string, string>
  show: (m: Metrics, k: string) => string
}
function readable(text: string, dict: Record<string, string>) {
  return text
    .replace(/\S*\uFFFD\S*/gu, '')
    .replace(
      /\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b|\b[\da-f]{64}\b/gi,
      'запись',
    )
    .replace(/\b(?:UNVERIFIED|USER_PROVIDED|ai_hypothesis)\b/g, (code) =>
      code === 'USER_PROVIDED'
        ? 'сведения пользователя'
        : code === 'UNVERIFIED'
          ? 'без независимой проверки'
          : 'оценка',
    )
    .replace(/context\.market/g, 'выбранный рынок')
    .replace(/evidence=\[\]/g, '')
    .replace(/\b(?:id|locator)=description/g, 'описание проекта')
    .replace(/\b(?:A-\d\d|[a-zA-Z_][\w]*)\b/g, (k) =>
      Object.hasOwn(dict, k) ? dict[k] : k,
    )
}
export function Content({
  text,
  dict,
}: {
  text: string
  dict: Record<string, string>
}) {
  // Transform text nodes only. Never rewrite a link destination.
  return (
    <Markdown
      skipHtml
      rehypePlugins={[
        [
          katex,
          { trust: false, maxExpand: 200, maxSize: 10, strict: 'ignore' },
        ],
      ]}
      remarkPlugins={[
        gfm,
        math,
        () => (tree: unknown) => {
          type Node = { type: string; value?: string; children?: Node[] }
          function walk(n: Node) {
            if (n.type === 'image') {
              n.type = 'text'
              n.value = ''
            }
            if (n.value && ['text', 'inlineCode', 'code'].includes(n.type)) {
              n.value = /^\s*[[{][\s\S]*"[^"]+"\s*:/.test(n.value)
                ? ''
                : readable(n.value, dict)
            }
            n.children?.forEach(walk)
          }
          walk(tree as Node)
        },
      ]}
      components={{
        a: ({ href, children }) =>
          href && /^https?:\/\//i.test(href) ? (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ) : (
            <>{children}</>
          ),
        table: ({ children }) => (
          <div className="ar-table" tabIndex={0}>
            <table>{children}</table>
          </div>
        ),
      }}
    >
      {text.split(/(?<=[.!?])\s+|\n/).some((t) => t.includes('\uFFFD'))
        ? text
            .split(/(?<=[.!?])\s+|\n/)
            .filter((t) => !t.includes('\uFFFD'))
            .join('\n')
        : text}
    </Markdown>
  )
}
function Duration({ step }: { step: Step }) {
  const [now, setNow] = useState(0)
  const active = step.state === 'RUNNING' && step.started
  useEffect(() => {
    if (active) {
      const timer = setInterval(() => setNow(Date.now()), 1000)
      return () => clearInterval(timer)
    }
  }, [active])
  const t =
    active && now
      ? Math.max(0, Math.floor((now - Date.parse(active)) / 1000))
      : step.duration_s
  return (
    <small>
      {t == null
        ? step.reused
          ? 'Сохранено ранее'
          : 'Время —'
        : t.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' с'}
    </small>
  )
}
export function AnalysisResultModal({
  title,
  status,
  date,
  close,
  children,
}: {
  title: string
  status: ReactNode
  date?: string | null
  close: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!,
      trigger = document.activeElement,
      root = document.documentElement
    const previous = root.style.overflow
    root.style.overflow = 'hidden'
    dialog.showModal()
    return () => {
      dialog.close()
      root.style.overflow = previous
      if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog
      ref={ref}
      className="ar-modal"
      aria-labelledby="ar-title"
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
    >
      <header>
        <button
          type="button"
          className="button secondary"
          aria-label="Закрыть заключение"
          onClick={close}
        >
          <X size={20} />
        </button>
        <h2 id="ar-title">{title}</h2>
        {status}
        {date && (
          <time dateTime={date}>
            {new Date(date).toLocaleString('ru-RU', {
              dateStyle: 'long',
              timeStyle: 'short',
            })}
          </time>
        )}
      </header>
      <div className="ar-content" tabIndex={0}>
        {children}
      </div>
    </dialog>
  )
}
function Details({
  value,
  dict,
}: {
  value: unknown
  dict: Record<string, string>
}): ReactNode {
  if (value == null) return null
  if (typeof value === 'object')
    return (
      <ul>
        {Object.entries(value).map(([k, v]) => (
          <li key={k}>
            {!Array.isArray(value) && (
              <strong>
                {dict[k] || (/^\d+$/.test(k) ? 'Месяц ' + k : 'Позиция')} ·{' '}
              </strong>
            )}
            {k==='price_basis' && (v==='gross'||v==='net')
              ? v==='gross'?'Цена включает НДС':'Цена не включает НДС'
              : <Details value={v} dict={dict} />}
          </li>
        ))}
      </ul>
    )
  return typeof value === 'string' ? (
    <Content text={value} dict={dict} />
  ) : typeof value === 'number' ? (
    value.toLocaleString('ru-RU', { maximumFractionDigits: 8 })
  ) : value ? (
    'Да'
  ) : (
    'Нет'
  )
}
export function AnalysisCards({
  data: d,
  names,
  overview,
  roles,
  labels,
  titles,
  show, renderQuestion,
}: Props) {
  const [selected, setSelected] = useState('')
  const dict = { ...titles, ...words, ...roles }
  return (
    <div className="product-cards ar-grid">
      {names.map((name) => {
        const saved = d.progress?.steps.find((s) => s.name === name)
        if (!saved && !overview) return null
        const step: Step = saved ?? {
          name,
          state: 'CREATED',
          reason: '',
          reused: false,
          duration_s: null,
        }
        const title =
          overview && name === 'A-17'
            ? 'Итог независимой проверки'
            : roles[name]
        const verdict = d.assessments?.[name]
        const proposal = d.proposals[name] as
          | Record<string, unknown>
          | undefined
        const experiments =
          name === 'A-21' ? (d.models[1]?.diagnostics?.sensitivity ?? []) : []
        const measured = experiments.filter((x) => x.delta != null)
        const checks =
          name === 'A-14'
            ? d.models.flatMap((m) => (m.diagnostics ? [m.diagnostics] : []))
            : []
        const findings = [...new Set(checks.flatMap((x) => x.issues))]
        const money = (x: number) =>
          x.toLocaleString('ru-RU', { maximumFractionDigits: 0 }) + ' ₽'
        const technical = measured.length
          ? 'Проверено факторов в базовом сценарии — ' + measured.length
          : checks.length
            ? findings.length
              ? findings.join('. ')
              : 'Программная сверка пройдена по трём сценариям. Условия оплаты и начисления согласованы.'
            : ''
        const text =
          d.reading?.[name] ??
          (d.opinions[name] || String(proposal?.rationale || ''))
        const previous = measured.length > 0 && verdict === 'INSUFFICIENT_DATA'
        if (overview && !text && !technical && !saved) return null
        const absent =
          name === 'A-21' &&
          !measured.length &&
          (verdict === 'INSUFFICIENT_DATA' ||
            (!text && step.state !== 'RUNNING' && overview))
        const form=d.progress?.questions?.[name]
        const limited=d.progress?.coverage?.[name]
        const assessment = form?.expert ? 'Требует уточнений' : verdict==='CLARIFY' ? 'Допущения не подтверждены' : previous
          ? 'Расчёт выполнен'
          : absent
            ? 'Не выполнен'
            : verdict && words[verdict]
        const error =
          step.reason === 'AI_UNKNOWN' ||
          step.state === 'FAILED' ||
          step.state === 'RETRY_REQUIRED'
        const running = step.state === 'RUNNING'
        const reasons: Record<string, string> = {
          RECOVERED_RECEIPT:
            'Запрос завершён. Финансовые параметры восстановлены из сохранённого ответа и прошли проверку. При продолжении повторная генерация этого этапа не потребуется.',
          QUEUE_TIMEOUT: 'За 410 секунд исполнитель не освободился. Запрос не отправлен. Повторите этап, когда очередь освободится.',
          INVALID_OPINION: 'Итоговое заключение не получено.',
          INVALID_REFERENCE:
            'В заключении есть ссылка вне проверяемых расчётов.',
          BUDGET_EXHAUSTED:
            'Достигнут лимит расходов. Новый запрос не отправлен.',
          AI_INVALID: 'Провайдер не вернул полный ответ.',
          AI_ERROR: 'Провайдер не выполнил запрос.',
          INVALID_PROPOSAL: 'Предложение не удалось применить к модели.',
          EMPTY_PROPOSAL: 'Ответ не содержит предложения',
          CIRCUIT_OPEN:
            'Запрос не отправлен. Приостановка после сбоев связи с провайдером.',
          CIRCUIT_COOLDOWN:
            'Запрос ещё не отправлен. Ожидаем восстановления связи.',
          AI_UNKNOWN: d.progress?.new_attempts?.[name]?.timeout
            ? 'Истекло время ожидания ответа. Результат не получен. Повтор автоматически не выполняется.'
            : 'Ответ провайдера не получен. Автоматический повтор остановлен.',
          INSUFFICIENT_DATA: 'Уточните недостающие условия для продолжения.',
        }
        const info =
          (name === 'A-11' && proposal?.jurisdiction === 'RU'
            ? 'Юрисдикция модели — РФ. Выбор налогового режима предварительный и зависит от условий проекта.' : '') ||
          (form && !form.expert ? 'Уточните параметры в карточке этапа.' : '') ||
          (step.reason === 'RECOVERED_RECEIPT' && step.cut_basis
            ? 'Провайдер прервал ответ в обоснованиях. Обязательные параметры восстановлены и прошли проверку формата и единиц. Оценки остаются предварительными. Повторный запрос не нужен.'
            : '') ||
          reasons[step.reason] ||
          (step.state==='DEPENDENCY_BLOCKED' ? 'Не получены необходимые результаты предыдущих этапов.' : '') ||
          (step.reason === 'CONTEXT_LIMIT'
            ? 'Данные этапа не помещаются в запрос. Сократите пояснения или уточните состав параметров. Запрос не отправлен.'
            : error
              ? 'Этап не завершён. Проверьте состояние анализа перед продолжением.'
              : name === 'scenarios' && d.models.length
                ? 'Сохранено сценариев: ' + d.models.length
                : name === 'sources'
                  ? 'Источники приведены в обоснованиях доступных этапов.'
                  : '')
        const status = (
          <div className="ar-meta">
            <span
              data-tone={
                error
                  ? 'red'
                  : limited ? 'amber' : step.state === 'SUCCEEDED'
                    ? 'green'
                    : running ||
                        ['PARTIAL', 'BLOCKED', 'WAITING_FOR_INPUT','CLARIFICATION_REQUIRED'].includes(
                          step.state,
                        )
                      ? 'amber'
                      : ''
              }
            >
              {running && <LoaderCircle className="rm-spin" size={14} />}{' '}
              {technical && 'AI · '}
              {limited?'Частичная проверка':form&&!form.expert?'Требуются уточнения':step.reason === 'CIRCUIT_COOLDOWN'
                ? 'Пауза перед отправкой'
                : step.reason === 'CIRCUIT_OPEN' ||
                    step.state === 'DEPENDENCY_BLOCKED'
                  ? step.state === 'DEPENDENCY_BLOCKED' ? 'Ждёт результата' : 'Не запускался'
                  : step.reason === 'AI_UNKNOWN'
                    ? 'Ответ не получен'
                    : step.reason === 'RECOVERED_RECEIPT'
                      ? 'Параметры восстановлены'
                      : d.progress?.fragments?.[name]?.length &&
                          step.state !== 'SUCCEEDED' &&
                          !running
                        ? 'Частичный ответ'
                        : labels[step.state] || 'Ожидает проверки'}
            </span>
            <Duration step={step} />
            {assessment && (
              <strong
                data-tone={
                  verdict === 'CONFLICT' || verdict === 'REJECT'
                    ? 'red'
                    : verdict === 'CLEAR'
                      ? 'green'
                      : 'amber'
                }
              >
                {assessment}
              </strong>
            )}
          </div>
        )
        const summary = info || preview(text) || (technical ? "Расчёт доступен в подробностях." : "")
        return (
          <article className="ar-card" data-state={step.state} key={name}>
            <b>{title}</b>
            {status}
            <p>
              {/^\s*[[{]/.test(summary) && summary.includes('":')
                ? ''
                : readable(
                    summary
                      .replace(/!?\[([^\]]+)\]\([^)]+\)/g, '$1')
                      .replace(/[*#`_]{2,}/g, '')
                      .slice(0, 350),
                    dict,
                  )}
            </p>
            <button
              type="button"
              className="button secondary"
              aria-haspopup="dialog"
              onClick={() => setSelected(name)}
            >
              {form?'Ответить на вопрос':d.opinions[name] ? 'Открыть заключение' : 'Подробнее'}
            </button>
            {selected === name && (
              <AnalysisResultModal
                title={title}
                status={status}
                date={step.finished || step.started}
                close={() => setSelected('')}
              >
            {technical && (
              <strong data-tone={findings.length ? 'amber' : 'green'}>
                {measured.length
                  ? 'Чувствительность рассчитана'
                  : findings.length
                    ? 'Проверка с замечаниями'
                    : 'Программная сверка пройдена'}
              </strong>
            )}
                {absent && (
                  <p>
                    Анализ чувствительности не выполнен. Нет сохранённого
                    результата сравнения при изменении одного параметра.
                  </p>
                )}
                {limited && <p>{limited}</p>}
                {renderQuestion?.(name)}
                {name==='A-15' && d.models.map(m=>m.consistency?.length ?
                  <details key={m.name}><summary>{m.name} · сверка допущений</summary>
                  {m.consistency.map(x=><p key={x}>{x}</p>)}</details>:null)}
                {!form&&info && <p>{info}</p>}
                {name >= 'A-13' &&
                  name <= 'A-22' &&
                  d.models.length === 3 &&
                  d.models.every((m) => m.actuals?.profit != null) && (
                    <details className="ar-facts">
                      <summary>
                        Фактические показатели расчёта · 60 месяцев
                      </summary>
                      <div className="ar-table" tabIndex={0}>
                        <table>
                          <thead>
                            <tr>
                              <th>Показатель</th>
                              {d.models.map((m) => (
                                <th key={m.scenario}>{m.name}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries({
                              profit: 'Чистая прибыль',
                              first_nonnegative_ebit_month:
                                'Первый месяц продаж с неотрицательной операционной прибылью',
                              levies: 'Взносы',
                              change_cash: 'Изменение денег',
                              FCF: 'Поток проекта',
                              NEED: 'Потребность в финансировании',
                              GAP: 'Непокрытый дефицит',
                              PP: 'Первое достижение окупаемости',
                              ...(d.models[1]?.payback ? {stablePP:'Устойчивая окупаемость',DPP:'Первое достижение с дисконтированием',stableDPP:'Устойчивая с дисконтированием'} : {}),
                            }).map(([field, label]) => (
                              <tr key={field}>
                                <th>{label}</th>
                                {d.models.map((m) => {
                                  const n =
                                    m.actuals?.[field] ??
                                    m.metrics[field]?.value
                                  return (
                                    <td key={m.scenario}>
                                      {field.startsWith('stable')
                                        ? (m.payback?.[field.slice(6)]?.stable == null ? 'Не достигнута' : m.payback[field.slice(6)].stable+' мес.')
                                        : field === 'PP' || field==='DPP'
                                        ? show(m.metrics, field)
                                        : field.endsWith('_month')
                                          ? n == null
                                            ? 'Не достигнута'
                                            : 'Месяц ' + n
                                          : n == null
                                            ? 'Нет данных'
                                            : money(n)}
                                    </td>
                                  )
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </details>
                  )}

                {['sources', 'A-05', 'A-13'].includes(name) &&
                  !!d.citations?.length && (
                    <details>
                      <summary>Материалы исследования</summary>
                      {d.citations.map((c, i) => (
                        <blockquote key={i}>
                          <small>{c.relation==='supplier'?'Поставщик':c.relation==='salary'?'Зарплаты':'Рыночный материал'} · не проверено {c.date && ' · '+c.date.slice(0,10)}</small>
                          <p>{c.quote}</p>
                          <a
                            href={c.url}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            Открыть источник
                          </a>
                        </blockquote>
                      ))}
                    </details>
                  )}
                {checks.length > 0 && (
                  <section>
                    <h3>Программная проверка</h3>
                    <p>{technical}</p>
                    {!text && <p>Экспертное заключение не получено.</p>}
                  </section>
                )}
                {experiments.length > 0 && (
                  <section>
                    <h3>Базовый сценарий</h3>
                    <p>
                      Меняется один фактор за раз. Остальные условия
                      сохраняются.
                    </p>
                    <div className="ar-table" tabIndex={0}>
                      <table>
                        <thead>
                          <tr>
                            <th>Фактор</th>
                            <th>NPV</th>
                            <th>Изменение NPV</th>
                          </tr>
                        </thead>
                        <tbody>
                          {experiments.map((t) => (
                            <tr key={t.label}>
                              <th>{t.label}</th>
                              {t.delta != null && t.npv != null ? (
                                <>
                                  <td>{money(t.npv)}</td>
                                  <td>
                                    {t.delta > 0 ? '+' : ''}
                                    {money(t.delta)}
                                  </td>
                                </>
                              ) : (
                                <td colSpan={2}>{t.reason}</td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                )}
                <SupportingNotes notes={d.assumptions} role={name} />
                {d.progress?.fragments?.[name]?.map((part, i) => (
                  <details
                    key={i}
                    open={!text || step.reason === 'RECOVERED_RECEIPT'}
                  >
                    <summary>
                      {step.reason === 'RECOVERED_RECEIPT'
                        ? 'Проверенные данные из сохранённого ответа'
                        : 'Частичный ответ · до итоговой проверки'}
                    </summary>
                    {part.note && <Content text={part.note} dict={dict} />}
                    <ul>
                      {part.lines.map((line, j) => (
                        <li key={j}>{line}</li>
                      ))}
                    </ul>
                    {!!part.missing.length && (
                      <p>
                        Требуется дополнить или проверить —{' '}
                        {part.missing.join(', ')}
                      </p>
                    )}
                  </details>
                ))}
                {text &&
                  step.reason !== 'RECOVERED_RECEIPT' &&
                  (previous ? (
                    <details>
                      <summary>Заключение до расчёта чувствительности</summary>
                      <Content text={text} dict={dict} />
                    </details>
                  ) : (
                    <>
                      <h3>Вывод</h3>
                      <Content text={text} dict={dict} />
                    </>
                  ))}
                {text.includes('¹') && (
                  <small>
                    ¹ Вероятное прочтение повреждённого слова по другим
                    фрагментам анализа.
                  </small>
                )}
                {Object.entries(d.assumptions?.findings?.[name] ?? {}).map(
                  ([key, v]) => (
                    <section key={key}>
                      <h3>
                        {
                          (
                            {
                              parameter: 'Параметр',
                              issue: 'Замечание',
                              basis: 'Основание',
                              severity: 'Существенность',
                              effect: 'Последствия',
                              question: 'Что уточнить',
                            } as Record<string, string>
                          )[key]
                        }
                      </h3>
                      <Content text={String(v)} dict={dict} />
                    </section>
                  ),
                )}
                {proposal && (
                  <>
                    {Object.entries(proposal)
                      .filter(([k]) => !['rationale', 'source'].includes(k))
                      .map(([k, v]) => (
                        <section key={k}>
                          <h3>{dict[k] || 'Параметр'}</h3>
                          {k === 'jurisdiction'
                            ? <p>{v === 'RU' ? 'Российская Федерация · задана платформой' : 'Не применялась в этой версии'}</p>
                            : <Details value={v} dict={dict} />}
                        </section>
                      ))}
                    {name==='A-10' && d.method==='IFTP-2.2-research' && d.models.length>0 &&
                      Object.values((proposal.offers??{}) as Record<string,{price_basis?:string}>).some(o=>!o.price_basis) &&
                      <p>В сохранённой версии для тарифов без явного признака НДС налог выделен из указанной цены. Уточнить условие можно в параметрах монетизации.</p>}
                    {proposal.source != null && (
                      <details>
                        <summary>Источник</summary>
                        <Details value={proposal.source} dict={dict} />
                      </details>
                    )}
                  </>
                )}
                {name === 'sources' &&
                  [
                    ...new Set(
                      Object.values(d.proposals).map(
                        (v) => (v as { source?: string })?.source,
                      ),
                    ),
                  ].map((s) => s && <Content key={s} text={s} dict={dict} />)}
                {name === 'scenarios' && !!d.models.length && (
                  <div className="ar-table" tabIndex={0}>
                    <table>
                      <thead>
                        <tr>
                          <th>Сценарий</th>
                          {keys.map((k) => (
                            <th key={k}>{caption(k)}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {d.models.map((m) => (
                          <tr key={m.name}>
                            <th>{m.name}</th>
                            {keys.map((k) => (
                              <td key={k}>{show(m.metrics, k)}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {!text && !info && !proposal && !absent && (
                  <p>Заключение пока не сохранено.</p>
                )}
              </AnalysisResultModal>
            )}
          </article>
        )
      })}
    </div>
  )
}
