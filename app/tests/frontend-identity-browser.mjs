// Run against app/dist only. No backend, sessions, provider or outbound requests.
import assert from 'node:assert/strict'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
const pw = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const dist = fileURLToPath(new URL('../dist/', import.meta.url))
const origin = 'http://127.0.0.1:13423'
const first = '11111111-1111-4111-8111-111111111111'
const second = '22222222-2222-4222-8222-222222222222'
const reconnect = 'Связь с сервером потеряна. Восстанавливаем соединение'

function simulate({ first, second }) {
  const projects = [first, second].map((id, i) => ({
    id, name: i ? 'Beta' : 'Alpha', description: 'IT', revision: 1, updated_at: '2026-01-10',
  }))
  const s = window.probe = { count: 0, mode: 'active', run: 'one', clock: 0, writes: [], legacy: false }
  sessionStorage.setItem('section:' + first, 'research')
  sessionStorage.setItem('section:' + second, 'research')
  new MutationObserver(() => {
    if (document.querySelector('.product-content h1')?.textContent === 'Подготовка данных') s.legacy = true
  }).observe(document, { subtree: true, childList: true })

  // Drive the real poll callback, advancing monotonic time independently of wall time.
  const timer = window.setTimeout.bind(window)
  const cancel = window.clearTimeout.bind(window)
  Object.defineProperty(performance, 'now', { value: () => s.clock })
  window.setTimeout = (fn, delay, ...args) => {
    if (![700, 1000, 2000, 4000, 8000, 15000].includes(delay)) return timer(fn, delay, ...args)
    if (s.next) throw Error('concurrent polling')
    s.delay = delay
    s.next = fn
    return -1
  }
  window.clearTimeout = id => { if (id === -1) s.next = null; else cancel(id) }
  s.tick = async (ms = s.delay) => {
    const next = s.next
    s.next = null
    s.clock += ms
    await next()
  }
  window.fetch = async (input, options) => {
    const path = new URL(input, location.href).pathname.slice('/api/v1'.length)
    if (options.method !== 'GET') {
      s.writes.push(path)
      if (options.method === 'PATCH' && path === '/projects/' + first) {
        s.version = 'v3'
        s.mode = 503
        return Response.json({})
      }
      if (path === '/auth/logout') return new Response(null, {status:204})
      throw Error('unexpected write')
    }
    const p = projects.find(x => path.startsWith('/projects/' + x.id))
    if (path === '/users/me') return Response.json({ role:'USER', email:'test@example.test' })
    if (path === '/projects') return Response.json({items:projects})
    if (!p) throw Error(path)
    const v = p.id === first ? s.version || 'v1' : 'v2'
    if (path.endsWith('/' + p.id)) return Response.json(p)
    if (path.endsWith('/scenarios')) return Response.json([])
    if (path.endsWith('/versions')) return Response.json([{id:v,version_number:1}])
    if (path.endsWith('/versions/' + v)) return Response.json({scenarios:[]})
    if (path.endsWith('/market')) return Response.json({})
    if (!path.endsWith('/workflows/model/' + v + '/view')) throw Error(path)
    s.count++
    if (s.mode === 'offline') throw TypeError('network')
    if (s.mode === 'empty') return Response.json({})
    if (s.mode === 'malformed') return new Response('{')
    if (typeof s.mode === 'number') return new Response(null, {status:s.mode})
    if (s.mode === 'held' && p.id === first) await new Promise(resolve => { s.release = resolve })
    const done = s.mode === 'done'
    return Response.json({
      lab:true, proposals:{}, opinions:{'A-01':'Готовый результат'}, pins:[], messages:[], id:p.id + s.run, version:v, latest:true, market:p.name + '-' + s.run + '-' + v, models:[{name:'Пессимистичный'},{name:'Базовый'},{name:'Оптимистичный'}],
      progress:{state:done?'SUCCEEDED':'RUNNING',duration_s:s.count,total:2,completed:done?2:1,scenarios:[],
        steps:[{name:'A-01',state:'SUCCEEDED'},{name:'A-03',state:done?'SUCCEEDED':'RUNNING'}],
        layers:[['A-01','A-03']], missing:[]},
    })
  }
}

