import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
assert.equal(process.env.KONTUR_BROWSER_MOCK_AI, 'true')
const config = Object.fromEntries(
  (
    await readFile(
      process.env.HOME + '/.local/state/kontur-coffee-lab/demo.env',
      'utf8',
    )
  )
    .trim()
    .split('\n')
    .map((l) => l.split('=')),
)
const { firefox } = await import(
  pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE)
)
const browser = await firefox.launch()
const page = await browser.newPage()
const origin = 'http://127.0.0.1:13423'
let project = ''
const base = () => origin + '/api/v1/projects/' + project
const get = async (path) => {
  const r = await page.request.get(base() + path)
  assert.equal(r.status(), 200, path)
  return r.json()
}
const click = (name) => page.getByRole('button', { name, exact: true }).click()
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
import { writeFile } from 'node:fs/promises'
const root = process.env.KONTUR_UNIVERSAL_RESULTS + '/'
assert(root.startsWith('/') && process.env.KONTUR_BROWSER_MOCK_AI === 'true')
const save = (k, v) => writeFile(root + k + '.json', JSON.stringify(v))

const panel = page.getByRole('region', { name: 'Экономика продукта' })
const tab = (title) =>
  page
    .getByRole('navigation', { name: 'Финансовая модель' })
    .getByRole('button', { name: title, exact: true })
    .click()
const tabs = [
  'Обзор',
  'План и CAPEX',
  'Команда и ФОТ',
  'Выручка и расходы',
  'Финансирование',
  'ОФР и ОДДС',
  'ИИ-исследование',
]
const dl = async (name, file) => {
  const wait = page.waitForEvent('download')
  await panel.getByText('Прогноз ' + name, { exact: true }).click()
  await (await wait).saveAs(root + file + '.' + name.toLowerCase())
}
const market = (v) => get('/versions/' + v.id + '/market')
const open = async () => {
  await page.goto(origin + '/?project=' + project)
  await panel.waitFor()
}

