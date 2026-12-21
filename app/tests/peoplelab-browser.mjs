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
try{
await login()
await click('Новый проект')
await page.locator('[name=projectName]').fill('PeopleLab · MockTransport '+Date.now())
await page.locator('textarea[name=description]').fill('Продукт: PeopleLab — B2B SaaS для управления персоналом. Разовая продажа третьей позиции оценивается в 900 ₽ за единицу.')
await click('Создать проект')
await page.waitForURL(/project=.+/)
project=new URL(page.url()).searchParams.get('project')
console.log(project)
await click('Подготовить финансовую модель с AI')
const urls=await page.locator('textarea[name=urls]').inputValue()
assert.equal(urls,'')
await page.getByRole('checkbox',{name:/Разрешаю платный анализ/}).check()
const started=page.waitForResponse(r=>r.url()===base()+'/workflows/project-analysis' && r.request().method()==='POST')
await click('Подготовить финансовую модель с AI')
const {id}=await (await started).json()
console.log(id)
for(let i=0;i<120;i++){
 const r=await get('/workflows/project-analysis/'+id)
 assert.equal(r.test_fixture,true)
 if(['SUCCEEDED','PARTIAL','FAILED','BLOCKED','CANCELLED'].includes(r.state)){
 console.log(r.state,r.research_state,r.review.status,r.scenario_state,r.investment_state,r.market_sources.length,r.scenario_batch?.applied_estimates)
 assert.equal(r.state,'SUCCEEDED')
 assert.equal(r.sections.commercial.reason,'EVIDENCE_FILTERED')
 assert.equal(r.sections.commercial.observations.some(item=>item.text==='Отбраковать'),false)
 assert.ok(r.market_sources.length)
 assert.equal(r.scenario_batch.scenarios.length,3)
 assert.equal(new Set(r.scenario_batch.scenarios.map(s=>s.metrics.NPV.value)).size,3)
 for(const s of r.scenario_batch.scenarios){
   assert.equal(s.state,'SUCCEEDED')
   const saved=await get('/calculations/experiments/'+s.id+'/saved')
   assert.equal(saved.provenance.input_origins['P-4-F40'].source,'ai_estimate')
 }
 assert.ok(r.investment.risks.length && r.investment.recommendations.length)
 assert.equal(r.scenario_batch.applied_estimates[0].value,900)
 assert.equal(r.review.conclusions.length,4)
 assert.equal(Object.keys(r.investment.interpretations).length,5)
 await page.getByText('Скачать PDF',{exact:true}).first().waitFor()
 const download=page.waitForEvent('download')
 await page.getByText('Скачать PDF',{exact:true}).first().click()
 await (await download).saveAs(process.env.KONTUR_TEST_PDF || '/tmp/peoplelab-report.pdf')
 break
 }
 await page.waitForTimeout(1400)
 assert.ok(i<119)
}
}finally{await browser.close()}
