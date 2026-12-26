// node --import ./tools/squad-resolution.mjs tools/squad-resolution-report.mjs
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {runDir,signature,verifyRow,totals} from './squad-economy.mjs';
import {checkHoldout,rankScore} from '../lib/bond-ranker.mjs';
import {verifyModel} from './squad-coop-probe.mjs';
import {metrics} from '../lib/joint-economy.mjs';
import {receiptOK} from '../lib/joint-resolution.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const load=f=>JSON.parse(readFileSync(f,'utf8'));
const save=(f,v)=>writeFileSync(f,JSON.stringify(v,null,2)+'\n');
const sha=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const batches=['replay','fresh','held','new'];
const specs=[['court',36,286300000],['leithanien',24,286350000]];
const arms=['standard','planned','specialist'];
const digest=signature['runs/desktop-lab/squad-10/model.json'];
const old=join(root,'runs/desktop/assessment041');
const scoped=join(old,'recruit/3813340068fe');
const broad=join(old,'simulation/951c1ae9dbbb');

function collect(model){
  assert.ok(signature['tools/squad-resolution.mjs']);
  const prev=load(join(scoped,'report.json')).provenance;
  assert.equal(prev.length,180);
  const rows=[],provenance=[];
  for(const [i,batch] of batches.entries())for(const [style,n,first] of specs){
    const summary=load(join(runDir,batch,style,'summary-'+n+'.json'));
    assert.equal(summary.seeds.length,n);
    const group=summary.seeds.map((seed,j)=>{
      const start=i?first+100000*i+500*j:seed;
      const key=batch+'/'+style+'/'+start+'.json';
      const file=join(runDir,key);
      const req={seed:start};
      if(!i)req.opening=load(join(root,'runs/desktop/assessment040/simulation/ec778ad98343',key)).games.planned.opening;
      const row=verifyRow(load(file),req);
      assert.equal(row.seed,seed);assert.equal(row.style,style);
      const {standard:b,planned:p,specialist:s}=row.games;
      if(i<3){
        const baseline=prev.find(v=>v.key===key);
        assert.equal(baseline.seed,seed);
        const source=join(baseline.rerun?scoped:broad,key);
        assert.equal(sha(source),baseline.sha256);
        const past=load(source).games.planned;
        for(const k of ['opening','win','alive','life','hidden','target','rounds','formed'])assert.deepEqual(b[k],past[k],key+': '+k);
        assert.deepEqual(b.logs.map(({receipts,...r})=>r),past.logs,key+' baseline trajectory');
      }
      if(s.first){
        assert.equal(s.first.score,rankScore(model,s.first.x));
        assert.equal(s.first.round,s.first.x[0]);
      }
      if(s.changes.length)assert.ok(s.first?.score>model.threshold);
      else for(const k of ['logs','target','win','alive','hidden','formed'])assert.deepEqual(s[k],p[k],key+' unchanged');
      provenance.push({key,seed,sha256:sha(file)});
      return {...row,batch};
    });
    assert.deepEqual(totals(group),summary);
    rows.push(...group);
  }
  const seeds=rows.map(r=>r.seed);
  assert.equal(new Set(seeds).size,240);
  checkHoldout(model,seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
  return {rows,provenance};
}

function stats(set){
  return Object.fromEntries(arms.map(arm=>{
    const games=set.map(r=>r.games[arm]),logs=games.flatMap(g=>g.logs);
    const margins=logs.map(r=>r.margin);
    return [arm,{...metrics(games),receipts:logs.filter(receiptOK).length,
      fullHand:logs.filter(r=>r.fullHand).length,dice:logs.flatMap(r=>r.substitutions??[]).length,
      windows:logs.flatMap(r=>r.mergeWindows??[]).length,minMargin:Math.min(...margins),
      minLeft:Math.min(...logs.map(r=>r.left))}];
  }));
}

export function report(){
  const model=verifyModel();
  const {rows,provenance}=collect(model);
  const cases=rows.filter(r=>r.games.specialist.first).map(({batch,seed,style,games:{specialist:s}})=>({
    batch,seed,style,mode:s.opening.modeId,...s.first,take:s.first.score>model.threshold
  }));
  const groups=batches.map(batch=>{
    const set=rows.filter(r=>r.batch===batch);
    return {batch,byArm:stats(set),byStyle:Object.fromEntries(specs.map(([k])=>[k,stats(set.filter(r=>r.style===k))]))};
  });
  const events=rows.flatMap(({batch,style,seed,games})=>arms.flatMap(arm=>games[arm].logs.flatMap(r=>{
    if(receiptOK(r)&&r.margin>=0&&!r.substitutions&&!r.mergeWindows)return [];
    return [{batch,seed,style,arm,round:r.round,left:r.left,margin:r.margin,receipt:r.receipts[0],
      dice:r.substitutions,windows:r.mergeWindows,exit:r.exit}];
  })));
  const byArm=stats(rows);
  const result={signature,live:false,deviceInputs:0,gamesPerArm:rows.length,byArm,groups,events,provenance,
    scope:'Local four-seat simulation, three computer teammates. Clock estimates only. Engine replies are not game UI receipts. Separate desktop adapter may select different actions.'};
  const packet={modelSha256:digest,live:false,seats:4,pairs:rows.length,cases,
    groups:groups.map(({batch,byArm:{specialist:s}})=>({
      batch,pairs:s.games,changed:s.adopted,rounds:s.rounds,shortfalls:s.shortfalls,expired:s.expired,
      fullHand:s.fullHand,unready:s.unready,dice:s.dice,confirmed:s.receipts
    }))};
  save(join(runDir,'report.json'),result);
  save(join(root,'client/data/squad-10-resolution-checks.json'),packet);
  return {byArm,scored:cases.length,above:cases.filter(r=>r.take).length,groups:packet.groups};
}
if(process.argv[1]===fileURLToPath(import.meta.url))console.log(report());
