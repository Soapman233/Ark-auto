// Offline only. node tools/pc_champion_replay.mjs game00 game01 game02
// Only the named logs are opened. No input, live worker changes or training.
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {registerHooks} from 'node:module';
import {isDeepStrictEqual} from 'node:util';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';

const kit=new URL('../.runtime/ark-full/ArkHarness/',import.meta.url);
const policy=new URL('../runs/webtrain/main/cycles/20/champion.json',import.meta.url);
const version='act3autochess@V3_1_1';
const hashes={
  policy:'353188153b0b4b46d6cbe75d0385a9f8ba66602599f23d59d2ea8d0464338cd4',
  economy:'ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131',
  spec:'b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6',
  bridge:'a6750a6c713d4201b69691caeaee679bc59a996a0332da6c51fc192fc40aefdf'
};
function checked(bytes,key){
  if(createHash('sha256').update(bytes).digest('hex')!==hashes[key])
    throw Error('回放版本与已核对的文件不同 '+key);
  return bytes;
}

// Only this offline module instance exposes the original arrays on return.
// No re-implementation of the tokenizer, filters or network. Hook removed
// before any replay request. Do not import this CLI in a live process.
async function engine(){
  const checkpoint=new URL('models/alpha-ark/econ-v0.3.0',kit);
  checked(readFileSync(checkpoint),'economy');
  checked(readFileSync(new URL(checkpoint.href+'.json')),'spec');
  const {loadEngine,buildShadow}=await import(new URL('bridge/sidecar.mjs',kit));
  const target=new URL('bridge/alpha_ark.mjs?pc-champion-offline',kit).href;
  const hook=registerHooks({load(url,context,next){
    const response=next(url,context);
    if(url!==target)return response;
    const source=checked(response.source,'bridge').toString();
    const mark='return { value, probability, action:';
    if(source.split(mark).length!==2)throw Error('无法核对 AlphaArk 返回值');
    return {...response,source:source.replace(mark,'return { candidates, logits, value, probability, action:')};
  }});
  let predict;
  try{({predict}=await import(target));}finally{hook.deregister();}
  process.env.ARK_ENGINE_VERSION=version;
  const E=await loadEngine(fileURLToPath(new URL('engines/newsim-lifted/',kit)));
  if(E.data.config.version.id!==version)throw Error('实机数据版本不符');
  return {E,buildShadow,predict,path:fileURLToPath(checkpoint)};
}

export function parseSnapshot(text){
  const lines=text.split(/\r?\n/);
  // Take only complete JSONL records if the logger is still appending.
  const incomplete=!!lines.at(-1);
  lines.pop();
  return {rows:lines.filter(Boolean).map(JSON.parse),incomplete};
}

const modes=new Set(['mode_multi_abyss','mode_multi_hard','mode_multi_normal','mode_multi_funny']);
const gameNumber=game=>/^game\d+$/.test(game)?Number(game.slice(4)):NaN;

