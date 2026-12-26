import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {existsSync,statfsSync} from 'node:fs';
import {get as eight,options8} from './eight-archive.mjs';
import {sampleQueue} from './webtrain-queue.mjs';
import {sampleWithRetry} from './webtrain-retry.mjs';
import {checkModel} from './webtrain-learning.mjs';
import {arms,owner,modes,empty,verifyModel,datasets,compare,decide} from './special-policy.mjs';
import {makeJobs,stop,rescue} from './special-plan.mjs';
import {nextJobs,opportunities,stability,warmTraining} from './special-next.mjs';
import {version} from './study.mjs';

export class Paused extends Error {}
const local=p=>fileURLToPath(new URL('../'+p,import.meta.url));
const entry=new URL('../tools/silver-conditional.mjs',import.meta.url);
const labels={court:'四合院',pallas:'帕拉斯',sargon:'萨尔贡',variety:'禁用转阵'};
export function fit(data){
  const python=env=>local('.runtime/'+env+'/'+(process.platform==='win32'?'Scripts/python.exe':'bin/python'));
  const exe=existsSync(python('training-cuda'))?python('training-cuda'):python('placement-env');
  const r=spawnSync(exe,['-B','-X','utf8',local('tools/train_special.py')],{windowsHide:true,
    encoding:'utf8',maxBuffer:64*1024*1024,input:JSON.stringify({datasets:data})});
  if(r.error)throw r.error;
  if(r.status!==0)throw Error('专项拟合失败 '+r.stderr.slice(-900));
  const result=JSON.parse(r.stdout);
  assert.deepEqual(Object.keys(result.nets).sort(),Object.keys(data).sort());
  for(const [k,v] of Object.entries(result.nets))
    assert.deepEqual(v.training.sourceSeeds,[...data[k].seeds].sort((a,b)=>a-b));
  verifyModel(result,[]);
  return result;
}
const copyArm=(next,candidate,arm)=>{
  for(const k of modes[arm])if(candidate.nets[k]){
    next.nets[k]=candidate.nets[k];next.from[k]=candidate.from[k];
  }
};

