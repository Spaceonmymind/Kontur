import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
assert.equal(process.env.KONTUR_BROWSER_PILOT, '1', 'Only on the isolated ContractFlow test fixture')
const config = Object.fromEntries(
  (await readFile(process.env.HOME + '/.local/state/kontur-coffee-lab/demo.env', 'utf8'))
    .trim()
    .split('\n')
    .map((l) => l.split('=')),
)
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const page = await browser.newPage({ extraHTTPHeaders: { 'X-Kontur-Test-Fixture': '1' } })
const origin = 'http://127.0.0.1:13423',
  project = process.env.KONTUR_CONTRACTFLOW_ID
assert.match(project, /^[a-f0-9-]{36}$/)
const base = origin + '/api/v1/projects/' + project
const click = (name) => page.getByRole('button', { name, exact: true }).click()
async function login() {
  await page.goto(origin + '/?project=' + project)
  await page.getByLabel('Электронная почта').fill('research-demo@example.test')
  await page.getByLabel('Пароль', { exact: true }).fill(config.DEMO_PASSWORD)
  await click('Войти')
  await page.getByRole('heading', { name: 'AI-платформа управления договорами', exact: true }).waitFor()
}

page.setDefaultTimeout(14000)
page.on('pageerror', (e) => console.log(e.message))
page.on('console', (e) => {
  if (e.type() === 'error') console.log(e.text().slice(0, 100))
})
page.on('dialog', (d) => d.accept())
const launch = async () => {
  await login()
  await click('Подготовить финансовую модель с AI')
  await page.locator('.brief').waitFor()
}
try {
  await launch()
  await page.locator('.brief .report-numbers').waitFor()
  for (const width of [1440, 1024, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.locator('.brief').evaluate((e) => e.scrollIntoView())
    await page.waitForTimeout(500)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width)
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const kind of ['DOCX', 'PDF']) {
    const down = page.waitForEvent('download', { timeout: 8000 }).catch(() => null)
    await click('Скачать ' + kind)
    const f = await down
    assert.ok(f && !(await f.failure()))
    console.log(kind, !!f)
  }
  const selected = await page.getByLabel('Сценарий диалога').inputValue()
  const version = (await (await page.request.get(base + '/versions')).json())[0].id
  const draft = async () =>
    (
      await page.request.get(
        base + '/calculations/experiment-draft?version_id=' + version + '&scenario_id=' + selected,
      )
    ).json()
  assert.equal((await draft()).data['P-4-E36'], 800)

  const ask = async (msg) => {
    await page.getByLabel('Вопрос помощнику').fill(msg)
    const r = page.waitForResponse((r) => r.url().endsWith('/dialogue') && r.request().method() === 'POST')
    await click('Спросить AI')
    assert.equal((await r).status(), 201)
    await page.locator('.conversation details[open] > summary').filter({ hasText: msg }).last().waitFor()
    await page
      .locator('.conversation > details[open]')
      .filter({ hasText: msg })
      .locator('p:not([role])')
      .first()
      .waitFor()
  }
  for (const value of [690, 800]) {
    await ask('Предложи начальные продажи второго товара ' + value + ' шт./мес.')
    const done = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url() === base + '/calculations',
    )
    await click('Подтвердить и пересчитать')
    const job = (await (await done).json()).id
    console.log('job', job)
    await page.waitForResponse(async (r) => r.url().endsWith(job + '/saved') && !!(await r.json()).metrics, {
      timeout: 35000,
    })
    await page.locator('.conversation .report-numbers').waitFor()
    assert.equal((await draft()).data['P-4-E36'], value)
    await ask('Почему NPV изменился после корректировки?')
  }
  await click('Выйти')
  await page.getByLabel('Электронная почта').waitFor()
  await launch()
  await page.getByText('Почему NPV изменился после корректировки?', { exact: true }).last().waitFor()
  console.log('history pass')
} finally {
  await browser.close()
}
