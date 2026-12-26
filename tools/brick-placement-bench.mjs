// Isolated benchmark. No training stores, queues, weights or selectors are updated.
import assert from 'node:assert/strict';
import {mkdirSync,writeFileSync} from 'node:fs';
import {freemem} from 'node:os';
import {fileURLToPath} from 'node:url';
import {isDeepStrictEqual as same} from 'node:util';
import {runPool} from '../lib/seven-pool.mjs';
import {startPlacement} from '../lib/models.mjs';
import {tempo} from '../lib/silver-archive.mjs';
import {version} from '../lib/study.mjs';

const workers=4,services=1,batch=1;
const seeds=Array.from({length:8},(_,i)=>83101+i);
const entry=new URL('./silver-conditional.mjs',import.meta.url);
const options={court:true,includeOffers:true,retain:true,tempo,control:true};
const startTime=new Date().toISOString();
const path=new URL('../runs/webtrain/benchmarks/placement-'+startTime.replaceAll(':','-')+'.json',import.meta.url);
const free=()=>freemem()/2**30;
const rate=(n,ms)=>60000*n/ms;
async function benchmark(device){
  const freeGiB=free();
  if(freeGiB<5)throw Error('空闲内存不足 5 GiB，暂停测速。');
  process.env.ARK_PLACEMENT_DEVICE=device;
  process.env.ARK_PLACEMENT_BATCH=String(batch);
  const games=[],arrivalsMs=[];
  const start=performance.now();
  const stats=await runPool(entry,seeds,workers,(result,i)=>{
    const g=result.alternative;
    assert.equal(g.seed,seeds[i]);
    assert.equal(g.actual,'复奏');
    assert.equal(g.modelStats.modeId,'mode_single_20');
    assert.equal(g.modelStats.version,'0.3.1');
    assert.equal(g.modelStats.placement,'0.2.0');
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    assert.ok(g.modelStats.placementRequests>0);
    games[i]=g;
    arrivalsMs.push(Math.round(performance.now()-start));
  },options,{fast:false,services},{startService:startPlacement});
  const elapsedMs=Math.round(performance.now()-start);
  assert.equal(stats.completed,seeds.length);
  const summary={device,freeGiB,elapsedMs,stats,arrivalsMs,gamesPerMinute:rate(games.length,elapsedMs),
    excludingServiceStartupPerMinute:rate(games.length,elapsedMs-stats.startupMs),
    requests:games.reduce((n,g)=>n+g.modelStats.placementRequests,0),
    results:games.map(g=>({seed:g.seed,win:g.win,hidden:g.hiddenCleared,total:g.total,final:g.rounds.at(-1).bonds}))};
  console.log(device,JSON.stringify({...summary,results:undefined}));
  return {games,summary};
}
const cpu=await benchmark('cpu');
const gpu=await benchmark('cuda');
const checks=cpu.games.map((g,i)=>{
  const other=gpu.games[i];
  const fields=[...new Set([...Object.keys(g),...Object.keys(other)])].filter(k=>!same(g[k],other[k]));
  const firstDiff=key=>{
    const a=g[key],b=other[key];
    for(let j=0;j<Math.max(a.length,b.length);j++)if(!same(a[j],b[j]))return j+1;
    return null;
  };
  return {seed:g.seed,identical:same(g,other),fields,firstRound:firstDiff('rounds'),firstCourt:firstDiff('court'),
    finalBonds:same(g.rounds.at(-1).bonds,other.rounds.at(-1).bonds),
    sameClear:g.win===other.win&&g.hiddenCleared===other.hiddenCleared};
});
const report={startTime,version,workers,services,batch,seeds,control:true,fast:false,
  note:'后台正式训练并行运行。CPU 和 CUDA 各一批，顺序执行，耗时受系统负载和服务预热影响。',
  cpu:cpu.summary,cuda:gpu.summary,checks,identical:checks.filter(q=>q.identical).length,
  speedup:cpu.summary.elapsedMs/gpu.summary.elapsedMs};
mkdirSync(new URL('.',path),{recursive:true});
writeFileSync(path,JSON.stringify(report,null,2)+'\n',{flag:'wx'});
console.log(fileURLToPath(path),JSON.stringify({identical:report.identical,speedup:report.speedup,checks}));
