import {pieceBonds,computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {chess,name,ops,loc,move,quartet} from './silver-line.mjs';

const routes={
  聚合:{id:'docShip',sources:['纯烬艾雅法拉','遥','风絮','流明','夜莺'],combat:['纯烬艾雅法拉','遥'],prep:['风絮']},
  助力:{id:'deputShip',sources:['迷迭香','帕拉斯','罗比菈塔','安哲拉'],combat:['安哲拉'],prep:['迷迭香','罗比菈塔']},
  萨尔贡:{id:'sargonShip',sources:['鸿雪','佩佩','森蚺','泡泡'],combat:['鸿雪','佩佩','森蚺','泡泡'],prep:[]}
};
const protectedNames=new Set([...quartet,...Object.values(routes).flatMap(t=>t.sources),
  '华法琳','空弦','旅骨','薇薇安娜','塞雷娅','棘刺','溯光星源','隐德来希','艾雅法拉','霍尔海雅','黑键','逻各斯','异客']);
const has=(ps,p,id)=>chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(id);
const strong=(ps,id,b)=>b.active&&!ps.gd.bond(id).noStack&&(ps.gd.bond(id).isCore||b.layers>=60);
function deploy(ps,t,field,rec){
  const candidates=ps.hand.filter(p=>chess(p)&&t.sources.includes(name(ps,p))&&
    !field.some(q=>name(ps,q)===name(ps,p))).sort((a,b)=>t.sources.indexOf(name(ps,a))-t.sources.indexOf(name(ps,b)));
  if(!candidates.length)return;
  const out=field.filter(q=>!q.items?.length&&!ps.gd.isGolden(q.id)&&ps.gd.chess(q.id).tier<=4&&
    !protectedNames.has(name(ps,q))&&!has(ps,q,t.id)).sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier);
  const keep=Object.entries(ps.bonds).filter(([id,b])=>strong(ps,id,b));
  for(const p of candidates)for(const q of out){
    const key=loc(ps,q);
    if(!ps._legal(p,...key.split(',').map(Number)))continue;
    const after=computeBonds(ps.gd,{m:ps.m,board:new Map(ps.board).set(key,p),
      hand:ps.hand.map(u=>u===p?q:u),layers:ps.layers,bondCountBonus:ps.bondCountBonus});
    if(!after[t.id]?.active||keep.some(([id,b])=>!after[id]?.active||after[id].tier<b.tier))continue;
    move(ps,p,key,q.dir||'RIGHT',rec.moves);return;
  }
}

function align(ps,t,field,r,rec){
  // Do not displace pieces already receiving directional grants.
  const pinned=new Set();
  const sign=n=>n==='佩佩'||n==='青枳'?-1:1;
  const at=(a,b,d,n)=>ps.board.get(frontOf(a,b,d,sign(n)).join(','));
  for(const p of field){
    const n=name(ps,p);
    if(['帕拉斯','旅骨','空弦','青枳','阿米娅','佩佩','塞雷娅','华法琳'].includes(n)){
      const [a,b]=loc(ps,p).split(',').map(Number);
      pinned.add(at(a,b,p.dir||'RIGHT',n));
    }
  }
  const active=Object.entries(ps.bonds).filter(([id,b])=>id!==t.id&&strong(ps,id,b));
  const pair=p=>active.filter(([id])=>has(ps,p,id)).length;
  const combat=p=>chess(p)&&t.combat.includes(name(ps,p));
  const order=['帕拉斯','佩佩','阿米娅','塞雷娅','罗比菈塔','Mon3tr','旅骨','空弦','青枳'];
  let budget=2;
  for(const n of order)for(const p of field){
    if(name(ps,p)!==n||!budget)continue;
    if((n==='空弦'||n==='青枳')&&r===15)continue;
    if(n==='罗比菈塔'&&t.id!=='deputShip')continue;
    const key=loc(ps,p),[a,b]=key.split(',').map(Number),dir=p.dir||'RIGHT',current=at(a,b,dir,n);
    const row=n==='罗比菈塔',aura=n==='Mon3tr';
    if(!row&&!aura&&chess(current)&&(has(ps,current,t.id)||pair(current)>0||name(ps,current)==='凛御银灰'))continue;
    const value=(x,y,d)=>{
      if(row)return 2*field.filter(q=>q!==p&&Number(loc(ps,q).split(',')[0])===x).length;
      if(aura)return field.reduce((s,q)=>{
        if(p===q||!combat(q))return s;
        const [u,v]=loc(ps,q).split(',').map(Number);
        return s+5*Number(Math.max(Math.abs(x-u),Math.abs(y-v))===1);
      },0);
      const q=at(x,y,d,n);
      if(q===p||!has(ps,q,t.id))return 0;
      if(n==='阿米娅'&&!combat(q)||n==='塞雷娅'&&!t.prep.includes(name(ps,q)))return 0;
      return 7+3*pair(q)+Number(t.sources.includes(name(ps,q)));
    };
    let best=value(a,b,dir),choice;
    const limit=pinned.has(p)||n==='佩佩'?0:['帕拉斯','阿米娅','罗比菈塔'].includes(n)?2:1;
    for(let dx=-limit;dx<=limit;dx++)for(let dy=-limit;dy<=limit;dy++){
      const x=a+dx,y=b+dy,k=x+','+y,dist=Math.abs(dx)+Math.abs(dy);
      if(dist>limit||dist&&ps.board.has(k)||!ps._legal(p,x,y))continue;
      for(const d of row||aura?[dir]:DIRS){
        const score=value(x,y,d)-dist-0.1*Number(d!==dir);
        if(score<=best||!dist&&!ps._roomForOutOfRange(p,k,d))continue;
        best=score;choice=[k,d,at(x,y,d,n)];
      }
    }
    if(choice){
      move(ps,p,choice[0],choice[1],rec.moves);
      if(!row&&!aura)pinned.add(choice[2]);
      budget--;
    }
  }
}

export function formationLayout(state,plan,when,r,ps,rec){
  const t=routes[state?.target];
  if(!t||!['focus','field'].includes(plan)||r<9||r>15||ps.lp<8||!ps.m.bondPlayable(t.id))return;
  const b=ps.bonds[t.id];
  if(!b||b.layers>500)return;
  const field=ops(ps);
  if(quartet.every(n=>field.some(p=>name(ps,p)===n)))return;
  if(when==='before'&&plan==='field'&&r<=13&&ps.lp>=12)deploy(ps,t,field,rec);
  if(when==='after'&&b.active)align(ps,t,field,r,rec);
}