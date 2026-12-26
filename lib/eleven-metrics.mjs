import {summarize,target7} from './seven-route.mjs';
import {outcome8} from './eight-choice.mjs';
import {outside} from './nine-metrics.mjs';
import {retained} from './ten-metrics.mjs';

const double=(g,n)=>g.rounds.find(r=>r.before.units.filter(s=>s==='★'+n).length>=2)?.round??null;
export function outcome11(g){
  const o=outcome8(g);
  return {...o,total:g.total,pallas:double(g,'帕拉斯'),rose:double(g,'迷迭香'),
    sargonAt12:g.rounds[11]?.bonds.萨尔贡??0,
    otherHigh:o.high.filter(outside).length};
}
export function label(g,target){
  const o=outcome11(g);
  return {...target7(g,target),otherHigh:o.otherHigh,courtCap:o.effective>0&&o.skill===999,
    doublePallas:!!o.pallas,doubleRose:!!o.rose};
}
export function metrics(rows,k){
  const data=summarize(rows,k),won=rows.map(d=>d[k]).filter(o=>o.hidden);
  const sum=f=>won.reduce((s,o)=>s+f(o),0);
  const n=t=>sum(o=>+(o.bonds[t]>=200));
  return {...data,pallas:sum(o=>+!!o.pallas),rose:sum(o=>+!!o.rose),other:sum(o=>+(o.otherHigh>0)),
    otherCount:sum(o=>o.otherHigh),aidMid:n('助力'),sargonMid:n('萨尔贡'),docMid:n('聚合'),
    sargonLost:sum(o=>+(o.sargonAt12>=100&&!o.bonds.萨尔贡)),total:sum(o=>o.total)};
}
export function record(rows){
  const base=metrics(rows,'base'),chosen=metrics(rows,'chosen');
  const changes=f=>({gained:rows.filter(r=>!f(r.base)&&f(r.chosen)).map(r=>r.seed),
    lost:rows.filter(r=>f(r.base)&&!f(r.chosen)).map(r=>r.seed)});
  return {base,chosen,high:changes(o=>o.hidden&&o.high.length),clear:changes(o=>o.hidden),
    other:changes(o=>o.hidden&&o.otherHigh),capped:changes(o=>o.hidden&&o.peak===999),
    regressions:rows.filter(r=>!retained(r)).map(r=>r.seed)};
}
// Only an increase in the same opening counts. No credit for higher layers on a failed clear.
export function review(rows){
  const hard=rows.filter(r=>!retained(r)).map(r=>r.seed);
  let wins=0,high=0,other=0,multi=0,cap=0,double=0,mid=0,near=0,layers=0,positive=0,changed=0;
  for(const {base:a,chosen:b,targets} of rows){
    if(!b.hidden)continue;
    if(!a.hidden){wins++;continue;}
    high+=b.high.length-a.high.length;other+=b.otherHigh-a.otherHigh;
    multi+=Number(b.high.length>1)-Number(a.high.length>1);
    cap+=Number(b.effective>0&&b.skill===999)-Number(a.effective>0&&a.skill===999);
    double+=Number(b.pallas&&b.bonds.助力>=200||false)-Number(a.pallas&&a.bonds.助力>=200||false);
    let gain=0;
    for(const t of targets){
      const u=a.bonds[t]??0,v=b.bonds[t]??0;
      mid+=Number(v>=200)-Number(u>=200);
      near+=Number(v>=400)-Number(u>=400);
      gain+=v-u;
    }
    layers+=gain;
    if(gain>=20)positive++;
    if(gain||a.peak!==b.peak)changed++;
  }
  const safe=hard.length===0&&double>=0&&mid>=0&&near>=0;
  const value=10000*wins+6000*cap+3500*other+2500*high+900*multi+500*double+250*near+100*mid+layers;
  const better=safe&&value>0&&(wins+cap+high+double>0||positive>=2&&layers>=80);
  return {hard,wins,high,other,multi,cap,double,mid,near,layers,positive,changed,safe,value,better};
}
export function plateau(history,{patience,minValid,arms}){
  const last=history.slice(-patience);
  return last.length===patience&&last.every(d=>!d.promoted)&&
    arms.every(p=>last.reduce((s,d)=>s+d.opportunities[p],0)>=minValid);
}