// node tools/field-rl.mjs [--train 18] [--eval 6] [--workers 3] [--base alpha_full|alpha_econ|rules]
import {parseArgs} from 'node:util';
import {Worker} from 'node:worker_threads';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {mkdirSync,readFileSync,renameSync,writeFileSync} from 'node:fs';
import {version,describe} from '../lib/study.mjs';
import {startPlacement,installedModels} from '../lib/models.mjs';
import {gamma,supported,learn,openingPlan,openings,promote,fieldAdvice} from '../lib/field-q.mjs';

const {values}=parseArgs({options:{
  ...Object.fromEntries(['train','eval','workers','base','seed','report'].map(k=>[k,{type:'string'}])),
  advice:{type:'boolean'},candidate:{type:'boolean'},stdin:{type:'boolean'},verify:{type:'boolean'}
}});
// Web runs write both phases, including their own latest.json, under one isolated seed directory.
const trial=process.env.ARK_FIELD_RL_TRIAL;
if(trial && !/^[1-9]\d{0,9}$/.test(trial)) throw Error('网页训练编号无效');
const dir=fileURLToPath(new URL('../.runtime/experiments/field-rl/'+(trial?'web-trials/'+trial+'/':''),import.meta.url));
// node tools/field-rl.mjs --advice [--report <run>] [--candidate]
// For later rounds pipe a JSON object containing {round,hp,shop} plus available
// action flags canUpgrade, canBuyDuplicate, canTransform with --advice --stdin.
function loadPolicy(){
  const report=values.report??'latest';
  if(!/^(latest|[0-9]{13})$/.test(report)) throw Error('训练记录编号无效');
  const saved=JSON.parse(readFileSync(join(dir,report+'.json'),'utf8'));
  if(saved.version!==version) throw Error('策略与引擎版本不一致');
  fieldAdvice(saved,{round:1,hp:24,shop:1});
  return saved;
}
if(values.advice){
  const saved=loadPolicy();
  const state=values.stdin?readFileSync(0,'utf8').trim():'';
  if(values.stdin&&!state) throw Error('缺少 JSON 观测值');
  const advice=fieldAdvice(saved,state?JSON.parse(state):{round:1,hp:24,shop:1},{candidate:values.candidate});
  console.log(JSON.stringify(advice,null,2));
  process.exit(0);
}
if(values.candidate||values.stdin||(values.report&&!values.verify)) throw Error('读取历史建议时请加 --advice');
function number(v,a,b){
  const n=Number(v);
  if(!Number.isSafeInteger(n)||n<a||n>b) throw Error('参数超出范围 '+a+'–'+b);
  return n;
}
// --verify --report <run> --seed <new first evaluation seed> --eval 16
// No training or selection during verification, and no overwrite of latest.json.
if(values.verify&&(!values.seed||values.train||values.base)) throw Error('独立复验需要指定新起始种子，不可修改模型或训练规模');
const frozen=values.verify?loadPolicy():null;
const size=frozen?0:number(values.train??18,6,5000), count=number(values.eval??6,1,256);
const workers=number(values.workers??3,1,4), seed=number(values.seed??271001,1,1900000000);
if(frozen&&[...frozen.train,...frozen.before].some(r=>r.seed>=seed&&r.seed<seed+count)) throw Error('复验种子与原训练或选型重叠');
const base=frozen?.base??values.base??'alpha_full';
if(base!=='rules'&&!installedModels().includes(base)) throw Error('请安装模型或指定 --base rules');
mkdirSync(dir,{recursive:true});
const run=String(Date.now());
const q=frozen?.q??{},train=[],before=[],after=[];
const result={run,version,format:'field-q-v2',source:'N15-001',modeId:'mode_single_15',stage:'act3autochess_m05',boss:'boss_13',
  band:'band_mess',factions:['TIMES','REFLECTION'],base,seed,evalSeed:frozen?seed:seed+10000,workers,
  trainTarget:size,evalTarget:count,algorithm:'Tabular Q-learning, reverse episode sweep',gamma,
  reward:'round passed +1, LP loss -0.15/point, active layer delta /100 (capped at 1500), main win +50 or loss -10, hidden win +8, 1000-layer win +6',
  q,train,before,after,updates:0,totalAbsoluteUpdate:0,status:'training'};
