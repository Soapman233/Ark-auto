import {test} from 'node:test';
import assert from 'node:assert/strict';
import {arms,empty,compare,features,permit,decide,modes,datasets} from '../lib/special-policy.mjs';
import {warmTraining,nextJobs,nextWindow,opportunities,stability} from '../lib/special-next.mjs';

const event=(from='offer',to='offer',changes={})=>({step:1,from,to,target:'灵巧',
  x:features.map(k=>({round:8,life:16,...changes}[k]??0))});
const ok=()=>({win:true,hidden:true,bonds:{灵巧:280},skill:280,peak:280,high:[],streak:0,sargonAt12:0});
const constant={features,mean:features.map(()=>0),scale:features.map(()=>1),w1:[],b2:1};
test('new gates reject blind offers and risky removal, without blocking a later visible choice',()=>{
  const early=event();
  assert.ok(!permit('build',early));
  assert.ok(permit('build',event('offer','offer',{parts:2})));
  assert.ok(!permit('hold',event('bench','refresh',{round:14,targetLayers:350})));
  assert.ok(permit('hold',event('sell','equip',{round:14,targetLayers:175})));
  const later={...event('refresh','buy',{round:11,parts:3}),step:9};
  const model={nets:{build:constant,sustain:constant}};
  assert.equal(decide({build:early,sustain:later},model),'build');
  assert.equal(decide({build:early,sustain:later},{...model,guarded:true}),'sustain');
});
test('matching totals cannot hide a dropped high or a new late loss',()=>{
  const high={...ok(),peak:600,high:['灵巧'],skill:600,bonds:{灵巧:600}};
  const lost={...ok(),sargonAt12:120};
  const rows=[[high,ok()],[ok(),high],[ok(),lost],[lost,ok()]].map(([base,entry])=>({
    events:{entry:event('refresh','buy')},out:{base,entry}}));
  const c=compare(rows,empty(),{guarded:true,nets:{entry:constant}});
  assert.equal(c.losses,0);assert.equal(c.a.high,c.b.high);assert.equal(c.a.lost,c.b.lost);
  assert.equal(c.highLosses,1);assert.equal(c.sargonLosses,1);assert.equal(c.safe,false);
});
test('specialty warm start reads only frozen training rows, excluding old blind offers',()=>{
  const jobs=Array.from({length:128},(_,i)=>({arm:arms[i%4],seed:900+i}));
  const read=k=>{
    if(k==='manifest')return {version:'test',objective:'special-v1',config:{cycles:1}};
    if(k==='complete')return {state:'budget',cycle:1};
    if(k==='parent')return {id:1};
    assert.match(k,/^cycles\/1\/train\//);
    if(k.endsWith('/jobs'))return jobs;
    const job=jobs[Number(k.split('/').at(-1))-900],key=modes[job.arm][0];
    return {...job,events:{[key]:event()},out:{base:ok(),[key]:ok()}};
  };
  const {rows,summary}=warmTraining({read},{id:1},'test');
  assert.equal(summary.count,128);assert.deepEqual(rows[0].events,{});
  assert.throws(()=>warmTraining({read},{id:2},'test'));
});
test('new mixed, train, validation, supplement, and final sets stay isolated across stage boundaries',async()=>{
  const starts=new Set([nextWindow(1,'holdout')]);
  for(const cycle of [1,2,8,9,16,17,1000]){
    for(const arm of arms){
      starts.add(nextWindow(cycle,'train',arm));
      for(const extra of [0,1,2])starts.add(nextWindow(cycle,'valid',arm,extra));
    }
    starts.add(nextWindow(cycle,'mixed'));
  }
  assert.equal(starts.size,1+7*17);
  assert.ok([...starts].every(n=>n>31000000&&n+100000<2147483647));
  assert.throws(()=>nextWindow(1,'valid','pallas',3));
  const scan=async(first,count,arm,{focused})=>{
    assert.ok(focused);
    return Array.from({length:count},(_,i)=>first+i);
  };
  const jobs=await nextJobs({trainPerArm:64},1,'train',arms,0,()=>{},scan);
  assert.equal(jobs.length,160);
  assert.equal(jobs.filter(j=>j.arm==='pallas').length,64);
  assert.equal(new Set(jobs.map(j=>j.seed)).size,160);
});
test('a stage continues beyond eight rounds when evidence is sparse, promotions reset evidence',()=>{
  const cycle=n=>({trained:Object.values(modes).flat(),selected:[],checks:Object.fromEntries(arms.map(a=>[a,{opportunities:a==='pallas'?n:4}]))});
  const history=Array.from({length:8},()=>cycle(1));
  assert.equal(stability(history,3).stable,false);
  history.push(cycle(4));
  assert.equal(stability(history,3).stable,true);
  const missing=history.map(r=>({...r,trained:r.trained.filter(k=>k!=='entry')}));
  assert.equal(stability(missing,3).stable,false);
  assert.deepEqual(stability(missing,3).pending,['entry']);
  history.push({...cycle(9),selected:['court']},cycle(10),cycle(10));
  assert.equal(stability(history,3).stable,false);
  assert.equal(stability(history,3).counts.pallas,20);
  history.push(cycle(4));
  assert.ok(stability(history,3).stable);
  history.push({selected:[],checks:{}});
  assert.equal(stability(history,3).rounds,0);
});
test('only available fitted options count, and each triggering opening counts once',()=>{
  const rows=[{arm:'pallas',events:{entry:{},level:{}}},{arm:'pallas',events:{merge:{}}},
    {arm:'sargon',events:{hold:{}}},{arm:'pallas',events:{entry:{}}}];
  assert.equal(opportunities(rows,'pallas',['merge','level']),2);
  assert.equal(opportunities(rows,'pallas',['merge','level','entry']),3);
});
test('entry is an independent paired target and stronger regression penalties reach training',()=>{
  const rows=Array.from({length:24},(_,seed)=>({arm:'pallas',seed,events:{entry:event()},
    out:{base:{...ok(),high:['灵巧'],peak:501},entry:ok()}}));
  const delta=flag=>datasets(rows,24,flag).entry.rows[0].delta;
  assert.equal(delta(false)-delta(true),12);
});
