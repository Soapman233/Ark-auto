// Offline replay of observed shop-to-shop transitions and confirmed settlements.
import {createHash} from 'node:crypto';
import {existsSync,mkdirSync,readFileSync,renameSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {fieldAdvice,gamma,greedy,stateKey} from '../lib/field-q.mjs';

const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
const valid=(x,min,max)=>Number.isInteger(x)&&x>=min&&x<=max;
const knownState=s=>!!s&&valid(s.hp,1,99)&&valid(s.shop,1,6);
function observation({frame,observation:o}){
  const {scene,round,hp,gold,shop,slots,operator}=o;
  const result=scene==='result'?{confirmed:o.confirmed===true,outcome:o.outcome,level:o.level}:null;
  const bonds=scene==='battle'&&o.visibleBonds?Object.entries(o.visibleBonds)
    .filter(([k,n])=>/^[\p{Script=Han}]{1,12}$/u.test(k)&&valid(n,0,9999)):[];
  return {frame,scene,round,hp,gold,shop,slots,operator,...result,
    ...(bonds.length?{visibleBonds:Object.fromEntries(bonds)}:{}),upgrade:o.upgrade?.cost??null,
    cards:(o.cards??[]).map(({name,cost})=>({name,cost}))};
}
const labels=new Map([['查看升级','previewUpgrade'],['升级商店','upgrade'],['刷新商店','refresh'],
  ['确认准备','confirm'],['核对备战席','inspect'],['购买','buy'],['部署','deploy'],['朝向','face'],
  ['昆图斯变换','transform'],['换下','sell'],['开始回合','start'],['已确认','checked'],['查看','view'],
  ['领取精锐奖励','reward']]);
function describeGesture(row){
  const [verb,...detail]=(row.reason??'').split(' ');
  const type=labels.get(verb)??'unknown';
  return {type,detail:type==='unknown'?undefined:detail.join(' '),before:row.before,after:null};
}

// Ignore an unfinished tail from an active logger. A malformed committed record stops extraction.
export function extract(bytes){
  const prefix=bytes.subarray(0,bytes.lastIndexOf(10)+1);
  const byFrame=new Map(),actions=new Map(),groups=[],detached=[];
  let active=null;
  for(const [index,line] of prefix.toString('utf8').split('\n').entries()){
    if(!line.trim()) continue;
    let row;
    try{row=JSON.parse(line);}catch{throw Error('日志第 '+(index+1)+' 行不是完整 JSON');}
    if(row.frame&&row.observation){
      const o=observation(row);
      const prior=byFrame.get(o.frame);
      if(row.reprocessed===true){
        // An explicitly re-read battle/result updates the original frame in place.
        // Its appended line is not another game or another settlement.
        if(!prior||!['battle','result'].includes(o.scene)||
          !['unknown',o.scene].includes(prior.scene)||prior.round!=null&&prior.round!==o.round||
          prior.confirmed&&(!o.confirmed||prior.outcome!==o.outcome)) throw Error('复核记录与原帧冲突 '+o.frame);
        Object.assign(prior,o);
        continue;
      }
      if(prior) throw Error('重复观测帧 '+o.frame);
      const closed=active?.frames.at(-1)?.scene==='result';
      if(o.scene==='shop'&&valid(o.round,1,15)&&(o.round!==active?.round||closed)){
        const episode=!active||closed||o.round<active.round?o.frame:active.episode;
        active={episode,round:o.round,first:o,frames:[],actions:[],decisions:[]};
        groups.push(active);
      }
      byFrame.set(o.frame,o);
      active?.frames.push(o);
    }else if(row.policy?.execute===true&&active&&active.frames.at(-1)?.frame===row.frame&&
        row.policy.state?.round===active.round){
      const {action,arg}=row.policy;
      if(['go','roll','buy','reward','equip','upgrade'].includes(action))
        active.decisions.push({frame:row.frame,action,arg:typeof arg==='string'?arg:null});
    }else if(row.before&&row.gesture){
      const act=describeGesture(row);
      if(actions.has(row.before)) throw Error('同一帧有多个手势 '+row.before);
      actions.set(row.before,act);
      if(active&&active.frames.at(-1)?.frame===act.before) active.actions.push(act);
      else detached.push(act);
    }else if(row.before&&row.after){
      const act=actions.get(row.before);
      if(!act||act.after||byFrame.has(row.after)) throw Error('动作回执无法配对，行 '+(index+1));
      act.after=row.after;
    }
  }
  const rounds=groups.map((g,i)=>{
    const next=groups[i+1]?.first;
    const steps=g.actions.map(a=>({...a,observed:byFrame.has(a.after)}));
    const start=steps.find(a=>a.type==='start'&&Number(a.detail)===g.round&&a.observed&&
      byFrame.get(a.before)?.scene==='shop'&&byFrame.get(a.before)?.round===g.round);
    const hp=g.first.hp;
    const macro=firstMacro(g,steps,byFrame);
    const terminal=settlement(g,steps,start);
    if(terminal){
      const hpLost=valid(hp,1,99)&&valid(terminal.hp,0,99)?Math.max(0,hp-terminal.hp):null;
      const bonus=terminal.outcome==='main'?50:-10,advance=terminal.outcome==='main'?1:0;
      const reward={advance,hpLost,partial:advance+bonus-.15*(hpLost??0),layers:null,terminal:bonus};
      return {...g,actions:steps,status:'terminal',macro,terminal,reward,next:null};
    }
    let status='complete';
    if(!next) status='pending';
    else if(groups[i+1].episode!==g.episode||next.round!==g.round+1) status='gap';
    else if(!start) status='no-start';
    else if(!valid(hp,1,99)||!valid(next.hp,1,99)||
      g.frames.some(f=>f.scene==='shop'&&f.round===g.round&&f.hp!=null&&f.hp!==hp)) status='uncertain-hp';
    const reward=status==='complete'?{advance:1,hpLost:Math.max(0,hp-next.hp),
      partial:1-.15*Math.max(0,hp-next.hp),layers:null,terminal:null}:null;
    return {...g,actions:steps,status,macro,reward,next:reward?next:null};
  });
  return {format:'live-rounds-v1',bytes:prefix.length,digest:sha(prefix),detached,rounds};
}

function settlement(group,steps,start){
  const {frames,round}=group;
  if(!start||steps.filter(s=>s.type==='start').length!==1) return null;
  const launched=frames.findIndex(f=>f.frame===start.after);
  if(launched<0) return null;
  const after=frames.slice(launched);
  if(after[0].scene==='popup'&&!steps.some(s=>s.type==='confirm'&&s.before===start.after&&s.observed)) return null;
  const results=after.filter(f=>f.scene==='result'&&f.confirmed);
  if(results.length!==1) return null;
  const t=results[0];
  const preceding=after.slice(0,after.indexOf(t));
  if(t.round!==round||t.level!=null&&t.level!==15||preceding.some(f=>f.scene==='shop')||
    !(t.outcome==='main'&&round===14||t.outcome==='loss'&&round<=14)) return null;
  const battle=preceding.findLast(f=>f.scene==='battle'&&f.round===round&&f.visibleBonds);
  const visibleBattle=battle?{frame:battle.frame,values:battle.visibleBonds,
    sum:Object.values(battle.visibleBonds).reduce((a,b)=>a+b,0)}:null;
  return {frame:t.frame,confirmed:true,outcome:t.outcome,round,hp:t.hp??null,layers:null,visibleBattle};
}

// Only an upgrade as the first real decision has enough linked evidence here.
// An arbitrary buy/sale must not be relabeled as the simulator's "auto" action.
function firstMacro(g,steps,frames){
  const [preview,up]=steps;
  const s=g.first;
  if(g.round<2||!knownState(s)||s.shop>=4||!valid(s.gold,0,999)||!valid(s.upgrade,0,s.gold)||
     preview?.type!=='previewUpgrade'||!preview.observed||up?.type!=='upgrade'||!up.observed||
     up.before!==preview.after) return null;
  const a=frames.get(preview.before),b=frames.get(preview.after),c=frames.get(up.after);
  // The preview can show the *next* level, so compare the pre-preview level to the paid result.
  if([a,b,c].some(f=>f.scene!=='shop'||f.round!==s.round||f.hp!==s.hp)||
     a.shop!==s.shop||a.upgrade!==s.upgrade||a.gold!==s.gold||b.gold!==s.gold||
     c.shop!==s.shop+1||c.gold!==s.gold-s.upgrade) return null;
  return 'upgrade';
}

export function transitions(dataset){
  return dataset.rounds.filter(r=>r.status==='complete'||r.status==='terminal').map(r=>({
    id:r.episode+'/'+r.first.frame,episode:r.episode,round:r.round,state:r.first,
    actions:r.actions,macro:r.macro,reward:r.reward,next:r.next,...(r.terminal?{terminal:r.terminal}:{})
  }));
}

// One nonterminal TD update per verified transition, in capture order. Uses a separate
// shadow table. The proxy lacks layer shaping, so it cannot replace simulation scores.
export function updateShadow(report,rows,episode,previous=null){
  fieldAdvice(report,{round:1,hp:24,shop:1});
  if(report.gamma!==gamma) throw Error('折扣因子不一致');
  const fingerprint=sha(JSON.stringify(report.q));
  if(previous&&(previous.format!=='field-q-live-proxy-v1'||previous.episode!==episode||
     previous.sourceRun!==report.run||previous.fingerprint!==fingerprint)) throw Error('影子策略和原始记录不匹配');
  const shadow=previous?structuredClone(previous):{
    format:'field-q-live-proxy-v1',episode,sourceRun:report.run,fingerprint,gamma,
    reward:'observed advance +1, HP loss -0.15/point, layers and terminal unknown',
    q:structuredClone(report.q),updates:[]
  };
  const applied=new Set(shadow.updates.map(u=>u.id));
  for(const {id,episode:e,round,state,macro,reward,next} of rows){
    if(e!==episode||applied.has(id)||macro!=='upgrade'||!knownState(state)||!knownState(next)||
      round<2||round>=14||state.round!==round||next.round!==round+1||!Number.isFinite(reward?.partial)) continue;
    const key=stateKey(state),nextKey=stateKey(next);
    const cell=shadow.q[key]?.[macro],nextTable=shadow.q[nextKey];
    if(!cell?.visits||!nextTable?.auto?.visits) continue;
    const actions=['auto'];
    if(next.shop<4&&valid(next.gold,0,999)&&valid(next.upgrade,0,next.gold)&&nextTable.upgrade?.visits) actions.push('upgrade');
    const nextAction=greedy(shadow.q,nextKey,actions);
    const future=nextTable[nextAction].value;
    const old=cell.value,rate=1/Math.sqrt(++cell.visits);
    const delta=rate*(reward.partial+gamma*future-old);
    cell.value+=delta;
    shadow.updates.push({id,key,macro,reward:reward.partial,nextKey,actions,nextAction,
      future,old,delta,rate,value:cell.value,visits:cell.visits});
    applied.add(id);
  }
  return shadow;
}


// Extract concrete, corroborated decisions from the saved frames. A policy proposal
// alone is not evidence of execution. Do not infer Q macros from a later buy/roll.
function verifiedDecisions(group){
  const frames=new Map(group.frames.map(f=>[f.frame,f]));
  const decisions=[];
  const matching=({frame,action,arg},s,kind,name)=>frame===s.frame&&
    (action===kind||kind==='buy'&&action==='equip')&&(!name||name===arg);
  function add(s,after,kind,name){
    if(!knownState(s)||s.scene!=='shop'||s.round!==group.round||!valid(s.gold,0,999)) return;
    const key=['r'+s.round,'hp'+s.hp,'s'+s.shop,'g'+s.gold,'slots'+(s.slots??'?'),kind==='reward'?'offer':'shop'].join('/');
    decisions.push({key,before:s.frame,after,action:name?kind+':'+name:kind,
      linkedPolicy:group.decisions.some(d=>matching(d,s,kind,name))});
  }
  const starts=group.actions.filter(a=>a.type==='start'&&a.observed&&Number(a.detail)===group.round);
  for(const [i,a] of group.actions.entries()){
    const before=frames.get(a.before),after=frames.get(a.after);
    if(!a.observed||before?.scene!=='shop'||!after) continue;
    if(a.type==='start'){
      if(starts.length===1&&starts[0]===a&&after.scene!=='shop'&&
          (after.scene!=='popup'||group.actions.some(x=>x.type==='confirm'&&x.before===a.after&&x.observed)))
        add(before,a.after,'go');
      break;
    }
    if(after.scene!=='shop'||after.round!==group.round||!valid(after.gold,0,999)) continue;
    if(i===1&&group.macro==='upgrade'){
      add(frames.get(group.actions[0].before),a.after,'upgrade');
    }else if(a.type==='refresh'&&after.gold===before.gold-1&&before.shop===after.shop&&
        after.cards.length&&JSON.stringify(before.cards)!==JSON.stringify(after.cards)){
      add(before,a.after,'roll');
    }else if(['buy','reward'].includes(a.type)&&a.detail){
      const view=group.actions[i-1],s=frames.get(view?.before);
      if(view?.type!=='view'||view.detail!==a.detail||view.after!==a.before||
        s?.gold!==before.gold||s.shop!==after.shop) continue;
      const cards=s.cards.filter(card=>card.name===a.detail);
      if(!cards.length||!cards.every(c=>c.cost===cards[0].cost)) continue;
      const cost=cards[0].cost;
      if(a.type==='buy'&&valid(cost,1,s.gold)&&after.gold===s.gold-cost) add(s,a.after,'buy',a.detail);
      if(a.type==='reward'&&cost===0&&s.cards.every(c=>c.cost===0)&&after.gold===s.gold&&
          after.cards.some(c=>c.cost>0)) add(s,a.after,'reward',a.detail);
    }
  }
  return decisions;
}

// Every-visit Monte Carlo evaluation of the recorded behaviour. Discount once per
// settled round. No simulated values or invented terminal labels enter this table.
export function trainLive(dataset,episode){
  const groups=dataset.rounds.filter(g=>g.episode===episode);
  const terminal=groups.at(-1)?.terminal;
  if(!terminal||groups.filter(g=>g.terminal).length!==1) throw Error('没有唯一且已确认的实机终局');
  const q={},updates=[],roundReturns=[];
  let target=0,expected=terminal.round;
  for(const g of groups.slice().reverse()){
    if(g.round!==expected--||!g.reward) break; // do not propagate across missing evidence
    target=g.reward.partial+gamma*target;
    const verified=verifiedDecisions(g);
    roundReturns.unshift({round:g.round,reward:g.reward,return:target,decisions:verified.length});
    for(const step of verified){
      const cell=(q[step.key]??={})[step.action]??={visits:0,value:0};
      const delta=(target-cell.value)/++cell.visits;
      cell.value+=delta;
      updates.push({...step,round:g.round,target,delta,value:cell.value,visits:cell.visits});
    }
  }
  if(!updates.some(u=>u.round===terminal.round)) throw Error('终局缺少可验证动作');
  // Descriptive action preference only, never consumed by the main policy.
  const policy=Object.fromEntries(Object.entries(q).map(([key,actions])=>{
    const best=Math.max(...Object.values(actions).map(c=>c.value));
    return [key,Object.keys(actions).filter(a=>actions[a].value===best)];
  }));
  return {format:'live-mc-v1',episode,gamma,terminal,episodes:1,algorithm:'every-visit Monte Carlo, discount per round',
    reward:'confirmed progress +1, observed HP loss -0.15/point, confirmed main +50 or loss -10, missing terms omitted',
    roundReturns,updates,q,policy};
}

function replace(path,text){
  if(existsSync(path)&&readFileSync(path,'utf8')===text) return;
  const temp=path+'.'+process.pid+'.tmp';
  writeFileSync(temp,text,{flag:'wx'});
  renameSync(temp,path);
}
export function replay(root,{update=false,episode,report,'train-live':train=false}={}){
  const source=join(root,'live-steps/log.jsonl'),dir=join(root,'experiments/rl-replay');
  const snapshot=join(dir,'rounds.json'),dataset=join(dir,'transitions.jsonl');
  const bytes=readFileSync(source);
  if(existsSync(snapshot)){
    const old=JSON.parse(readFileSync(snapshot,'utf8'));
    if(old.bytes>bytes.length||old.digest!==sha(bytes.subarray(0,old.bytes))) throw Error('历史日志被改写或截断，保留已有数据');
  }
  const parsed=extract(bytes);
  const rows=transitions(parsed);
  const text=rows.map(r=>JSON.stringify(r)+'\n').join('');
  if(existsSync(dataset)&&!text.startsWith(readFileSync(dataset,'utf8'))) throw Error('已提取轨迹不一致，保留已有数据');
  const summary={episodes:[...new Set(parsed.rounds.map(r=>r.episode))],rounds:parsed.rounds.length,
    detached:parsed.detached.length,complete:rows.length,partialTailBytes:bytes.length-parsed.bytes,
    settlements:rows.filter(r=>r.terminal).map(r=>({episode:r.episode,...r.terminal})),
    eligible:rows.filter(r=>r.macro&&r.round<14&&knownState(r.next)).length};
  let live;
  if(train){
    if(update||report||!summary.episodes.includes(episode)||!/^\d{13}$/.test(episode))
      throw Error('实机独立训练仅接受 --train-live --episode 首个商店帧编号');
    live=trainLive(parsed,episode);
    summary.live={updates:live.updates.length,states:Object.keys(live.q).length,
      linkedPolicy:live.updates.filter(u=>u.linkedPolicy).length,
      firstRound:live.roundReturns[0].round,lastRound:live.terminal.round,
      terminalReward:live.roundReturns.at(-1).reward};
  }
  let shadow,output;
  if(update){
    if(!/^\d{13}$/.test(report)||!summary.episodes.includes(episode)||!/^\d{13}$/.test(episode))
      throw Error('请指定 --report 训练编号和已确认属于 N15-001 的 --episode 首个商店帧编号');
    const base=JSON.parse(readFileSync(join(root,'experiments/field-rl',report+'.json'),'utf8'));
    if(base.run!==report) throw Error('训练编号与文件不匹配');
    output=join(dir,'shadow-'+report+'-'+episode+'.json');
    const prev=existsSync(output)?JSON.parse(readFileSync(output,'utf8')):null;
    shadow=updateShadow(base,rows,episode,prev);
    summary.totalUpdates=shadow.updates.length;
    summary.newUpdates=summary.totalUpdates-(prev?.updates.length??0);
  }
  mkdirSync(dir,{recursive:true});
  replace(snapshot,JSON.stringify(parsed));
  replace(dataset,text);
  if(shadow) replace(output,JSON.stringify(shadow));
  if(live) replace(join(dir,'live-'+episode+'.json'),JSON.stringify(live));
  return summary;
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const {values}=parseArgs({options:{update:{type:'boolean'},'train-live':{type:'boolean'},episode:{type:'string'},report:{type:'string'}}});
  if(!values.update&&!values['train-live']&&(values.episode||values.report)) throw Error('请使用 --update 或 --train-live');
  console.log(JSON.stringify(replay(fileURLToPath(new URL('../.runtime/',import.meta.url)),values),null,2));
}
