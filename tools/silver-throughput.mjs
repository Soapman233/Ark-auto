import assert from 'node:assert/strict';
import {channel} from 'node:diagnostics_channel';
import {execFile} from 'node:child_process';
import {isDeepStrictEqual,promisify} from 'node:util';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {runBatch,config} from '../lib/alpha-batch.mjs';
import {version} from '../lib/study.mjs';

const root=new URL('../runs/bond-training/',import.meta.url);
const tempo=JSON.parse(readFileSync(new URL('court-04/holdout/config.json',root),'utf8')).tempo;
const seeds=[61335,61249,76162,78561,80512,80595,82790,82794],workers=8;
const modes=[['cpu',1],['cuda',8],['cpu',8]];
const file=new URL('court-06/throughput.json',root);
const entry=new URL('silver-conditional.mjs',import.meta.url);
const options={court:true,includeOffers:true,tempo,retain:true,control:true};
const smi=async fields=>(await promisify(execFile)('nvidia-smi',[fields,'--format=csv,noheader'],{windowsHide:true})).stdout.trim();
async function servicePid(launcherPid,port){
  // On Windows venv launches a second Python process that owns the socket.
  if(process.platform!=='win32')return launcherPid;
  const {stdout}=await promisify(execFile)('netstat',['-ano','-p','tcp'],{windowsHide:true});
  const listener=stdout.trim().split(/\r?\n/).map(line=>line.trim().split(/\s+/))
    .find(parts=>parts[1]==='127.0.0.1:'+port&&parts[2]==='0.0.0.0:0');
  return Number(listener?.at(-1));
}
const result={version,config,seeds,workers,control:true,includesStartup:true,device:await smi('--query-gpu=name,driver_version'),runs:[]};
const ms=x=>Math.round(x*100)/100;
let reference;
async function bench(device,batch){
  process.env.ARK_PLACEMENT_DEVICE=device;
  process.env.ARK_PLACEMENT_BATCH=String(batch);
  const records=new Map(),out={device,batch};
  let evidence,timer,live=false;
  // Observe the existing service without changing its lifecycle or any model.
  const monitor=({process:child})=>child.once('spawn',()=>{
    if(!child.spawnargs.some(a=>a.endsWith('placement.py')))return;
    let log='';
    child.stdout.on('data',chunk=>{
      log+=chunk;
      const port=log.match(/ARK_PORT (\d+)/)?.[1];
      if(!port||live)return;
      live=true;
      out.startupMs=ms(performance.now()-begin);
      out.service=log.match(/dev \w+ threads \d+ max-batch \d+/)?.[0];
      out.launcherPid=child.pid;
      evidence=servicePid(child.pid,port).then(async pid=>{
        out.servicePid=pid;
        const pids=await smi('--query-compute-apps=pid');
        out.placementPidOnGpu=pids.split(/\s+/).includes(String(pid));
      }).catch(err=>{out.monitorError=err.message;});
      // Last sample can precede shutdown by one request, so authoritative
      // request and fallback counts are summed from the finished games.
      timer=setInterval(async()=>{
        try{
          const stats=await (await fetch('http://127.0.0.1:'+port+'/stats',{signal:AbortSignal.timeout(1500)})).json();
          if(stats.requests>(out.sample?.requests??0))out.sample={requests:stats.requests,batches:stats.batches,
            meanBatch:ms(stats.batch_states/stats.batches),fallback:stats.fallback};
        }catch{/* The server exits as soon as every worker finishes. */}
      },250);
    });
  });
  const ch=channel('child_process');
  ch.subscribe(monitor);
  const begin=performance.now();
  try{
    await runBatch(entry,seeds,workers,p=>records.set(p.seed,p),options);
    out.elapsedMs=ms(performance.now()-begin);
  }finally{ch.unsubscribe(monitor);clearInterval(timer);}
  await evidence;
  assert.equal(records.size,seeds.length);
  assert.equal(out.service,'dev '+device+' threads 1 max-batch '+batch);
  assert.ok(out.servicePid,out.monitorError??'未确认站位服务进程');
  assert.equal(out.placementPidOnGpu,device==='cuda','站位进程与显卡记录不一致');
  out.gamesPerSecond=ms(seeds.length*1000/out.elapsedMs);
  out.results=seeds.map(seed=>{
    const p=records.get(seed),q=reference?.get(seed)??p;
    const g=p.alternative,r=q.alternative;
    assert.equal(p.changed,false);
    return {seed,win:g.win,hidden:g.hiddenCleared,total:g.total,skill:g.rounds.at(-1).bonds.灵巧??0,
      rounds:g.rounds.length,requests:g.modelStats.placementRequests,fallbacks:g.modelStats.placementFallbacks.length,
      firstRoundDiff:g.rounds.findIndex((row,i)=>!isDeepStrictEqual(row,r.rounds[i]))+1||null,
      actionFailures:g.modelStats.actionFailures,identical:isDeepStrictEqual(p,q),
      sameRounds:isDeepStrictEqual(g.rounds,r.rounds),sameGains:isDeepStrictEqual(g.gains,r.gains),
      sameActions:isDeepStrictEqual(p.actions,q.actions),sameCourt:isDeepStrictEqual(g.court,r.court)};
  });
  reference??=records;
  for(const key of ['requests','fallbacks','actionFailures','identical'])out[key]=out.results.reduce((n,r)=>n+Number(r[key]),0);
  out.relativeToCpu1=ms((result.runs[0]?.elapsedMs??out.elapsedMs)/out.elapsedMs);
  result.runs.push(out);
  mkdirSync(new URL('.',file),{recursive:true});
  writeFileSync(file,JSON.stringify(result,null,2));
  console.log(device,batch,out.elapsedMs,out.startupMs,out.placementPidOnGpu,out.identical,out.requests,out.fallbacks,out.sample);
}
for(const mode of modes)await bench(...mode);
