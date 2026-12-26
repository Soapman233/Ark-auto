import assert from 'node:assert/strict';
import {test} from 'node:test';
import {jobsFor,stability,sampleEconomy,useGpu} from '../lib/brick-engine.mjs';

const config={trainPerArm:64,validPerArm:48,mixed:96,holdout:512};
const scan=async(start,n)=>Array.from({length:n},(_,i)=>start+i);
test('only development batches can use the GPU economic model',()=>{
  for(const k of ['mixed','holdout','train','valid']){
    assert.equal(useGpu(k,true),k==='train'||k==='valid');
    assert.equal(useGpu(k,false),false);
  }
});
test('on GPU pipe failure, only the uncommitted jobs are resumed with CPU inference',async()=>{
  const jobs=[{seed:1},{seed:2},{seed:3}],done=new Map(),s={economy:'cuda'};
  let closed=false;
  const launch=()=>({options:{},ready:Promise.resolve(),failure:new Promise(()=>{}),close(){closed=true;}});
  const rows=await sampleEconomy(jobs,8,done,s,()=>{},async(list,gpu)=>{
    if(!gpu)return list;
    done.set(2,true);
    throw Error('经济推理线程 3 服务返回失败');
  },launch);
  assert.ok(closed);
  assert.equal(s.economy,'cpu');
  assert.deepEqual(rows,[jobs[0],jobs[2]]);
  await assert.rejects(sampleEconomy(jobs,8,done,{economy:'cuda'},()=>{},async()=>{
    throw Error('介入时局面与候选不一致');
  },launch),/不一致/);
  assert.equal(await sampleEconomy(jobs,8,done,{economy:'cpu'},()=>{},async()=>1,
    ()=>{throw Error('对照不能启动 GPU');}),1);
});
test('brick windows separate targeted and random jobs even across stage boundaries',async()=>{
  const ids=new Set();
  for(const cycle of [15,16,22,23,1014]){
    for(const kind of ['train','valid','mixed']){
      const rows=await jobsFor(config,cycle,kind,null,scan);
      assert.equal(rows.length,kind==='train'?128:96);
      assert.equal(rows.filter(j=>j.group==='random').length,kind==='mixed'?96:rows.length/2);
      for(const {seed} of rows){
        assert.ok(!ids.has(seed));
        ids.add(seed);
      }
    }
    const hidden=await jobsFor(config,cycle,'holdout',null,scan);
    assert.equal(hidden.length,512);
    assert.ok(hidden.every((j,i)=>j.group==='random'&&j.seed===1650000001+i&&!ids.has(j.seed)));
  }
  await assert.rejects(jobsFor(config,1015,'train',null,scan));
  await assert.rejects(jobsFor(config,15,'train',null,async(s,n)=>Array(n).fill(s)));
});

test('plateau resets on promotion or missing evaluations and waits for relay coverage',()=>{
  const h={selected:[],trained:['bridge','protect','relay'],checks:{single:{},relay:{}},
    opportunities:{bridge:5,protect:10,relay:4}};
  assert.ok(stability([h,h,h],3).stable);
  for(const obstacle of [{selected:['relay']},{checks:{single:{}}},{trained:['bridge','protect']}]){
    const x=stability([h,h,{...h,...obstacle},h],3);
    assert.equal(x.rounds,1);
    assert.equal(x.stable,false);
  }
  const rare={...h,opportunities:{...h.opportunities,relay:3}};
  assert.equal(stability([rare,rare,rare],3).stable,false);
  assert.equal(stability([rare,rare,rare,rare],3).stable,true);
});
