// Capture the pre-action roster at every accepted intervention.
import {registerHooks} from 'node:module';
import assert from 'node:assert/strict';
import {workerData} from 'node:worker_threads';
import {createHash} from 'node:crypto';
const entry=new URL('./squad-plan.mjs',import.meta.url).href;
const instrument=registerHooks({load(path,ctx,next){
  const r=next(path,ctx);
  if(path!==entry)return r;
  const original=Buffer.from(r.source);
  assert.equal(createHash('sha256').update(original).digest('hex'),workerData.planDigest);
  const anchor='    return enabled;',text=original.toString('utf8');
  assert.equal(text.split(anchor).length,2);
  return {...r,source:text.replace(anchor,`    if(enabled)globalThis.arkTrace.push({
      r:m.round,kind:q.kind,name:q.n,step:step+Number(['aim','clear'].includes(q.kind)),
      command:commandPair(ps,q,base,candidate)
    });
`+anchor)};
}});
let policy;
try{policy=(await import(entry)).create;}finally{instrument.deregister();}
export function create(...args){
  globalThis.arkTrace=[];
  const controller=policy(...args);
  return {...controller,metrics:()=>({...controller.metrics(),timeline:globalThis.arkTrace})};
}
