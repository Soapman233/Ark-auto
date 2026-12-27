// Standard four-seat simulation only. The CLI is pinned to a single training allocation.
// Production selection and network weights stay untouched. No live client is loaded.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, existsSync, mkdirSync, readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {Worker, isMainThread, parentPort, workerData} from 'node:worker_threads';
import {setPriority, constants} from 'node:os';
import {registerHooks} from 'node:module';
import {suggest, schema} from './desktop_alliance.mjs';
import {version} from '../lib/study.mjs';

const root = name => new URL('../'+name,import.meta.url);
const dir = 'runs/desktop/assessment062/training/';
const artifact = name => root(dir+name);
const read = url => JSON.parse(readFileSync(url,'utf8'));
const hash = url => createHash('sha256').update(readFileSync(url)).digest('hex');
const save = (name,data) => writeFileSync(artifact(name),JSON.stringify(data,null,2)+'\n',{flag:'wx'});
const now = () => new Date().toISOString();
const mode='mode_multi_funny', band='band_bonus', width=500;
const styles='xiexu sargon leithanien vision siracusa kjerag ursus precision iberia yan'.split(' ');
export const jobs=Object.freeze(styles.map((style,i)=>Object.freeze({
  style,start:926100000+i*width,split:'standard_train062'
})));
export function validateJob(job,index) {
  assert.ok(Number.isSafeInteger(index)&&index>=0&&index<jobs.length);
  assert.deepEqual(job,jobs[index]);
}
export function gate(kind,left,boss,guided) {
  assert.ok(kind==='buy'||kind==='offer');
  assert.ok(Number.isFinite(left));
  const required=(boss?26:12)+(kind==='buy'?12.1:27);
  const eligible=left>=required,adopted=eligible&&guided;
  return {required,eligible,adopted,reasons:!eligible?['insufficient_time']:guided?[]:['control']};
}

// Keep the original best action, including a possible end or refresh. Filter only
// the competing actions, so a field suggestion cannot mask a legal card.
export function cardOnly(cands,logits,best,rank) {
  const map=[];
  cands.forEach(({act},i)=>{
    if(i===best||act.kind==='buy'||act.kind==='offer')map.push(i);
  });
  if(map.length<2)return null;
  const q=rank(map.map(i=>cands[i]),map.map(i=>logits[i]),map.indexOf(best));
  if(!q||!['buy','offer'].includes(q.kind))return null;
  const index=map[q.index];
  assert.ok(index!==best&&cands[index].act===q.action&&q.kind===q.action.kind);
  return {...q,index};
}

