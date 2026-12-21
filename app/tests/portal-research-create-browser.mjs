import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { pathToFileURL } from 'node:url'

const root = new URL(process.env.KONTUR_F14_URL)
if (root.hostname !== '127.0.0.1') throw new Error('Use an isolated loopback browser environment.')
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
try {
  const page = await browser.newPage()
  await page.goto(root.href)
  await page.getByRole('button', { name: 'Регистрация', exact: true }).click()
  await page.getByLabel('Электронная почта').fill(`${randomUUID()}@example.test`)
  await page.getByLabel('Пароль').fill(randomUUID() + randomUUID())
  await page.getByRole('button', { name: 'Зарегистрироваться' }).click()
  await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  await page.getByLabel('Название нового проекта').fill('Локальное исследование F-14')
  await page.getByRole('button', { name: 'Создать проект' }).click()
  await page.getByRole('heading', { name: 'Проект: Локальное исследование F-14' }).waitFor()
  const pid = new URL(page.url()).searchParams.get('project')
  const path = `/api/v1/projects/${pid}/web-research`
  await page.getByRole('button', { name: 'Исследования', exact: true }).click()
  await page.getByLabel('Исследовательский запрос').fill('контрольный стенд')
  const submitted = page.waitForResponse(response =>
    new URL(response.url()).pathname === path && response.request().method() === 'POST'
  )
  await page.getByRole('button', { name: 'Создать задание' }).click()
  const response = await submitted
  assert.equal(response.status(), 202)
  const { id } = await response.json()
  const row = new RegExp(`^${id.slice(0, 8)}.*Завершено$`)
  await page.getByRole('button', { name: row }).waitFor({ timeout: 45_000 })
  const evidencePanel = page.locator('details').filter({ has: page.getByText('Цитаты и локаторы', { exact: true }) })
  await evidencePanel.locator('summary').click()
  await evidencePanel.getByText('Не подтверждено', { exact: true }).first().waitFor()
  await evidencePanel.getByText(/контрольная цитата локального источника/).first().waitFor()
  await evidencePanel.getByText('Локатор', { exact: true }).first().waitFor()
  await page.getByText('Источники', { exact: true }).click()
  await page.getByText('http://fixture.example/evidence', { exact: true }).first().waitFor()
  const origin = root.origin
  const evidence = await (await page.request.get(`${origin}${path}/${id}/context`)).json()
  const sources = await (await page.request.get(`${origin}${path}/${id}/sources`)).json()
  const job = await (await page.request.get(`${origin}${path}/${id}`)).json()
  assert.equal(job.state, 'COMPLETE')
  assert.equal(job.attempt, 1)
  assert.ok(evidence.items.some(item => item.status === 'UNVERIFIED' && item.locator))
  assert.equal(sources.length, 1)
  assert.equal(sources[0].url, 'http://fixture.example/evidence')
  assert.equal(sources[0].data.cache_source, undefined)
  await page.reload()
  await page.getByRole('button', { name: 'Исследования', exact: true }).click()
  await page.getByRole('button', { name: row }).click()
  await page.getByText('Цитаты и локаторы', { exact: true }).waitFor()
  const history = await (await page.request.get(`${origin}${path}`)).json()
  assert.deepEqual(history.map(item => item.id), [id])
  console.log(JSON.stringify({ result: 'PASS', project: pid, research: id, evidence: evidence.items.map(item => item.id) }))
} finally {
  await browser.close()
}
