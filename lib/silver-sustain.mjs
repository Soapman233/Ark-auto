// Only the first economy choice of each round can start an intervention.
// No seed, final battle result or precomputed placement enters this policy.
import {quartet,pepe,rabbit,silver,mon,ops,own,name,chess,loc,move,align,aimPallas} from './silver-line.mjs';
import {laneScore} from './silver-conditional.mjs';
import {inspectCourt} from './court-layout.mjs';
import {fieldModel} from '../.runtime/engine/server/match/bot.js';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';

export const sustainPlans=['anchor','guard','relay'];
export const sustainFeatures=['round','life','skill','bestOther','parts','goldPepe','goldAmiya',
  'indigo','pallas','stun','previousSilver','previousPepeCol'];
const indigo='隐德来希',pallas='帕拉斯',warfarin='华法琳';
const control=['迷迭香','卡达'];
const income=[indigo,pallas];
const full=rec=>rec?.court?.full&&rec.court.behind===silver;
const prior=(r,history)=>history?.court?history:history?.[r-1];
function formed(r,history){
  if(r<11||r>13||!history)return false;
  if(history.court)return !!full(history);
  for(let i=r-1;i>=1;i--)if(full(history[i]))return true;
  return false;
}

export function sustainState(r,ps,history){
  if(!formed(r,history))return null;
  const prev=prior(r,history),pieces=own(ps);
  const held=new Set(pieces.map(p=>name(ps,p)));
  const elite=n=>pieces.some(p=>name(ps,p)===n&&ps.gd.isGolden(p.id));
  const skill=ps.bonds.skillfulShip?.active?ps.bonds.skillfulShip.layers:0;
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([k,b])=>
    k!=='skillfulShip'&&b.active&&!ps.gd.bond(k).noStack).map(([,b])=>b.layers));
  const center=prev?.field?.find(([n])=>n===pepe)?.[1];
  const x=[r,ps.lp,skill,other,quartet.filter(n=>held.has(n)).length,+elite(pepe),+elite(rabbit),
    +held.has(indigo),+held.has(pallas),+control.some(n=>held.has(n)),+!!full(prev),
    center?Number(center.split(',')[1]):0];
  if(x.length!==sustainFeatures.length||!x.every(Number.isFinite))throw Error('续层状态无效');
  return {round:r,x};
}

function eligible(state){
  if(!state)return false;
  const [r,hp,skill,other,parts,gold]=state.x;
  // Keep the reference policy on near-fatal boards and on a fast elite start.
  return hp>=9&&parts===4&&skill>=100&&skill+30>=other&&
    !(gold&&skill>=350+(r-11)*150);
}

function priority(plan,ps,cands,pieces){
  const held=new Set(pieces.map(p=>name(ps,p)));
  const targets=plan==='guard'?[...control,warfarin,...income]:[...income,warfarin];
  const merge=[pepe,rabbit,silver,mon,...targets];
  const offered=[];
  for(const [i,{act}] of cands.entries()){
    const p=act.kind==='buy'?ps.shop.slots[act.idx]:act.kind==='offer'?ps.offers?.[0]?.slots[act.idx]:null;
    if(!chess(p)||p.sold)continue;
    const n=name(ps,p);
    if(!merge.includes(n))continue;
    if(ps.completesChessMerge(p.id))offered.push({i,n,score:merge.indexOf(n)});
    else if(!held.has(n)&&targets.includes(n)){
      if(control.includes(n)&&control.some(s=>held.has(s)))continue;
      offered.push({i,n,score:merge.length+targets.indexOf(n)});
    }
  }
  return offered.sort((a,b)=>a.score-b.score)[0];
}

// A null return hands the entire choice back to the unmodified sixth policy.
// Do not spend on speculative extra copies. A forced purchase is bounded by
// the legal action set and by a small per-round budget of redirections.
export function sustainPick(plan,r,ps,cands,logits,best,rec,history){
  if(!plan||r<11||r>13)return null;
  if(!sustainPlans.includes(plan))throw Error('未知续层方案 '+plan);
  if(!rec.sustain){
    if(rec.mode!==undefined||!eligible(sustainState(r,ps,history)))return null;
    rec.sustain={plan,buys:0,saves:0};
    if(plan!=='anchor')rec.mode='build';
  }
  if(plan==='anchor')return null;
  const pieces=own(ps);
  if(rec.sustain.buys<(plan==='guard'?1:2)){
    const selected=priority(plan,ps,cands,pieces);
    if(selected){
      if(selected.i!==best)rec.sustain.buys++;
      rec.picks.push([cands[selected.i].act.kind,selected.n]);
      return selected.i;
    }
  }
  const keep=[...quartet,...income,warfarin,...(plan==='guard'?control:[])];
  const blocked=({act})=>{
    if(act.kind!=='sell')return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p)||!keep.includes(name(ps,p)))return false;
    // A spare normal copy cannot replace a deployed elite core.
    return !pieces.some(q=>q.uid!==p.uid&&name(ps,q)===name(ps,p)&&
      (!ps.gd.isGolden(p.id)||ps.gd.isGolden(q.id)));
  };
  if(!blocked(cands[best]))return best;
  const legal=cands.map((_,i)=>i).filter(i=>!blocked(cands[i])).sort((a,b)=>logits[b]-logits[a]);
  if(!legal.length)return best;
  rec.sustain.saves++;
  return legal[0];
}

