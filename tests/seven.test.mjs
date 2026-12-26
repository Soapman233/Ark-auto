import {test} from 'node:test';
import assert from 'node:assert/strict';
import {poolSize,sampleBatch} from '../lib/seven-pool.mjs';
import {inferenceMemo} from '../lib/seven-cache.mjs';
import {chooseRoute,outcome7,summarize} from '../lib/seven-route.mjs';

test('dynamic jobs never over-provision a short queue or accept per-thread probes',async()=>{
  assert.deepEqual(poolSize(1,12,2),{threads:1,count:1});
  assert.deepEqual(poolSize(120,12,2),{threads:12,count:2});
  for(const args of [[1,8,0],[1,4,5],[1,12,2,{probes:[]}],[3,1.1,1]])
    assert.throws(()=>poolSize(...args));
  const stats=await sampleBatch(null,[],6,null);
  assert.equal(stats.completed,0);
});
test('inference memo preserves tiny float differences, model identity and candidate dynamics',()=>{
  const m=inferenceMemo(),net={};
  const call=()=>({logits:new Float32Array([1,2]),value:5});
  const args=[call,net,new Int16Array([1]),new Float32Array([0]),[[0,1]],[{t:0,dyn:[1,2]}],null];
  m.forward(...args).logits[1]=999;
  assert.equal(m.forward(...args).logits[1],2);
  args[3][0]=-0;m.forward(...args);
  args[3][0]=1e-25;m.forward(...args);
  args[5][0].dyn[0]++;m.forward(...args);
  args[1]={};m.forward(...args);
  assert.equal(m.stats.econHits,1);
  assert.equal(m.stats.econ,6);
  const plan=()=>JSON.stringify({plan:[]});
  m.place(plan,1,'a');m.place(plan,1,'a');m.place(plan,1,'b');
  const fallback=()=>JSON.stringify({plan:[],fallback:'error'});
  m.place(fallback,1,'c');m.place(fallback,1,'c');
  assert.equal(m.stats.placementHits,1);
});
test('low layers may call for support, without overriding a healthy elite court',()=>{
  const model={policy:{court:{allowed:[],threshold:0,stabilize:'relay'}}};
  const x=[11,15,199,80,4,0,0,0,0,1,1,5];
  assert.equal(chooseRoute(model,'court',{x}).plan,'relay');
  for(const [i,n] of [[1,14],[2,200],[3,215],[4,3],[5,1],[7,1]]){
    const y=[...x];y[i]=n;
    assert.equal(chooseRoute(model,'court',{x:y}).plan,null);
  }
});
test('variety gate only takes the best score strictly above threshold',()=>{
  const net=b2=>({features:['layers','hp'],mean:[0,0],scale:[1,1],w1:[],b2});
  const model={policy:{variety:{allowed:['guard','push'],minLayers:300,threshold:0.03}},
    nets:{'variety-guard':net(0.03),'variety-push':net(0.04)}};
  const plan=(layers,hp)=>chooseRoute(model,'variety',{x:[layers,hp],layers}).plan;
  assert.equal(plan(300,6),'push');assert.equal(plan(500,6),'push');
  assert.equal(plan(299,18),null);assert.equal(plan(501,18),null);assert.equal(plan(355,5),null);
  model.nets['variety-push']=net(-1);
  assert.equal(plan(365,18),null);
});
test('streak needs adjacent rounds with actual rear credit and high bonds count individually',()=>{
  const g={win:true,hiddenCleared:true,rounds:[{bonds:{灵巧:999,奥术:501,精准:500}}],
    court:[1,2,3,4,5,6].map(round=>({round,full:true,behind:round===3?'其他':'凛御银灰'})),
    gains:Object.fromEntries([1,2,3,4,6].map(r=>[r,{rear:{灵巧:10}}]))};
  const chosen=outcome7(g);
  assert.equal(chosen.streak,2);assert.equal(chosen.effective,4);assert.equal(chosen.rear,40);
  assert.deepEqual(chosen.high,['灵巧','奥术']);
  const stats=summarize([{chosen},{chosen:{...chosen,hidden:false}}],'chosen');
  assert.equal(stats.doubleHigh,1);assert.equal(stats.high,2);assert.equal(stats.multi,1);
  assert.equal(stats.courtCap,1);assert.equal(stats.effective,4);
});
