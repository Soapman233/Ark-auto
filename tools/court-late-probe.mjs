// Four historical training openings, never used as independent evaluation.
import {isMainThread} from 'node:worker_threads';
import {mkdirSync,existsSync,readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {runBatch,playBatch,goal} from '../lib/alpha-batch.mjs';
import {tempoDecision,acceptTempo} from '../lib/bond-tempo.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';
import {startCourtTrace} from '../lib/court-trace.mjs';

const root=fileURLToPath(new URL('../runs/bond-training/',import.meta.url));
const dir=join(root,'court-late');
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const seeds=[61335,61396,61351,61106];
const plans=[
  {id:'late10',start:10,level:true,roll:false},
  {id:'late11',start:11,level:true,roll:true},
  {id:'seek',start:10,level:true,roll:true,copy:true},
  {id:'face15',start:10,level:true,roll:true,copy:true,face:true},
];
const core=['佩佩','Mon3tr','阿米娅'];
const chess=p=>p?.kind==='chess';
const title=(ps,p)=>ps.gd.chess(p.id).name;
const pieces=ps=>[...ps.board.values()].filter(chess);
const own=ps=>[...pieces(ps),...ps.hand.filter(chess)];
const names=(ps,all=own(ps))=>all.map(p=>title(ps,p));
const ready=a=>core.every(n=>a.includes(n));
const label=(ps,p)=>(ps.gd.isGolden(p.id)?'★':'')+title(ps,p);
const file=(seed,plan)=>join(dir,seed+'-'+plan.id+'.json');
const carry=['迷迭香','霍尔海雅','塞雷娅'];

function pick(ps,cands,logits,best,plan,log,r){
  const held=names(ps);
  const targets=[...core,...(plan.copy && held.includes('迷迭香')?['塞雷娅']:[])];
  const offered=cands.some(c=>c.act.kind==='offer');
  const found=new Map();
  for(const [i,{act}] of cands.entries()){
    const p=act.kind==='offer'?ps.offers[0].slots[act.idx]:act.kind==='buy'?ps.shop.slots[act.idx]:null;
    if(!chess(p))continue;
    const n=title(ps,p);
    if(targets.includes(n)){
      found.set(n,i);
      if(!log.seen.includes(n))log.seen.push(n);
    }
  }
  for(const n of targets)if(!held.includes(n)&&found.has(n)){
    log.take.push([ps.funds,offered?'offer':'buy',n]);
    return found.get(n);
  }
  if(ps.offers?.length) return best;
  const idx=k=>cands.findIndex(c=>c.act.kind===k);
  if(plan.level&&ps.shop.level===4&&r<=12&&!ready(held)&&idx('level')>=0){
    log.level=true;
    return idx('level');
  }
  const block=({act})=>{
    if(act.kind!=='sell')return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p))return false;
    const n=title(ps,p);
    return [...core,...carry].includes(n)&&held.filter(x=>x===n).length===1;
  };
  if(block(cands[best])){
    best=cands.map((_,i)=>i).filter(i=>!block(cands[i])).sort((a,b)=>logits[b]-logits[a])[0]??best;
    log.protect++;
  }
  if(plan.roll && r<15 && !ready(held) && ps.shop.level>=5 && ps.funds>=5 && idx('refresh')>=0 &&
    (cands[best].act.kind==='end' || cands[best].act.kind==='buy' && chess(ps.shop.slots[cands[best].act.idx]) && !ps.completesChessMerge(ps.shop.slots[cands[best].act.idx].id) &&
      ![...core,...carry].includes(ps.gd.chess(ps.shop.slots[cands[best].act.idx].id)?.name))) {
    log.roll++;
    return idx('refresh');
  }
  return best;
}

