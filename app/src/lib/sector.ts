// Read old prefixed descriptions without migrating their category.
const legacy = ['Продажи и CRM','Управление персоналом','Документооборот','Онлайн-образование','Электронная коммерция']
export function sectorOf(text:string) {
  return legacy.find(s=>text.split('\n')[0]==='Сфера рынка: '+s)??''
}
export function bodyOf(text:string) {
  return sectorOf(text)?text.split('\n').slice(1).join('\n'):text
}
export function describe(s:string,body:string) {
  return (legacy.includes(s)?'Сфера рынка: '+s+'\n':'')+body
}
