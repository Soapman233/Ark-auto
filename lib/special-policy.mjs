import assert from 'node:assert/strict';
import {rankScore,checkHoldout,validateRanker} from './bond-ranker.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';

export const modes={court:['build','sustain'],pallas:['merge','level','entry'],sargon:['hold','grow'],variety:['pivot','focus']};
export const arms=Object.keys(modes);
export const keys=arms.flatMap(a=>modes[a]);
export const owner=k=>arms.find(a=>modes[a].includes(k));
export const features=['round','life','shop','funds','levelCost','space','targetLayers','gain','otherMax',
  'members','listed','parts','fieldParts','goldenParts','pallas','elitePallas','rose','pozemka','pepe',
  'passenger','skill','aid','sargon','buy','upgrade','save','layout','gap'];
export const rule=k=>'special-v1-'+k;
export const empty=()=>({nets:{},from:{}});
export function verifyModel(model,excluded){
  for(const [k,net] of Object.entries(model.nets)){
    assert.ok(owner(k));
    validateRanker(net,features);
    checkHoldout(net,excluded,rule(k),goal);
  }
}

// Only use information visible at the current decision. A rejected proposal
// leaves the later, better-supported opportunities in this match available.
export function permit(k,e){
  const [round,life]=e.x;
  const layers=e.x[6],parts=e.x[11];
  if(k==='build'){
    if(round<=8&&parts===0&&e.from==='offer')return false;
    if(e.to==='level'&&parts===0)return false;
  }
  if(k==='hold'||k==='grow'){
    if(e.from==='bench'&&e.to==='refresh')return false;
    if(e.from==='sell'||e.from==='bench')
      return life>=14&&layers>=130&&round>=12;
  }
  if(k==='pivot'&&layers<100)return false;
  return true;
}

// A branch may commit only at its first visible opportunity. Later offers
// cannot be used to choose between two earlier actions.
export function decide(events,model){
  let plan=null,at=Infinity,best=.25;
  for(const [k,e] of Object.entries(events)){
    if(!model.nets[k]||e.step>at||model.guarded&&!permit(k,e))continue;
    const v=rankScore(model.nets[k],e.x);
    if(v>.25&&(e.step<at||v>best)){at=e.step;plan=k;best=v;}
  }
  return plan;
}
const court=o=>o.effective>0;
const hit=o=>o.hidden&&o.high.length>0;
const cap=o=>o.hidden&&court(o)&&o.skill===999;
const retired=o=>o.sargonAt12>=100&&!o.bonds.萨尔贡;
const pair=o=>!!o.pallas&&(o.bonds.助力??0)>=200;
export function reward(o,arm,target){
  if(!o.win)return -200;
  if(!o.hidden)return -100;
  const t=o.bonds[target]??0;
  let score=8*Number(hit(o))+4*Math.min(3,o.high.length)+5*Number(o.peak===999)
    +6*Number(t>500)+1.5*Number(t>=200)+3*t/999+o.peak/999;
  if(arm==='court')score+=2*Number(court(o))+.45*Math.min(6,o.streak)+.25*Math.min(8,o.effective)
    +4*Number(court(o)&&t>500)+25*Number(cap(o));
  if(arm==='pallas')score+=2*Number(!!o.pallas)+3*Number(pair(o))+.5*Number(!!o.rose);
  if(arm==='sargon')score+=Number(t>0)-3*Number(retired(o));
  if(arm==='variety')score+=3*Math.min(3,o.otherHigh);
  return score;
}
export function datasets(rows,minRows,guarded=false){
  const data={};
  for(const key of keys){
    const arm=owner(key),source=rows.filter(r=>r.arm===arm);
    const examples=source.filter(r=>r.events[key]&&(!guarded||permit(key,r.events[key]))).map(r=>{
      const {target,x}=r.events[key];
      const gain=o=>reward(o,arm,target);
      const a=r.out.base,b=r.out[key];
      let delta=gain(b)-gain(a);
      if(guarded&&a.hidden&&b.hidden){
        if(hit(a)&&!hit(b))delta-=12;
        if(!retired(a)&&retired(b))delta-=8;
        if(a.pallas&&!b.pallas)delta-=3;
      }
      return {seed:r.seed,x,delta};
    });
    if(examples.length<minRows||examples.filter(e=>Math.abs(e.delta)>1e-6).length<4)continue;
    data[key]={features,rule:rule(key),goal,rows:examples,seeds:source.map(r=>r.seed)};
  }
  return data;
}
export function summarize(rows,model){
  const s={n:rows.length,applied:0,win:0,hidden:0,high:0,multi:0,other:0,cap:0,court:0,courtHigh:0,
    court999:0,streak:0,pallas:0,pallasMid:0,aidHigh:0,sargonHigh:0,sargonMid:0,lost:0,counts:{}};
  for(const r of rows){
    const k=decide(r.events,model),o=r.out[k??'base'];
    assert.ok(o,'缺少已选专项的同局复盘');
    if(k)s.applied++;
    if(o.win)s.win++;
    if(!o.hidden)continue;
    s.hidden++;
    if(hit(o))s.high++;
    if(o.high.length>1)s.multi++;
    if(o.otherHigh)s.other++;
    if(o.peak===999)s.cap++;
    if(court(o))s.court++;
    if(court(o)&&o.skill>500)s.courtHigh++;
    if(cap(o))s.court999++;
    s.streak+=o.streak;
    if(o.pallas)s.pallas++;
    if(pair(o))s.pallasMid++;
    if(o.bonds.助力>500)s.aidHigh++;
    if(o.bonds.萨尔贡>500)s.sargonHigh++;
    if(o.bonds.萨尔贡>=200)s.sargonMid++;
    if(retired(o))s.lost++;
    for(const n of o.high)s.counts[n]=(s.counts[n]??0)+1;
  }
  return s;
}
export function compare(rows,prior,next,arm=null){
  const a=summarize(rows,prior),b=summarize(rows,next);
  let losses=0,changed=0,gain=0,improved=0,highLosses=0,sargonLosses=0;
  for(const r of rows){
    const u=decide(r.events,prior),v=decide(r.events,next);
    if(u===v)continue;
    changed++;
    const old=r.out[u??'base'],now=r.out[v??'base'];
    if(hit(old)&&!hit(now))highLosses++;
    if(old.hidden&&!retired(old)&&now.hidden&&retired(now))sargonLosses++;
    if(old.win&&!now.win||old.hidden&&!now.hidden||cap(old)&&!cap(now)||
        old.hidden&&old.high.some(n=>old.bonds[n]===999&&now.bonds[n]!==999))losses++;
    if(arm){
      const target=r.events[v??u].target;
      const d=reward(now,arm,target)-reward(old,arm,target);
      gain+=d;
      if(d>=.2)improved++;
    }
  }
  const protect=['high','multi','other','cap','courtHigh','court999','pallasMid','sargonHigh','aidHigh'];
  const safe=!losses&&protect.every(k=>b[k]>=a[k])&&b.lost<=a.lost&&
    (!next.guarded||(!highLosses&&!sargonLosses&&b.pallas>=a.pallas));
  const focus={court:['court','streak'],pallas:['pallas'],sargon:['sargonMid'],variety:['other']}[arm]??[];
  const better=['hidden',...protect,...focus].some(k=>b[k]>a[k])||arm==='sargon'&&b.lost<a.lost;
  const accept=safe&&changed>=2&&gain>0&&(better||improved>=3&&gain>=2);
  return {a,b,changed,losses,gain,improved,safe,accept,...(next.guarded?{highLosses,sargonLosses}:{})};
}
