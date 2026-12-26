// Adapt the immutable v040 simulator in memory without modifying its inputs.
// Baseline = v041 recruitment policy. Compare v042 with/without squad-10.
import {registerHooks} from 'node:module';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';

const url=new URL('./squad-economy.mjs',import.meta.url).href;
registerHooks({load(id,ctx,next){
  const source=next(id,ctx);
  if(id!==url)return source;
  let code=Buffer.from(source.source).toString('utf8');
  assert.equal(createHash('sha256').update(code).digest('hex'),'99f5801a74724e846f5e902709db617c3d4b7ba60bc9bed13df2c379b984a575');
  const use=(from,to,n=1)=>{
    assert.equal(code.split(from).length,n+1,from);
    code=code.replaceAll(from,to);
  };
  use('const paths=[',[
    "import {handReserve,handStop,mimicBlocked} from '../lib/joint-recruit.mjs';",
    "import {jointReserve,revisedPick,unavailable,recordReady,checkResolution} from '../lib/joint-resolution.mjs';",
    "const paths=['tools/squad-resolution.mjs','lib/joint-recruit.mjs','lib/joint-resolution.mjs','tools/desktop_candidates.mjs',"
  ].join('\n'));
  use('assessment040/simulation','assessment042/simulation');
  use("arm==='standard'?actionCost:actionReserve","arm==='standard'?handReserve:jointReserve");
  use("arm!=='standard'",'true',3);
  use("assert.notEqual(arm,'standard');","assert.ok(arms.includes(arm));");
  use("const raw=cands[best].act,","if(arm!=='standard')best=revisedPick(ps,cands,logits,best,current,left);\n"+
    "      const raw=cands[best].act,");
  use("if(candidate&&left<=current.reserve+estimate(ps,candidate))",
    "if(candidate&&(unavailable(ps,candidate)||left<=current.reserve+estimate(ps,candidate)))");
  use('const w=windowFor(ps.deployCap,',"if(mimicBlocked(ps,act))return 'ready';\n"+
    '        const w=windowFor(ps.deployCap,');
  use("current.exit=reason||'natural';","current.exit=reason||'natural';\n"+
    "        if(reason==='ready'){const h=handStop(ps,raw,left,current.reserve);if(h)current.fullHand=h;}");
  use('const value=yield* ai.strategy.prepEnd(m,ps);','const value=yield* recordReady(ai,m,ps,current);');
  use('assert.equal(r.round,index+1);','assert.equal(r.round,index+1);checkResolution(r,arm);');
  use("fresh?'fresh':'replay'","['replay','fresh','held','new'][fresh]");
  use('first+100000+500*i','first+100000*fresh+500*i');
  use("['replay','fresh']","['replay','fresh','held','new']");
  use("batch==='fresh'","['replay','fresh','held','new'].indexOf(batch)");
  use('if(fresh)assert.ok(!selection);','');
  return {...source,source:code};
}});
