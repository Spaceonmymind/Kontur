import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'

assert.equal(process.env.KONTUR_BROWSER_PILOT, '1', 'Run only with the isolated MockTransport worker')
const state = process.env.KONTUR_COFFEE_STATE
const credentials = Object.fromEntries((await readFile(state + '/demo.env', 'utf8')).trim()
  .split('\n').map(line => line.split('=')))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const origin = 'http://127.0.0.1:13423'
const page = await browser.newPage({ extraHTTPHeaders: { 'X-Kontur-Test-Fixture': '1' } })
const click = name => page.getByRole('button', { name, exact: true }).click()
const openAssistant = () => page.getByRole('navigation', { name: 'Рабочая область проекта' })
  .getByRole('button', { name: 'AI-помощник', exact: true }).click()
const panel = page.locator('.product-analysis')

async function login() {
  await page.goto(origin)
  await page.getByLabel('Электронная почта').fill('research-demo@example.test')
  await page.getByLabel('Пароль').fill(credentials.DEMO_PASSWORD)
  await click('Войти')
  await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
}

async function start(project) {
  const button = panel.getByRole('button', { name: 'Провести полный AI-анализ' })
  assert.equal(await button.isDisabled(), true)
  await panel.getByRole('checkbox').check()
  const response = page.waitForResponse(item =>
    item.url() === origin + '/api/v1/projects/' + project + '/workflows/project-analysis' && item.request().method() === 'POST')
  await button.click()
  const result = await response
  assert.equal(result.status(), 201, await result.text())
  return result.json()
}

async function readReport(project, run) {
  const response = await page.request.get(origin + '/api/v1/projects/' + project + '/workflows/project-analysis/' + run)
  assert.equal(response.status(), 200, await response.text())
  return response.json()
}

try {
  await login()
  for (const partial of process.env.KONTUR_BROWSER_SKIP_PARTIAL === '1' ? [false] : [false, true]) {
    const title = 'Проверка комплексного анализа ' + crypto.randomUUID().slice(0, 7)
    await click('Новый проект')
    await page.getByLabel('Название нового проекта').fill(title)
    await page.getByLabel('Описание бизнеса').fill(
      'Синтетическая B2B SaaS-платформа с подпиской. ' + (partial ? 'KONTUR_PARTIAL_TEST' : 'Стоимость ещё уточняется.'))
    await click('Создать проект')
    await page.getByRole('heading', { name: title, exact: true }).waitFor()
    const project = new URL(page.url()).searchParams.get('project')
    await openAssistant()
    const run = await start(project)
    await panel.getByText('Выполнение анализа завершено', { exact: false }).waitFor({ timeout: 90000 })
    const report = await readReport(project, run.id)
    assert.equal(report.test_fixture, true)
    assert.equal(report.state, partial ? 'PARTIAL' : 'SUCCEEDED')
    assert.equal(report.sections.business.status, 'PRELIMINARY')
    assert.equal(report.sections.commercial.status, partial ? 'UNAVAILABLE' : 'PRELIMINARY')
    assert.equal(report.sections.market.reason, 'NO_MARKET_EVIDENCE')
    assert.equal(report.review.conclusions.length, partial ? 0 : 4)
    if (!partial) assert.ok(report.review.status)
    assert.equal((await start(project)).id, run.id)
    await page.reload()
    await openAssistant()
    await panel.getByText('Проверочный отчёт с тестовыми ответами.', { exact: true }).waitFor()
    await click('Проекты')
  }
  console.log('PASS Firefox: consent, independent review, saved reports, deduplication' +
    (process.env.KONTUR_BROWSER_SKIP_PARTIAL === '1' ? '' : ' and partial HTTP 503'))
} finally {
  await browser.close()
}