export async function run({store,main,dir,c,s,paused,update,archive=null}){
  const guarded=!!archive;
  const check=()=>{if(paused())throw new Paused();};
  function phase(name,message){
    Object.assign(s,{phase:name,message,batchSize:0,batchDone:0});
    update(true);
    check();
  }
  if(store.has('complete')){Object.assign(s,store.read('complete'));update(true);return;}
  const parent=main.read('cycles/20/champion');
  assert.deepEqual(main.read('selection').champion,parent);
  checkModel(parent,[]);
  store.freeze('parent',parent);
  store.freeze('manifest',{schema:guarded?2:1,version,mainCycle:20,config:c,
    modes:guarded?modes:{...modes,pallas:['merge','level']},
    goal:{clearBoth:true,highAbove:500,lowBelow:200,court:999},objective:guarded?'special-v2':'special-v1'});
  phase('scan',guarded?'核对前期训练样本，沿用第 20 轮基线。':'检查第 20 轮留用模型和旧开发集中的稀有决策机会。');
  const seen=new Set(),training=[];
  let mined,offset=0;
  function countSamples(row){
    for(const [k,e] of Object.entries(row.events)){
      s.train[row.arm]++;s.coverage[e.target]=(s.coverage[e.target]??0)+1;
      s.examples[k]=(s.examples[k]??0)+1;
    }
  }
  if(guarded){
    const {rows,summary}=warmTraining(archive,parent,version);
    store.freeze('warm',summary);
    offset=summary.through;
    s.warmSeeds=rows.length;
    for(const r of rows){seen.add(r.seed);training.push(r);countSamples(r);}
  }else{
    if(!store.has('mined'))store.freeze('mined',rescue(local('runs/webtrain/main')));
    mined=store.read('mined');
  }
  const common=options8(eight('policy'));
  const runtime=fit({});
  s.device=runtime.device;
  let champion=guarded?{...empty(),guarded:true}:empty();
  async function block(kind,groups,models=null,extra=0){
    const prefix='cycles/'+s.cycle+'/'+kind+(extra||'')+'/';
    phase('scan',extra?'为决策机会不足的分支补采新开局。'+groups.map(a=>labels[a]).join('、'):
      kind==='train'?'按实际卡池筛选四合院、帕拉斯、萨尔贡和转阵开局。':'锁定未参与拟合的验收开局。');
    if(!store.has(prefix+'jobs'))store.freeze(prefix+'jobs',guarded?
      await nextJobs(c,s.cycle-offset,kind,groups,extra,check):await makeJobs(c,s.cycle,kind,groups,mined,check));
    const jobs=store.read(prefix+'jobs'),ids=jobs.map(j=>j.seed);
    for(const j of jobs){
      assert.ok(groups.includes(j.arm)&&Number.isSafeInteger(j.seed)&&!seen.has(j.seed));
      seen.add(j.seed);
    }
    if(models){
      assert.ok(ids.every(id=>id>5000000));
      checkModel(parent,ids);
      for(const m of models)verifyModel(m,ids);
    }
    const done=new Map(),path=j=>prefix+j.seed;
    const msg={train:'同开局对比第 20 轮留用策略和专项运营手法。',valid:extra?'补采验证机会。'+groups.map(a=>labels[a]).join('、'):'定向验收，逐局检查双通、关键干员和高层表现。',
      mixed:'用连续随机开局检查专项组合是否影响通关和高层。',holdout:'在全新连续开局上与第 20 轮留用策略独立对照。'}[kind];
    s.phase={train:'sample',valid:'validate',mixed:'mixed',holdout:'compare'}[kind];
    s.message=msg;s.batchSize=jobs.length;s.batchDone=0;
    function record(row,j,write){
      assert.ok(row.seed===j.seed&&row.arm===j.arm&&!done.has(j.seed));
      assert.ok(row.out.base&&row.games===Object.keys(row.out).length);
      for(const k of Object.keys(row.events))assert.ok(j.arm==='random'||owner(k)===j.arm);
      if(models){for(const m of models)assert.ok(row.out[decide(row.events,m)??'base']);}
      else for(const k of Object.keys(row.events))assert.ok(row.out[k]);
      if(write)store.write(path(j),row);
      done.set(j.seed,row);
      s.seeds++;s.games+=row.games;s.batchDone++;
      if(kind==='train')countSamples(row);
      if(write)update(false);
    }
    for(const j of jobs)if(store.has(path(j)))record(store.read(path(j)),j,false);
    const pending=jobs.filter(j=>!done.has(j.seed));
    if(pending.length){
      const report=({code,seconds,attempt,remaining})=>{
        s.message='本机站位连接异常 '+code+'，等待 '+seconds+' 秒后第 '+attempt+' 次重试。剩余 '+remaining+' 个开局。';
        update(true);
      };
      const stats=await sampleWithRetry({jobs:pending,done,workers:c.workers,services:c.services,paused,report},
        async(list,workers,services)=>{
          const disk=statfsSync(dir,{bigint:true});
          if(disk.bavail*disk.bsize<BigInt(c.freeGB)*1024n**3n)throw new Paused('磁盘可用空间不足。');
          Object.assign(s,{message:msg,workers,services});update(true);
          const fast=kind==='train';
          const options={...common,branchCache:fast,special:{parent,models,guarded}};
          return sampleQueue(entry,list,workers,(row,i)=>record(row,list[i],true),options,
            {fast,services,shouldPause:paused});
        });
      Object.assign(s,{workers:c.workers,services:c.services});
      update(true);
      if(stats.paused)throw new Paused();
    }
    check();
    assert.equal(done.size,jobs.length);
    return ids.map(id=>done.get(id));
  }

  let reason;
  for(let cycle=offset+1;!reason;cycle++){
    s.cycle=cycle;
    if(guarded)s.cycles=offset+c.cycles*Math.ceil((cycle-offset)/c.cycles);
    const prefix='cycles/'+cycle+'/';
    training.push(...await block('train',arms));
    phase('fit','按分支拟合干预收益。每个手法至少需要 '+c.minRows+' 个触发开局和 4 个非零收益差。');
    const data=datasets(training,c.minRows,guarded);
    const trained=Object.keys(data);
    if(!store.has(prefix+'candidate')){
      const trial=structuredClone(champion);
      if(trained.length){
        const {nets}=fit(data);
        for(const k of trained){trial.nets[k]=nets[k];trial.from[k]=cycle;}
      }
      store.freeze(prefix+'candidate',trial);
    }
    const candidate=store.read(prefix+'candidate');
    verifyModel(candidate,[]);
    for(const k of trained){
      assert.equal(candidate.from[k],cycle);
      assert.deepEqual(candidate.nets[k].training.sourceSeeds,[...data[k].seeds].sort((a,b)=>a-b));
    }
    check();
    const groups=arms.filter(a=>trained.some(k=>owner(k)===a));
    const selected=[],checks={},next=structuredClone(champion);
    let mixed=null;
    if(groups.length){
      const valid=await block('valid',groups,[champion,candidate]);
      if(guarded)for(let extra=1;extra<=2;extra++){
        const missing=groups.filter(k=>opportunities(valid,k,trained)<4);
        if(!missing.length)break;
        valid.push(...await block('valid',missing,[champion,candidate],extra));
      }
      for(const arm of groups){
        const rows=valid.filter(r=>r.arm===arm);
        const test=compare(rows,champion,candidate,arm);
        test.opportunities=opportunities(rows,arm,trained);
        test.parentSafe=compare(rows,empty(),candidate).safe;
        test.accept&&=test.parentSafe;
        checks[arm]=test;
        if(test.accept){
          selected.push(arm);
          copyArm(next,candidate,arm);
        }
      }
      if(selected.length){
        const rows=await block('mixed',['random'],[champion,next]);
        mixed=compare(rows,champion,next);
        mixed.parentSafe=compare(rows,empty(),next).safe;
        if(mixed.safe&&mixed.parentSafe)champion=next;
        else selected.length=0;
      }
    }
    const result={cycle,trained,selected,checks,mixed};
    store.freeze(prefix+'result',result);
    store.freeze(prefix+'champion',champion);
    s.history.push(result);
    s.stale=selected.length?0:s.stale+1;
    if(!store.has('latest')||store.read('latest').cycle<cycle)store.write('latest',{cycle,champion});
    s.message=selected.length?'本轮留用 '+selected.map(a=>labels[a]).join('、')+'。':'本轮未替换留用策略。';
    if(guarded){
      s.evidence=stability(s.history,c.patience);
      if(s.evidence.stable)reason='stable';
      else if(cycle===s.cycles)s.message+='已到阶段末轮，验证证据尚不足，将自动开启下一阶段。';
    }else reason=stop(c,s.history);
    update(true);
  }
  store.freeze('selection',{reason,cycle:s.cycle,champion});
  const holdout=await block('holdout',['random'],[champion]);
  s.comparison=compare(holdout,empty(),champion);
  store.freeze('comparison',s.comparison);
  s.state=reason;s.phase='done';
  s.message=(reason==='stable'?'各分支已满足停训条件。':'达到专项轮次预算。')+
    (s.comparison.safe?'独立对照通过保护条件。':'独立对照发现退步，不能替换原策略。')+
    '结果已保存，未改动原模型或实机脚本。';
  store.freeze('complete',s);
  update(true);
}
