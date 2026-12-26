// Post-test diagnosis, never consumed by fitting or stage selection.
import assert from 'node:assert/strict';
import {readFileSync,readdirSync,writeFileSync} from 'node:fs';
import {isMainThread,Worker,workerData,parentPort} from 'node:worker_threads';
import {simulator} from '../lib/native-style-sim.mjs';
import {createPolicy} from '../lib/lineup-policy.mjs';
import {required} from '../lib/preset-policy.mjs';

const replica=process.argv[2]??'1';
assert.match(replica,/^[1-9]$/);
const folder=new URL('../runs/desktop-lab/lineup-'+replica+'/',import.meta.url);
const read=f=>JSON.parse(readFileSync(new URL(f,folder),'utf8'));
const style=read('../../../client/data/styles.json').find(s=>s.id==='court');
if(isMainThread){
  assert.equal(read('status.json').phase,'done');
  const files=readdirSync(new URL('rows/',folder)).filter(f=>f.startsWith('test-court-'))
    .filter(f=>!read('rows/'+f).openPool);
  const workerCount=Math.min(6,files.length);
  const jobs=Array.from({length:workerCount},(_,i)=>new Promise((ok,fail)=>{
    const worker=new Worker(new URL(import.meta.url),{workerData:files.filter((_,j)=>j%workerCount===i)});
    let records;
    worker.once('error',fail);
    worker.once('message',v=>{records=v;});
    worker.once('exit',code=>code||!records?fail(Error('离线复盘进程失败 '+code)):ok(records));
  }));
  const rows=(await Promise.all(jobs)).flat().sort((a,b)=>a.seed-b.seed);
  assert.equal(rows.length,files.length);
  const units=style.core.map(name=>{
    const list=rows.flatMap(r=>r.log).filter(e=>e.name===name);
    return {name,removals:list.length,bench:list.filter(e=>e.action==='bench').length,
      handSales:list.filter(e=>e.area==='hand').length,full:list.filter(e=>e.area==='hand'&&e.free===0).length,
      fieldable:list.filter(e=>e.canField).length,rounds:list.map(e=>e.r)};
  });
  const output={scope:'仅用于独立对照后的诊断，不回填训练，不改变验收结果。',matched:rows.length,units,rows};
  writeFileSync(new URL('court-review.json',folder),JSON.stringify(output,null,2)+'\n');
  console.table(units);
  console.log('核对开局',rows.length,'替代动作复盘',rows.filter(r=>r.trial).length);
}else{
  const models={combo:read('handoff.json').nets};
  let log,changed;
  const sim=await simulator({required,create(s,variant,changes,rounds){
    const control=createPolicy(s,'combo',changes,rounds,models,()=>{});
    return {...control,pick(m,ps,cands,logits,best){
      const i=control.pick(m,ps,cands,logits,best);
      const a=cands[i].act;
      if(!['sell','bench'].includes(a.kind))return i;
      const loc=ps.find(a.uid),p=loc?.piece;
      if(p?.kind!=='chess')return i;
      const name=ps.gd.chess(p.id).name;
      if(!s.core.includes(name))return i;
      const index=cands.findIndex(c=>c.act.kind==='field'&&c.act.uid===a.uid);
      const entry={r:m.round,name,action:a.kind,area:loc.area,lp:ps.lp,funds:ps.funds,
        free:ps.deployCap-ps.deployCount,canField:index>=0,uid:a.uid};
      if(variant==='original')log.push(entry);
      if(variant==='field'&&!changed&&name==='Mon3tr'&&loc.area==='hand'&&index>=0){
        // The local no-repurchase guard stays in force for this round.
        // No sale is submitted. The simulated engine receives only FIELD.
        changed=entry;
        return index;
      }
      return i;
    }};
  }});
  const results=[];
  for(const f of workerData){
    const row=read('rows/'+f),ref=row.out[row.links.combo];
    log=[];changed=null;
    function* variants(){
      yield 'original';
      if(log.some(e=>e.name==='Mon3tr'&&e.area==='hand'&&e.canField))yield 'field';
    }
    const out=await sim.paired(style,row.seed,variants());
    for(const k of ['rounds','changes','bonds','passed','win','both','target','opening','removed']){
      assert.deepEqual(out.original[k],ref[k],'CPU 对照不一致 '+row.seed+' '+k);
    }
    const metric=v=>({both:v.both,win:v.win,formed:v.formedRounds,target:v.target,
      mon:v.rounds.filter(r=>r.members.includes('Mon3tr')).map(r=>r.r)});
    results.push({seed:row.seed,log,original:metric(out.original),
      trial:out.field?{action:changed,...metric(out.field)}:null});
  }
  parentPort.postMessage(results);
}
