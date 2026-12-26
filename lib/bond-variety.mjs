// The checkpoint is the last settled board. Start-of-preparation grants
// (notably 空弦) can already change the counts before the first R13 action.
import {getVersionData} from '../.runtime/engine/server/data.js';
import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {version} from './study.mjs';
import {stackGoal} from '../web/bond-levels.js';
import {chess,ops,own,loc,move,name} from './silver-line.mjs';

export const varietyFeatures=['layers','hp','shop','combatGain','otherPeak','otherHigh','golden',
  'sources','goldenSources','directional','amplifiers','core','precision','arts','skill','leithania',
  'listedInDraw','latePace','stackedKinds','hitTaken'];
// Prefer recurring grants over units that only benefit from the bond.
// Ties in this order only matter for the optional single substitution.
const recurring={
  '精准':['迷迭香','霍尔海雅','空弦','鸿雪','旅骨','折光'],
  '莱塔尼亚':['纯烬艾雅法拉','黑键','锏','薇薇安娜','魔王','折光'],
  '奥术':['棘刺','溯光星源','霍尔海雅','夕','薇薇安娜','卡达'],
  '灵巧':['隐德来希','帕拉斯','佩佩','云迹','卡达'],
  '聚合':['纯烬艾雅法拉','风絮','夜莺','流明','遥'],
  '萨尔贡':['鸿雪','佩佩','森蚺','泡泡'],
  '助力':['迷迭香','帕拉斯','安哲拉','罗比菈塔'],
  '迅捷':['引星棘刺','W','冻河','妮芙'],
  '谢拉格':['圣聆初雪','锏','初雪'],
  '伊比利亚':['棘刺','引星棘刺','流明','旅骨'],
};
let catalog;
function bondByName(n){
  if(!catalog){
    const records=Object.values(getVersionData(version).bonds);
    catalog=new Map(records.map(b=>[b.name,b]));
  }
  return catalog.get(n);
}

export function varietyFromRow(row,bans=[],playable=null){
  if(!row||row.round!==12||row.hp<=0)return null;
  const {highAbove,lowBelow}=stackGoal;
  const entries=Object.entries(row.bonds).filter(([n])=>{
    const def=bondByName(n);
    return def&&!def.noStack;
  }).sort((a,b)=>b[1]-a[1]||bondByName(a[0]).identifier-bondByName(b[0]).identifier);
  const lead=entries.find(([n,v])=>{
    if(v<lowBelow||v>highAbove)return false;
    const def=bondByName(n);
    // A restricted secondary bond may still have active members recruited
    // via a different core bond. Only grey cores are always excluded.
    return playable?playable(def.bondId):!(def.isCore&&bans.includes(n));
  });
  if(!lead)return null;
  const [target,layers]=lead,others=entries.filter(e=>e!==lead);
  const list=recurring[target]??[],units=row.units.map(n=>n.replace(/^★/,''));
  const gain=layers-(row.before.bonds[target]??layers);
  const x=[layers,row.hp,row.shop,gain,others[0]?.[1]??0,others.filter(([,n])=>n>highAbove).length,
    row.units.filter(n=>n.startsWith('★')).length,units.filter(n=>list.includes(n)).length,
    row.units.filter((n,i)=>n.startsWith('★')&&list.includes(units[i])).length,
    units.filter(n=>['帕拉斯','空弦','旅骨'].includes(n)).length,
    units.filter(n=>['薇薇安娜','Mon3tr','阿米娅','华法琳'].includes(n)).length,
    +bondByName(target).isCore,+('精准'===target),+('奥术'===target),+('灵巧'===target),+('莱塔尼亚'===target),
    +bans.includes(target),layers+3*gain-highAbove,entries.filter(([,n])=>n>=lowBelow).length,
    row.before.hp-row.hp];
  if(x.length!==varietyFeatures.length||!x.every(Number.isFinite))throw Error('第 12 回合盟约特征无效');
  return {round:13,target,layers,x};
}
export function varietyState(m,ps,row=m.arkLastRound){
  if(m.round!==13)return null;
  return varietyFromRow(row,m.disabledBonds.map(id=>ps.gd.bond(id).name),id=>m.bondPlayable(id));
}

function canPush(state,variant,r,ps){
  if(!state||!['guard','push'].includes(variant)||r<13||r>15||ps.lp<6)return false;
  const id=bondByName(state.target).bondId;
  return ps.m.bondPlayable(id)&&(ps.bonds[id]?.layers??0)<=stackGoal.highAbove;
}