function trace(){
  const events=[],skipCounts={},roundStats=new Map();
  let pending=null,slotRef=null,slotData=null;
  function acc(round){
    if(!roundStats.has(round))roundStats.set(round,{choices:0,skip:{},eligible:false,cutoffs:0});
    return roundStats.get(round);
  }
  function choose(ctx) {
    const {s,m,ps,cands,logits,best,sold,i,stop,left,boss,decision,guided,fixture}=ctx;
    assert.equal(pending,null);
    const r=acc(m.round);
    r.choices++;
    if(stop!==null&&stop!==best)r.cutoffs++;
    const skip=why=>{
      r.skip[why]=(r.skip[why]??0)+1;
      skipCounts[why]=(skipCounts[why]??0)+1;
      return i;
    };
    if(r.eligible)return skip('round_already_selected');
    if(stop!==null)return skip('native_time_limit');
    if(i!==best)return skip('native_priority');
    const q=cardOnly(cands,logits,best,(subset,scores,k)=>suggest(s,m,ps,subset,scores,k,sold));
    if(!q)return skip('no_card_suggestion');
    const policy=gate(q.kind,left,boss,guided);
    const index=policy.adopted?q.index:i;
    const row=structuredClone({round:m.round,decision,proposal:q.kind,name:q.name,action:q.action,
      original:cands[i].act,selected:cands[index].act,x:q.x,boss,...policy,fixture:fixture(q)});
    events.push(row);
    r.eligible=policy.eligible;
    pending=row;
    const a=row.selected;
    slotRef=a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0].slots[a.idx]:null;
    slotData=slotRef?{id:slotRef.id,kind:slotRef.kind,soldBefore:!!slotRef.sold,
      price:a.kind==='buy'?ps.priceOf(slotRef):slotRef.price??0}:null;
    if(row.selected.kind==='end')applied(m,ps,row.selected,null);
    return index;
  }
  function applied(m,ps,action,ok) {
    if(!pending)return; // Includes forced single-action turns outside the network chooser.
    const e=pending,me=e.fixture.state.self;
    assert.equal(ps.seat,0);assert.equal(m.round,e.round);
    assert.deepEqual(action,e.selected);
    const end=action.kind==='end';
    if(!end)assert.equal(typeof ok,'boolean');
    e.receipt={round:m.round,decision:e.decision,action:structuredClone(action),
      source:end?'end':'C.apply',ok,slot:slotRef?{...slotData,soldAfter:!!slotRef.sold}:null,
      fundsBefore:me.funds,fundsAfter:ps.funds,delta:ps.funds-me.funds,
      handAfter:ps.hand.map(p=>p?{id:p.id,uid:p.uid,kind:p.kind}:null),
      offersAfter:ps.offers?.length??0,shopSoldAfter:ps.shop.slots.map(p=>p?.sold??null)};
    pending=null;
  }
  function finish(seat,end,rounds){
    assert.equal(pending,null);
    assert.ok(!end.hiddenReached&&!end.hiddenCleared);
    for(const r of rounds)r.selection=acc(r.round);
    return {rounds,events,skipCounts,lpLost:seat.stats.lpLost,leaks:seat.stats.leaks,
      lateAttempts:events.filter(e=>!e.eligible).length,
      stale:events.filter(e=>e.adopted&&(!e.eligible||e.receipt.round!==e.round)).length};
  }
  return {choose,applied,finish};
}

// Reuse setup/play, including timeLimit, desktopPick, legality filtering, and all
// original success checks. Never execute the alliance trainer's main or pair loop.
export function instrumentTrainer(source) {
  function unique(s) {
    assert.equal(source.split(s).length,2,'unexpected source anchor: '+s);
    return source.indexOf(s);
  }
  const cut=unique('  return async function pair({start,style,split})');
  source=source.slice(0,cut)+'  return play;\n}\nexport {setup,profiles,inferenceMemo};\n';
  unique('async function play(s,seed,guided){');
  source=source.replace('async function play(s,seed,guided){',`async function play(s,seed,guided){
    const sample=globalThis.standardTrace();
    globalThis.standardApplied=sample.applied;`);
  const lo=unique('      if(!first&&i===best&&stop===null){');
  const hi=unique('      const a=cands[i].act;');
  const view=source.slice(unique('            const state=fromEngine(m,ps);'),unique('            first.fixture=structuredClone'));
  source=source.slice(0,lo)+`      i=sample.choose({s,m,ps,cands,logits,best,sold,i,stop,left,boss:!!cfg.isBoss,
        decision:decisions,guided,fixture(q){
${view}
          return {state,kw:{phase:q.kind==='offer'?'offer':'econ',stats:{...ai.stateOf(ps).st},
            fielded,benched,frozen},sold:[...sold],biased,left,priorLp:rounds.at(-1)?.lp??null};
        }});
`+source.slice(hi);
  unique('rounds.push({lp:ps.lp');
  source=source.replace('rounds.push({lp:ps.lp',
    'rounds.push({on:[...on],funds:ps.funds,lpLost:ps.stats.lpLost,leaks:ps.stats.leaks,lp:ps.lp');
  unique('hidden:!!end.hiddenCleared');
  source=source.replace('hidden:!!end.hiddenCleared','hidden:null,...sample.finish(seat,end,rounds)');
  return source;
}
export function instrumentAdapter(source) {
  const anchor='const ok = C.apply(m, ps, c);';
  assert.equal(source.split(anchor).length,2);
  return source.replace(anchor,anchor+' globalThis.standardApplied(m,ps,c.act,ok);');
}
async function engine(buffer) {
  const trainer=root('tools/train-alliance.mjs').href;
  const adapter=root('.runtime/alpha/training/demo/upeval_ai.mjs').href;
  globalThis.standardTrace=trace;
  let adapters=0;
  const hook=registerHooks({load(url,ctx,next){
    const original=next(url,ctx);
    if(url!==trainer&&url!==adapter)return original;
    const source=Buffer.from(original.source).toString('utf8');
    if(url===adapter)adapters++;
    return {...original,source:url===trainer?instrumentTrainer(source):instrumentAdapter(source)};
  }});
  try{
    const {setup,profiles,inferenceMemo}=await import(trainer);
    const play=await setup({mode,band,buffer});
    assert.equal(adapters,1);
    return async job=>{
      const s=profiles.find(p=>p.id===job.style&&p.status==='rules');
      assert.ok(s);
      for(let seed=job.start;seed<job.start+width;seed++){
        globalThis.arkMemo=inferenceMemo();
        const base=await play(s,seed,false);
        if(!base)continue;
        globalThis.arkMemo=inferenceMemo();
        const guided=await play(s,seed,true);
        globalThis.arkMemo=inferenceMemo();
        const replay=await play(s,seed,false);
        assert.deepEqual(base.opening,guided.opening);
        let replayOk=true;
        try {assert.deepEqual(base,replay);} catch(e){if(e.code!=='ERR_ASSERTION')throw e;replayOk=false;}
        return {version,mode,band,...job,seed,opening:base.opening,base:base.result,
          guided:guided.result,replay:replay?.result??null,replayOk};
      }
      throw Error('No eligible opening in the registered block for '+job.style);
    };
  }finally{hook.deregister();}
}

