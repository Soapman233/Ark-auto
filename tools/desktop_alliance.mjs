// Pure economic proposal used by the training simulator and the live sidecar.
// Only seat-local, pre-action information is visible here.
export const ids=['court','assist','xiexu','sargon','leithanien','vision','siracusa','kjerag','ursus','precision','victoria','iberia','yan'];
const bridge={xiexu:'kjeragShip',sargon:'swiftShip',precision:'siracusaShip',ursus:'kjeragShip',assist:'skillfulShip',iberia:'arcaneShip'};
export const required=s=>[s.main,bridge[s.id],...(s.id==='victoria'?['steadShip','skillfulShip']:[])].filter(Boolean);
export const playable=(s,m)=>required(s).every(id=>m.bondPlayable(id))&&
  (s.id!=='victoria'||['swiftShip','arcaneShip'].some(id=>m.bondPlayable(id)));
export const schema=['bias','round','lp','funds','level','space','field','held','deployed','active','layers','gap','price',
  'firstCore','priority','support','lowHold','protect','offer','buy','fieldAction','end','refresh','nativeBand',...ids];

export function suggest(s,m,ps,cands,logits,best,sold) {
  const a=cands[best].act, r=m.round;
  if(!ids.includes(s.id)||r<2||r>15||ps.lp<8||!ps.deployCount||!playable(s,m))return;
  const chess=p=>p?.kind==='chess';
  const name=p=>chess(p)?ps.gd.chess(p.id).name:null;
  const piece=b=>b.kind==='buy'?ps.shop.slots[b.idx]:b.kind==='offer'?ps.offers[0]?.slots[b.idx]:ps.find(b.uid)?.piece;
  const board=[...ps.board.values()].filter(chess),held=[...board,...ps.hand.filter(chess)];
  const names=held.map(name),on=new Set(board.map(name));
  const parts=s.core.filter(n=>names.includes(n)).length;
  const bond=ps.bonds[s.main],low=['xiexu','kjerag','siracusa'].includes(s.id);
  const hold=low&&a.kind==='level'&&ps.shop.level===2&&r<=6&&ps.lp>=12;
  const protect=['sell','bench'].includes(a.kind);
  if(protect){
    const n=name(piece(a));
    if(!s.core.includes(n)||names.filter(t=>t===n).length!==1||!bond?.active||parts<2||ps.funds>3)return;
  }else if(!hold&&!['refresh','buy','offer','end'].includes(a.kind))return;
  const old=['buy','offer'].includes(a.kind)?piece(a):null;
  if(old&&(!chess(old)||s.core.includes(name(old))||ps.completesChessMerge(old.id)))return;
  const picks=[];
  for(let i=0;i<cands.length;i++){
    if(i===best)continue;
    const b=cands[i].act;
    if(protect){
      if(b.kind==='end'&&ps.deployCount===ps.deployCap&&ps.tempEmpty)
        picks.push({i,n:name(piece(a)),priority:1,price:0,support:false});
      continue;
    }
    if(a.kind==='offer'?b.kind!=='offer':!['buy','field'].includes(b.kind))continue;
    const p=piece(b),n=name(p);
    if(!n||p.sold||sold.has(ps.gd.baseIdOf(p.id)))continue;
    const core=s.core.includes(n),bonds=ps.gd.chess(p.id).bonds;
    const support=!!(parts&&((bridge[s.id]&&bonds.includes(bridge[s.id])&&!ps.bonds[bridge[s.id]]?.active)||
        (s.id==='victoria'&&bonds.includes(s.main)&&(bond?.count??0)<6)));
    if(!core&&!support)continue;
    const field=b.kind==='field';
    if(field){
      if(!['end','refresh'].includes(a.kind)||on.has(n)||ps.deployCount>=ps.deployCap)continue;
    }else if(!ps.hand.includes(null)||names.includes(n))continue;
    const price=b.kind==='buy'?ps.priceOf(p):0;
    if(b.kind==='buy'&&(!Number.isInteger(price)||price<1||ps.funds-price<(hold?1:2)||
        (a.kind==='buy'&&price>ps.priceOf(old))||r===15))continue;
    const priority=Number(field)*5+Number(core)*3+Number(support)+Number(s.core[0]===n);
    picks.push({i,n,priority,price,support});
  }
  const q=picks.sort((a,b)=>b.priority-a.priority||logits[b.i]-logits[a.i])[0];
  if(!q)return;
  const action=cands[q.i].act,kind=action.kind;
  const x=[1,r/15,ps.lp/25,Math.min(ps.funds,30)/20,ps.shop.level/6,ps.hand.filter(p=>!p).length/10,
    ps.deployCount/ps.deployCap,parts/s.core.length,s.core.filter(n=>on.has(n)).length/s.core.length,
    +!!bond?.active,Math.min(1000,bond?.layers??0)/500,Math.min(20,Math.max(0,logits[best]-logits[q.i]))/20,
    q.price/6,+(parts===0),+(s.core[0]===q.n),+q.support,+hold,+protect,+(kind==='offer'),+(kind==='buy'),
    +(kind==='field'),+(a.kind==='end'),+(a.kind==='refresh'),+(ps.bandId===s.commander),...ids.map(v=>+(v===s.id))];
  if(x.length!==schema.length||!x.every(Number.isFinite))return;
  return {index:q.i,name:q.n,kind:protect?'protect':kind,action,x:x.map(v=>Math.round(v*1e6)/1e6)};
}