function deploy(ps,log,plan){
  const all=names(ps);
  if(!ready(all))return;
  const wanted=[...core,'迷迭香','霍尔海雅'];
  if(plan.copy&&own(ps).some(p=>title(ps,p)==='迷迭香'&&ps.gd.isGolden(p.id)))wanted.push('塞雷娅');
  for(const n of wanted){
    if(names(ps,pieces(ps)).includes(n))continue;
    const incoming=ps.hand.find(p=>chess(p)&&title(ps,p)===n);
    if(!incoming)continue;
    const units=pieces(ps);
    const options=[];
    for(const [k,p] of ps.board){
      if(!chess(p))continue;
      const [row,col]=k.split(',').map(Number);
      const old=title(ps,p);
      const only=units.filter(q=>title(ps,q)===old).length===1;
      if(only && [...core,...carry].includes(old) || !ps._legal(incoming,row,col)) continue;
      if([...ps.board.values()].some(q=>q.ownerUid===p.uid))continue;
      const cost=Number(ps.gd.isGolden(p.id))*12+p.items.length*20+
         Number(only)*12+Number(['华法琳','帕拉斯','淬羽赫默','纯烬艾雅法拉','夜莺'].includes(old))*10+ps.gd.chess(p.id).tier;
      options.push({p,row,col,cost});
    }
    const pick=options.sort((a,b)=>a.cost-b.cost)[0];
    if(!pick)continue;
    const {p,row,col}=pick;
    const result=ps.move(incoming.uid,{area:'board',row,col},p.dir||'RIGHT');
    assert.ok(result.ok && ps.board.get(row+','+col)?.uid===incoming.uid);
    log.swaps.push([label(ps,p),label(ps,incoming)]);
  }
}
function faceRose(ps,t){
  const saria=pieces(ps).find(p=>title(ps,p)==='塞雷娅');
  const rose=pieces(ps).find(p=>title(ps,p)==='迷迭香'&&ps.gd.isGolden(p.id));
  if(!saria||!rose)return;
  const [r,c]=ps.find(rose.uid).key.split(',').map(Number);
  for(const [dir,row,col] of [['RIGHT',r,c-1],['LEFT',r,c+1],['UP',r-1,c],['DOWN',r+1,c]]){
    const out=ps.board.get(row+','+col);
    if((out&&out!==saria)||!ps._legal(saria,row,col))continue;
    assert.ok(ps.move(saria.uid,{area:'board',row,col},dir).ok);
    t.saria={row,col,dir};
    break;
  }
}
async function trial(seed,play,{tempo,plan}){
  const {arrangeCourt,inspectCourt}=await import('../lib/court-layout.mjs');
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const baseline=read(join(root,'guard-01',seed===61106?'train':'extra',seed+'.json')).baseline;
  const logs={},reserve=[];
  const log=r=>logs[r]??={swaps:[],take:[],seen:[],roll:0,protect:0};
  const trace=await startCourtTrace();
  let opening,row,gains;
  try{
    row=await play(plan.id,(m,ps,cands,logits,best)=>{
      const r=m.round;
      trace.setRound(r);
      if(!ps.offers?.length){
        if(!opening&&r<=8){
          opening=tempoDecision(r,ps,cands,logits,best);
          if(opening&&acceptTempo(opening,rankScore(tempo,opening.x),tempo.selection.threshold,true)) return opening.alternative;
        }
        if(r===15)best=reserveChoice(ps,cands,logits,best,goal.floor,reserve);
      }
      if(r<plan.start||r>(plan.face?15:14))return best;
      return pick(ps,cands,logits,best,plan,log(r),r);
    },(when,m,ps)=>{
      const r=m.round,t=log(r);
      trace.setRound(r);
      if(when==='before'){
        t.owned=names(ps);
        if(r>=plan.start&&r<=(plan.face?15:14))deploy(ps,t,plan);
        return;
      }
      if(r>=plan.start&&r<=(plan.face?15:14)&&ready(names(ps,pieces(ps)))){
        const target=names(ps,pieces(ps)).includes('迷迭香')?'迷迭香':'霍尔海雅';
        t.moves=arrangeCourt(ps,true,target).moves;
        if(plan.face)faceRose(ps,t);
      }
      t.court=inspectCourt(ps);
      t.board=[...ps.board].filter(([,p])=>chess(p)).map(([key,p])=>[label(ps,p),key,p.dir]);
      t.hand=ps.hand.filter(chess).map(p=>label(ps,p));
    });
  }finally{gains=trace.stop();}
  assert.deepEqual(row.rounds.slice(0,plan.start-1),baseline.rounds.slice(0,plan.start-1));
  const rounds=row.rounds.filter(r=>logs[r.round].court.full).map(r=>r.round);
  const b=row.rounds.at(-1).bonds;
  const summary={seed,id:plan.id,win:row.win,hidden:row.hiddenCleared,rounds,
    rear:rounds.map(r=>[logs[r].court.behind,gains[r].rear]),
    precision:b.精准??0,arcane:b.奥术??0,total:row.total,hp:row.rounds.at(-1).hp};
  return {seed,plan,summary,baseline:baseline.rounds.at(-1),logs,gains,row};
}
if(isMainThread){
  mkdirSync(dir,{recursive:true});
  const tempo=read(join(root,'guard-01/train/config.json')).parent;
  const limit=Number(process.argv[2]??plans.length);
  assert.ok(Number.isInteger(limit)&&limit>=1&&limit<=4&&plans.length*seeds.length<=16);
  for(const plan of plans.slice(0,limit)){
    const pending=seeds.filter(s=>!existsSync(file(s,plan)));
    if(!pending.length)continue;
    await runBatch(import.meta.url,pending,2,p=>{
      writeFileSync(file(p.seed,plan),JSON.stringify(p,null,2));
      console.log(JSON.stringify(p.summary));
    },{court:true,includeOffers:true,tempo,plan});
  }
  const results=plans.flatMap(p=>seeds.filter(s=>existsSync(file(s,p))).map(s=>read(file(s,p)).summary));
  writeFileSync(join(dir,'summary.json'),JSON.stringify({scope:'历史训练开局诊断',results},null,2));
}else await playBatch(trial);