// Add one complementary role without disabling a mature active bond or
// benching a core, equipped piece, elite, or stable source of Skillful.
function reinforce(plan,ps,rec){
  const board=ops(ps),has=n=>board.some(p=>name(ps,p)===n);
  if(plan==='guard'&&control.some(has))return;
  const targets=plan==='guard'?[...control,warfarin,'纯烬艾雅法拉']:[...income,warfarin];
  const keep=[...quartet,...income,...control,warfarin,'霍尔海雅','纯烬艾雅法拉'];
  for(const n of targets){
    if(has(n))continue;
    const p=ps.hand.find(q=>chess(q)&&name(ps,q)===n);
    if(!p)continue;
    const options=[];
    for(const q of board){
      if(q.items?.length||ps.gd.isGolden(q.id)||keep.includes(name(ps,q)))continue;
      const key=loc(ps,q);
      if(!ps._legal(p,...key.split(',').map(Number)))continue;
      const next=new Map(ps.board);
      next.set(key,p);
      const bonds=computeBonds(ps.gd,{board:next,hand:ps.hand.map(u=>u===p?q:u),
        m:ps.m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
      if(!bonds.skillfulShip?.active||Object.entries(ps.bonds).some(([id,b])=>
        b.active&&b.layers>=100&&!bonds[id]?.active))continue;
      options.push({q,key,cost:ps.gd.chess(q.id).tier});
    }
    const out=options.sort((a,b)=>a.cost-b.cost)[0];
    if(!out)continue;
    move(ps,p,out.key,out.q.dir||'RIGHT',rec.moves);
    rec.swaps.push([name(ps,out.q),n]);
    break;
  }
}

// Prefer an adjacent ground lane over placing Pepe herself in the stream.
// Her garrison checks surrounding tiles, and SilverAsh needs to stay alive.
export function anchorScore(model,previous){
  const base=laneScore(model);
  const ground=model.routes.filter(t=>!t.fly&&!t.lead);
  const total=Math.max(1,ground.reduce((n,t)=>n+t.n,0));
  const flow=new Map();
  for(const t of ground)for(const key of t.tiles)flow.set(key,(flow.get(key)??0)+t.n);
  return (key,dir)=>{
    const [r,c]=key.split(',').map(Number);
    const rear=frontOf(r,c,dir,-1).join(',');
    const risk=(flow.get(key)??0)+2*(flow.get(rear)??0);
    return base(key,dir)+(key===previous?25:0)-32*risk/total;
  };
}

function facePepe(ps,rec){
  const p=ops(ps).find(q=>name(ps,q)===pepe);
  const w=ops(ps).find(q=>name(ps,q)===warfarin);
  if(!p||!w)return;
  const [r,c]=loc(ps,p).split(',').map(Number);
  const targets=DIRS.map(d=>({pos:frontOf(r,c,d,-1),d})).filter(({pos,d})=>{
    const key=pos.join(','),here=ps.board.get(key);
    return (!here||here===w)&&ps._legal(w,...pos)&&ps._roomForOutOfRange(w,key,d);
  });
  const target=targets.find(t=>t.pos.join(',')===loc(ps,w))??targets[0];
  if(target)move(ps,w,target.pos.join(','),target.d,rec.moves);
}

// Call after layoutStep in each phase, before recording the final field.
export function sustainLayout(plan,when,r,ps,rec,history){
  if(!plan||r<11||r>13||rec.sustain?.plan!==plan||rec.mode!=='build')return;
  if(when==='before'){
    if(plan!=='anchor')reinforce(plan,ps,rec);
    return;
  }
  if(when!=='after')return;
  if(plan==='anchor'){
    const center=prior(r,history)?.field?.find(([n])=>n===pepe)?.[1];
    const score=anchorScore(fieldModel(Object.create(ps.m),ps),center);
    if(align(ps,rec.moves,false,null,score))aimPallas(ps,rec.moves);
  }else if(plan==='relay'){
    facePepe(ps,rec);
  }
  rec.court=inspectCourt(ps);
}
