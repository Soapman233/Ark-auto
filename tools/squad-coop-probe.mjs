// Local, four simulated seats. No desktop worker, game, ADB or network.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {Worker,isMainThread,parentPort,workerData} from 'node:worker_threads';
import {create,features,tag} from '../lib/squad-plan.mjs';
import {required} from '../lib/preset-policy.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {rankScore,validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {inferenceMemo} from '../lib/seven-cache.mjs';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {version} from '../lib/study.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const outDir=join(root,'runs/desktop-lab/squad-10-coop-probe');
const frozen='660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17';
const src='runs/desktop-lab/squad-10/';
const read=p=>JSON.parse(readFileSync(join(root,p),'utf8'));
const digest=p=>createHash('sha256').update(readFileSync(join(root,p))).digest('hex');
const validModes=['mode_multi_funny','mode_multi_normal','mode_multi_hard','mode_multi_abyss'];
const phaseSeconds={buy:12.1,sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,end:0};
const observation=11.823;
const fixed=n=>Math.round(n*1000)/1000;

export function verifyModel(){
  const model=read(src+'model.json'),train=read(src+'train.json');
  assert.equal(digest(src+'model.json'),frozen);
  assert.equal(model.plan,'squad-10');
  assert.equal(model.specialist,tag);
  assert.equal(model.threshold,threshold);
  assert.equal(train.mode,'mode_single_20');
  assert.equal(train.placement,'desktop-onnx');
  assert.equal(train.weights,'econ-v0.3.0');
  assert.equal(digest('lib/bond-ranker.mjs'),model.digests['lib/bond-ranker.mjs']);
  for(const [file,hash] of Object.entries(train.sources))assert.equal(digest(file),hash,file);
  return validateRanker(model,features);
}

export function eligible(style,mode){
  assert.equal(mode.type,'MULTI');
  return required(style).every(b=>!(mode.inactiveBondIds||[]).includes(b));
}

// Only reuse the cooperative AlphaArk loader and desktop ONNX transport.
// The historical relay scorer and its feature schema never participate.
async function adapters(mode,data,buffer){
  assert.ok(validModes.includes(mode));
  const loader=new URL('../lib/relay-coop.mjs?offline-squad',import.meta.url).href;
  const host=new URL('../lib/desktop-onnx.mjs?offline-squad',import.meta.url).href;
  const api=registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==loader&&url!==host)return r;
    let code=Buffer.from(r.source).toString();
    const replace=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b);};
    if(url===loader){
      replace("const modeId='mode_multi_abyss';","const modeId='"+mode+"';");
      replace('async function loadAI(data,gpu)','export async function loadAI(data,gpu)');
    }else{
      replace('await simulator(experiment)','await experiment()');
    }
    return {...r,source:code};
  }});
  try{
    const {loadAI,timeLimit}=await import(loader);
    const {nativeSimulator}=await import(host);
    const ai=await nativeSimulator(()=>loadAI(data,null),buffer);
    const {scoreLineup}=await import('../.runtime/alpha/training/econ/score7.mjs');
    return {ai,scoreLineup,timeLimit};
  }finally{api.deregister();}
}

