// Cold costs from desktop_clock.PrepClock. A live session also has measured
// times and OCR evidence, unavailable in the four-seat virtual game.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {layoutSeconds,mergeBuy} from './squad-joint-guard.mjs';

const awards=JSON.parse(readFileSync(new URL('../client/data/joint-reserves.json',import.meta.url),'utf8'));
export const firstRead=11.823;
export const fixed=n=>Math.round(n*1000)/1000;
const optional=new Set(['buy','sell','freeze','refresh','level']);
const costs={buy:12.1,sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,freeze:5.9,end:6.8};
export function actionCost(ps,act){
  return mergeBuy(ps,act)===true?27:(costs[act.kind]??5.9);
}
export function actionReserve(ps,act){
  const base=actionCost(ps,act);
  if(act.kind==='buy'&&base===27){
    const main=ps.gd.baseIdOf(ps.shop.slots[act.idx].id);
    const pending=new Set(),need=ps.bandId===awards.extraMergeBand?1:2;
    for(const p of [...ps.board.values(),...ps.hand,...ps.temp]){
      if(p?.kind!=='chess')continue;
      const other=ps.gd.baseIdOf(p.id);
      if(other!==main&&!pending.has(other)&&ps.completesChessMerge(p.id))pending.add(other);
      if(pending.size>=need)return awards.costs['buy+bonus'];
    }
  }
  if(act.kind==='equip'||act.kind==='sell'){
    const item=act.kind==='equip';
    const id=ps.find(item?act.item:act.uid)?.piece?.id;
    if(!id||(item?awards.rewardItems:awards.rewardSales).includes(id))return awards.costs[act.kind+'+award'];
    if(item&&awards.grantItems.includes(id))return awards.costs['equip+grant'];
  }
  return base;
}
export function windowFor(cap,boss,cost){
  assert.ok(Number.isSafeInteger(cap)&&cap>0&&cap<=12);
  const floor=boss?26:12,steps=boss?cap:Math.min(2,cap);
  const end=fixed(floor+costs.end+layoutSeconds(steps));
  return {floor,steps,end,next:fixed(end+cost),direct:fixed(floor+cost)};
}
export function selectExit(left,t,enabled,eligible){
  if(!Number.isFinite(left))return 'ready';
  if(enabled&&eligible&&left>t.end&&left<=t.next)return 'early';
  return left<=t.direct?'ready':null;
}
export function cleanBoard(ps,act,style){
  if(!optional.has(act.kind)||ps.deployCount!==ps.deployCap||ps.board.size!==ps.deployCap||
    !ps.hand.includes(null)||ps.hand.length!==10||ps.hand.some(p=>p&&p.kind!=='chess')||
    ps.temp.some(Boolean)||ps.offers?.length||ps.tempBlocksReady)return false;
  if(act.kind==='sell'){
    const piece=ps.find(act.uid)?.piece;
    if(!piece||piece.kind!=='chess'||style.core.includes(ps.gd.chess(piece.id).name))return false;
  }
  const map=ps.deployMap();
  for(const [key,p] of ps.board){
    if(!map.has(key)||p.kind!=='chess'||!['UP','RIGHT','DOWN','LEFT'].includes(p.dir))return false;
  }
  return true;
}

export function packetFor(m,ps,state,left){
  assert.equal(m.round,state.round);
  const classes={};
  for(const p of ps.board.values())classes[p.uid]=ps._placementOf(p);
  return {state,seconds:left,classes,hand:ps.hand.map(p=>p?.uid??null)};
}

// Replay every individual plan_layout operation on the game engine. Intermediate
// moves, including temporary withdrawals for turns, consume their own steps.
export function executePlan(ps,answer,genCheck){
  if(!answer.plan)return 0;
  assert.equal(genCheck(ps,answer.plan),null);
  const {steps,info}=answer;
  assert.equal(steps.length,info.selectedSteps);
  for(const {uid,source,target,hand_slot,direction} of steps){
    const loc=ps.find(uid);
    assert.ok(loc&&loc.piece.uid===uid);
    if(source)assert.equal(loc.key,source.join(','));
    else assert.ok(loc.area==='hand'&&loc.idx===hand_slot);
    if(target)assert.ok(!ps.board.has(target.join(',')));
    else assert.equal(ps.hand[hand_slot],null);
    const to=target?{area:'board',row:target[0],col:target[1]}:{area:'hand',idx:hand_slot};
    const result=ps.move(uid,to,direction??undefined);
    assert.ok(result.ok,JSON.stringify({uid,source,target,hand_slot,direction,result}));
    const after=ps.find(uid);
    if(target)assert.ok(after.key===target.join(',')&&after.piece.dir===direction);
    else assert.ok(after.area==='hand'&&after.idx===hand_slot);
  }
  for(const [uid,key,dir] of answer.plan){
    const p=ps.board.get(key);
    assert.ok(p&&p.uid===uid&&(p.dir||'RIGHT')===dir);
  }
  return steps.length;
}

export function metrics(games){
  const rows=games.flatMap(g=>g.logs);
  const count=fn=>rows.filter(fn).length;
  const sum=(a,f)=>a.reduce((v,r)=>v+Number(f(r)),0);
  const actions=rows.flatMap(r=>r.actions);
  return {
    games:games.length,wins:sum(games,g=>g.win),hidden:sum(games,g=>g.hidden),
    alive:sum(games,g=>g.alive),target:sum(games,g=>g.target),formed:sum(games,g=>g.formed),
    scored:sum(games,g=>!!g.first),adopted:sum(games,g=>!!g.changes.length),
    rounds:rows.length,full:count(r=>r.layout==='full'),short:count(r=>r.layout==='short'),
    moves:sum(rows,r=>r.steps),movedRounds:count(r=>r.steps>0),early:count(r=>r.exit==='early'),
    earlyMoved:count(r=>r.exit==='early'&&r.steps>0),direct:count(r=>r.exit==='ready'),
    invalid:count(r=>r.layout==='infeasible'),unready:count(r=>!r.ready),
    shortfalls:count(r=>r.margin<0),expired:count(r=>r.left<=0),chainStops:count(r=>r.chainStop),actions:actions.length,
    buys:actions.filter(a=>a.name==='buy').length,merges:actions.filter(a=>a.name==='buy'&&a.cost===27).length
  };
}
