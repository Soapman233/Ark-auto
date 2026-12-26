// One visible action per trial. The caller owns the decision budget and
// applies the action, so neither inventory nor the policy state is mutated here.
import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {definitions,formation} from './preset-formation.mjs';

const secondaries={
  xiexu:['kjeragShip'],ursus:['kjeragShip'],precision:['siracusaShip'],
  sargon:['swiftShip'],assist:['skillfulShip'],iberia:['arcaneShip'],
  leithanien:['preciShip','skillfulShip'],
  victoria:['steadShip','skillfulShip','swiftShip','arcaneShip']
};
const lowLevel=new Set(['xiexu','siracusa','kjerag']);
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const slot=(ps,a)=>a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:
  a.kind==='buy'?ps.shop.slots[a.idx]:null;

function openTile(ps,p){
  // Use the same scan as cands.apply(field). _legal can cache the deployment
  // map on its receiver, so use an ephemeral view.
  const view=Object.create(ps);
  for(let r=9;r<=12;r++)for(let c=2;c<=10;c++){
    const key=r+','+c;
    if(!ps.board.has(key)&&view._legal(p,r,c))return key;
  }
  return null;
}

function preview(s,ps,p,field){
  // Only 远见 counts a new member in hand. Otherwise this is a projection
  // after fielding, never a claim that the acquisition itself formed a team.
  const board=new Map(ps.board),hand=ps.hand.slice();
  if(!field&&s.id==='vision')hand[hand.findIndex(q=>!q)]=p;
  else{
    if(ps.deployCount>=ps.deployCap)return null;
    const key=openTile(ps,p);
    if(!key)return null;
    board.set(key,p);
    if(field)hand[hand.indexOf(p)]=null;
  }
  const bonds=computeBonds(ps.gd,{board,hand,m:ps.m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
  if(Object.entries(ps.bonds).some(([id,b])=>b.active&&b.layers>=200&&
    (!bonds[id]?.active||bonds[id].tier<b.tier)))return null;
  return {bonds,complete:formation(s,{gd:ps.gd,board,hand,bonds},null)};
}

export function buildProposal(style,m,ps,cands,logits,best,ctx){
  if(style.status!=='rules'||!Object.hasOwn(definitions,style.id)||ctx.formed||
    ps.lp<10||m.round>13||!m.bondPlayable(style.main))return null;
  const a=cands[best].act,offer=a.kind==='offer',court=style.id==='court';
  const hold=a.kind==='level'&&lowLevel.has(style.id)&&ps.shop.level===2&&m.round<=6&&ps.lp>=12;
  if(!hold&&!['offer','refresh','end','buy'].includes(a.kind))return null;
  if(!offer&&ps.offers?.length)return null;
  const fielded=new Set([...ps.board.values()].filter(chess).map(p=>name(ps,p)));
  const owned=new Set([...fielded,...ps.hand.filter(chess).map(p=>name(ps,p))]);
  const coreCount=style.core.filter(n=>owned.has(n)).length;
  const old=slot(ps,a);
  if(offer||a.kind==='buy'){
    if(!chess(old)||style.core.includes(name(ps,old))||owned.has(name(ps,old))||
      ps.completesChessMerge(old.id))return null;
  }
  const free=ps.hand.filter(p=>!p).length;
  const secondary=secondaries[style.id]??[];
  const options=[];
  let merge=false;
  for(const [i,{act}] of cands.entries()){
    if(i===best||(act.kind==='offer')!==offer)continue;
    const field=act.kind==='field';
    if(field&&!['end','refresh'].includes(a.kind))continue;
    const p=field?ps.hand.find(q=>q?.uid===act.uid):slot(ps,act);
    if(!chess(p)||p.sold||ctx.sold.has(ps.gd.baseIdOf(p.id)))continue;
    if(!field&&ps.completesChessMerge(p.id)){merge=true;continue;}
    const n=name(ps,p),core=style.core.includes(n);
    if(field?fielded.has(n):!free||owned.has(n))continue;
    const ids=pieceBonds(ps.gd,p,m.rules);
    const relay=secondary.some(id=>ids.includes(id)&&!ps.bonds[id]?.active&&m.bondPlayable(id));
    if(!core&&(court||!coreCount||(!relay&&!ids.includes(style.main))))continue;
    if(act.kind==='buy'){
      const price=ps.priceOf(p);
      if(ps.funds-price<(hold?1:2)||a.kind==='buy'&&price>ps.priceOf(old))continue;
      if(hold&&ps.gd.chess(p.id).tier>2)continue;
    }
    const next=preview(style,ps,p,field);
    if(field&&!next)continue;
    const activates=next&&[style.main,...secondary].some(id=>!ps.bonds[id]?.active&&next.bonds[id]?.active);
    const gap=logits[best]-logits[i];
    let priority,reason;
    if(next?.complete){
      priority=6;reason=field?'上场成型':style.id==='vision'?'补齐远见':'补成型缺件';
    }else if(court&&core&&m.round<=12&&ps.lp>=12&&
      (coreCount>=1||n==='佩佩'||n==='凛御银灰')&&
      (offer||field||ps.shop.level>=5&&free>=2)){
      priority=4;reason=offer?'四合院晋升奖励':'补四合院核心';
    }else if(hold&&act.kind==='buy'&&coreCount>0&&(core||relay)&&
      (activates||free>=2)){
      priority=3;reason='二本先购可见缺件';
    }else if(coreCount>0&&activates&&(field||offer||free>=2)){
      priority=2;reason='补齐目标盟约';
    }else if(offer&&core&&(coreCount>0||n===style.core[0])&&m.round<=10){
      priority=1;reason='奖励补核心';
    }else continue;
    if(a.kind==='buy'&&!next?.complete||gap>(next?.complete?10:6))continue;
    options.push({i,priority,reason:reason+'·'+n});
  }
  if(merge)return null;
  if(options.length){
    options.sort((a,b)=>b.priority-a.priority||logits[b.i]-logits[a.i]);
    const {i,reason}=options[0];
    return {i,reason};
  }
  if(court&&ps.shop.level===4&&m.round>=7&&m.round<=10&&ps.lp>=12&&free&&
    (coreCount>0||ps.bonds[style.main]?.active&&ps.bonds[style.main].layers>=40)&&
    ['refresh','end'].includes(a.kind)&&!ps.shop.frozen){
    const cost=Math.max(0,ps.shop.upgradePrice)+(ps.shop.freeRefreshes?0:ps.shop.refreshPrice??1)+4;
    const i=cands.findIndex(c=>c.act.kind==='level');
    if(i>=0&&ps.funds>=cost&&logits[best]-logits[i]<=6)return {i,reason:'四合院升五并预留刷新购卡费'};
  }
  return null;
}
