// CPU only. Run --register, --baseline, --candidate FILE and --report in separate processes.
// The fixed seed windows and first admissible openings are never selected by game outcome.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join,resolve} from 'node:path';
import {constants,setPriority} from 'node:os';
import {registerHooks} from 'node:module';
import {Worker,isMainThread,workerData,parentPort} from 'node:worker_threads';
import {ids,playable} from './desktop_alliance.mjs';
import {formation,desktopPick} from './desktop_squad_rules.mjs';
import {inferenceMemo} from '../lib/seven-cache.mjs';
import {inspectCourt} from '../lib/court-layout.mjs';
import {version} from '../lib/study.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
import {projected,rerank,applyProjected} from './joint_executable_candidates.mjs';
const out=join(root,'runs/desktop/assessment079/executable'),first=1794800000;
const variant=process.env.ARK_EXECUTABLE_VARIANT||'candidate';
assert.match(variant,/^[a-z0-9_-]+$/i);
assert.notEqual(variant.toLowerCase(),'baseline');
const experiment=resolve(root,process.env.ARK_EXECUTABLE_MODEL_ROOT||'runs/desktop/assessment078/learn');
const armDir=arm=>arm==='candidate'?variant:arm;
const kit='.runtime/ark-full/ArkHarness', models=kit+'/models/alpha-ark/';
const official=join(root,models+'econ-v0.3.2');
const baseHash='2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c';
const specHash='b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6';
const hash=b=>createHash('sha256').update(b).digest('hex');
const digest=p=>hash(readFileSync(p)),read=p=>JSON.parse(readFileSync(p));
const put=(p,obj)=>writeFileSync(p,JSON.stringify(obj,null,2)+'\n',{flag:'wx'});
const at=()=>new Date().toISOString(), startTime=performance.now();
const elapsed=t=>Math.round((performance.now()-t)*1000)/1000;
const mode='mode_multi_abyss',band='band_bonus',profiles=read(join(root,'client/data/styles.json'));
const policy={observation:11.823,boss:26,normal:12,minimum:7,other:5.9,
  costs:{buy:12.1,sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,end:0}};
const sources=['tools/joint_executable_candidates.mjs','tools/desktop_candidates.mjs',kit+'/bridge/alpha_ark.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
  'tools/train-alliance.mjs','lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/seven-cache.mjs',
  'lib/seven-linear.mjs','lib/court-layout.mjs','lib/study.mjs',models+'placement.onnx',models+'scorer.onnx',
  kit+'/harness/adapters/alpha_layout.py','.runtime/alpha/training/demo/upeval_ai.mjs',
  '.runtime/alpha/training/econ/full/attn/attn.mjs','.runtime/alpha/training/econ/full/cands.mjs',
  '.runtime/alpha/data/pool/diy_pool.json','.runtime/engine/tools/ai/run-match.mjs',
  '.runtime/engine/server/match/bot.js','.runtime/engine/server/match/Match.js'];
const locks=Object.fromEntries(sources.map(p=>[p,digest(join(root,p))]));
assert.equal(digest(official),baseHash);
assert.equal(digest(official+'.json'),specHash);
assert.equal(locks[models+'placement.onnx'],'2a8cbd5a327059b07c864c7ef94925bb5dc3fdd83dd8a3096151ce5ee5e6184e');
assert.equal(locks[models+'scorer.onnx'],'b1d909bf976b12d7bd31765ad46097e35778e9d2510d5cb2f205a117e49f2723');
const spec=read(official+'.json');
const size=4*spec.tensors.reduce((n,[,shape])=>n+shape.reduce((p,x)=>p*x,1),0);
const code=digest(new URL(import.meta.url));
const jobs=Array.from({length:38},(_,index)=>({index,style:index<26?ids[index%13]:'xiexu',start:first+index*500}));
assert.equal(new Set(ids).size,13);
const planFile=join(out,'plan.json');
assert.equal(locks[kit+'/bridge/alpha_ark.mjs'],'a6750a6c713d4201b69691caeaee679bc59a996a0332da6c51fc192fc40aefdf');
const original='ce8db946fed15f1ae94c0d1fcf701ae9afb7d5e896cbf8ff01ba7fb4a2b86d40';
const plan={code,original,balanced:26,special:12,projection:'engine tiles and private shop, desktop pre-filter, dice rerank, 078 clock + style',version,mode,band,team:['legacy','legacy','legacy'],baseHash,specHash,locks,policy,jobs,span:500,
  priority:'below_normal',workers:2,modeledClock:'train-alliance + singleton actions',
  entry:'first eligible by commander, bonds and core pool. No rerolls after the first match.',
  evaluation:'paired main victory; hidden, final formation, formed wins, survival and regressions reported separately'};
