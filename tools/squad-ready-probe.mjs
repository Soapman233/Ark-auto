// Observe the actual return value of the engine's Ready operation for the
// two held openings with an admission or receipt problem. Do not modify it.
import './squad-pressure.mjs';
import {registerHooks} from 'node:module';
import assert from 'node:assert/strict';
const runner=new URL('./squad-economy.mjs',import.meta.url).href;
registerHooks({load(url,ctx,next){
  const r=next(url,ctx);
  if(url!==runner)return r;
  let code=Buffer.from(r.source).toString();
  const replace=(a,b)=>{assert.equal(code.split(a).length,2);code=code.replace(a,b);};
  replace("const paths=[","const paths=['tools/squad-ready-probe.mjs',");
  replace('assessment041/simulation','assessment041/ready-probe');
  replace("const selection=process.env.ECONOMY_REPLAY_SEEDS?.split(',').map(Number);","const selection=[286504500,286513500];");
  replace('if(fresh)assert.ok(!selection);',"assert.equal(fresh,2);assert.equal(style,'court');");
  replace('const value=yield* ai.strategy.prepEnd(m,ps);',
    'const original=ps.setReady;const declared=Object.hasOwn(ps,"setReady");'+
    'ps.setReady=function(on){'+
    'const head={on,phase:m.phase,alive:ps.alive,blocked:ps.tempBlocksReady,choice:!!ps.personalChoice,'+
    'drafts:ps.commandDrafts?.length,offers:ps.offers?.length};'+
    'const result=original.call(this,on);(current.readyProbe??=[]).push({...head,result});return result;};'+
    'let value;try{value=yield* ai.strategy.prepEnd(m,ps);}finally{if(declared)ps.setReady=original;else delete ps.setReady;}');
  return {...r,source:code};
}});
