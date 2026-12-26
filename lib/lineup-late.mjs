// Stateless proposals for the local simulator. Never roll a shop, move a
// real piece, or annotate the baseline when evaluating a counterfactual.
import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {formation} from './preset-formation.mjs';
import {inspectCourt} from './court-layout.mjs';

// Recurring sources or combat cap support, checked against the N20 garrisons.
// An affiliation alone does not make every member a source of layers.
const sources={
  skillfulShip:['佩佩','凛御银灰','帕拉斯'],
  siracusaShip:['伺夜','复奏','荒芜拉普兰德'],
  sargonShip:['鸿雪','佩佩','异客','森蚺'],
  lethaniaShip:['折光','纯烬艾雅法拉','薇薇安娜','复奏'],
  visiShip:['空弦'],kjeragShip:['初雪','圣聆初雪','凛御银灰'],
  ursusShip:['冻河'],preciShip:['伺夜','空弦','鸿雪','霍尔海雅','折光','迷迭香'],
  deputShip:['帕拉斯','迷迭香'],victoriaShip:['涤火杰西卡','烛煌'],
  iberiaShip:['棘刺','流明','引星棘刺'],yanShip:['烛煌','夕','风絮']
};
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>ps.gd.chess(p.id).name;
const fielded=ps=>[...ps.board.values()].filter(chess);
const cores=(ps,s,units)=>s.core.filter(n=>units.some(q=>name(ps,q)===n)).length;
function snapshot(ps,board,hand){
  const projected={gd:ps.gd,m:ps.m,board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus};
  projected.bonds=computeBonds(ps.gd,projected);
  return projected;
}
const formed=(s,ps)=>formation(s,ps,s.id==='court'?inspectCourt(ps):null);
const maintains=(ps,next)=>Object.entries(ps.bonds).every(([id,b])=>!b.active||
  next.bonds[id]?.tier>=b.tier);
const ranked=(options,logits)=>options.sort((a,b)=>b.priority-a.priority||logits[b.i]-logits[a.i])[0];

function hold(s,ps,cands,logits,act,ctx){
  if(!['sell','bench'].includes(act.kind))return null;
  const board=new Map(ps.board),hand=ps.hand.slice();
  const loc=ps.find(act.uid),p=loc?.piece;
  if(!chess(p))return null;
  if(loc.area==='board'){
    if(!board.delete(loc.key))return null;
    if(act.kind==='bench'){
      const at=hand.indexOf(null);
      if(at<0)return null;
      hand[at]=p;
    }
  }else if(loc.area==='hand'&&s.id==='vision'&&act.kind==='sell'&&hand.includes(p)){
    hand[hand.indexOf(p)]=null;
  }else return null;
  const now=ps.bonds[s.main],next=snapshot(ps,board,hand);
  const card=name(ps,p),units=fielded(ps),count=cores(ps,s,units);
  const tierLost=now.active&&next.bonds[s.main].tier<now.tier;
  const broken=formed(s,ps)&&!formed(s,next);
  const single=loc.area==='board'&&!units.some(q=>q!==p&&name(ps,q)===card);
  const pair=s.id==='assist'&&card==='帕拉斯'&&ps.gd.isGolden(p.id)&&
    units.filter(q=>name(ps,q)===card&&ps.gd.isGolden(q.id)).length===2;
  const court=s.id==='court'&&single&&count>=3&&s.core.includes(card);
  const source=single&&sources[s.main]?.includes(card)&&now.active&&
    (count>=2||ctx.formed||now.layers>=200);
  const close=single&&s.core.includes(card)&&count>=2&&
    (ctx.formed||ctx.peakCore>=3||s.id==='sargon'&&['鸿雪','佩佩'].includes(card));
  if(!broken&&!court&&!pair&&!source&&!close&&!(tierLost&&(count>0||now.layers>=100)))return null;
  const alternatives=[];
  for(const [i,{act:a}] of cands.entries()){
    // A low-cost alternative gives the model another decision before it
    // commits a removal. Never force an early end on a thin board.
    if(a.kind==='end'){
      if(ps.deployCount<Math.min(3,ps.deployCap)||ps.funds>=4&&!broken&&!tierLost&&!pair&&!court)continue;
    }else if(a.kind==='refresh'){
      if(ps.shop.frozen||!(ps.shop.freeRefreshes>0))continue;
    }else continue; // The released desktop bridge suppresses link and skipOffer.
    alternatives.push({i,priority:0});
  }
  const alternative=ranked(alternatives,logits);
  if(!alternative)return null;
  const why=broken?'保阵':pair?'双精锐':court?'四合院':tierLost?'保档':'留核心';
  return {i:alternative.i,reason:why+'·'+card};
}

// FIELD uses the first legal free tile in the economic adapter. Probe on
// a derived receiver because _legal may cache the deployment map.
function fieldPreview(ps,p){
  if(ps.deployCount>=ps.deployCap)return null;
  const view=Object.create(ps);
  for(let r=9;r<=12;r++)for(let c=2;c<=10;c++){
    const key=r+','+c;
    if(!ps.board.has(key)&&view._legal(p,r,c))
      return snapshot(ps,new Map(ps.board).set(key,p),ps.hand.map(q=>q===p?null:q));
  }
  return null;
}

