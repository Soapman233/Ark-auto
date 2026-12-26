// Offline N15, snowfield #11, 复奏, DOT/TIMES, 茧. No device or game client IO.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {Worker,workerData,parentPort} from 'node:worker_threads';
import {version} from '../lib/study.mjs';
import {alpha,startPlacement} from '../lib/models.mjs';

const modeId='mode_single_15',stageId='act3autochess_m11',bossId='boss_12';
const arrows={UP:'↑',RIGHT:'→',DOWN:'↓',LEFT:'←'};
function integer(v,max,label){
  if(!Number.isInteger(v)||v<1||v>max) throw Error(label+' 必须是 1 至 '+max+' 的整数');
  return v;
}
function find(book,input){
  const key=input.replace(/^★/,'');
  const matches=Object.values(book).filter(x=>!x.isDiy&&!x.isHidden&&x.name===key&&x.isGolden===input.startsWith('★'));
  if(matches.length!==1)throw Error('无法唯一识别 '+input);
  return matches[0];
}
function roster(spec,data,DIRS,checkLoadout){
  const loadout={};
  const raw=spec.units?.map(v=>[null,v])??Object.entries(spec.board??{});
  integer(raw.length,spec.cap??8,'人数');
  const units=raw.map(([at,v])=>{
    const label=typeof v==='string'?v:v.name;
    const rec=find(data.chess,label);
    if(rec.name==='凛御银灰')throw Error('本局谢拉格未激活，请用已持有的仇白或华法琳等灵巧干员');
    const skill=v.skill??spec.skills?.[rec.name];
    if(skill!=null)loadout[rec.baseId]={skill:integer(skill,3,'技能')-1};
    const items=v.items??spec.items?.[at]??spec.items?.[rec.name]??[];
    if(!Array.isArray(items)||items.length>2)throw Error('每人最多两件装备');
    const face=spec.faces?.[at]??v.face??'R';
    const dir=DIRS.find(d=>d===face||d[0]===face);
    if(!dir)throw Error('朝向应为 U/R/D/L');
    return {label,rec,at:at?.replace('/',','),dir,items:items.map(x=>find(data.items,x).id)};
  });
  const checked=checkLoadout(loadout,id=>data.chess[id]);
  if(!checked.ok)throw Error(checked.detail);
  return {units,loadout:checked.loadout};
}

export async function evaluate(spec){
  const worker=new Worker(new URL(import.meta.url),{workerData:{version,courtTrial:spec}});
  try{
    return await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('离线站位模拟超时')),240000);
      worker.once('message',resolve);
      worker.once('error',reject);
      worker.once('exit',()=>{clearTimeout(timer);reject(Error('站位模拟没有返回结果'));});
    });
  }finally{await worker.terminate();}
}