// No real room ID is present in ScreenState. A numeric game directory or an
// ai_0 player label cannot prove identity. Demand corroborating public state.
function fingerprint(s){
  const {bossId,drawnDisabledBonds}=s.match;
  if(!bossId||!Array.isArray(drawnDisabledBonds)||!drawnDisabledBonds.length)return null;
  return {boss:bossId,draw:[...drawnDisabledBonds].sort()};
}
function roster(s){
  return new Set([...s.self.board,...s.self.hand].filter(p=>p?.kind==='chess'&&p.id).map(p=>p.id));
}
export function validateSegments(parts){
  let id=-1,time=-Infinity,round=0,match,prior;
  const segments=[];
  if(!parts.length)throw Error('需要显式指定同局存档');
  for(const [i,part] of parts.entries()){
    const {game,rows,incomplete}=part;
    const n=gameNumber(game),first=rows[0],last=rows.at(-1);
    if(!Number.isSafeInteger(n)||n<=id||!first)throw Error('存档编号、顺序或内容无效');
    const gapSec=i?Math.round((first.t-time)*100)/100:null;
    id=n;
    const attachments=rows.filter(x=>x.decision==='match attached');
    const predictions=rows.filter(x=>x.alphaArk);
    const note={game,gapSec,predictions:predictions.length,stopped:last.decision==='stop'};
    segments.push(note);
    if(i+1<parts.length&&(!note.stopped||incomplete))
      throw Error(game+' 未在中断处结束，无法拼接');
    for(const row of rows){
      if(!Number.isFinite(row.t)||row.t<time)throw Error(game+' 时间逆序');
      time=row.t;
      if(row.decision==='match start'||(row!==last&&['match end','stop'].includes(row.decision)))
        throw Error(game+' 存在额外开局或结算，不能作为中断接管');
      if(row.round!=null){
        if(!Number.isInteger(row.round)||row.round<1||row.round>15||row.round<round)
          throw Error(game+' 回合逆序或无效');
        round=row.round;
        note.from??=round;
        note.to=round;
      }
    }
    if(!predictions.length&&!attachments.length){
      // Failed attachment (e.g. map unreadable) is context, not a source
      // of any game state. Only accept it BETWEEN two identified segments.
      if(!i||i+1===parts.length||!note.stopped||!note.from||
          !rows.some(x=>x.result?.modeId===match.mode)||
          rows.some(x=>x.command||x.state||!['shop observation warning','stop'].includes(x.decision)
            ||x.result?.modeId&&x.result.modeId!==match.mode))
        throw Error(game+' 中断片段身份不明');
      note.status='unattached_stop_only';
      continue;
    }
    const attach=attachments[0],a=attach?.result;
    if(attachments.length!==1||!Number.isInteger(attach.round)||!a||!modes.has(a.mode)||
       !/^act3autochess_m\d{2}$/.test(a.stage)||a.band!=='band_bonus'||
       !predictions.length||rows.indexOf(attach)>rows.indexOf(predictions[0]))
      throw Error(game+' 未确认单次多人复奏接管与后续决策');
    const identity={mode:a.mode,stage:a.stage,band:a.band};
    match??=identity;
    if(!isDeepStrictEqual(identity,match))throw Error(game+' 接管模式、地图或指挥官不一致');
    for(const row of predictions){
      const s=row.state;
      if(s?.config?.modeId!==match.mode||s.match?.stageId!==match.stage||
          s.self?.bandId!==match.band||row.round!==s.match.round)
        throw Error(game+' 决策状态与接管信息不符');
    }
    const economic=predictions.filter(x=>x.screen==='prep');
    const next=economic[0]?.state;
    if(parts.length>1&&!next)throw Error(game+' 缺少可比对的整备状态');
    if(prior){
      const old=fingerprint(prior);
      if(!old||!isDeepStrictEqual(old,fingerprint(next)))throw Error(game+' 首领或禁用盟约无法交叉确认');
      if(next.match.round-prior.match.round>1)throw Error(game+' 接管回合不相邻');
      const observed=roster(next);
      note.sharedOperators=[...roster(prior)].filter(id=>observed.has(id)).length;
      if(!note.sharedOperators)throw Error(game+' 阵容无法交叉确认');
    }
    prior=economic.at(-1)?.state;
    note.status='attached';
  }
  return {match,segments};
}

export function compare(actual,logged){
  const {candidates,logits}=actual;
  if(!Array.isArray(candidates)||!candidates.length||logits?.length!==candidates.length||
      !logits.every(Number.isFinite))throw Error('候选与原始评分不完整');
  const best=logits.indexOf(Math.max(...logits));
  const failures=[];
  if(candidates.length!==logged.count)failures.push('count');
  if(!isDeepStrictEqual(actual.action,logged.action)||
      !isDeepStrictEqual(candidates[best].act,logged.action))failures.push('action');
  if(actual.value!==logged.value)failures.push('value');
  if(actual.probability!==logged.probability)failures.push('probability');
  return {failures,best};
}

export function translated(action){
  const {kind,uid,to,item,target,idx}=action;
  if(kind==='field'||kind==='bench')return {name:'move',uid,to,dir:'RIGHT'};
  if(kind==='equip')return {name:kind,itemUid:item,targetUid:target};
  if(kind==='sell')return {name:kind,uid};
  if(['offer','buy','card'].includes(kind))return {name:kind==='offer'?'reward':kind,slot:idx};
  if(kind==='freeze')return {name:kind,frozen:true};
  if(['end','refresh','level'].includes(kind))return {name:kind};
  throw Error('未核对的 AlphaArk 动作 '+kind);
}

