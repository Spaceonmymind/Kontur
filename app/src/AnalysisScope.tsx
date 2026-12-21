import { useEffect, useState } from 'react'
import { api } from './lib/portalApi'
import { SavedSeriesChart } from './components/IftpCharts'
import './AnalysisScope.css'

const modes = {
  investment: 'Инвестиционный анализ',
  express: 'Экспресс-анализ продукта',
  planning: 'Финансовое планирование',
  selective: 'Выборочный анализ',
}
const descriptions = {
  investment: 'Три финансовых сценария, независимая проверка и инвестиционные выводы.',
  express: 'Аудитория, рынок, план запуска и прогноз продаж. Без расчёта прибыльности.',
  planning: 'Три финансовых сценария без экспертных заключений.',
  selective: 'Выберите разделы. Обязательные зависимости добавятся автоматически.',
}
export type Intent = {mode: keyof typeof modes; blocks: string[]}
export type Plan = {
  mode: Intent['mode']; selected:string[]; included:Record<string,string[]>; roles:string[]; nodes:string[]
  labels: Record<string,string>; new?:string[]; new_nodes?:string[]; reuse?:string[]; stale?:string[]; signature?: string
}

export function ScopeSummary({plan}:{plan:Plan}) {
  return <div className="scope-summary">
    <strong>{modes[plan.mode]} · AI-этапов {plan.roles.length}</strong>
    <p>{descriptions[plan.mode]}</p>
    {plan.mode==='selective' && <p>{Object.keys(plan.included).map(k=>plan.labels[k]).join(' · ')}</p>}
    {plan.included.model && !plan.included.review && <small>Экспертная проверка не выбрана.</small>}
  </div>
}

type Preview = {key:string; plan?:Plan; failed?:boolean}
export function ScopePicker({value,change,base,onPreview}:{
  value:Intent;change:(i:Intent)=>void;base?:Plan;onPreview?:(ok:boolean)=>void
}){
  const [preview,set]=useState<Preview>()
  const key=JSON.stringify(value)
  const [labels,setLabels]=useState<Record<string,string>>(base?.labels??{})
  const empty=value.mode==='selective' && !value.blocks.length
  const p=preview?.key===key?preview.plan:undefined
  useEffect(()=>{
    const controller=new AbortController()
    api<Plan>('/projects/analysis-preview','POST',empty?{mode:'investment'}:value,undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted){
        if(!empty)set({key,plan:result})
        setLabels(result.labels)
        onPreview?.(!empty)
      }
    }).catch(()=>{if(!controller.signal.aborted)set({key,failed:true})})
    return ()=>controller.abort()
  },[key,value,empty,onPreview])
  const update=(v:Intent)=>{onPreview?.(false);change(v)}
  return <fieldset className="scope-picker">
    <legend>Что необходимо проанализировать?</legend>
    {!base && <label>Режим анализа
      <select value={value.mode} onChange={e=>update({mode:e.target.value as Intent['mode'],blocks:[]})}>
        {Object.entries(modes).map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </select>
    </label>}
    <p>{descriptions[value.mode]}</p>
    {value.mode==='selective' && <div className="scope-grid">
      {Object.entries(labels).map(([id,label])=>{
        const prior=!!base?.included[id]
        const automatic=!value.blocks.includes(id) && !!p?.included[id]
        return <label key={id} className="scope-check">
          <input type="checkbox" checked={prior||automatic||value.blocks.includes(id)}
            disabled={prior||automatic} onChange={e=>update({...value,blocks:e.target.checked?
              [...value.blocks,id]:value.blocks.filter(x=>x!==id)})}/>
          <span>{label}{prior?<small>Уже включено</small>:automatic?
            <small>Для раздела «{p.included[id].map(k=>labels[k]).join('», «')}»</small>:null}</span>
        </label>
      })}
    </div>}
    <div role="status">{empty?'Выберите хотя бы один раздел':p?
      <>AI-этапов <strong>{p.roles.length}</strong> · программных этапов {p.nodes.length-p.roles.length}
        {value.mode!=='selective' && <small>{Object.keys(p.included).filter(k=>!p.selected.includes(k)).map(k=>labels[k]).join(' · ')}</small>}</>:
      preview?.key===key && preview.failed?'Не удалось получить план. Выберите режим повторно.':'Определяем зависимости…'}</div>
  </fieldset>
}

