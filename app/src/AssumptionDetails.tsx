import { Content } from './AnalysisResultModal'
import { words } from './lib/analysisLabels'
type Evidence = {
  origin: string
  uncertainty: string
  unit: string
  basis: string
  specific: boolean
  breakdown?: { label: string; rub: number }[]
  title?: string
  url?: string
  quote?: string
  published?: string
  retrieved?: string
  geography?: string
  conversion?: string
}
export type Assumptions = {
  fields: Record<string, Evidence>
  findings: Record<string, Record<string, string>>
  issues: string[]
  study: Record<string, string>
  demand: Record<string, string>
  staffing: Record<string, string>
}
const labels: Record<string, string> = {
  audience: 'Аудитория',
  geography: 'География',
  segments: 'Сегменты',
  needs: 'Потребности',
  direct: 'Прямые конкуренты',
  indirect: 'Косвенные конкуренты',
  alternatives: 'Альтернативы',
  tariffs: 'Тарифы',
  sales: 'Продажи',
  scale: 'Масштабирование',
  pessimistic: 'Пессимистичный',
  base: 'Базовый',
  optimistic: 'Оптимистичный',
}
export function SupportingNotes({notes,role}:{notes?:Assumptions;role:string}) {
  if(!notes) return null
  const entries = Object.entries(role === 'A-05' ? notes.study : role === 'A-10' ? notes.demand : {})
  if(!entries.length) return null
  return <details className="fw-method">
    <summary>{role==='A-05'?'Подробности исследования':'Обоснование спроса'}</summary>
    {entries.map(([key,value])=><section key={key}><b>{labels[key]}</b><Content text={value} dict={words}/></section>)}
  </details>
}
export function Basis({
  info,
  staff,
  dict,
}: {
  info?: Evidence
  staff?: string
  dict: Record<string, string>
}) {
  if (!info) return null
  return (
    <details className="fw-method">
      <summary>Основание · {info.unit}</summary>
      <small>
        {info.origin} · неопределённость {info.uncertainty}
      </small>
      {!info.specific && <p>Отдельного обоснования нет. Пояснение группы</p>}
      <Content text={info.basis} dict={dict} />
      {info.basis?.includes("¹") && <small>¹ Вероятное прочтение повреждённого слова по другим фрагментам анализа.</small>}
      {info.breakdown?.map((line) => (
        <p key={line.label}>
          {line.label} · {line.rub.toLocaleString('ru-RU')} ₽
        </p>
      ))}
      {staff && <Content text={staff} dict={dict} />}
      {info.quote && (
        <>
          <blockquote>{info.quote}</blockquote>
          {info.url && /^https?:\/\//i.test(info.url) ? (
            <a href={info.url} target="_blank" rel="noopener noreferrer">
              {info.title}
            </a>
          ) : (
            info.title
          )}
          <p>
            Публикация · {info.published || 'дата неизвестна'} · Получено ·{' '}
            {info.retrieved
              ? new Date(info.retrieved).toLocaleDateString('ru-RU')
              : 'дата неизвестна'}
          </p>
          <small>
            География по оценке аналитика · {info.geography || 'не указана'} ·{' '}
            {info.conversion}. Совпадение цитаты ещё не подтверждает
            применимость.
          </small>
        </>
      )}
    </details>
  )
}
