import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {chess,ops,name,loc,move,quartet} from './silver-line.mjs';
import {stackGoal} from '../web/bond-levels.js';

const id='sargonShip',target='萨尔贡',core=['鸿雪','佩佩','异客'];
const floor=r=>r===11?80:r===12?115:r===13?145:180;
const onCourt=(ps,field)=>quartet.every(n=>field.some(p=>name(ps,p)===n));
const carries=(ps,p,k)=>chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(k);
const competitors=ps=>Object.entries(ps.bonds).filter(([k,b])=>k!==id&&b.active&&!ps.gd.bond(k).noStack)
  .sort((a,b)=>b[1].layers-a[1].layers);

export const sargonFeatures=['round','life','layers','gain','projected','members','otherPeak',
  'otherGain','skill','otherHigh','elitePozemka','elitePepe','elitePassenger','hasPallas',
  'deactivate','sell','buyMerge','eliteCard','cardSharesLead','gap'];

// Probe the actual post-removal activation, including morphed pieces and hand
// counters. A regular copy leaving when its elite remains is normally harmless.
function removal(ps,from,kind){
  const board=new Map(ps.board),hand=ps.hand.slice();
  if(!board.delete(from.key))return null;
  if(kind==='bench'){
    const slot=hand.findIndex(p=>!p);
    if(slot<0)return null;
    hand[slot]=from.piece;
  }
  return computeBonds(ps.gd,{board,hand,m:ps.m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
}

export function sargon(r,m,ps,cands,logits,best){
  if(r<11||r>15||ps.lp<10||ps.offers?.length)return null;
  const b=ps.bonds[id],act=cands[best].act;
  if(!b?.active||b.layers<floor(r)||!m.bondPlayable(id))return null;
  const remove=act.kind==='bench'||act.kind==='sell';
  if(!remove&&!(['refresh','end'].includes(act.kind)&&r<=14&&ps.lp>=12))return null;
  const field=ops(ps);
  if(onCourt(ps,field))return null;
  const skill=ps.bonds.skillfulShip,skillLayers=skill?.active?skill.layers:0;
  const [[lead,other]=[]]=competitors(ps);
  const peak=other?.layers??0;
  const high=b.layers>stackGoal.highAbove;
  const indices=cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]);
  let i,p,deactivate=false;
  if(remove){
    const from=ps.find(act.uid);
    p=from?.piece;
    if(!chess(p)||!field.includes(p))return null;
    const after=removal(ps,from,act.kind);
    if(!after)return null;
    deactivate=!after[id]?.active;
    const n=name(ps,p);
    if(!deactivate&&(!core.slice(0,2).includes(n)||high||field.some(q=>q!==p&&name(ps,q)===n)))return null;
    // A Pepe handoff can be part of finishing skillful. Do not pin her
    // during the transition when that route has the stronger late lead.
    if(n==='佩佩'&&r<15&&skillLayers>=300&&skillLayers<=500&&skillLayers-b.layers>=60)return null;
    if(!deactivate&&peak>=350&&peak<=500&&peak-b.layers>=80)return null;
    i=indices.find(j=>!['bench','sell'].includes(cands[j].act.kind));
  }else{
    // Only take a guaranteed immediate promotion of a recurring source.
    if(high||peak>=350&&peak<=500&&peak-b.layers>=80)return null;
    i=indices.find(j=>{
      const a=cands[j].act;
      if(a.kind!=='buy')return false;
      const q=ps.shop.slots[a.idx];
      if(!chess(q)||q.sold||!core.slice(0,2).includes(name(ps,q))||
          !ps.completesChessMerge(q.id)||ps.priceOf(q)>ps.funds)return false;
      p=q;
      return true;
    });
  }
  if(i===undefined||i===best)return null;
  const last=m.arkLastRound;
  const gainOf=n=>(last?.bonds?.[n]??0)-(last?.before?.bonds?.[n]??0);
  const gain=gainOf(target),gold=q=>ps.gd.isGolden(q.id);
  const x=[r,ps.lp,b.layers,gain,b.layers+gain*(16-r),b.count,peak,
    lead?gainOf(ps.gd.bond(lead).name):0,skillLayers,+(peak>500),
    ...core.map(n=>+field.some(q=>name(ps,q)===n&&gold(q))),+field.some(q=>name(ps,q)==='帕拉斯'),
    +deactivate,+(act.kind==='sell'),+!remove,+gold(p),+(!!lead&&carries(ps,p,lead)),
    Math.max(-10,Math.min(10,logits[best]-logits[i]))];
  if(x.length!==sargonFeatures.length||!x.every(Number.isFinite))throw Error('萨尔贡特征无效');
  return {target,i,x,detail:{card:name(ps,p),from:act.kind,to:cands[i].act.kind,deactivate,layers:b.layers}};
}

// A single rotation at an existing legal cell. Preserve every grant to a
// competing established line, and never redirect Pepe away from SilverAsh.
export function sargonLayout(when,r,m,ps,rec){
  if(when!=='after'||r<11||r>15||ps.lp<10)return;
  const b=ps.bonds[id];
  if(!b?.active||b.layers<floor(r)||b.layers>500||!m.bondPlayable(id))return;
  const field=ops(ps);
  if(onCourt(ps,field))return;
  const keep=competitors(ps).filter(([,v])=>v.layers>=150).map(([k])=>k);
  for(const n of ['帕拉斯','佩佩','空弦','青枳'])for(const p of field){
    if(name(ps,p)!==n||r===15&&['空弦','青枳'].includes(n))continue;
    const key=loc(ps,p),[a,c]=key.split(',').map(Number);
    const at=d=>ps.board.get(frontOf(a,c,d,['佩佩','青枳'].includes(n)?-1:1).join(','));
    const old=at(p.dir||'RIGHT');
    if(carries(ps,old,id)||chess(old)&&name(ps,old)==='凛御银灰'||!ps._legal(p,a,c))continue;
    const needs=keep.filter(k=>carries(ps,old,k));
    const dir=DIRS.find(d=>carries(ps,at(d),id)&&needs.every(k=>carries(ps,at(d),k))&&
      ps._roomForOutOfRange(p,key,d));
    if(dir){move(ps,p,key,dir,rec.moves);return;}
  }
}
