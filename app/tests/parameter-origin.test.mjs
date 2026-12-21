import assert from 'node:assert/strict'
import { test } from 'node:test'
import { originOf } from '../src/lib/parameterOrigin.ts'

test('a default and a locked default are not user inputs',()=>{
 for(const item of [undefined,{source:'excel'},{source:'excel',locked:true}])assert.equal(originOf(item,false,true).group,'template')
 assert.equal(originOf(undefined,false,false).group,'unknown')
})
test('test estimates never become user or provider facts',()=>{
 for(const source of ['ai_estimate','confirmed_ai','scenario'])assert.equal(originOf({source},true,false).group,'test')
 assert.equal(originOf({source:'ai_estimate',test_fixture:true},false,false).group,'test')
})
test('user, confirmed, market and scenario origins are distinct',()=>{
 for(const source of ['manual','confirmed_ai'])assert.equal(originOf({source},false,true).group,'mine')
 assert.match(originOf({source:'ai_estimate',sources:[{kind:'research'}]},false,false).label,/Рыночный/)
 assert.equal(originOf({source:'scenario'},false,false).group,'scenario')
})