async function simulate(spec,service){
  // The combat code reads its own process-wide data during import. Select the
  // same version for the match and combat before either module is evaluated.
  await import('../.runtime/engine/tools/versions/runtime.mjs');
  const {getData}=await import('../.runtime/engine/server/data.js');
  const data=getData();
  if(data.config?.version?.id!==version)throw Error('引擎版本不一致');
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {SharedPool,bannedChessForBonds}=await import('../.runtime/engine/server/match/pool.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {planLayout,fieldModel,leaderChainPlan}=await import('../.runtime/engine/server/match/bot.js');
  const {buildNormalWave}=await import('../.runtime/engine/server/match/waves.js');
  const {DIRS,frontOf}=await import('../.runtime/engine/server/sim/dir.js');
  const {checkLoadout,resolveLoadout}=await import('../.runtime/engine/shared/protocol.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  const {inspectCourt}=await import('../lib/court-layout.mjs');
  const {laneScore}=await import('../lib/silver-conditional.mjs');
  const round=integer(spec.round,14,'回合'),hp=integer(spec.hp??18,100,'生命');
  const trials=integer(spec.trials??3,32,'样本数'),seed=integer(spec.seed??51001,1900000000,'种子');
  const {units,loadout}=roster(spec,data,DIRS,checkLoadout),cap=integer(spec.cap??8,12,'可部署人数');
  const bondKey=label=>Object.keys(data.bonds).find(k=>k===label||data.bonds[k].name===label);
  const skills=Object.fromEntries(units.map(({rec,label})=>[label,
    resolveLoadout(loadout,rec,id=>data.chess[id]).skillIndex+1]));
  const layers={};
  for(const [label,n] of Object.entries({...spec.visibleBonds,...spec.bonds})){
    const k=bondKey(label);
    if(!k||!Number.isInteger(n)||n<0||n>999)throw Error('盟约或层数无效 '+label);
    layers[k]=n;
  }
  const core=['阿戈尔','卡西米尔','叙拉古','伊比利亚','谢拉格'];
  const inferred=['精准','迅捷','助力','聚合','奥术'].filter(n=>!Object.hasOwn(layers,bondKey(n)));
  const disabled=(spec.disabledBonds??[...core,...inferred]).map(bondKey);
  if(disabled.includes(undefined))throw Error('无法识别开局盟约');
  function create(s){
    const errors=[];
    const m=new Match({roomCode:'COURT',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
      seed:s,data,scheduler:new VirtualScheduler(),seats:[{seat:0,playerId:'offline',name:'offline',isBot:true,connected:true}],
      send:()=>true,broadcast(){},onEnd(){},log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
    const banned=bannedChessForBonds(m.gd,disabled,m.staticInactiveBonds);
    Object.assign(m,{stageId,stage:m.gd.stage(stageId),bossId,factions:['DOT','TIMES'],round,phase:'PREP',wave:null,
      disabledBonds:disabled,bannedChess:banned,pool:new SharedPool(m.gd,{banned})});
    const p=m.order[0];
    Object.assign(p,{lp:hp,bandId:'band_bonus',loadout,deployCapBonus:cap-p.gd.deployCap});
    p.shop.level=integer(spec.shop??1,6,'商店等级');
    p.ops=Object.fromEntries(units.map(u=>[u.rec.charId,{potential:1,cultivate:0}]));
    p.invalidateDeployMap();
    if(round===14)m._planBossWaves();
    else m.wave=buildNormalWave(m.gd,m.rngWaves,m.factions,round);
    const pieces=units.map(u=>p.newPiece('chess',u.rec.chessId,{items:u.items.map(id=>p.newPiece('item',id))}));
    const legal=(i,k)=>/^\d+,\d+$/.test(k)&&p._legal(pieces[i],...k.split(',').map(Number));
    function install(plan){
      if(new Set(plan.map(t=>t.at)).size!==units.length||!plan.every((t,i)=>legal(i,t.at)))throw Error('站位不合法或重叠');
      p.board.clear();
      plan.forEach(({at,dir},i)=>{pieces[i].dir=dir;p.board.set(at,pieces[i]);});
      p.recompute();p.layers={...layers};p.recompute();
      if(p.board.size!==pieces.length)throw Error('引擎拒绝了站位');
    }
    return {m,p,pieces,errors,legal,install};
  }
  const candidates=[],seen=new Set(),limit=integer(spec.layouts??48,120,'站位上限');
  const state=create(seed),{m,p,pieces,legal,install}=state;
  try{
    function add(type,plan){
      const key=JSON.stringify(plan);
      if(seen.has(key)||candidates.length>=limit)return;
      install(plan);seen.add(key);
      const active=Object.fromEntries(Object.entries(p.bonds).filter(([,b])=>b.active).map(([key,b])=>[data.bonds[key].name,b.layers??0]));
      candidates.push({type,plan,court:inspectCourt(p),active});
    }
    if(units[0].at)add('当前',units.map(({at,dir})=>({at,dir})));
    const engine=planLayout(m,p,pieces);
    const toPlan=source=>pieces.map(u=>({at:source.get(u.uid),dir:source.dirs?.get(u.uid)??'RIGHT'}));
    add('引擎',toPlan(engine));
    if(spec.alpha&&service){
      const ai=await alpha('alpha_full',data,await service.ready,modeId);
      for(const _ of ai.strategy.prepEnd(m,p)){ /* only the placement phase */ }
      const info=ai.stateOf(p),pick=info.rounds.at(-1)?.pick;
      if(info.errs.length||!pick||pick[5])throw Error(info.errs[0]??pick?.[5]??'布阵模型未响应');
      add('AlphaArk',pieces.map(u=>({at:p.find(u.uid).key,dir:u.dir||'RIGHT'})));
    }
    const chain=leaderChainPlan(m,p,pieces,engine);
    if(chain)add('拦截',toPlan(chain));
    const index=n=>units.findIndex(u=>u.rec.name===n);
    const a=index('阿米娅'),mon=index('Mon3tr'),center=index('佩佩');
    const rearNames=spec.rear?[spec.rear]:['仇白','卡达','华法琳','隐德来希','云迹','霜叶','陨星','水灯心','帕拉斯'];
    const rears=rearNames.filter(n=>index(n)>=0).slice(0,3);
    // 茧 stays at (10,10). Keep the rear slot facing Pepe and reserve the
    // two right-hand tiles for operators able to deal damage to the boss.
    if(round===14&&units.length===8&&[a,mon,center].every(i=>i>=0)){
      for(const name of rears){
        const focus=[];
        const put=(i,at,dir='RIGHT')=>{focus[i]={at,dir};};
        put(center,'10,7');put(index(name),'10,6');put(a,'9,7','UP');put(mon,'9,6');
        for(const [at,pref] of [
          ['10,8',['艾雅法拉','逻各斯','鸿雪','卡达','水灯心']],
          ['11,8',['塔露拉','机械师','隐德来希','帕拉斯']],
          ['11,7',['卡达','华法琳','风絮','隐德来希','帕拉斯']],
          ['11,6',['云迹','遥','纯烬艾雅法拉','风絮','华法琳']]
        ]){
          const available=units.map((u,i)=>i).filter(i=>!focus[i]&&legal(i,at));
          const rank=i=>{
            const pos=pref.indexOf(units[i].rec.name);
            return (pos<0?100:pos*2)-Number(units[i].rec.isGolden);
          };
          const pick=available.sort((i,j)=>rank(i)-rank(j))[0];
          if(pick!=null)put(pick,at);
        }
        if(units.every((_,i)=>focus[i]&&legal(i,focus[i].at)))add('集火·'+name,focus);
      }
    }
    // Optional fallback when Mon3tr never enters the shop. This deliberately
    // gives Amiya's support to Eyja, and therefore is not a complete court.
    if(round===14&&mon<0&&units.length===8){
      const fallback={'艾雅法拉':'10,7','佩佩':'10,8','机械师':'9,6','阿米娅':'9,7',
        '仇白':'10,6','遥':'11,6','卡达':'11,7','塔露拉':'11,8'};
      const plan=units.map(({rec})=>({at:fallback[rec.name],dir:rec.name==='阿米娅'?'UP':'RIGHT'}));
      if(new Set(plan.map(t=>t.at)).size===8&&plan.every((t,i)=>t.at&&legal(i,t.at)))add('艾雅集火',plan);
    }
    const lane=laneScore(fieldModel(m,p));
    for(const {type,plan} of candidates.slice()){
      if(type.startsWith('集火')||[a,mon,center].some(i=>i<0))continue;
      for(const name of rears){
        const rear=index(name);
        if(new Set([a,mon,center,rear]).size!==4)throw Error('身后干员须独立于其他三人');
        const fixed=new Set(plan.filter((_,i)=>![a,mon,center,rear].includes(i)).map(x=>x.at));
        const free=(i,at)=>!fixed.has(at)&&legal(i,at);
        const all=[];
        for(const tile of p.deployMap().keys()){
          if(!free(center,tile))continue;
          const [r,c]=tile.split(',').map(Number);
          for(const d of DIRS){
            const sk=frontOf(r,c,d,-1).join(',');
            if(!free(rear,sk))continue;
            for(const face of DIRS){
              const ak=frontOf(r,c,face,-1).join(',');
              if(sk===ak||!free(a,ak))continue;
              for(const dr of [-1,0,1])for(const dc of [-1,0,1]){
                const mk=[r+dr,c+dc].join(',');
                if([sk,ak,tile].includes(mk)||!free(mon,mk))continue;
                const next=plan.slice();
                next[center]={at:tile,dir:d};next[rear]={at:sk,dir:d};
                next[a]={at:ak,dir:face};next[mon]={at:mk,dir:plan[mon].dir};
                const keep=next.filter((x,i)=>x.at===plan[i].at).length;
                const score=lane(tile,d)+keep*3+(tile===plan[center].at?9:0);
                all.push({tile,score,next});
              }
            }
          }
        }
        const selected=new Set();
        for(const {tile,next} of all.sort((x,y)=>y.score-x.score)){
          if(selected.has(tile))continue;
          add(type+'·'+name,next);selected.add(tile);
          if(selected.size===2)break;
        }
      }
    }
    if(spec.swap){
      const first=candidates.slice();
      for(let i=0;i<units.length;i++)for(let j=i+1;j<units.length;j++)for(const {type,plan} of first){
        if(candidates.length>=limit||!legal(i,plan[j].at)||!legal(j,plan[i].at))continue;
        const next=plan.slice();[next[i],next[j]]=[next[j],next[i]];
        add(type+'换位'+i+'-'+j,next);
      }
    }
  }finally{m.dispose();}
  for(const choice of candidates){
    const tests=[];
    for(let i=0;i<trials;i++){
      const trial=create(seed+i),{m,p,errors}=trial;
      try{
        trial.install(choice.plan);
        m.endPrep();
        const pool=m.bossPool,runner=m.runner;
        const done=await runMatch(m,()=>round===14?pool.hp<=0||m.teamLp<=0||m.phase!=='FINAL_ASSAULT':
          m.phase==='SETTLE'||m.phase==='RESULT'||m.round!==round);
        if(!done||errors.length||m.errorCount||m.simErrors||m.round!==round)throw Error(errors[0]??'战斗没有正常结算');
        const remaining=round===14?Math.ceil(pool.hp):undefined;
        const life=Math.max(0,round===14?m.teamLp:p.lp);
        const skill=p.bonds.skillfulShip;
        tests.push({seed:seed+i,life,win:life>0&&!(remaining>0),remaining,bossHp:round===14?pool.maxHp:undefined,
          seconds:runner?.time,damage:pool?.ops&&Object.fromEntries(pool.ops),skill:skill?.active?skill.layers:0});
      }finally{m.dispose();}
    }
    const avg=k=>Number((tests.reduce((n,t)=>n+t[k],0)/trials).toFixed(2));
    const damage={};
    if(round===14)for(const test of tests)for(const hit of Object.values(test.damage??{})){
      const rec=data.chess[hit.chess];
      const name=rec?(rec.isGolden?'★':'')+rec.name:hit.chess;
      damage[name]=(damage[name]??0)+hit.dmg/trials;
    }
    const meanDamage=Object.fromEntries(Object.entries(damage).sort((a,b)=>b[1]-a[1]).map(([k,v])=>[k,Math.round(v)]));
    Object.assign(choice,{wins:tests.filter(t=>t.win).length,hp:avg('life'),skill:avg('skill'),remaining:round===14?avg('remaining'):undefined,
      seconds:tests.every(t=>Number.isFinite(t.seconds))?avg('seconds'):undefined,meanDamage,
      field:choice.plan.map(({at,dir},i)=>units[i].label+' '+at.replace(',','/')+arrows[dir]),tests});
  }
  candidates.sort((x,y)=>(spec.court?Number(y.court.full)-Number(x.court.full):0)||y.wins-x.wins||
    (x.remaining??0)-(y.remaining??0)||y.hp-x.hp||y.skill-x.skill||Number(y.court.full)-Number(x.court.full)||
    (x.wins===trials?(x.seconds??0)-(y.seconds??0):0));
  return {version,round,hp,seed,trials,stageId,bossId,offline:true,frame:spec.frame,layers,skills,disabled,
    note:'本地模拟 N15 复奏 #11 持续、频次及主首领茧。常规波次由引擎生成，附加禁用项为估计值。默认潜能1养成0，未计入手牌、机变及未录入的装备。'+
      (spec.court?'本次优先四合院，首选方案可能降低生存率。':''),candidates};
}

function readSnapshot(){
  const folder=new URL('../.runtime/court-mumu-01/',import.meta.url);
  const read=f=>readFileSync(new URL(f,folder),'utf8').replace(/^\uFEFF/,'');
  const state=JSON.parse(read('state.json'));
  const log=read('log.jsonl').trim().split('\n').reverse().map(line=>JSON.parse(line));
  const current=log.find(row=>row.observation?.round)?.observation.round;
  if(current!==state.round)throw Error('最新回合与已记阵容不同步');
  const record=log.find(row=>row.observation?.round===current&&row.observation.scene==='shop'&&row.observation.hp>0);
  if(!record)throw Error('缺少同回合的商店记录');
  const {observation:obs,frame}=record;
  return {...state,frame,hp:obs.hp,bonds:{...state.bonds,...obs.visibleBonds}};
}

if(workerData?.courtTrial){
  const input=workerData.courtTrial;
  const batch=Array.isArray(input)?input:[input];
  integer(batch.length,32,'对照阵容数');
  const service=batch.some(s=>s.alpha)?startPlacement():null;
  try{
    if(service)await service.ready;
    const results=[];
    for(const spec of batch)results.push(await simulate(spec,service));
    parentPort.postMessage(Array.isArray(input)?results:results[0]);
  }finally{service?.close();}
}
else if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  const {values,positionals}=parseArgs({allowPositionals:true,options:{
    ...Object.fromEntries(['json','help','alpha','court','swap','live'].map(k=>[k,{type:'boolean'}])),
    ...Object.fromEntries(['hp','round','trials','seed','rear','bonds','layouts'].map(k=>[k,{type:'string'}]))}});
  if(values.help){
    console.log('node tools/court-layout.mjs [文件] [--round 8 --hp 16 --trials 3 --rear 仇白 --bonds 灵巧=60,炎=10 --json]\n'+
      '--alpha 加入站位网络，--swap 扩展换位，--layouts 最多计算的布局数，--court 把完整四合院排在最前面，即使生存率较低。\n'+
      '--live 只读 court-mumu-01 已保存阵容及同回合最近商店截图记录。\n'+
      '只读本地 JSON 或标准输入。提供 round 与 units 名称数组或 board 和 faces，★表示精锐。可选 skills、items、shop、bonds、hp、seed、trials。支持多个快照组成的 JSON 数组。');
  }else{
    if(values.live&&positionals.length)throw Error('--live 与快照文件不可同时指定');
    const input=values.live?readSnapshot():JSON.parse(readFileSync(positionals[0]??0,'utf8').replace(/^\uFEFF/,''));
    for(const spec of Array.isArray(input)?input:[input]){
      for(const k of ['hp','round','trials','seed','layouts'])if(values[k]!=null)spec[k]=Number(values[k]);
      for(const k of ['alpha','court','swap'])if(values[k])spec[k]=true;
      if(values.rear)spec.rear=values.rear;
      if(values.bonds)spec.bonds={...spec.bonds,...Object.fromEntries(values.bonds.split(/[,，]/).map(e=>{const [k,v]=e.split('=');return [k,Number(v)];}))};
    }
    const result=await evaluate(input);
    if(values.json)console.log(JSON.stringify(result,null,2));
    else for(const [i,row] of (Array.isArray(result)?result:[result]).entries()){
      console.log('阵容',i+1,row.note);
      if(row.frame)console.log('本地商店记录',row.frame,'模拟回合',row.round,'生命',row.hp);
      console.table(row.candidates.map(c=>({方案:c.type,存活并过关:c.wins+'/'+row.trials,余命:c.hp,灵巧:c.skill,四合院:c.court.full,首领剩余:c.remaining??'—',模拟秒数:c.seconds??'—'})));
      for(const c of row.candidates.slice(0,4))console.log(c.type,c.field.join('，'));
      if(row.round===14)console.log('首选方案平均首领伤害',row.candidates[0].meanDamage);
    }
  }
}