function model(file,arm){
  const data=readFileSync(file);
  assert.deepEqual(read(file+'.json'),spec);
  assert.equal(data.length,size);
  const sha256=hash(data);
  if(arm==='baseline')assert.equal(sha256,baseHash);
  else assert.notEqual(sha256,baseHash,'candidate is identical to 032');
  const weights=new Float32Array(data.buffer.slice(data.byteOffset,data.byteOffset+size));
  assert.ok(weights.every(Number.isFinite));
  return {sha256,schema:digest(file+'.json'),size};
}
function low(pid){setPriority(pid,constants.priority.PRIORITY_BELOW_NORMAL);}
const hostUrl=new URL('../lib/desktop-onnx.mjs',import.meta.url).href;
const adapterUrl=new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;
const relayUrl=new URL('../lib/relay-coop.mjs?offline-challenger',import.meta.url).href;
function replace(text,key,value){
  assert.equal(text.split(key).length,2,key);
  return text.replace(key,()=>value);
}
async function init({file,arm,identity,buffer}){
  assert.deepEqual(model(file,arm),identity);
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);
  assert.equal(data.config.version.id,version);
  setData(data);
  rememberOfficialBounds(data);
  const rules=data.config.modes[mode];
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  let loaded;
  globalThis.compareWeight=file;
  globalThis.verifyLoaded=net=>{
    assert.equal(loaded,undefined);
    assert.equal(net.path,file);
    assert.deepEqual(net.spec,spec);
    // All tensor views share loadAttn's complete f32 allocation.
    const bytes=Buffer.from(net.emb.buffer);
    assert.equal(bytes.length,size);
    loaded=hash(bytes);
    assert.equal(loaded,identity.sha256);
  };
  const hook=registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(![relayUrl,hostUrl,adapterUrl].includes(url))return r;
    let src=Buffer.from(r.source).toString();
    const edit=(a,b)=>{src=replace(src,a,b);};
    if(url===relayUrl){
      edit('async function loadAI(data,gpu)','export async function loadAI(data,gpu)');
      edit("const net=path('ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0');","const net=globalThis.compareWeight;");
      edit('ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131',identity.sha256);
      edit(specHash,identity.schema);
    }else if(url===hostUrl)edit('await simulator(experiment)','await experiment()');
    else{
      edit('const NET = A.loadAttn(cfg.net);','const NET = A.loadAttn(cfg.net); globalThis.verifyLoaded(NET);');
      edit('const { a } = choose(m, ps, phase, cands);',
        'cands=globalThis.relay.filter(ps,phase,cands,C,m.round); if(!cands.length)return null; const { a } = choose(m, ps, phase, cands);');
      edit('const ok = C.apply(m, ps, c);',
        'const ok = globalThis.relay.apply(m,ps,c,C); if(!ok)return null;');
      // The stock relay sees only decisions with at least two options.
      edit('if (cfg.logSteps) S.steps.push(', "if (cands.length===1 && (phase==='econ'||phase==='offer')) globalThis.relay.pick(m,ps,cands,[0],0,true); if (cfg.logSteps) S.steps.push(");
    }
    return {...r,source:src};
  }});
  let ai,timeLimit;
  try{
    const relay=await import(relayUrl);
    const {nativeSimulator}=await import(hostUrl);
    timeLimit=relay.timeLimit;
    ai=await nativeSimulator(()=>relay.loadAI(data,null),buffer);
    assert.equal(ai.net,file);
    assert.equal(loaded,identity.sha256);
  }finally{hook.deregister();}
  async function play(s,seed,expected){
    const begin=performance.now(),rounds=[],trace=[],errors=[];
    const initial={...ai.stats};
    globalThis.arkMemo=inferenceMemo();
    let end,round=0,left,biased,sold;
    let panel,blocked;
    globalThis.relay={band,
      filter(ps,phase,cands,C,r){
        if(blocked)return [];
        panel=projected(ps,phase,cands,C);
        if(!panel.legal.length)blocked={round:r,phase,removed:panel.removed,reason:'empty'};
        return panel.legal;
      },
      apply(m,ps,c,C){
        const ok=applyProjected(m,ps,c,C);
        if(!ok)blocked={round:m.round,phase:panel.phase,action:c.act,reason:'rejected'};
        return ok;
      },
      pick(m,ps,cands,logits,best,single=false){
      assert.equal(ps.seat,0);
      assert.ok(logits.every(Number.isFinite));
      const cfg=rules.rounds[m.round];
      if(round!==m.round){
        round=m.round;
        left=cfg.prepTime-policy.observation;
        sold=new Set();
        biased=false;
      }
      const rawBest=best;
      const guard=rerank(panel,logits,best);
      best=guard?.index??best;
      const base=cands[best].act,stop=timeLimit(left,cfg.isBoss,cands,best,ps.deployCount,false);
      const reserve=cfg.isBoss?policy.boss:policy.normal;
      const endIndex=cands.findIndex(c=>c.act.kind==='end');
      const cut=ps.deployCount>0&&endIndex>=0&&left<reserve+Math.max(policy.minimum,policy.costs[base.kind]??policy.other);
      assert.equal(stop,cut?endIndex:null);
      const i=stop??(biased?best:desktopPick(s,ps,cands,best,sold)),a=cands[i].act;
      if(a.kind==='buy'&&i!==best)biased=true;
      if(a.kind==='sell'){
        const p=ps.find(a.uid)?.piece;
        if(p?.kind==='chess')sold.add(ps.gd.baseIdOf(p.id));
      }
      const cost=policy.costs[a.kind]??policy.other;
      trace.push({round,phase:panel.phase,removed:panel.removed,options:cands.map(c=>c.act),
        scores:Array.from(logits),rawBest,afterGuard:best,guard:guard?.candidateGuard??null,selectedIndex:i,
        equipment:panel.temp?.slice(0,5).map(p=>p&&({uid:p.uid,kind:p.kind,id:p.id})),preparation:cfg.prepTime,reserve,left:+left.toFixed(3),cost,
        base,selected:a,candidates:cands.length,top:logits[best],single,cut:cut&&best!==i,
        styled:!cut&&best!==i,deploy:ps.deployCount,withoutEnd:endIndex<0});
      left-=cost;
      return i;
    }};
    const strategy={id:'challenger',base:ai.strategy,pickBand:()=>band,*prepEnd(m,ps){
      yield* ai.strategy.prepEnd(m,ps);
      const on=new Set([...ps.board.values()].filter(p=>p?.kind==='chess').map(p=>ps.gd.chess(p.id).name));
      rounds.push({round:m.round,lp:ps.lp,formed:formation(s,ps,s.id==='court'?inspectCourt(ps):null),
        layers:ps.bonds[s.main]?.active?(ps.bonds[s.main].layers??0):0,
        deployed:ps.deployCount,cap:ps.deployCap,cores:s.core.filter(n=>on.has(n)).length});
    }};
    const game=new Match({mode:'coop',roomCode:'OFFLINE',seed,modeId:mode,data,
      scheduler:new VirtualScheduler(),difficulty:rules.difficulty,
      seats:[0,1,2,3].map(seat=>({seat,playerId:'ai_'+seat,name:'Seat '+seat,isBot:true,connected:true})),
      botRehearsal:0,botStrategy:'legacy',botStrategySeats:{0:strategy},send:()=>true,broadcast(){},
      onEnd:v=>{end=v;},log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
    try{
      const ps=game.order[0];
      ai.setup(game,ps);
      game.start();
      assert.ok(!game.isSolo&&!game.soloUntimed&&game.order.length===4);
      for(let i=0;i<500&&!game.order.every(p=>p.bandId);i++)assert.ok(game.sched.runNext());
      assert.ok(game.order.every(p=>p.bandId)&&game.round<2&&!trace.length);
      const bots=[0,1,2,3].map(i=>(game.seatBots[i]??game.bot).id);
      assert.deepEqual(bots,['challenger',...plan.team]);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      const opening={modeId:game.gd.modeId,stage:game.stageId,boss:game.bossId,bands:game.order.map(p=>p.bandId),
        disabled:[...game.disabledBonds],staticOff:rules.inactiveBondIds,bots};
      const reason=ps.bandId!==band?'commander':!playable(s,game)?'bonds':!s.core.every(n=>pool.has(n))?'pool':null;
      if(expected){
        assert.equal(reason,null,'candidate cannot change entry seed');
        assert.deepEqual(opening,expected);
      }
      if(reason)return {seed,reason,ms:elapsed(begin)};
      const setupMs=elapsed(begin),run=performance.now();
      assert.ok(await runMatch(game,()=>!!end||!!blocked));
      if(blocked)return {seed,opening,loaded,trace,rounds,blocked,timing:{setupMs,matchMs:elapsed(run),gameMs:elapsed(begin)},
        result:{verified:false,decisions:trace.length}};
      const state=ai.stateOf(ps);
      assert.deepEqual(errors,[]);
      assert.deepEqual(state.errs,[]);
      assert.ok(!game.errorCount&&state.rounds.every(r=>!r.fails));
      assert.ok(end&&end.modeId===mode&&end.players.length===4&&trace.length&&rounds.length);
      const seat=end.players.find(p=>p.seat===0);
      assert.equal(seat.bandId,band);
      const layouts=ai.stats.layouts-initial.layouts;
      assert.ok(layouts>0&&globalThis.arkMemo.stats.econ>0);
      const n=f=>trace.filter(f).length;
      return {seed,opening,loaded,trace,rounds,timing:{setupMs,matchMs:elapsed(run),gameMs:elapsed(begin)},
        result:{verified:true,guards:n(r=>!!r.guard),removed:trace.reduce((t,r)=>t+r.removed.length,0),
          forced:n(r=>r.withoutEnd),win:!!end.victory,hidden:!!end.hiddenCleared,passed:end.roundsPassed,
          alive:!!ps.alive,seatRounds:seat.roundsPassed,life:seat.lp,layouts,
          restored:ai.stats.restored-initial.restored,decisions:trace.length,scored:n(r=>!r.single),
          cutoffs:n(r=>r.cut),styleChanges:n(r=>r.styled),overBudget:n(r=>r.left-r.cost<r.reserve),
          unsupportedLinks:n(r=>['link','skipOffer'].includes(r.selected.kind)),
          formed:rounds.at(-1).formed,ever:rounds.some(r=>r.formed),target:rounds.at(-1).layers,
          cores:rounds.at(-1).cores,peak:Math.max(...rounds.map(r=>r.layers)),memo:globalThis.arkMemo.stats}};
    }finally{game.dispose();}
  }
  return async job=>{
    const s=profiles.find(s=>s.id===job.style&&s.status==='rules'),rejected=[];
    assert.ok(s);
    for(let seed=job.seed??job.start;seed<job.start+plan.span;seed++){
      const answer=await play(s,seed,job.opening);
      if(!answer.reason)return {index:job.index,style:s.id,start:job.start,rejected,...answer};
      rejected.push(answer);
    }
    throw Error('No admissible opening for '+job.style);
  };
}

const rowPath=(arm,j)=>join(out,armDir(arm),String(j.index).padStart(2,'0')+'.json');
function check(r,j,run){
  assert.equal(r.code,run.code);
  assert.equal(r.plan,run.plan);
  assert.equal(r.loaded,run.identity.sha256);
  assert.equal(r.start,j.start);
  assert.equal(r.index,j.index);
  assert.equal(r.style,j.style);
  assert.equal(r.seed,j.seed??j.start+r.rejected.length);
  assert.ok(r.seed>=j.start&&r.seed<j.start+plan.span);
  assert.equal(r.trace.length,r.result.decisions);
  if(j.opening)assert.deepEqual(r.opening,j.opening);
  return r;
}
function loadRows(arm){
  const run=read(join(out,armDir(arm),'run.json'));
  assert.equal(run.plan,digest(planFile));
  assert.equal(run.code,code);
  if(arm==='baseline')assert.equal(run.identity.sha256,baseHash);
  else assert.notEqual(run.identity.sha256,baseHash);
  return jobs.map(j=>check(read(rowPath(arm,j)),arm==='candidate'?{...j,seed:read(rowPath('baseline',j)).seed}:j,run));
}
async function execute(arm,file){
  const baseline=arm==='candidate'?loadRows('baseline'):null;
  const dir=join(out,armDir(arm));
  mkdirSync(dir,{recursive:true});
  const identity=model(file,arm),meta=join(dir,'run.json');
  const stamp={arm,identity,plan:digest(planFile),code,node:process.version};
  if(!existsSync(meta))put(meta,stamp);
  assert.deepEqual(read(meta),stamp,'This arm is already locked. No substitutions.');
  const queue=[];
  for(const j of jobs){
    const b=baseline?.[j.index],next=b?{...j,seed:b.seed,opening:b.opening}:j;
    if(existsSync(rowPath(arm,j)))check(read(rowPath(arm,j)),next,stamp);
    else queue.push(next);
  }
  if(!queue.length){console.log(arm,'already complete');return;}
  const count=Math.min(2,queue.length),hosts=[],workers=[];
  globalThis.challengerLow=low;
  const api=registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==hostUrl)return r;
    const mark='const lines=createInterface({input:child.stdout});';
    return {...r,source:replace(Buffer.from(r.source).toString(),mark,'globalThis.challengerLow(child.pid); '+mark)};
  }});
  const {placementHost}=await import(hostUrl);
  api.deregister();
  const launchedAt=at(),starts=[];
  try{
    await Promise.all(Array.from({length:count},(_,id)=>new Promise((resolveDone,reject)=>{
      const host=placementHost();
      hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{file,arm,identity,buffer:host.buffer}});
      workers.push(w);
      let job,t,done=false;
      function more(){
        job=queue.shift();
        if(!job){done=true;resolveDone();return;}
        t=performance.now();
        w.postMessage(job);
      }
      w.on('error',reject);
      w.on('exit',status=>{if(!done)reject(Error('Premature worker exit '+status));});
      w.on('message',msg=>{
        try{
          if(msg.placement)return host.post(msg.placement);
          if(msg.ready){starts.push(msg.startupMs);return more();}
          const row=check({...msg,code,plan:stamp.plan,jobMs:elapsed(t)},job,stamp);
          put(rowPath(arm,job),row);
          console.log(arm,row.index,row.style,'ms',row.jobMs);
          more();
        }catch(e){reject(e);}
      });
    })));
  }finally{
    await Promise.all(workers.map(w=>w.terminate()));
    for(const h of hosts)h.close();
  }
  const rows=loadRows(arm);
  put(join(dir,'completed.json'),{launchedAt,ended:at(),totalMs:elapsed(startTime),startupMs:starts,
    rows:rows.length,files:jobs.map(j=>digest(rowPath(arm,j)))});
}
function report(){
  const a=loadRows('baseline'),b=loadRows('candidate');
  for(const [i,x] of a.entries()){
    assert.deepEqual(x.opening,b[i].opening);
    assert.equal(x.seed,b[i].seed);
  }
  for(const arm of ['baseline','candidate']){
    const stamp=read(join(out,armDir(arm),'completed.json'));
    assert.deepEqual(stamp.files,jobs.map(j=>digest(rowPath(arm,j))));
  }
  function stats(rows){
    const blocked=rows.filter(r=>!r.result.verified).length;
    rows=rows.filter(r=>r.result.verified);
    const n=f=>rows.filter(r=>f(r.result)).length;
    const sum=k=>rows.reduce((t,x)=>t+x.result[k],0);
    return {blocked,guards:sum('guards'),removed:sum('removed'),forced:sum('forced'),n:rows.length,main:n(r=>r.win),hidden:n(r=>r.hidden),alive:n(r=>r.alive),
      formed:n(r=>r.formed),formedWins:n(r=>r.formed&&r.win),ever:n(r=>r.ever),
      decisions:sum('decisions'),scored:sum('scored'),cutoffs:sum('cutoffs'),styleChanges:sum('styleChanges'),
      layouts:sum('layouts'),restored:sum('restored'),overBudget:sum('overBudget'),unsupportedLinks:sum('unsupportedLinks')};
  }
  const pairs=a.map((x,i)=>({style:x.style,seed:x.seed,baseline:x.result,candidate:b[i].result}));
  const valid=pairs.filter(x=>x.baseline.verified&&x.candidate.verified);
  const changed=k=>({gains:valid.filter(x=>!x.baseline[k]&&x.candidate[k]).map(x=>x.seed),
    losses:valid.filter(x=>x.baseline[k]&&!x.candidate[k]).map(x=>x.seed)});
  const totals={baseline:stats(a),candidate:stats(b)};
  const cohorts=[[0,26],[26,38]].map(([lo,hi])=>{
    const matched=a.map((_,i)=>i).slice(lo,hi).filter(i=>a[i].result.verified&&b[i].result.verified);
    return {lo,hi,paired:matched.length,baseline:stats(matched.map(i=>a[i])),candidate:stats(matched.map(i=>b[i]))};
  });
  const summary={cohorts,mode,band,code,plan:digest(planFile),baseHash,candidateHash:b[0].loaded,totals,
    rejected:a.reduce((n,x)=>n+x.rejected.length,0),main:changed('win'),hidden:changed('hidden'),
    formed:changed('formed'),byStyle:ids.map(style=>({style,baseline:stats(a.filter(x=>x.style===style)),
      candidate:stats(b.filter(x=>x.style===style))})),pairs};
  const file=join(out,variant==='candidate'?'summary.json':variant+'-summary.json');
  if(!existsSync(file))put(file,summary);
  else assert.deepEqual(read(file),summary);
  console.log(JSON.stringify(totals));
}

