// Change at most one economic choice, using only the visible shop and
// candidates that the simulation has already accepted as legal.
const lines={
  助力:['迷迭香','帕拉斯','罗比菈塔','安哲拉'],
  聚合:['纯烬艾雅法拉','遥','风絮','流明','夜莺'],
  萨尔贡:['鸿雪','佩佩','森蚺','泡泡']
};

export function tempoPick(state,plan,r,ps,cands,logits,best,rec){
  const line=lines[state?.target];
  const late=plan==='delay'||plan==='rush';
  if(late)plan=plan==='delay'?'buy':'level';
  if(!line||!['buy','level'].includes(plan)||(late?r<10||r>12:r<7||r>9)||rec.tenTempo||
     ps.offers?.length||ps.shop.level<3||ps.shop.level>5)return best;
  const previous=cands[best].act.kind;
  if(plan==='buy'?previous!=='level':!['refresh','end'].includes(previous))return best;
  const upgrade=cands.findIndex(c=>c.act.kind==='level');
  const cost=Math.max(0,ps.shop.upgradePrice);
  if(upgrade<0||!(ps.funds>=cost))return best;
  const free=ps.hand.filter(p=>!p).length;
  const held=new Set([...ps.board.values(),...ps.hand].filter(p=>p?.kind==='chess')
    .map(p=>ps.gd.chess(p.id).name));
  const targets=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind!=='buy')continue;
    const p=ps.shop.slots[act.idx];
    if(p?.kind!=='chess'||p.sold||ps.priceOf(p)>ps.funds)continue;
    const n=ps.gd.chess(p.id).name,rank=line.indexOf(n);
    const merge=ps.completesChessMerge(p.id);
    if(plan==='level'&&(merge||rank>=0))return best;
    const repeat=held.has(n)&&!(late&&rank===0&&ps.countCopies(ps.gd.baseIdOf(p.id))===1);
    if(rank<0||!merge&&(repeat||free<(late?1:2)||rank>2))continue;
    targets.push({i,n,merge,rank});
  }
  if(plan==='level'){
    // Retain the price of a five- or six-tier operator after a refresh.
    const roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
    if(!free||ps.funds-cost<(late?3:4)+roll)return best;
    rec.tenTempo={from:previous,to:'level',level:ps.shop.level,cost};
    return upgrade;
  }
  const pick=targets.sort((a,b)=>Number(b.merge)-Number(a.merge)||
    a.rank-b.rank||logits[b.i]-logits[a.i])[0];
  if(!pick)return best;
  rec.tenTempo={from:previous,to:'buy',level:ps.shop.level,card:pick.n,merge:pick.merge};
  return pick.i;
}
