// The same version initializer and isolated adapter seams as lib/alpha-batch.
// Keep one process, one economy model and one persistent Match per trajectory.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {version} from './study.mjs';
import {alpha} from './models.mjs';
import {accelerateLinear} from './seven-linear.mjs';
import {withMemo,inferenceMemo} from './seven-cache.mjs';
import {designs,earlyPick} from './native-style.mjs';

const modeId='mode_single_20';
const adapter=new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;

// A separate worker owns each model. The original three-style study keeps
// using its original weights and callbacks unless an experiment is supplied.
export async function simulator(experiment=null) {
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);
  assert.equal(data.config.version.id,version);
  setData(data);
  rememberOfficialBounds(data);
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const {courtPick,courtLayout}=await import('./special-court.mjs');
  const {sargonPick}=await import('./special-operators.mjs');
  const {inspectCourt}=await import('./court-layout.mjs');
  const gpu=experiment?.gpu;
  if(gpu){
    assert.equal(gpu.modelId,'desktop_econ');
    const {createForward}=await import('./brick-econ-client.mjs');
    globalThis.arkPresetForward=createForward(gpu.buffer,gpu.signal,gpu.index);
  }

  // Scope changes to the in-memory model adapter, never touch engine files.
  const hooks=registerHooks({load(path,ctx,next){
    const result=next(path,ctx);
    if(path!==adapter)return accelerateLinear(path,result);
    let code=withMemo(Buffer.from(result.source).toString('utf8'));
    if(gpu){
      const call='const { logits, value } = globalThis.arkMemo.forward(A.forward,';
      assert.equal(code.split(call).length,2);
      code=code.replace(call,
        "const infer=(phase==='econ'||phase==='offer')?globalThis.arkPresetForward.bind(null,A.forward):A.forward; "+
        "const { logits, value } = globalThis.arkMemo.forward(infer,");
    }
    const anchor='v = value; p = e[a] / z;';
    for(const key of [anchor,'m.gd.startLp(BAND)'])assert.equal(code.split(key).length,2);
    code=code.replace('m.gd.startLp(BAND)','m.gd.startLp(globalThis.arkExperiment.band)')
      .replace(anchor,"if(phase==='econ'||phase==='offer')a=globalThis.arkExperiment.pick(m,ps,cands,logits,a); "+anchor);
    return {...result,source:code};
  }});
  let ai;
  try{ai=await alpha(experiment?'desktop_econ':'alpha_econ',data,null,modeId);}
  finally{hooks.deregister();}

  // Choose eligibility using the public opening only, before any shop roll.
  function open(style,seed,onEnd,pick,layout) {
    const errors=[];
    globalThis.arkExperiment={band:style.commander,pick};
    const strategy={id:'native-study',base:ai.strategy,pickBand:()=>style.commander,
      *prepEnd(m,ps){layout?.(m,ps);return yield* ai.strategy.prepEnd(m,ps);}};
    const game=new Match({mode:'solo',roomCode:'STUDY',seed,modeId,data,
      scheduler:new VirtualScheduler(),difficulty:data.config.modes[modeId].difficulty,
      seats:[{seat:0,playerId:'local',name:'Ark-Auto',isBot:true,connected:true}],
      botRehearsal:0,botStrategy:strategy,botStrategySeats:{},send:()=>true,broadcast(){},onEnd,
      log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
    const ps=game.order[0];
    try{
      ai.setup(game,ps);
      game.start();
      assert.equal(game.phase,'INFO_CHECK');
      assert.ok([0,1].includes(game.bondChoice.picked));
      assert.ok(!game.errorCount&&!errors.length);
      assert.ok(game.gd.bandAllowed(style.commander));
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      const required=experiment?experiment.required(style):designs[style.id].required;
      const eligible=required.every(id=>game.bondPlayable(id))&&
        style.core.every(n=>pool.has(n));
      return {game,ps,eligible,errors};
    }catch(e){game.dispose();throw e;}
  }

  function eligible(style,seed){
    globalThis.arkMemo=inferenceMemo();
    const opening=open(style,seed,()=>{});
    opening.game.dispose();
    return opening.eligible;
  }

  async function play(style,seed,variant){
    const config=experiment?{target:style.main}:designs[style.id], state={mode:variant}, changes=[], rounds=[];
    const policy=experiment?.create(style,variant,changes,rounds);
    let end,decisions=0;
    const pick=(m,ps,cands,logits,best)=>{
      decisions++;
      if(policy)return policy.pick(m,ps,cands,logits,best);
      if(variant==='base')return best;
      const r=m.round;
      let chosen=earlyPick(style,variant,r,ps,cands,logits,best,state);
      if(chosen===best&&style.id==='court')chosen=courtPick(r,m,ps,cands,logits,best,{},state);
      if(chosen===best&&style.id==='sargon')chosen=sargonPick(r,m,ps,cands,logits,best,{},state);
      assert.ok(Number.isInteger(chosen)&&cands[chosen]);
      if(chosen!==best) {
        const act=cands[chosen].act;
        const card=act.kind==='buy'?ps.shop.slots[act.idx]:act.kind==='offer'?ps.offers[0].slots[act.idx]:null;
        changes.push({r,from:cands[best].act,to:act,name:card?.kind==='chess'?ps.gd.chess(card.id).name:null});
      }
      return chosen;
    };
    function layout(m,ps){
      const r=m.round;
      if(policy)return policy.layout(m,ps,inspectCourt,courtLayout);
      if(style.id==='court'&&variant!=='base'){
        const rec={moves:[]};
        for(const step of ['before','after'])courtLayout(step,r,m,ps,rec,state);
        if(rec.moves.length)changes.push({r,layout:rec.moves});
      }
      const members=[...ps.board.values()].filter(p=>p.kind==='chess').map(p=>ps.gd.chess(p.id).name);
      const count=style.core.filter(name=>members.includes(name)).length;
      const court=style.id==='court'&&count===4?inspectCourt(ps):null;
      const formed=style.id==='xiexu'?!!(ps.bonds.kjeragShip?.active&&ps.bonds.siracusaShip?.active):
        style.id==='court'?!!(court?.full&&court.center==='佩佩'&&court.behind==='凛御银灰'):
        !!ps.bonds.sargonShip?.active&&count>=2;
      rounds.push({r,level:ps.shop.level,lp:ps.lp,count,formed});
    }
    const {game,ps,eligible,errors}=open(style,seed,s=>{end=s;},pick,layout);
    try{
      assert.ok(eligible);
      await runMatch(game,()=>Boolean(end));
      const model=ai.stateOf(ps);
      assert.ok(end&&decisions>0&&rounds.length>0);
      assert.deepEqual(errors,[]);
      assert.equal(game.errorCount,0);
      assert.deepEqual(model.errs,[]);
      assert.ok(model.rounds.every(row=>!row.fails));
      assert.equal(end.players[0].bandId,style.commander);
      assert.equal(end.modeId,modeId);
      const bonds=Object.fromEntries(Object.entries(ps.bonds).filter(([,b])=>b.active)
        .map(([id,b])=>[id,b.layers??0]));
      assert.equal(end.players[0].stats.activatedLayers,Object.values(bonds).reduce((n,x)=>n+x,0));
      return {win:end.victory,both:!!(end.victory&&end.hiddenCleared),passed:end.roundsPassed,
        peak:Math.max(0,...Object.values(bonds)),target:bonds[config.target]??0,bonds,
        formedRounds:rounds.filter(r=>r.formed).length,decisions,rounds,changes,
        ...(policy?policy.metrics():{}),
        opening:{stage:game.stageId,boss:game.bossId,band:end.players[0].bandId,disabled:game.disabledBonds}};
    }finally{game.dispose();}
  }
  return {eligible,async paired(style,seed,variants){
    // A memo carries only byte-identical model inputs, never another game's state.
    globalThis.arkMemo=inferenceMemo();
    const out={};
    for(const variant of experiment?variants:['base',...variants]){
      out[variant]=await play(style,seed,variant);
      assert.deepEqual(out[variant].opening,Object.values(out)[0].opening);
    }
    return out;
  }};
}
