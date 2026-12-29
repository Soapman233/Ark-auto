// Offline only. Decide once per game, before a proposed sale. No future frames.
import {deepStrictEqual,ok} from 'node:assert/strict';

export function decideRetention(model,roster,guard,left,reserve){
  ok(model?.offline===true&&model.deployable===false&&model.canClick===false&&model.deviceInputs===0);
  deepStrictEqual(model.features,['round','funds','vacancies','spareSeconds','life','sellingNewMember','kjerag']);
  deepStrictEqual(model.targets,['win','hidden','alive','formed']);
  deepStrictEqual(model.arms,['original','end','alternative']);
  const {cap,deploy,funds,lp}=roster,{origin,target,bond,round}=guard;
  ok(roster.style==='xiexu'&&['kjeragShip','siracusaShip'].includes(bond)&&roster.active.includes(bond));
  ok([cap,deploy,round,origin,target].every(x=>Number.isSafeInteger(x)&&x>0)&&round<=10&&deploy<=cap);
  ok([left,reserve,lp,funds].every(Number.isFinite)&&left>reserve&&reserve>0&&funds>=0);
  const x=[round/10,Math.min(funds,12)/12,(cap-deploy)/4,(left-reserve)/75,
           lp/24,+(origin===target),+(bond==='kjeragShip')];
  const {intercept,coefficient}=model;
  ok(coefficient.length===x.length&&[intercept,...coefficient].every(a=>
    Array.isArray(a)&&a.length===8&&a.every(Number.isFinite)));
  const y=intercept.map((bias,k)=>x.reduce((s,v,j)=>s+v*coefficient[j][k],bias));
  ok(y.every(Number.isFinite));
  let choice=0,score=0;
  for(let index=1;index<=2;index++){
    const [win,hidden,alive,formed]=y.slice(4*(index-1));
    const total=win+.25*hidden+.5*alive+.25*formed;
    if(win>0&&alive>=0&&total>score){choice=index;score=total;}
  }
  return choice;
}
