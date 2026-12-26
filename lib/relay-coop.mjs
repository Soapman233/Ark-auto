// Web engine, four automated seats. Only seat zero uses the desktop weights.
// The time model constrains choices, it cannot simulate OCR or network delays.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {fileURLToPath} from 'node:url';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {version} from './study.mjs';
import {accelerateLinear} from './seven-linear.mjs';
import {withMemo,inferenceMemo} from './seven-cache.mjs';
import {required} from './preset-policy.mjs';
import {sequence} from './relay-window.mjs';
import {rankScore} from './bond-ranker.mjs';
import {threshold} from './relay-sequence.mjs';

const path=s=>fileURLToPath(new URL('../.runtime/'+s,import.meta.url));
const modeId='mode_multi_abyss';
const adapter=new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;
const costs={buy:12.1,sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,end:0};
const cost=a=>costs[a.kind]??5.9;
export function timeLimit(left,boss,actions,best,deployed,pending){
  const reserve=boss?26:12;
  const end=actions.findIndex(c=>c.act.kind==='end');
  if(!deployed||end<0||pending)return null;
  // Reserve for both moves before starting a swap. Always use a legal end.
  return left<reserve+Math.max(7,cost(actions[best].act))?end:null;
}

async function loadAI(data,gpu){
  const net=path('ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0');
  for(const [file,hash] of [[net,'ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131'],
    [net+'.json','b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6']])
    assert.equal(createHash('sha256').update(readFileSync(file)).digest('hex'),hash);
  const engine=path('engine');
  for(const k of Object.keys(process.env))if(/^(ECON_|SH_|UPEVAL_)/.test(k))delete process.env[k];
  Object.assign(process.env,{ECON_VERSION:version,ECON_MODE:modeId,SP_REPO:engine,ECON_MORPHFEAT:'1',
    ECON_DIY:'1',ECON_DIY_POOL:path('alpha/data/pool/diy_pool.json'),ECON_DIY_TIERS:'5',
    ECON_POTENTIAL:'1',ECON_CULTIVATE:'6=3,*=0',ECON_NO_ITEM_SELL:'1',ECON_OFFER_WAIT:'1',SH_ITEM_ROW:'1',
    ECON_ITEM_DESTROY:'0',ECON_OFFER_FEAT:'1',ECON_MERGE_FEAT:'1',SH_MAP_FEAT:'1'});
  if(gpu){
    assert.equal(gpu.modelId,'desktop_econ');
    const {createForward}=await import('./brick-econ-client.mjs');
    globalThis.arkPresetForward=createForward(gpu.buffer,gpu.signal,gpu.index);
  }
  const hooks=registerHooks({load(url,ctx,next){
    const result=next(url,ctx);
    if(url!==adapter)return accelerateLinear(url,result);
    let code=withMemo(Buffer.from(result.source).toString('utf8'));
    function change(key,value){
      assert.equal(code.split(key).length,2);
      code=code.replace(key,value);
    }
    const call='const { logits, value } = globalThis.arkMemo.forward(A.forward,';
    if(gpu)change(call,"const infer=(phase==='econ'||phase==='offer')?globalThis.arkPresetForward.bind(null,A.forward):A.forward; "+
      "const { logits, value } = globalThis.arkMemo.forward(infer,");
    change('m.gd.startLp(BAND)','m.gd.startLp(globalThis.relay.band)');
    change('v = value; p = e[a] / z;', "if(phase==='econ'||phase==='offer')a=globalThis.relay.pick(m,ps,cands,logits,a); v = value; p = e[a] / z;");
    return {...result,source:code};
  }});
  try{
    const {makeAI}=await import(adapter);
    return await makeAI({REPO:engine,data,cfg:{net,genPorts:[],genMode:'b',coreChoice:'model',
      potential:1,cultivate:{6:3,'*':0},autosell:false,logSteps:false}});
  }finally{hooks.deregister();}
}

