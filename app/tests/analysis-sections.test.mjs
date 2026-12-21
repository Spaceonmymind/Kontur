import { test } from 'node:test'
import assert from 'node:assert/strict'
import { analysisSection, preview } from '../src/lib/analysisSections.ts'

test('Headings follow layer membership and order, including mixed historical layers', () => {
  const layer = Object.freeze(['A-10','A-05','A-10'])
  assert.equal(analysisSection(layer),'Коммерческая модель · Исследование рынка')
  assert.equal(analysisSection(['A-16','A-13']),'Экспертная проверка')
  assert.equal(analysisSection(['scenarios']),'Финансовое моделирование')
  assert.equal(analysisSection(['A-99']),'Дополнительный анализ')
})
test('Keep financial restrictions and substantive assessments', () => {
  assert.equal(preview('Гипотеза AI · Взято из контекста: NPV отрицательный'),'NPV отрицательный')
  assert.equal(preview('Спрос не подтверждён'),'Спрос не подтверждён')
})
