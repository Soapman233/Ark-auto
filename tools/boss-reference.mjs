// Replay a real full-engine baseline, retaining the R14 equipment and damage breakdown.
import {Worker,isMainThread,workerData,parentPort} from 'node:worker_threads';
import {version} from '../lib/study.mjs';
import {alpha,startPlacement} from '../lib/models.mjs';

if(isMainThread) {
  const seed=Number(process.argv[2]??12132),level=Number(process.argv[3]??15);
  if(!Number.isSafeInteger(seed)||seed<1||![15,20].includes(level)) throw Error('请指定种子与规程 15 或 20');
  const service=startPlacement();
  let w;
  try {
    const placementPort=await service.ready;
    const result=await new Promise((resolve,reject)=>{
      w=new Worker(new URL(import.meta.url),{workerData:{version,seed,level,placementPort}});
      const timer=setTimeout(()=>reject(Error('超时')),120000);
      w.on('message',resolve);
      w.on('error',reject);
      w.on('exit',()=>{clearTimeout(timer);reject(Error('未结算'));});
    });
    console.log(JSON.stringify(result,null,2));
  } finally {
    await w?.terminate();
    service.close();
  }
} else {
  await import('../.runtime/engine/tools/versions/runtime.mjs');
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {getData}=await import('../.runtime/engine/server/data.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const {seed,level,placementPort}=workerData,modeId='mode_single_'+level,data=getData();
  const ai=await alpha('alpha_full',data,placementPort,modeId);
  const errors=[];
  let result;
  const m=new Match({roomCode:'STUDY',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    seed,data,scheduler:new VirtualScheduler(),seats:[{seat:0,playerId:'local',name:'Ark-Auto',isBot:true,connected:true}],
    botStrategy:ai.strategy,botStrategySeats:{},botRehearsal:0,
    send:()=>true,broadcast:()=>{},onEnd:s=>{result=s;},
    log:{info(){},debug(){},warn(){},error(...s){errors.push(s.join(' '));}}});
  const p=m.order[0],snapshots=[];
  const bonds=()=>Object.fromEntries(Object.entries(p.bonds).filter(([,b])=>b.active).map(([k,b])=>[data.bonds[k].name,b.layers??0]));
  const name=id=>{const c=p.gd.chess(id);return (c.isGolden?'★':'')+c.name;};
  try {
    ai.setup(m,p);
    m.start();
    await runMatch(m,()=>{
      if (['COMBAT','FINAL_ASSAULT','HIDDEN_CORE'].includes(m.phase) && snapshots.at(-1)?.round!==m.round) {
        const units=p.battleInput().units.filter(u=>u.kind==='chess').map(u=>({uid:u.uid,name:name(u.chessId),at:u.row+'/'+u.col,dir:u.dir,skill:u.skillIndex+1,
          module:u.moduleId,potential:u.potential,cultivate:u.cultivate,items:u.items.map(id=>data.items[id]?.name??id)}));
        snapshots.push({round:m.round,hp:p.lp,layers:p.activatedLayers(),bonds:bonds(),units,pool:m.bossPool});
      }
      return !!result;
    });
    if(!result || errors.length || m.errorCount || ai.stateOf(p).errs.length) throw Error('未能正确结算 '+errors.join(' '));
    const highlights=snapshots.map(({round,hp,layers,bonds,units,pool})=>({round,hp,layers,bonds,
      units:round<14 ? units.map(u=>u.name) : units, bossHp:pool?.maxHp, damage:pool && Math.round(pool.maxHp-pool.hp),
      operators:pool?.ops&&Array.from(pool.ops.entries())}));
    parentPort.postMessage({seed,level,band:data.bands[p.bandId].name,stage:m.stageId,boss:m.bossId,factions:m.factions,
      win:result.victory,hidden:result.hiddenCleared,total:result.players[0].stats.activatedLayers,bonds:bonds(),highlights});
  } finally {m.dispose();}
}
