import { Worker, isMainThread, workerData, parentPort } from 'node:worker_threads';
import { mkdirSync, readFileSync, writeFileSync, renameSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { installedModels, startPlacement } from '../lib/models.mjs';
import { version, describe } from '../lib/study.mjs';
import { newPolicy,controller,learn,checkPolicy } from '../lib/alpha-bandit.mjs';

function persist(path,obj) {
  writeFileSync(path+'.tmp',JSON.stringify(obj,null,2));
  renameSync(path+'.tmp',path);
}
async function run({level,train,test,dir,load,start}) {
  const {simulate}=await import('../lib/sim.mjs');
  const policy=load ? checkPolicy(JSON.parse(readFileSync(load,'utf8')),level) : newPolicy(level);
  if (policy.episodes+train>128) throw Error('训练开局不足，请将每档累计训练限制在 128 局内');
  const config={level,target:'total'};
  const offset=level===20 ? 0 : 128;
  const log={version,level,previousEpisodes:policy.episodes,trainStart:12001+offset+policy.episodes,
    testStart:start+offset,training:[],baseline:[],learned:[]};
  const modelFile=join(dir,'policy-N'+level+'.json'), reportFile=join(dir,'report-N'+level+'.json');
  async function play(seed,phase) {
    const training=phase==='training';
    const ctrl=controller(policy,training);
    const row=await simulate(config,{id:'alpha_full',phase,seed},undefined,phase==='baseline'?undefined:ctrl.choose);
    if(row.modelStats.actionFailures || row.modelStats.placementFallbacks.length) throw Error('动作失败或站位回退，训练已停止');
    if(training) learn(policy,ctrl.decisions,row);
    log[phase].push({...row,decisions:ctrl.decisions});
    parentPort.postMessage({phase,level,seed,passed:row.passed,layers:row.total,hidden:row.hiddenCleared,
      net:row.modelStats.placementRequests,engine:row.rounds.length-row.modelStats.placementRequests});
    if(training) persist(modelFile,policy);
    persist(reportFile,log);
  }
  for (let i=0;i<train;i++) await play(log.trainStart+i,'training');
  const frozen=JSON.stringify(policy);
  for (let i=0;i<test;i++){
    await play(log.testStart+i,'baseline');
    await play(log.testStart+i,'learned');
  }
  if (JSON.stringify(policy)!==frozen) throw Error('评测时策略被修改');
  log.summary=Object.fromEntries(['training','baseline','learned'].map(phase=>[phase,describe(log[phase],1000)]));
  log.evaluationEngineRounds=log.learned.flatMap(r=>r.decisions).filter(d=>d.action==='engine').length;
  log.status='done';
  persist(reportFile,log);
  persist(modelFile,policy);
  parentPort.postMessage({done:true,level,summary:log.summary});
}

async function main(){
  const {values}=parseArgs({options:{level:{type:'string',default:'both'},train:{type:'string'},
    test:{type:'string',default:'4'},load:{type:'string'},start:{type:'string',default:'17001'}}});
  const levels=values.level==='both'?[20,15]:[Number(values.level)];
  const opts={load:values.load,train:Number(values.train??(values.load?0:8)),
    test:Number(values.test),start:Number(values.start)};
  if (levels.some(n=>n!==15 && n!==20) || (opts.load && levels.length!==1) ||
      !Number.isInteger(opts.train) || opts.train<(opts.load?0:1) || opts.train>128 ||
      !Number.isInteger(opts.test) || opts.test<1 || opts.test>128 ||
      !Number.isInteger(opts.start) || opts.start<17001 || opts.start>1000000000) {
    throw Error('用法 node tools/alpha-rl.mjs [--level 15|20|both] [--train 1..128] [--test 1..128] [--start 17001]，评估已有策略时指定单一规程和 --load 文件路径');
  }
  if (!installedModels().includes('alpha_full')) throw Error('请先安装 AlphaArk 双模型');
  const dir=fileURLToPath(new URL('../runs/alpha-rl/'+Date.now()+'/',import.meta.url));
  mkdirSync(dir,{recursive:true});
  console.log(dir);
  const service=startPlacement(),workers=[];
  try {
    const placementPort=await service.ready;
    await Promise.all(levels.map(level=>new Promise((resolve,reject)=>{
      const w=new Worker(new URL(import.meta.url),{workerData:{...opts,level,dir,placementPort,version}});
      workers.push(w);
      let timer,done=false;
      function arm(){
        clearTimeout(timer);
        timer=setTimeout(()=>reject(Error('对局超过 3 分钟')),180000);
        timer.unref();
      }
      arm();
      w.on('message',m=>{
        arm();
        if(m.done){
          console.log('N'+level);console.table(m.summary);done=true;resolve();
        } else console.log('N'+level,m.phase,m.seed,m.passed,m.layers,m.hidden?'hidden':'-',m.net+' net',m.engine+' engine');
      });
      w.on('error',reject);
      w.on('exit',()=>{
        clearTimeout(timer);
        if(!done) reject(Error('训练进程提前退出'));
      });
    })));
  } finally {
    await Promise.all(workers.map(w=>w.terminate()));
    service.close();
  }
}
if (isMainThread) await main();
else await run(workerData);
