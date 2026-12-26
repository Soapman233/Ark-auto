import assert from 'node:assert/strict';
import {desktopPick} from './preset-policy.mjs';
import {formation,definitions} from './preset-formation.mjs';
import {rankScore} from './bond-ranker.mjs';
import {buildProposal} from './lineup-build.mjs';
import {lateProposal} from './lineup-late.mjs';

export const stages=['build','hold','stack'];
export const styles=Object.keys(definitions);
export const features=['round','life','level','funds','upgradeCost','handSpace','deploySpace',
  'active','layers','members','highest','onBoard','owned','pairs','elite','formed',
  'earlierCore','gap','buy','offer','field','levelAction','refresh','end','fromSell','fromBench',
  'fromLevel','fromBuy','isCore','isFlex',...styles.map(id=>'style_'+id)];
const isChess=p=>p?.kind==='chess';
const name=(ps,p)=>isChess(p)?ps.gd.chess(p.id).name:null;
const card=(ps,a)=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:
  a.uid!=null?ps.find(a.uid)?.piece:null;
const pieces=ps=>[...ps.board.values()].filter(isChess);
const count=(s,ps,units)=>s.core.filter(n=>units.some(p=>name(ps,p)===n)).length;
const isKind=(a,keys)=>keys.map(k=>Number(a.kind===k));

function observation(s,m,ps,cands,logits,from,alt,ctx,step){
  const {i,reason}=alt;
  assert.ok(i!==from&&Number.isInteger(i)&&cands[i]&&typeof reason==='string'&&reason);
  const a=cands[from].act,b=cands[i].act,board=pieces(ps);
  const own=[...board,...ps.hand.filter(isChess)],target=ps.bonds[s.main];
  const n=name(ps,card(ps,b)),prev=name(ps,card(ps,a));
  const doubles=s.core.filter(k=>own.filter(p=>name(ps,p)===k).length>=2).length;
  const x=[m.round,ps.lp,ps.shop.level,ps.funds,ps.shop.upgradePrice??0,ps.hand.filter(p=>!p).length,
    ps.deployCap-ps.deployCount,Number(!!target?.active),target?.layers??0,target?.count??0,
    Math.max(0,...Object.values(ps.bonds).filter(v=>v.active).map(v=>v.layers??0)),count(s,ps,board),count(s,ps,own),
    doubles,own.filter(p=>s.core.includes(name(ps,p))&&ps.gd.isGolden(p.id)).length,
    Number(ctx.formed),ctx.peakCore,Math.round(Math.max(-16,Math.min(16,logits[from]-logits[i]))*100)/100,
    ...isKind(b,['buy','offer','field','level','refresh','end']),...isKind(a,['sell','bench','level','buy']),
    Number(s.core.includes(n)),Number(s.flex.includes(n)),...styles.map(id=>Number(s.id===id))];
  assert.ok(x.length===features.length&&x.every(Number.isFinite));
  return {step,r:m.round,from:a.kind,to:b.kind,prev,n,i,reason,x};
}

export function wants(net,event){
  // No data on actions for a style means observe only, never extrapolate.
  return !!net&&net.support.includes(event.x.slice(-styles.length).indexOf(1))&&
    rankScore(net,event.x)>net.threshold;
}

// Each isolated branch alters exactly one decision. A combined rollout
// observes later proposals again on the actual path after prior interventions.
export function createPolicy(s,variant,changes,rounds,models,capture){
  const ctx={formed:false,peakCore:0,sold:new Set()};
  const events={},acted=[],seen=new Set(),bought=new Set(),removed=[];
  const track=new Set(s.core);
  let step=0,r=0,used=false,last=-1;
  const observe=variant==='base',combined=['combo','accepted'].includes(variant);
  const active=observe?stages:combined?Object.keys(models[variant]):[variant];
  function pick(m,ps,cands,logits,best){
    if(r!==m.round){r=m.round;used=false;ctx.sold.clear();}
    step++;
    const original=used?best:desktopPick(s,ps,cands,best,ctx.sold);
    let i=original;
    const n0=name(ps,card(ps,cands[original].act));
    for(const {act} of cands)if(['buy','offer'].includes(act.kind)){
      const n=name(ps,card(ps,act));
      if(track.has(n))seen.add(n);
    }
    for(const stage of active){
      if(events[stage]||last===r)continue;
      const q=stage==='build'?buildProposal(s,m,ps,cands,logits,original,ctx):
        lateProposal(stage,s,m,ps,cands,logits,original,ctx);
      if(!q)continue;
      const e=events[stage]=observation(s,m,ps,cands,logits,original,q,ctx,step);
      if(observe||combined&&!wants(models[variant][stage],e))continue;
      acted.push(stage);
      i=q.i;last=r;
      changes.push({stage,step,r,from:e.from,to:e.to,prev:e.prev,name:e.n,reason:e.reason});
      break;
    }
    const a=cands[i].act,p=card(ps,a),n=name(ps,p);
    if(a.kind==='sell'&&isChess(p))ctx.sold.add(ps.gd.baseIdOf(p.id));
    if(i!==best&&a.kind==='buy')used=true;
    if(i===original&&original!==best)changes.push({stage:'desktop',step,r,name:n0});
    if(track.has(n)){
      if(['buy','offer'].includes(a.kind))bought.add(n);
      if(['sell','bench'].includes(a.kind))removed.push([r,a.kind,n]);
    }
    return i;
  }
  function layout(m,ps,inspectCourt){
    const board=pieces(ps),cores=count(s,ps,board),target=ps.bonds[s.main];
    const court=s.id==='court'&&cores===4?inspectCourt(ps):null;
    const formed=formation(s,ps,court);
    ctx.formed=formed;
    ctx.peakCore=Math.max(ctx.peakCore,cores);
    rounds.push({r:m.round,level:ps.shop.level,lp:ps.lp,count:cores,
      members:s.core.filter(k=>board.some(p=>name(ps,p)===k)),
      active:!!target?.active,target:target?.layers??0,formed,
      double:board.filter(p=>name(ps,p)==='帕拉斯'&&ps.gd.isGolden(p.id)).length>=2});
  }
  return {pick,layout,metrics(){
    if(observe)capture(events);
    return {events,acted,overrides:acted.length,seen:[...seen],bought:[...bought],removed};
  }};
}
