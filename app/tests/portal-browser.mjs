import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { pathToFileURL } from 'node:url'
import { readFile } from 'node:fs/promises'
import { auditAccessibility } from './portal-a11y.mjs'

const root = process.env.KONTUR_F14_URL
const playwright = process.env.KONTUR_PLAYWRIGHT_MODULE
if (!root || new URL(root).hostname !== '127.0.0.1' || !playwright) {
  throw new Error('Provide the isolated loopback URL and a local Playwright module.')
}
const { firefox } = await import(pathToFileURL(playwright))
const browser = await firefox.launch({ headless: true })
const origin = new URL(root).origin
const password = randomUUID() + randomUUID()
const fixture = process.env.KONTUR_F14_FIXTURES
  ? JSON.parse(await readFile(process.env.KONTUR_F14_FIXTURES, 'utf8')) : null

async function account(page, registered = false) {
  await page.goto(root)
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  await auditAccessibility(page, "Вход")
  await page.getByRole('button', { name: 'Регистрация', exact: true }).click()
  await page.getByLabel('Электронная почта').fill(`${randomUUID()}@example.test`)
  await page.getByLabel('Пароль').fill(password)
  await page.getByRole('button', { name: 'Зарегистрироваться' }).click()
  await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  if (registered) await page.getByRole('button', { name: 'Выйти' }).click()
}

async function submit(context, path, body) {
  const token = (await context.cookies()).find(cookie => cookie.name === 'kontur_csrf').value
  return context.request.post(`${root}/api/v1${path}`, {
    headers: { Origin: origin, 'X-CSRF-Token': token, 'Idempotency-Key': randomUUID() },
    data: body,
  })
}