const cases = [
  [
    'ai_agents',
    'QueueAtlas',
    'Обработка обращений банков за платную задачу.',
    110,
    4,
  ],
  ['data_api', 'GeoQuota', 'Оплата за запрос к геоданным.', 37, 2],
  ['blockchain', 'TrackNode', 'Комиссия за транзакцию в логистике.', 28, 9],
  [
    'edtech',
    'LearnGrid',
    'Курсы для инженеров с оплатой за курс. Проверка обрыва.',
    480,
    18000,
  ],
  [
    'govtech_finance',
    'FiscalPath',
    'Контракты на учёт исполнения бюджета по этапам.',
    7,
    3200000,
  ],
  [
    'ai_agents',
    'OpticRail',
    'Дорогие единичные экспертизы снимков турбин для заводов.',
    9,
    98,
  ],
]
await page.route('**/api/v1/**', (r) => {
  const req = r.request()
  if (
    req.method() === 'GET' ||
    /\/auth\/(login|logout)$/.test(req.url()) ||
    (req.url().endsWith('/projects') &&
      req.method() === 'POST' &&
      cases.some((c) => req.postDataJSON().name.startsWith(c[1]))) ||
    (project &&
      [base(), base() + '/workflows/project-analysis'].includes(req.url()) &&
      ['PATCH', 'POST'].includes(req.method()))
  )
    return r.continue()
  console.log('blocked', req.url())
  return r.abort()
})
try {
  await login()
  await page.getByRole('button', { name: 'Новый проект' }).waitFor()
  for (const [key, name, desc, n, v] of cases) {
    project = await readFile(root + name + '.id', 'utf8').catch(() => '')
    console.log(name)
    if (!project) {
      await page.goto(origin)
      await click('Новый проект')
      await page
        .locator('[name=projectName]')
        .fill(name + ' · Проверка экономики')
      await page.locator('[name=market]').selectOption(key)
      await page
        .locator('textarea[name=description]')
        .fill(
          'Проверка экономики. ' + desc + ' Цель: ' + n + '. Цена: ' + v + '.',
        )
      await click('Создать проект')
      await page.waitForURL(/project=.+/)
      project = new URL(page.url()).searchParams.get('project')
      await writeFile(root + name + '.id', project)
    } else await open()
    assert.equal((await get('')).name, name + ' · Проверка экономики')
    const ready = await get('/workflows/assistant-readiness')
    console.log(
      'mock',
      ready.fixture,
      ready.live_launch_allowed,
      ready.prototype_scenarios_available,
    )
    assert.equal(ready.fixture, true)
    const paths = await get('/workflows?name=project_analysis&limit=20')
    if (!paths.length) {
      const first=await market((await get('/versions'))[0])
      assert(first.draft&&!first.forecast&&!first.cases)
      assert(!/NPV|XIRR/.test(await page.locator('.unified').innerText()))

      await page.getByLabel('Подтверждаю тестовую обработку').check()
      const wait = page.waitForResponse(
        (r) =>
          r.request().method() === 'POST' &&
          r.url().endsWith('/project-analysis'),
      )
      await click('Подготовить финансовую модель')
      assert.equal((await wait).status(), 201)
    }
    for (let i = 0; i < 100; i++) {
      const [job] = await get('/workflows?name=project_analysis&limit=20')
      const rep = await get('/workflows/project-analysis/' + job.id)
      if (i % 5 === 0) console.log(rep.state, rep.scenario_state)
      if (['PARTIAL', 'COMPLETED', 'SUCCEEDED', 'FAILED'].includes(rep.state)) {
        console.log(rep.state, rep.scenario_state, rep.scenario_error)
        break
      }
      await page.waitForTimeout(1200)
    }

    if (!paths.length) await panel.waitFor({ timeout: 30000 })
    else await open()
    const versions = await get('/versions')
    const before = await market(versions.find((v) => v.version_number === 2))
    await save(name + 'before', before)
    console.log(
      'advice',
      Object.keys(before.advice),
      before.insights.sections.map((s) => s[0]),
    )
    assert(
      before.fixture &&
        (n === 110
          ? !before.advice.clients
          : before.advice.clients.value === n),
    )
    if (versions.length === 2) {
      await tab(tabs[1])
      await panel.getByLabel('CAPEX на старте, ₽').fill('2400000')
      const wait = page.waitForResponse((r) => r.request().method() === 'PATCH')
      await click('Сохранить и пересчитать')
      console.log('save', (await wait).status())
      await panel
        .getByText(/версия 3/)
        .first()
        .waitFor()
    }
    const after = await market((await get('/versions'))[0])
    await save(name, after)
    assert.equal(after.number, 3)
    assert(before.proposed_staff.length>=2)
    assert.deepEqual(before.proposed_staff,after.proposed_staff)
    for(const c of after.forecast.plans[0].cases){
      assert(Math.abs(c.months[0].cash.payroll-c.investment.factor*after.proposed_staff.filter(t=>t.start===1).reduce((a,t)=>a+t.count*t.salary,0))<.01)
    }
    assert.equal(after.choice.finance.capex, 2400000)
    assert.deepEqual(
      before,
      await market(versions.find((v) => v.version_number === 2)),
    )
    for (const [i, c] of after.forecast.plans[0].cases.entries()) {
      const a = before.forecast.plans[0].cases[i]
      console.log(c.name, a.investment.npv, c.investment.npv)
      assert(c.investment.npv < a.investment.npv && c.months.length === 60)
    }
    for (const [i, title] of tabs.entries()) {
      await tab(title)
      assert((await panel.innerText()).includes('версия 3'))
      if (i < 6) assert(await panel.locator('svg[role=img]').count())
      if (i > 0 && i < 6)
        assert((await panel.locator('tbody tr').count()) >= 60)
      assert(
        !/A-03|A-10|Gateway|JSON|SF-1.0|ИФТП/.test(await panel.innerText()),
      )
    }
    await tab(tabs[0])
    for (const ext of ['XLSX', 'PDF', 'DOCX']) await dl(ext, name)
  }
  await click('Выйти')
  await page.getByRole('button', { name: 'Войти' }).waitFor()
  await login()
  await panel.waitFor()
  for (const [, name] of cases) {
    project = await readFile(root + name + '.id', 'utf8')
    await open()
    assert.deepEqual(
      await market((await get('/versions'))[0]),
      JSON.parse(await readFile(root + name + '.json')),
    )
    console.log(name, 'relogin OK')
  }
} catch (e) {
  console.log(e.stack.slice(0, 480))
  process.exitCode = 1
} finally {
  await browser.close()
}
