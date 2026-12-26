// Small paired experiment on the same Stronghold-Protocol engine as the web UI.
// No client, device, downloaded source, weights or default strategy is modified.
import { isMainThread } from 'node:worker_threads';
import { mkdirSync, writeFileSync, renameSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { runBatch, playBatch, config, goal } from '../lib/alpha-batch.mjs';
import { goalStats } from '../lib/bond-goal.mjs';
import { version } from '../lib/study.mjs';
import assert from 'node:assert/strict';

async function compare(seed, play) {
  const { reserveChoice } = await import('../lib/bond-reserve.mjs');
  const events = [];
  const baseline = await play('baseline', (m,ps,cands,logits,a) => a);
  const reserve = await play('reserve', (m,ps,cands,logits,a) =>
    m.round === 15 ? reserveChoice(ps,cands,logits,a,goal.floor,events) : a);
  assert.deepEqual(baseline.rounds.slice(0,14),reserve.rounds.slice(0,14),'干预前局面不一致');
  if (!events.length) assert.deepEqual(baseline.rounds,reserve.rounds,'无干预时复现不一致');
  return {seed,baseline,reserve,events};
}

async function main() {
  const {values} = parseArgs({options:{
    seed:{type:'string',default:'43101'}, count:{type:'string',default:'16'},
    workers:{type:'string',default:'4'}, diagnostic:{type:'boolean'}
  }});
  const seed=Number(values.seed), count=Number(values.count), workers=Number(values.workers);
  if (!Number.isInteger(seed) || seed<17001 || seed>1e9 ||
      !Number.isInteger(count) || count<1 || count>128 ||
      !Number.isInteger(workers) || workers<1 || workers>8) throw Error('需要种子 17001–10亿，局数 1–128，并发 1–8');
  // These four known misses are only for diagnosing the intervention.
  const seeds = values.diagnostic ? [9311,9313,9340,9359] : Array.from({length:count},(_,i)=>seed+i);
  const dir = new URL('../runs/bond-compare/',import.meta.url);
  mkdirSync(dir,{recursive:true});
  const name = Date.now()+(values.diagnostic?'-diagnostic':'-paired')+'.json';
  const path = fileURLToPath(new URL(name,dir));
  const report = {version,config,goal,seeds,diagnostic:!!values.diagnostic,
    policy:'protect-hand-round15-v1',pairs:[]};
  console.log(path);
  await runBatch(import.meta.url,seeds,workers,pair=>{
    report.pairs.push(pair);
    console.log(pair.seed,pair.baseline.total,'->',pair.reserve.total,'保留决策',pair.events.length,
      '隐藏通过',+pair.baseline.hiddenCleared,'->',+pair.reserve.hiddenCleared);
  });
  report.pairs.sort((a,b)=>a.seed-b.seed);
  assert.deepEqual(report.pairs.map(p=>p.seed),seeds);
  report.summary = Object.fromEntries(['baseline','reserve'].map(key=>
    [key,goalStats(report.pairs.map(p=>p[key]),goal)]));
  report.status='done';
  writeFileSync(path+'.tmp',JSON.stringify(report));
  renameSync(path+'.tmp',path);
  console.table(report.summary);
}
if (isMainThread) await main();
else await playBatch(compare);
