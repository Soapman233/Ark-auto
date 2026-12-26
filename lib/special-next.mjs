import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {arms,keys,modes,owner,permit} from './special-policy.mjs';
import {cohort} from './special-pool.mjs';

// Reuse only the first experiment's paired *training* observations. Keep the
// parent fixed. The rejected champion, validation and test games are excluded.
export function warmTraining(archive,parent,version){
  const meta=archive.read('manifest'),end=archive.read('complete');
  assert.equal(meta.version,version);
  assert.equal(meta.objective,'special-v1');
  assert.equal(end.state,'budget');
  assert.equal(end.cycle,meta.config.cycles);
  assert.deepEqual(archive.read('parent'),parent);
  const rows=[],seen=new Set(),hash=createHash('sha256');
  for(let i=1;i<=end.cycle;i++){
    const path='cycles/'+i+'/train/';
    const jobs=archive.read(path+'jobs');
    assert.equal(jobs.length,arms.length*(i===1?32:meta.config.trainPerArm));
    for(const {seed,arm} of jobs){
      assert.ok(!seen.has(seed)&&arms.includes(arm));
      seen.add(seed);
      const row=archive.read(path+seed);
      assert.ok(row.seed===seed&&row.arm===arm&&row.out.base);
      hash.update(JSON.stringify(row));
      for(const [k,e] of Object.entries(row.events)){
        assert.ok(owner(k)===arm&&k!=='entry'&&row.out[k]);
        if(!permit(k,e)){
          delete row.events[k];
          delete row.out[k];
        }
      }
      rows.push(row);
    }
  }
  return {rows,summary:{through:end.cycle,count:rows.length,sha256:hash.digest('hex')}};
}

// Every 100k window has one purpose. Make-up batches depend on opportunity
// counts, never the realized reward. Reserve a separate final test window.
export function nextWindow(n,kind,arm,extra=0){
  assert.ok(Number.isInteger(n)&&n>0&&n<=1000,'续训种子区间已用完');
  const start=40000001+(n-1)*2000000;
  if(kind==='holdout')return 2100000001;
  if(kind==='mixed')return start+1600000;
  assert.ok(['train','valid'].includes(kind)&&arms.includes(arm));
  assert.ok(Number.isInteger(extra)&&extra>=0&&extra<=2&&(kind==='valid'||!extra));
  return start+((kind==='train'?0:4+4*extra)+arms.indexOf(arm))*100000;
}
export async function nextJobs(c,n,kind,groups,extra,check,scan=cohort){
  const lists=[];
  for(const arm of groups){
    const first=nextWindow(n,kind,arm,extra);
    const train=arm==='pallas'?c.trainPerArm:Math.ceil(c.trainPerArm/2);
    const count=kind==='train'?train:kind==='valid'?c.validPerArm:c[kind];
    const seeds=await scan(first,count,arm,{check,focused:true});
    assert.ok(seeds.length===count&&seeds.every(s=>Number.isSafeInteger(s)&&s>=first&&s<first+100000));
    lists.push(seeds.map(seed=>({seed,arm})));
  }
  const jobs=[];
  for(let i=0;i<Math.max(...lists.map(a=>a.length));i++)for(const a of lists)if(i<a.length)jobs.push(a[i]);
  assert.equal(new Set(jobs.map(j=>j.seed)).size,jobs.length);
  return jobs;
}
export function opportunities(rows,arm,trained){
  return rows.filter(r=>r.arm===arm&&modes[arm].some(k=>trained.includes(k)&&r.events[k])).length;
}
export function stability(history,patience){
  // Count the entire uninterrupted plateau, never carry evidence across
  // promotions. Each arm must have adequate coverage before stopping.
  let rounds=0;
  const counts=Object.fromEntries(arms.map(k=>[k,0]));
  const trained=new Set();
  for(let i=history.length-1;i>=0;i--){
    const h=history[i];
    if(h.selected.length||!arms.every(k=>h.checks[k]))break;
    rounds++;
    for(const key of h.trained)trained.add(key);
    for(const k of arms)counts[k]+=h.checks[k].opportunities;
  }
  const pending=keys.filter(k=>!trained.has(k));
  return {rounds,counts,pending,stable:!pending.length&&rounds>=patience&&arms.every(k=>counts[k]>=12)};
}
