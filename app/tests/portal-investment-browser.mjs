import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'

const root = new URL(process.env.KONTUR_F14_URL)
if (root.hostname !== '127.0.0.1') throw new Error('Use the isolated loopback browser environment.')
const fixture = JSON.parse(await readFile(process.env.KONTUR_F14_INVESTMENT_FIXTURE, 'utf8'))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
try {
  const page = await browser.newPage()
  root.searchParams.set('project', fixture.project)
  await page.goto(root.href)
  await page.getByLabel('Электронная почта').fill(fixture.email)
  await page.getByLabel('Пароль').fill(fixture.password)
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  await page.getByRole('button', { name: 'Финансовая модель', exact: true }).click()
  await page.getByText('Структура модели и реестр параметров').waitFor()
  const financial = await page.request.get(`${root.origin}/api/v1/projects/${fixture.project}/calculations`)
  assert.equal(financial.status(), 200)
  const { items } = await financial.json()
  assert.ok(items.length)
  await page.getByRole('button', { name: 'Инвестиционная аналитика', exact: true }).click()
  await page.getByRole('button', { name: `Анализ ${fixture.run.slice(0, 8)}` }).click()
  await page.getByRole('paragraph').filter({ hasText: /^Частичный результат$/ }).waitFor()
  const table = page.getByRole('table', { name: 'Финансовые показатели' })
  for (const id of ['M-NPV', 'M-XIRR', 'M-ROI', 'M-PI', 'M-PP', 'M-FCF']) {
    await table.getByRole('row', { name: new RegExp(id) }).waitFor()
  }
  await page.getByText('Сценарные сравнения', { exact: true }).click()
  await page.getByText('Чувствительность', { exact: true }).click()
  await page.getByText('Риски', { exact: true }).click()
  await page.getByText('Исследовательские рекомендации', { exact: true }).click()
  const response = await page.request.get(`${root.origin}/api/v1/projects/${fixture.project}/workflows/${fixture.run}/investment`)
  const [analysis] = await response.json()
  assert.equal(response.status(), 200)
  assert.equal(analysis.production_approved, false)
  assert.equal(analysis.overall_status, 'PARTIAL')
  assert.equal(analysis.sensitivity.length, 2)
  assert.ok(analysis.risks.length >= 8)
  await page.getByRole('button', { name: 'Исследования', exact: true }).click()
  await page.getByLabel('Исследовательский запрос').fill('Локальная проверка отключённого контура')
  await page.getByRole('button', { name: 'Создать задание' }).click()
  await page.getByText('Сервис временно недоступен. Повторите позже.', { exact: true }).waitFor()
  // Session expiry rendering with a controlled HTTP response after the real API assertions.
  await page.route(`**/projects/${fixture.project}/history`, route => route.fulfill({ status: 401 }))
  await page.getByRole('button', { name: 'История проекта', exact: true }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  console.log('F-14 real investment browser PASS: research calculation history and saved F-13 metrics, scenarios, sensitivity, risks and recommendations.')
} finally {
  await browser.close()
}
