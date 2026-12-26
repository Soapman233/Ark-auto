// Called only for the active court policy. Evaluation stops as soon as Pepe
// becomes elite. All redirects use legal candidates already scored by the net.
import {chess,own,name,pepe,quartet} from './silver-line.mjs';

export const eliteFeatures=['round','life','shop','funds','slots','copies','onBoard',
  'skill','other','parts','stun','projection','mimic','previousCourt'];
const items=ps=>(ps.itemCards?.()??ps.hand).filter(p=>p?.kind==='item');
const itemName=(ps,p)=>p?.kind==='item'?ps.gd.item(p.id)?.name:null;
function state(r,ps){
  if(r<8||r>12||ps.lp<9)return null;
  const pieces=own(ps),copies=pieces.filter(p=>name(ps,p)===pepe);
  if(!copies.length||copies.some(p=>ps.gd.isGolden(p.id)))return null;
  return {pieces,copies};
}
export function eliteState(r,ps,actions){
  const s=state(r,ps);
  if(!s)return null;
  const held=new Set(s.pieces.map(p=>name(ps,p))),gear=items(ps).map(p=>itemName(ps,p));
  const skill=ps.bonds.skillfulShip;
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([k,b])=>k!=='skillfulShip'&&b.active).map(([,b])=>b.layers));
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.hand.filter(p=>!p).length,s.copies.length,
    +s.copies.some(p=>!ps.hand.includes(p)),skill?.active?skill.layers:0,other,
    quartet.filter(n=>held.has(n)).length,+['迷迭香','卡达'].some(n=>held.has(n)),
    +gear.includes('博士投影'),+gear.includes('拟态物质'),+!!actions?.[r-1]?.court?.full];
  if(x.length!==eliteFeatures.length||!x.every(Number.isFinite))throw Error('佩佩精锐化特征无效');
  return {round:r,x,target:'灵巧'};
}

export function elitePick(plan,r,ps,cands,logits,original,picked,rec){
  if(!plan)return picked;
  if(!['merge','invest'].includes(plan))throw Error('未知精锐化策略');
  const s=state(r,ps);
  if(!s||cands[picked].act.kind==='level'||rec.elite?.length>=4)return picked;
  const {copies,pieces}=s,pair=copies.length>=2;
  if(copies.some(p=>p.items?.some(it=>ps.gd.item(it.id)?.name==='博士投影')))return picked;
  const invest=plan==='invest'&&ps.lp>=12;
  const slots=ps.hand.filter(p=>!p).length;
  const reserve=ps.shop.level<5?Math.max(0,ps.shop.upgradePrice??0):0;
  const held=new Set(pieces.map(p=>name(ps,p)));
  const gear=new Map(items(ps).map(p=>[p.uid,itemName(ps,p)]));
  const slot=a=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:null;
  const old=slot(cands[picked].act);
  const missing=chess(old)&&quartet.includes(name(ps,old))&&!held.has(name(ps,old));
  const choose=(i,label)=>{
    if(i!==picked)(rec.elite??=[]).push([label,cands[picked].act.kind,cands[i].act.kind]);
    return i;
  };
  const ranked=cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]);
  let best=picked,score=0,tag;
  for(const i of ranked){
    const a=cands[i].act,p=slot(a);
    let weight=0,label;
    if(a.kind==='equip'&&copies.some(q=>q.uid===a.target)){
      label=gear.get(a.item);
      if(pair&&label==='拟态物质')weight=8;
      else if(label==='博士投影')weight=7;
      else if(invest&&label==='寻呼模块'&&ps.shop.level===5&&slots>0)weight=2;
    }else if(p&&!p.sold){
      const free=a.kind==='offer';
      if(!free&&ps.funds-ps.priceOf(p)<reserve)continue;
      if(chess(p)&&name(ps,p)===pepe){
        label=pepe;
        if(ps.completesChessMerge(p.id)||ps.gd.isGolden(p.id))weight=9;
        else if(invest&&!missing&&(free||slots>=2))weight=4;
      }else if(invest&&!missing&&p.kind==='item'){
        label=itemName(ps,p);
        if(label==='博士投影'||pair&&label==='拟态物质')weight=5;
      }
    }
    if(weight>score){score=weight;best=i;tag=label;}
  }
  if(score)return choose(best,tag);
  const chosen=cands[picked].act;
  if(pair&&chosen.kind==='sell'&&copies.some(p=>p.uid===chosen.uid)){
    const i=ranked.find(j=>!['sell','bench','field'].includes(cands[j].act.kind));
    if(i!=null)return choose(i,'保双张');
  }
  if(invest&&pair&&ps.shop.level===5&&slots>0&&!ps.shop.frozen&&
    chosen.kind==='end'&&cands[original].act.kind==='end'&&!rec.elite?.some(([k])=>k==='刷新')){
    const cost=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
    const i=cands.findIndex(c=>c.act.kind==='refresh');
    if(i>=0&&ps.funds>=cost+ps.gd.chess(copies[0].id).price)return choose(i,'刷新');
  }
  return picked;
}
