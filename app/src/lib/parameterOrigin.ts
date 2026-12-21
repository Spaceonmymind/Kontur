export type Origin = { source:string; locked?:boolean; rationale?:string; test_fixture?:boolean; sources?:{kind?:string;source?:string;quote?:string;retrieved_at?:string}[] }
export const originFilters = {all:'Все параметры', mine:'Заполнено мной', ai:'Предложено AI', template:'Исходные допущения', review:'Требует проверки'}
export type Filter = keyof typeof originFilters
export function originOf(origin:Origin|undefined, fixture:boolean, same:boolean) {
  const source=origin?.source ?? (same?'excel':'unknown')
  if(source==='excel' && same) return {group:'template',label:'Исходное допущение'}
  if(fixture||origin?.test_fixture) return {group:'test',label:'Тестовые данные · не для рабочего расчёта'}
  if(source==='planning')return {group:'review',label:'Гипотеза прототипа · требует проверки'}
  if(source==='industry')return {group:'mine',label:'Годовой расход пользователя'}
  if(source==='manual')return {group:'mine',label:'Вы указали'}
  if(source==='confirmed_ai')return {group:'mine',label:'Вы подтвердили предложение AI'}
  if(source==='ai_estimate')return {group:'ai',label:origin?.sources?.some(s=>s.kind==='research')?'Рыночный ориентир · требует подтверждения':'Предложено AI · требует подтверждения'}
  if(source==='scenario')return {group:'scenario',label:'Из базового сценария · требует проверки'}
  return {group:'unknown',label:'Источник не подтверждён'}
}
