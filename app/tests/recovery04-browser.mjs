// Recheck the retained isolated fixture without submitting jobs, edits or chat messages.
import { strict as assert } from 'node:assert'
import { pathToFileURL } from 'node:url'
const { firefox } = await import(
  pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE)
)
const origin = 'http://127.0.0.1:13744'
const browser = await firefox.launch({
  executablePath: process.env.KONTUR_FIREFOX,
})
try {
  const page = await browser.newPage({
    storageState: process.env.KONTUR_TEST_STATE,
  })
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.route('**/*', (r) =>
    new URL(r.request().url()).origin === origin &&
    r.request().method() === 'GET'
      ? r.continue()
      : r.abort(),
  )
  const visit = async (id) => {
    assert.match(id, /^[a-f0-9-]{36}$/)
    await page.goto(origin + '/?project=' + id)
  }
  const click = (label) =>
    page.getByRole('button', { name: label, exact: true }).first().click()
  await visit(process.env.KONTUR_TEST_PROJECT)
  await click('Финансовая модель')
  await page.locator('.research-model').waitFor()
  for (const width of [1440, 1024, 390]) {
    await page.setViewportSize({ width, height: 930 })
    for (const label of [
      'Обзор',
      'Выручка и расходы',
      'ОФР и ОДДС',
      'План и CAPEX',
      'Команда и ФОТ',
      'Финансирование',
    ]) {
      await click(label)
      await page.waitForTimeout(140)
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
        label,
      )
      if (label === 'Выручка и расходы')
        assert.equal(await page.locator('.rm-scroll tbody tr').count(), 4)
      if (label === 'ОФР и ОДДС')
        assert.equal(await page.locator('.rm-scroll tbody tr').count(), 60)
    }
  }
  await click('Обзор')
  await page
    .getByText(/2.561.131/)
    .first()
    .waitFor()
  await click('AI-помощник')
  await page.getByText(/Подписка 19 000 ₽/).waitFor()
  await page
    .locator('main .product-select select')
    .first()
    .selectOption({ label: 'Версия 3' })
  await page.locator('textarea[name=question]').waitFor()
  await page.reload()
  await page.locator('textarea[name=question]').waitFor()
  assert.equal(await page.getByText('Откуда взялись цены?').count(), 0)
  await click('Финансовая модель')
  await page
    .getByText(/3.589.531/)
    .first()
    .waitFor()
  await visit(process.env.KONTUR_TEST_HISTORICAL)
  await click('Финансовая модель')
  await page.getByText(/SF-1.0 · исторический/).waitFor()
  assert.deepEqual(errors, [])
  console.log(
    'PASS Firefox: version scope, 4 offers, 60 months, 3 widths, history',
  )
} finally {
  await browser.close()
}
