import {useState} from 'react'
import {usePortalQuery} from './lib/usePortalQuery'

import {markets,blank,marketLines,fmt,type Year,type Choice,type Market} from './lib/industry'
export function Selector({value:m,change}:{value:Choice;change:(m:Choice)=>void}){
 const expense=m.key==='edtech'?'контент':m.key==='blockchain'?'аудит безопасности':''
 return <>
 <label>Сфера рынка (необязательно)<select name="market" value={m.key} onChange={e=>change(blank(e.target.value))}>
 <option value="">Определить по описанию</option>{markets.map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></label>
 {m.key==='data_api'&&<label>Тариф<select name="tariff" value={m.tariff} onChange={e=>change({...m,tariff:e.target.value})}><option value="unknown">Сравнить альтернативы</option><option value="usage">За полезный запрос</option><option value="subscription">Подписка</option></select></label>}
 {m.key&&<details><summary>Уточнить допущения рынка</summary>
 <p>Отдельный отраслевой прогноз. Эти настройки не определяют способ оплаты продукта в основной модели.</p>
 <h3>Финансовый профиль · предварительные допущения</h3>
 <p>Пустые поля используют примеры из подсказок. Суммы в рублях без НДС. Проценты задаются от 0 до 100. Изменения затрагивают только отраслевой расчёт.</p>
 {Object.entries({payroll:['ФОТ в месяц',300000],charges:['Начисления, %',30],marketing:['Маркетинг в месяц',50000],admin:['Управление в месяц',30000],infra:['Дополнительная инфраструктура в месяц',20000],implementation:['Себестоимость внедрения на клиента',75000],capex:['Стартовый CAPEX',1500000],equity:['Взнос собственника',0],tax:['Условный налог на прибыль, %',20],discount:['Годовая ставка дисконта, %',20],lag:['Задержка оплаты, мес.',m.key==='govtech_finance'?3:1]}).map(([k,[label,example]])=>k==='implementation'&&m.key!=='ai_agents'?null:<label key={k}>{label}<input type="number" min="0" max={k==='lag'?12:['charges','tax','discount'].includes(k)?100:1e12} step={k==='lag'?1:'any'} placeholder={String(example)} value={m.finance?.[k]??''} onChange={e=>{
 const finance={...m.finance};if(e.target.value)finance[k]=Number(e.target.value);else delete finance[k];change({...m,finance})
 }}/></label>)}
 <h3>Отраслевые параметры</h3>
 <label>Потенциальный спрос в первом году, единиц<input name="demand" type="number" min="0" max="1000000000000" value={m.overrides.PAM_UNITS_INPUT??''} onChange={e=>{
 const overrides={...m.overrides};if(e.target.value)overrides.PAM_UNITS_INPUT=Number(e.target.value);else delete overrides.PAM_UNITS_INPUT;change({...m,overrides})
 }}/></label>
 {m.key==='ai_agents'&&Object.entries({
 AI_AGENTS_PER_CLIENT:'Агентов на клиента',AI_TASKS_AGENT_MONTH:'Задач на агента в месяц',
 AI_PAID_TASK_SHARE:'Доля платных задач от 0 до 1',AI_PRICE_PAID_TASK:'Цена платной задачи, ₽',
 AI_VAR_COST_ALL_TASK:'Обработка одной задачи, ₽',AI_IMPLEMENTATION_FEE:'Внедрение, ₽ на нового клиента'
 }).map(([k,label])=><label key={k}>{label}<input type="number" step="any" min="0" max={k==='AI_PAID_TASK_SHARE'?1:1e12}
 placeholder="Значение из иллюстрации" value={m.overrides[k]??''} onChange={e=>{
 const overrides={...m.overrides};if(e.target.value)overrides[k]=Number(e.target.value);else delete overrides[k];change({...m,overrides})
 }}/></label>)}
 {expense&&<label>Указать постоянный бюджет для трёх сценариев · расход на {expense}, ₽/год<input name="annual" type="number" min="1" max="100000000" value={m.annual??''} onChange={e=>change({...m,annual:e.target.value?Number(e.target.value):null})}/>
 <small>Заполняйте только для отдельной статьи без дублирования. Указанная сумма заменяет отраслевой пример для финансового расчёта, распределяется поровну на 12 месяцев.</small></label>}
 </details>}
 </>
}
export function MarketPanel({base,version,onError}:{base:string;version:string;onError:(e:unknown)=>void}){
 const result=usePortalQuery<Market>(version?base+'/versions/'+version+'/market':null,onError)
 const [index,pick]=useState(1)
 const m=result.data
 if(!m?.name||!m.cases?.[index])return null
 const years=m.cases[index].years
 const row=(name:string,fn:(y:Year)=>number)=><tr key={name}><th scope="row">{name}</th>{years.map((y,i)=><td key={i}>{fmt(fn(y))}</td>)}</tr>
 return <section className="panel brief"><h2>Экономика рынка</h2>
 {marketLines(m,version).map(l=><p key={l}>{l}</p>)}
 <details><summary>Прогноз и драйверы на пять лет</summary>
 <label>Сценарий рынка<select value={index} onChange={e=>pick(+e.target.value)}>{m.cases.map((c,i)=><option key={i} value={i}>{c.name}</option>)}</select></label>
 <p>База использует прогноз книги с уточнениями. Стресс и ускорение берут худшие и лучшие значения соседних лет, включая текущий год. Расходы и возвраты проверяются в обратном направлении.</p>
 <div className="portal-table-scroll"><table className="portal-table"><thead><tr><th>Показатель</th>{years.map((_,i)=><th key={i}>Год {i+1}</th>)}</tr></thead><tbody>
 {['PAM · потенциальный','TAM · целевой','SAM · доступный','SOM · достижимый'].flatMap((n,i)=>[row(n+', '+m.unit,y=>y.units[i]),row(n+', ₽',y=>y.rubles[i])])}
 {Object.entries(m.fields).sort((a,b)=>a[1].row-b[1].row).map(([k,f])=>row(f.label+', '+f.unit+((k in m.choice.overrides || (m.method===2 && m.mapping.annual && k===m.mapping.driver))?' · пользователь':' · пример'),y=>y.inputs[k]*(f.unit.startsWith('%')?100:1)))}
 </tbody></table></div><p>План исследования · {m.query}</p></details></section>
}
