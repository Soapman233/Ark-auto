import assert from 'node:assert/strict';
import {history,read,save,exists,frozen,tempo} from './silver-archive.mjs';
export const dir='../court-06/';
export const sixthFile=s=>new URL('../runs/bond-training/court-06/'+s,import.meta.url);
export const get=k=>read(dir+k),put=(k,v)=>save(dir+k,v),has=k=>exists(dir+k),freeze=(k,v)=>frozen(dir+k,v);
export const previous=read('selected');
export function allHistory(){
  const records=history();
  const cfg=read('holdout/config');
  assert.deepEqual(cfg.tempo,tempo);
  for(const seed of cfg.seeds){
    const p=read('holdout/'+seed);
    assert.equal(p.seed,seed);
    assert.ok(!records.has(seed));
    records.set(seed,{...p,group:'fifth'});
  }
  assert.equal(records.size,1520);
  return records;
}
export const early=p=>p.decision?.round<=9;
export const reached=p=>early(p)&&p.review?.eligible&&!!p.actions[14];
export {supportPlan} from './silver-six.mjs';
