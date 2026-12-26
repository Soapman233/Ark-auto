// Only after both independent tests have finished. Time fresh subprocesses,
// then compare the exported decisions on the saved checkpoints.
import {spawnSync} from 'node:child_process';import {get,put} from '../lib/silver-six-archive.mjs';
import assert from 'node:assert/strict';
import {allHistory,reached} from '../lib/silver-six-archive.mjs';
import {openSix,followSix,bossSix} from '../lib/silver-six.mjs';

assert.ok(get('consecutive').chosen&&get('eligible').chosen);
const root='runs/bond-training/court-06/',seconds={cpu:[],cuda:[]};
for(const dev of ['cpu','cuda','cuda','cpu','cpu','cuda']){
 const start=performance.now();
 const r=spawnSync(process.execPath,['tools/train-six.mjs','--device',dev,'--output-dir',root+'timing/'+dev],{encoding:'utf8',windowsHide:true});
 const dt=(performance.now()-start)/1e3;
 if(r.status!==0)throw Error(r.stderr);seconds[dev].push(dt);console.log(dev,dt,r.stdout.split('\n')[0]);
}
const median=x=>x.toSorted((a,b)=>a-b)[1];
const reference=get('guarded');
for(const k of ['collect','build','support'])assert.deepEqual(get('timing/cuda/'+k+'-net'),reference[k]);
const output={entry:'node tools/train-six.mjs --device DEVICE --output-dir ...',torch:reference.build.training.torch,seconds,median:{cpu:median(seconds.cpu),cuda:median(seconds.cuda)}};
put('timing/cold',output);
console.log(output.median);
const cuda=reference,cpu={...cuda};
for(const k of ['collect','build','support']){cpu[k]=get('timing/cpu/'+k+'-net');assert.equal(cpu[k].training.device,'cpu');assert.equal(cuda[k].training.device,'cuda')}
const checks={};
function compare(k,fn,value){
 const a=fn(cuda,value), b=fn(cpu,value);
 if(a.score===null)return;
 const c=checks[k]??={items:0,changed:0,maxAbsDelta:0};
 c.items++;c.maxAbsDelta=Math.max(c.maxAbsDelta,Math.abs(a.score-b.score));
 if(a.take!==b.take||a.route!==b.route)c.changed++;
}
for(const p of allHistory().values()){
 compare('archiveCollect',openSix,p.decision);
 if(p.decision?.round<=9)compare('archiveBuild',followSix,p.review);
 if(reached(p))compare('archiveBoss',bossSix,get('support/'+p.seed).points.endgame);
}
const live=new Set(get('live/config').seeds);
for(const s of get('holdout/config').seeds){
 compare('testCollect',openSix,get('holdout/'+s).decision);
 if(live.has(s)){
  const q=get('live/'+s);
  compare('testBuild',followSix,q.review);
  compare('testBoss',bossSix,q.points.endgame);
 }
}
console.log(checks);
put('timing/policy-comparison',checks);
