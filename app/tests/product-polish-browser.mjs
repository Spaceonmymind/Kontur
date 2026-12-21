import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'

const credentials = Object.fromEntries((await readFile(process.env.KONTUR_COFFEE_STATE + '/demo.env', 'utf8'))
  .trim().split('\n').map(line => line.split('=')))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const page = await browser.newPage()
const origin = 'http://127.0.0.1:13423'
const title = ('Проверка длинного имени проекта и поведения интерфейса ').repeat(3).trim()
const errors = []
page.on('pageerror', error => errors.push(error.message))
const click = name => page.getByRole('button', { name, exact: true }).click()
const nav = page.getByRole('navigation', { name: 'Рабочая область проекта' })
const finance = page.getByRole('navigation', { name: 'Разделы финансовой модели' })
const widths = [1440, 1024, 390]
async function fits(width, context) {
  const size = await page.evaluate(() => [document.documentElement.clientWidth, document.documentElement.scrollWidth])
  assert.ok(size[1] <= size[0] + 1, `${context} at ${width}: ${size}`)
}
async function focusVisible(locator) {
  assert.equal(await locator.evaluate(el => el.matches(':focus-visible') && getComputedStyle(el).outlineStyle !== 'none'), true)
}
try {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(origin)
    await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
    await fits(width, 'Вход')
  }
  await page.keyboard.press('Tab')
  await focusVisible(page.getByLabel('Электронная почта'))
  await page.getByLabel('Электронная почта').fill('research-demo@example.test')
  await page.getByLabel('Пароль').fill(credentials.DEMO_PASSWORD)
  await click('Показать символы')
  assert.equal(await page.getByLabel('Пароль', { exact: true }).getAttribute('type'), 'text')
  await click('Скрыть символы')
  await click('Войти')
  await page.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 })
    await fits(width, 'Каталог')
    await click('Новый проект')
    await page.getByRole('heading', { name: 'Новый проект' }).waitFor()
    await fits(width, 'Создание')
    if (width !== 390) await click('Все проекты')
  }
  await page.getByLabel('Название нового проекта').fill(title)
  await page.getByLabel('Описание бизнеса').fill('Синтетическое описание B2B SaaS для проверки оформления.')
  await click('Создать проект')
  await page.getByRole('heading', { name: title, exact: true }).waitFor()
  await fits(390, 'Длинное имя')
  await click('Параметры проекта')
  await page.getByRole('heading', { name: 'Проект: ' + title }).waitFor()
  await click('Создать версию')
  const view = page.getByRole('button', { name: 'Просмотреть', exact: true }).first()
  await view.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog')
  await dialog.waitFor()
  await page.keyboard.press('Tab')
  assert.ok(await dialog.evaluate(el => el.contains(document.activeElement)))
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'hidden' })
  assert.ok(await view.evaluate(el => el === document.activeElement))
  await click('К рабочей области')
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 })
    for (const section of ['Обзор проекта', 'AI-помощник', 'Параметры бизнеса', 'Финансовая модель', 'Документы и отчёты']) {
      await nav.getByRole('button', { name: section, exact: true }).click()
      await page.getByRole('main').filter({ visible: true }).getByRole('heading', { level: 1 }).waitFor()
      await fits(width, section)
      if (process.env.KONTUR_UI_SCREENSHOTS && section === 'AI-помощник') {
        await page.screenshot({ path: `${process.env.KONTUR_UI_SCREENSHOTS}/ai-${width}.png` })
      }
      if (section === 'Финансовая модель') {
        for (const sub of ['Обзор', 'План и CAPEX', 'Команда и ФОТ', 'Выручка и расходы', 'Финансирование', 'ОФР и ОДДС', 'ИИ-исследование']) {
          await finance.getByRole('button', { name: sub, exact: true }).click()
          await fits(width, sub)
        }
      }
    }
  }
  await nav.getByRole('button', { name: 'Параметры бизнеса', exact: true }).click()
  const month = page.locator('input[name="launch_month"]')
  await month.fill('37')
  await click('Сохранить изменения')
  await page.getByRole('alert').getByText(/Проверьте поле/).waitFor()
  assert.equal(await month.getAttribute('aria-invalid'), 'true')
  await month.fill('3')
  await click('Сохранить изменения')
  await page.getByText('Сохранено', { exact: true }).waitFor()
  await page.reload()
  await nav.getByRole('button', { name: 'Параметры бизнеса', exact: true }).click()
  assert.equal(await month.inputValue(), '3')
  const scenario = page.getByLabel('Сценарий учебного расчёта')
  await page.getByLabel('Версия для учебного расчёта').focus()
  await page.keyboard.press('Tab')
  await focusVisible(scenario)
  assert.deepEqual(errors, [])
  console.log('PASS Firefox: screens at 1440/1024/390, keyboard focus, password toggle, modal, long name, field errors and saved inputs')
} finally {
  await browser.close()
}