if(!isMainThread){
  const run=await init(workerData);
  parentPort.on('message',async job=>parentPort.postMessage(await run(job)));
  parentPort.postMessage({ready:true,startupMs:elapsed(startTime)});
}else{
  low(0);
  Object.assign(process.env,{OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1',MKL_NUM_THREADS:'1'});
  const [cmd,arg,...rest]=process.argv.slice(2);
  assert.equal(rest.length,0);
  if(cmd==='--register'){
    mkdirSync(out,{recursive:true});
    if(!existsSync(planFile))put(planFile,plan);
    assert.deepEqual(read(planFile),plan);
    console.log('registered',jobs.length,digest(planFile));
  }else{
    assert.deepEqual(read(planFile),plan);
    if(cmd==='--baseline'&&!arg)await execute('baseline',official);
    else if(cmd==='--candidate'){
      const frozen=read(join(experiment,'selection.json'));
      assert.equal(frozen.reference,baseHash);
      assert.equal(frozen.deployment,false);
      assert.match(frozen.name,/^[a-z0-9_-]+$/i);
      if(variant==='candidate')assert.equal(frozen.sha256,original);
      const file=join(experiment,'weights',frozen.name,'model');
      if(arg)assert.equal(resolve(arg),file);
      assert.equal(digest(file),frozen.sha256,'Unregistered candidate');
      await execute('candidate',file);
    }
    else if(cmd==='--report'&&!arg)report();
    else throw Error('Use --register | --baseline | --candidate | --report');
  }
}
