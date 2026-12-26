import assert from 'node:assert/strict';
import {readdirSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {arms} from './special-policy.mjs';
import {cohort} from './special-pool.mjs';

export function validate(c){
  const limits={workers:[1,20],services:[1,4],cycles:[1,12],patience:[1,12],trainPerArm:[32,512],
    validPerArm:[16,512],mixed:[32,1024],holdout:[128,4096],freeGB:[1,1024],minRows:[16,512]};
  assert.deepEqual(Object.keys(c).sort(),Object.keys(limits).sort());
  for(const [k,[lo,hi]] of Object.entries(limits))assert.ok(Number.isInteger(c[k])&&c[k]>=lo&&c[k]<=hi,k);
  assert.ok(c.services<=c.workers&&c.patience<=c.cycles&&c.minRows<=c.trainPerArm*c.cycles);
  return c;
}

// Mine decision opportunities only from the first fifteen development cycles.
// Re-simulate those openings with the frozen parent. No saved labels enter fit.
export function rescue(dir){
  const rows=[];
  for(let first=1000001;first<1008705;first+=512){
    const path=join(dir,'development',String(first));
    for(const name of readdirSync(path).filter(f=>/^\d+\.json$/.test(f))){
      rows.push(...Object.values(JSON.parse(readFileSync(join(path,name),'utf8'))));
    }
  }
  rows.sort((a,b)=>a.seed-b.seed);
  assert.equal(rows.length,8704);
  const pools={court:[],pallas:[],sargon:[],variety:[]};
  for(const [i,r] of rows.entries()){
    assert.equal(r.seed,1000001+i);
    if(r.out.base.effective)pools.court.push(r.seed);
    else if(r.events.sargon||r.out.base.sargonAt12>=80)pools.sargon.push(r.seed);
    else if(r.events.pallas||r.out.base.pallas)pools.pallas.push(r.seed);
  }
  return pools;
}

export function windowStart(cycle,kind,arm){
  const start=5000001+(cycle-1)*1000000;
  if(kind==='holdout')return 20000001;
  if(kind==='mixed')return start+800000;
  assert.ok(arms.includes(arm)&&['train','valid'].includes(kind));
  return start+(kind==='valid'?400000:0)+arms.indexOf(arm)*100000;
}

// After the calibration batch, give rare offers a larger training quota.
// Keep at least twelve fresh openings per full-size group. Never recycle a
// mined seed or apply this enrichment to validation or the final holdout.
export function minedSlice(c,cycle,arm,seeds){
  const initial={court:3,pallas:24,sargon:16,variety:0}[arm];
  if(cycle===1)return seeds.slice(0,initial);
  const n=Math.min(c.trainPerArm-12,{court:3,pallas:52,sargon:19,variety:0}[arm]);
  const start=initial+(cycle-2)*n;
  return seeds.slice(start,start+n);
}

export async function makeJobs(c,cycle,kind,groups,mined,check){
  const lists=[];
  for(const arm of groups){
    const first=windowStart(cycle,kind,arm);
    const count=kind==='train'?(cycle===1?32:c.trainPerArm):kind==='valid'?c.validPerArm:c[kind];
    const extra=kind==='train'?minedSlice(c,cycle,arm,mined[arm]):[];
    const fresh=await cohort(first,count-extra.length,arm,{check});
    assert.ok(fresh.every(seed=>seed>=first&&seed<first+100000));
    lists.push([...extra,...fresh].map(seed=>({seed,arm})));
  }
  const jobs=lists[0].flatMap((_,i)=>lists.map(a=>a[i]));
  assert.equal(new Set(jobs.map(j=>j.seed)).size,jobs.length);
  return jobs;
}

export function stop(c,history){
  const last=history.slice(-c.patience);
  if(last.length===c.patience&&last.every(r=>!r.selected.length)&&
    arms.every(arm=>last.every(r=>r.checks[arm])&&last.reduce((n,r)=>n+r.checks[arm].opportunities,0)>=12))
    return 'stable';
  return history.length>=c.cycles?'budget':null;
}
