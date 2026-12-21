import {test} from 'node:test'
import assert from 'node:assert/strict'
import {customerText} from '../src/lib/customerText.ts'

test('historical AI summaries are safe for the shared web and export presentation',()=>{
  const text=customerText('A-06 F-18 ИФТП prototype / IFTP baseline Financial Engine MockTransport Polza.ai Gateway Orchestrator SHA-256 JSON Schema P-4-D36 D36 прототипа PARTIAL UNKNOWN BLOCKED SUCCEEDED 943462a2-ba48-4731-92c5-133936fceab3')
  assert.doesNotMatch(text,/A-06|F-18|прототип|ИФТП|IFTP|Engine|MockTransport|Polza|Gateway|Orchestrator|SHA|JSON|D36|UNKNOWN|BLOCKED|SUCCEEDED|PARTIAL|943462a2/i)
})
test('preserve business identifiers, important caveats and financial values',()=>{
  const text='B2B SaaS, S3, Q1. NPV −350 000 ₽, XIRR 12,5%. Предварительная оценка.'
  assert.equal(customerText(text),text)
})
