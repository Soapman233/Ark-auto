// Offline, 4 synthetic seats, model and opening fixed between sides.
import {policy,targeted} from './probe-core55-policy.mjs';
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
const dir=path('runs/desktop/assessment055/cores/');
const reader=p=>JSON.parse(readFileSync(p));
const sha=b=>createHash('sha256').update(b).digest('hex');
const model=JSON.parse(bytes('client/data/alliance-13.json'));
const version=sha(sha(readFileSync(new URL(import.meta.url)))+sha(bytes('tools/probe-core55-policy.mjs')));
const probe=sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
  'lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(p=>sha(bytes(p))).join(''));
assert.equal(probe,model.probe);

if(!isMainThread){
  globalThis.core55=policy;
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==src.href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b);};
    edit('const rounds=[],errors=[]','const testPolicy=globalThis.core55(s,guided?workerData.variant:"base"),rounds=[],errors=[]');
    edit('if(!first&&i===best&&stop===null)','if(false)');
    edit('const a=cands[i].act;', 'i=testPolicy.pick(ps,r,cands,logits,i,left,cfg.isBoss?26:12,stop,sold,benched,decisions); const a=cands[i].act;');
    edit('yield* ai.strategy.prepEnd(m,ps);','yield* ai.strategy.prepEnd(m,ps); testPolicy.layout(ps,left,rules.rounds[m.round].isBoss?26:12);');
    edit('return {opening,first,result:{','return {opening,events:testPolicy.events,snapshots:testPolicy.snapshots,rounds,result:{');
    edit('let test=null;', 'const alt=await play(s,seed,true);assert.deepEqual(alt.opening,base.opening);return {seed,base,alt};let test=null;');
    return {...r,source:code};
  }});
  await import(src);
}else{
  const variant=process.argv[2]||'track';
  const count=Number(process.argv[3]||8),initial=Number(process.argv[4]||449000000);
  const styles=process.argv[5]?process.argv[5].split(','):targeted;
  assert.ok(/^[a-z0-9]+$/.test(variant)&&count>0&&count<=64&&Number.isSafeInteger(count)&&Number.isSafeInteger(initial));
  assert.ok(styles.length===new Set(styles).size&&styles.every(s=>targeted.includes(s)));
  const out=new URL(variant+'-'+version.slice(0,10)+'/',dir);
  const threads=2;
  mkdirSync(out,{recursive:true});
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const queue=[],rows=[],workers=[],hosts=[];
  for(let k=0;k<count;k++)for(const style of styles){
    const start=initial+500*(ids.indexOf(style)+13*k);
    const row=initial===449000000&&k<8?JSON.parse(bytes('runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus/'+start+'.json')):null;
    if(row){assert.equal(row.style,style);assert.equal(row.probe,probe);assert.equal(row.split,'valid');}
    queue.push({row,style,start,file:new URL(start+'.json',out)});
  }
  let next=0;
  function check(job,r){
    assert.equal(r.version,version);assert.equal(r.variant,variant);assert.equal(r.style,job.style);
    assert.ok(r.seed>=job.start&&r.seed<job.start+500);
    if(job.row){
      assert.equal(r.seed,job.row.seed);
      assert.deepEqual(r.base.opening,job.row.opening);
      assert.deepEqual(r.base.result,job.row.base);
    }
    assert.deepEqual(r.alt.opening,r.base.opening);
    for(const side of [r.base,r.alt]){
      assert.ok(side.result.layouts>0&&side.result.decisions>0);
      assert.equal(side.snapshots.length,side.rounds.length);
      assert.equal(side.events.filter(e=>e.why==='clear').length,side.events.filter(e=>e.why==='pair').length);
      assert.ok(!side.events.some(e=>e.changed&&(e.cutoff||e.left<e.reserve+7||e.chosen==='sell')));
    }
    const pack=x=>({...x.result,nChanged:x.events.filter(e=>e.changed).length,
      maxCores:Math.max(...x.rounds.map(r=>r.cores)),slots:x.events.filter(e=>e.why==='clear').length,
      late:x.snapshots.filter(t=>t.left<t.reserve).length});
    rows.push({style:r.style,start:r.start,seed:r.seed,old:pack(r.base),new:pack(r.alt)});
  }
  try{
    await Promise.all(Array.from({length:threads},()=>new Promise((resolve,reject)=>{
      const h=placementHost();hosts.push(h);
      const w=new Worker(new URL(import.meta.url),{workerData:{variant,mode:model.mode,band:model.band,buffer:h.buffer}});
      workers.push(w);
      let job;
      function more(){
        while(next<queue.length){
          job=queue[next++];
          if(existsSync(job.file)){check(job,reader(job.file));continue;}
          return w.postMessage({start:job.start,style:job.style,split:'valid'});
        }
        resolve();
      }
      w.on('error',reject);
      w.on('message',m=>{
        try{
          if(m.placement)return h.post(m.placement);
          if(m==='ready')return more();
          const entry=JSON.parse(JSON.stringify({version,probe,variant,style:job.style,start:job.start,...m}));
          check(job,entry);
          writeFileSync(job.file,JSON.stringify(entry)+'\n',{flag:'wx'});
          console.log(rows.length,job.style,entry.seed,entry.base.result.win,entry.alt.result.win,entry.alt.result.formed,entry.alt.result.cores,Math.round(process.uptime()));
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
      return {main:n(y=>y.win),hidden:n(y=>y.hidden),alive:n(y=>y.alive),formedWin:n(y=>y.formed&&y.win),over500Win:n(y=>y.target>500&&y.win),ever:n(y=>y.ever),coresSum:group.reduce((a,r)=>a+r[k].cores,0),late:group.reduce((a,r)=>a+r[k].late,0)};
    }
    return {n:group.length,old:metrics('old'),new:metrics('new'),gained:group.filter(r=>!r.old.win&&r.new.win).length,lost:group.filter(r=>r.old.win&&!r.new.win).length};
  }

  const report={offline:true,verifiedLive:false,deviceInputs:0,probe,version,variant,mode:model.mode,band:model.band,
    scenario:'Same openings. AlphaArk 0.3.0, ONNX layout. Seat 0 + 3 legacy bots. No squad-10 or alliance-13 changes.',
    all:stats(rows),byStyle:Object.fromEntries(styles.map(id=>[id,stats(rows.filter(r=>r.style===id))])),rows};
  writeFileSync(new URL('summary-'+initial+'-'+count+'-'+styles.join('-')+'.json',out),JSON.stringify(report,null,2)+'\n');
  console.log(out.href,report.all,report.byStyle);
}
