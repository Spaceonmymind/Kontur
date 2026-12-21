import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'

const root = new URL(process.env.KONTUR_F14_URL)
if (root.hostname !== '127.0.0.1') throw new Error('Use the isolated loopback browser environment.')
const fixture = JSON.parse(await readFile(process.env.KONTUR_F14_RESEARCH_FIXTURE, 'utf8'))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
try {
  const page = await browser.newPage()
  root.searchParams.set('project', fixture.project)
  await page.goto(root.href)
  await page.getByLabel('Электронная почта').fill(fixture.email)
  await page.getByLabel('Пароль').fill(fixture.password)
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  const research = page.getByRole('button', { name: 'Исследования', exact: true })
  await research.focus()
  await page.keyboard.press('Enter')
  await page.getByRole('button', { name: new RegExp(fixture.job.slice(0, 8)) }).click()
  await page.getByText('Источники', { exact: true }).click()
  const details = page.locator('details').filter({ has: page.getByText('Цитаты и локаторы', { exact: true }) })
  await details.locator('summary').click()
  await details.getByText('Не подтверждено', { exact: true }).first().waitFor()
  await details.getByText('Локатор', { exact: true }).first().waitFor()
  const response = await page.request.get(`${root.origin}/api/v1/projects/${fixture.project}/web-research/${fixture.job}/context`)
  assert.equal(response.status(), 200)
  const { items } = await response.json()
  assert.ok(items.some(item => item.status === 'UNVERIFIED' && item.quote && item.locator))
  console.log('F-14 real research browser PASS: persisted local F-09 evidence, source, citation, locator and keyboard navigation.')
} finally {
  await browser.close()
}
