// Local, four simulated seats. No desktop worker, game, ADB or network.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {Worker,isMainThread,parentPort,workerData} from 'node:worker_threads';
import {setPriority,constants} from 'node:os';
import {playable,ids,suggest} from './desktop_alliance.mjs';
import {formation,desktopPick} from './desktop_squad_rules.mjs';
import {inspectCourt} from '../lib/court-layout.mjs';
import {fromEngine} from '../.runtime/ark-full/ArkHarness/bridge/screen.mjs';
import {inferenceMemo} from '../lib/seven-cache.mjs';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {version} from '../lib/study.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const read=p=>JSON.parse(readFileSync(join(root,p),'utf8'));
const digest=p=>createHash('sha256').update(readFileSync(join(root,p))).digest('hex');
const validModes=['mode_multi_funny','mode_multi_normal','mode_multi_hard','mode_multi_abyss'];
const phaseSeconds={buy:12.1,sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,end:0};
const observation=11.823;

const profiles=read('client/data/styles.json');
const hash=()=>createHash('sha256').update(['tools/train-alliance.mjs','tools/desktop_alliance.mjs',
  'tools/desktop_squad_rules.mjs','client/data/styles.json','lib/relay-coop.mjs','lib/desktop-onnx.mjs',
  'lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(digest).join('')).digest('hex');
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


async function setup({mode,band,buffer}){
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
  const {ai,timeLimit,scoreLineup}=await adapters(mode,data,buffer);

  async function play(s,seed,guided){
    const rounds=[],errors=[],layoutStart={...ai.stats},actual=band==='native'?s.commander:band;
    let end,round=0,left=0,cutoffs=0,decisions=0,first=null,frozen,benched,fielded,biased,sold;
    globalThis.relay={band:actual,pick(m,ps,cands,logits,best){
      assert.equal(ps.seat,0);
      const r=m.round,cfg=rules.rounds[r];
      if(round!==r){
        round=r;left=cfg.prepTime-observation;sold=new Set();frozen=biased=false;benched=[];fielded=[];
      }
      decisions++;
      const stop=timeLimit(left,cfg.isBoss,cands,best,ps.deployCount,false);
      let i=stop??(biased?best:desktopPick(s,ps,cands,best,sold));
      if(stop!==null)cutoffs+=Number(stop!==best);
      if(!first&&i===best&&stop===null){
        const q=suggest(s,m,ps,cands,logits,best,sold);
        if(q&&left>=(cfg.isBoss?26:12)+({buy:12.1,field:5,offer:27,end:6.8}[q.action.kind]??Infinity)){
          first={proposal:q.kind,name:q.name,action:q.action,original:cands[best].act,x:q.x,round:r};
          if(!guided){
            const state=fromEngine(m,ps);
            state.self.deployField={normal:'normal',bossL:'bossLeft',bossR:'bossRight'}[m.deployFieldOf(ps)];
            state.self.deployTiles=Object.fromEntries(m.deployMapFor(ps));
            state.self.shop.rewardPhase=!!state.self.shop.rewardOffer;
            state.self.bounties=(ps.bounties||[]).map(b=>({card:b.card,roundsLeft:b.roundsLeft}));
            first.fixture=structuredClone({state,kw:{phase:q.kind==='offer'?'offer':'econ',stats:{...ai.stateOf(ps).st},
              fielded,benched,frozen},sold:[...sold],biased,left,priorLp:rounds.at(-1)?.lp});
          }else i=q.index;
        }
      }
      const a=cands[i].act;
      if(a.kind==='buy'&&i!==best)biased=true;
      if(a.kind==='sell'){const p=ps.find(a.uid)?.piece;if(p?.kind==='chess')sold.add(ps.gd.baseIdOf(p.id));}
      if(a.kind==='field')fielded.push(a.uid);
      if(a.kind==='bench')benched.push(a.uid);
      if(a.kind==='freeze')frozen=true;
      left-=phaseSeconds[a.kind]??5.9;
      return i;
    }};
    const strategy={id:'alliance-13',base:ai.strategy,pickBand:()=>actual,
      *prepEnd(m,ps){
        yield* ai.strategy.prepEnd(m,ps);
        const on=new Set([...ps.board.values()].filter(p=>p?.kind==='chess').map(p=>ps.gd.chess(p.id).name));
        rounds.push({lp:ps.lp,round:m.round,formed:formation(s,ps,s.id==='court'?inspectCourt(ps):null),
          layers:ps.bonds[s.main]?.active?(ps.bonds[s.main].layers??0):0,cores:s.core.filter(n=>on.has(n)).length});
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

      if(ps.bandId!==actual||!playable(s,game)||!s.core.every(n=>pool.has(n)))return null;
      const opening={modeId:game.gd.modeId,stage:game.stageId,boss:game.bossId,bands:game.order.map(p=>p.bandId),
        disabled:[...game.disabledBonds],staticOff:rules.inactiveBondIds};
      assert.ok(await runMatch(game,()=>!!end));
      assert.deepEqual(errors,[]);
      assert.ok(end&&end.modeId===mode&&end.players.length===4&&decisions&&rounds.length);
      const state=ai.stateOf(ps);
      assert.deepEqual(state.errs,[]);
      assert.ok(!game.errorCount&&state.rounds.every(r=>!r.fails));
      const seat=end.players.find(p=>p.seat===0);

      assert.equal(seat.bandId,actual);
      const layouts=ai.stats.layouts-layoutStart.layouts;
      assert.ok(layouts>0);
      return {opening,first,result:{win:!!end.victory,hidden:!!end.hiddenCleared,passed:end.roundsPassed,
        alive:!!ps.alive,seatRounds:seat.roundsPassed,life:seat.lp,layouts,decisions,cutoffs,
        target:rounds.at(-1).layers,formed:rounds.at(-1).formed,ever:rounds.some(r=>r.formed),
        peak:Math.max(...rounds.map(r=>r.layers)),cores:rounds.at(-1).cores}};
    }finally{game.dispose();}
  }
  return async function pair({start,style,split}){
    const s=profiles.find(s=>s.id===style&&s.status==='rules');
    for(let seed=start;seed<start+500;seed++){
      globalThis.arkMemo=inferenceMemo();
      const base=await play(s,seed,false);
      if(!base)continue;
      let test=null;
      if(base.first){
        test=await play(s,seed,true);
        assert.deepEqual(base.opening,test.opening);
        const {fixture,...comparison}=base.first;
        assert.deepEqual(comparison,test.first);
      }
      return {version,seed,start,split,style,mode,band,opening:base.opening,first:base.first,
        base:base.result,guided:test?.result??null};
    }
    throw Error('缺少可用开局 '+style+' '+start);
  };
}
async function main([mode='mode_multi_abyss',band='band_bonus',train='16',valid='8',workers='1']){
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const num=+train,val=+valid,count=+workers;
  assert.ok(validModes.includes(mode)&&['native','band_bonus'].includes(band));
  assert.ok([num,val,count].every(Number.isSafeInteger)&&count>0&&count<=6&&num>=1&&val>=0&&Math.max(num,val)<=400);
  const folder=join(root,'runs/desktop-lab/alliance-13',mode+'-'+band),jobs=[];
  const offset=410000000+validModes.indexOf(mode)*12000000+(band==='native'?6000000:0);
  for(const [split,n,base] of [['train',num,offset],['valid',val,offset+3000000]]){
    for(let i=0;i<n;i++)ids.forEach((style,j)=>jobs.push({style,split,start:base+(13*i+j)*500}));
  }
  mkdirSync(folder,{recursive:true});
  const n=jobs.length,rows=[],fleet=[],hosts=[],fingerprint=hash();
  let next=0;
  function record(row){
    rows.push(row);
    if(rows.length%13===0||rows.length<4)console.log(rows.length+'/'+n,row.style,row.seed,row.first?.name,rows.filter(r=>r.first).length,'pairs',Math.round(process.uptime()),'sec');
  }
  try{
    await Promise.all(Array.from({length:Math.min(n,count)},()=>new Promise((resolve,reject)=>{
      const host=placementHost();
      hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode,band,buffer:host.buffer}});
      fleet.push(w);
      const assign=()=>{
        while(next<n){
          const job=jobs[next++],first=job.start;
          const file=join(folder,first+'.json');
          if(!existsSync(file)){w.postMessage(job);return;}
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
          writeFileSync(join(folder,row.start+'.json'),JSON.stringify(row)+'\n',{flag:'wx'});
          record(row);
          assign();
        }catch(e){reject(e);}
      });
    })));

    assert.equal(rows.length,n);
    console.log('done',n,rows.filter(r=>r.first).length);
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