export function counter(previous){
  // AlphaBackend resets its choices when the turn changes. Live.io_holdings
  // resets the receipt count separately, AFTER the next opening card draft.
  const stats={buys:0,sells:0,refreshes:0,steps:0},fielded=new Set(),benched=new Set();
  let frozen=false;
  return {
    request:phase=>{
      const carry=phase==='card'&&previous;
      return {stats:{...stats,steps:carry?previous.stats.steps:stats.steps},
        fielded:[...fielded],benched:[...benched],frozen:carry?previous.frozen:frozen};
    },
    record(row){
      const {kind,uid}=row.alphaArk.action;
      const key=({buy:'buys',sell:'sells',refresh:'refreshes'})[kind];
      if(key)stats[key]++;
      if(kind==='field')fielded.add(uid);
      if(kind==='bench')benched.add(uid);
      if(kind==='freeze')frozen=true;
      if(row.screen==='prep'&& !['end','ready'].includes(row.command?.name))stats.steps++;
    }
  };
}

function snapshot(ps){
  const bonds={};
  for(const [id,b] of Object.entries(ps.bonds)){
    if(b.active)bonds[ps.gd.bond(id).name]=b.layers??0;
  }
  return {bonds};
}

export function reason(round,hp,kind,prior,chosen){
  if(round<8||round>15)return 'outside_rounds';
  if(chosen&&chosen!=='sargon')return 'plan_already_selected';
  if(!prior)return 'missing_previous_round';
  if(hp<10)return 'low_life';
  if(!['sell','bench','level','refresh','end','equip'].includes(kind))return 'ineligible_base_action';
  return 'no_eligible_alternative';
}

export async function createAdvisor(){
  const {controller11,features}=await import('../lib/eleven-control.mjs');
  const model=JSON.parse(checked(readFileSync(policy),'policy'));
  if(model.format!=='silver-eleven-v1')throw Error('留用策略格式不符');
  for(const [branch,order] of Object.entries(features))validateRanker(model.nets[branch],order);
  const points={},controller=controller11({model},points);
  let chosen;
  return function advise(m,ps,result,best,prior){
    const r=m.round,kind=result.action.kind;
    if(!prior||r<8||r>15)return {skipped:reason(r,ps.lp,kind,prior,chosen)};
    // buildShadow owns this disposable seat. Do not replay either the
    // suggested operation or web-only layout changes on the next frame.
    m.arkLastRound=prior;
    const before=new Set(Object.keys(points.eleven));
    const index=controller.pick(r,m,ps,result.candidates,result.logits,best,{});
    const scores=[];
    for(const [branch,event] of Object.entries(points.eleven)){
      if(before.has(branch))continue;
      const score=rankScore(model.nets[branch],event.state.x);
      scores.push({branch,target:event.state.target,score,threshold:model.thresholds[branch],
        selected:!!event.plan,detail:event.state.detail});
      if(event.plan)chosen=event.plan;
    }
    if(index===best)return {scores,skipped:scores.length?'below_threshold':reason(r,ps.lp,kind,prior,chosen)};
    if(!result.candidates[index]||!chosen)throw Error('策略建议未命中原候选');
    return {scores,advice:{branch:chosen,from:result.action,to:result.candidates[index].act,
      gap:result.logits[best]-result.logits[index]}};
  };
}

