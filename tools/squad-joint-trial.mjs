// Four local seats, no game or device APIs. Load an isolated copy of the
// frozen pair experiment so the original hashes and archived comparisons stay
// reproducible. The only policy hook runs after scoring and before mutation.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {createHash} from 'node:crypto';
import {existsSync,readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {Worker,isMainThread,workerData,parentPort} from 'node:worker_threads';
import {placementHost} from '../lib/desktop-onnx.mjs';
// Importing the original CLI in a worker would also install its own message loop.
const {aggregate,verifyModel}=isMainThread?await import('./squad-coop-probe.mjs'):{};

const root=fileURLToPath(new URL('../',import.meta.url));
const folder=join(root,'runs/desktop/assessment039/model');
const probe=new URL('squad-coop-probe.mjs?guarded',import.meta.url).href;
const plan=new URL('../lib/squad-plan.mjs?guarded',import.meta.url).href;
const sha=v=>createHash('sha256').update(v).digest('hex');
const hash=p=>sha(readFileSync(join(root,p)));
const signature=()=>({trial:hash('tools/squad-joint-trial.mjs'),guard:hash('lib/squad-joint-guard.mjs'),
  model:hash('runs/desktop-lab/squad-10/model.json'),probe:hash('tools/squad-coop-probe.mjs')});
const modes={court:'mode_multi_normal',leithanien:'mode_multi_funny'};
const read=p=>JSON.parse(readFileSync(p,'utf8'));
const compare=(a,b)=>{
  for(const k of ['opening','win','hidden','passed','alive','seatRounds','life','target','formedAtEnd',
    'rounds','changes','log','decisions','cutoffs','counters','scoreAt'])
    assert.deepEqual(JSON.parse(JSON.stringify(a[k])),JSON.parse(JSON.stringify(b[k])),k);
};

async function loadTrial(){
  const api=registerHooks({load(url,context,next){
    const result=next(url,context);
    if(url!==probe&&url!==plan)return result;
    let source=Buffer.from(result.source).toString('utf8');
    const replace=(key,value)=>{
      assert.equal(source.split(key).length,2,'unexpected source: '+key);
      source=source.replace(key,value);
    };
    if(url===plan){
      assert.equal(sha(source),'53d931e1ec73550c6ed92a17c395883ad4ad2388f617afdedf404edb76abb926');
      replace('model,score){','model,score,guard){');
      replace('    return enabled;',
        '    if(enabled&&guard&&!guard.allow(m,ps,q,base,candidate))enabled=false;\n    return enabled;');
      replace('counters.layout+=finishCourt(ps);',
        'if(!guard||guard.formation(m))counters.layout+=finishCourt(ps);');
    }else{
      assert.equal(sha(source),'ed86b6d1717368c7f7f01fabf44dabcc899fc3ad8840ac304308ace774dd8bf8');
      replace("from '../lib/squad-plan.mjs';","from '../lib/squad-plan.mjs?guarded';\nimport {createGuard,mergeBuy,layoutSeconds,positions,placementDelta} from '../lib/squad-joint-guard.mjs';");
      replace('async function setup','export async function setup');
      replace('async function play(seed,variant){','async function play(seed,variant,guarded=false){');
      replace('const policy=create(s,variant,changes,rounds,model,scoreLineup);',
        'const timing=[];let startBoard=null,extra=0;\n'+
        '    const guard=guarded?createGuard(s,()=>({left:left-extra,reserve:log.at(-1).reserveSec})):null;\n'+
        '    const policy=create(s,variant,changes,rounds,model,scoreLineup,guard);');
      // Keep the frozen simulator trajectory for the reference arms. Account
      // separately for additional time already spent on merges and placement.
      replace('round=r;', 'round=r;extra=0;startBoard=null;');
      replace('left-=phaseSeconds[action.kind]??5.9;',
        'startBoard=action.kind==="end"?positions(ps):null;\n'+
        '      if(mergeBuy(ps,action))extra+=27-phaseSeconds.buy;\n'+
        '      left-=phaseSeconds[action.kind]??5.9;');
      replace('const n=changes.length;',
        'const n=changes.length,started=policy.metrics().counters.layout;\n'+
        '        const nativeSteps=placementDelta(startBoard,positions(ps)),mergeDebt=fixed(extra);\n'+
        '        extra+=nativeSteps===null?Infinity:layoutSeconds(nativeSteps);');
      replace("firstSeen(m,'layout');",
        "firstSeen(m,'layout');\n"+
        '        const moves=changes.length-n+policy.metrics().counters.layout-started;\n'+
        '        timing.push({round,mergeDebt,nativeSteps,moves,shortfallSec:nativeSteps===null?null:\n'+
        '          fixed(Math.max(0,log.at(-1).reserveSec+extra+layoutSeconds(moves)-left))});');
      replace('assert.equal(scoreAt.accept,changes.length>0);',
        'assert.equal(scoreAt.accept&&(!guard||guard.checks[0].allow),changes.length>0);');
      replace('log,native,rounds,changes,counters,scoreAt};','log,native,rounds,changes,counters,scoreAt,checks:guard?.checks,timing};');
      replace('return {seed,skipped:seed-first,style:styleId,mode,learned,base};',
        'const guarded=await play(seed,"learned",true);\n'+
        '      return {seed,skipped:seed-first,style:styleId,mode,learned,base,guarded};');
      replace('if(!isMainThread){','if(false){');
    }
    return {...result,source};
  }});
  try{return await import(probe);}finally{api.deregister();}
}

export function verifyTrial(row){
  const {base,learned,guarded}=row;
  assert.deepEqual(learned.opening,guarded.opening);
  assert.deepEqual(learned.scoreAt,guarded.scoreAt);
  for(const arm of [base,learned,guarded]){
    assert.equal(arm.timing.length,arm.log.length);
    assert.ok(arm.timing.every((t,i)=>t.round===arm.log[i].r&&Number.isFinite(t.shortfallSec)));
  }
  const checks=guarded.checks;
  assert.equal(checks.length>0,!!learned.scoreAt?.accept);
  if(!checks.some(c=>!c.allow))compare(learned,guarded);
  else{
    assert.equal(checks.at(-1).allow,false);
    assert.ok(checks.at(-1).reasons.length);
    if(!checks[0].allow)compare(base,{...guarded,scoreAt:null});
  }
  for(const c of checks){
    if(c.allow)assert.ok(c.left>c.reserve+c.seconds);
  }
  return row;
}
export function summary(rows){
  const protectedRows=rows.map(r=>({...r,learned:r.guarded}));
  const checks=rows.flatMap(r=>r.guarded.checks);
  const budgets=Object.fromEntries(['base','learned','guarded'].map(key=>{
    const entries=rows.flatMap(r=>r[key].timing);
    return [key,{rounds:entries.length,merges:Math.round(entries.reduce((sum,t)=>sum+t.mergeDebt,0)/14.9),
      nativeSteps:entries.reduce((sum,t)=>sum+t.nativeSteps,0),shortfalls:entries.filter(t=>t.shortfallSec>0).length}];
  }));
  return {signature:signature(),live:false,deviceInputs:0,otherSeats:'legacy',clock:'estimated',
    model:aggregate(rows),guarded:aggregate(protectedRows),budgets,
    proposed:checks.length,blocked:checks.filter(q=>!q.allow).length,
    outcomes:rows.filter(r=>r.guarded.checks.length).map(r=>({seed:r.seed,
      first:r.guarded.checks[0],rejected:r.guarded.checks.find(q=>!q.allow),
      results:[r.base,r.learned,r.guarded].map(({target,hidden,win,log})=>({
        target,hidden,win,shortfalls:log.filter(x=>x.reserveShortfall>0).length}))}))};
}

async function run(style,n,threads,first){
  verifyModel();
  const mode=modes[style],sig=signature();
  assert.ok(Object.hasOwn(modes,style)&&Number.isSafeInteger(threads)&&threads>0&&threads<=6);
  assert.ok(Number.isSafeInteger(n)&&n>=0&&n<=200);
  assert.ok(!n||Number.isSafeInteger(first)&&first>0&&first+n*500<2147483647);
  const history=read(join(root,'runs/desktop/assessment038/model-assessment.json')).details.filter(d=>d.style===style);
  const seeds=n?Array.from({length:n},(_,i)=>first+i*500):history.map(d=>Number(d.file.split('/').pop().split('.')[0]));
  const dest=join(folder,sha(JSON.stringify(sig)).slice(0,12),style+'-'+(n?first:'replay'));
  mkdirSync(dest,{recursive:true});
  const fleet=[],hosts=[],rows=[];
  let next=0;
  function record(row,seed){
    assert.deepEqual(row.signature,sig);
    assert.equal(row.mode,mode);assert.equal(row.style,style);
    assert.ok(row.seed===seed+row.skipped&&row.skipped>=0&&row.skipped<500);
    verifyTrial(row);
    if(!n){
      const archive=read(join(root,history.find(d=>d.seed===row.seed).file));
      compare(archive.base,row.base);compare(archive.learned,row.learned);
    }
    rows.push(row);
    console.log(rows.length+'/'+seeds.length,row.seed,row.guarded.checks.map(c=>[c.name,c.reasons]),
      row.base.target,row.learned.target,row.guarded.target);
  }
  try{
    await Promise.all(Array.from({length:Math.min(threads,seeds.length)},()=>new Promise((resolve,reject)=>{
      const host=placementHost();hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode,styleId:style,buffer:host.buffer}});
      fleet.push(w);
      let seed=null;
      w.on('error',reject);
      w.on('message',msg=>{
        try{
          if(msg.placement)return host.post(msg.placement);
          if(msg==='ready')assert.equal(seed,null,'duplicate worker initialization');
          else{
            const row={signature:sig,...msg};
            record(row,seed);
            writeFileSync(join(dest,seed+'.json'),JSON.stringify(row)+'\n',{flag:'wx'});
          }
          while(next<seeds.length){
            seed=seeds[next++];
            const file=join(dest,seed+'.json');
            if(!existsSync(file))return w.postMessage(seed);
            record(read(file),seed);
          }
          resolve();
        }catch(e){reject(e);}
      });
    })));
    assert.equal(new Set(rows.map(r=>r.seed)).size,seeds.length);
    const report=summary(rows.sort((a,b)=>a.seed-b.seed));
    writeFileSync(join(dest,'summary-'+seeds.length+'.json'),JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify({...report,outcomes:undefined}));
  }finally{await Promise.all(fleet.map(w=>w.terminate()));for(const host of hosts)host.close();}
}

if(!isMainThread){
  const {setup}=await loadTrial();
  const pair=await setup(workerData);
  parentPort.on('message',async first=>parentPort.postMessage(await pair(first)));
  parentPort.postMessage('ready');
}else if(process.argv[1]===fileURLToPath(import.meta.url)){
  const [style,n='0',threads='2',first='0']=process.argv.slice(2);
  await run(style,Number(n),Number(threads),Number(first));
}
