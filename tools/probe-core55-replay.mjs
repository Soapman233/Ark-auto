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
    edit('const a=cands[i].act;', 'i=globalThis.final55(s,m,ps,cands,i,left,cfg.isBoss?26:12,stop,rounds,log,decisions); const a=cands[i].act;');
    edit('return {opening,first,result:{','return {opening,log,rounds,result:{');
    edit('let test=null;', 'return {seed,...base};let test=null;');
    return {...r,source:code};
  }});
  await import(src);
}else{
  const split=process.argv[2]||'valid';
  assert.ok(['valid','train'].includes(split));
  const count=split==='valid'?8:16,initial=split==='valid'?449000000:446000000;
  const out=new URL('final-'+version.slice(0,10)+'/',dir);
  const threads=2;
  mkdirSync(out,{recursive:true});
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const queue=[],rows=[],workers=[],hosts=[];
  for(let k=0;k<count;k++)for(const style of ids){
    const start=initial+500*(ids.indexOf(style)+13*k);
    const data=bytes('runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus/'+start+'.json');
    const row=JSON.parse(data);
    assert.equal(row.style,style);assert.equal(row.probe,probe);assert.equal(row.split,split);
    assert.equal(row.start,start);
    const id=sha(data);
    // If the baseline never formed, the R14 check cannot fire. No actions
    // differ before R15, so the exact baseline remains valid by construction.
    if(!row.base.ever||!supported.includes(style)){
      rows.push({style,start,id,seed:row.seed,old:row.base,new:row.base,replayed:false});
    }else queue.push({row,id,file:new URL(start+'.json',out)});
  }
  console.log('new replays',queue.length,'inherited identical',rows.length);
  let next=0;
  function check(job,r){
    assert.equal(r.version,version);assert.equal(r.id,job.id);assert.equal(r.seed,job.row.seed);
    assert.deepEqual(r.opening,job.row.opening);
    assert.ok(r.result.layouts>0&&r.result.decisions>0);
    const hits=r.log.filter(x=>x.reason);
    assert.ok(hits.length<=1);
    for(const step of r.log)assert.equal(decide({id:job.row.style,...reader(path('client/data/styles.json')).find(s=>s.id===job.row.style)},step.x)||null,step.reason);
    if(!hits.length)assert.deepEqual(r.result,job.row.base);
    else assert.ok(r.result.formed&&hits[0].step===r.result.decisions);
    rows.push({style:job.row.style,start:job.row.start,id:job.id,seed:r.seed,old:job.row.base,new:r.result,replayed:true,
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
          console.log(rows.length,job.row.style,entry.seed,job.row.base.win,entry.result.win,entry.result.formed,entry.log.find(x=>x.reason)?.reason,Math.round(process.uptime()));
          more();
        }catch(e){reject(e)}
      });
    })));
  }finally{await Promise.all(workers.map(w=>w.terminate()));for(const h of hosts)h.close();}
  assert.equal(rows.length,count*13);
  rows.sort((a,b)=>a.seed-b.seed);
  function stats(group){
    function metrics(k){
      const n=f=>group.filter(r=>f(r[k])).length;
      return {main:n(y=>y.win),hidden:n(y=>y.hidden),alive:n(y=>y.alive),formedWin:n(y=>y.formed&&y.win),over500Win:n(y=>y.target>500&&y.win)};
    }
    return {n:group.length,old:metrics('old'),new:metrics('new'),gained:group.filter(r=>!r.old.win&&r.new.win).length,lost:group.filter(r=>r.old.win&&!r.new.win).length};
  }

  const report={offline:true,verifiedLive:false,deviceInputs:0,probe,version,split,mode:model.mode,band:model.band,
    scenario:'Cached AlphaArk 0.3.0 baseline. Identical opening. Seat 0 + 3 legacy bots. No squad-10 or alliance-13 action changes.',
    all:stats(rows),byStyle:Object.fromEntries(supported.map(id=>[id,stats(rows.filter(r=>r.style===id))])),rows};
  writeFileSync(new URL('summary-'+split+'.json',out),JSON.stringify(report,null,2)+'\n');
  console.log(out.href,report.all,report.byStyle);
}
