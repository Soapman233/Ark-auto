// Run with node --import ./tools/probe-court56-window.mjs tools/probe-court56.mjs window ...
// The imported hook is confined to the offline scanner. The only difference
// from 'assemble' is the time at which legal layout moves may be issued.
import {registerHooks} from 'node:module';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {pick,layout as assemble} from './probe-court56-assemble.mjs';
const scanner=new URL('./probe-court56.mjs',import.meta.url).href;
const sha=u=>createHash('sha256').update(readFileSync(new URL(u,import.meta.url))).digest('hex');
const both=sha('./probe-court56-assemble.mjs')+sha(import.meta.url);
registerHooks({load(url,ctx,next){
  const response=next(url,ctx);
  if(url!==scanner)return response;
  let code=Buffer.from(response.source).toString();
  const replace=(a,b)=>{assert.equal(code.split(a).length,2);code=code.replace(a,b);};
  replace("agentPath?hash(read(agentPath)):''",JSON.stringify(both));
  // Keep the original after-ready collection point. Only the actuation moves.
  replace("yield* ai.strategy.prepEnd(m,ps);tracer.layout(ps,m.round,left,rules.rounds[m.round].isBoss?26:12);",
      "tracer.before(ps,m.round,left,rules.rounds[m.round].isBoss?26:12);yield* ai.strategy.prepEnd(m,ps);tracer.layout(ps,m.round,left,rules.rounds[m.round].isBoss?26:12);");
  replace('function layout(ps,r,left,reserve){',`
    let pending;
    function before(ps,r,left,reserve){
      assert.ok(agent && !pending && !ps.ready && !ps._gate());
      const pre=inspectCourt(ps);
      const plan=arrangeCourt(ps,false,'凛御银灰');
      const moves=agent.layout({ps,r,left,reserve,plan,arrangeCourt,memory})||[];
      pending={pre,plan,moves,preReady:ps.ready,afterMoves:inspectCourt(ps)};
      assert.ok(!ps.ready);
    }
    function layout(ps,r,left,reserve){`);
  replace('const moves=agent?.layout?.({ps,r,left,reserve,plan,arrangeCourt,memory})||[];',
          'assert.ok(pending && ps.ready); const moves=pending.moves; const window={...pending,postReady:ps.ready}; pending=null;');
  replace('snapshots.push({r,board,hand','snapshots.push({r,window,board,hand');
  replace('return {turns,snapshots,pick,layout};','return {turns,snapshots,pick,layout,before};');
  return {...response,source:code};
}});
export {pick};
export function layout(options){
  const {ps}=options;
  const names=new Set([...ps.board.values()].filter(x=>x.kind==='chess').map(x=>ps.gd.chess(x.id).name));
  if(!['佩佩','凛御银灰','Mon3tr','阿米娅'].every(n=>names.has(n)))return [];
  return assemble(options);
}