async function setup({mode,styleId,buffer}){
  const model=verifyModel();
  const s=read('client/data/styles.json').find(s=>s.id===styleId);
  assert.ok(s&&model.supportedStyles.includes(s.id)&&validModes.includes(mode));
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);
  assert.equal(data.config.version.id,version);
  setData(data);
  rememberOfficialBounds(data);
  const rules=data.config.modes[mode];
  assert.ok(eligible(s,rules),'目标盟约在此模式禁用');
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const {ai,timeLimit,scoreLineup}=await adapters(mode,data,buffer);
  async function play(seed,variant){
    const changes=[],rounds=[],errors=[],layoutStart={...ai.stats},log=[];
    const policy=create(s,variant,changes,rounds,model,scoreLineup);
    let end,round=0,left=0,cutoffs=0,decisions=0,scoreAt=null;
    const firstSeen=(m,phase)=>{
      if(scoreAt||!policy.metrics().first)return;
      const q=policy.metrics().first;
      const score=rankScore(model,q.x);
      scoreAt={round:m.round,phase,step:q.step,kind:q.kind,name:q.name,x:q.x,score,accept:score>threshold};
      assert.equal(scoreAt.accept,changes.length>0);
    };
    globalThis.relay={band:s.commander,pick(m,ps,cands,logits,best){
      assert.equal(ps.seat,0);
      assert.equal(m.gd.modeId,mode);
      const r=m.round,cfg=rules.rounds[r];
      if(round!==r){
        round=r;
        left=cfg.prepTime-observation;
        log.push({r,budgetSec:cfg.prepTime,reserveSec:cfg.isBoss?26:12,actions:0});
      }
      decisions++;
      const stop=timeLimit(left,cfg.isBoss,cands,best,ps.deployCount,false);
      let selected;
      if(stop!==null){cutoffs+=Number(stop!==best);selected=stop;}
      else{
        selected=policy.pick(m,ps,cands,logits,best);
        firstSeen(m,'economic');
      }
      assert.ok(Number.isInteger(selected)&&cands[selected]);
      const action=cands[selected].act;
      left-=phaseSeconds[action.kind]??5.9;
      log.at(-1).actions+=Number(action.kind!=='end');
      return selected;
    }};
    const strategy={id:'offline-squad-10',base:ai.strategy,pickBand:()=>s.commander,
      *prepEnd(m,ps){
        assert.equal(m.gd.modeId,mode);
        const n=changes.length;
        policy.layout(m,ps);
        firstSeen(m,'layout');
        const cost=(changes.length-n)*3.5;
        assert.equal(m.round,round);
        Object.assign(log.at(-1),{afterEconomySec:fixed(left),extraLayoutSec:cost,
          reserveShortfall:fixed(Math.max(0,log.at(-1).reserveSec+cost-left))});
        return yield* ai.strategy.prepEnd(m,ps);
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
      assert.ok(game.order.every(p=>p.bandId)&&game.round<2&&!decisions);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      if(ps.bandId!==s.commander||!required(s).every(b=>game.bondPlayable(b))||!s.core.every(n=>pool.has(n)))return null;
      const opening={modeId:game.gd.modeId,stage:game.stageId,boss:game.bossId,bands:game.order.map(p=>p.bandId),
        disabled:[...game.disabledBonds],staticOff:rules.inactiveBondIds};
      assert.ok(await runMatch(game,()=>!!end));
      assert.deepEqual(errors,[]);
      assert.ok(end&&end.modeId===mode&&end.players.length===4&&decisions&&rounds.length);
      const state=ai.stateOf(ps);
      assert.deepEqual(state.errs,[]);
      assert.ok(!game.errorCount&&state.rounds.every(r=>!r.fails));
      const seat=end.players.find(p=>p.seat===0);
      assert.equal(seat.bandId,s.commander);
      const {counters}=policy.metrics();
      const native=Object.fromEntries(Object.keys(ai.stats).map(k=>[k,ai.stats[k]-layoutStart[k]]));
      assert.ok(native.layouts>0);
      return {opening,win:!!end.victory,hidden:!!end.hiddenCleared,passed:end.roundsPassed,
        alive:!!ps.alive,seatRounds:seat.roundsPassed,life:seat.lp,
        target:ps.bonds[s.main]?.active?ps.bonds[s.main].layers??0:0,
        formedAtEnd:rounds.at(-1).formed,decisions,cutoffs,log,native,rounds,changes,counters,scoreAt};
    }finally{game.dispose();}
  }
  return async function pair(first){
    for(let seed=first;seed<first+500;seed++){
      checkHoldout(model,[seed],'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
      globalThis.arkMemo=inferenceMemo();
      const learned=await play(seed,'learned');
      if(!learned)continue;
      const base=await play(seed,'base');
      assert.deepEqual(base.opening,learned.opening);
      assert.equal(Boolean(learned.scoreAt?.accept),learned.changes.length>0);
      if(!learned.changes.length){
        for(const key of ['win','hidden','passed','alive','seatRounds','life','target','rounds','log'])
          assert.deepEqual(learned[key],base[key],key);
      }
      return {seed,skipped:seed-first,style:styleId,mode,learned,base};
    }
    throw Error('未找到兼容开局 '+first);
  };
}

export function aggregate(rows){
  const sum=fn=>rows.reduce((n,r)=>n+Number(fn(r)),0);
  const total=k=>({wins:sum(r=>r[k].win),alive:sum(r=>r[k].alive),hidden:sum(r=>r[k].hidden),
    formedAtEnd:sum(r=>r[k].formedAtEnd),targetSum:sum(r=>r[k].target),
    placements:sum(r=>r[k].native.layouts),restored:sum(r=>r[k].native.restored),
    earlyEnds:sum(r=>r[k].cutoffs),shortfalls:sum(r=>r[k].log.filter(v=>v.reserveShortfall>0).length)});
  return {pairs:rows.length,skips:sum(r=>r.skipped),scored:sum(r=>!!r.learned.scoreAt),
    changed:sum(r=>r.learned.changes.length>0),improved:sum(r=>r.learned.target>r.base.target),
    declined:sum(r=>r.learned.target<r.base.target),gainedWin:sum(r=>r.learned.win&&!r.base.win),
    lostWin:sum(r=>!r.learned.win&&r.base.win),base:total('base'),learned:total('learned')};
}

async function main([mode='mode_multi_normal',styleId='court',size='2',workers='2',start='286110000']){
  const n=Number(size),count=Number(workers),seed=Number(start);
  assert.ok(validModes.includes(mode)&&['court','leithanien'].includes(styleId));
  assert.ok(Number.isInteger(n)&&n>0&&n<=300&&Number.isInteger(count)&&count>0&&count<=6);
  assert.ok(Number.isSafeInteger(seed)&&seed>0&&seed+n*500<2147483647);
  const folder=join(outDir,[mode,styleId,seed].join('-'));
  mkdirSync(folder,{recursive:true});
  const rows=[],fleet=[],hosts=[];
  const fingerprint=digest('tools/squad-coop-probe.mjs');
  let next=0;
  function record(row){
    rows.push(row);
    const first=row.learned.scoreAt;
    console.log(rows.length+'/'+n,row.seed,first?[first.round,first.kind,first.name,first.score,first.accept]:null,row.base.target,row.learned.target);
  }
  try{
    await Promise.all(Array.from({length:Math.min(n,count)},()=>new Promise((resolve,reject)=>{
      const host=placementHost();
      hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode,styleId,buffer:host.buffer}});
      fleet.push(w);
      const assign=()=>{
        while(next<n){
          const first=seed+(next++)*500;
          const file=join(folder,first+'.json');
          if(!existsSync(file)){w.postMessage(first);return;}
          const row=JSON.parse(readFileSync(file,'utf8'));
          assert.equal(row.probe,fingerprint);
          record(row);
        }
        resolve();
      };
      w.on('error',reject);
      w.on('message',msg=>{
        try{
          if(msg.placement)return host.post(msg.placement);
          if(msg==='ready')return assign();
          const row={probe:fingerprint,...msg};
          writeFileSync(join(folder,(row.seed-row.skipped)+'.json'),JSON.stringify(row)+'\n',{flag:'wx'});
          record(row);
          assign();
        }catch(e){reject(e);}
      });
    })));
    rows.sort((a,b)=>a.seed-b.seed);
    const result={mode,styleId,version,modelSha256:frozen,probe:fingerprint,trainedMode:'mode_single_20',
      threshold,local:true,live:false,seats:4,otherSeats:'legacy',observation,phaseSeconds,
      note:'Virtual match with estimated action costs. No real inputs, OCR, network or full physical layout clock.',
      ...aggregate(rows),seeds:rows.map(r=>r.seed)};
    writeFileSync(join(folder,'summary-'+n+'.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify(result));
  }finally{
    await Promise.all(fleet.map(w=>w.terminate()));
    for(const h of hosts)h.close();
  }
}

if(!isMainThread){
  const pair=await setup(workerData);
  parentPort.on('message',async first=>parentPort.postMessage(await pair(first)));
  parentPort.postMessage('ready');
}else if(process.argv[1]===fileURLToPath(import.meta.url))await main(process.argv.slice(2));
