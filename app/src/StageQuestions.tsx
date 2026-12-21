import { uuidV4 } from './lib/uuid'
import { useState, useRef } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { api } from './lib/portalApi'
type Question = {
  id: string
  title: string
  question: string
  why: string
  unit: string
  type: string
  allowed: string[]
  minimum: number | null
  maximum: number | null
  required: boolean
  recommendation?: number | null
}
export type StageForm = { fields: Question[]; estimate: boolean; expert?: boolean; calls?: number }
type Row = { period: string; value: string }
type Draft = { inputs: Record<string, string>; rows: Record<string, Row[]> }
function read(key: string): Draft {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(key) ?? 'null')
    if (parsed?.inputs && parsed?.rows) return parsed
  } catch {
    /* storage disabled */
  }
  return { inputs: {}, rows: {} }
}
export function StageQuestions({
  form,
  role,
  run,
  scope,
  url,
  refresh,
  disabled,
  paid,
}: {
  form: StageForm
  role: string
  run: string
  scope: string
  url: string
  refresh: () => Promise<void>
  disabled: boolean
  paid: boolean
}) {
  const key = ['stage', scope, url, run, role].join(':')
  const [draft, setDraft] = useState(() => read(key))
  const [error, setError] = useState('')
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [local, setLocal] = useState(false)
  function save(next: Draft) {
    setDraft(next)
    try {
      sessionStorage.setItem(key, JSON.stringify(next))
      setError('')
    } catch {
      setError(
        'Браузер не сохраняет черновик. Отправьте ответы до закрытия окна.',
      )
    }
  }
  async function submit(estimate: boolean) {
    if (sending.current || disabled) return
    sending.current = true
    setBusy(true)
    setError('')
    try {
      const values: Record<string, unknown> = {}
      if (!estimate)
        for (const q of form.fields) {
          const s = draft.inputs[q.id]?.trim()
          const rows = draft.rows[q.id] ?? []
          if (q.type === 'schedule') {
            if (new Set(rows.map((r) => Number(r.period))).size !== rows.length)
              throw Error(q.title + ' — объедините суммы за один месяц.')
            values[q.id] = Object.fromEntries(
              rows.map((r) => [String(Number(r.period)), Number(r.value)]),
            )
          } else if (q.type === 'list') {
            values[q.id] = rows.map((r) => r.value.trim())
          } else if (s)
            values[q.id] =
              q.type === 'percent'
                ? Number(s) / 100
                : q.type === 'boolean'
                  ? s === '1'
                  : ['money', 'number', 'month'].includes(q.type)
                    ? Number(s)
                    : s
        }
      await api(
        url + '/prepare',
        'POST',
        {
          resume: run,
          accepted: true,
          approve_provider: !local,
          reply: { role, values, estimate },
        },
        uuidV4(),
      )
      try {
        sessionStorage.removeItem(key)
      } catch {
        /* scoped to prior run */
      }
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось сохранить ответы.')
    } finally {
      setBusy(false)
      sending.current = false
    }
  }
  return (
    <form
      className="stage-form"
      onSubmit={(e) => {
        e.preventDefault()
        void submit(false)
      }}
    >
      <h3>Уточните параметры</h3>
      <div className="stage-fields">
        {form.fields.map((q) => {
          const rows = draft.rows[q.id] ?? []
          const patch = (rows: Row[]) =>
            save({ ...draft, rows: { ...draft.rows, [q.id]: rows } })
          const value = draft.inputs[q.id] ?? ''
          const scale = q.type === 'percent' ? 100 : 1
          const common = {
            value,
            required: q.required,
            'aria-label': q.title,
            onChange: (
              e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>,
            ) =>
              save({
                ...draft,
                inputs: { ...draft.inputs, [q.id]: e.target.value },
              }),
          }
          const schedule = q.type === 'schedule'
          return (
            <fieldset key={q.id}>
              <legend>
                {q.title}
                {q.unit ? ' · ' + q.unit : ''}
                {q.required ? ' *' : ''}
              </legend>
              {q.question !== 'Уточните значение' && <p>{q.question}</p>}
              {q.why && <small>{q.why}</small>}
              {schedule || q.type === 'list' ? (
                <>
                  {rows.map((r, i) => (
                    <div className="stage-row" key={i}>
                      {schedule && (
                        <input
                          aria-label={q.title + ' · месяц ' + (i + 1)}
                          placeholder="Месяц"
                          type="number"
                          min="1"
                          max="60"
                          required
                          value={r.period}
                          onChange={(e) =>
                            patch(
                              rows.map((x, j) =>
                                i === j ? { ...x, period: e.target.value } : x,
                              ),
                            )
                          }
                        />
                      )}
                      <input
                        aria-label={q.title + ' · значение ' + (i + 1)}
                        type={schedule ? 'number' : 'text'}
                        placeholder={schedule ? 'Сумма, ₽' : 'Значение'}
                        min="0"
                        max="10000000000"
                        required
                        value={r.value}
                        onChange={(e) =>
                          patch(
                            rows.map((x, j) =>
                              i === j ? { ...x, value: e.target.value } : x,
                            ),
                          )
                        }
                      />
                      <button
                        className="button secondary"
                        type="button"
                        aria-label={'Убрать строку ' + (i + 1)}
                        onClick={() => patch(rows.filter((_, j) => i !== j))}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  ))}
                  <button
                    type="button"
                    className="button secondary"
                    disabled={rows.length >= 60}
                    onClick={() => patch([...rows, { period: '', value: '' }])}
                  >
                    <Plus size={15} />{' '}
                    {schedule ? 'Добавить платёж' : 'Добавить'}
                  </button>
                </>
              ) : q.type === 'select' || q.type === 'boolean' ? (
                <select {...common}>
                  <option value="">Не задано</option>
                  {q.type === 'boolean' ? (
                    <>
                      <option value="1">Да</option>
                      <option value="0">Нет</option>
                    </>
                  ) : (
                    q.allowed.map((k) => (
                      <option value={k} key={k}>
                        {k === 'RU'
                          ? 'Россия'
                          : k === 'OTHER'
                            ? 'Другая страна'
                            : k}
                      </option>
                    ))
                  )}
                </select>
              ) : q.id==='context' ? (
                <textarea {...common} rows={5} maxLength={4000} />
              ) : (
                <input
                  {...common}
                  type={['text', 'date'].includes(q.type) ? q.type : 'number'}
                  step={q.type === 'percent' ? 'any' : 1}
                  min={q.minimum == null ? undefined : q.minimum * scale}
                  max={q.maximum == null ? undefined : q.maximum * scale}
                  maxLength={500}
                />
              )}
              {q.recommendation != null && (
                <small>
                  Оценка ИИ ·{' '}
                  {(q.recommendation * scale).toLocaleString('ru-RU')} {q.unit}
                </small>
              )}
            </fieldset>
          )
        })}
      </div>
      {paid && role === 'A-12' && (
        <label className="stage-local">
          <input
            type="checkbox"
            checked={local}
            onChange={(e) => setLocal(e.target.checked)}
          />{' '}
          Только расчёт, без новых запросов ИИ
        </label>
      )}
      {form.expert && <p>Пояснение обновит заключение и зависимые выводы. Для изменения чисел используйте «Параметры».</p>}
      {paid && !local && <small>Отправка разрешает платную обработку{form.calls ? ' · до '+form.calls+' этапов' : ''}. Готовые данные применяются без вызова автора.</small>}
      {error && <p role="alert">{error}</p>}
      <div className="portal-actions">
        <button className="button primary" disabled={busy || disabled}>
          {busy ? 'Сохраняем…' : 'Отправить ответ'}
        </button>
        {form.estimate && !local && (
          <button
            type="button"
            className="button secondary"
            disabled={
              busy ||
              disabled ||
              Object.values(draft.inputs).some(Boolean) ||
              Object.values(draft.rows).some((rows) => rows.length)
            }
            onClick={() => void submit(true)}
          >
            Использовать оценки ИИ
          </button>
        )}
      </div>
    </form>
  )
}
