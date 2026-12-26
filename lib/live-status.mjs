// Read-only projection. Never return raw OCR, arbitrary policy text, gestures or file paths.
import {closeSync,openSync,readSync,readFileSync,lstatSync} from 'node:fs';
import {join} from 'node:path';

const MAX_LOG=4*1024*1024;
const number=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max?n:null;
const round=n=>number(n,1,15);
const record=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
const list=v=>Array.isArray(v)?v:[];
const allowed=(value,choices)=>choices.includes(value)?value:'unknown';
const scenes=['shop','battle','bounty','tactics','result','inspect','facing','deploy','popup','equipment','offer'];
const qActions=['auto','upgrade','duplicate','transform','rehearse',
  'estelle-jack:down','estelle-jack:corner','estelle-mousse:down','estelle-mousse:corner','jack-mousse:down','jack-mousse:corner'];
const alphaKinds=['abstain','sell','buy','offer','refresh','level','field','bench','end','equip','link','freeze','command'];
const guards=['go','buy','roll','upgrade','transform','reward','equip','opening','pause'];
const canonicalTime=t=>typeof t==='string'&&/^\d{4}-\d\d-\d\dT/.test(t)&&Number.isFinite(Date.parse(t))?
  new Date(t).toISOString():null;

function catalog(root){
  const dir=join(root,'.runtime/engine/data/versions/act3autochess-v3_1_1');
  const names=file=>{
    try{
      return Object.values(JSON.parse(readFileSync(join(dir,file),'utf8'))).map(x=>x.name)
        .filter(n=>typeof n==='string'&&n.length&&n.length<=32);
    }catch{return [];}
  };
  return {cards:new Set([...names('chess.json'),...names('items.json')]),bonds:new Set(names('bonds.json'))};
}

function name(v,db){
  const raw=typeof v==='string'?v:v?.name;
  if(typeof raw!=='string'||!db.cards.has(raw.replace(/^★/,''))) return null;
  return v?.golden===true&&!raw.startsWith('★')?'★'+raw:raw;
}
function roster(state,db){
  const r=round(state?.round);
  if(!r) return null;
  const board=[];
  for(const [tile,u] of Object.entries(record(state.board))){
    if(!/^(?:9|1[0-2])\/(?:[1-9]|1[0-2])$/.test(tile)) continue;
    const unit=name(u,db);
    const skill=unit?number(state.skills?.[unit.replace(/^★/,'')],1,3):null;
    board.push({tile,name:unit,skill,face:allowed(state.faces?.[tile],['U','D','L','R'])});
  }
  board.sort((a,b)=>{
    const [r1,c1]=a.tile.split('/').map(Number),[r2,c2]=b.tile.split('/').map(Number);
    return r2-r1||c1-c2;
  });
  return {round:r,board:board.slice(0,16),hand:list(state.hand).slice(0,15).map(u=>name(u,db)),
    skillRound:number(state.skillRound,1,r)};
}

function decision(row,db){
  const {q,alpha,action,arg,execute}=row.policy;
  const choice=allowed(q?.action,qActions);
  const cell=list(q?.q).find(x=>x?.id===choice);
  const guard=allowed(action,guards);
  return {at:canonicalTime(row.at),
    q:{action:choice,visits:number(cell?.visits,0,10000000),
      value:Number.isFinite(cell?.value)?Number(cell.value.toFixed(3)):null},
    alpha:{kind:allowed(alpha?.kind,alphaKinds),name:name(alpha?.name,db),target:name(alpha?.target,db),
      weight:Number.isFinite(alpha?.weight)&&alpha.weight>=0&&alpha.weight<=1?Number(alpha.weight.toFixed(4)):null},
    guard:{action:guard,execute:execute===true,
      names:(guard==='opening'?list(arg).slice(0,2):['buy','reward','equip'].includes(guard)?[arg]:[])
        .map(a=>name(a,db)).filter(Boolean)}
  };
}