export async function coop(gpu){
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);
  setData(data);
  rememberOfficialBounds(data);
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const ai=await loadAI(data,gpu);
  async function play(s,seed,variant){
    const changes=[],rounds=[],errors=[];
    const policy=sequence(s,variant,changes,rounds,null);
    let end,decisions=0,left=0,cutoffs=0,round=0;
    globalThis.relay={band:s.commander,pick(m,ps,cands,logits,best){
      assert.equal(ps.seat,0);
      const cfg=data.config.modes[modeId].rounds[m.round];
      if(round!==m.round){round=m.round;left=cfg.prepTime-11.823;}
      decisions++;
      const pending=changes.at(-1)?.kind==='clear';
      const stop=timeLimit(left,cfg.isBoss,cands,best,ps.deployCount,pending);
      if(stop!==null){cutoffs+=Number(stop!==best);return stop;}
      const n=changes.length;
      const i=policy.pick(m,ps,cands,logits,best);
      if(n!==changes.length)changes.at(-1).leftSec=+left.toFixed(3);
      left-=cost(cands[i].act);
      return i;
    }};
    const strategy={id:'relay-coop',base:ai.strategy,pickBand:()=>s.commander,
      *prepEnd(m,ps){
        policy.layout(m,ps);
        rounds.at(-1).leftSec=+left.toFixed(3);
        return yield* ai.strategy.prepEnd(m,ps);
      }};
    const game=new Match({mode:'coop',roomCode:'OFFLINE',seed,modeId,data,
      scheduler:new VirtualScheduler(),difficulty:data.config.modes[modeId].difficulty,
      seats:[0,1,2,3].map(seat=>({seat,playerId:'ai_'+seat,name:'Seat '+seat,isBot:true,connected:true})),
      botRehearsal:0,botStrategy:'legacy',botStrategySeats:{0:strategy},send:()=>true,broadcast(){},
      onEnd:v=>{end=v;},log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
    try{
      const ps=game.order[0];
      ai.setup(game,ps);
      game.start();
      assert.ok(!game.isSolo&&!game.soloUntimed&&game.order.length===4);
      // Stop before the first shop. Do not force a contested commander or an unavailable unit.
      for(let i=0;i<500&&!game.order.every(p=>p.bandId);i++)assert.ok(game.sched.runNext());
      assert.ok(game.order.every(p=>p.bandId)&&game.round<2);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      if(ps.bandId!==s.commander||!required(s).every(b=>game.bondPlayable(b))||
        !s.core.every(n=>pool.has(n)))return null;
      const opening={stage:game.stageId,boss:game.bossId,bands:game.order.map(p=>p.bandId),
        band:ps.bandId,disabled:game.disabledBonds};
      await runMatch(game,()=>!!end);
      assert.deepEqual(errors,[]);
      assert.ok(end&&end.modeId===modeId&&end.players.length===4&&decisions&&rounds.length);
      const state=ai.stateOf(ps);
      assert.deepEqual(state.errs,[]);
      assert.ok(!game.errorCount&&state.rounds.every(r=>!r.fails));
      const bonds=Object.fromEntries(Object.entries(ps.bonds).filter(([,b])=>b.active).map(([k,b])=>[k,b.layers??0]));
      const seat=end.players.find(p=>p.seat===0);
      assert.equal(seat.bandId,s.commander);
      return {opening,win:!!end.victory,both:!!(end.victory&&end.hiddenCleared),passed:end.roundsPassed,
        alive:!!ps.alive,seatRounds:seat.roundsPassed,peak:Math.max(0,...Object.values(bonds)),
        target:bonds[s.main]??0,bonds,formedRounds:rounds.filter(r=>r.formed).length,
        decisions,cutoffs,rounds,changes,...policy.metrics()};
    }finally{game.dispose();}
  }
  return async(s,seed,model)=>{
    globalThis.arkMemo=inferenceMemo();
    const full=await play(s,seed,'full');
    if(!full)return null;
    // No intervention means an identical trajectory. Count it once.
    const base=full.first?await play(s,seed,'base'):full;
    assert.deepEqual(base.opening,full.opening);
    assert.ok(full.counters.pairs===full.counters.clear&&full.counters.pairs<=1);
    for(const [i,c] of full.changes.entries())if(c.kind==='clear'){
      const next=full.changes[i+1];
      assert.ok(next.afterClear&&next.uid===c.uid&&next.r===c.r&&next.step===c.step+1&&c.leftSec>=19);
    }
    if(!full.first)assert.deepEqual(full.changes,[]);
    const out={base,full};
    // Exactly one binary decision for a whole sequence. Score only the first
    // disagreement. Reuse the two paired outcomes, do not count a third game.
    if(model){
      const use=full.first&&rankScore(model,full.first.x)>threshold;
      out.learned=use?full:{...base,first:full.first};
    }
    return out;
  };
}
