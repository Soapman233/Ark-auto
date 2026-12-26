import {execFile} from 'node:child_process';
import {existsSync,mkdirSync,readFileSync,readdirSync,renameSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {promisify} from 'node:util';
import {describe,version} from './study.mjs';
import {promote} from './field-q.mjs';

const execute=promisify(execFile);
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const limits={train:[6,128,36],eval:[1,64,12],verify:[1,64,16]};
export function trainingConfig(input){
  if(!input || typeof input!=='object' || Array.isArray(input) ||
     Object.keys(input).some(key=>!Object.hasOwn(limits,key))) throw Error('训练只接受训练、选型和验证规模');
  const config={};
  for(const [key,[min,max,initial]] of Object.entries(limits)){
    const n=Object.hasOwn(input,key)?input[key]:initial;
    if(!Number.isSafeInteger(n)||n<min||n>max) throw Error(key+' 需要填写 '+min+' 至 '+max+' 的整数');
    config[key]=n;
  }
  return config;
}

// Do not rely on an earlier selection verdict or stale summary for the holdout.
export function evaluateTrial(train,check,{seed,config}){
  const same=(rows,start,n)=>rows.length===n && rows.every((r,i)=>r.seed===start+i);
  const paired=(r,start,n)=>r?.status==='done' && r.version===version && r.base==='alpha_full' &&
    r.evalSeed===start && same(r.before,start,n) && same(r.after,start,n);
  if(train.format!=='field-q-v2'||!same(train.train,seed,config.train)||!train.updates||
     !paired(train,seed+10000,config.eval)||!paired(check,seed+20000,config.verify)||
     check.format!=='field-q-verification'||check.sourceRun!==train.run||check.updates!==0||
     check.selected!==train.selected||JSON.stringify(check.q)!==JSON.stringify(train.q))
    throw Error('验证记录不完整，或种子与冻结策略未通过核对');
  const pair=r=>({before:describe(r.before,1000),after:describe(r.after,1000)});
  const selection=pair(train), holdout=pair(check);
  const clean=[...train.train,...train.before,...train.after,...check.before,...check.after]
    .every(row=>row.actionFailures===0&&row.placementFallbacks===0);
  const selected=train.selected==='after'&&promote(selection.before,selection.after);
  const verified=promote(holdout.before,holdout.after);
  const warning=!clean?'记录中有未执行的动作或站位回退，请检查对局记录。':
    !selected?'学习策略未通过选型，继续沿用原策略。':
    !verified?'学习策略未通过独立验证，继续沿用原策略。':'';
  return {run:train.run,verification:check.run,updates:train.updates,selection,holdout,warning};
}

function trialIds(storage){
  return existsSync(storage)?readdirSync(storage).filter(n=>/^[1-9]\d{0,9}$/.test(n)).map(Number):[];
}
function nextSeed(storage,base){
  // Reserve three disjoint seed ranges, including any older command-line experiments.
  let first=Math.max(1000001,...trialIds(storage).map(n=>n+30000));
  for(const name of readdirSync(base)){
    if(!/^\d{13}\.json$/.test(name)) continue;
    const r=read(join(base,name));
    for(const n of [r.seed,r.evalSeed]) if(Number.isSafeInteger(n)) first=Math.max(first,n+5000);
  }
  if(first+20000>1900000000) throw Error('没有可用的新种子范围');
  return first;
}

export function createLearningTask(root,run=execute){
  const base=join(root,'.runtime/experiments/field-rl'), storage=join(base,'web-trials');
  const script=join(root,'tools/field-rl.mjs');
  let job;
  const running=()=>job?.status==='running';
  const directory=seed=>join(storage,String(seed));
  function currentReport(dir){
    const file=readdirSync(dir).filter(n=>/^\d{13}\.json$/.test(n)).sort().at(-1);
    return file?read(join(dir,file)):null;
  }
  function status(){
    if(!job){
      const last=Math.max(0,...trialIds(storage));
      if(!last) return {status:'idle'};
      const path=join(directory(last),'result.json');
      if(!existsSync(path)) return {status:'error',error:'上次训练未完成，原策略保持不变。'};
      return read(path);
    }
    if(!running()) return job;
    const r=currentReport(directory(job.seed));
    if(!r) return job;
    const paired=r.before.length+r.after.length;
    if(job.phase==='verify'){
      if(r.format==='field-q-verification') return {...job,completed:job.completed+paired};
      return job;
    }
    return {...job,phase:r.status==='training'?'train':'selection',completed:r.train.length+paired};
  }
  async function launch(){
    const {config,seed}=job;
    const dir=directory(seed);
    const invoke=args=>run(process.execPath,[script,...args,'--workers','2'],{
      cwd:root,windowsHide:true,timeout:90*60*1000,maxBuffer:512000,
      env:{...process.env,ARK_FIELD_RL_TRIAL:String(seed)}
    });
    try{
      await invoke(['--train',String(config.train),'--eval',String(config.eval),'--seed',String(seed)]);
      const trained=read(join(dir,'latest.json'));
      if(trained.status!=='done'||trained.seed!==seed||!/^\d{13}$/.test(trained.run)) throw Error();
      job.phase='verify';
      job.completed=config.train+2*config.eval;
      await invoke(['--verify','--report',trained.run,'--eval',String(config.verify),'--seed',String(seed+20000)]);
      job.result=evaluateTrial(trained,currentReport(dir),job);
      job.completed=job.total;
      job.status='done';
    }catch(e){
      job.status='error';
      job.error=(job.phase==='verify'?'独立验证失败':'训练或选型失败')+
        (e.killed?'，任务超时。':'，请检查本地引擎、模型和实验记录。')+'原策略保持不变。';
    }
    const path=join(dir,'result.json');
    writeFileSync(path+'.tmp',JSON.stringify(job));
    renameSync(path+'.tmp',path);
  }
  function start(input){
    if(running()) throw Error('已有训练或验证任务正在运行');
    const config=trainingConfig(input);
    mkdirSync(storage,{recursive:true});
    const seed=nextSeed(storage,base);
    mkdirSync(directory(seed));
    job={status:'running',phase:'train',seed,config,completed:0,total:config.train+2*(config.eval+config.verify)};
    launch().catch(()=>{job.status='error';job.error='实验记录保存失败，原策略保持不变。';});
    return {...job};
  }
  return {status,start,running};
}
