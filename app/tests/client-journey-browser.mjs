import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
assert.equal(process.env.KONTUR_BROWSER_PILOT, '1', 'Requires isolated MockTransport and demo 13423')
const config = Object.fromEntries(
  (await readFile(process.env.HOME + '/.local/state/kontur-coffee-lab/demo.env', 'utf8'))
    .trim()
    .split('\n')
    .map((l) => l.split('=')),
)
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const page = await browser.newPage({ extraHTTPHeaders: { 'X-Kontur-Test-Fixture': '1' } })
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { writeFile, mkdtemp } from 'node:fs/promises'
const origin = 'http://127.0.0.1:13423',
  out = (await mkdtemp(join(tmpdir(), 'kontur-journey-'))) + '/'
console.log('Verification files', out)
let project = process.env.KONTUR_CONTRACTFLOW_ID || ''
if (project) assert.match(project, /^[a-f0-9-]{36}$/)
const base = () => origin + '/api/v1/projects/' + project
const get = async (path) => {
  const r = await page.request.get(base() + path)
  assert.equal(r.status(), 200, path)
  return r.json()
}
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const nav = (name) =>
  page
    .getByRole('navigation', { name: 'Рабочая область проекта' })
    .getByRole('button', { name, exact: true })
    .click()
const shot = async (n) => {
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.waitForTimeout(600)
  await page.screenshot({ path: out + n + '.png' })
}
page.setDefaultTimeout(18000)
await page.setViewportSize({ width: 1440, height: 960 })
page.on('pageerror', (e) => console.log('pageerror', e.message))
page.on('dialog', (d) => d.accept())
page.on('response', (r) => {
  if (r.status() >= 400) console.log(r.status(), r.url())
})
async function login() {
  await page.goto(origin + '/?project=' + project)
  await page.getByLabel('Электронная почта').fill('research-demo@example.test')
  await page.getByLabel('Пароль', { exact: true }).fill(config.DEMO_PASSWORD)
  await click('Войти')
}
async function results(tag) {
  await nav('Результат')
  await page.getByText('01', { exact: true }).last().waitFor()
  const v = (await get('/versions'))[0]
  const trio = await get('/calculations/experiments/three-scenarios?version_id=' + v.id)
  await writeFile(out + 'fields.json', JSON.stringify((await get('/calculations/experiments')).fields))
  await shot(tag + 'report')
  await page
    .locator('.brief details')
    .nth(3)
    .evaluate((e) => e.scrollIntoView())
  await page.waitForTimeout(900)
  await page.screenshot({ path: out + tag + 'chart.png' })
  for (const [i, t] of trio.entries()) {
    const saved = await get('/calculations/experiments/' + t.id + '/saved')
    const draft = await get(
      '/calculations/experiment-draft?version_id=' + v.id + '&scenario_id=' + saved.job.scenario_id,
    )
    assert.deepEqual(draft.data, saved.assumptions)
    const download = page.waitForEvent('download')
    await click('Excel · ' + t.name)
    const file = await download
    console.log(file.suggestedFilename(), t.metrics.NPV.value)
    if (tag !== 'client') assert.equal(saved.assumptions['P-4-E36'], [552, 690, 828][i])
    await file.saveAs(out + tag + i + '.xlsx')
    await writeFile(out + tag + i + '.json', JSON.stringify({ saved, draft }))
  }
  for (const ext of ['DOCX', 'PDF']) {
    const download = page.waitForEvent('download')
    await click('Скачать ' + ext)
    await (await download).saveAs(out + tag + '.' + ext.toLowerCase())
  }
}
async function edit(changes, tag) {
  await nav('Подготовка данных')
  await click('Изменить параметры')
  for (const [tab, fields] of Object.entries(changes)) {
    await page
      .getByRole('navigation', { name: 'Категории параметров' })
      .getByRole('button', { name: tab, exact: true })
      .click()
    for (const [key, value] of Object.entries(fields))
      await page.locator('input[name="' + key + '"]').fill(String(value))
  }
  const r = page.waitForResponse(
    (r) => r.request().method() === 'PUT' && r.url().endsWith('experiment-draft'),
  )
  await click('Сохранить изменения')
  assert.equal((await r).status(), 200)
  await page.getByText('Сохранено', { exact: true }).first().waitFor()
  await shot(tag + 'edit')
  if (tag === 'updated') {
    const old = JSON.parse(await readFile(out + 'new1.json', 'utf8'))
    assert.equal(
      (await page.request.get(base() + '/exports/excel-model?calculation_id=' + old.saved.job.id)).status(),
      409,
    )
  }
  const batch = page.waitForResponse((r) => r.url().endsWith('automatic-scenarios'))
  await click('Рассчитать финансовую модель')
  const payload = await batch
  assert.equal(payload.status(), 202)
  const v = (await payload.json()).version_id
  for (let i = 0; i < 60; i++) {
    const t = await get('/calculations/experiments/three-scenarios?version_id=' + v)
    if (t.length === 3 && t.every((s) => s.metrics)) break
    await page.waitForTimeout(1200)
  }
  await page.locator('.kpi-card').first().waitFor()
  await shot(tag + 'financial')
  await results(tag)
}
try {
  await login()
  if (!project) {
    await click('Новый проект')
    await page
      .locator('[name=projectName]')
      .fill('ContractFlow · проверка ' + Date.now().toString().slice(-5))
    await page
      .locator('textarea[name=description]')
      .fill(
        'Продукт: ContractFlow — B2B SaaS для согласования договоров.\nЦелевая аудитория: юридические отделы компаний.\nМодель монетизации: подписка, цены пока не подтверждены.',
      )
    await click('Создать проект')
    await page.waitForURL(/project=.+/)
    project = new URL(page.url()).searchParams.get('project')
    console.log(project)
    await shot('start')
    await nav('Результат')
    await page.getByText('Финансовая модель ещё не рассчитана', { exact: true }).waitFor()
    await nav('Мой IT-продукт')
    await click('Подготовить финансовую модель с AI')
    await page.getByLabel('Вопрос помощнику').fill('Предложи начальные продажи второго товара 800 шт./мес.')
    await click('Спросить AI')
    await page.getByRole('button', { name: 'Подтвердить и пересчитать' }).waitFor()
    await page.getByLabel('Вопрос помощнику').fill('Предложи начальные продажи второго товара 690 шт./мес.')
    await click('Спросить AI')
    await page.getByRole('button', { name: 'Подтвердить и пересчитать' }).waitFor()

    await page
      .locator('.conversation')
      .getByText(/690 шт/)
      .last()
      .waitFor()
    await page.locator('.conversation').getByText(/→ 690/).waitFor()
    await shot('dialogue')
    await click('Подтвердить и пересчитать')
    await page.locator('.conversation').getByText('Расчёт обновлён').waitFor({timeout:45000})
  }
  if (process.env.KONTUR_CONTRACTFLOW_ID) {
    await results('client')
  } else {
    await edit(
      {
        'Общие сведения и сроки': { 'P-1-H5': 17 },
        'Инвестиции и оборудование': { 'P-2-D7': 875000 },
        'Команда и ФОТ': { 'P-3-E20': 362000 },
        'Продукты, продажи и выручка': { 'P-4-E40': 410 },
        'Постоянные и переменные расходы': { 'P-4-D9': 123000, 'P-4-D10': 17500 },
      },
      'new',
    )
    await edit({ 'Продукты, продажи и выручка': { 'P-4-E40': 510 } }, 'updated')
    await click('Выйти')
    await page.getByLabel('Электронная почта').waitFor()
    await login()
    await nav('Результат')
    await page.locator('.report-numbers').first().waitFor()
    console.log('relogin', await page.locator('.report-numbers').first().innerText())
  }
} catch (e) {
  console.log(e.message)
  await shot('failed')
  process.exitCode = 1
} finally {
  await browser.close()
}
