// Offline paired retest of prior formation confirmation. No external interaction.
import {decide,supported} from './probe-core55-final.mjs';
import {formation} from './desktop_squad_rules.mjs';
import {inspectCourt} from '../lib/court-layout.mjs';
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
const version=sha(sha(readFileSync(new URL(import.meta.url)))+sha(bytes('tools/probe-core55-final.mjs')));
const probe=sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
  'lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(p=>sha(bytes(p))).join(''));
assert.equal(probe,model.probe);

function protect(s,m,ps,cs,i,left,reserve,stop,rounds,log,step){
  const a=cs[i].act;
  if(m.round!==15||!rounds.at(-1)?.formed||!['sell','bench'].includes(a.kind))return i;
  const n=p=>p?.kind==='chess'?ps.gd.chess(p.id).name:null;
  const loc=ps.find(a.uid),p=loc?.piece;
  if(!n(p))return i;
  const j=cs.findIndex(c=>c.act.kind==='end');
  const bonds={};
  for(const id of [s.main,'swiftShip','skillfulShip']){
    const b=ps.bonds[id];
    if(b)bonds[id]={active:b.active,count:b.count,threshold:ps.gd.bond(id).thresholds[0]};
  }
  const x={prior:{round:rounds.at(-1).round,formed:rounds.at(-1).formed},round:m.round,
    formed:formation(s,ps,s.id==='court'?inspectCourt(ps):null),
    lp:ps.lp,count:ps.deployCount,cap:ps.deployCap,tempEmpty:ps.tempEmpty,offers:ps.offers?.length||0,
    cutoff:stop!==null,canEnd:j>=0,left,reserve,action:a.kind,
    drop:{name:n(p),area:loc.area,bonds:ps.gd.chess(p.id).bonds},
    board:[...ps.board.values()].map(n).filter(Boolean),hand:ps.hand.map(n).filter(Boolean),bonds};
  const reason=decide(s,x);
  log.push({step,x,reason:reason||null,funds:ps.funds});
  return reason?j:i;
}
if(!isMainThread){
  globalThis.final55=protect;
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==src.href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b);};
    edit('const rounds=[],errors=[]','const log=[],rounds=[],errors=[]');
    edit('if(!first&&i===best&&stop===null)','if(false)');
    edit('const a=cands[i].act;', 'if(!guided)i=globalThis.final55(s,m,ps,cands,i,left,cfg.isBoss?26:12,stop,rounds,log,decisions); const a=cands[i].act;');
    edit('return {opening,first,result:{','return {opening,log,rounds,result:{');
    edit('let test=null;', 'const original=base.log.some(x=>x.reason)?await play(s,seed,true):base;assert.deepEqual(base.opening,original.opening);return {seed,original,...base};let test=null;');
    return {...r,source:code};
  }});
  await import(src);
}else{
  const out=new URL('independent-'+version.slice(0,10)+'/',dir);
  const threads=2,split='fresh';
  mkdirSync(out,{recursive:true});
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const queue=[],rows=[],workers=[],hosts=[];
  for(let k=0;k<4;k++)for(const style of ['sargon','assist']){
    const seed=555180000+500*(ids.indexOf(style)+13*k);
    queue.push({row:{style,seed},id:sha(style+seed),file:new URL(seed+'.json',out)});
  }
  let next=0;
  function check(job,r){
    assert.equal(r.version,version);assert.equal(r.id,job.id);assert.ok(r.seed>=job.row.seed&&r.seed<job.row.seed+500);
    assert.deepEqual(r.opening,r.original.opening);
    const hits=r.log.filter(x=>x.reason);
    assert.ok(hits.length<=1);
    if(!hits.length)assert.deepEqual(r.result,r.original.result);
    rows.push({style:job.row.style,start:job.row.seed,seed:r.seed,old:r.original.result,new:r.result,
      prior:r.rounds.find(t=>t.round===14)?.formed||false,hit:hits[0]||null});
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
          return w.postMessage({start:job.row.seed,style:job.row.style,split});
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
          console.log(rows.length,job.row.style,entry.seed,entry.original.result.win,entry.result.win,entry.result.formed,entry.log.find(x=>x.reason)?.reason,Math.round(process.uptime()));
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

  const report={offline:true,verifiedLive:false,deviceInputs:0,probe,version,split,mode:model.mode,band:model.band,
    scenario:'Fresh pairs. Reuse trajectory if no intervention. Identical opening. Seat 0 + 3 legacy bots. No squad-10 or alliance-13 action changes.',
    all:stats(rows),byStyle:Object.fromEntries(supported.map(id=>[id,stats(rows.filter(r=>r.style===id))])),rows};
  writeFileSync(new URL('summary-'+split+'.json',out),JSON.stringify(report,null,2)+'\n');
  console.log(out.href,report.all,report.byStyle);
}
