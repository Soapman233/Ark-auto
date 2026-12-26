// Offline evaluation only. Do not load this hook in the device sidecar.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync,existsSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {Worker,isMainThread,parentPort,workerData} from 'node:worker_threads';
import {constants,setPriority} from 'node:os';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {schema,ids} from './desktop_alliance.mjs';

const root=new URL('../',import.meta.url);
const load=p=>readFileSync(new URL(p,root)),sha=x=>createHash('sha256').update(x).digest('hex');
const source=new URL('tools/train-alliance.mjs',root);
const out=new URL('runs/desktop/assessment054/retention/',root);
const weights=load('client/data/alliance-13.json'),model=JSON.parse(weights);
const signature=sha(readFileSync(new URL(import.meta.url)));
const mode=model.mode,band=model.band;
assert.equal(sha(weights),'ed9bdf7ddafaa003a0aba0d979d1e9955be89d27f122527082e68c65a0389f7d');
assert.deepEqual(model.schema,schema.filter(k=>k!=='gap'));
assert.equal(sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs',
  'client/data/styles.json','lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs',
  '.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(p=>sha(load(p))).join('')),model.probe);
const score=x=>x.filter((_,i)=>schema[i]!=='gap').reduce((v,t,i)=>v+t*model.weights[i],0);

// One bounded intervention only. A single copy must have entered the hand
// from a scored offer/purchase, and still have the same UID. No new sales,
// paid rolls or forced swaps. No board changes when the clock guard fires.
function retain(m,ps,s,first,history,cands,choice,left,reserve,step){
  if(!first||m.round!==first.round||!s.core.includes(first.name)||history.tried)return choice;
  const matching=p=>p?.kind==='chess'&&ps.gd.chess(p.id).name===first.name;
  const pieces=[...ps.hand,...ps.board.values()].filter(matching);
  if(pieces.length!==1||!ps.hand.includes(pieces[0]))return choice;
  const p=pieces[0];
  if(history.uid===undefined)history.uid=p.uid;
  const act=cands[choice].act;
  if(p.uid!==history.uid||act.kind!=='sell'||act.uid!==p.uid)return choice;
  const trial={step,round:m.round,uid:p.uid,name:first.name,lp:ps.lp,funds:ps.funds,left,
    deployed:ps.deployCount,cap:ps.deployCap,original:act};
  history.tried=trial;
  if(!ps.deployCount||ps.offers?.length||!ps.tempEmpty||left<reserve+7)return choice;
  const place=cands.findIndex(({act:a})=>a.kind==='field'&&a.uid===p.uid);
  const end=cands.findIndex(({act:a})=>a.kind==='end');
  const next=place>=0&&ps.deployCount<ps.deployCap?place:
    ps.deployCount===ps.deployCap&&ps.funds<=3?end:-1;
  if(next<0)return choice;
  trial.alternative=cands[next].act;
  return next;
}

if(!isMainThread){
  globalThis.retainCore=retain;
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==source.href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b)};
    edit('const rounds=[],errors=[],layoutStart=','const history={},rounds=[],errors=[],layoutStart=');
    edit('const a=cands[i].act;',`if(guided&&stop===null)i=globalThis.retainCore(m,ps,s,first,history,cands,i,left,cfg.isBoss?26:12,decisions);
      const a=cands[i].act;
      if(history.tried?.alternative&&history.uid===a.uid&&m.round===first.round&&a.kind==='sell')
        history.resold=true;`);
    edit('return {opening,first,result:{','return {opening,first,history,result:{');
    edit('const base=await play(s,seed,false);','return await play(s,seed,true); const base=await play(s,seed,false);');
    return {...r,source:code};
  }});
  await import(source);
}else{
  const count=Number(process.argv[2]||2);
  assert.ok(Number.isInteger(count)&&count>=1&&count<=5);
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  mkdirSync(out,{recursive:true});
  const home='runs/desktop-lab/alliance-13/',styles=JSON.parse(load('client/data/styles.json'));
  const manifest=JSON.parse(load(home+'full/report.json'));
  const hashes=[],rows=[],jobs=[],workers=[],hosts=[];
  for(let k=0;k<104;k++){
    const start=449000000+500*k,raw=load(home+mode+'-'+band+'/'+start+'.json'),row=JSON.parse(raw);
    hashes.push(sha(raw));
    assert.equal(row.probe,model.probe);
    assert.equal(row.style,ids[k%13]);
    assert.equal(row.split,'valid');
    const take=Boolean(row.first&&score(row.first.x)>model.threshold);
    const before=take?row.guided:row.base;
    const e={seed:row.seed,style:row.style,start,take,before,after:before};
    rows.push(e);
    if(!take||!['offer','buy'].includes(row.first.proposal)||
       !styles.find(p=>p.id===row.style).core.includes(row.first.name))continue;
    const own=row.first.fixture.state.self;
    const reward=row.first.proposal==='offer';
    const slot=(reward?own.shop.rewardOffer:own.shop).slots[row.first.action.idx];
    assert.ok(slot?.id&&row.guided);
    jobs.push({row,e,file:new URL(start+'.json',out),input:sha(raw)});
  }
  assert.equal(sha(hashes.join('')),manifest.testSha256);
  jobs.sort((a,b)=>Number(b.row.style==='sargon')-Number(a.row.style==='sargon')||b.row.start-a.row.start);
  function check(job,data){
    const {row,e,input}=job;
    assert.equal(data.input,input);
    assert.equal(data.signature,signature);
    const a=data.run,{fixture,...first}=row.first;
    assert.deepEqual(a.opening,row.opening);
    assert.deepEqual(a.first,first);
    if(!a.history.tried?.alternative)assert.deepEqual(a.result,row.guided);
    e.history=a.history;
    e.after=a.result;
  }
  console.log('eligible',jobs.length);
  let index=0;
  try{
    await Promise.all(Array.from({length:count},()=>new Promise((resolve,reject)=>{
      const host=placementHost();hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode,band,buffer:host.buffer}});
      workers.push(w);
      let job,finished=false;
      function more(){
        while(index<jobs.length){
          job=jobs[index++];
          if(existsSync(job.file)){check(job,JSON.parse(readFileSync(job.file)));continue;}
          return w.postMessage({start:job.row.seed,style:job.row.style,split:'valid'});
        }
        finished=true;resolve();
      }
      w.on('error',reject);
      w.on('exit',code=>{if(!finished)reject(Error('worker exit '+code));});
      w.on('message',m=>{
        try{
          if(m.placement)return host.post(m.placement);
          if(m==='ready')return more();
          const data={input:job.input,signature,run:JSON.parse(JSON.stringify(m))};
          check(job,data);
          writeFileSync(job.file,JSON.stringify(data)+'\n',{flag:'wx'});
          console.log(job.row.seed,job.row.style,data.run.history.tried?.alternative?.kind||'-',data.run.result.win);
          more();
        }catch(e){reject(e)}
      });
    })));
  }finally{await Promise.all(workers.map(w=>w.terminate()));for(const host of hosts)host.close();}
  const summary=group=>{
    const sum=f=>group.filter(f).length;
    const totals=key=>Object.fromEntries(['win','hidden','alive','formedWin','over500Win'].map(k=>
      [k,sum(r=>k==='formedWin'?r[key].win&&r[key].formed:k==='over500Win'?r[key].win&&r[key].target>500:r[key][k])]));
    return {samples:group.length,eligible:sum(r=>r.history),sellProposals:sum(r=>r.history?.tried),
      changed:sum(r=>r.history?.tried?.alternative),resold:sum(r=>r.history?.resold),
      lost:sum(r=>r.before.win&&!r.after.win),gained:sum(r=>!r.before.win&&r.after.win),
      before:totals('before'),after:totals('after')};
  };
  const result={simulationOnly:true,deviceInputs:0,live:false,model:sha(weights),signature,
    total:summary(rows),byStyle:ids.map(style=>({style,...summary(rows.filter(r=>r.style===style))})),rows};
  for(const k of ['win','hidden','alive','formedWin'])assert.equal(result.total.before[k],manifest.holdout.model[k]);
  writeFileSync(new URL('summary.json',out),JSON.stringify(result,null,2)+'\n');
  console.log(result.total);
}
