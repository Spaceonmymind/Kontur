export const markets=[
 ['ai_agents','ИИ и ИИ-агенты','Задачи, оплата и стоимость обработки'],
 ['data_api','Данные и API','Подписка или оплата полезных запросов'],
 ['blockchain','Блокчейн','Транзакции, узлы и аудит'],
 ['edtech','EdTech','Курсы, возвраты и продления'],
 ['govtech_finance','GovTech для государственных финансов','Закупки, этапы и сопровождение'],
]
export type Choice={staff?:{role:string;count:number;salary:number;start:number}[];finance?:Record<string,number>;key:string;tariff:string;annual:number|null;overrides:Record<string,number>}
export const blank=(key=''):Choice=>({key,tariff:'unknown',annual:null,overrides:{}})
export type Year={units:number[];rubles:number[];drivers:Record<string,number>;inputs:Record<string,number>}
export type Market={method?:number;name:string;sheet:string;unit:string;choice:Choice;query:string;question:string;risk:string;cases:{name:string;years:Year[]}[];fields:Record<string,{label:string;unit:string;row:number;source:string}>;mapping:{driver?:string;applied:boolean;annual:number|null;conflict?:boolean;version_id?:string}}
export const fmt=(n:number)=>n.toLocaleString('ru-RU',{maximumFractionDigits:4})
export const title='Рынок и коммерческие предположения'
export function marketLines(m:Market,v:string){
 const years=m.cases[1].years
 return [m.name+' · лист «'+m.sheet+'». Пример из книги, рыночного подтверждения нет.',
 'Базовый прогноз. Доли применяются последовательно, реализация плана — после ограничения продажами и внедрением.',
 'Достижимый рынок за годы 1–5, '+m.unit+' · '+years.map(y=>fmt(y.units[3])).join(' / '),
 'Оценка годовых расходов этого сегмента, ₽ · '+years.map(y=>fmt(y.rubles[3])).join(' / ')+'. Это не выручка.',
 m.question,m.risk,
 ...(m.mapping.annual?[m.method===2?'В прогнозе действует постоянный бюджет пользователя без индексации.':'В отраслевом прогнозе показана индексация из файла. В ИФТП допускается только отдельный постоянный бюджет пользователя без индексации.']:[]),
 ...(m.choice.key==='ai_agents'?['Внедрения рассчитаны только на прирост базы без замены выбывших клиентов.']:[]),
 ...(m.choice.key==='edtech'?['Продления входят в общий охват. Возвраты применяются к новым курсам.']:[]),
 ...(m.choice.key==='data_api'&&m.choice.tariff==='unknown'?['Запросы и подписка — альтернативы, доходы не складываются.']:[]),
 ...(m.choice.key==='govtech_finance'?['Оценены инициативы до финансирования. Фактические контракты, признанная выручка и поступления неизвестны.']:[]),
 ...(m.choice.overrides.PAM_UNITS_INPUT!=null?['Спрос уточнён пользователем.']:[]),
 m.mapping.applied&&m.mapping.version_id===v?'Включён только годовой расход пользователя на '+(m.choice.key==='edtech'?'контент':'аудит')+' · '+fmt(m.mapping.annual!)+' ₽ без индексации. Остальные драйверы вне NPV учебной книги. Расход может повысить цену товара и NPV без проверки спроса. Сверьте цену со сделками.':
 (m.mapping.conflict?'Годовая статья занята. ':m.mapping.annual?'Годовой расход ожидает расчёта. ':'')+'NPV учебной книги не включает отраслевые оценки. Отдельный прогноз доступен в результатах.']
}
