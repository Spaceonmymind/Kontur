// Membership and order come exclusively from the workflow frontiers.
const captions: Record<string, string> = {
  sources: 'Формирование концепции проекта',
  'A-03': 'Формирование концепции проекта',
  'A-06': 'Планирование реализации',
  'A-05': 'Исследование рынка',
  'A-08': 'Команда и найм',
  'A-07': 'Операционная экономика',
  'A-09': 'Операционная экономика',
  'A-10': 'Коммерческая модель',
  'A-11': 'Налоги и финансирование',
  'A-12': 'Налоги и финансирование',
  scenarios: 'Финансовое моделирование',
  'A-17': 'Обобщение результатов проверки',
}
export function analysisSection(names: readonly string[]) {
  return [
    ...new Set(
      names.map(
        (k) =>
          captions[k] ??
          (/^A-1[3-6]$/.test(k)
            ? 'Экспертная проверка'
            : /^A-(1[89]|2[0-2])$/.test(k)
              ? 'Инвестиционная аналитика'
              : 'Дополнительный анализ'),
      ),
    ),
  ].join(' · ')
}

// The full explanation, provenance and citations remain available in the dialog.
export function preview(text: string) {
  return text
    .replace(
      /^(?:(?:гипотеза AI|взято из контекста|согласно системному промпту)\s*[:.·,—-]\s*)+/iu,
      '',
    )
    .trim()
}
