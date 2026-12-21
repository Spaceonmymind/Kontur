import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import { execFileSync } from 'node:child_process'
execFileSync('docker',['--context','colima','exec','kontur_demo_f18_f3c80556966d-worker-1',
  'python','-c',`import os
assert os.environ['KONTUR_BROWSER_MOCK_AI']=='true'
assert os.environ['KONTUR_LIVE_AI_POLZA_KEY']=='local-mock-transport'
assert os.environ['KONTUR_TEST_ALL_INVESTORS']=='1'
assert b'browser-mock-worker' in open('/proc/1/cmdline','rb').read()`])
const config = Object.fromEntries((await readFile(process.env.HOME+'/.local/state/kontur-coffee-lab/demo.env','utf8')).trim().split('\n').map(l=>l.split('=')))
const { firefox } = await import(pathToFileURL(process.env.KONTUR_PLAYWRIGHT_MODULE))
const browser = await firefox.launch()
const page = await browser.newPage({extraHTTPHeaders:{'X-Kontur-Test-Fixture':'1'}})
const origin='http://127.0.0.1:13423'
let project=''
const base=()=>origin+'/api/v1/projects/'+project
const get=async path=>{const r=await page.request.get(base()+path);assert.equal(r.status(),200,path);return r.json()}
const click=name=>page.getByRole('button',{name,exact:true}).click()
page.setDefaultTimeout(18000)
await page.setViewportSize({width:1440,height:960})
page.on('pageerror',e=>console.log('pageerror',e.message))
page.on('dialog',d=>d.accept())
page.on('response',r=>{if(r.status()>=400)console.log(r.status(),r.url())})
async function login() {
 await page.goto(origin+'/?project='+project)
 await page.getByLabel('Электронная почта').fill('research-demo@example.test')
 await page.getByLabel('Пароль',{exact:true}).fill(config.DEMO_PASSWORD)
 await click('Войти')
}
import {writeFile} from 'node:fs/promises'
import {randomUUID} from 'node:crypto'
const dir=process.env.KONTUR_QUALITY_DIR+'/'
assert.ok(process.env.KONTUR_QUALITY_DIR)
const names=['Лицензии','Коробка','Два продукта','Убыток','Нет данных']
const i=Number(process.argv[2])
assert.ok(Number.isInteger(i) && i>=0 && i<=5)
const save=async(path,data)=>writeFile(dir+path+'.json',JSON.stringify(data))
const request=async(method,path,data)=>{
 const csrf=(await page.context().cookies()).find(i=>i.name==='kontur_csrf').value
 const r=await page.request.fetch(base()+path,{method,headers:{'X-CSRF-Token':decodeURIComponent(csrf),'Idempotency-Key':randomUUID(),Origin:origin},data})
 if(!r.ok())throw Error(path+' '+r.status()+' '+(await r.text()).slice(0,200))
 return r.json()
}
const nav=async name=>page.getByRole('navigation',{name:'Рабочая область проекта'}).getByRole('button',{name,exact:true}).click()
const results=async (v,tag)=>{
 await nav('Результат')
 await page.getByLabel('Версия результатов').selectOption(v)
 await page.getByRole('button',{name:'Excel · Базовый'}).waitFor({timeout:60000})
 const rows=await get('/calculations/experiments/three-scenarios?version_id='+v)
 assert.equal(rows.length,3)
 assert.equal(await page.getByLabel('Версия результатов').inputValue(),v)
 assert.ok(rows.every(r=>Object.keys(r.inputs).length===86 && !r.stale && r.metrics))
 if(tag==='0')assert.ok(rows.every(r=>r.inputs['P-4-D36']===460))
 await save(tag,rows)
 console.log(tag,v,rows.map(r=>[r.inputs['P-4-D36'],r.metrics.NPV.value]))
 for(const [j,s] of rows.entries()){
  const dl=page.waitForEvent('download')
  const req=page.waitForResponse(resp=>resp.url().endsWith(s.id)&&resp.url().includes('excel-model'))
  await click('Excel · '+s.name)
  assert.equal((await req).status(),200)
  await (await dl).saveAs(dir+tag+'-'+j+'.xlsx')
 }
 for(const ext of ['PDF','DOCX']){
  const dl=page.waitForEvent('download')
  await click('Скачать '+ext)
  await (await dl).saveAs(dir+tag+'.'+ext.toLowerCase())
 }
}
try{
project=''
await login()
if(i===5){
 await page.getByRole('button',{name:'Новый проект'}).waitFor()
 await outage(false)
 await outage(true)
}else{
if(!project){
 await click('Новый проект')
 await page.locator('[name=projectName]').fill('F-QUALITY · '+names[i]+' · '+Date.now())
 await page.locator('textarea[name=description]').fill('Тест B2B. '+['Защита данных. Разовая лицензия на устройство.','Коробочное ПО для разработки. Разовые продажи.','Два вида ПО для тестирования.','ИТ-система с отрицательной наценкой.','ИТ-продукт. Спрос неизвестен.'][i])
 await click('Создать проект')
 await page.waitForURL(/project=.+/)
 project=new URL(page.url()).searchParams.get('project')
 console.log('project',project)
 await save('id'+i,project)
}
await page.getByText('Мой IT-продукт',{exact:true}).first().waitFor()
assert.equal((await get('/workflows/assistant-readiness')).fixture,true)
assert.ok((await get('')).name.startsWith('F-QUALITY'))
let vs=await get('/versions')
const v=vs.at(-1)??await request('POST','/versions',{revision:(await get('')).revision})
console.log('version',v.id)
if(i===0){
{
await page.route('**/workflows/**',r=>{let q=r.request();return q.method()==='GET'||q.method()==='PUT'&&q.url().endsWith(v.id)||q.url().endsWith('assistant-start')&&q.postDataJSON().input_version===v.id?r.continue():r.abort()})
const view=async()=>{await page.reload();await click('Подготовить финансовую модель');await page.getByText("Уточнить исходные данные",{exact:true}).click()}
await view()
await page.getByLabel("Версия для анализа").selectOption(v.id)
await click("Запустить AI-помощника")
await page.getByText('Проверочный анализ с тестовым ответом.',{exact:true}).waitFor()
const form=page.locator('.product-questions')
let inputs=form.locator('input')
console.log('questions',await inputs.count())
for(const [i,s] of ['2','200','14','не знаю','бессрочная'].entries())await inputs.nth(i).fill(s)
await click('Сохранить ответы')
await form.getByText('Что изменится').waitFor()
console.log('revision1',await form.locator('p').allTextContents())
assert.equal((await get('/versions')).length,vs.length||1)
await inputs.nth(3).fill('250000')
await click('Сохранить ответы')
await form.getByText(/редакция ответов 2/).waitFor()
await view()
await form.getByText(/редакция ответов 2/).waitFor()
console.log('reload',await form.locator('p').allTextContents())
const req=page.waitForResponse(r=>r.url().endsWith('/automatic-scenarios'))
await click('Применить данные и пересчитать модель')
const resp=await req
console.log('calc',resp.status(),(await resp.text()).slice(0,240))
assert.equal(resp.status(),202)
const version=(await resp.json()).version_id
await page.getByText(/Модель пересчитана по сохранённым/).waitFor({timeout:60000})
await results(version,'initial')
}
{
await nav('Результат')
await click('Изменить исходные данные')
await page.locator('input[type=search]:visible').first().fill('начальные продажи')
const field=page.locator('input[name="P-4-D36"]')
await field.waitFor()
console.log('before',await field.inputValue())
assert.equal(Number(await field.inputValue()),400)
await field.fill('460')
const put=page.waitForResponse(r=>r.request().method()==='PUT'&&r.url().endsWith('/experiment-draft'))
await click('Сохранить изменения')
assert.equal((await put).status(),200)
await page.getByText('Сохранено',{exact:true}).first().waitFor()
const rec=page.waitForResponse(r=>r.url().endsWith('/automatic-scenarios'))
await click('Рассчитать финансовую модель')
const next=await rec
assert.equal(next.status(),202)
const id=(await next.json()).version_id
await save('manual',id)
const old=(await get('/versions')).find(item=>item.version_number===2)
const before=JSON.parse(await readFile(dir+'initial.json','utf8'))
const after=await get('/calculations/experiments/three-scenarios?version_id='+old.id)
const frozen=row=>[row.id,row.metrics,row.inputs]
assert.deepEqual(after.map(frozen),before.map(frozen))
assert.equal(after[1].stale,true)
await page.getByRole('button',{name:'Получить результат →'}).first().waitFor({timeout:60000})
}
const id=JSON.parse(await readFile(dir+'manual.json','utf8'))
await results(id,'0')
await page.reload()
await nav('Результат')
await page.getByRole('button',{name:'Excel · Базовый'}).waitFor()
await click('Выйти')
await page.getByLabel('Электронная почта').waitFor()
await login()
await nav('Результат')
await page.getByRole('button',{name:'Excel · Базовый'}).waitFor()
assert.equal(await page.getByLabel('Версия результатов').inputValue(),id)
console.log('relogin OK',(await get('/versions')).length)
}else{
const data=[{}, {'P-4-D36':650,'P-4-D39':.8},{'P-4-D36':800,'P-4-E36':45,'P-4-E40':22000},{'P-4-D36':350,'P-4-D39':-.6},{}][i]
const path='/calculations/experiment-draft'
const d=await get(path+'?version_id='+v.id)
if(!d.revision&&i!==4)await request('PUT',path,{version_id:v.id,revision:0,assumptions:data})
const updated=await get(path+'?version_id='+v.id)
const target=(await request('POST','/calculations/experiments/automatic-scenarios',{version_id:v.id,draft_revision:updated.revision,accepted:true})).version_id
await page.reload()
await results(target,String(i))
}
}
}finally{await browser.close()}

