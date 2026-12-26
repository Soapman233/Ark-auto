import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {Worker} from 'node:worker_threads';
import {describe, rank, validate, schedule, version} from '../lib/study.mjs';

const config = {level:5,seed:310,goal:200,target:'total',count:2,check:1,choices:['band_bonus','band_bond']};
const row = (index,win,layers) => ({id:config.choices[index],phase:'fit',win,layers});

test('exclude losses and unactivated layers from success', ()=>{
  const r=describe([row(0,false,999),row(0,true,0),row(0,true,244)],200);
  assert.deepEqual([r.wins,r.games,r.hits,r.median,r.best],[2,3,1,122,244]);
  assert.equal(describe([],1).median,null);
});
test('paired seeds, separate verification and no ranking on partial blocks',()=>{
  const records=[], tasks=schedule(config,records);
  for (const [i,w,l] of [[0,true,999],[1,true,110],[0,false,800],[1,true,135]]) {
    const task=tasks.next().value;
    assert.equal(task.seed,310+Math.floor(records.length/2));
    assert.equal(task.id,config.choices[i]);
    records.push(row(i,w,l));
    assert.equal(rank(config,records)[0].games,Math.floor(records.length/2));
  }
  assert.deepEqual(tasks.next().value,{id:'band_bond',phase:'test',seed:312});
  assert.equal(tasks.next().done,true);
});
test('no recommendation if every candidate failed',()=>{
  const rows=[];
  for(const task of schedule(config,rows)) rows.push({...task,win:false,layers:500});
  assert.equal(rows.length,4);
});
test('reject invalid seed, level, counts and labels',()=>{
  assert.deepEqual(validate(config,[]),config);
  for(const patch of [{seed:0},{level:21},{count:65},{check:-1},{goal:1.5},{target:'fake'},
                      {choices:[]},{choices:['auto','auto']},{choices:['constructor']}]){
    assert.throws(()=>validate({...config,...patch},[]));
  }
});
test('web engine records round 14 even on hidden-core runs', {
  skip:!existsSync(new URL('../.runtime/engine/tools/versions/runtime.mjs',import.meta.url)), timeout:45000
}, async()=>{
  const rows=[];
  const w=new Worker(new URL('../lib/worker.mjs',import.meta.url),{workerData:{version,
    config:{...config,choices:['band_bond'],count:1,check:0,target:'叙拉古'}}});
  await new Promise((resolve,reject)=>{
    w.on('message',m=>{if(m.row) rows.push(m.row);});
    w.on('error',reject);
    w.on('exit',code=>code===0?resolve():reject(Error('worker exited '+code)));
  });
  assert.equal(rows.length,1);
  const r=rows[0];
  assert.equal(r.hiddenReached,true);
  assert.deepEqual(r.rounds.map(a=>a.round),Array.from({length:15},(_,i)=>i+1));
  assert.equal(r.layers,r.rounds.at(-1).bonds.叙拉古);
  assert.equal(r.total,Object.values(r.rounds.at(-1).bonds).reduce((x,y)=>x+y));
});
