import { Send, LoaderCircle } from 'lucide-react'
import { Content } from './AnalysisResultModal'
import './ResearchDialogue.css'

import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from './lib/portalApi'
import { usePortalQuery } from './lib/usePortalQuery'

type Turn = {
  id: string
  question: string
  pending: boolean
  request_key: string
  status: 'pending'|'complete'|'partial'|'empty'|'unknown'|'failed'|'oversize'
  fixture: boolean
  current_mode: boolean
  reply?: { answer: string }
}
const polling = (rows: Turn[]) => rows.some((t) => t.pending)
function ignored() {
  /* error is rendered inline */
}
export function ResearchDialogue({
  url,
  scenario,
  mock,
  archived,
}: {
  url: string
  scenario: string
  mock: boolean
  archived: boolean
}) {
  const path = url.split('/model/')[0] + '/dialogue',
    version = url.split('/model/')[1]
  const turns = usePortalQuery<Turn[]>(
    path + '?version_id=' + version + (scenario?'&scenario_id=' + scenario:''),
    ignored,
    polling,
  )
  const scope = ['chat',url,scenario].join(':')
  function saved(){
    try {return JSON.parse(sessionStorage.getItem(scope)||'null') as {text:string;key:string}|null}
    catch {return null}
  }
  function remember(value:{text:string;key:string}|null){
    try {if(value) sessionStorage.setItem(scope,JSON.stringify(value));else sessionStorage.removeItem(scope)}
    catch { /* the server still guards the request key */ }
  }
  const [trial, setTrial]=useState('')
  const [testing, setTesting]=useState(false)
  const [sending, setSending] = useState(false),
    [question, setQuestion] = useState(()=>saved()?.text||''),
    [failure, setFailure] = useState('')
  const [key, setKey] = useState<string>(() => saved()?.key || crypto.randomUUID())
  const visible = turns.data?.filter((t) => t.current_mode) ?? []
  const pending = visible.some((t) => t.pending)
  const history = useRef<HTMLDivElement>(null)
  const sendingRef = useRef(false)
  const follow=useRef(true)
  const reconciled=visible.some(t=>t.request_key===key)
  const held=visible.some(t=>t.status==='unknown' && t.question.trim()===question.trim())
  const disabled =
    !question.trim() ||
    pending ||
    sending ||
    !turns.data ||
    archived ||
    turns.loading ||
    held || reconciled ||
    !!turns.error
  const [diagnosis,setDiagnosis]=useState<{scope:string;question:string;answer:string}>()
  const local=!!scenario && /безубыт|(?:сколько|необходим|нужно|требуется|минимальн|нужн).{0,45}(?:клиент|тариф|подписчик|цен[ауые])|(?:цен[ауые]|тариф|клиент).{0,30}(?:нуж|необходим)|(?:фот|оклад|зарплат|фонд.{0,8}оплат).{0,50}%|потребност.{0,10}финансирован/iu.test(question)
  const latest = visible.at(-1)?.reply?.answer
  useEffect(() => {
    const log = history.current
    if (log && follow.current) log.scrollTop = log.scrollHeight
  }, [visible.length, pending, sending, latest, diagnosis])
  return (
    <section className="rq-chat" aria-label="Переписка">
      <div className="rq-scroll" role="log" tabIndex={0} ref={history} onScroll={e=>{
        const el=e.currentTarget
        follow.current=el.scrollHeight-el.scrollTop-el.clientHeight<70
      }}>
        {mock && <small>Тестовый режим</small>}
        {scenario?<details><summary>Что изменится, если…</summary>
          <label>Расчёт без изменения модели и обращения к AI{' '}
          <select disabled={testing} defaultValue="" onChange={async e=>{
            const factor=e.target.value
            e.target.value=''
            if(!factor)return
            setTesting(true)
            setTrial('')
            try{
              const r=await api<{label:string;reason?:string;npv:number;delta:number}>(url+'/diagnostic','POST',{scenario,factor})
              const money=(x:number)=>x.toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽'
              setTrial(r.label+' · '+(r.reason||'NPV '+money(r.npv)+' · изменение '+money(r.delta)))
            }catch{setTrial('Не удалось проверить вариант. Проверьте выбранный расчёт.')}
            finally{setTesting(false)}
          }}>
            <option value="">Выберите условие</option>
            <option value="churn">Месячный отток +1 п. п.</option>
            <option value="price">Цена +10%</option><option value="demand">Спрос +10%</option>
            <option value="direct">Прямые затраты +10%</option><option value="salary">Оклады +10%</option>
            <option value="opex">Расходы +10%</option><option value="launch">Продажи на месяц позже</option>
            <option value="discount">Ставка дисконтирования +1 п. п.</option>
          </select></label>
          <p role="status">{testing?'Расчёт…':trial}</p>
        </details>:<small>Выбранные разделы · без полной финансовой модели</small>}
        {!visible.length && !diagnosis && !turns.loading && !turns.error && !sending && (
          <p className="rq-empty">
            Задайте вопрос о выручке, затратах или различиях сценариев.
          </p>
        )}
        {visible.map((t) => (
          <article key={t.id}>
            <div className="rq-user">{t.question}</div>
            {!t.pending && (
              <div className="rq-answer">
                {t.status==='partial' && <small>Частичный ответ · генерация прервана</small>}
                {t.status==='unknown' && <p>Результат не подтверждён. Возможно списание. Этот вопрос не отправляется повторно, можно задать другой.</p>}
                {t.status==='oversize' && <p>Слишком много данных для одного ответа. Уточните вопрос по одной теме.</p>}
                {t.status==='empty' && <p>Лимит генерации исчерпан без текста.</p>}
                {t.status==='failed' && <p>Ответ не получен. Задание завершено без повтора.</p>}
                {t.reply?.answer && <>
                <Content
                  text={
                    t.reply?.answer
                      ?.replace(
                        /\*\*(Вывод|Основания|Допущения|Действие):\*\*\s*/gu,
                        '',
                      )
                      .replace(/\s*\((?:NEED|GAP)\)/g,'') || 'Ответ не получен. Повторный запрос не отправлен.'
                  }
                  dict={metricNames}
                /></>}
              </div>
            )}
          </article>
        ))}
        {diagnosis?.scope===scope && <article>
          <div className="rq-user">{diagnosis.question}</div>
          <div className="rq-answer"><small>Проверка на копии расчёта · без AI</small><p>{diagnosis.answer}</p></div>
        </article>}
        {sending && !pending && <div className="rq-user">{question}</div>}
        {(pending || sending) && (
          <p role="status">
            <LoaderCircle className="rm-spin" size={16} /> Готовлю ответ…
          </p>
        )}
        {held && <p role="status">Для этого вопроса нужна сверка списания.</p>}
        {reconciled && !pending && <button className="button secondary" onClick={()=>{remember(null);setQuestion('');setKey(crypto.randomUUID());setFailure('')}}>Новый вопрос</button>}
        {((failure && !reconciled) || turns.error) && (
          <p role="alert">
            {turns.error?'История временно недоступна.':failure}
            <button type="button" className="button secondary" onClick={turns.refresh}>Сверить историю</button>
          </p>
        )}
      </div>
      {local && <small>Проверка без AI и изменения модели</small>}
      <form
        className="rq-compose"
        onSubmit={async (e) => {
          e.preventDefault()
          if (disabled || sendingRef.current) return
          sendingRef.current = true
          follow.current=true
          remember({text:question,key})
          setSending(true)
          try {
            if(local){
              const {answer}=await api<{answer:string}>(url+'/diagnostic','POST',{scenario,question})
              setDiagnosis({scope,question,answer})
            }else{
            await api(
              path,
              'POST',
              {
                version_id: version,
                scenario_id: scenario||null,
                accepted: true,
                question,
              },
              key,
            )
            setDiagnosis(undefined)
            }
            setQuestion('')
            setKey(crypto.randomUUID())
            remember(null)
            setFailure('')
            turns.refresh()
          } catch (reason) {
            setFailure(reason instanceof ApiError && reason.status===413?'Слишком большой объём данных. Спросите об одном разделе.':reason instanceof ApiError && reason.status===409?'Проверьте текущее задание и статус предыдущего вопроса.':'Связь прервалась. Сверяем историю без повторной отправки.')
            turns.refresh()
          } finally {
            sendingRef.current = false
            setSending(false)
          }
        }}
      >
        <textarea
          required
          rows={2}
          maxLength={800}
          name="question"
          aria-label="Сообщение помощнику"
          placeholder="Напишите сообщение…"
          value={question}
          disabled={archived || sending}
          onChange={(e) => {
            if(failure||reconciled||saved()){setKey(crypto.randomUUID());setFailure('');remember(null)}
            setQuestion(e.target.value)
          }}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault()
              if (!disabled) e.currentTarget.form?.requestSubmit()
            }
          }}
        />
        <button
          aria-label="Отправить"
          className="button primary"
          disabled={disabled}
        >
          <Send size={19} />
        </button>
      </form>
    </section>
  )
}
const metricNames = {
  NEED: 'потребность в финансировании',
  GAP: 'непокрытый дефицит',
  INV_XIRR: 'XIRR инвесторов',
  INV_NPV: 'NPV инвесторов',
  NO_SOLUTION: 'нет решения',
  NOT_APPLICABLE: 'не применимо',
  UNCONFIRMED_METHODOLOGY: 'однозначность не подтверждена',
}