function plan() {
  const range=read(artifact('03-audit/range.json'));
  assert.deepEqual(range.jobs,jobs);
  assert.equal(range.mode,mode);assert.equal(range.version,version);
  assert.equal(range.hiddenRound,null);assert.equal(range.eligibleCount,10);
  const files=['tools/train-standard-cards.mjs','tools/train-alliance.mjs','tools/ark_style_coverage.mjs',
    'tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
    'lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs','lib/seven-cache.mjs','lib/study.mjs',
    '.runtime/ark-full/ArkHarness/bridge/screen.mjs','.runtime/alpha/training/demo/upeval_ai.mjs',
    '.runtime/engine/server/match/player/prep.js','.runtime/engine/server/match/player/economy.js',
    '.runtime/engine/server/match/results.js',dir+'03-audit/range.json'];
  return {id:'standard-train-062',baseline:'deb2c24',version,mode,band,hiddenRound:null,
    split:'standard_train062',trainingOnly:true,deploy:false,node:process.version,workerCount:1,
    range:range.rangeHalfOpen,width,jobs,inputs:schema,
    allocation:'First playable opening before any action, in each disjoint 500-seed block. No replacement or retraining.',
    candidate:'Each real prep round: require native timeLimit null and desktopPick unchanged. Keep original best plus legal buy/offer alternatives only. Apply native suggest to that list, mapping back to original indices. No second eligible proposal per round.',
    schedule:'From original observation and phaseSeconds. Min seconds = (boss ? 26 : 12) + (buy ? 12.1 : 27). Keep insufficient-time events, do not apply. Allow first eligible opportunity per round.',
    branches:'Reset inferenceMemo before base, guided and replay. Original actions on base/replay. Adopt every eligible round on guided. No 061 features, gate or weights.',
    observation:'C.apply result immediately after selected action, before offer cleanup. End is control flow. LP lost and leaks from seat.stats. hidden is null. stale measures accepted actions outside the protected round or time window.',
    sha256:Object.fromEntries(files.map(p=>[p,hash(root(p))]))};
}
function verify(row,i) {
  const job=jobs[i];
  validateJob({style:row.style,start:row.start,split:row.split},i);
  assert.equal(row.mode,mode);assert.equal(row.band,band);assert.equal(row.version,version);
  assert.equal(row.opening.modeId,mode);assert.equal(row.opening.bands[0],band);
  assert.equal(row.opening.bands.length,4);
  assert.ok(Number.isInteger(row.seed)&&row.seed>=job.start&&row.seed<job.start+width);
  for(const side of ['base','guided','replay']){
    const y=row[side],seen=new Set();
    assert.equal(y.hidden,null);assert.equal(y.stale,0);
    assert.ok(y.rounds.length>0&&Number.isFinite(y.lpLost)&&Number.isFinite(y.leaks));
    for(const e of y.events){
      assert.ok(!seen.has(e.round));
      assert.equal(e.fixture.state.match.round,e.round);
      assert.equal(e.fixture.state.config.modeId,mode);
      assert.equal(e.fixture.state.self.bandId,band);
      assert.equal(e.x.length,schema.length);
      const rule=gate(e.proposal,e.fixture.left,e.boss,side==='guided');
      for(const k of Object.keys(rule))assert.deepEqual(e[k],rule[k]);
      if(e.eligible)seen.add(e.round);
      assert.deepEqual(e.selected,e.adopted?e.action:e.original);
      assert.deepEqual(e.receipt.action,e.selected);
      assert.equal(e.receipt.delta,e.receipt.fundsAfter-e.receipt.fundsBefore);
    }
  }
  if(row.replayOk)assert.deepEqual(row.base,row.replay);
}
async function run() {
  assert.ok(!existsSync(artifact('pairs/')),'Already started. Use --check.');
  mkdirSync(artifact('pairs/'));
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  for(const k of ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'])process.env[k]='1';
  const {placementHost}=await import('../lib/desktop-onnx.mjs');
  const startedUtc=now(),rows=[];
  let host,worker,timer;
  try{
    host=placementHost();
    worker=new Worker(new URL(import.meta.url),{workerData:{standard062:true,buffer:host.buffer}});
    await new Promise((resolve,reject)=>{
      timer=setTimeout(()=>reject(Error('15 minute simulation limit')),900000);
      function send(){
        const i=rows.length;
        if(i===jobs.length)return resolve();
        validateJob(jobs[i],i);
        console.log(now(),'start',jobs[i].style,jobs[i].start);
        worker.postMessage(jobs[i]);
      }
      worker.once('error',reject);
      worker.once('exit',code=>reject(Error('Unexpected offline thread exit '+code)));
      worker.on('message',r=>{
        try{
          if(r.placement)return host.post(r.placement);
          if(r==='ready')return send();
          const i=rows.length,name='pairs/'+jobs[i].start+'.json';
          save(name,r);
          verify(r,i);
          rows.push({name,at:now(),seed:r.seed,style:r.style,replayOk:r.replayOk,sha256:hash(artifact(name))});
          console.log(now(),'saved',i+1,r.seed,r.replayOk,r.guided.events.filter(e=>e.adopted).length);
          send();
        }catch(e){reject(e);}
      });
    });
  }catch(e){
    save('failure.json',{at:now(),error:String(e.stack??e),completed:rows.length});
    throw e;
  }finally{
    clearTimeout(timer);
    if(worker)await worker.terminate();
    host?.close();
    save('run-log.json',{startedUtc,finishedUtc:now(),registration:hash(artifact('registration.json')),rows});
  }
}
async function main(op){
  assert.ok(['--seal','--run','--check'].includes(op)&&process.argv.length===3);
  const spec=plan();
  if(op==='--seal'){
    assert.ok(!existsSync(artifact('pairs/')));
    save('registration.json',{lockedUtc:now(),...spec});
    save('seal.json',{sha256:hash(artifact('registration.json'))});
  }
  const {lockedUtc,...stored}=read(artifact('registration.json'));
  const sig=hash(artifact('registration.json'));
  assert.equal(read(artifact('seal.json')).sha256,sig);
  assert.deepEqual(spec,stored);
  console.log('Registration',lockedUtc,sig);
  if(op==='--run')await run();
  if(op!=='--seal'){
    const log=read(artifact('run-log.json'));
    assert.equal(log.registration,sig);
    assert.equal(log.rows.length,10);
    assert.equal(readdirSync(artifact('pairs/')).length,10);
    log.rows.forEach((r,i)=>{
      const path=artifact('pairs/'+jobs[i].start+'.json');
      assert.equal(hash(path),r.sha256);verify(read(path),i);
    });
    console.log('PASS',log.rows.length,'standard training openings');
  }
}
if(!isMainThread&&workerData?.standard062){
  const pair=await engine(workerData.buffer);
  let position=0;
  parentPort.on('message',async job=>{
    validateJob(job,position++);
    parentPort.postMessage(await pair(job));
  });
  parentPort.postMessage('ready');
}else if(process.argv[1]===fileURLToPath(import.meta.url))await main(process.argv[2]);
