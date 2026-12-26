import assert from 'node:assert/strict';
import {existsSync,statfsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {version} from './study.mjs';
import {options8,get as eight} from './eight-archive.mjs';
import {verify11} from './eleven-sample.mjs';
import {get as eleven} from './eleven-store.mjs';
import {choose,features} from './eleven-control.mjs';
import {duel} from './eleven-match.mjs';
import {sampleQueue} from './webtrain-queue.mjs';
import {sampleWithRetry} from './webtrain-retry.mjs';
import {branches,identity,ranges,stopReason} from './webtrain-plan.mjs';
import {Replay,checkModel,compact,empty,propose,validateBatch,stats,playPolicy} from './webtrain-learning.mjs';

const local=p=>fileURLToPath(new URL('../'+p,import.meta.url));
const entry=new URL('../tools/silver-conditional.mjs',import.meta.url);
const options=(compare=null)=>({...options8(eight('policy'),!compare),eleven:{compare}});
const py=env=>local('.runtime/'+env+'/'+(process.platform==='win32'?'Scripts/python.exe':'bin/python'));
function python(device,datasets){
  const exe=existsSync(py('training-cuda'))?py('training-cuda'):py('placement-env');
  if(!existsSync(exe))throw Error('缺少本地 PyTorch 环境');
  const proc=spawnSync(exe,['-B','-X','utf8',local('tools/train_webtrain.py')],{
    input:JSON.stringify({device,datasets}),windowsHide:true,encoding:'utf8',maxBuffer:64*1024*1024});
  if(proc.error)throw proc.error;
  if(proc.status!==0)throw Error('模型拟合失败 '+proc.stderr.slice(-900));
  return JSON.parse(proc.stdout);
}
export class Paused extends Error {}
const numbers=(first,n)=>Array.from({length:n},(_,i)=>first+i);
const sum=rows=>rows.reduce((s,r)=>s+r.games,0);

function verify(j,pair,compare){
  if(compare){
    const events=pair.results.base.points.eleven;
    const plans=new Set(compare.map(m=>choose(m,events)));
    j={...j,plans:j.plans.filter(p=>p==='base'||plans.has(p))};
    const g=pair.original;
    assert.equal(g.seed,j.seed);
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    assert.equal(g.actual,pair.results.base.alternative.actual);
    assert.equal(g.court.length,g.rounds.length);
  }
  verify11(j,pair,null);
  for(const g of [...Object.values(pair.results).map(r=>r.alternative),...(compare?[pair.original]:[])]){
    assert.deepEqual(g.bans,pair.results.base.alternative.bans);
    assert.equal(g.modelStats.modeId,'mode_single_20');
    assert.equal(g.modelStats.placement,'0.2.0');
    assert.equal(g.modelStats.version,'0.3.1');
  }
}

// Rows are small snapshots, not the entire combat logs. Atomic shards keep
// restart cost bounded even for hundreds of thousands of openings.
export async function simulateBlock({c,store,dir,status,update,paused},first,size,compare=null){
  const slots=new Map(),done=new Map(),ids=numbers(first,size);
  const shard=s=>Math.floor((s-first)/16),key=k=>(compare?'evaluation/':'development/')+first+'/'+k;
  const poll=()=>{
    if(paused())return true;
    return false;
  };
  for(const k of new Set(ids.map(shard))){
    const rows=store.has(key(k))?store.read(key(k)):{};
    slots.set(k,rows);
    for(const row of Object.values(rows)){
      assert.ok(row.seed>=first&&row.seed<first+size&&shard(row.seed)===k&&!done.has(row.seed));
      done.set(row.seed,row);
    }
  }
  const pending=ids.filter(seed=>!done.has(seed)).map(seed=>({seed,plans:['base',...branches]}));
  const initial=sum([...done.values()]);
  let games=0;
  const clock=performance.now();
  function progress(force=false){
    status.batchSize=size;status.batchDone=done.size;
    if(!compare){
      status.seeds=first-c.startSeed+done.size;
      status.games=status.priorGames+initial+games;
    }
    if(games)status.speed=Number((games*60000/(performance.now()-clock)).toFixed(1));
    update(force);
  }
  const message=status.message;
  async function sample(jobs,workers,services){
    const free=statfsSync(dir,{bigint:true});
    if(free.bavail*free.bsize<BigInt(c.freeGB)*1024n**3n)throw new Paused('磁盘剩余空间低于 '+c.freeGB+' GB');
    Object.assign(status,{workers,services,message});
    progress(true);
    return sampleQueue(entry,jobs,workers,(pair,i)=>{
      verify(jobs[i],pair,compare);
      const row=compact(pair,!compare);
      assert.ok(!done.has(row.seed));
      const k=shard(row.seed),group=slots.get(k);
      group[row.seed]=row;
      store.write(key(k),group);
      done.set(row.seed,row);
      games+=row.games;
      progress();
    },options(compare),{services,fast:!compare,shouldPause:poll});
  }
  if(pending.length){
    function report({code,attempt,seconds,workers,services,remaining}){
      status.message=`本机站位连接中断（${code}），${seconds} 秒后第 ${attempt} 次重试。剩余 ${remaining} 个开局，使用 ${workers} 线程和 ${services} 个站位服务。`;
      progress(true);
    }
    try{
      const stats=await sampleWithRetry({jobs:pending,done,workers:c.workers,services:c.services,paused,report},sample);
      if(stats.paused)throw new Paused();
    }finally{
      Object.assign(status,{workers:c.workers,services:c.services,message});
    }
    progress(true);
  }
  assert.equal(done.size,size);
  return ids.map(s=>done.get(s));
}

function warm(store,replay){
  // Development archives only. Never import the comparison, diagnosis or
  // independent AlphaArk results, even if their scoring is already known.
  if(!store.has('warm')){
    const rows=[],policy=eleven('policy'),seen=new Set();
    for(let n=0;rows.length<policy.development.length;n++){
      const dir='samples/'+n+'/';
      const jobs=eleven(dir+'config').jobs;
      assert.ok(jobs.length);
      for(const j of jobs){
        assert.ok(j.seed<300000&&!seen.has(j.seed));seen.add(j.seed);
        const pair=eleven(dir+j.seed);
        verify11(j,pair,null);
        const {seed,examples,events}=compact(pair,true);
        rows.push({seed,examples,events});
      }
    }
    assert.deepEqual([...seen],policy.development);
    store.freeze('warm',rows);
  }
  const rows=store.read('warm');
  for(const row of rows){assert.ok(row.seed<300000);replay.add(row);}
  return rows.length;
}

function slim(r){
  const {games,hidden,doubleHigh,multi,courtCap}=r;
  return {games,hidden,doubleHigh,multi,courtCap};
}
export async function execute(ctx){
  const {store,c,status:s,paused,update}=ctx;
  function check(){if(paused())throw new Paused();}
  const manifest={config:identity(c),version,features,base:'eight',goal:'primary-500-v1'};
  store.freeze('manifest',manifest);
  if(store.has('complete')){
    Object.assign(s,store.read('complete'));
    update(true);
    return;
  }
  check();
  const runtime=python(c.device);
  s.device=runtime.device;s.hardware=runtime.hardware;
  const replay=new Replay(c.replayPerArm);
  let champion=empty(),candidate=empty(),seeds=0,games=0;
  const history=[];
  function sync(){
    Object.assign(s,{seeds,games,train:{...replay.total},coverage:{...replay.coverage},priorGames:games});
  }
  function ingest(rows){
    for(const row of rows)replay.add(row);
    seeds+=rows.length;games+=sum(rows);
    sync();
  }
  if(c.history)s.warmSeeds=warm(store,replay);
  sync();
  s.phase='sample';s.message='采集并行对照样本，原始决策与合法备选共用同一开局。';
  for(const part of ranges(c.startSeed,c.initialSeeds)){
    check();
    ingest(await simulateBlock(ctx,part.first,part.size));
  }
  const excluded=numbers(c.holdoutStart,c.holdoutSize);
  let reason;
  for(let cycle=1;!reason;cycle++){
    check();
    const prefix='cycles/'+cycle+'/';
    const first=c.startSeed+seeds,size=Math.min(c.batchSize,c.maxSeeds-seeds);
    const validSeeds=numbers(first,size),trainedBefore=seeds+(s.warmSeeds??0);
    s.cycle=cycle;
    store.freeze(prefix+'split',{trainSeeds:trainedBefore,validSeeds});
    if(!store.has(prefix+'candidate')){
      s.phase='fit';s.batchSize=0;s.message='拟合决策网络，验证开局和独立测试开局均不参与本轮训练。';
      update(true);
      const datasets=replay.dataset(c.minTrain);
      const nets=Object.keys(datasets).length?python(s.device,datasets).nets:{};
      assert.deepEqual(Object.keys(nets).sort(),Object.keys(datasets).sort());
      const trial=propose(nets,datasets,champion,cycle);
      store.freeze(prefix+'candidate',trial);
    }
    candidate=store.read(prefix+'candidate');
    for(const m of [candidate,champion])checkModel(m,[...validSeeds,...excluded]);
    check();
    const rows=[];
    s.phase='validate';s.message='候选已锁定，逐局验证通关、高层和满层表现。';
    for(const part of ranges(first,size)){
      const data=await simulateBlock(ctx,part.first,part.size);
      rows.push(...data);
      s.priorGames+=sum(data);
      check();
    }
    const {result,champion:next}=validateBatch(rows,champion,candidate,cycle);
    result.trainSeeds=trainedBefore;
    store.freeze(prefix+'result',result);
    store.freeze(prefix+'champion',next);
    champion=next;
    history.push(result);
    s.stale=result.selected.length?0:s.stale+1;
    s.completedCycles=history.length;
    s.history=history.slice(-50).map(r=>({cycle:r.cycle,trainSeeds:r.trainSeeds,validSeeds:r.validSeeds,
      selected:r.selected,base:slim(r.base),candidate:slim(r.candidate),champion:slim(r.champion)}));
    ingest(rows);
    store.write('champion',champion);
    s.message='本轮验证完成，晋级分支 '+(result.selected.join('、')||'无')+'。';
    update(true);
    reason=stopReason(c,history,seeds);
  }
  store.freeze('selection',{reason,seeds,games,cycles:history.length,champion,candidate});
  check();
  s.phase='compare';s.message='在独立开局对比原版 AlphaArk、留用策略、末轮候选。';
  const results=[];
  for(const part of ranges(c.holdoutStart,c.holdoutSize)){
    check();
    const rows=await simulateBlock(ctx,part.first,part.size,[champion,candidate]);
    const a=playPolicy(rows,champion),b=playPolicy(rows,candidate);
    for(const [i,r] of rows.entries())results.push({seed:r.seed,base:r.out.alpha,champion:a[i].chosen,
      chosen:b[i].chosen,retained:a[i].plan,plan:b[i].plan,bans:r.bans});
  }
  check();
  const comparison={alpha:stats(results,'base'),champion:stats(results,'champion'),candidate:stats(results)};
  store.write('comparison',{comparison,candidate:duel(results),
    champion:duel(results.map(r=>({...r,chosen:r.champion}))),rows:results});
  Object.assign(s,{state:reason,phase:'done',comparison,batchDone:0,batchSize:0,
    message:reason==='stable'?'已满足连续停训条件，独立对照完成。':'已达到开局预算，未判定稳定。独立对照完成。'});
  update(true);
  store.freeze('complete',s);
}
