import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const root = new URL(process.env.KONTUR_F16_URL)
assert.equal(root.hostname, '127.0.0.1')
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const fixture = JSON.parse(await readFile(process.env.KONTUR_F16_FIXTURE, 'utf8'))
const browser = await firefox.launch()
const page = await browser.newPage()
try {
  await page.goto(root.href)
  await page.getByLabel('Электронная почта').fill(fixture.email)
  await page.getByLabel('Пароль').fill(fixture.password)
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  await page.goto(new URL(`/?project=${fixture.project}`, root).href)
  await page.getByRole('button', { name: 'Экспорт', exact: true }).click()
  await page.getByLabel('Версия для экспорта').selectOption(fixture.version)
  await page.getByLabel('Расчёт и сценарий').selectOption(fixture.calculation)
  const ids = {}
  for (const kind of ['xlsx', 'docx', 'pptx']) {
    await page.getByLabel('Инвестиционная аналитика').selectOption(fixture.run)
    await page.getByLabel('Формат').selectOption(kind)
    const endpoint = `/api/v1/projects/${fixture.project}/exports`
    const submitted = page.waitForResponse(response => new URL(response.url()).pathname === endpoint
      && response.request().method() === 'POST')
    await page.getByRole('button', { name: 'Создать экспорт' }).click()
    const response = await submitted
    assert.equal(response.status(), 202)
    const job = await response.json()
    assert.equal(job.version_id, fixture.version)
    assert.equal(job.analysis_id, fixture.run)
    ids[kind] = job.id
    const downloadLink = page.locator(`a[href="${endpoint}/${job.id}/file"]`)
    await downloadLink.waitFor({ timeout: 55_000 })
    const arrived = page.waitForEvent('download')
    await downloadLink.click()
    const file = await arrived
    assert.equal(file.suggestedFilename(), `kontur-${job.id}.${kind}`)
    const filename = join(process.env.KONTUR_F16_FILES, `fixture.${kind}`)
    await file.saveAs(filename)
    const hash = createHash('sha256').update(await readFile(filename)).digest('hex')
    const status = await page.request.get(new URL(`${endpoint}/${job.id}`, root).href)
    assert.equal((await status.json()).sha256, hash)
  }
  console.log(JSON.stringify({ result: 'PASS', project: fixture.project, version: fixture.version,
    calculation: fixture.calculation, analysis: fixture.run, exports: ids }))
} catch (error) {
  console.error('Export UI states:', await page.locator('section').getByRole('status').allTextContents())
  console.error('Export UI alerts:', await page.getByRole('alert').allTextContents())
  throw error
} finally {
  await browser.close()
}
