// Read-only ArkHarness status. No paths, account data, arbitrary log strings,
// screen contents or commands cross the HTTP boundary.
import {closeSync,fstatSync,lstatSync,openSync,readdirSync,readSync} from 'node:fs';
import {join} from 'node:path';

const ADAPTERS={'alpha-ark':'AlphaArk',strong:'Strong'};
const MODES=new Set(['mode_single_funny',...Array.from({length:20},(_,i)=>'mode_single_'+(i+1)),
  'mode_multi_funny','mode_multi_normal','mode_multi_hard','mode_multi_abyss']);
const MAX_LOG=8*1024*1024;
const LABELS=new Map(Object.entries({
  'match start':'已开局','prep start':'开始整备','enemy preview':'查看敌情',
  'holdings refresh':'核对库存','shop observation warning':'复核商店',
  'deployment':'布阵','starting battle':'已就绪','waiting for battle result':'战斗中',
  'boss timing':'首领战','boss replay input':'首领战','supply draft':'选择补给',
  'card':'选卡','recruitment reward':'领取招募奖励','equipment reward':'领取装备奖励',
  'ready unverified':'就绪待核实','prep cutoff':'整备已截止','move cycle':'结束调阵',
  'stop':'已暂停','reconnect':'重连','match end':'结算待核实'
}));
const COMMANDS=new Map(Object.entries({
  buy:'购买',refresh:'刷新商店',level:'升级商店',levelUp:'升级商店',move:'调整站位',
  sell:'卖出',field:'上场',bench:'下场',equip:'装备道具',destroy:'销毁道具',
  freeze:'调整商店锁定',command:'使用指令',ready:'准备就绪',end:'结束整备',
  reward:'领取奖励',offer:'领取奖励',card:'选卡',choice:'选卡'
}));
const int=(n,lo,hi)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi?n:null;
const round=n=>int(n,1,15);
const hp=n=>int(n,0,100);

// act3autochess-v3_1_1 prepTime values. The solo rehearsal uses the same
// mode_multi_abyss budget as tools/ladder_worker.py, not an observed timer.
function prepBudget(modeId,r){
  if(!r)return null;
  if(r===15){
    if(modeId==='mode_multi_funny')return null;
    return modeId==='mode_multi_normal'?195:215;
  }
  return [65,65,65,95,95,100,105,105,125,125,125,125,150,195][r-1];
}

function label(row){
  if(row.decisionSource==='clock')return '时限保护';
  if(row.decision==='prep'){
    const t=row.strong?.action?.t;
    const kind=row.command?.name??row.alphaArk?.action?.kind??(typeof t==='string'?t.replace(/^g\./,''):null);
    return COMMANDS.get(kind)??'整备中';
  }
  return LABELS.get(row.decision)??'状态待核实';
}

function project(text,model,mtimeMs){
  let modeId=null,r=null,life=null,at=null,decision=null,prepMs=null,passedRounds=null,outcome=null;
  const timings=[];
  // ArkHarness appends a newline for every record. Ignore a write in progress.
  const lines=text.split('\n');
  lines.pop();
  for(const line of lines){
    let row;
    try{row=JSON.parse(line);}catch{continue;}
    if(typeof row?.decision!=='string')continue;
    for(const candidate of [row.action?.mode,row.state?.config?.modeId,row.result?.modeId]){
      if(!MODES.has(candidate))continue;
      if(modeId&&modeId!==candidate)return null;
      modeId=candidate;
    }
    if(Number.isFinite(row.t)&&row.t>0&&row.t<253402300800)at=new Date(row.t*1000).toISOString();
    r=round(row.round)??round(row.state?.match?.round)??r;
    life=hp(row.state?.self?.lp)??life;
    if(row.decision==='boss timing')life=hp(row.result?.endLife)??hp(row.result?.lastLife)??life;
    if(Number.isFinite(row.inferMs)&&row.inferMs>=0&&row.inferMs<=60000)timings.push(row.inferMs);
    if(row.decision==='starting battle')prepMs=int(row.result?.activePrepMs,0,3600000);
    decision=label(row);
    if(row.decision==='match end'&&['completed','interrupted'].includes(row.result?.outcome)){
      outcome=row.result.outcome;
      passedRounds=int(row.result.passedRounds,0,15);
      decision=outcome==='completed'?'已通关':'未通关';
      break;
    }
  }
  if(!modeId||!decision)return null;
  timings.sort((a,b)=>a-b);
  const n=timings.length;
  const inferMs=n?Number(((timings[(n-1)>>1]+timings[n>>1])/2).toFixed(2)):null;
  const level=modeId.startsWith('mode_single_')?int(Number(modeId.slice(12)),1,20):null;
  const game=Object.freeze({model,level,modeId,passedRounds,outcome,round:r,inferMs,prepMs,
    at:at??new Date(mtimeMs).toISOString()});
  return {game,latest:Object.freeze({...game,hp:life,decision,prepBudget:prepBudget(modeId,r)})};
}

function directory(base,...parts){
  let path=base;
  for(const name of parts){
    path=join(path,name);
    if(!lstatSync(path,{throwIfNoEntry:false})?.isDirectory())return null;
  }
  return path;
}

function* sources(root){
  for(const kit of ['ark-kit','ark-full']){
    for(const [adapter,model] of Object.entries(ADAPTERS)){
      try{
        const dir=directory(root,'.runtime',kit,'ArkHarness','logs','live',adapter);
        if(!dir)continue;
        for(const name of readdirSync(dir)){
          if(!/^game\d{1,6}$/.test(name))continue;
          const game=directory(dir,name);
          if(game)yield {file:join(game,'decisions.jsonl'),model};
        }
      }catch{/* One unavailable adapter must not hide the other. */}
    }
  }
}

const stamp=s=>[s.dev,s.ino,s.size,s.mtimeMs,s.ctimeMs].join('/');
function read(file,model,meta){
  const fd=openSync(file,'r');
  try{
    const actual=fstatSync(fd);
    if(!actual.isFile()||actual.nlink!==1||stamp(actual)!==stamp(meta))return null;
    const bytes=Buffer.alloc(meta.size);
    const n=readSync(fd,bytes,0,bytes.length,0);
    return project(bytes.toString('utf8',0,n).replace(/^\uFEFF/,''),model,meta.mtimeMs);
  }finally{closeSync(fd);}
}

export function createLadderStatus(root){
  let cache=new Map(),status=null;
  return ()=>{
    const next=new Map();
    for(const {file,model} of sources(root)){
      try{
        const meta=lstatSync(file,{throwIfNoEntry:false});
        if(!meta?.isFile()||meta.nlink!==1||!meta.size||meta.size>MAX_LOG)continue;
        const key=stamp(meta),prev=cache.get(file);
        next.set(file,prev?.key===key?prev:{key,data:read(file,model,meta)});
      }catch{/* Concurrent file removal or a failed read. Try again on next poll. */}
    }
    if(status&&next.size===cache.size&&[...next].every(([k,v])=>cache.get(k)===v))return status;
    cache=next;
    const rows=[...cache.values()].map(x=>x.data).filter(Boolean)
      .sort((a,b)=>b.game.at.localeCompare(a.game.at)).slice(0,12);
    status=Object.freeze({latest:rows[0]?.latest??null,games:Object.freeze(rows.map(x=>x.game))});
    return status;
  };
}