export function Expansion({plan,parent,url,submit,busy,roles,paid}:{
  plan:Plan;parent:string;url:string;submit:(v:object)=>void;busy:boolean;roles:Record<string,string>;paid:boolean
}){
  const [opened,open]=useState(false)
  const [intent,change]=useState<Intent>({mode:'selective',blocks:plan.selected})
  const [preview,set]=useState<Plan>()
  const [error,fail]=useState(false)
  const [loading,load]=useState(false)
  const [accepted,approve]=useState(false)
  if(!opened)return <div><button className="button secondary" onClick={()=>open(true)}>Расширить анализ</button></div>
  return <section className="panel scope-expand">
    <fieldset disabled={loading||busy} style={{border:0,padding:0,margin:0,minWidth:0}}><ScopePicker base={plan} value={intent} change={v=>{change(v);set(undefined);approve(false);fail(false)}}/></fieldset>
    {preview?.new && <>
      <strong>Дополнительных AI-этапов {preview.new.length}</strong>
      <p>{preview.new.map(k=>roles[k]).join(' · ')}</p>
      <small>Повторно используем этапов {preview.reuse?.length}. Новых программных этапов {preview.new_nodes?.filter(k=>!preview.roles.includes(k)).length}.</small>
      {!!preview.stale?.length && <p>Потребуют обновления из-за изменения входов или проверки · {preview.stale.map(k=>roles[k]).join(', ')}</p>}
      <label className="scope-check"><input type="checkbox" checked={accepted} onChange={e=>approve(e.target.checked)}/>
        {paid?'Разрешаю оплату этих этапов по фактическому расходу токенов.':'Подтверждаю запуск дополнительных этапов.'}</label>
    </>}
    {error && <p role="alert">Расширение недоступно. Проверьте актуальность версии, входов и состояние предыдущего анализа.</p>}
    <div className="portal-actions">
      {preview ? <button className="button primary" disabled={busy||!accepted} onClick={()=>{
        approve(false);submit({intent,parent,signature:preview.signature,approve_provider:true})
      }}>Запустить дополнительные этапы</button> :
        <button className="button primary" disabled={busy||loading||!intent.blocks.some(k=>!plan.included[k])} onClick={async()=>{
          load(true);fail(false)
          try {set(await api<Plan>(url+'/extend','POST',{intent,parent}))} catch {fail(true)} finally {load(false)}
        }}>Проверить состав</button>}
      <button className="button secondary" disabled={busy||loading} onClick={()=>{open(false);approve(false);set(undefined)}}>Отмена</button>
    </div>
  </section>
}

export type Section = {title:string;columns:string[];rows:(number|string)[][];chart:number|null}
export function SectionResults({sections}:{sections:Section[]}){
  return <>
    <p>Предварительные данные. Полная финансовая модель и инвестиционные показатели не рассчитаны.</p>
    {sections.map(s=><section className="panel scope-result" key={s.title}>
      <h2>{s.title}</h2>
      {s.chart!==null && <><small>{s.columns[s.chart]} · 60 месяцев</small>
        <div className="scope-chart"><SavedSeriesChart data={s.rows.map(r=>({period:r[0],value:r[s.chart!]}))}
          columns={[[ "value",s.columns[s.chart] ]]}/></div></>}
      {!s.rows.length?<p>Нет заявленных позиций.</p>:<div className="scope-table" tabIndex={0}><table>
        <thead><tr>{s.columns.map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{s.rows.map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j}>
          {typeof v==='number'?v.toLocaleString('ru-RU',{maximumFractionDigits:3}):v}
        </td>)}</tr>)}</tbody>
      </table></div>}
      {s.title==='Команда и выплаты' && s.columns.length===3 && <small>Выплаты на руки. Начисленный ФОТ и взносы не рассчитаны без налоговых параметров.</small>}
      {s.title.includes('прогноз') && <small>Суммы в базе цен договоров. Налоговая обработка не выполнена.</small>}
    </section>)}
  </>
}
