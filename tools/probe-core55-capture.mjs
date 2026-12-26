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

if(!isMainThread){

  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==src.href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b);};
    edit('const rounds=[],errors=[]','const log=[],rounds=[],errors=[]');
    edit('if(!first&&i===best&&stop===null)','if(false)');
    edit('const a=cands[i].act;',`
      if(r>=14){
        const state=fromEngine(m,ps);
        const o=state.self;
        o.deployField={normal:'normal',bossL:'bossLeft',bossR:'bossRight'}[m.deployFieldOf(ps)];
        o.deployTiles=Object.fromEntries(m.deployMapFor(ps));
        o.shop.rewardPhase=!!o.shop.rewardOffer;
        o.bounties=(ps.bounties||[]).map(b=>({card:b.card,roundsLeft:b.roundsLeft}));
        const known=new Set();
        for(const p of [...o.board,...o.hand,...o.temp])if(p){
          const piece=ps.find(p.uid)?.piece;
          if(Number.isInteger(piece?.boughtRound))p.boughtRound=piece.boughtRound;
          if(p.kind==='chess')known.add(ps.gd.baseIdOf(p.id));
        }
        const shop=o.shop.rewardOffer?.slots??o.shop.slots;
        for(const p of shop)if(p?.kind==='chess')known.add(ps.gd.baseIdOf(p.id));
        const diy=Object.fromEntries(Object.entries(ps.diy||{}).filter(([key])=>known.has(key)));
        if(Object.keys(diy).length)o.diy=diy;
        if(o.shop.rewardOffer){o.shop.rewardPending=true;o.shop.slots=[];}
        const fixture={state,kw:{phase:cands[best].act.kind==='offer'?'offer':'econ',stats:{...ai.stateOf(ps).st},
          fielded,benched,frozen},sold:[...sold],biased,left,priorLp:rounds.at(-1)?.lp};
        log.push(structuredClone({step:decisions,round:r,timeLeft:left,prior:rounds.at(-1),fixture,
          candidates:cands.map(c=>c.act),logits:[...logits],best,index:i,original:cands[i].act,cutoff:stop!==null}));
      }
      const a=cands[i].act;`);
    edit('return {opening,first,result:{','return {opening,log,rounds,result:{');
    edit('let test=null;', 'return {seed,...base};let test=null;');
    return {...r,source:code};
  }});
  await import(src);
}else{
  const out=new URL('fixtures/',dir);
  mkdirSync(out,{recursive:true});
  const threads=2;
  const summary=reader(new URL('final-9472b8f861/summary-valid.json',dir));
  const queue=summary.rows.filter(r=>r.hit).map(r=>{
    const row=JSON.parse(bytes('runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus/'+r.start+'.json'));
    return {row,id:r.id,hit:r.hit,file:new URL(r.start+'.json',out)};
  });
  const rows=[],workers=[],hosts=[],split='valid';
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  let next=0;
  function check(job,r){
    assert.equal(r.version,version);assert.equal(r.id,job.id);assert.equal(r.seed,job.row.seed);
    assert.deepEqual(r.opening,job.row.opening);
    assert.deepEqual(r.result,job.row.base);
    assert.ok(r.log.some(e=>e.step===job.hit.step&&e.original.kind===job.hit.x.action));
    assert.ok(r.log.some(e=>e.round===14));
    rows.push({start:job.row.start,seed:r.seed,step:job.hit.step,style:job.row.style});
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
          const entry=JSON.parse(JSON.stringify({version,id:job.id,style:job.row.style,interventionStep:job.hit.step,...m}));
          check(job,entry);
          writeFileSync(job.file,JSON.stringify(entry)+'\n',{flag:'wx'});
          console.log(rows.length,job.row.style,entry.seed,job.row.base.win,entry.result.win,entry.result.formed,entry.log.find(x=>x.reason)?.reason,Math.round(process.uptime()));
          more();
        }catch(e){reject(e)}
      });
    })));
  }finally{await Promise.all(workers.map(w=>w.terminate()));for(const h of hosts)h.close();}
  assert.equal(rows.length,queue.length);
  writeFileSync(new URL('index.json',out),JSON.stringify(rows,null,2)+'\n');
}
