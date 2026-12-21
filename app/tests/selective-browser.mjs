// Requires an isolated test-only API with browser_mock_ai and an RQ MockTransport worker.
import {pathToFileURL} from 'node:url'
const {firefox}=await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
assert.equal(process.env.KONTUR_BROWSER_MOCK_AI,'true')
const dir=process.env.KONTUR_SELECTIVE_ARTIFACTS, cred=JSON.parse(readFileSync(dir+'/login.json'))
const b=await firefox.launch({headless:true,executablePath:process.env.KONTUR_FIREFOX})
const p=await b.newPage({viewport:{width:1440,height:960},acceptDownloads:true})
p.setDefaultTimeout(16000)
let controlled=false
p.on('response',async r=>{
  if(r.url().endsWith('/view')&&r.ok()){
    const data=await r.json().catch(()=>null)
    if(data?.plan) controlled=data.provider_path===true&&data.paid===false
  }
})
await p.route('**/*',route=>{
  const u=new URL(route.request().url())
  if(u.origin!=='http://127.0.0.1:13000' || (route.request().method()==='POST'&&
    /\/(prepare|extend|dialogue)$/.test(u.pathname)&&!controlled))return route.abort()
  return route.continue()
})
p.on('pageerror',e=>console.log(e.message.slice(0,200)))
p.on('response',r=>{if(r.status()>=400&&r.status()!=401)console.log(r.status(),r.url().split('/').at(-1))})
const button=name=>p.getByRole('button',{name,exact:true}).first()
const click=name=>button(name).click()
const snap=async n=>{await p.evaluate(()=>document.fonts.ready);await p.screenshot({path:dir+'/shots/'+n+'.png',fullPage:true}); console.log(n,await p.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth))}
const select=async(name,mode='selective')=>{
 controlled=false
 await click('Новый проект')
 await p.locator('[name=projectName]').fill(name)
 await p.locator('textarea[name=description]').fill('Платформа обогащения данных для аналитических команд. Подписка на сервис и оплата запросов к API.')
 await p.getByLabel('Режим анализа').selectOption(mode)
 if(mode==='selective'){
   await p.getByLabel('Капитальные затраты').check()
   await p.getByLabel('Операционные расходы').check()
   await p.locator('.scope-picker strong').getByText('4',{exact:true}).or(p.locator('.scope-picker strong').filter({hasText:'4'})).first().waitFor()
   await p.locator('button:enabled').filter({hasText:'Создать проект'}).waitFor();await snap('01-selection')
 }
 await click('Создать проект')
 await click('AI-анализ')
 await click('Запустить AI-анализ')
 await p.getByText('Анализ завершён',{exact:true}).waitFor({timeout:60000})
}
try{
 await p.goto('http://127.0.0.1:13000')
 await p.locator('[type=email]').fill(cred.email)
 await p.locator('[type=password]').fill(cred.password)
 await click('Войти')
 await select('План команды')
 await snap('02-complete')
 await click('Финансовая модель')
 await p.getByText('Команда и выплаты',{exact:true}).waitFor()
 await snap('03-sections')
 for(const kind of ['XLSX','PDF','DOCX']){
   const dl=p.waitForEvent('download',{timeout:30000})
   await click(kind)
   await (await dl).saveAs(dir+'/shots/sections.'+kind.toLowerCase())
 }
 await click('Параметры разделов')
 await p.locator('.research-model details.panel').first().waitFor()
 await snap('04-parameters')
 await click('AI-анализ')
 await click('Расширить анализ')
 await p.locator('.scope-expand').getByLabel('Монетизация').check()
 await click('Проверить состав')
 await p.getByText(/Дополнительных AI-этапов 2/).waitFor()
 await snap('05-extend')
 await p.getByLabel('Подтверждаю запуск дополнительных этапов.').check()
 await click('Запустить дополнительные этапы')
 await p.getByText(/Готово 7 из 7/).waitFor({timeout:60000})
 await p.reload()
 await click('Проекты')
 await select('Экспресс-оценка','express')
 await click('Финансовая модель')
 await p.getByText('Договорный прогноз · Базовый',{exact:true}).waitFor()
 assert.equal(await p.getByText('Команда и выплаты',{exact:true}).count(),0)
 await snap('06-express')
 await click('AI-помощник')
 await p.locator('.rq-chat textarea').fill('Какие условия оплаты?')
 await p.locator('.rq-compose button:enabled').waitFor(); await p.locator('.rq-chat textarea').press('Enter')
 await p.locator('.rq-answer').getByText(/Русский язык/).first().waitFor()
 await click('Проекты')
 await p.locator('.product-card').filter({hasText:'План команды'}).first().click()
 await click('AI-анализ')
 await p.getByText(/Готово 7 из 7/).waitFor()
 await p.setViewportSize({width:390,height:844})
 await snap('07-mobile')
 console.log("FIREFOX OK")
} catch(e){console.log(e.message.slice(0,450));await snap('failure');process.exitCode=1}finally{await b.close()}
