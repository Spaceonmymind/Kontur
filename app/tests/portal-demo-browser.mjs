import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
async function auditAccessibility(page, label) {
  const module = process.env.KONTUR_F14_AXE_MODULE
  assert.ok(module, 'Set KONTUR_F14_AXE_MODULE to a local axe-core script')
  if (!(await page.evaluate(() => Boolean(window.axe)))) {
    await page.evaluate(await readFile(module, 'utf8'))
  }
  const violations = await page.evaluate(async () => (await window.axe.run({
    runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'],
  })).violations.map(item => ({ rule: item.id, targets: item.nodes.map(node => node.target) })))
  assert.deepEqual(violations, [], label)
  console.log(`axe-core PASS: ${label}`)
}

const origin = 'http://127.0.0.1:13421'
const state = process.env.KONTUR_DEMO_STATE
assert.ok(state)
const credentials = Object.fromEntries((await readFile(join(state, 'demo.env'), 'utf8')).trim()
  .split('\n').map(line => line.split('=')))
const seed = JSON.parse(await readFile(join(state, 'seed.json'), 'utf8'))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const requested = []
try {
  const page = await browser.newPage()
  page.on('request', request => requested.push(new URL(request.url()).origin))
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  async function login(email, password) {
    await page.goto(origin)
    await page.getByLabel('Электронная почта').fill(email)
    await page.getByLabel('Пароль').fill(password)
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  }
  await page.goto(origin)
  await auditAccessibility(page, 'Демо вход')
  await page.keyboard.press('Tab')
  assert.ok(await page.getByLabel('Электронная почта').evaluate(input => input === document.activeElement))
  await login('research-demo@example.test', credentials.DEMO_PASSWORD)
  await page.getByRole('button', { name: /Мастерская «Северный контур»/ }).click()
  await page.getByRole('heading', { name: /Проект: ДЕМО/ }).waitFor()
  const base = `${origin}/api/v1/projects/${seed.project}`
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'kontur_csrf').value
  const headers = { Origin: origin, 'X-CSRF-Token': csrf }
  const ordinary = await page.request.post(base + '/calculations', { headers, data: { version_id: seed.version } })
  assert.equal(ordinary.status(), 403)
  const analysis = await page.request.get(base + `/workflows/${seed.run}/investment`)
  const [record] = await analysis.json()
  assert.equal(record.production_approved, false)
  assert.ok(record.risks.length && record.recommendations.length)
  const approvalAudit = await page.request.get(base + `/workflows/${seed.approval}/audit`)
  assert.ok(JSON.stringify(await approvalAudit.json()).includes('HUMAN_DECISION'))
  await page.getByRole('button', { name: 'Экспорт', exact: true }).click()
  const out = join(state, 'office')
  await mkdir(out, { recursive: true, mode: 0o700 })
  for (const [kind, id] of Object.entries(seed.exports)) {
    const status = await page.request.get(base + `/exports/${id}`)
    const job = await status.json()
    assert.equal(job.state, 'READY')
    assert.equal(job.analysis_id, seed.run)
    const downloadLink = page.locator(`a[href="/api/v1/projects/${seed.project}/exports/${id}/file"]`)
    const download = page.waitForEvent('download')
    await downloadLink.click()
    const file = await download
    const path = join(out, `kontur-demo.${kind}`)
    await file.saveAs(path)
    assert.equal(createHash('sha256').update(await readFile(path)).digest('hex'), job.sha256)
  }
  await auditAccessibility(page, 'Демо экспорт')
  await page.getByRole('button', { name: 'История проекта' }).click()
  await page.getByRole('heading', { name: 'История проекта' }).waitFor()
  await page.setViewportSize({ width: 380, height: 850 })
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))
  await page.getByRole('button', { name: 'Выйти' }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  assert.equal((await page.request.get(base + '/exports')).status(), 401)
  await login('admin-demo@example.test', credentials.DEMO_ADMIN_PASSWORD)
  assert.equal((await page.request.get(base)).status(), 404)
  await page.getByRole('button', { name: 'Администрирование' }).click()
  await page.getByRole('cell', { name: 'PostgreSQL', exact: true }).waitFor()
  await auditAccessibility(page, 'Демо администрирование')
  await page.getByRole('button', { name: 'Выйти' }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  assert.deepEqual(errors, [])
  assert.ok(requested.every(value => value === origin))
  console.log('PASS Firefox demo owner, financial 403, analysis and approval, hashes, history, mobile, admin isolation, logout')
} finally {
  await browser.close()
}
