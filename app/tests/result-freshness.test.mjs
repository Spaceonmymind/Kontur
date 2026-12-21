import { test } from 'node:test'
import assert from 'node:assert/strict'
import { outdated } from '../src/lib/resultFreshness.ts'

test('automatic scenario has no revision, compare the frozen inputs', () => {
  const result = {draft_revision:null, assumptions:{quantity:400, term:'annual'}}
  const draft = {revision:1, data:{term:'annual', quantity:400}}
  assert.equal(outdated(result, draft),false)
  for(const data of [{quantity:460,term:'annual'},{quantity:400},{...draft.data,extra:1}]){
    assert.equal(outdated(result,{...draft,data}),true)
  }
  assert.equal(outdated({...result,draft_revision:0},draft),true)
  assert.equal(outdated({...result,draft_revision:1},draft),false)
})
