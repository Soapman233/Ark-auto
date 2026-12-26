// Read a local JSON snapshot from stdin or a file. No device or game client IO.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {Worker,isMainThread,workerData,parentPort} from 'node:worker_threads';
import {startPlacement,alpha} from '../lib/models.mjs';
import {version} from '../lib/study.mjs';

export async function compareBoards(specs) {
  const service=specs.some(s=>s.model!==false)?startPlacement():null;
  let worker;
  try {
    const placementPort=await service?.ready;
    return await new Promise((resolve,reject)=>{
      worker=new Worker(new URL(import.meta.url),{workerData:{specs,version,placementPort}});
      const timeout=setTimeout(()=>reject(Error('首领模拟超时')),180000);
      worker.on('message',resolve);
      worker.on('error',reject);
      worker.on('exit',()=>{clearTimeout(timeout);reject(Error('未返回模拟结果'));});
    });
  } finally {
    await worker?.terminate();
    service?.close();
  }
}
if (isMainThread && process.argv[1] && pathToFileURL(process.argv[1]).href===import.meta.url) {
  const spec=JSON.parse(readFileSync(process.argv[2]??0,'utf8').replace(/^\uFEFF/,''));
  console.log(JSON.stringify((await compareBoards([spec]))[0],null,2));
} else if (!isMainThread && workerData.specs) {
  const results=[];
  for(const spec of workerData.specs) results.push(await solve(spec,spec.model===false?null:workerData.placementPort));
  parentPort.postMessage(results);
}
async function solve(spec,placementPort) {
  await import('../.runtime/engine/tools/versions/runtime.mjs');
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {getData}=await import('../.runtime/engine/server/data.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {planLayout,leaderChainPlan}=await import('../.runtime/engine/server/match/bot.js');
  const {checkLoadout}=await import('../.runtime/engine/shared/protocol.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const data=getData();
  const modeId='mode_single_15',stageId='act3autochess_m05',bossId='boss_13',bandId='band_mess';
  const int=(number,min,max,name)=>{
    if(!Number.isSafeInteger(number)||number<min||number>max)throw Error(name+' 数值超出范围');
    return number;
  };
  const hp=int(spec.hp,1,100,'hp'), shop=int(spec.shop??4,1,6,'shop');
  const seed=int(spec.seed??24001,1,2000000000,'seed');
  const trials=int(spec.trials??3,1,20,'trials');
  const layouts=int(spec.layouts??8,1,100,'layouts');
  const refine=int(spec.refine??0,0,500,'refine');
  const dirs={RIGHT:'→',LEFT:'←',UP:'↑',DOWN:'↓'};
  if(!Array.isArray(spec.units)||spec.units.length<1) throw Error('请提供 units');
  const names=(input,book)=>{
    const rec=typeof input==='string'?{name:input}:input;
    const name=rec.name.replace(/^★/,'');
    const golden=rec.golden??rec.name.startsWith('★');
    const matches=Object.entries(book).filter(([key,row])=>key===name || row.name===name && row.isGolden===golden);
    if(matches.length!==1 || matches[0][1].isDiy) throw Error('无法唯一确定预设棋子或装备 '+name);
    return matches[0][0];
  };
  const units=spec.units.map(u=>({
    id:names(u,data.chess), items:(u.items??[]).map(x=>names(x,data.items)),
    potential:int(u.potential??spec.potential??1,1,6,'potential'),
    cultivate:int(u.cultivate??spec.cultivate??0,0,3,'cultivate'),
  }));
  const chosenLoadout={};
  spec.units.forEach((u,i)=>{
    if (u.skill!==undefined || u.module!==undefined) {
      const entry=chosenLoadout[data.chess[units[i].id].baseId]={};
      if (u.skill!==undefined) entry.skill=int(u.skill,1,3,'skill')-1;
      if (u.module!==undefined) entry.module=u.module;
    }
  });
  const selected=checkLoadout(chosenLoadout,id=>data.chess[id]);
  if (!selected.ok) throw Error(selected.detail);
  const layers={};
  for(const [name,count] of Object.entries(spec.bonds??{})){
    const key=Object.keys(data.bonds).find(k=>data.bonds[k].name===name || k===name);
    if (!key) throw Error('无法识别盟约 '+name);
    layers[key]=int(count,0,999,'盟约层数');
  }
  const errors=[];
  function prepare(seed){
    const m=new Match({roomCode:'LAYOUT',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
      seed,data,scheduler:new VirtualScheduler(),seats:[{seat:0,playerId:'local',name:'local',isBot:true,connected:true}],
      send:()=>true,broadcast:()=>{},onEnd:()=>{},log:{info(){},debug(){},warn(){},error(...s){errors.push(s.join(' '));}}});
    const p=m.order[0];
    Object.assign(m,{stageId,stage:m.gd.stage(stageId),bossId,round:14,phase:'PREP',wave:null,disabledBonds:[]});
    m.factions=['TIMES','REFLECTION'];
    Object.assign(p,{bandId,lp:hp});
    p.loadout=selected.loadout;
    p.shop.level=shop;
    if (spec.cap!==undefined) p.deployCapBonus=int(spec.cap,1,16,'cap')-p.gd.deployCap;
    p.ops=Object.fromEntries(units.map(u=>[data.chess[u.id].charId,{potential:u.potential,cultivate:u.cultivate}]));
    p.invalidateDeployMap();
    m._planBossWaves();
    if (units.length>p.deployCap) throw Error('阵容人数超过部署上限 '+p.deployCap);
    const pieces=units.map(({id,items})=>{
      if(items.length>2) throw Error('每人最多两件装备');
      return p.newPiece('chess',id,{items:items.map(id=>p.newPiece('item',id))});
    });
    return {m,p,pieces};
  }
  function valid({pieces,p},plan){
    if(!plan || plan.length!==pieces.length || new Set(plan.map(x=>x.at)).size!==pieces.length) return false;
    return plan.every(({at,dir},i)=>at && Object.hasOwn(dirs,dir) && p._legal(pieces[i],...at.split(',').map(Number)));
  }
  function install(state,plan){
    if(!valid(state,plan))throw Error('站位不合法');
    const {p,pieces}=state;
    p.board.clear();
    plan.forEach(({at,dir},i)=>{
      pieces[i].dir=dir;
      p.board.set(at,pieces[i]);
    });
    p.recompute();
    p.layers={...layers};
    p.recompute();
    if(p.board.size!==pieces.length) throw Error('出现撤下的干员');
  }
  async function battle(plan,seed){
    const state=prepare(seed), {m}=state;
    try{
      install(state,plan);
      m.endPrep();
      const pool=m.bossPool,runner=m.runner;
      const done=await runMatch(m,()=>pool.hp<=0 || m.teamLp<=0 || m.phase!=='FINAL_ASSAULT');
      if (!done || errors.length || m.errorCount || pool.hp>0 && m.teamLp>0) throw Error(errors[0]??'首领战未正常结束');
      return {seed,win:pool.hp<=0 && m.teamLp>0,remaining:Math.ceil(pool.hp),
        bossHp:pool.maxHp,hp:Math.max(m.teamLp,0),time:Number(runner.time.toFixed(2))};
    } finally {m.dispose();}
  }
  const state=prepare(seed),{m,p,pieces}=state;
  try {
    const candidates=new Map();
    function add(key,plan) {
      if(!valid(state,plan) || candidates.size>=layouts) return;
      const sig=JSON.stringify(plan);
      if (!candidates.has(sig)) candidates.set(sig,{key,plan});
    }
    const asArray=plan=>plan && pieces.map(piece=>({at:plan.get(piece.uid),dir:plan.dirs?.get(piece.uid)??'RIGHT'}));
    if(spec.formation){
      const observed=spec.formation.map(({at,dir})=>({at:at.replace('/',','),dir}));
      if (!valid(state,observed)) throw Error('实测阵形不符合首领地图，无法作对照');
      add('observed',observed);
    }
    const basic=planLayout(m,p,pieces), base=asArray(basic);
    install(state,base);
    if (!placementPort || !spec.onlyNet) add('engine',base);
    const active=Object.fromEntries(Object.entries(p.bonds).filter(([,b])=>b.active).map(([k,b])=>[data.bonds[k].name,b.layers??0]));
    const inactive=Object.keys(layers).filter(k=>!p.bonds[k]?.active).map(k=>data.bonds[k].name);
    if(placementPort) {
      const ai=await alpha('alpha_full',data,placementPort,modeId);
      for (const _ of ai.strategy.prepEnd(m,p)) { /* synchronous layout only */ }
      const info=ai.stateOf(p);
      const pick=info.rounds.at(-1)?.pick;
      if(info.errs.length || !pick || pick[5]) throw Error(info.errs[0]??pick?.[5]??'站位网络未响应');
      const model=pieces.map(piece=>({at:p.find(piece.uid).key,dir:piece.dir??'RIGHT'}));
      if(!valid(state,model)) throw Error('模型返回的布局不合法');
      add('alpha',model);
    }
    add('chain',asArray(leaderChainPlan(m,p,pieces,basic)));
    const initial=[...candidates.values()].reverse();
    for(let a=0;a<pieces.length;a++)for(let b=a+1;b<pieces.length;b++)for(const {key,plan} of initial){
      if(candidates.size>=layouts)break;
      const swap=plan.slice();
      [swap[a],swap[b]]=[swap[b],swap[a]];
      add(key+'-swap-'+a+'-'+b,swap);
    }
    const results=[];
    const rank=(a,b)=>b.wins-a.wins || a.remaining-b.remaining || b.hp-a.hp || a.time-b.time;
    async function run(key,plan){
      const tests=[];
      for(let i=0;i<trials;i++) tests.push(await battle(plan,seed+i));
      results.push({key,plan,tests,wins:tests.filter(x=>x.win).length,
        remaining:Math.round(tests.reduce((s,x)=>s+x.remaining,0)/trials),
        hp:tests.reduce((s,x)=>s+x.hp,0)/trials,
        time:Number((tests.reduce((s,x)=>s+x.time,0)/trials).toFixed(2))});
    }
    for(const {key,plan} of candidates.values()) await run(key,plan);
    if(refine){
      // Search legal changes around the best plans. Use disjoint seeds to validate the selected plan.
      let stateSeed=int(spec.searchSeed??seed,1,2000000000,'searchSeed');
      const random=()=>((stateSeed=(Math.imul(stateSeed,1664525)+1013904223)>>>0)/4294967296);
      const pick=arr=>arr[Math.floor(random()*arr.length)];
      const seen=new Set(candidates.keys());
      const tiles=pieces.map(piece=>[...p.deployMap().keys()].filter(at=>p._legal(piece,...at.split(',').map(Number))));
      for(let step=0,attempts=0;step<refine&&attempts<100*refine;attempts++){
        results.sort(rank);
        const elite=results[Math.floor(random()**3*Math.min(results.length,8))];
        const plan=elite.plan.slice();
        const i=Math.floor(random()*pieces.length);
        const roll=random();
        const at=roll<.33?plan[i].at:roll<.6?pick(plan).at:pick(tiles[i]);
        const j=plan.findIndex(x=>x.at===at);
        const dir=pick(['RIGHT','RIGHT','DOWN','UP','LEFT',plan[i].dir]);
        if(j!==-1 && i!==j)plan[j]={at:plan[i].at,dir:random()<.5?plan[i].dir:plan[j].dir};
        plan[i]={at,dir};
        const sig=JSON.stringify(plan);
        if(seen.has(sig)||!valid(state,plan))continue;
        seen.add(sig);
        await run('refine-'+(++step),plan);
      }
    }
    results.sort(rank);
    const {key,plan,tests}=results[0];
    const board=plan.map(({at,dir},i)=>{
      const [r,c]=at.split(',').map(Number),rec=data.chess[units[i].id];
      // Engine row 0 is at the bottom. The human-facing grid starts top left.
      return {name:(rec.isGolden?'★':'')+rec.name,row:13-r,col:c-1,facing:dirs[dir],at,dir,
        tile:at.replace(',','/'),face:dir[0],skill:p.loadoutFor(rec).skillIndex+1};
    });
    return {version,modeId,stageId,bossId,bandId,hp,shop,active,inactive,units,
      note:'仅模拟当前首领战。默认潜能 1、养成 0、引擎默认技能与模组，未录入的装备、手牌、召唤物、机变和临时效果均未计入。坐标从左上角算起，内部行 12–9、列 2–10。',
      key,board,tests,results:results.map(({key,wins,remaining,hp,time})=>({key,wins,trials,remaining,hp,time}))};
  } finally {m.dispose();}
}
