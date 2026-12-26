// Isolated four-seat web simulator. Keep the shipped ONNX layout, three bot
// strategies and the old economy rules. Only seat 0's base network changes.
import {mkdirSync,readFileSync,writeFileSync,existsSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {Worker,isMainThread,workerData} from 'node:worker_threads';
import {createHash} from 'node:crypto';
import {constants,setPriority} from 'node:os';
import assert from 'node:assert/strict';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {ids} from './desktop_alliance.mjs';
const home=new URL('../',import.meta.url),src=new URL('tools/train-alliance.mjs',home);
const path=p=>new URL(p,home),bytes=p=>readFileSync(path(p));
const dir=path('runs/desktop/assessment054/alpha032/styles/');
const reader=p=>JSON.parse(readFileSync(p));
const sha=b=>createHash('sha256').update(b).digest('hex');
const model=JSON.parse(bytes('client/data/alliance-13.json'));
const version=sha(readFileSync(new URL(import.meta.url)));
const probe=sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
  'lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(p=>sha(bytes(p))).join(''));
assert.equal(probe,model.probe);
const older='ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0',recent='upstream/alpha-ark-v0.3.2/econ-v0.3.2';
const sha0='ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131',sha2='2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c';
for (const [p,h] of [[older,sha0],[recent,sha2]]) {
  assert.equal(sha(bytes('.runtime/'+p)),h);
  assert.equal(sha(bytes('.runtime/'+p+'.json')),'b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6');
}
if(!isMainThread){
  const relay=path('lib/relay-coop.mjs?offline-squad').href;
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==src.href&&url!==relay)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2);code=code.replace(a,b);};
    if(url===relay){ edit(older,recent);edit(sha0,sha2); }
    else edit('let test=null;', 'return {seed,opening:base.opening,result:base.result}; let test=null;');
    return {...r,source:code};
  }});
  await import(src);
}else{
  const count=Number(process.argv[2]||2),threads=Number(process.argv[3]||3);
  assert.ok([count,threads].every(Number.isInteger)&&count>=1&&count<=8&&threads>0&&threads<=5);
  mkdirSync(dir,{recursive:true});
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const queue=[],rows=[],workers=[],hosts=[];
  for(let i=0;i<104;i++){
    const style=ids[i%13];
    if(i>=13*count&&style!=='sargon')continue;
    const start=449000000+500*i,raw=bytes('runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus/'+start+'.json');
    const row=JSON.parse(raw);
    assert.equal(row.style,style);assert.equal(row.probe,probe);assert.equal(row.split,'valid');
    queue.push({row,id:sha(raw),file:new URL(start+'.json',dir)});
  }
  queue.sort((a,b)=>Number(b.row.style==='sargon')-Number(a.row.style==='sargon'));
  let next=0;
  function check(job,r){
    assert.equal(r.version,version);
    assert.equal(r.id,job.id);
    assert.equal(r.seed,job.row.seed);
    assert.deepEqual(r.opening,job.row.opening);
    assert.ok(r.result.layouts>0&&r.result.decisions>0);
    rows.push({style:job.row.style,seed:r.seed,old:job.row.base,new:r.result});
  }
  try{
    await Promise.all(Array.from({length:threads},()=>new Promise((resolve,reject)=>{
      const h=placementHost();hosts.push(h);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode:model.mode,band:model.band,buffer:h.buffer}});
      workers.push(w);
      let job;
      function more(){
        while(next<queue.length){
          job=queue[next++];
          if(existsSync(job.file)){check(job,reader(job.file));continue;}
          return w.postMessage({start:job.row.seed,style:job.row.style,split:'valid'});
        }
        resolve();
      }
      w.on('error',reject);
      w.on('message',m=>{
        try{
          if(m.placement)return h.post(m.placement);
          if(m==='ready')return more();
          const entry=JSON.parse(JSON.stringify({version,id:job.id,...m}));
          check(job,entry);
          writeFileSync(job.file,JSON.stringify(entry)+'\n',{flag:'wx'});
          console.log(rows.length,job.row.style,entry.seed,job.row.base.win,entry.result.win);
          more();
        }catch(e){reject(e)}
      });
    })));
  }finally{await Promise.all(workers.map(w=>w.terminate()));for(const h of hosts)h.close();}
  assert.equal(rows.length,queue.length);
  rows.sort((a,b)=>a.seed-b.seed);
  function stats(group){
    function metrics(k){
      const n=f=>group.filter(r=>f(r[k])).length;
      return {main:n(y=>y.win),hidden:n(y=>y.hidden),alive:n(y=>y.alive),formedWin:n(y=>y.formed&&y.win),over500Win:n(y=>y.target>500&&y.win)};
    }
    return {n:group.length,old:metrics('old'),new:metrics('new'),gained:group.filter(r=>!r.old.win&&r.new.win).length,lost:group.filter(r=>r.old.win&&!r.new.win).length};
  }
  const report={offline:true,verifiedLive:false,deviceInputs:0,sha0,sha2,probe,version,mode:model.mode,band:model.band,
    scenario:'Cached reference and same opening replay. Only base net changed. Seat 0 + 3 legacy bots. No squad-10 or alliance-13 action changes.',
    all:stats(rows),byStyle:Object.fromEntries(ids.map(id=>[id,stats(rows.filter(r=>r.style===id))])),rows};
  writeFileSync(new URL('summary-'+count+'.json',dir),JSON.stringify(report,null,2)+'\n');
  console.log(report.all,report.byStyle.sargon);
}
