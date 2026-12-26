// One visible economic decision. The controller decides whether to accept
// this proposal and whether other policies have already acted this game.
export const pallasFeatures=[
  'round','life','shop','funds','upgradeCost','reserve','empty','layers','members','active',
  'lastGain','lead','pallas','goldenPallas','fieldPallas','fieldGoldenPallas',
  'rosmontis','goldenRosmontis','fieldRosmontis','warfarin','archetto','silence',
  'upgrade','merge','secondCopy','buyRosmontis','fromLevel','gap'
];
const support=new Set(['迷迭香','帕拉斯','罗比菈塔','安哲拉']);

export function pallas(r,m,ps,cands,logits,best){
  if(r<9||r>13||ps.lp<12||ps.offers?.length)return null;
  const from=cands[best].act.kind;
  if(!['refresh','end','level'].includes(from))return null;
  const bond=ps.bonds.deputShip;
  if(!bond||bond.layers>500||!m.bondPlayable('deputShip'))return null;
  const {level,slots}=ps.shop;
  const free=ps.hand.filter(p=>!p).length;
  if(!free||level<4)return null;
  const name=p=>ps.gd.chess(p.id).name;
  const field=[...ps.board.values()].filter(p=>p.kind==='chess');
  // Temporary duplicates count towards merges, but not field synergy.
  const owned=ps.allChess();
  const count=(n,a=owned,gold=false)=>a.filter(p=>name(p)===n&&(!gold||ps.gd.isGolden(p.id))).length;
  const pa=count('帕拉斯'),gold=count('帕拉斯',owned,true),ros=count('迷迭香');
  if(gold>=2||!pa&&!ros)return null;
  const cost=Math.max(0,ps.shop.upgradePrice??0);
  const roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
  const reserve=ps.funds-cost-roll;
  let levelIndex=-1,otherMerge=false,visibleSupport=false;
  const buys=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind==='level')levelIndex=i;
    if(act.kind!=='buy')continue;
    const p=slots[act.idx];
    if(p?.kind!=='chess'||p.sold||ps.priceOf(p)>ps.funds)continue;
    const n=name(p),merge=ps.completesChessMerge(p.id);
    if(support.has(n))visibleSupport=true;
    if(n!=='帕拉斯'&&n!=='迷迭香'){
      if(merge)otherMerge=true;
      continue;
    }
    const isPa=n==='帕拉斯';
    if(!isPa&&(!pa||ros&&!merge))continue;
    if(!merge&&(free<2||from==='level'&&isPa&&pa>0))continue;
    // Avoid breaking a productive five-tier board for speculative copies.
    if(level===5&&gold&&r<12&&!merge)continue;
    buys.push({i,card:n,merge,priority:2*Number(merge)+Number(isPa)});
  }
  const buy=buys.sort((a,b)=>b.priority-a.priority||logits[b.i]-logits[a.i])[0];
  if(otherMerge&&!buy?.merge)return null;
  if(!buy&&(from==='level'||levelIndex<0||visibleSupport||reserve<3||!pa||
    !ros&&!bond.active||level===5&&r<11))return null;
  const i=buy?.i??levelIndex;
  const last=m.arkLastRound;
  const gain=(last?.bonds?.助力??0)-(last?.before?.bonds?.助力??0);
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([k,b])=>k!=='deputShip'&&b.active&&!ps.gd.bond(k).noStack)
    .map(([,b])=>b.layers));
  const x=[r,ps.lp,level,ps.funds,cost,reserve,free,bond.layers,bond.count,+bond.active,
    gain,bond.layers-other,pa,gold,count('帕拉斯',field),count('帕拉斯',field,true),
    ros,count('迷迭香',owned,true),count('迷迭香',field),count('华法琳',field),
    count('空弦',field),count('淬羽赫默',field),+!buy,+!!buy?.merge,
    +(buy?.card==='帕拉斯'&&pa-gold===1),+(buy?.card==='迷迭香'),+(from==='level'),
    Math.max(-10,Math.min(10,logits[best]-logits[i]))];
  if(x.length!==pallasFeatures.length||!x.every(Number.isFinite))throw Error('帕拉斯训练特征无效');
  return {target:'助力',i,x,detail:{from,to:cands[i].act.kind,level,
    cost:buy?ps.priceOf(slots[cands[i].act.idx]):cost,card:buy?.card??null,merge:!!buy?.merge,
    pallas:pa,goldenPallas:gold,rosmontis:ros}};
}