async function outage(cancel){
 if(cancel)await page.goto(origin)
 await click('Новый проект')
 await page.locator('[name=projectName]').fill('F-QUALITY · '+(cancel?'Отмена':'Отказ')+' · '+Date.now())
 await page.locator('textarea[name=description]').fill('Продукт CloudGuard — B2B SaaS для защиты облачных сред, подписка за организацию. Сбой автора.')
 await click('Создать проект')
 await page.waitForURL(/project=.+/)
 project=new URL(page.url()).searchParams.get('project')
 console.log(project)
 await click('Подготовить финансовую модель')
 assert.equal((await get('/workflows/assistant-readiness')).fixture,true)
 await page.getByRole('checkbox',{name:/Подтверждаю тестовую обработку/}).check()
 const started=page.waitForResponse(r=>r.url()===base()+'/workflows/project-analysis' && r.request().method()==='POST')
 await click('Подготовить финансовую модель')
 const {id}=await (await started).json()
 assert.ok(id)
 console.log(id)
 if(cancel)console.log(await request('POST','/workflows/'+id+'/cancel',{}))
 for(let i=0;i<120;i++){
 const report=()=>get('/workflows/project-analysis/'+id)
 const r=await report()
 assert.equal(r.test_fixture,true)
 if(['SUCCEEDED','PARTIAL','FAILED','BLOCKED','CANCELLED'].includes(r.state)){
 console.log(r.state,r.research_state,r.review.status,r.scenario_state,r.investment_state,r.market_sources.length,r.diagnostics.map(d=>[d.role,d.http]),r.scenario_batch?.scenarios.map(x=>x.metrics.NPV.value))
 await page.reload()
 await click('Подготовить финансовую модель')
 const history=page.getByLabel('История комплексного анализа')
 await history.selectOption(id)
 await page.getByText(cancel?'Анализ отменён':'Доступен частичный отчёт',{exact:true}).first().waitFor()
 const after=await report()
 assert.equal(after.state,r.state)
 assert.deepEqual(after.scenario_batch?.scenarios,r.scenario_batch?.scenarios)
 if(cancel)assert.equal(r.state,'CANCELLED')
 else{
 assert.equal(r.state,'PARTIAL')
 assert.equal(r.diagnostics.filter(d=>d.http==='503').length,1)
 assert.equal(r.scenario_batch.scenarios.length,3)
 }
 return
 }
 await page.waitForTimeout(1000)
 }
 throw Error('timeout')
}
