// Versioned offline trial. Load with node --import ./tools/squad-pressure.mjs
// tools/squad-economy.mjs court 36 4 held. The loader also runs in the
// child workers. Only this exact pinned runner is adapted, never the engine,
// model, desktop controller or any archived file. Preserve v040 replay hashes.
import {registerHooks} from 'node:module';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const url=new URL('./squad-economy.mjs',import.meta.url).href;
const pinned='99f5801a74724e846f5e902709db617c3d4b7ba60bc9bed13df2c379b984a575';

registerHooks({load(id,ctx,next){
  const source=next(id,ctx);
  if(id!==url)return source;
  let code=Buffer.from(source.source).toString('utf8');
  assert.equal(createHash('sha256').update(code).digest('hex'),pinned);
  const use=(from,to,count=1)=>{
    assert.equal(code.split(from).length,count+1,from);
    code=code.replaceAll(from,to);
  };
  use("const paths=[","import {handReserve,handStop} from '../lib/joint-hand.mjs';\n"+
    "const paths=['lib/joint-hand.mjs','tools/squad-pressure.mjs',");
  use('assessment040/simulation','assessment041/simulation');
  use("['standard','planned','specialist']","['standard','planned','specialist','explore']");
  // Standard is the v040 desktop simulation, including early END. Planned
  // adds the full-hand reserve. Specialist also enables squad-10 at its
  // published threshold. Explore permits even low-ranked candidates while
  // applying identical legality, time and core guards in both arms.
  use("arm==='standard'?actionCost:actionReserve","arm==='standard'?actionReserve:handReserve");
  use("arm!=='standard'",'true',3);
  use("assert.notEqual(arm,'standard');","assert.ok(arms.includes(arm));");
  use("arm==='specialist'?'learned':'base'","arm==='explore'?'guarded':arm==='specialist'?'learned':'base'");
  use("if(arm!=='specialist')","if(arm!=='specialist'&&arm!=='explore')");
  use("current.exit=reason||'natural';","current.exit=reason||'natural';\n"+
    "        if(reason==='ready'&&arm!=='standard'){const h=handStop(ps,raw,left,current.reserve);if(h)current.fullHand=h;}");
  use("fresh?'fresh':'replay'","fresh===2?'held':fresh?'fresh':'replay'");
  use('first+100000+500*i','first+100000*fresh+500*i');
  use("['replay','fresh']","['replay','fresh','held']");
  use("batch==='fresh'","batch==='held'?2:Number(batch==='fresh')");
  return {...source,source:code};
}});
