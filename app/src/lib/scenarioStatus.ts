type Scenario = {
  state:string
  metrics?:Record<string,{value:number|null;error?:string|null}> | null
  assessment?:{warnings:string[];switches:number;price:number|null;volume:number|null;marketing:number|null;early:number|null;revenue:number|null}
}

export function computed(s:Scenario) {
  return ['PARTIAL','SUCCEEDED'].includes(s.state) && !!s.metrics &&
    Object.values(s.metrics).some(m=>Number.isFinite(m.value))
}
export function completion(s:Scenario) {
  if (computed(s)) return s.state==='PARTIAL'?'Часть показателей':'Рассчитано'
  return ({RUNNING:'Идёт расчёт',WAITING:'В очереди',CANCELLED:'Отменён',FAILED:'Ошибка'} as Record<string,string>)[s.state]??'Нет результата'
}
export function progress(rows:Scenario[]){
  const full=rows.filter(s=>computed(s)&&s.state==='SUCCEEDED').length
  const partial=rows.filter(s=>computed(s)&&s.state==='PARTIAL').length
  return 'Результаты сценариев · '+(full+partial)+' из 3. Полностью — '+full+', частично — '+partial+'.'
}
export function confidence(rows:Scenario[]) {
  if(rows.length!==3||rows.some((s,i)=>!computed(s)||s.assessment?.warnings.length||
    s.metrics?.NPV?.value==null||(i>0&&(rows[i-1].metrics?.NPV?.value??-Infinity)>s.metrics.NPV.value)))
    return 'Требует пересмотра'
  return 'Предварительная оценка'
}
export function unavailable(s:Scenario,key:string) {
  if(!computed(s)) return '—'
  if(key==='XIRR' && (s.assessment?.switches??0)>1)return 'Неоднозначен'
  if(s.metrics?.[key]?.error==='NO_SOLUTION')return key==='PP'?'Не окупается за период':'Нет решения'
  return 'Нет данных'
}
