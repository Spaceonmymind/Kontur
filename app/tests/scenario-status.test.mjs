import test from 'node:test'
import assert from 'node:assert/strict'
import { progress, confidence, computed, unavailable } from '../src/lib/scenarioStatus.ts'
const row=(value,state='SUCCEEDED')=>({state,metrics:{NPV:{value}},assessment:{switches:3,warnings:[]}})
test('Only terminal results with numbers count, including zero and losses',()=>{
  const rows=[row(-10),row(0,'PARTIAL'),row(1,'PARTIAL')]
  assert.match(progress(rows),/3 из 3. Полностью — 1, частично — 2/)
  assert.equal(confidence(rows),'Предварительная оценка')
  assert.equal(unavailable(rows[1],'XIRR'),'Неоднозначен')
  assert.match(progress([rows[0],row(234,'WAITING'),row(null,'FAILED')]),/1 из 3/)
  assert.equal(computed(row(null,'PARTIAL')),false)
})
test('Inversion or unsupported demand requires review',()=>{
  assert.equal(confidence([row(2),row(1),row(3)]),'Требует пересмотра')
  const s=row(1)
  s.assessment.warnings.push('Цена')
  assert.equal(confidence([s,row(2),row(3)]),'Требует пересмотра')
})
