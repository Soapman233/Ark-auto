// Reuse pure model outputs only within one seed, never game actions or outcomes.
import {serialize} from 'node:v8';
import assert from 'node:assert/strict';

export function inferenceMemo(){
  const econ=new Map(),placements=new Map();
  let network;
  const stats={econ:0,econHits:0,placement:0,placementHits:0};
  function forward(fn,net,ti,tf,ptr,cands,tp){
    if(net!==network){econ.clear();network=net;}
    stats.econ++;
    // Complete inputs read by the pinned attention model. Keep float bytes
    // intact (including -0). The full key is matched, not a rounded score.
    const key=serialize([ti,tf,ptr,tp,cands.map(c=>[c.t,c.A,c.B,c.I,c.Y,c.dyn])]).toString('base64');
    const hit=econ.get(key);
    if(hit){stats.econHits++;return {value:hit.value,logits:hit.logits.slice()};}
    const out=fn(net,ti,tf,ptr,cands,tp);
    if(econ.size<768)econ.set(key,{value:out.value,logits:out.logits.slice()});
    return out;
  }
  function place(fn,port,body){
    stats.placement++;
    if(placements.has(body)){stats.placementHits++;return placements.get(body);}
    const result=fn(port,body);
    const row=JSON.parse(result);
    if(!row.fallback&&Array.isArray(row.plan))placements.set(body,result);
    return result;
  }
  return {stats,forward,place};
}

export function withMemo(code){
  const call='A.forward(NET, tk.ti, tk.tf, tk.ptr, cands, tk.tp)';
  const post='postSync(GEN_PORTS[m.seed % GEN_PORTS.length], JSON.stringify(body))';
  assert.equal(code.split(call).length,3);
  assert.equal(code.split(post).length,2);
  return code.replaceAll(call,call.replace('A.forward(','globalThis.arkMemo.forward(A.forward,'))
    .replace(post,post.replace('postSync(','globalThis.arkMemo.place(postSync,'));
}
