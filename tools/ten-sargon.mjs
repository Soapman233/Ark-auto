import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {sargonOpenings,openingAvailability} from '../lib/silver-openings.mjs';
import {history10,run,verify,get,put,freeze,has} from '../lib/ten-archive.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {summary10} from '../lib/ten-metrics.mjs';

const past=history10();
const replay=[...past].filter(([,v])=>(v.baseline.rounds[11]?.bonds.萨尔贡??0)>=180).map(([s])=>s);
const excluded=new Set([...past.keys(),...get('holdout/config').jobs.map(j=>j.seed)]);
const test=has('sargon/groups')?get('sargon/groups').test:await sargonOpenings(110101,320);
assert.equal(replay.length,28);
assert.equal(test.length,320);
assert.ok(test.every(s=>!excluded.has(s)));
freeze('sargon/groups',{replay,test});
const pools=new Map((await openingAvailability([...test,...replay])).map(o=>[o.seed,o]));
for(const s of test){
  const {bans,unavailable}=pools.get(s);
  assert.ok(bans.includes('精准')&&unavailable.includes('莱塔尼亚')&&!unavailable.includes('萨尔贡'));
}
for(const [group,ids] of Object.entries({replay,test})){
  const dir='sargon/'+group;
  const jobs=ids.map(seed=>({seed,sargon:true,plans:['base','protect']}));
  await run(dir,jobs);
  const rows=jobs.map(j=>{
    const pair=get(dir+'/'+j.seed);
    verify(j,pair,null);
    const {base,protect}=pair.results,q=protect??base;
    assert.deepEqual(base.alternative.bans,q.alternative.bans);
    const {bans,unavailable}=pools.get(j.seed);
    assert.deepEqual(bans,base.alternative.bans);
    return {seed:j.seed,bans,unavailable,plan:protect?'protect':null,
      state:base.points.ten.protect?.state??null,
      trajectory:!isDeepStrictEqual(base.alternative.rounds,q.alternative.rounds),
      base:outcome8(base.alternative),chosen:outcome8(q.alternative)};
  });
  const summary=summary10(rows);
  put(dir+'/summary',{...summary,rows});
  for(const k of ['base','chosen']){
    const x=summary[k];
    console.log(group,k,x.games,x.hidden,x.doubleHigh,x.multi,x.rare.萨尔贡);
  }
  console.log('selected',summary.selected,'changed',summary.changed,'regressed',summary.regressions);
}