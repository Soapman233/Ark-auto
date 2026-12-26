import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {fileURLToPath} from 'node:url';
import {storage} from '../lib/webtrain-storage.mjs';
import {get,options8} from '../lib/eight-archive.mjs';
import {startEconomy} from '../lib/brick-gpu.mjs';
import {sampleQueue} from '../lib/webtrain-queue.mjs';

const root=fileURLToPath(new URL('../runs/webtrain/',import.meta.url));
const home=storage(root),store=storage(root+'/special-brick');
const n=Number(process.argv[2]??24),workers=8,services=2;
assert.ok(Number.isInteger(n)&&n>=1&&n<=128);
const parent=store.read('parent'),list=store.read('cycles/15/train/jobs');
const jobs=Array.from({length:n},(_,i)=>list[Math.floor(i*list.length/n)]);
const entry=new URL('silver-conditional.mjs',import.meta.url);
const common=options8(get('policy'));
const release=home.lock();
process.env.ARK_PLACEMENT_DEVICE='cpu';process.env.ARK_PLACEMENT_BATCH='1';
const time=Date.now(),report={time,workers,services,seeds:jobs.map(j=>j.seed)};
const ref=new Map();
try{
  for(const device of ['cuda','cpu']){
    const begin=performance.now(),gpu=device==='cuda'?startEconomy(workers):null;
    const out=report[device]={games:0,calls:0,cpuChecks:0,waitMs:0,mismatches:[]};
    try{
      if(gpu)await gpu.ready;
      const options={...common,brick:{parent,models:null,benchmark:true},brickGpu:gpu?.options};
      const work=sampleQueue(entry,jobs,workers,row=>{
        const {cache,gpu:stats,...data}=row;
        out.games+=row.games;
        if(stats){
          out.calls+=stats.calls;out.cpuChecks+=stats.fallbacks;out.waitMs+=stats.waitMs;
          ref.set(row.seed,data);
        }else{
          const q=ref.get(row.seed);
          if(!isDeepStrictEqual(q,data))out.mismatches.push({seed:row.seed,
            fields:Object.keys(data).filter(k=>!isDeepStrictEqual(q[k],data[k])),
            firstDiff:data.audit.map((g,i)=>g.actions.findIndex((a,j)=>!isDeepStrictEqual(q.audit[i]?.actions[j],a)))});
        }
      },options,{services,fast:true});
      const stats=gpu?await Promise.race([work,gpu.failure]):await work;
      out.ms=Math.round(performance.now()-begin);
      out.throughput=60000*out.games/out.ms;
      out.placementStartMs=stats.startupMs;
      if(gpu)out.broker=gpu.stats;
      assert.equal(stats.completed,n);
      console.log(device,out);
    }finally{gpu?.close();}
  }
  report.speedup=report.cpu.ms/report.cuda.ms;
  report.passed=report.cuda.broker.calls>0&&report.cpu.mismatches.length===0&&report.speedup>1;
  const path='benchmarks/brick-econ-'+time;
  home.freeze(path,report);
  console.log(path,'speedup',report.speedup,'matched',n-report.cpu.mismatches.length,'/',n);
}finally{release();}
