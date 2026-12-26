import assert from 'node:assert/strict';
import {statfsSync} from 'node:fs';
import {version} from './study.mjs';
import {sampleQueue} from './webtrain-queue.mjs';
import {sampleWithRetry} from './webtrain-retry.mjs';
import {checkModel} from './webtrain-learning.mjs';
import {cohort} from './special-pool.mjs';
import {baseline,compare,datasets,features,first,keys,plan,verify} from './brick-policy.mjs';
import {fit} from './brick-fit.mjs';
import {startEconomy} from './brick-gpu.mjs';

export class Paused extends Error {}
const entry=new URL('../tools/silver-conditional.mjs',import.meta.url);
const groups=['court','sargon','pallas','variety'];
export const useGpu=(kind,enabled)=>!!enabled&&(kind==='train'||kind==='valid');

// Half continuous, half drawn using only the public pool. Mixed and final
// checks are entirely continuous and do not reuse any targeted openings.
export async function jobsFor(c,cycle,kind,check,scan=cohort){
  assert.ok(Number.isInteger(cycle)&&cycle>=15&&cycle<1015,'积木训练种子区间已用完');
  const start=100000001+(cycle-15)*1000000;
  const series=(seed,n,group='random')=>Array.from({length:n},(_,i)=>({seed:seed+i,group}));
  if(kind==='holdout')return series(1650000001,c.holdout);
  if(kind==='mixed')return series(start+900000,c.mixed);
  assert.ok(kind==='train'||kind==='valid');
  const count=kind==='train'?c.trainPerArm:c.validPerArm;
  const n=Math.floor(count/4),lo=start+(kind==='train'?0:450000);
  const jobs=series(lo,2*count-4*n);
  for(const [i,group] of groups.entries()){
    const from=lo+50000+i*100000;
    const seeds=await scan(from,n,group,{check});
    assert.ok(seeds.length===n&&seeds.every(id=>Number.isSafeInteger(id)&&id>=from&&id<from+100000));
    jobs.push(...seeds.map(seed=>({seed,group})));
  }
  assert.equal(new Set(jobs.map(j=>j.seed)).size,2*count);
  return jobs;
}

export function stability(history,patience){
  const counts={bridge:0,protect:0,relay:0};
  let rounds=0;
  for(const h of [...history].reverse()){
    if(h.selected.length||!keys.every(k=>h.trained.includes(k))||!h.checks.single||!h.checks.relay)break;
    rounds++;
    for(const k of keys)counts[k]+=h.opportunities[k];
  }
  return {rounds,counts,stable:rounds>=patience&&keys.every(k=>counts[k]>=12)};
}

// The runner drains its workers before rejecting. A failed local CUDA pipe
// may be retried on CPU; never retry a model, replay or storage assertion.
export async function sampleEconomy(jobs,workers,done,s,update,sample,launch=startEconomy){
  if(s.economy!=='cuda')return sample(jobs);
  const service=launch(workers);
  let failure;
  service.failure.catch(error=>{failure=error;});
  try{
    await service.ready;
    return await sample(jobs,service.options);
  }catch(error){
    if(!failure&&!/CUDA 经济推理异常|经济推理线程 \d+ (服务返回失败|等待响应超时|共享槽已关闭|共享槽不可用)/.test(error.message))throw error;
    s.economy='cpu';
    s.economyError=(failure??error).message.slice(0,450);
    s.message='经济推理服务中断，已切回 CPU，仅补采未完成的开局。';
    update(true);
  }finally{service.close();}
  return sample(jobs.filter(j=>!done.has(j.seed)));
}

