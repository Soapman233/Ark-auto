// Narrow the full-hand rule to recruitment. Resimulate all openings that
// could touch this change; reuse untouched complete traces with provenance.
// The broad control is pinned separately, including its exact source hashes.
import './squad-pressure.mjs';
import {registerHooks} from 'node:module';
import assert from 'node:assert/strict';
const url=new URL('./squad-economy.mjs',import.meta.url).href;
registerHooks({load(id,ctx,next){
  const source=next(id,ctx);
  if(id!==url)return source;
  let code=Buffer.from(source.source).toString('utf8');
  function use(a,b){
    assert.equal(code.split(a).length,2,a);
    code=code.replace(a,b);
  }
  use("import {handReserve,handStop} from '../lib/joint-hand.mjs'",
    "import {handReserve,handStop,mimicBlocked,retest} from '../lib/joint-recruit.mjs'");
  use("const paths=[","const paths=['lib/joint-recruit.mjs','tools/squad-recruit.mjs',");
  use("export const runDir=join(root,'runs/desktop/assessment041/simulation'",
    "export const runDir=join(root,'runs/desktop/assessment041/recruit'");
  use('const w=windowFor(ps.deployCap,', "if(arm!=='standard'&&mimicBlocked(ps,act))return 'ready';\n"+
    '        const w=windowFor(ps.deployCap,');
  use('if(candidate&&left<=current.reserve+estimate(ps,candidate))',
    'if(candidate&&(mimicBlocked(ps,candidate)||left<=current.reserve+estimate(ps,candidate)))');
  use('const selection=process.env.ECONOMY_REPLAY_SEEDS?.split(\',\').map(Number);',
    "const broad=join(root,'runs/desktop/assessment041/simulation/951c1ae9dbbb',fresh===2?'held':fresh?'fresh':'replay',style);\n"+
    "  const originals=load(join(broad,'summary-'+size+'.json'));\n"+
    "  const allSeeds=originals.seeds;assert.equal(allSeeds.length,size);\n"+
    "  for(const [file,hash] of Object.entries(originals.signature))assert.equal(signature[file],hash);\n"+
    "  const selection=Array.from({length:size},(_,i)=>{\n"+
    "    const seed=fresh?first+100000*fresh+500*i:allSeeds[i];\n"+
    "    const row=load(join(broad,seed+'.json'));assert.equal(row.seed,allSeeds[i]);\n"+
    "    return retest(row)?seed:null;}).filter(Boolean);");
  use('if(fresh)assert.ok(!selection);','if(!n){console.log("no reachable change");return;}');
  use('Number.isInteger(n)&&n>=1','Number.isInteger(n)&&n>=0');
  return {...source,source:code};
}});