export function projectLive(lines,state,db){
  const rounds=new Map();
  let latest=null,latestShopRound=0,lastFrame=null,observedResult=false,outcome=null,badLines=0;
  for(const line of lines){
    if(!line.trim()) continue;
    let row;
    try{row=JSON.parse(line);}catch{badLines++;continue;}
    if(!row||typeof row!=='object') continue;
    if(row.observation){
      const o=row.observation,r=round(o.round),scene=allowed(o.scene,scenes),at=canonicalTime(row.at);
      if(scene==='shop'&&r){
        if(r<latestShopRound||observedResult){
          rounds.clear();
          observedResult=false;
          outcome=null;
        }
        latestShopRound=r;
      }
      latest={scene,round:r,hp:number(o.hp,0,100),at};
      lastFrame=row.frame;
      if(scene==='result'){
        observedResult=true;
        if(o.confirmed===true&&['loss','main','hidden'].includes(o.outcome)) outcome=o.outcome;
      }
      if(!r) continue;
      const entry=rounds.get(r)??{round:r,shop:null,policy:null,bonds:null};
      entry.latest=latest;
      if(scene==='shop'){
        entry.shop={at,hp:latest.hp,gold:number(o.gold,0,999),level:number(o.shop,1,6),slots:number(o.slots,0,16),
          cards:list(o.cards).slice(0,12).map(c=>({name:name(c,db),cost:number(c?.cost,0,999)}))};
      }
      if(o.visibleBonds&&typeof o.visibleBonds==='object'){
        const visible=Object.entries(record(o.visibleBonds))
          .filter(([k,n])=>db.bonds.has(k)&&number(n,0,9999)!=null).slice(0,20);
        entry.bonds=visible.length?{at,values:Object.fromEntries(visible),sum:visible.reduce((v,[,n])=>v+n,0)}:null;
      }
      rounds.set(r,entry);
    }else if(row.policy&&row.frame&&row.frame===lastFrame&&latest?.scene==='shop'&&latest.round&&
        row.policy.state?.round===latest.round){
      rounds.get(latest.round).policy=decision(row,db);
    }
  }
  const rows=[...rounds.values()].sort((a,b)=>a.round-b.round);
  const lineup=roster(state,db);
  return {ready:!!latest||!!lineup,latest,rounds:rows,
    roster:lineup,observedResult,outcome,badLines};
}

function tail(file,size){
  const offset=Math.max(0,size-MAX_LOG);
  const bytes=Buffer.alloc(size-offset);
  const fd=openSync(file,'r');
  try{
    const n=readSync(fd,bytes,0,bytes.length,offset);
    const lines=bytes.toString('utf8',0,n).split('\n');
    if(offset) lines.shift();
    lines.pop(); // never parse a concurrent writer's half-line
    return lines;
  }finally{closeSync(fd);}
}

export function createLiveStatus(root){
  const dir=join(root,'.runtime/live-steps'),log=join(dir,'log.jsonl'),saved=join(dir,'state.json');
  const stat=path=>lstatSync(path,{throwIfNoEntry:false});
  let cache,stamp,db;
  return ()=>{
    try{
      for(const path of [join(root,'.runtime'),dir]){
        const meta=stat(path);
        if(!meta) return {ready:false};
        if(meta.isSymbolicLink()||!meta.isDirectory()) return {ready:false,partial:true};
      }
      const ls=stat(log),ss=stat(saved);
      if([ls,ss].some(s=>s&&(!s.isFile()||s.isSymbolicLink()||s.nlink!==1))) return {ready:false,partial:true};
      const key=[ls?.size,ls?.mtimeMs,ss?.size,ss?.mtimeMs].join('/');
      if(cache&&stamp===key) return cache;
      if(!ls&&!ss) return {ready:false};
      db??=catalog(root);
      let state=null;
      if(ss?.isFile()&&ss.size<=65536){
        try{state=JSON.parse(readFileSync(saved,'utf8'));}catch{/* Keep the log view available. */}
      }
      const data=projectLive(ls?.isFile()?tail(log,ls.size):[],state,db);
      data.partial=ls?.size>MAX_LOG||data.badLines>0||!!ss&&!state;
      cache=data;
      stamp=key;
      return data;
    }catch{return {ready:false,partial:true};}
  };
}
