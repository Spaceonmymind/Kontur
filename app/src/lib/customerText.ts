// Display boundary for historical reports, agent narratives and audit summaries.
// Preserve user input, verbatim quotations, links and the underlying records.
export function customerText(text:string) {
  return text.replaceAll('**','')
    .replace(/prototype\s*\/\s*IFTP baseline|прототипная модель|черновая методология/gi,'предварительная модель')
    .replace(/исследовательск(?:ий|ом) контур[е]?/gi,'проект')
    .replace(/прототипа/gi,'продукта')
    .replace(/прототип(?:е|ом|у)?/gi,'модель')
    .replace(/(?:ИФТП|IFTP)/gi,'модели')
    .replace(/Financial Engine/gi,'финансовая модель')
    .replace(/MockTransport|SyntheticProvider/gi,'тестовый режим')
    .replace(/Polza\.ai(?: Gateway)?|Orchestrator|Gateway/gi,'сервис AI')
    .replace(/\bF-\d\d(?:\.\d+)*\b/g,'проверка')
    .replace(/\bA-\d\d\b/g,'эксперт')
    .replace(/(?:(?:План проекта|ФОТ|Расходы и Выручка|Капитальные затраты|Финансирование и Налоги|ОФР \+ ОДДС)!)?\b(?:P-\d+-)?[A-Z]{1,3}\d{1,5}\b(?![-\w])/g, token=>/^(?:L1|L2|S3|Q[1-4])$/.test(token)?token:'параметр')
    .replace(/\b(?:[a-f0-9]{64}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})\b/gi,'запись')
    .replace(/\b(?:UNKNOWN|BLOCKED|PARTIAL|SUCCEEDED|UNVERIFIED|INSUFFICIENT_DATA|TECHNICAL_ERROR)\b/g,
      code=>({SUCCEEDED:'Готово',PARTIAL:'Частично готово',BLOCKED:'Недоступно',TECHNICAL_ERROR:'Ошибка'} as Record<string,string>)[code]??'Требует проверки')
    .replace(/\bresearch\b/gi,'исследовании')
    .replace(/\bfirst_year\b/gi,'первого года')
    .replace(/JSON(?: Schema)?|SHA-256|SF-1\.0/gi,'проверка данных')
    .replace(/\b[a-z]+(?:_[a-z]+)+\b/gi,'показатель')
}
