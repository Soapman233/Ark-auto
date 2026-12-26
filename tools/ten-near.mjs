// Post-hoc failure analysis only. Do not feed the oracle choice to the test policy.
import {get,put,history10,run,verify} from '../lib/ten-archive.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {names,trainable} from '../lib/ten-choice.mjs';
import {retained} from '../lib/ten-metrics.mjs';

const games=new Map([...history10()].map(([s,g])=>[s,outcome8(g.baseline)]));
for(const row of [...Object.values(get('report-data').groups).flat(),...get('sargon/test/summary').rows])
  games.set(row.seed,row.base);
const jobs=[];
for(const [seed,o] of games){
  const target=names.find(n=>o.hidden&&o.bonds[n]>=400&&o.bonds[n]<=500);
  if(target)jobs.push({seed,target,extended:true,plans:['base',...trainable,'protect']});
}
await run('near',jobs);
const records=jobs.map(j=>{
  const pair=get('near/'+j.seed);
  verify(j,pair,null);
  const base=outcome8(pair.results.base.alternative);
  const alternatives=Object.entries(pair.results).map(([plan,v])=>{
    const chosen=outcome8(v.alternative);
    return {plan,decision:v.points.ten[plan]?.state.target??null,layers:chosen.bonds[j.target]??0,
      hidden:chosen.hidden,high:chosen.high,retained:retained({base,chosen})};
  });
  const best=alternatives.filter(a=>a.hidden&&a.retained).sort((a,b)=>b.layers-a.layers)[0]??null;
  return {seed:j.seed,target:j.target,original:games.get(j.seed).bonds[j.target],layers:base.bonds[j.target]??0,
    best,alternatives};
});
put('near/summary',{postHoc:true,records});
for(const r of records)console.log(r.seed,r.target,r.original,r.layers,r.best?.plan,r.best?.layers);