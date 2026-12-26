import {record} from './eleven-metrics.mjs';
import {stackLevel} from '../web/bond-levels.js';
// Two-sided exact McNemar test conditional on the number of discordant pairs.
export function pairedTest(rows,metric){
  const gained=[],lost=[];
  for(const r of rows){
    const a=!!metric(r.base),b=!!metric(r.chosen);
    if(a!==b)(b?gained:lost).push(r.seed);
  }
  const n=gained.length+lost.length;
  let v=2**(-n),tail=v;
  for(let i=1;i<=Math.min(gained.length,lost.length);i++){
    v*=(n-i+1)/i;
    tail+=v;
  }
  return {gained,lost,exact:Math.min(1,2*tail)};
}
export function duel(rows){
  const comparisons={
    main:o=>o.win,clear:o=>o.hidden,high:o=>o.hidden&&o.high.length,
    other:o=>o.hidden&&o.otherHigh>0,multi:o=>o.hidden&&o.high.length>=2,
    cap:o=>o.hidden&&o.peak===999,court:o=>o.hidden&&o.effective&&o.skill===999
  };
  const outcomes=record(rows);
  const tests=Object.fromEntries(Object.entries(comparisons).map(([k,f])=>[k,pairedTest(rows,f)]));
  const kinds=new Set(rows.flatMap(r=>[...Object.keys(r.base.bonds),...Object.keys(r.chosen.bonds)]));
  const bonds={};
  for(const t of kinds){
    const get=o=>o.hidden&&stackLevel(t,o.bonds[t])?o.bonds[t]:0;
    const levels=k=>{
      const a=rows.map(r=>get(r[k]));
      return {high:a.filter(n=>n>500).length,mid:a.filter(n=>n>=200).length,
        near:a.filter(n=>n>=400).length,max:Math.max(0,...a),sum:a.reduce((s,v)=>s+v,0)};
    };
    const base=levels('base'),chosen=levels('chosen');
    if(base.max||chosen.max)bonds[t]={base,chosen};
  }
  const paired=rows.filter(r=>r.base.hidden&&r.chosen.hidden);
  const difference=k=>{
    const a=paired.map(r=>r.chosen[k]-r.base[k]);
    return {better:a.filter(x=>x>0).length,worse:a.filter(x=>x<0).length,equal:a.filter(x=>x===0).length,
      meanDelta:paired.length?a.reduce((s,v)=>s+v,0)/paired.length:null};
  };
  return {...outcomes,tests,bonds,both:paired.length,peak:difference('peak'),total:difference('total')};
}