function redirect(s,ps,cands,logits,act){
  const item=(ps.itemCards?.()??ps.hand).find(q=>q?.kind==='item'&&q.uid===act.item);
  if(!item||!['随身身份牌','卫戍推荐信'].includes(ps.gd.item(item.id)?.name))return null;
  const units=fielded(ps),old=ps.find(act.target)?.piece;
  if(!chess(old))return null;
  const addresses=p=>pieceBonds(ps.gd,p,ps.m?.rules).filter(id=>ps.bonds[id]?.active&&!ps.gd.bond(id).noStack);
  const prior=addresses(old);
  if(prior.includes(s.main))return null;
  const options=[];
  for(const [i,{act:a}] of cands.entries()){
    if(a.kind!=='equip'||a.item!==act.item)continue;
    const p=units.find(q=>q.uid===a.target);
    if(!p)continue;
    const ids=addresses(p);
    if(!ids.includes(s.main)||ids.length<prior.length||
        prior.some(k=>ps.bonds[k].layers>=140&&!ids.includes(k)))continue;
    options.push({i,priority:ids.length,card:name(ps,p)});
  }
  const pick=ranked(options,logits);
  return pick?{i:pick.i,reason:'供层装备·'+pick.card}:null;
}

function stack(s,m,ps,cands,logits,act,ctx){
  const b=ps.bonds[s.main],court=s.id==='court',assist=s.id==='assist';
  if(b.active&&b.layers>=(court?999:501)&&!assist)return null;
  if(act.kind==='equip'&&b.active&&b.layers<=500+(court?498:0))return redirect(s,ps,cands,logits,act);
  if(!['refresh','end'].includes(act.kind))return null;
  const units=fielded(ps),held=[...units,...ps.hand,...(ps.temp??[])].filter(chess);
  const count=cores(ps,s,units),room=ps.hand.filter(p=>!p).length;
  const gold=held.filter(q=>name(ps,q)==='帕拉斯'&&ps.gd.isGolden(q.id));
  const options=[];
  for(const [i,{act:a}] of cands.entries()){
    const buy=a.kind==='buy';
    if(!buy&&a.kind!=='field')continue;
    const p=buy?ps.shop.slots[a.idx]:ps.hand.find(q=>q?.uid===a.uid);
    if(!chess(p)||p.sold||ctx.sold?.has(ps.gd.baseIdOf(p.id)))continue;
    const card=name(ps,p),member=s.core.includes(card);
    const carrier=pieceBonds(ps.gd,p,m.rules).includes(s.main);
    const source=carrier&&sources[s.main]?.includes(card);
    const double=assist&&card==='帕拉斯'&&gold.length>0;
    const missing=court&&member&&count>=2&&!units.some(q=>name(ps,q)===card);
    if(!carrier&&!missing)continue;
    if(b.active&&b.layers>500&&!court&&!double)continue;
    const add=(priority,reason)=>options.push({i,priority,reason:reason+'·'+card});
    if(!buy){
      const next=fieldPreview(ps,p);
      if(!next||!maintains(ps,next))continue;
      const projected=next.bonds[s.main];
      if(double&&ps.gd.isGolden(p.id)&&gold.filter(q=>units.includes(q)).length===1)add(10,'双精锐上场');
      else if(projected.tier>b.tier&&(count||ctx.formed||member||b.layers>=100))add(9,'盟约升档');
      else if(missing)add(8,'四合院上场');
      else if(b.active&&source&&!units.some(q=>name(ps,q)===card))add(7,'上场续层');
      continue;
    }
    if(room<1||m.chessExcluded?.(ps.gd.chess(p.id))||ps.funds<ps.priceOf(p))continue;
    const copies=held.filter(q=>ps.gd.baseIdOf(q.id)===ps.gd.baseIdOf(p.id)&&!ps.gd.isGolden(q.id));
    if(ps.completesChessMerge(p.id)){
      // Merging strips equipment. Do not collapse several fielded copies
      // or return an item that maintains another core bond.
      if(!source||copies.some(q=>q.items?.length)||copies.filter(q=>units.includes(q)).length>1)continue;
      if(double&&gold.length===1)add(11,'第二名精锐');
      else if(b.active&&copies.some(q=>units.includes(q)))add(8,'供层晋升');
      continue;
    }
    if(room<2||m.round>=14||ps.funds-ps.priceOf(p)<2||ps.lp<11)continue;
    if(double&&gold.length===1&&copies.length===1&&b.active)add(6,'双精锐对子');
    if(held.some(q=>name(ps,q)===card))continue;
    if(missing)add(5,'四合院缺件');
    else if(s.id==='vision'&&member&&!b.active&&b.count>=1){
      const hand=ps.hand.slice();
      hand[hand.indexOf(null)]=p;
      const next=snapshot(ps,new Map(ps.board),hand);
      if(next.bonds[s.main].active&&maintains(ps,next))add(8,'手牌激活');
    }else if(source&&(b.active||count>0)){
      // Buying does not itself field the piece. Require a real free tile
      // and a feasible follow-up that preserves all previous tiers.
      const next=fieldPreview(ps,p);
      if(next&&maintains(ps,next)&&next.bonds[s.main].active)add(4,'补供层干员');
    }
  }
  const pick=ranked(options,logits);
  return pick?{i:pick.i,reason:pick.reason}:null;
}

export function lateProposal(stage,style,m,ps,cands,logits,best,ctx={}){
  if(!['hold','stack'].includes(stage))throw Error('无效的后期训练阶段 '+stage);
  if(style.status!=='rules'||m.round<5||m.round>15||ps.lp<8||ps.offers?.length||
     !ps.bonds[style.main]||!m.bondPlayable(style.main))return null;
  const act=cands[best].act;
  return stage==='hold'?hold(style,ps,cands,logits,act,ctx):stack(style,m,ps,cands,logits,act,ctx);
}
