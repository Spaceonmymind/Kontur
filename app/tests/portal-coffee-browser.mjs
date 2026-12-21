import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const pilotEnabled = process.env.KONTUR_BROWSER_PILOT === "1"
const origin = 'http://127.0.0.1:13423'
const state = process.env.KONTUR_COFFEE_STATE
assert.ok(state)
const credentials = Object.fromEntries((await readFile(join(state, 'demo.env'), 'utf8')).trim()
  .split('\n').map(line => line.split('=')))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const values = {
  launch_month: 3, server_quantity: 2, server_unit_cost: 250000, employees: 2, salary: 70000,
  server_rent: 40000, marketing_per_sale: 20, stock_2_volume: 800, stock_2_price: 250,
}
const title = `ДЕМО · ${pilotEnabled ? "ИТ-продукт" : "Кофейня"} · ${randomUUID().slice(0, 6)}`
try {
  const page = await browser.newPage()
  async function login() {
    await page.goto(origin)
    await page.getByLabel('Электронная почта').fill('research-demo@example.test')
    await page.getByLabel('Пароль').fill(credentials.DEMO_PASSWORD)
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  }
  await login()
  await page.getByRole('button', { name: 'Новый проект' }).click()
  await page.getByLabel('Название нового проекта').fill(title)
  await page.getByRole('button', { name: 'Создать проект' }).click()
  await page.getByRole('heading', { name: title, exact: true }).waitFor()
  await page.getByRole('button', { name: 'Параметры проекта' }).click()
  await page.getByRole('heading', { name: `Проект: ${title}` }).waitFor()
  const project = new URL(page.url()).searchParams.get('project')
  const root = `${origin}/api/v1/projects/${project}`
  for (const name of ['Другая цена', 'Другая аренда']) {
    await page.getByLabel('Название сценария').fill(name)
    await page.getByRole('button', { name: 'Создать сценарий' }).click()
    await page.locator('input[name="scenario"]').filter({ visible: true }).last().waitFor()
    await page.waitForFunction(label => [...document.querySelectorAll('input[name="scenario"]')].some(node => node.value === label), name)
  }
  const scenarios = (await (await page.request.get(root + '/scenarios')).json())
  await page.getByRole('button', { name: 'Создать версию' }).click()
  await page.getByText(/^Версия 1 ·/).waitFor()
  const [version] = await (await page.request.get(root + '/versions')).json()
  await page.getByRole('button', { name: 'К рабочей области' }).click()
  const workspace = page.getByRole('navigation', { name: 'Рабочая область проекта' })
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'kontur_csrf').value
  const headers = { Origin: origin, 'X-CSRF-Token': csrf }
  if (pilotEnabled) {
    await page.getByRole('button', { name: 'Подготовить финансовую модель с AI' }).click()
    await page.getByText('Уточнить исходные данные', { exact: true }).click()
    await page.getByLabel(/Описание идеи/).fill('B2B SaaS. Цена одной продажи 250 ₽. Месяц запуска и объём продаж пока неизвестны.')
    await page.locator('.product-composer').getByRole('button', { name: 'Сохранить изменения' }).click()
    await page.getByText('Описание сохранено в проекте.', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Запустить AI-помощника' }).click()
    await page.getByText('Анализ проекта готов', { exact: true }).waitFor({ timeout: 45000 })
    await page.getByText('В описании указано 250 ₽', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Использовать как ответ' }).click()
    await page.locator('.product-questions').getByLabel(/Когда начнутся продажи/).fill('3')
    await page.locator('.product-questions').getByRole('button', { name: 'Сохранить изменения' }).click()
    await page.getByText('Ответы сохранены.').waitFor()
    assert.doesNotMatch((await (await page.request.get(root)).json()).description, /Когда начнутся продажи\? 3/)
    await page.getByRole('button', { name: 'Выйти' }).click()
    await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
    await login()
    await page.getByRole('button', { name: new RegExp(title) }).click()
    await page.getByRole('button', { name: 'Подготовить финансовую модель с AI' }).click()
    await page.getByText('Уточнить исходные данные', { exact: true }).click()
    assert.equal(await page.locator('.product-questions').getByLabel(/Когда начнутся продажи/).inputValue(), '3')
    await page.locator('.product-questions').getByLabel(/Какой ожидается объём продаж/).waitFor()
    await page.getByText('Анализ проекта готов', { exact: true }).waitFor()
  } else {
    const graph = await page.request.post(root + '/workflows/definitions/preflight-check', {
      headers, data: { steps: [{ name: 'check', executor: { kind: 'mock', value: 'synthetic fixture' } }] },
    })
    assert.equal(graph.status(), 201)
    await page.getByRole('button', { name: 'Подготовить финансовую модель с AI' }).click()
    await page.getByText('Уточнить исходные данные', { exact: true }).click()
    const brief = 'Учебный ИТ-продукт. Регион и стартовый бюджет уточняются.'
    await page.getByLabel(/Описание идеи/).fill(brief)
    await page.locator('.product-composer').getByRole('button', { name: 'Сохранить изменения' }).click()
    await page.getByText('Описание сохранено в проекте.', { exact: true }).waitFor()
    await page.getByText('Доступность анализа и согласие на запуск').click()
    await page.getByText('Живой запуск ожидает сверки расходов и отдельного разрешения.', { exact: true }).waitFor()
    assert.equal(await page.getByRole('button', { name: 'Запустить AI-помощника' }).isDisabled(), true)
    assert.equal((await (await page.request.get(root)).json()).description, brief)
    await page.getByRole('button', { name: 'Оценить стоимость запуска' }).click()
    await page.getByText('Верхняя оценка: не установлена.', { exact: false }).waitFor()
    assert.equal(await page.getByRole('checkbox', { name: /Согласен на платный запуск/ }).isDisabled(), true)
    assert.deepEqual(await (await page.request.get(root + '/workflows')).json(), [])
    const run = await page.request.post(root + '/workflows', {
      headers: { ...headers, 'Idempotency-Key': randomUUID() },
      data: { name: 'preflight-check', version: 1, input_version: version.id, scenario_id: scenarios[0].id },
    })
    assert.equal(run.status(), 201)
    const ticket = await run.json()
    const runPath = root + '/workflows/' + ticket.id
    assert.equal((await page.request.post(runPath + '/start', { headers, data: {} })).status(), 200)
    await page.reload()
    await workspace.getByRole('button', { name: 'История проекта' }).click()
    await page.getByText('Агентные процессы и решения', { exact: true }).click()
    await page.getByRole('button', { name: /preflight-check/ }).click()
    await page.getByText('Шаг процесса · Завершено', { exact: true }).waitFor()
    const runState = await (await page.request.get(runPath)).json()
    assert.equal(runState.input_version, version.id)
    assert.equal(runState.scenario_id, scenarios[0].id)
  }
  await workspace.getByRole('button', { name: 'Финансовая модель' }).click()
  const financialNav = page.getByRole('navigation', { name: 'Разделы финансовой модели' })
  for (const [label, heading] of [
    ['Обзор', 'Инвестиционный обзор'], ['План и CAPEX', 'План проекта и капитальные затраты'],
    ['Команда и ФОТ', 'Команда и фонд оплаты труда'], ['Выручка и расходы', 'Выручка и расходы'],
    ['Финансирование', 'Финансирование'], ['ОФР и ОДДС', 'ОФР и ОДДС'], ['ИИ-исследование', 'AI-помощник'],
  ]) {
    await financialNav.getByRole('button', { name: label, exact: true }).click()
    await page.getByRole('heading', { name: heading, exact: true }).waitFor()
  }
  await workspace.getByRole('button', { name: 'Параметры бизнеса' }).click()
  const parameterNav = page.getByRole('navigation', { name: 'Категории параметров' })
  await parameterNav.getByRole('button', { name: 'Общие сведения и сроки' }).click()
  await page.getByRole('heading', { name: /Пример расчёта/ }).waitFor()
  headers['X-CSRF-Token'] = (await page.context().cookies()).find(cookie => cookie.name === 'kontur_csrf').value
  assert.equal((await page.request.post(root + '/calculations', { headers, data: { version_id: version.id } })).status(), 403)
  const experiments = root + '/calculations/experiments'
  async function calculate(scenarioId, data) {
    await page.getByLabel('Сценарий расчёта').selectOption(scenarioId)
    for (const [label, keys] of [
      ['Общие сведения и сроки', ['launch_month']], ['Инвестиции и оборудование', ['server_quantity', 'server_unit_cost']],
      ['Команда и ФОТ', ['employees', 'salary']],
      ['Продукты, продажи и выручка', ['stock_2_volume', 'stock_2_price']],
      ['Постоянные и переменные расходы', ['server_rent', 'marketing_per_sale']],
    ]) {
      await parameterNav.getByRole('button', { name: new RegExp(label) }).click()
      for (const key of keys) await page.locator(`input[name="${key}"]`).fill(String(data[key]))
    }
    await parameterNav.getByRole('button', { name: 'Общие сведения и сроки' }).click()
    await page.locator('.product-calculation').getByRole('button', { name: 'Сохранить изменения' }).click()
    await page.getByText('Сохранено', { exact: true }).waitFor()
    const requested = page.waitForResponse(response => response.url() === experiments + '/from-draft' && response.request().method() === 'POST')
    await page.getByRole('button', { name: 'Рассчитать пример' }).click()
    const response = await requested
    assert.equal(response.status(), 202, await response.text())
    const { id } = await response.json()
    let saved
    for (let attempt = 0; attempt < 75; attempt++) {
      const current = await page.request.get(experiments + `/${id}/saved`)
      assert.equal(current.status(), 200)
      saved = await current.json()
      if (['SUCCEEDED', 'PARTIAL', 'FAILED'].includes(saved.job.state)) break
      await new Promise(resolve => setTimeout(resolve, 400))
    }
    assert.ok(['SUCCEEDED', 'PARTIAL'].includes(saved?.job.state), JSON.stringify(saved?.job))
    assert.deepEqual(saved.assumptions, data)
    assert.ok(saved.draft_revision > 0)
    assert.ok(saved.periods.some(month => typeof month.revenue === 'number'))
    return saved
  }
  const baseline = await calculate('', values)
  const price = await calculate(scenarios.find(s => s.name === 'Другая цена').id, { ...values, stock_2_price: 350 })
  const rent = await calculate(scenarios.find(s => s.name === 'Другая аренда').id, { ...values, server_rent: 70000 })
  assert.ok(price.periods.some((month, i) => month.revenue > baseline.periods[i].revenue))
  assert.ok(rent.periods.some((month, i) => month.cost < baseline.periods[i].cost))
  assert.equal((await (await page.request.get(experiments + `/${baseline.job.id}/saved`)).json()).digest, baseline.digest)
  await workspace.getByRole('button', { name: 'Финансовая модель' }).click()
  await financialNav.getByRole('button', { name: /Обзор/ }).click()
  await page.getByLabel('Сценарий расчёта').selectOption('')
  assert.equal(await page.getByLabel('Сохранённый расчёт').inputValue(), baseline.job.id)
  await page.getByLabel('Базовый расчёт для сравнения').selectOption(baseline.job.id)
  await page.getByLabel('Альтернатива для сравнения').selectOption(price.job.id)
  await page.getByRole('button', { name: 'Сравнить примеры' }).click()
  await page.getByText('Изменение NPV', { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Выйти' }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  await login()
  await page.getByRole('button', { name: new RegExp(title) }).click()
  await workspace.getByRole('button', { name: 'Финансовая модель' }).click()
  await page.getByLabel('Сохранённый расчёт').selectOption(baseline.job.id)
  await page.getByText('Чистая прибыль и денежный поток', { exact: true }).waitFor()
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport)
    for (const section of ['Обзор проекта', 'AI-помощник', 'Параметры бизнеса', 'Финансовая модель', 'Документы и отчёты']) {
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
      await workspace.getByRole('button', { name: section, exact: true }).evaluate(button => button.click())
      await page.getByRole('main').getByRole('heading', { level: 1 }).filter({ visible: true }).waitFor()
      await page.waitForFunction(() => window.scrollY === 0)
      const width = await page.evaluate(() => document.documentElement.scrollWidth)
      assert.ok(width <= viewport.width + 1, `${section}: ${width}px at ${viewport.width}px`)
      const content = await page.getByRole('main').filter({ visible: true }).innerText()
      assert.doesNotMatch(content, /SHA-256|synthetic-inputs|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}/i)
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await workspace.getByRole('button', { name: 'Документы и отчёты' }).click()
  await page.getByLabel('Расчёт и сценарий').selectOption(baseline.job.id)
  await page.getByLabel('Формат').selectOption('xlsx')
  const response = page.waitForResponse(resp => resp.url() === root + '/exports' && resp.request().method() === 'POST')
  await page.getByRole('button', { name: 'Создать экспорт' }).click()
  const exported = await response
  assert.equal(exported.status(), 202)
  const job = await exported.json()
  assert.equal(job.calculation_id, baseline.job.id)
  const link = page.locator(`a[href="/api/v1/projects/${project}/exports/${job.id}/file"]`)
  await link.waitFor({ timeout: 50_000 })
  const downloaded = page.waitForEvent('download')
  await link.click()
  const output = join(state, 'office')
  await mkdir(output, { recursive: true, mode: 0o700 })
  const file = join(output, 'coffee-research.xlsx')
  await (await downloaded).saveAs(file)
  const exportStatus = await (await page.request.get(root + `/exports/${job.id}`)).json()
  assert.equal(createHash('sha256').update(await readFile(file)).digest('hex'), exportStatus.sha256)
  console.log(JSON.stringify({ result: 'PASS', title, project, version: version.id, base: baseline.job.id,
    alternativePrice: price.job.id, alternativeRent: rent.job.id, metrics: baseline.metrics,
    changedPriceNPV: price.metrics.NPV, changedRentNPV: rent.metrics.NPV, sha256: exportStatus.sha256 }))
} finally {
  await browser.close()
}
