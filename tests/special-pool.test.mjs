import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {cohort} from '../lib/special-pool.mjs';
import {installedModels} from '../lib/models.mjs';

test('the random control is a consecutive seed window with no pool filtering',async()=>{
  assert.deepEqual(await cohort(8100001,4,'random'),[8100001,8100002,8100003,8100004]);
  assert.deepEqual(await cohort(8100001,0,'sargon'),[]);
  await assert.rejects(cohort(0,1,'random'),/范围/);
  await assert.rejects(cohort(2147483647,2,'random'),/范围/);
  await assert.rejects(cohort(1,100001,'random'),/数量/);
  await assert.rejects(cohort(1,1,'constructor'),/未知/);
  await assert.rejects(cohort(1,3,'court',{check(){throw Error('pause');}}),/pause/);
});

const runtime=installedModels().includes('alpha_econ')&&
  existsSync(new URL('../.runtime/engine/server/match/Match.js',import.meta.url));
test('public cohorts retain seed order and require the actual key operators', {skip:!runtime},async()=>{
  const {scanner,openingAvailability}=await import('../lib/silver-openings.mjs');
  const scan=await scanner();
  const groups=[
    ['court',5100004,5100005],['pallas',5200001,5200001],
    ['sargon',5300009,5300010],['variety',5400030,5400031]
  ];
  for(const [arm,first,expected] of groups){
    assert.deepEqual(await cohort(first,1,arm),[expected]);
    const {pool,...details}=scan(expected,true,true);
    assert.deepEqual(await openingAvailability([expected]),[details]);
    if(arm==='court')assert.deepEqual(details.missing,[]);
    if(arm==='pallas'){
      assert.ok(pool.has('帕拉斯')&&pool.has('迷迭香'));
      assert.ok(!details.unavailable.includes('助力'));
    }
    if(arm==='sargon'){
      for(const n of ['佩佩','异客','鸿雪'])assert.ok(pool.has(n));
      assert.ok(!details.unavailable.includes('萨尔贡'));
    }
    if(arm==='sargon'||arm==='variety')assert.ok(details.unavailable.includes('莱塔尼亚'));
    if(arm==='variety')assert.ok(details.bans.includes('精准'));
  }
});