export function varietyPick(state,variant,r,ps,cands,logits,best,rec){
  if(!canPush(state,variant,r,ps))return best;
  const list=recurring[state.target]??[];
  const act=cands[best].act;
  if(act.kind!=='sell'&&act.kind!=='bench')return best;
  const piece=ps.find(act.uid)?.piece;
  if(!chess(piece))return best;
  const n=name(ps,piece);
  if(!list.slice(0,3).includes(n)&&n!=='帕拉斯')return best;
  const board=ops(ps);
  if(!board.includes(piece)||board.some(q=>q!==piece&&name(ps,q)===n))return best;
  // Skip only removals of an actual last deployed generator. Never replace
  // the original R15 hand-reserve decision with a fresh sale from the hand.
  const alternatives=cands.map((_,i)=>i).filter(i=>!['sell','bench'].includes(cands[i].act.kind));
  const pick=alternatives.sort((a,b)=>logits[b]-logits[a])[0];
  if(pick===undefined)return best;
  (rec.variety??=[]).push(['keep',n,act.kind,cands[pick].act.kind]);
  return pick;
}

// The generator's deployment plan is computed after this swap. Use the
// engine to reject loss of any established stack before making a real move.
function promote(ps,target,rec){
  const list=recurring[target]??[];
  const board=ops(ps),present=new Set(board.map(p=>name(ps,p)));
  const priority=[...new Set([...list.slice(0,3),'帕拉斯'])];
  const choices=ps.hand.filter(chess).filter(p=>priority.includes(name(ps,p))&&!present.has(name(ps,p)));
  if(!choices.length)return;
  const protectedNames=new Set([...list,'帕拉斯','空弦','华法琳','艾雅法拉','迷迭香','逻各斯','霍尔海雅','纯烬艾雅法拉']);
  const candidates=board.filter(q=>!(q.items?.length||protectedNames.has(name(ps,q)))&&!ps.gd.isGolden(q.id));
  const strong=Object.entries(ps.bonds).filter(([id,b])=>b.active&&b.layers>=100&&!ps.gd.bond(id).noStack);
  for(const p of choices.sort((p,q)=>priority.indexOf(name(ps,p))-priority.indexOf(name(ps,q)))){
    for(const q of candidates.sort((p,q)=>ps.gd.chess(p.id).tier-ps.gd.chess(q.id).tier)){
      const key=loc(ps,q);
      if(!ps._legal(p,...key.split(',').map(Number)))continue;
      const hand=ps.hand.map(unit=>unit===p?q:unit);
      const after=computeBonds(ps.gd,{board:new Map(ps.board).set(key,p),hand,layers:ps.layers,
        bondCountBonus:ps.bondCountBonus,m:ps.m});
      if(strong.some(([id,b])=>!after[id]?.active||after[id].tier<b.tier))continue;
      move(ps,p,key,q.dir||'RIGHT',rec.moves);
      return;
    }
  }
}

function aim(ps,target,r,rec){
  const id=bondByName(target).bondId;
  const holds=p=>chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(id);
  for(const p of ops(ps)){
    const n=name(ps,p);
    if(n!=='帕拉斯'&&n!=='旅骨'&&!(n==='空弦'&&r<15))continue;
    const here=loc(ps,p),[row,col]=here.split(',').map(Number);
    if(holds(ps.board.get(frontOf(row,col,p.dir||'RIGHT').join(','))))continue;
    const choices=[];
    for(const q of ops(ps)){
      if(p===q||!holds(q))continue;
      const [tr,tc]=loc(ps,q).split(',').map(Number);
      for(const dir of DIRS){
        const [a,b]=frontOf(tr,tc,dir,-1),key=a+','+b;
        if((ps.board.has(key)&&ps.board.get(key)!==p)||!ps._legal(p,a,b))continue;
        if(here===key&&!ps._roomForOutOfRange(p,key,dir))continue;
        const dist=Math.abs(a-row)+Math.abs(b-col);
        if(n!=='帕拉斯'&&dist>1)continue;
        choices.push({key,dir,cost:dist+Number(p.dir!==dir)});
      }
    }
    const first=choices.sort((a,b)=>a.cost-b.cost)[0];
    if(first)move(ps,p,first.key,first.dir,rec.moves);
  }
}
export function varietyLayout(state,variant,when,r,ps,rec){
  if(!canPush(state,variant,r,ps))return;
  if(when==='before'&&variant==='push'&&ps.lp>=10)promote(ps,state.target,rec);
  if(when==='after')aim(ps,state.target,r,rec);
}
