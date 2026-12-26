import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { Worker } from 'node:worker_threads';
import { version } from '../lib/study.mjs';

const skip = !existsSync(new URL('../.runtime/engine/tools/versions/runtime.mjs',import.meta.url));
async function play(level, seed, id, target='total') {
  const config = {level,seed,target,choices:[id],count:1,check:0,goal:200};
  const worker = new Worker(new URL('../lib/worker.mjs',import.meta.url), {workerData:{version, config}});
  const rows = [];
  await new Promise((resolve,reject)=>{
    worker.on('message',msg=>{ if (msg.row) rows.push(msg.row); });
    worker.on('error',reject);
    worker.on('exit',code=>code ? reject(Error('worker exited '+code)) : resolve());
  });
  assert.equal(rows.length,1);
  const row=rows[0];
  for (const {before} of row.rounds) {
    assert.ok(before.hp>0 && before.shop>=1);
    assert.ok(before.units.length>0);
    assert.equal(before.layers,target==='total'
      ? Object.values(before.bonds).reduce((s,n)=>s+n,0) : before.bonds[target] ?? 0);
  }
  return row;
}

test('ordinary loss retains board before elimination and zero layers on settlement', {skip, timeout:45000}, async()=>{
  const row=await play(20,1701,'band_bonus');
  const final=row.rounds.at(-1);
  assert.equal(row.win,false);
  assert.equal(row.lossRound,8);
  assert.equal(final.round,row.lossRound);
  assert.equal(final.layers,0);
  assert.equal(final.hp,0);
  assert.ok(final.before.layers>0);
});

test('final assault loss is round 14 even when the board survives', {skip, timeout:45000}, async()=>{
  const row=await play(20,1702,'band_limit');
  assert.equal(row.win,false);
  assert.equal(row.passed,13);
  assert.equal(row.lossRound,14);
  assert.equal(row.rounds.at(-1).round,14);
});

test('a lost hidden battle still counts as a main win and retains both boss snapshots', {skip, timeout:45000}, async()=>{
  const row=await play(5,313,'band_bonus','叙拉古');
  assert.equal(row.win,true);
  assert.equal(row.hiddenReached,true);
  assert.equal(row.hiddenCleared,false);
  assert.equal(row.lossRound,null);
  assert.deepEqual(row.rounds.slice(-2).map(r=>r.round),[14,15]);
});
