import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {Worker} from 'node:worker_threads';
import {once} from 'node:events';
import {version} from '../lib/study.mjs';
import {fieldAdvice,greedy,learn,scoreEpisode,supported,gamma,promote,openingPlan,stateKey} from '../lib/field-q.mjs';

test('field Q propagates terminal reward only through legal next actions',()=>{
  const q={last:{invalid:{value:100,visits:9}}};
  const steps=[{key:'first',actions:['a'],action:'a',reward:1},{key:'last',actions:['b'],action:'b',reward:5}];
  const change=learn(q,steps);
  assert.equal(q.last.b.value,5);
  assert.equal(q.first.a.value,1+gamma*5);
  assert.equal(change,6+gamma*5);
  assert.equal(steps[1].update.visits,1);
  assert.equal(greedy(q,'last',['b']),'b');
  assert.throws(()=>openingPlan('missing'));
});

test('main victory stands after a hidden loss and final layers are credited once',()=>{
  const g={passed:14,win:true,hiddenCleared:false,layers:1000,steps:[
    {round:14,hp:10,hpAfter:10,layersBefore:800,layersAfter:900},
    {round:15,hp:10,hpAfter:0,layersBefore:900,layersAfter:1000}]};
  scoreEpisode(g);
  assert.equal(g.steps[0].reward,2);
  assert.equal(g.steps[1].reward,55.5);
  assert.equal(g.reward,57.5);
  assert.notEqual(stateKey({round:14,shop:5,hp:10}),stateKey({round:15,shop:5,hp:10}));
});

test('frozen field policy requires support and rejects adverse changes',()=>{
  const q={x:{auto:{value:1,visits:10},duplicate:{value:1.2,visits:5},transform:{value:15,visits:2}}};
  assert.equal(supported(q,'x',['auto','duplicate','transform']),'auto');
  q.x.transform.visits++;
  assert.equal(supported(q,'x',['auto','duplicate','transform']),'transform');
  const before={games:10,wins:9,hidden:8,hits:5,median:810};
  assert.ok(!promote(before,{...before,hits:4,median:900}));
  assert.ok(!promote(before,{...before,wins:8,median:900}));
  assert.ok(!promote(before,{...before,hidden:6,median:900}));
  assert.ok(!promote(before,before));
  assert.ok(promote(before,{...before,hits:6}));
});

test('offline advice masks missing actions and respects a retained baseline',()=>{
  const report={format:'field-q-v2',status:'done',source:'N15-001',modeId:'mode_single_15',stage:'act3autochess_m05',
    band:'band_mess',boss:'boss_13',selected:'before',base:'alpha_full',
    q:{'r5/ok/small':{transform:{value:5,visits:6},auto:{value:3,visits:6}}}};
  const s={round:5,hp:10,shop:2,canTransform:true};
  assert.equal(fieldAdvice(report,s).action,'auto');
  assert.equal(fieldAdvice(report,s,{candidate:true}).action,'transform');
  assert.equal(fieldAdvice(report,{...s,canTransform:false},{candidate:true}).action,'auto');
  assert.throws(()=>fieldAdvice({...report,modeId:'mode_single_20'},s));
});

test('a real N15 episode starts on the recorded shop and visits every settled round', {
  skip:!existsSync(new URL('../.runtime/engine/tools/versions/runtime.mjs',import.meta.url)),timeout:90000
},async t=>{
  const w=new Worker(new URL('../lib/field-episode.mjs',import.meta.url),{workerData:{version,base:'rules'}});
  t.after(()=>w.terminate());
  w.postMessage({q:{},seed:271000,epsilon:0});
  const [{row,error}]=await once(w,'message');
  assert.ifError(error);
  const first=row.steps[0];
  assert.deepEqual(first.cards,['杰克','慕斯','艾丝黛尔','随身身份牌']);
  assert.deepEqual(first.board,[['艾丝黛尔','11,5','DOWN'],['杰克','10,5','DOWN']]);
  assert.deepEqual(first.events.map(e=>[e.method,e.funds]),[['buy',2],['buy',0]]);
  assert.ok(row.steps.length>=row.passed && row.steps.length<=row.passed+1);
  assert.equal(row.layers,row.steps.at(-1).layersAfter);
  assert.ok(row.steps.every(s=>Number.isFinite(s.reward)&&!s.update));
});
