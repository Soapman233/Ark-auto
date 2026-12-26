// Extra delay is applied once immediately before ready. This is a fixed
// trajectory sensitivity check, not a prediction of live latency.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {runDir,signature} from './squad-economy.mjs';
import {receiptOK} from '../lib/joint-resolution.mjs';
const load=path=>JSON.parse(readFileSync(path,'utf8'));
assert.ok(signature['tools/squad-resolution.mjs']);
const trial=load(join(runDir,'report.json'));
assert.deepEqual(trial.signature,signature);
const rows=trial.provenance.map(({key,seed,sha256})=>{
  const file=join(runDir,key);
  assert.equal(createHash('sha256').update(readFileSync(file)).digest('hex'),sha256);
  const row=load(file);
  assert.equal(row.seed,seed);
  return row;
});
const summary={deviceInputs:0,live:false,
  method:'Frozen policy trajectories. One added delay immediately before ready. A reserve shortfall still leaves time to act. No re-planning or device I/O.'};
for(const arm of ['standard','planned','specialist']){
  const all=rows.map(row=>row.games[arm]);
  const logs=all.flatMap(g=>g.logs);
  const delay=[0,.1,.5,1,2,3,5].map(seconds=>{
    const short=r=>r.margin<seconds;
    return {seconds,belowReserve:logs.filter(short).length,affectedGames:all.filter(g=>g.logs.some(short)).length,
      outOfTime:logs.filter(r=>r.left<=seconds).length};
  });
  const byFloor=[12,26].map(floor=>{
    const samples=logs.filter(r=>r.reserve===floor);
    return {floor,count:samples.length,minSeconds:Math.min(...samples.map(r=>r.left)),
      confirmed:samples.filter(receiptOK).length,lessThanOneExtraSecond:samples.filter(r=>r.margin<1).length};
  });
  const only=rows.filter(r=>JSON.stringify(r.games[arm].logs)!==JSON.stringify(r.games.planned.logs));
  summary[arm]={delay,byFloor,changedTrajectoriesFromPlanned:only.length,
    winDifferenceFromPlanned:only.filter(r=>r.games[arm].win!==r.games.planned.win).length};
}
writeFileSync(join(runDir,'margins.json'),JSON.stringify(summary,null,2)+'\n');
console.log(summary.specialist,summary.planned.changedTrajectoriesFromPlanned);