function samples(row){
  const k=first(row.events);
  return {...row.events,...(row.out[k+'Relay']?{relay:row.follow[k]}:{})};
}
function candidateChecks(rows,prior,next){
  const q=compare(rows,prior,next);
  q.parentSafe=compare(rows,baseline,next).safe;
  q.accept&&=q.parentSafe;
  return q;
}
export async function run({store,main,previous,dir,c,s,paused,update}){
  const check=()=>{if(paused())throw new Paused('已保存已完成的开局，重新启动专项训练可继续。');};
  function phase(phase,message){
    Object.assign(s,{phase,message,batchDone:0,batchSize:0});
    update(true);check();
  }
  if(store.has('complete')){Object.assign(s,store.read('complete'));update(true);return;}
  const prev=previous.read('complete');
  assert.ok(prev.state==='stable'&&prev.cycle===14&&prev.evidence.stable);
  const parent=main.read('cycles/20/champion');
  assert.deepEqual(main.read('selection').champion,parent);
  assert.deepEqual(previous.read('parent'),parent);
  checkModel(parent,[]);
  store.freeze('parent',parent);
  store.freeze('manifest',{schema:3,version,objective:'brick-v1',mainCycle:20,after:14,config:c,
    features,keys,goal:{clearBoth:true,highAbove:500,lowBelow:200,court:999}});
  phase('scan','核对第 20 轮基线与训练设备，使用全新开局。');
  const {get,options8}=await import('./eight-archive.mjs');
  const common=options8(get('policy'));
  s.device=fit({}).device;
  const cuda=s.device==='cuda'&&process.env.ARK_BRICK_ECON!=='cpu';
  s.gpu={jobs:0,calls:0,cpuChecks:0};
  const seen=new Set(),training=[];
  let champion=baseline;
  async function block(kind,models=null){
    const prefix='cycles/'+s.cycle+'/'+kind+'/';
    phase('scan',kind==='train'?'根据公开卡池抽取普通与专项开局。':'准备未参与拟合的对照开局。');
    if(!store.has(prefix+'jobs'))store.freeze(prefix+'jobs',await jobsFor(c,s.cycle,kind,check));
    const jobs=store.read(prefix+'jobs'),ids=jobs.map(j=>j.seed);
    for(const id of ids){
      assert.ok(Number.isSafeInteger(id)&&id>100000000&&!seen.has(id),'种子越界或重复');
      seen.add(id);
    }
    checkModel(parent,ids);
    if(models)for(const model of models)verify(model,ids);
    const msg={train:'对比原策略、桥接选牌、关键干员保护和跨回合第二手。',
      valid:'在同一批新开局比较单次干预和动态接力。',mixed:'随机开局复验，逐局检查通关与高层损失。',
      holdout:'冻结留用策略，在独立开局上与第 20 轮基线对照。'}[kind];
    const done=new Map();
    Object.assign(s,{economy:useGpu(kind,cuda&&!s.economyError)?'cuda':'cpu',
      phase:{train:'sample',valid:'validate',mixed:'mixed',holdout:'compare'}[kind],
      message:msg,batchSize:jobs.length,batchDone:0});
    function record(row,j,write){
      assert.ok(row.seed===j.seed&&row.group===j.group&&!done.has(j.seed));
      assert.ok(row.out.base&&row.games===Object.keys(row.out).length);
      if(models){
        for(const m of models){
          const k=first(row.events,m);
          if(k)assert.ok(row.out[k]);
          assert.ok(row.out[plan(row,m)]);
        }
      }else{
        for(const k of Object.keys(row.events))assert.ok(row.out[k]);
        const k=first(row.events);
        if(row.follow[k])assert.ok(row.out[k+'Relay']);
      }
      if(write)store.write(prefix+j.seed,row);
      done.set(j.seed,row);
      s.seeds++;s.games+=row.games;s.batchDone++;
      if(row.gpu){
        s.gpu.jobs++;s.gpu.calls+=row.gpu.calls;s.gpu.cpuChecks+=row.gpu.fallbacks;
      }
      if(kind==='train')for(const [key,e] of Object.entries(samples(row))){
        s.examples[key]++;
        s.coverage[e.target]=(s.coverage[e.target]??0)+1;
      }
      if(write)update(false);
    }
    for(const j of jobs)if(store.has(prefix+j.seed))record(store.read(prefix+j.seed),j,false);
    const pending=jobs.filter(j=>!done.has(j.seed));
    if(pending.length){
      const report=({code,seconds,attempt,remaining})=>{
        s.message='本机站位服务连接异常 '+code+'，'+seconds+' 秒后降并发重试 '+attempt+'，待采 '+remaining+' 局。';
        update(true);
      };
      const stats=await sampleWithRetry({jobs:pending,done,workers:c.workers,services:c.services,paused,report},
        async(list,workers,services)=>{
          const disk=statfsSync(dir,{bigint:true});
          if(disk.bavail*disk.bsize<BigInt(c.freeGB)*1024n**3n)throw new Paused('磁盘空间不足，已安全暂停。');
          Object.assign(s,{message:(s.economy==='cuda'?'CUDA 经济推理。':'')+msg,workers,services});update(true);
          return sampleEconomy(list,workers,done,s,update,(batch,brickGpu)=>{
            const fast=kind==='train'||!!brickGpu;
            const options={...common,branchCache:fast,brick:{parent,models,probe:kind==='valid'},brickGpu};
            return sampleQueue(entry,batch,workers,(row,i)=>record(row,batch[i],true),options,
              {fast,services,shouldPause:paused});
          });
        });
      Object.assign(s,{workers:c.workers,services:c.services});
      if(stats.paused)throw new Paused('已保存采样进度，重新启动专项训练可继续。');
    }
    check();assert.equal(done.size,jobs.length);
    return ids.map(id=>done.get(id));
  }
  for(let cycle=15;;cycle++){
    s.cycle=cycle;
    s.cycles=14+c.cycles*Math.ceil((cycle-14)/c.cycles);
    const prefix='cycles/'+cycle+'/';
    training.push(...await block('train'));
    phase('fit','累计拟合桥接、保护和第二手的增量收益。每项至少 '+c.minRows+' 个配对样本。');
    const data=datasets(training,c.minRows),trained=Object.keys(data);
    if(!store.has(prefix+'candidate')){
      const result=trained.length?fit(data):{nets:{},device:s.device};
      store.freeze(prefix+'candidate',result);
    }
    const {nets,device}=store.read(prefix+'candidate');
    s.device=device;
    assert.deepEqual(Object.keys(nets),trained);
    for(const k of trained){
      assert.deepEqual(nets[k].training.sourceSeeds,[...data[k].seeds].sort((a,b)=>a-b));
      assert.deepEqual(nets[k].training.seeds,data[k].rows.map(r=>r.seed).sort((a,b)=>a-b));
    }
    const variants=[];
    if(nets.bridge||nets.protect){
      const single={mode:'single',cycle,nets:Object.fromEntries(Object.entries(nets).filter(([k])=>k!=='relay'))};
      variants.push(single);
      if(nets.relay)variants.push({mode:'relay',cycle,nets});
    }
    const checks={},selected=[],opportunities={bridge:0,protect:0,relay:0};
    let mixed=null;
    if(variants.length){
      const rows=await block('valid',[champion,...variants]);
      for(const row of rows){
        for(const k of Object.keys(row.events))opportunities[k]++;
        if(Object.keys(row.follow).length)opportunities.relay++;
      }
      for(const v of variants)checks[v.mode]=candidateChecks(rows,champion,v);
      const winner=variants.filter(v=>checks[v.mode].accept)
        .sort((a,b)=>checks[b.mode].gain-checks[a.mode].gain)[0];
      if(winner){
        const random=await block('mixed',[champion,winner]);
        mixed=candidateChecks(random,champion,winner);
        if(mixed.safe&&mixed.parentSafe){champion=winner;selected.push(winner.mode);}
      }
    }
    const result={cycle,trained,checks,selected,mixed,opportunities};
    store.freeze(prefix+'result',result);
    store.freeze(prefix+'champion',champion);
    s.history.push(result);
    s.evidence=stability(s.history,c.patience);
    s.stale=s.evidence.rounds;
    if(!store.has('latest')||store.read('latest').cycle<cycle)store.write('latest',{cycle,champion});
    s.message=selected.length?'本轮留用新策略，继续用新开局验证。':'本轮保留原策略，继续检查稳定性。';
    update(true);check();
    if(s.evidence.stable)break;
  }
  store.freeze('selection',{cycle:s.cycle,reason:'stable',champion});
  const holdout=await block('holdout',[champion]);
  s.comparison=compare(holdout,baseline,champion);
  store.freeze('comparison',s.comparison);
  s.state='stable';s.phase='done';
  s.message=(champion.mode==='base'?'没有新策略晋级，继续保留第 20 轮基线。':
    s.comparison.accept?'独立对照通过，已保存候选。':'独立对照没有证实安全提升，继续保留基线。')+
    '未替换原模型或实机脚本。';
  store.freeze('complete',s);update(true);
}