async function run(engine) {
  const executablePath = process.env['KONTUR_' + engine.toUpperCase()]
  const browser = await pw[engine].launch({executablePath})
  try {
    const page = await browser.newPage({serviceWorkers:'block'})
    page.setDefaultTimeout(7500)
    const faults = [], writes = []
    page.on('pageerror', e => { faults.push(e.message); console.error(e.message.slice(0,160)) })
    page.on('request', r => { if (r.method() !== 'GET') writes.push(r.method()) })
    await page.route('**/*', route => {
      const u = new URL(route.request().url())
      const file = resolve(dist, u.pathname === '/' ? 'index.html' : u.pathname.slice(1))
      if (u.origin !== origin || !file.startsWith(dist) || u.pathname.startsWith('/api/')) return route.abort()
      return route.fulfill({ path: file })
    })
    await page.addInitScript(simulate, {first,second})
    const button = name => page.getByRole('button',{name,exact:true}).first()
    const status = page.locator('.rm-title')
    const notice = page.getByText(reconnect,{exact:true})
    const verify = async () => {
      assert.deepEqual(await page.evaluate(()=>[probe.legacy,probe.writes]), [false,[]])
      assert.deepEqual(faults,[])
      assert.deepEqual(writes,[])
    }
    const tick = mode => page.evaluate(async m => { probe.mode=m; await probe.tick() }, mode)
    const start = async () => {
      await page.goto(origin+'/?project='+first)
      await status.waitFor()
      assert.equal(await page.locator('.ar-card').count(),2)
    }
    await start()
    for (const n of [731,732,733,4286,5000]) {
      await page.evaluate(async n => {
        while(probe.count < n) {
          if (probe.delay !== 700) throw Error('poll cadence changed')
          await probe.tick(probe.count === 4285 ? 1200 : 700)
        }
      },n)
      await page.getByText('Идёт анализ · '+n+' с',{exact:true}).waitFor()
      const elapsed = await page.evaluate(()=>probe.clock)
      if(n===4286)assert.equal(elapsed,3000000)
      await verify()
      console.log(engine,n,'GET',elapsed,'ms')
    }
    await page.evaluate(()=>probe.tick(3660000-probe.clock))
    await button('Обновить статус').waitFor()
    assert.equal(await page.evaluate(()=>!!probe.next),false)
    await button('Обновить статус').click()
    await page.waitForFunction(()=>!!probe.next)
    for (const [mode,delay] of [[502,1000],[503,2000],['offline',4000],['malformed',8000],['empty',15000],[503,15000]]) {
      await tick(mode)
      await notice.waitFor()
      assert.equal(await page.evaluate(()=>probe.delay),delay)
      assert.equal(await page.locator('.ar-card').count(),2)
      assert.match(await status.innerText(),/5002 с/)
    }
    await tick('active')
    await notice.waitFor({state:'hidden'})
    assert.equal(await page.evaluate(()=>probe.delay),700)
    await tick('offline')
    await notice.waitFor()
    assert.equal(await page.evaluate(()=>probe.delay),1000)
    await tick('done')
    await page.getByText('Анализ завершён',{exact:true}).waitFor()
    assert.equal(await page.evaluate(()=>!!probe.next),false)
    await verify()
    console.log(engine,'recovery, completion PASS')
    await page.reload()
    await status.waitFor()
    await page.evaluate(()=>{probe.run='two'})
    await tick('active')
    await page.getByText(/Alpha-two/).waitFor()
    assert.equal(await page.getByText(/Alpha-one/).count(),0)
    await page.evaluate(()=>{probe.mode='held'; void probe.tick()})
    await button('Проекты').click()
    await page.locator('.product-card').filter({hasText:'Beta'}).click()
    await page.waitForFunction(()=>location.search.includes('22222222'))
    await page.evaluate(()=>{probe.mode='active';probe.release()})
    await page.getByText(/Beta-two/).waitFor()
    assert.equal(await page.getByText(/Alpha-/).count(),0)
    await verify()
    await start()
    await page.evaluate(()=>{probe.mode='held'; void probe.tick()})
    await button('Параметры проекта').click()
    await button('Сохранить изменения').click()
    await page.getByText('Сохранено',{exact:true}).waitFor()
    await button('К рабочей области').click()
    await notice.waitFor()
    await page.evaluate(()=>probe.release())
    assert.equal(await page.locator('.ar-card').count(),0)
    await tick('active')
    await page.getByText(/Alpha-one-v3/).waitFor()
    assert.equal(await page.getByText(/Alpha-one-v1/).count(),0)
    assert.deepEqual(await page.evaluate(()=>[probe.legacy,probe.writes]),[false,['/projects/'+first]])
    console.log(engine,'version isolation PASS')
    for (const code of [403,404,401]) {
      await start()
      await tick(code)
      await status.waitFor({state:'hidden'})
      if (code===401) await button('Войти').waitFor()
      else await page.locator('[role=alert]').first().waitFor()
      assert.equal(await page.evaluate(()=>!!probe.next),false)
      await verify()
    }
    await start()
    await button('Выйти').click()
    await button('Войти').waitFor()
    assert.deepEqual(await page.evaluate(()=>[!!probe.next,probe.writes,probe.legacy]),[false,['/auth/logout'],false])
    assert.deepEqual(faults,[])
    assert.deepEqual(writes,[])
    console.log(engine,'reload, isolation, access, logout PASS')
  } finally { await browser.close() }
}
for(const engine of process.argv.slice(2).length ? process.argv.slice(2) : ['chromium','firefox','webkit']) await run(engine)
