// Validate each replay against its preselected opening and export only the
// first proposal vectors to the desktop. No traces or future outcomes are inputs.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {checkHoldout,rankScore} from '../lib/bond-ranker.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {verifyModel} from './squad-coop-probe.mjs';
import {runDir,signature,totals,verifyRow} from './squad-economy.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const load=f=>JSON.parse(readFileSync(f,'utf8'));
const previous=join(root,'runs/desktop/assessment039/model/95c2fe431e00');
export const fixture=join(root,'client/data/squad-10-economy-checks.json');
export function report(){
  const model=verifyModel();
  const cases=[],all=[],groups=[];
  for(const batch of ['replay','fresh']){
    const rows=[];
    for(const [style,first,n] of [['court',286300000,36],['leithanien',286350000,24]]){
      const d=join(runDir,batch,style),group=[];
      for(let i=0;i<n;i++){
        const old=load(join(previous,style+'-'+first,(first+500*i)+'.json'));
        const req=batch==='fresh'?{seed:first+100000+500*i}:{seed:old.seed,opening:old.base.opening};
        const row=verifyRow(load(join(d,req.seed+'.json')),req);
        assert.equal(row.style,style);
        const {planned:p,specialist:s}=row.games;
        if(!s.changes.length){
          for(const k of ['logs','win','hidden','target','formed','life'])assert.deepEqual(s[k],p[k]);
        }
        if(s.first){
          const {name,kind,round,x,score}=s.first;
          assert.equal(round,x[0]);
          assert.equal(score,rankScore(model,x));
          assert.ok(!s.changes.length||score>threshold);
          cases.push({batch,style,seed:row.seed,mode:s.opening.modeId,name,kind,round,x,score,take:score>threshold});
        }else assert.equal(s.changes.length,0);
        group.push(row);
      }
      assert.deepEqual(totals(group),load(join(d,'summary-'+n+'.json')));
      rows.push(...group);
    }
    const {byArm}=totals(rows);
    const changes=rows.filter(r=>r.games.specialist.changes.length).map(({seed,style,games:g})=>({
      seed,style,changes:g.specialist.changes.length,first:g.specialist.first.name,
      target:[g.planned.target,g.specialist.target],main:[g.planned.win,g.specialist.win],
      hidden:[g.planned.hidden,g.specialist.hidden]
    }));
    const shorts=rows.flatMap(r=>['standard','planned','specialist'].flatMap(k=>
      r.games[k].logs.filter(e=>e.margin<0).map(e=>({seed:r.seed,arm:k,round:e.round,margin:e.margin}))));
    groups.push({batch,byArm,changes,shorts});
    all.push(...rows);
  }
  const seeds=all.map(r=>r.seed);
  assert.equal(new Set(seeds).size,120);
  checkHoldout(model,seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
  const bundle={live:false,seats:4,modelSha256:signature['runs/desktop-lab/squad-10/model.json'],
    pairs:all.length,cases,groups:groups.map(({batch,byArm:{specialist:s}})=>({
      batch,pairs:s.games,changed:s.adopted,rounds:s.rounds,shortfalls:s.shortfalls,expired:s.expired
    }))};
  return {details:{...totals(all),groups},bundle};
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  const {details,bundle}=report();
  writeFileSync(join(runDir,'report.json'),JSON.stringify(details,null,2)+'\n');
  writeFileSync(fixture,JSON.stringify(bundle,null,2)+'\n');
  console.log(runDir,bundle.pairs,bundle.cases.length,bundle.groups);
}
