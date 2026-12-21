import { uuidV4 } from './lib/uuid'
import { outdated } from './lib/resultFreshness'
import { Send } from 'lucide-react'
import { useEffect, useState, useRef } from 'react'
import { customerText } from './lib/customerText'
import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import math from 'remark-math'
import katex from 'rehype-katex'
import { api } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'
import { metric, keys, caption, type Metrics } from './lib/metrics'
import './Analysis.css'

type Turn = {
  id: string
  question: string
  pending: boolean
  current_mode: boolean
  fixture: boolean
  revision: number
  sources: { url: string; quote: string }[]
  reply?: {
    answer: string
    action: string
    field: string
    unit: string
    value: number | null
  }
}
type Field = {
  key: string
  label: string
  unit: string
  minimum: number
  maximum: number
  integer: boolean
  default: string | number
  group: string
}
type Draft = {
  revision: number
  data: Record<string, string | number>
  origins?: Record<string, { locked?: boolean }>
}
type Result = {
  job: { state: string }
  metrics: Metrics | null
  draft_revision: number | null
  assumptions?: Draft['data'] | null
}
const waiting = (items: Turn[]) => items.some((t) => t.pending)
const calculating = (r: Result) => ['WAITING', 'RUNNING'].includes(r.job.state)
type Props = {
  base: string
  version: string
  baseline?: string
  scenario: string
  onError: (e: unknown) => void
  open: () => void
  analysis: () => void
  refresh: () => void
}
export default function Dialogue({
  base,
  version,
  scenario,
  baseline,
  onError,
  open,
  analysis,
  refresh,
}: Props) {
  const scope = { version_id: version, scenario_id: scenario || null }
  const query =
    '?' +
    new URLSearchParams({
      version_id: version,
      ...(scenario ? { scenario_id: scenario } : {}),
    })
  const url = base + '/workflows/dialogue'
  const messages = usePortalQuery<Turn[]>(url + query, onError, waiting)
  const root = base + '/calculations'
  const draft = usePortalQuery<Draft>(
    root + '/experiment-draft' + query,
    onError,
  )
  const info = usePortalQuery<{ fields: Field[] }>(
    root + '/experiments',
    onError,
  )
  const answers = usePortalQuery<{
    data: Record<string, string>
    questions: { parameter: string; question: string; unit: string }[]
  }>(base + '/workflows/assistant-answers?version_id=' + version, onError)
  const [mapping, map] = useState<Record<string, string>>({})
  const [question, setQuestion] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const recent = usePortalQuery<{
    items: {
      id: string
      state: string
      version_id: string
      scenario_id: string | null
    }[]
  }>(root + '?limit=50', onError)
  const [job, setJob] = useState('')
  const selectedJob =
    job ||
    recent.data?.items.find(
      (i) =>
        i.version_id === version &&
        i.scenario_id === scope.scenario_id &&
        ['SUCCEEDED', 'PARTIAL'].includes(i.state),
    )?.id
  const saved = usePortalQuery<Result>(
    selectedJob ? root + '/experiments/' + selectedJob + '/saved' : null,
    onError,
    calculating,
  )
  const token = useRef({ key: '', body: '' })
  const last = messages.data?.at(-1)
  const reply = last?.reply
  const d = draft.data
  const allFields = info.data?.fields ?? []
  const eligible: Record<string, string[]> = {
    launch_month: ['P-1-H5'],
    sales_volume: ['P-4-E36', 'P-4-F36'],
    unit_price: ['P-4-E40', 'P-4-F40'],
  }
  const contextOnly: Record<string, string> = {
    payroll: 'ФОТ команды нельзя записать как оклад сотрудника.',
    operating_costs: 'Нужна разбивка по статьям затрат.',
    capex: 'Нужны количество, цена и срок службы каждой позиции.',
  }
  const candidate = (field: Field, value: number) =>
    !d?.origins?.[field.key]?.locked &&
    Number.isFinite(value) &&
    value >= field.minimum &&
    value <= field.maximum &&
    (!field.integer || Number.isInteger(value))
  const changes = allFields.flatMap((f) => {
    if (
      !d ||
      !last?.current_mode ||
      last?.revision !== d.revision ||
      d.origins?.[f.key]?.locked
    )
      return []
    const before = d.data[f.key] ?? f.default
    const after =
      (reply?.action === 'salary20' || reply?.action === 'salary15') &&
      /увелич|подними|повысь|поднять|повысить/i.test(last.question) &&
      (reply.action === 'salary15' ? /\b15\s*%/ : /\b20\s*%/).test(
        last.question,
      ) &&
      f.group === 'Персонал и зарплаты' &&
      (!/разработчик/i.test(last.question) ||
        /Developer|Tech Lead/i.test(f.label)) &&
      f.unit === '₽/мес.' &&
      typeof before === 'number'
        ? Math.round(before * (reply.action === 'salary15' ? 115 : 120)) / 100
        : reply?.action === 'change' &&
            f.key === reply.field &&
            f.unit === reply.unit &&
            (Object.values(eligible).flat().includes(f.key) ||
              (/^P-3-E(18|20|22|24|26|28|30|32|34|36|38|40)$/.test(f.key) &&
                /оклад|зарплат/i.test(last.question)) ||
              (/^P-2-[CD]7$/.test(f.key) && /сервер/i.test(last.question))) &&
            reply.value != null &&
            !/\d\s*%/.test(last.question) &&
            last.question
              .replace(/(?<=\d)[ \u00a0\u202f](?=\d{3}\b)/g, '')
              .replace(',', '.')
              .split(/[^0-9.-]+/)
              .includes(String(reply.value))
          ? reply.value
          : null
    return after != null &&
      after !== before &&
      after >= f.minimum &&
      after <= f.maximum &&
      (!f.integer || Number.isInteger(after))
      ? [{ f, before, after }]
      : []
  })
  async function perform(
    kind: 'ask' | 'save' | 'calculate' | 'map',
    entry?: { key: string; value: number },
  ) {
    if (kind === 'map' && !entry) return
    if (!d || busy || last?.pending) return
    if (kind === 'save' && !changes.length) return
    setBusy(true)
    setNotice('')
    try {
      if (kind === 'save' || kind === 'map') {
        const updated = await api<Draft>(root + '/experiment-draft', 'PUT', {
          ...scope,
          revision: d.revision,
          assumptions: {
            ...d.data,
            ...(entry
              ? { [entry.key]: entry.value }
              : Object.fromEntries(changes.map((c) => [c.f.key, c.after]))),
          },
        })
        draft.refresh()
        refresh()
        try {
          const next = await api<{ id: string }>(
            root,
            'POST',
            { ...scope, draft_revision: updated.revision },
            uuidV4(),
          )
          setJob(next.id)
          setNotice('Изменения сохранены.')
        } catch (error) {
          onError(error)
          setNotice(
            'Изменения сохранены. Не удалось подтвердить запуск расчёта. Проверьте историю расчётов.',
          )
        }
      } else {
        const body =
          kind === 'ask'
            ? { ...scope, question, accepted: true }
            : { ...scope, draft_revision: d.revision }
        const encoded = JSON.stringify(body)
        if (token.current.body !== encoded)
          token.current = { body: encoded, key: uuidV4() }
        const r = await api<{ id: string }>(
          kind === 'ask' ? url : root,
          'POST',
          body,
          token.current.key,
        )
        token.current = { key: '', body: '' }
        if (kind === 'ask') {
          setQuestion('')
          messages.refresh()
        } else {
          setJob(r.id)
          setQuestion('')
          refresh()
        }
      }
    } catch (e) {
      onError(e)
      setNotice(e instanceof Error ? e.message : 'Действие недоступно')
    } finally {
      setBusy(false)
    }
  }
  const log = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [messages.data?.length, last?.pending])
  const disabled =
    busy ||
    draft.loading ||
    saved.loading ||
    messages.loading ||
    !d ||
    !!last?.pending ||
    !!(saved.data && calculating(saved.data))
  return (
    <section className="panel conversation">
      <div
        className="rq-scroll"
        role="log"
        tabIndex={0}
        ref={log}
        style={{ maxHeight: '52dvh' }}
      >
        {!messages.data?.length && (
          <p>
            Обсудите проект, попросите проверить исходные данные или объяснить
            результаты расчёта.
          </p>
        )}
        {messages.data?.map((t) => (
          <article key={t.id}>
            <div className="rq-user">{t.question}</div>
            <div className="rq-answer">
              {t.fixture && <small>Тестовый ответ AI</small>}
              {t.pending ? (
                <p role="status">Помощник изучает данные…</p>
              ) : t.reply ? (
                <Markdown
                  skipHtml
                  remarkPlugins={[gfm, math]}
                  rehypePlugins={[
                    [katex, { trust: false, maxExpand: 200, maxSize: 10 }],
                  ]}
                  components={{
                    img: () => null,
                    a: ({ href, children }) =>
                      t.sources.some(
                        (s) => s.url === href && href?.startsWith('https://'),
                      ) ? (
                        <a href={href} rel="noreferrer" target="_blank">
                          {children}
                        </a>
                      ) : (
                        <>{children}</>
                      ),
                  }}
                >
                  {t.reply.answer.trim().startsWith('{')
                    ? 'Нужна проверка формата ответа.'
                    : customerText(t.reply.answer)
                        .replace(/\b(?:A-\d\d|P-\d+-[A-Z]+\d+)\b/g, 'параметр')
                        .replace(/\b[a-z]+(?:_[a-z]+)+\b/g, 'показатель')}
                </Markdown>
              ) : (
                <p>Ответ не получен. Автоматического повтора нет.</p>
              )}
              {!!t.sources.length && (
                <details>
                  <summary>Материалы в контексте · требуют проверки</summary>
                  {t.sources.map((s, j) => (
                    <blockquote key={j}>
                      {s.quote}{' '}
                      {s.url.startsWith('https://') && (
                        <a href={s.url} target="_blank" rel="noreferrer">
                          Источник
                        </a>
                      )}
                    </blockquote>
                  ))}
                </details>
              )}
            </div>
          </article>
        ))}
      </div>
      {!!answers.data?.questions.length && (
        <details>
          <summary>Ответы о бизнесе · {answers.data.questions.length}</summary>
          {answers.data.questions.map((q) => {
            const raw = answers.data?.data[q.parameter] ?? ''
            const value = /^\d+(?:[.,]\d+)?$/.test(raw)
              ? Number(raw.replace(',', '.'))
              : NaN
            const options = allFields.filter(
              (f) =>
                eligible[q.parameter]?.includes(f.key) && candidate(f, value),
            )
            const selected = options.find((f) => mapping[q.parameter] === f.key)
            return (
              <div key={q.parameter}>
                <p>
                  {q.question} <strong>{raw}</strong> · {q.unit}
                </p>
                {options.length ? (
                  <>
                    <select
                      aria-label={'Статья для ответа · ' + q.question}
                      value={selected?.key ?? ''}
                      onChange={(e) =>
                        map({ ...mapping, [q.parameter]: e.target.value })
                      }
                    >
                      <option value="">Выберите точную статью</option>
                      {options.map((f) => (
                        <option key={f.key} value={f.key}>
                          {f.label} · {f.unit}
                        </option>
                      ))}
                    </select>
                    {selected && (
                      <button
                        className="button secondary"
                        disabled={disabled}
                        onClick={() =>
                          perform('map', { key: selected.key, value })
                        }
                      >
                        Принять · {d?.data[selected.key] ?? selected.default} →{' '}
                        {value} {selected.unit}
                      </button>
                    )}
                  </>
                ) : (
                  <small>
                    {contextOnly[q.parameter] ??
                      'Только контекст. Нужны число без текста, допустимый диапазон и незакреплённая статья.'}
                  </small>
                )}
              </div>
            )
          })}
        </details>
      )}
      {changes.length > 0 ? (
        <div>
          <h3>Предложение · проверьте соответствие статье</h3>
          {changes.map((c) => (
            <p key={c.f.key}>
              {c.f.label} · {c.before.toLocaleString('ru-RU')} →{' '}
              <strong>
                {c.after.toLocaleString('ru-RU')} {c.f.unit}
              </strong>
            </p>
          ))}
          <button
            className="button secondary"
            disabled={disabled}
            onClick={() => perform('save')}
          >
            Подтвердить и пересчитать
          </button>
        </div>
      ) : (
        reply?.action === 'change' && (
          <p>
            Нет доступного изменения. Проверьте статью, единицу, закрепление и
            актуальность значений.
          </p>
        )
      )}
      {notice && <p role="status">{notice}</p>}
      {saved.data && (
        <section aria-live="polite">
          <h3>
            {calculating(saved.data)
              ? 'Выполняется расчёт…'
              : saved.data.metrics
                ? job
                  ? 'Расчёт обновлён'
                  : 'Результат расчёта'
                : 'Расчёт недоступен'}
          </h3>
          {saved.data.metrics && d && outdated(saved.data, d) && (
            <p>
              Предыдущий расчёт. Сверьте текущие входы и пересчитайте сценарий.
            </p>
          )}
          {saved.data.metrics && (
            <div className="report-numbers">
              {keys.map((k) => (
                <div key={k}>
                  {caption(k)}
                  <strong>{metric(k, saved.data?.metrics?.[k]?.value)}</strong>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (
            /подготовь|построй|составь/i.test(question) &&
            /финансовую модель|бизнес.план/i.test(question)
          ) {
            analysis()
            return
          }
          if (
            /^пересчитай(?:те)? (?:этот |текущий |базовый )?сценарий[.!]?$/i.test(
              question.trim(),
            )
          ) {
            if (/базовый/i.test(question) && scenario !== (baseline ?? '')) {
              setNotice(
                'Выбран другой сценарий. Выберите базовый в разделе «Выбор данных диалога» и повторите команду.',
              )
              return
            }
            void perform('calculate')
            return
          }
          void perform('ask')
        }}
      >
        <textarea
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault()
              if (!disabled && question.trim())
                e.currentTarget.form?.requestSubmit()
            }
          }}
          id="model-question"
          aria-label="Вопрос помощнику"
          maxLength={800}
          placeholder="Например, оцени команду для MVP или объясни, почему изменился NPV"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div className="portal-actions">
          <button
            className="button primary"
            disabled={disabled || !question.trim()}
          >
            <Send size={17} /> Спросить AI
          </button>
          <button
            type="button"
            className="button secondary"
            disabled={disabled}
            onClick={() => perform('calculate')}
          >
            Пересчитать сценарий
          </button>
          <button type="button" className="portal-link" onClick={open}>
            К модели
          </button>
          <button type="button" className="portal-link" onClick={analysis}>
            {reply?.action === 'analysis'
              ? 'Подтвердить условия анализа'
              : 'Перейти к полному анализу'}
          </button>
        </div>
      </form>
    </section>
  )
}