export async function replay(...games){
  if(!games.length||games.some(g=>typeof g!=='string'||!Number.isSafeInteger(gameNumber(g))))
    throw Error('请显式指定 gameNN 对局编号');
  const parts=games.map(game=>({game,...parseSnapshot(readFileSync(
    new URL('logs/live/alpha-ark/'+game+'/decisions.jsonl',kit),'utf8'))}));
  const {match,segments}=validateSegments(parts);
  const rows=parts.flatMap(p=>p.rows);
  const advise=await createAdvisor();
  const {E,buildShadow,predict,path}=await engine();
  const out={games,segments,version,policy:'webtrain/main/cycles/20',sha256:hashes.policy,
    base:'AlphaArk 0.3.0',...match,rows:rows.length,incomplete:parts.some(p=>p.incomplete),
    verified:0,candidates:0,rounds:{},mismatches:[],evaluations:[],advice:[],skipped:{},
    translated:0,overrides:[],restarts:[],stops:rows.filter(x=>x.decision==='stop').length,
    cutoffs:rows.filter(x=>x.decision==='prep cutoff').map(x=>x.round),
    note:'只对比经济动作。用上轮末次整备和本轮首次整备的可见差值近似战斗增层。原日志仅存候选数量、选中动作、值和概率，可复算全部 logits，但无法逐项比对历史 logits。命令一致不保证动作执行成功。未模拟改选后的结果，也未复现网页版第八轮基础策略和站位。'};
  let round,counts,last,prior,requestId,game,seq=0,reliable=true;
  const skip=k=>{out.skipped[k]=(out.skipped[k]??0)+1;};
  for(const row of rows){
    if(row.decision==='match attached'){
      // A new Python backend has no shop counters or field/bench history.
      // Keep the visible neighbouring-round snapshots and controller memory.
      game=parts.find(p=>p.rows.includes(row)).game;
      if(seq)out.restarts.push({game,round:row.round,seq:seq+1});
      counts=counter();
      requestId=undefined;
      continue;
    }
    if(!row.alphaArk)continue;
    const s=row.state,r=row.round,kind=row.alphaArk.action.kind;
    if(r!==round){
      prior=undefined;
      last=round===r-1?last:undefined;
      counts=counter(counts?.request());
      round=r;
      out.rounds[r]={verified:0,hp:s.self.lp,actions:{}};
    }
    if(row.alphaArk.id<=requestId)throw Error(game+' 请求编号重置但无接管证据');
    requestId=row.alphaArk.id;
    // The supply draft uses the same card head but logs screen=equipmentSelection.
    const phase=kind==='card'?'card':({prep:'econ',reward:'offer'})[row.screen];
    if(!phase)throw Error('未知决策类型 '+row.screen);
    const opts={encodingOnly:true};
    if(Number.isInteger(s.rngState)){
      opts.rng=E.createRng(s.rngState===0?(-0x6d2b79f5)>>>0:s.rngState);
      if(s.rngState===0)opts.rng();
    }
    const sh=buildShadow(E,s,opts);
    const {m,ps}=sh;
    try{
      seq++;
      const result=await predict(E,sh,{path,state:s,phase,...counts.request(phase)});
      const {best,failures}=compare(result,row.alphaArk);
      counts.record(row);
      const rr=out.rounds[r];
      rr.actions[kind]=(rr.actions[kind]??0)+1;
      if(failures.length){
        out.mismatches.push({game,round:r,seq,failures});
        reliable=false;
        skip('base_mismatch');
        continue;
      }
      rr.verified++;
      out.verified++;
      out.candidates+=result.candidates.length;
      const expected=translated(result.action);
      if(isDeepStrictEqual(expected,row.command))out.translated++;
      else out.overrides.push({game,round:r,seq,expected,logged:row.command,source:row.decisionSource,
        timeLeftSec:row.timeLeftSec,submitted:row.result?.submitted});
      if(!reliable){skip('earlier_mismatch');continue;}
      if(phase!=='econ'){skip('non_econ');continue;}
      const current=snapshot(ps);
      if(last?.round===r-1)prior={...current,round:r-1,before:last};
      rr.openingBonds??=current.bonds;
      rr.lastBonds=current.bonds;
      rr.peak=Math.max(rr.peak??0,...Object.values(current.bonds));
      last={...current,round:r};
      const {scores,skipped,advice}=advise(m,ps,result,best,prior);
      for(const score of scores??[])out.evaluations.push({game,round:r,seq,...score});
      if(advice)out.advice.push({game,round:r,seq,...advice,proposedCommand:translated(advice.to),
        originalOverride:row.decisionSource,timeLeftSec:row.timeLeftSec});
      else skip(skipped);
    }finally{sh.m.dispose();}
  }
  out.allVerified=out.verified>0&&!out.mismatches.length;
  return out;
}

if(import.meta.url===pathToFileURL(process.argv[1]??'').href){
  const report=await replay(...process.argv.slice(2));
  console.log(JSON.stringify(report,null,2));
  if(!report.allVerified)process.exitCode=1;
}
