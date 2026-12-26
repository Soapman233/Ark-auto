// Offline, single-process paired trials. No web service, saved checkpoint or game connection.
import {fileURLToPath,pathToFileURL} from 'node:url';
import {join} from 'node:path';
import {mkdirSync,writeFileSync} from 'node:fs';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
import {version} from '../lib/study.mjs';
import {profiles,fit,observeShop,runWindow,summarize,routes} from '../lib/native-economy.mjs';

const data=getVersionData(version);
if(data.config.version.id!==version||version!=='act3autochess@V3_1_1')throw Error('经济规则版本不符');
setData(data);
rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {getBotStrategy}=await import('../.runtime/engine/server/match/botStrategies.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
const {validPlan}=await import('../.runtime/engine/server/match/aiPlan.js');
const base=getBotStrategy('adaptive');
const modeId='mode_single_17',commander='band_bonus';
const plan={version,modeId,commander,opponent:'adaptive',rehearsal:0,
  train:[8214001,8214002,8214003,8214004,8214005,8214006],
  holdout:[9228001,9228002,9228003,9228004],profiles};

export async function episode(seed,rule,split){
  let final,book;
  const errors=[];
  const strategy={id:'bounded-economy',base,pickBand(){return commander;},
    *prepBegin(m,ps,options){
      // Optional mechanism coverage only. A normal, supported bot preference
      // (also used in lib/pairs.mjs), never a grant, purchase, or forced draw.
      if(split==='coverage'&&rule.focus){
        const buy=ps.gd.visibleChess.filter(id=>{
          const c=ps.gd.chess(id);
          return c.bonds?.includes(rule.focus)&&!m.chessExcluded(c);
        });
        const preference={bonds:[{id:rule.focus,priority:5}],buy,keep:buy};
        if(!validPlan(preference))throw Error('目标盟约保牌计划无效');
        ps._botSelf={round:m.round,plan:preference};
      }
      // Stock adaptive first resolves its reward picker and sells junk.
      // Keep the same generator, RNG, player and shop to finish this round.
      const phases=base.prepBegin(m,ps,options);
      for(let n=0;n<2;n++){
        const action=phases.next();
        if(action.done)return action.value;
        yield action.value;
      }
      if(m.phase!=='PREP'||ps!==m.order[0])throw Error('整备状态不符');
      runWindow(ps,book,rule);
      return yield* phases;
    }};
  const m=new Match({
    roomCode:'ECONLAB',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    seed,data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,playerId:'local',name:'Economy offline',isBot:true,connected:true}],
    botStrategy:strategy,botStrategySeats:{},botRehearsal:plan.rehearsal,send:()=>true,
    broadcast:()=>{},onEnd:s=>{final=s;},
    log:{info(){},debug(){},warn(){},error(...args){errors.push(args.join(' '));}}
  });
  const started=performance.now();
  try{
    book=observeShop(m.order[0]);
    m.start();
    await runMatch(m,()=>!!final);
    if(!final||final.modeId!==modeId||final.players[0].bandId!==commander||
       !book.rounds.length||book.rounds.some((r,i)=>r.round!==i+1)||errors.length||m.errorCount)
      throw Error('未正常结算 '+seed+' '+errors.join(' '));
    const actions=book.events,windows=book.rounds,extra=actions.filter(e=>e.origin!=='adaptive');
    if(extra.length!==book.extra||extra.some(e=>!e.ok))throw Error('策略动作回执异常');
    const sum=f=>windows.reduce((s,w)=>s+f(w),0);
    const states=actions.flatMap(a=>[a.before,a.after]);
    const summary={seed,split,profile:rule.id,stage:m.stageId,boss:m.bossId,bans:m.disabledBonds.slice(),
      elapsedMs:+(performance.now()-started).toFixed(1),rounds:windows.length,win:final.victory,
      hidden:final.hiddenCleared,passed:final.roundsPassed,layers:final.players[0].stats.activatedLayers,
      extra:extra.length,net:sum(r=>r.net),trades:sum(r=>r.trades),setups:book.setups,
      paid:sum(r=>r.paid),free:extra.filter(e=>e.action==='refresh'&&e.quote===0).length,
      maxWindowMs:Math.max(...windows.map(w=>w.estimatedMs)),
      active:Object.fromEntries(routes.map(id=>[id,windows.filter(w=>w.start[id]!==null||w.end[id]!==null).length])),
      peak:Object.fromEntries(routes.map(id=>[id,Math.max(-1,...states.map(st=>st[id]??-1))]))};
    if(![summary.net,summary.layers,summary.passed].every(Number.isFinite)||
       summary.net!==extra.reduce((s,e)=>s+e.delta,0))throw Error('实收资金与窗口记录不一致');
    return {summary,windows,actions};
  }finally{book?.close();m.dispose();}
}

async function train(){
  const dir=fileURLToPath(new URL('../runs/desktop-lab/economy/',import.meta.url));
  mkdirSync(dir,{recursive:true});
  const save=(name,data)=>writeFileSync(join(dir,name),JSON.stringify(data,null,2)+'\n');
  if(new Set([...plan.train,...plan.holdout]).size!==plan.train.length+plan.holdout.length)throw Error('种子重复');
  save('plan.json',plan);
  const records=[];
  const evaluate=async(split,seeds,policies)=>{
    for(const seed of seeds){
      let identity;
      for(const p of policies){
        const game=await episode(seed,p,split),row=game.summary;
        const opened=JSON.stringify([row.stage,row.boss,row.bans]);
        if(identity&&identity!==opened)throw Error('开局不一致 '+seed);
        identity=opened;
        records.push(row);
        save(split+'-'+seed+'-'+p.id+'.json',game);
        console.log(split,seed,p.id,row.passed,row.layers,row.extra,row.net);
      }
    }
  };
  await evaluate('train',plan.train,profiles);
  const training=fit(records);
  // If no intervention beat the base, still test the strongest non-base
  // challenger, separately labelled, without selecting on holdout results.
  const challenger=training.scores.find(x=>x.id!=='base').id;
  const holdoutPolicies=profiles.filter(p=>p.id==='base'||p.id===challenger);
  save('frozen.json',{training,challenger,holdoutPolicies});
  await evaluate('holdout',plan.holdout,holdoutPolicies);
  const holdout=holdoutPolicies.map(p=>({id:p.id,...summarize(records.filter(
    r=>r.split==='holdout'&&r.profile===p.id))}));
  save('report.json',{training,challenger,holdout,records});
  console.log(JSON.stringify({training,challenger,holdout}));
}
async function coverage(){
  const dir=fileURLToPath(new URL('../runs/desktop-lab/economy/coverage/',import.meta.url));
  mkdirSync(dir,{recursive:true});
  const seeds=[12115001,12115002,12115003,12115004,12115005];
  const probes=['visiShip','investShip'].map(focus=>({
    ...profiles.find(p=>p.id==='setup'),id:'focus-'+focus,focus}));
  const records=[];
  for(const seed of seeds)for(const probe of probes){
    const game=await episode(seed,probe,'coverage');
    records.push(game.summary);
    writeFileSync(join(dir,probe.id+'-'+seed+'.json'),JSON.stringify(game,null,2)+'\n');
    console.log(seed,probe.id,game.summary.peak,game.summary.extra);
  }
  writeFileSync(join(dir,'coverage.json'),JSON.stringify({seeds,probes,records},null,2)+'\n');
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  if(process.argv.slice(2).length===0)await train();
  else if(process.argv.length===3&&process.argv[2]==='--coverage')await coverage();
  else throw Error('仅支持默认训练或 --coverage');
}