try {
  const context = await browser.newContext()
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await account(page)
  await page.getByLabel('Название нового проекта').fill('Синтетический проект F-14')
  await page.getByRole('button', { name: 'Создать проект' }).click()
  await page.getByRole('heading', { name: 'Проект: Синтетический проект F-14' }).waitFor()
  await auditAccessibility(page, 'Проект и загрузка')
  const project = new URL(page.url()).searchParams.get('project')
  assert.ok(project)
  const base = `/projects/${project}`
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'kontur_csrf').value
  for (const headers of [{ Origin: origin }, { Origin: 'http://127.0.0.1:1', 'X-CSRF-Token': csrf }]) {
    const rejected = await context.request.post(`${root}/api/v1/projects`, {
      headers, data: { name: 'Запрос с неверной защитой' },
    })
    assert.equal(rejected.status(), 403)
  }
  await page.getByRole('button', { name: 'Создать версию' }).click()
  await page.getByText(/^Версия 1 ·/).waitFor()
  await page.getByLabel('Файлы').setInputFiles({
    name: 'f14-fixture.txt', mimeType: 'text/plain',
    buffer: Buffer.from('Синтетический документ. Тестовый горизонт — 12 месяцев.'),
  })
  await page.getByRole('button', { name: /Загрузить документы/ }).click()
  await page.getByRole('button', { name: /f14-fixture.txt.*Обработан/ }).waitFor({ timeout: 45_000 })
  if (!process.env.KONTUR_F18_LOCAL_RESEARCH) {
    await page.getByText('Антивирусная проверка не проводилась').waitFor()
  }
  await page.getByText('Извлечённые сведения и локаторы').click()
  await page.getByText(/Синтетический документ/).first().waitFor()
  const docs = await (await context.request.get(`${root}/api/v1${base}/documents`)).json()
  assert.equal(docs[0].latest.state, 'PROCESSED')
  let research
  if (process.env.KONTUR_F18_LOCAL_RESEARCH) {
    assert.equal(docs[0].scan, 'CLEAN')
    await page.getByRole('button', { name: 'Исследования', exact: true }).click()
    await page.getByLabel('Исследовательский запрос').fill('контрольный стенд')
    const sent = page.waitForResponse(response => new URL(response.url()).pathname === `/api/v1${base}/web-research`
      && response.request().method() === 'POST')
    await page.getByRole('button', { name: 'Создать задание' }).click()
    const response = await sent
    assert.equal(response.status(), 202)
    research = (await response.json()).id
    await page.getByRole('button', { name: new RegExp(`^${research.slice(0, 8)}.*Завершено$`) }).waitFor({ timeout: 45_000 })
    await page.getByText('Цитаты и локаторы', { exact: true }).click()
    await page.getByText(/контрольная цитата локального источника/).first().waitFor()
    const evidence = await context.request.get(`${root}/api/v1${base}/web-research/${research}/context`)
    assert.ok((await evidence.json()).items.some(item => item.status === 'UNVERIFIED' && item.locator))
  }

  const source = { name: 'source', executor: { kind: 'document', document: docs[0].id, version: 1 } }
  const author = { name: 'synthetic', needs: ['source'], executor: fixture
    ? { kind: 'financial_agent', role: 'A-06', ...fixture.assignments['A-06'] }
    : { kind: 'mock', value: 'Синтетическое контрольное задание' } }
  const graph = {
    ...(fixture ? { max_ai_calls: 1, budget_rub: '1' } : {}),
    steps: [
      source, author,
      { name: 'decision', needs: ['synthetic'], executor: { kind: 'approval', parameter: 'fixture', original: '10', proposed: '12' } },
    ],
  }
  assert.equal((await submit(context, `${base}/workflows/definitions/f14-synthetic`, graph)).status(), 201)
  await page.getByRole('button', { name: 'Рабочие процессы', exact: true }).click()
  await page.getByRole('button', { name: 'Запустить процесс' }).click()
  await page.getByRole('button', { name: 'Сохранить решение' }).waitFor({ timeout: 45_000 })
  await auditAccessibility(page, 'Approval Gate')
  const run = new URL(page.url()).searchParams.get('workflow')
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Сохранить решение' }).click()
  await page.getByRole('button', { name: /f14-synthetic.*Завершено/ }).waitFor({ timeout: 45_000 })
  assert.equal((await context.request.get(`${root}/api/v1${base}/workflows/${run}/approvals`)).status(), 200)
  assert.equal((await submit(context, `${base}/workflows/${run}/decisions/decision`, { decision: 'approved' })).status(), 409)
  await page.reload()
  await page.getByText('История событий', { exact: true }).click()
  await page.getByText('HUMAN_DECISION', { exact: true }).waitFor()
  let reviewRun
  if (fixture) {
    await page.getByText(/^synthetic ·/).click()
    await page.getByText('P-1-H4', { exact: true }).first().waitFor()
    const validators = ['A-13', 'A-14', 'A-15', 'A-16']
    const reviewGraph = {
      max_ai_calls: 6,
      budget_rub: '1',
      steps: [
        source,
        author,
        { name: 'snapshot', executor: { kind: 'review_snapshot' }, needs: ['source', 'synthetic'] },
        ...validators.map(role => ({ name: role, needs: ['snapshot'], executor: { kind: 'financial_review', role, ...fixture.assignments[role] } })),
        { name: 'A-17', needs: ['snapshot', ...validators], executor: { kind: 'financial_review', role: 'A-17', ...fixture.assignments['A-17'] } },
      ],
    }
    assert.equal((await submit(context, `${base}/workflows/definitions/f14-review`, reviewGraph)).status(), 201)
    await page.getByRole('button', { name: 'Документы', exact: true }).click()
    await page.getByRole('button', { name: 'Рабочие процессы', exact: true }).click()
    await page.getByLabel('Сохранённый граф').selectOption('f14-review')
    await page.getByRole('button', { name: 'Запустить процесс' }).click()
    await page.getByRole('button', { name: /f14-review.*Завершено/ }).waitFor({ timeout: 45_000 })
    reviewRun = new URL(page.url()).searchParams.get('workflow')
    await page.getByRole('button', { name: 'Открыть независимую проверку' }).click()
    const conclusions = page.locator('details').filter({ has: page.getByText('Независимые заключения A-13–A-16', { exact: true }) })
    await conclusions.locator('summary').click()
    await conclusions.getByText('A-16', { exact: true }).first().waitFor()
    const arbitrations = page.locator('details').filter({ has: page.getByText('Итог A-17, замечания и конфликты', { exact: true }) })
    await arbitrations.locator('summary').click()
    await arbitrations.getByText('REQUIRES_CLARIFICATION', { exact: true }).first().waitFor()
    await auditAccessibility(page, 'Независимая проверка')
  }
  await page.getByRole('button', { name: 'История проекта', exact: true }).click()
  await page.getByRole('heading', { name: 'История проекта' }).waitFor()
  await page.getByRole('button', { name: 'Финансовая модель', exact: true }).click()
  await page.getByText(/Пользовательский расчёт заблокирован/).waitFor()
  await page.getByText('Структура модели и реестр параметров').waitFor()
  const versions = await (await context.request.get(`${root}/api/v1${base}/versions`)).json()
  assert.equal((await submit(context, `${base}/calculations`, { version_id: versions[0].id })).status(), 403)
  assert.equal((await submit(context, `${base}/calculations/research`, { version_id: versions[0].id, case: 'baseline' })).status(), 403)
  await page.getByRole('button', { name: 'Инвестиционная аналитика', exact: true }).click()
  await page.getByText('Анализов пока нет.').waitFor()
  await page.setViewportSize({ width: 380, height: 800 })
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  assert.deepEqual(errors, [])
  const other = await browser.newContext()
  const outsider = await other.newPage()
  await account(outsider)
  assert.equal((await other.request.get(`${root}/api/v1${base}/workflows/${run}`)).status(), 404)
  await outsider.goto(`${root}/?project=${project}&workflow=${run}`)
  await outsider.getByRole('alert').getByText(/недоступна/).waitFor()
  assert.equal(await outsider.getByText('Синтетический проект F-14', { exact: true }).count(), 0)
  if (fixture) {
    const adminContext = await browser.newContext()
    const admin = await adminContext.newPage()
    await admin.goto(root)
    await admin.getByLabel('Электронная почта').fill(fixture.admin.email)
    await admin.getByLabel('Пароль').fill(fixture.admin.password)
    await admin.getByRole('button', { name: 'Войти', exact: true }).click()
    await admin.getByRole('heading', { name: 'Мои проекты' }).waitFor()
    assert.equal((await adminContext.request.get(`${root}/api/v1${base}/workflows/${run}`)).status(), 404)
  }
  // Rendering fixture only. The live browser assertions above use the real API.
  const fixtureRun = randomUUID()
  await page.route(`**${base}/workflows/investment-history?*`, route => route.fulfill({
    json: { workflow_ids: [fixtureRun], next_offset: null },
  }))
  await page.route(`**${base}/workflows/${fixtureRun}/investment`, route => route.fulfill({
    json: [{
      overall_status: 'PARTIAL',
      financial_metrics: {
        'M-NPV': { value: -12, unit: 'руб.', period: 'PROJECT', address: 'D53', error: null },
        'M-FCF': { value: 0, unit: 'руб.', period: 'PROJECT', address: 'D58', error: null },
        'M-XIRR': { value: null, unit: 'доля', period: 'PROJECT', address: 'D54', error: 'NO_SOLUTION' },
      },
      project_summary: {}, scenarios: [], sensitivity: [], risks: [], recommendations: [],
      evidence: { quote: '<b>Текст источника</b>' }, unresolved_questions: [], methodology_limitations: [],
    }],
  }))
  await page.getByRole('button', { name: 'Обновить', exact: true }).first().click()
  await page.getByRole('button', { name: /^Анализ / }).click()
  const table = page.getByRole('table', { name: 'Финансовые показатели' })
  await table.getByRole('row', { name: /M-NPV.*-12/ }).waitFor()
  await table.getByRole('row', { name: /M-FCF.*0/ }).waitFor()
  await table.getByRole('row', { name: /M-XIRR.*Нет данных.*NO_SOLUTION/ }).waitFor()
  await auditAccessibility(page, 'Инвестиционные показатели')
  await page.getByText('Источники', { exact: true }).click()
  await page.getByText('<b>Текст источника</b>', { exact: true }).waitFor()
  assert.equal(await page.locator('.portal-workspace b').count(), 0)
  await page.route(`**${base}/workflows/${fixtureRun}/investment`, route => route.fulfill({
    status: 503, contentType: 'application/problem+json', body: JSON.stringify({ detail: 'INTERNAL_DIAGNOSTIC' }),
  }))
  await page.getByRole('button', { name: 'Обновить', exact: true }).last().click()
  await page.getByText('Сервис временно недоступен. Повторите позже.', { exact: true }).waitFor()
  await table.getByRole('row', { name: /M-FCF.*0/ }).waitFor()
  assert.equal(await page.getByText('INTERNAL_DIAGNOSTIC').count(), 0)
  await page.getByRole('button', { name: 'Выйти' }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  console.log(JSON.stringify({ project, version: versions[0].id, workflow: run, reviewRun, research, document: docs[0].id, calculationLaunch: 403, researchCalculationLaunch: 403 }))
  console.log('F-14 browser PASS: session, project/version, F-07, real RQ workflow, approval, history, finance guard, outsider, mobile.' + (fixture ? ' A-06, A-13–A-17, admin isolation.' : ''))
} finally {
  await browser.close()
}
