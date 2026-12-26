import {run,history10,freeze} from '../lib/ten-archive.mjs';
import {sources,plans} from '../lib/ten-choice.mjs';
const replay=[99400,85208],seen=new Set(replay);
const h=history10(),jobs=[];
for(const target of ['萨尔贡','聚合','助力']){
  const key=sources[target][0];
  const score=(g,r)=>{
    const row=g.rounds[r-1];
    if(!row||row.hp<10)return 0;
    return (row.bonds[target]??0)+row.units.filter(s=>s.endsWith(key)).length*15;
  };
  for(const [r,n] of [[9,48],[7,20]]){
    const pool=[...h].filter(([s,o])=>!seen.has(s)&&score(o.baseline,r)>0)
      .sort((a,b)=>score(b[1].baseline,r)-score(a[1].baseline,r)||a[0]-b[0]).slice(0,n);
    for(const [seed,{group}] of pool){
      seen.add(seed);
      jobs.push({seed,target,r,group,plans:['base',...plans,'protect']});
    }
  }
}
freeze('selection',{replay,jobs});
await run('diagnostic',replay.map(seed=>({seed,plans:['base','protect']})));
await run('sample',jobs);