if(frozen) Object.assign(result,{format:'field-q-verification',sourceRun:frozen.run});
function save(name,value){
  const target=join(dir,name+'.json');
  writeFileSync(target+'.tmp',JSON.stringify(value));
  renameSync(target+'.tmp',target);
}
function summarize(rows){
  return {...describe(rows,1000),maxPassed:Math.max(...rows.map(r=>r.passed)),
    bestObservedLayers:Math.max(...rows.map(r=>r.layers)),reward:rows.reduce((s,r)=>s+r.reward,0)/rows.length};
}
function execute(worker,job){
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>finish(Error('单局运行超时')),180000);
    function finish(err,row){
      clearTimeout(timer);
      worker.off('message',done);
      worker.off('error',finish);
      worker.off('exit',exited);
      if(err) reject(err); else resolve(row);
    }
    const done=m=>finish(m.error?Error(m.error):null,m.row);
    const exited=code=>finish(Error('模拟进程退出 '+code));
    worker.once('message',done);
    worker.once('exit',exited);
    worker.once('error',finish);
    worker.postMessage(job);
  });
}
const pool=[];
const placement=base==='alpha_full'?startPlacement():null;
try{
  const port=await placement?.ready;
  for(let i=0;i<workers;i++){
    pool.push(new Worker(new URL('../lib/field-episode.mjs',import.meta.url),{workerData:{version,base,port}}));
  }
  // Every worker sees the same frozen table at the beginning of a batch.
  // Apply returned episodes in seed order regardless of worker completion time.
  for(let i=0;i<size;i+=workers){
    const rows=await Promise.all(pool.slice(0,size-i).map((w,j)=>execute(w,{
      seed:seed+i+j,q,epsilon:.35-.25*(i+j)/size,opening:i+j<18?openings[(i+j)%openings.length]:undefined
    })));
    for(const row of rows){
      result.totalAbsoluteUpdate+=learn(q,row.steps);
      result.updates+=row.steps.length;
      train.push(row);
      console.log('train',row.seed,row.steps[0].action,row.passed,row.layers,row.win?'win':'loss',row.reward.toFixed(2));
    }
    save(run,result);
  }
  const action=supported(q,'opening',openings);
  result.opening={action,plan:openingPlan(action)};
  result.status='evaluation';
  save(run,result);
  console.log('Frozen opening',result.opening);
  // Evaluate both policies on exactly the same held-out waves and seeds, without updating either.
  const jobs=[];
  for(let i=0;i<count;i++){
    const s=result.evalSeed+i;
    jobs.push({q:{},seed:s,epsilon:0},{q,seed:s,epsilon:0});
  }
  for(let i=0;i<jobs.length;i+=workers){
    const rows=await Promise.all(jobs.slice(i,i+workers).map((job,j)=>execute(pool[j],job)));
    for(const [j,row] of rows.entries()) ((i+j)%2?after:before).push(row);
    save(run,result);
  }
  result.summary={...(train.length?{train:summarize(train)}:{}),before:summarize(before),after:summarize(after)};
  const delta=after.map((row,i)=>row.layers-before[i].layers);
  result.pairedLayers={higher:delta.filter(n=>n>0).length,same:delta.filter(n=>n===0).length,
    lower:delta.filter(n=>n<0).length,meanDelta:delta.reduce((a,b)=>a+b,0)/count};
  result.selected=frozen?frozen.selected:promote(result.summary.before,result.summary.after)?'after':'before';
  const selectedAction=result.selected==='after'?action:openings[0];
  result.recommendation={action:selectedAction,plan:openingPlan(selectedAction)};
  result.status='done';
  save(run,result);
  if(!frozen) save('latest',result);
  console.table(result.summary);
  console.log(result.pairedLayers);
  console.log(frozen?'复验保留原始选型':'比较结论',result.selected,result.recommendation.action);
  console.log('updates',result.updates,'absolute change',result.totalAbsoluteUpdate,'file',join(dir,run+'.json'));
}finally{
  await Promise.all(pool.map(w=>w.terminate()));
  placement?.close();
}
