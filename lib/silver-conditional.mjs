import {quartet,pepe,silver,own,ops,chess,name,choose,field,align,aimPallas} from './silver-line.mjs';
import {courtPick,rushField,rushLayout} from './court-rush.mjs';
import {inspectCourt} from './court-layout.mjs';
import {fieldModel} from '../.runtime/engine/server/match/bot.js';
import {frontOf} from '../.runtime/engine/server/sim/dir.js';

export const features=['round','hp','shop','funds','emptySlots','elite','skill','deltaFromLeader',
  'ownedPepe','ownedSilver','ownedSupports','visiblePepe','otherVisible','reward','canLevel','hasStun'];
const plan={merge:true,stacks:true};
const active=(ps,id)=>ps.bonds[id]?.active?ps.bonds[id].layers:0;
const members=ps=>new Set(own(ps).map(p=>name(ps,p)));
const count=set=>quartet.filter(n=>set.has(n)).length;
const ownedCore=set=>quartet.filter(n=>set.has(n));

// Only information visible at the current action. A reward or shop slot
// that cannot actually be taken must not influence route selection.
export function opportunity(r,ps,cands) {
  if(r<7||r>10||ps.shop.level<4)return null;
  const held=members(ps),visible=new Set();
  let reward=false;
  for(const {act} of cands){
    const p=act.kind==='offer'?ps.offers?.[0]?.slots[act.idx]:act.kind==='buy'?ps.shop.slots[act.idx]:null;
    if(!chess(p)||p.sold)continue;
    const n=name(ps,p);
    if(!quartet.includes(n)||held.has(n))continue;
    visible.add(n);
    if(act.kind==='offer')reward=true;
  }
  if(!count(held)&&!visible.size)return null;
  const pool=new Set([...ps.m.pool.entries.keys()].map(id=>ps.gd.chess(id).name));
  if(count(pool)!==4)return null;
  const skill=active(ps,'skillfulShip');
  const peak=Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers));
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.hand.filter(p=>!p).length,own(ps).filter(p=>ps.gd.isGolden(p.id)).length,
    skill,peak-skill,+held.has(pepe),+held.has(silver),+held.has('阿米娅')+(+held.has('Mon3tr')),
    +visible.has(pepe),visible.size-Number(visible.has(pepe)),+reward,+cands.some(c=>c.act.kind==='level'),
    +['迷迭香','卡达'].some(n=>held.has(n))];
  if(!x.every(Number.isFinite))throw Error('灵巧转阵特征无效');
  return {round:r,x,held:ownedCore(held),visible:[...visible],reward};
}

// A single failed fight need not end the run. Stop paying for a missing
// lineup if it is late or competing with a much stronger active bond.
export function stage(r,ps) {
  const held=members(ps),parts=count(held),skill=active(ps,'skillfulShip');
  if(ps.lp<9)return 'base';
  if(r<=9)return 'collect';
  if(!held.has(pepe)||parts<2||skill<55)return 'base';
  if(r===10)return 'build';
  if(parts<3||skill<100)return 'base';
  if(r<=12)return 'build';
  if(parts<4||skill<220)return 'base';
  if(r===13)return 'build';
  if(r===14&&skill>=430 || r===15&&skill>=800)return 'finish';
  return 'base';
}

export function pickStep(r,ps,cands,logits,best,rec){
  const mode=rec.mode??=stage(r,ps);
  if(mode==='base')return best;
  if(mode==='collect'){
    // Do not spend the level-up budget chasing three absent core pieces.
    const held=members(ps);
    if(!ps.offers?.length && !held.has(pepe) && count(held)<2){
      const i=cands.findIndex(({act})=>act.kind==='buy'&&chess(ps.shop.slots[act.idx])&&name(ps,ps.shop.slots[act.idx])===pepe);
      return i<0?best:i;
    }
    return courtPick(ps,cands,logits,best,rec,r);
  }
  return choose(ps,cands,logits,best,plan,rec);
}

// The wave preview gives the route and number of ground enemies. Preserve
// the placement model's square when another lane offers only a small gain.
export function laneScore({routes}) {
  const lanes=routes.filter(t=>!t.fly&&!t.lead);
  const total=Math.max(1,lanes.reduce((n,t)=>n+t.n,0));
  const flow=new Map();
  for(const {tiles,n} of lanes)for(const k of tiles)flow.set(k,(flow.get(k)??0)+n);
  const scores=new Map();
  return (key,dir)=>{
    const id=key+dir;
    if(scores.has(id))return scores.get(id);
    const [r,c]=key.split(',').map(Number);
    const front=frontOf(r,c,dir).join(',');
    let approach=0,near=0;
    for(const lane of lanes){
      if(lane.tiles.some((k,i)=>k===key&&lane.tiles[i-1]===front))approach+=lane.n;
      if(lane.tiles.some(k=>{
        const [y,x]=k.split(',').map(Number);
        return Math.max(Math.abs(y-r),Math.abs(x-c))===1;
      }))near+=lane.n;
    }
    const score=(40*approach+30*(flow.get(front)??0)+20*near+10*(flow.get(key)??0))/total;
    scores.set(id,score);
    return score;
  };
}

export function layoutStep(when,r,ps,rec,established=false,bossPlan=null) {
  const mode=rec.mode??'base';
  if(when==='before'){
    rec.held=ownedCore(members(ps));
    if(mode==='collect')rushField(ps,rec,r);
    if((mode==='build'||mode==='finish')&&rec.held.length===4){
      field(ps,{stacks:bossPlan?.stacks??(r!==15),cloud:bossPlan?.cloud??(r>=12)},rec.moves);
    }
    return;
  }
  if(mode==='collect')rec.moves=rushLayout(ps);
  if((mode==='build'||mode==='finish')&&count(new Set(ops(ps).map(p=>name(ps,p))))===4){
    const focus=bossPlan?bossPlan.focus:r===14?[9,6]:r===15?[10,8]:null;
    const score=r<=13&&!established?laneScore(fieldModel(Object.create(ps.m),ps)):null;
    if(!align(ps,rec.moves,false,focus,score))rec.moves.push(...rushLayout(ps));
    aimPallas(ps,rec.moves);
  }
  rec.court=inspectCourt(ps);
}
