import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'

const root = new URL(process.env.KONTUR_F15_URL)
assert.equal(root.hostname, '127.0.0.1')
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const admin = JSON.parse(await readFile(process.env.KONTUR_F15_ADMIN, 'utf8'))
const browser = await firefox.launch()
const user = { email: `f15-${randomUUID()}@example.test`, password: randomUUID() + randomUUID() }
async function saveVersion(page, title, payload) {
  const panel = page.locator('details').filter({ has: page.getByText(title, { exact: true }) })
  await panel.getByText(title, { exact: true }).click()
  await panel.getByLabel('Конфигурация JSON').fill(JSON.stringify(payload))
  page.once('dialog', dialog => dialog.accept())
  await panel.getByRole('button', { name: 'Сохранить версию' }).click()
  await panel.getByRole('status').filter({ hasText: 'Изменение подтверждено сервером.' }).waitFor()
}

try {
  const ordinary = await browser.newPage()
  await ordinary.goto(root.href)
  await ordinary.getByRole('button', { name: 'Регистрация', exact: true }).click()
  await ordinary.getByLabel('Электронная почта').fill(user.email)
  await ordinary.getByLabel('Пароль').fill(user.password)
  await ordinary.getByRole('button', { name: 'Зарегистрироваться' }).click()
  await ordinary.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  assert.equal(await ordinary.getByRole('button', { name: 'Администрирование' }).count(), 0)
  assert.equal((await ordinary.request.get(new URL('/api/v1/admin/operations', root).href)).status(), 403)
  await ordinary.getByLabel('Название нового проекта').fill('Синтетический закрытый проект')
  await ordinary.getByRole('button', { name: 'Создать проект' }).click()
  await ordinary.getByRole('heading', { name: 'Проект: Синтетический закрытый проект' }).waitFor()
  const project = new URL(ordinary.url()).searchParams.get('project')
  await ordinary.getByLabel('Файлы').setInputFiles({
    name: 'f15-synthetic.txt', mimeType: 'text/plain', buffer: Buffer.from('Закрытый тестовый материал F-15.'),
  })
  await ordinary.getByRole('button', { name: /Загрузить документы/ }).click()
  await ordinary.getByRole('button', { name: /f15-synthetic.txt.*Обработан/ }).waitFor({ timeout: 45_000 })

  const page = await browser.newPage()
  await page.goto(root.href)
  await page.getByLabel('Электронная почта').fill(admin.email)
  await page.getByLabel('Пароль').fill(admin.password)
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  await page.getByRole('button', { name: 'Администрирование' }).click()
  await page.getByRole('heading', { name: 'Администрирование' }).waitFor()
  assert.equal((await page.request.get(new URL(`/api/v1/projects/${project}/documents`, root).href)).status(), 404)
  await page.getByRole('cell', { name: 'PostgreSQL', exact: true }).waitFor()
  const overview = page.getByRole('button', { name: 'Обзор системы', exact: true })
  const users = page.getByRole('button', { name: 'Пользователи', exact: true })
  await overview.focus()
  await page.keyboard.press('Tab')
  assert.ok(await users.evaluate(node => node === document.activeElement))
  await page.keyboard.press('Enter')
  await page.getByRole('heading', { name: 'Пользователи', exact: true }).waitFor()

  await page.getByLabel('Поиск по email').fill(user.email)
  await page.getByRole('button', { name: 'Применить фильтры' }).click()
  const account = page.getByRole('row').filter({ hasText: user.email })
  await account.getByRole('cell', { name: 'Активен', exact: true }).waitFor()
  page.once('dialog', dialog => dialog.accept())
  await account.getByRole('button', { name: 'Заблокировать', exact: true }).click()
  await account.getByRole('cell', { name: 'Заблокирован', exact: true }).waitFor()
  assert.equal((await ordinary.request.get(new URL('/api/v1/users/me', root).href)).status(), 401)
  page.once('dialog', dialog => dialog.accept())
  await account.getByRole('button', { name: 'Разблокировать', exact: true }).click()
  await account.getByRole('cell', { name: 'Активен', exact: true }).waitFor()
  await ordinary.reload()
  await ordinary.getByLabel('Электронная почта').fill(user.email)
  await ordinary.getByLabel('Пароль').fill(user.password)
  await ordinary.getByRole('button', { name: 'Войти', exact: true }).click()
  await ordinary.getByRole('heading', { name: 'Мои проекты' }).waitFor()
  page.once('dialog', dialog => dialog.accept())
  const revoked = page.waitForResponse(response => response.url().endsWith('/revoke-sessions'))
  await account.getByRole('button', { name: 'Отозвать сессии', exact: true }).click()
  assert.equal((await revoked).status(), 204)
  assert.equal((await ordinary.request.get(new URL('/api/v1/users/me', root).href)).status(), 401)

  await page.getByRole('button', { name: 'Журналы и аудит' }).click()
  await page.getByLabel('Действие', { exact: true }).fill('admin.user_blocked')
  await page.getByRole('button', { name: 'Применить фильтры' }).click()
  const event = page.getByRole('row').filter({ hasText: 'admin.user_blocked' }).first()
  await event.getByText('Подробности', { exact: true }).click()
  await event.getByText('ID события', { exact: true }).waitFor()

  await page.getByRole('button', { name: 'AI-модели и маршрутизация' }).click()
  await page.getByRole('heading', { name: 'Снимки моделей и маршрутов' }).waitFor()
  const catalog = `f15-${randomUUID()}`
  const model = 'f15/synthetic-test'
  await saveVersion(page, 'Добавить снимок каталога', { name: catalog, models: [
    { id: model, endpoints: ['/api/v1/chat/completions'], providers: [
      { name: 'mock', context_length: 2000, pricing: { currency: 'RUB', prompt_per_million: '1', completion_per_million: '1' } },
    ] },
  ] })
  await page.getByRole('cell', { name: catalog, exact: true }).waitFor()
  await page.getByRole('button', { name: 'Промпты и агентные роли' }).click()
  await page.getByRole('cell', { name: 'A-24', exact: true }).waitFor()
  assert.equal(await page.getByRole('row').filter({ has: page.getByRole('cell', { name: /^A-\d\d$/ }) }).count(), 24)
  await page.getByLabel('Роль для настройки').selectOption('A-06')
  await saveVersion(page, 'Создать версию политики роли', { model, provider: 'mock', catalog_version: catalog })
  const prompt = `f15-prompt-${randomUUID()}`
  await saveVersion(page, 'Создать версию промпта', { id: prompt, version: '1', role: 'A-06',
    purpose: 'Синтетическая проверка', system: 'Синтетическая инструкция', inputs: {} })
  await page.getByRole('cell', { name: prompt, exact: true }).waitFor()
  await page.getByRole('button', { name: 'Лимиты и бюджеты' }).click()
  await page.getByText('3 · удержано 7.10731973952 ₽', { exact: true }).waitFor()
  const budgetForm = page.locator('details').filter({ has: page.getByText('Установить лимит', { exact: true }) })
  await budgetForm.getByText('Установить лимит', { exact: true }).click()
  await budgetForm.getByLabel('Лимит, ₽').fill('0.123456789012')
  page.once('dialog', dialog => dialog.accept())
  await budgetForm.getByRole('button', { name: 'Сохранить версию' }).click()
  await budgetForm.getByRole('status').filter({ hasText: 'Изменение подтверждено сервером.' }).waitFor()
  await page.getByRole('cell', { name: 'system/all', exact: true }).first().waitFor()
  await budgetForm.getByLabel('Лимит, ₽').fill('99')
  page.once('dialog', dialog => dialog.accept())
  await budgetForm.getByRole('button', { name: 'Сохранить версию' }).click()
  await budgetForm.getByRole('alert').getByText(/Сервер отклонил введённые данные/).waitFor()

  await page.getByRole('button', { name: 'Очереди и задания' }).click()
  await page.getByRole('cell', { name: 'kontur-documents', exact: true }).waitFor()
  const operations = await page.request.get(new URL('/api/v1/admin/operations', root).href)
  assert.ok((await operations.json()).queues.some(queue => queue.name === 'kontur-documents' && queue.workers > 0))

  await page.getByRole('cell', { name: 'PROCESSED', exact: true }).first().waitFor()
  await page.getByRole('button', { name: 'Выйти' }).click()
  await page.getByRole('heading', { name: 'Вход в систему' }).waitFor()
  assert.equal((await page.request.get(new URL('/api/v1/admin/operations', root).href)).status(), 401)
  console.log('F-15 Firefox PASS: platform admin, user denial, private documents, block/session, audit, AI, UNKNOWN, RQ, logout')
} finally {
  await browser.close()
}
