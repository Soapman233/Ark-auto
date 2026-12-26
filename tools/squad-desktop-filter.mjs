// Sensitivity experiment for the round-15 incident only. Isolate two known
// differences in the last round, preserving the entire prefix as the control.
// This does not reconstruct the full desktop observation or its candidate order.
import './squad-resolution.mjs';
import {registerHooks} from 'node:module';
import assert from 'node:assert/strict';

const target=new URL('./squad-economy.mjs',import.meta.url).href;
registerHooks({load(url,ctx,next){
  const out=next(url,ctx);
  if(url!==target)return out;
  let code=Buffer.from(out.source).toString();
  function replace(a,b){
    assert.equal(code.split(a).length,2,a);
    code=code.replace(a,b);
  }
  replace('const paths=[',"const paths=['tools/squad-desktop-filter.mjs',");
  replace('assessment042/simulation','assessment042/filtered');
  const before="change('yield* layoutOnly(m, ps);'";
  const choose="const { a } = choose(m, ps, phase, cands);";
  const step="const c = cands[a]; steps++; S.st.steps++;";
  const filter=[
    "if(m.round===15){",
    "  cands=cands.filter(({act})=>!['link','skipOffer'].includes(act.kind));",
    "  if(!cands.length)throw Error('Empty bridge candidate set');",
    "}",
    choose
  ].join('\n');
  const adjusted="const c = cands[a]; steps++; if(m.round!==15||phase!=='offer')S.st.steps++;";
  replace(before,'change('+JSON.stringify(choose)+','+JSON.stringify(filter)+');\n'+
    'change('+JSON.stringify(step)+','+JSON.stringify(adjusted)+');\n'+before);
  return {...out,source:code};
}});
