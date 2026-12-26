// Worker-local, headless replica of the observed N15-001 opening, followed by
// ordinary simulated rounds. No ADB, screenshot, game account or practice mode.
import assert from 'node:assert/strict';
import {parentPort,workerData} from 'node:worker_threads';
import '../.runtime/engine/tools/versions/runtime.mjs';
import {getData} from '../.runtime/engine/server/data.js';
import {Match} from '../.runtime/engine/server/match/Match.js';
import {VirtualScheduler} from '../.runtime/engine/server/match/scheduler.js';
import {getBotStrategy} from '../.runtime/engine/server/match/botStrategies.js';
import {makeTypeSchedule,pickRoundEntry} from '../.runtime/engine/server/match/waves.js';
import {commandView} from '../.runtime/engine/server/match/bandCommands.js';
import {createRng,deriveSeed} from '../.runtime/engine/server/sim/rng.js';
import {runMatch} from '../.runtime/engine/tools/ai/run-match.mjs';
import {alpha} from './models.mjs';
import {choose,openingPlan,openings,scoreEpisode,stateKey,supported} from './field-q.mjs';

const data=getData(), modeId='mode_single_15', stageId='act3autochess_m05', bossId='boss_13';
assert.equal(data.config.version.id,workerData.version);
const model=workerData.base==='rules'?null:await alpha(workerData.base,data,workerData.port,modeId);
const base=model?.strategy??getBotStrategy('adaptive');
const name=id=>data.chess[id]?.name??data.items[id]?.name??id;
const openingShop=['chess_char_1_12_a','chess_char_1_05_a','chess_char_1_02_a','chess_item_1_04_e_a'];
function configure(m){
  m.stageId=stageId;
  m.stage=m.gd.stage(stageId);
  m.bossId=bossId;
  m.factions=['TIMES','REFLECTION'];
  const rng=createRng(deriveSeed(m.seed,'field-waves'));
  const typeSlots=makeTypeSchedule(m.gd,rng,m.factions);
  const picks=[null,...typeSlots.map((type,i)=>pickRoundEntry(m.gd,rng,type,i+1))];
  Object.defineProperty(m.factions,'schedule',{value:{typeSlots,picks}});
  m.bondChoice={groups:[
    ['egirShip','sargonShip','siracusaShip','victoriaShip','lethaniaShip'],
    ['yanShip','kazimierzShip','iberiaShip','kjeragShip','ursusShip']
  ],picked:null};
  const unseen=['preciShip','skillfulShip','visiShip','miraShip','arcaneShip','docShip'];
  m.disabledBonds=unseen.slice(0,m.gd.bans(m.difficulty).addon);
  m.pickBotBondGroup=()=>m.applyBondGroup(0);
}
function available(m,p){
  if(m.round===1) return {key:'opening',actions:openings};
  const actions=['auto'];
  if(p.shop.level<4 && p.funds>=p.shop.upgradePrice) actions.push('upgrade');
  const counts=new Map();
  for(const u of p.allChess()) if(!p.gd.isGolden(u.id)) counts.set(u.id,(counts.get(u.id)??0)+1);
  let index;
  if(p.handSlot('chess')>=0) for(const [i,s] of p.shop.slots.entries()){
    if(s?.kind!=='chess'||s.sold||p.priceOf(s)>p.funds||!counts.has(s.id)) continue;
    if(index==null||counts.get(s.id)>counts.get(p.shop.slots[index].id)) index=i;
  }
  if(index!=null) actions.push('duplicate');
  const cmd=commandView(p);
  const target=cmd?.usable && cmd.effectId==='aceffect_band_112' && cmd.targets.find(t=>{
    const u=p.find(t.uid);
    return u?.area==='hand' && !p.gd.isGolden(u.piece.id) && p.gd.tierOf(u.piece.id)<6;
  });
  if(target) actions.push('transform');
  // The adaptive bot can search alternate legal layouts. AlphaArk's generator
  // already decides the layout and is left unchanged when on that backend.
  if(!model) actions.push('rehearse');
  const key=stateKey({round:m.round,hp:p.lp,shop:p.shop.level});
  return {key,actions,index,cmd,target};
}
async function episode({q,seed,epsilon,opening}){
  const rng=createRng(deriveSeed(seed,'field-actions'));
  const steps=[], errors=[];
  let result;
  const strategy={id:'field-q',base,pickBand:()=> 'band_mess',
    *prepBegin(m,p,opts){
      assert.equal(p.bandId,'band_mess');
      if(m.round===1){
        assert.deepEqual([p.lp,p.funds,p.board.size,p.shop.level,p.command.currentEffectId],[24,4,0,1,'aceffect_band_111']);
        // Internal engine ordering is operators first, as required by levelUp.
        p.shop.slots=openingShop.map((id,i)=>({kind:i===3?'item':'chess',id,frozen:false,sold:false,
          basePrice:(i===3?data.items:data.chess)[id].price}));
        assert.deepEqual(p.shop.slots.map(s=>p.priceOf(s)),[2,2,2,1]);
      }
      const {key,actions,index,cmd,target}=available(m,p);
      const action=m.round===1&&opening?opening:epsilon===0?supported(q,key,actions):choose(q,key,actions,rng,epsilon);
      assert.ok(actions.includes(action));
      const step={round:m.round,key,actions,action,shop:p.shop.level,hp:p.lp,gold:p.funds,
        layersBefore:p.activatedLayers(),cards:p.shop.slots.map(s=>s?name(s.id):null),events:[]};
      steps.push(step);
      if(m.round===1){
        for(const {slot,tile:[row,col,dir]} of openingPlan(action)){
          assert.ok(p.buy(slot).ok);
          const piece=p.hand.find(u=>u?.id===openingShop[slot]);
          assert.ok(p.move(piece.uid,{area:'board',row,col},dir).ok);
        }
        assert.equal(p.funds,0);
        return null;
      }
      m.botRehearsal=action==='rehearse'?3:0;
      if(action==='upgrade') assert.ok(p.levelUp().ok);
      if(action==='duplicate') assert.ok(p.buy(index).ok);
      if(action==='transform') assert.ok(p.useCommand(cmd.effectId,target).ok);
      return yield* base.prepBegin(m,p,opts);
    },
    *prepEnd(m,p,job){
      if(m.round===1) assert.ok(p.setReady(true).ok);
      else yield* base.prepEnd(m,p,job);
      const step=steps.at(-1);
      step.shopAfter=p.shop.level;
      step.board=[...p.board].filter(([,u])=>u.kind==='chess').map(([tile,u])=>[name(u.id),tile,u.dir]);
    }
  };
  const m=new Match({roomCode:'FIELD',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    seed,data,scheduler:new VirtualScheduler(),seats:[{seat:0,playerId:'offline',name:'bot',isBot:true,connected:true}],
    botStrategy:strategy,botStrategySeats:{},botRehearsal:0,send:()=>true,broadcast:()=>{},onEnd:r=>{result=r;},
    log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
  try{
    const p=m.order[0];
    model?.setup(m,p);
    configure(m);
    // Observe successful engine actions; do not infer purchases from end-of-round boards.
    for(const method of ['buy','levelUp','refresh','useCommand']){
      if(typeof p[method]!=='function') continue;
      const fn=p[method];
      p[method]=function(...args){
        const step=steps.at(-1);
        const detail=method==='buy'?name(this.shop.slots[args[0]]?.id):
          method==='useCommand'?name(this.find(args[1]?.uid)?.piece?.id):undefined;
        const ok=fn.apply(this,args);
        if(ok?.ok && step?.round===m.round) step.events.push({method,detail,funds:this.funds});
        return ok;
      };
    }
    m.start();
    let saved=0;
    await runMatch(m,()=>{
      const step=steps.at(-1);
      if(step && step.round===m.round && saved!==m.round &&
        (m.phase==='SETTLE'||m.phase==='RESULT'||(['FINAL_ASSAULT','HIDDEN_CORE'].includes(m.phase)&&m.fields.length&&m.fields.every(f=>!f.live)))){
        step.hpAfter=Math.max(0,p.lp);
        step.layersAfter=p.activatedLayers();
        saved=m.round;
      }
      return !!result||!!m.errorCount;
    });
    if(!result||errors.length||m.errorCount||m.simErrors) throw Error(JSON.stringify([seed,errors,m.errors,m.simErrors]));
    const stats=model?.stateOf(p);
    if(stats?.errs.length) throw Error(stats.errs[0]);
    assert.equal(result.modeId,modeId);
    assert.equal(m.stageId,stageId);
    assert.equal(m.bossId,bossId);
    assert.equal(result.players[0].bandId,'band_mess');
    const row={seed,win:result.victory,passed:result.roundsPassed,hiddenReached:result.hiddenReached,
      hiddenCleared:result.hiddenCleared,layers:result.players[0].stats.activatedLayers,
      steps,firstWave:m.factions.schedule.picks[1].normal,hiddenBoss:m.hiddenBossId,
      actionFailures:stats?.rounds.reduce((s,r)=>s+(r.fails||0),0)??0,
      placementFallbacks:stats?.rounds.filter(r=>r.pick?.[5]).length??0};
    assert.ok(steps.every((s,i)=>s.round===i+1&&Number.isFinite(s.hpAfter)&&Number.isFinite(s.layersAfter)&&s.board));
    steps.at(-1).layersAfter=row.layers;
    scoreEpisode(row);
    return row;
  } finally {m.dispose();}
}
parentPort.on('message',async job=>{
  try{parentPort.postMessage({row:await episode(job)});}
  catch(e){parentPort.postMessage({error:e.stack});}
});
