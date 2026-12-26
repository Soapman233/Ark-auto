// Run once under --import ./tools/squad-pressure.mjs to check all broad
// controls; then under --import ./tools/squad-recruit.mjs to adjudicate the
// scoped reruns and evaluate pre-action decisions on the third, held batch.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {runDir,signature,verifyRow,totals} from './squad-economy.mjs';
import {checkHoldout,rankScore} from '../lib/bond-ranker.mjs';
import {verifyModel} from './squad-coop-probe.mjs';
import {metrics} from '../lib/joint-economy.mjs';
import {retest} from '../lib/joint-recruit.mjs';
import {fitCalibration,chooseTrajectory,evaluateScore,utility} from '../lib/joint-calibration.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const out=join(root,'runs/desktop/assessment041');
const broad=join(out,'simulation/951c1ae9dbbb');
const controls=join(root,'runs/desktop/assessment040/simulation/ec778ad98343');
const loaded=f=>JSON.parse(readFileSync(f,'utf8'));
const sha=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const exported=(f,x)=>writeFileSync(f,JSON.stringify(x,null,2)+'\n');
const batches=['replay','fresh','held'];
const specs=[['court',36,286300000],['leithanien',24,286350000]];
const digest=signature['runs/desktop-lab/squad-10/model.json'];
const fileManifest=join(broad,'verified.json');
const sampleFile=join(root,'client/data/squad-10-pressure-checks.json');
function compare(a,b){
  for(const key of ['opening','win','hidden','alive','life','target','formed','logs','rounds']){
    assert.deepEqual(a[key],b[key],key+' mismatch');
  }
}
function scoreCheck(r,model){
  const {planned:p,specialist:s,explore:e}=r.games;
  assert.deepEqual(s.first,e.first);
  if(s.first){
    assert.equal(s.first.score,rankScore(model,s.first.x));
    assert.equal(s.first.round,s.first.x[0]);
  }else assert.ok(!s.changes.length&&!e.changes.length);
  compare(s,s.first?.score>model.threshold?e:p);
  if(!e.changes.length)compare(e,p);
}
function readAll(model,scoped){
  const hashes=scoped?loaded(fileManifest).hashes:{};
  const rows=[],provenance=[];
  for(const [index,batch] of batches.entries())for(const [style,size,first] of specs){
    const dir=join(broad,batch,style);
    const original=loaded(join(dir,'summary-'+size+'.json'));
    assert.equal(original.seeds.length,size);
    const controlsForGroup=[],updated=[];
    for(let i=0;i<size;i++){
      const seed=original.seeds[i];
      const key=batch+'/'+style+'/'+(index?first+100000*index+500*i:seed)+'.json';
      const file=join(broad,key);
      const req=index?{seed:first+100000*index+500*i}:{seed,opening:loaded(join(controls,key)).games.planned.opening};
      if(scoped)assert.equal(sha(file),hashes[key]);
      else hashes[key]=sha(file);
      const old=loaded(file);
      assert.equal(old.seed,seed);assert.equal(old.style,style);
      if(index<2){
        const prev=loaded(join(controls,key));
        assert.equal(old.seed,prev.seed);
        compare(old.games.standard,prev.games.planned);
      }
      const rerun=scoped&&retest(old);
      const chosen=rerun?loaded(join(runDir,key)):old;
      if(!scoped||rerun)verifyRow(chosen,req);
      assert.equal(chosen.style,style);assert.equal(chosen.seed,seed);
      if(rerun){
        compare(chosen.games.standard,old.games.standard);
        updated.push(chosen);
      }
      controlsForGroup.push(old);
      scoreCheck(chosen,model);
      rows.push({...chosen,batch});
      provenance.push({key,seed,rerun,sha256:rerun?sha(join(runDir,key)):hashes[key]});
    }
    if(!scoped)assert.deepEqual(totals(controlsForGroup),original);
    if(updated.length)assert.deepEqual(totals(updated),loaded(join(runDir,batch,style,'subset-'+updated.length+'.json')));
  }
  const seeds=rows.map(r=>r.seed);
  assert.equal(new Set(seeds).size,180);
  checkHoldout(model,seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
  if(!scoped)exported(fileManifest,{signature,hashes});
  return {rows,provenance};
}
function armStats(games){
  const stats=metrics(games);
  const stops=games.flatMap(g=>g.logs).filter(r=>r.fullHand);
  const pressure=games.flatMap(g=>g.logs).filter(r=>r.actions.some(a=>a.offerCount>0&&!['offer','skipOffer'].includes(a.name)));
  return {...stats,fullHand:stops.length,unknown:stops.filter(r=>r.fullHand.reason==='unknownRecruit'&&
    r.fullHand.left>r.fullHand.budget+r.fullHand.floor).length,
    pendingOther:pressure.length};
}
function arms(rows){
  return Object.fromEntries(['standard','planned','specialist','explore'].map(k=>[k,armStats(rows.map(r=>r.games[k]))]));
}
export function exportTrial(){
  const model=verifyModel();
  const scoped=!!signature['tools/squad-recruit.mjs'];
  const {rows,provenance}=readAll(model,scoped);
  if(!scoped)return {scope:'control',count:rows.length};
  const training=rows.filter(r=>r.batch!=='held'),test=rows.filter(r=>r.batch==='held');
  const cal=fitCalibration(training,digest);
  const trainingFile=join(out,'calibration.json');
  exported(trainingFile,{...cal,algorithm:sha(join(root,'lib/joint-calibration.mjs'))});
  const adjusted=test.map(r=>chooseTrajectory(cal,r));
  const candidates=rows.filter(r=>r.games.specialist.first);
  const cases=candidates.map(({batch,seed,style,games:{specialist:s}})=>({
    batch,seed,style,mode:s.opening.modeId,...s.first,take:s.first.score>model.threshold
  }));
  const groups=batches.map(batch=>{
    const set=rows.filter(r=>r.batch===batch),byArm=arms(set);
    const scored=set.filter(r=>r.games.specialist.first).map(r=>{
      const {planned:p,specialist:s,explore:e}=r.games;
      return {seed:r.seed,style:r.style,score:s.first.score,round:s.first.round,operator:s.first.name,
        adjusted:batch==='held'?evaluateScore(cal,s.first.score):null,changed:s.changes.length,
        possible:e.changes.length,utility:utility(p,e),target:[p.target,e.target],alive:[p.alive,e.alive],
        win:[p.win,e.win],hidden:[p.hidden,e.hidden]};
    });
    const stops=set.flatMap(r=>r.games.planned.logs.filter(e=>e.fullHand).map(e=>({
      seed:r.seed,style:r.style,round:e.round,stop:e.fullHand,target:[r.games.standard.target,r.games.planned.target],
      initialLeft:r.games.standard.logs.find(a=>a.round===e.round)?.left
    })));
    const risks=set.flatMap(r=>Object.entries(r.games).flatMap(([arm,g])=>
      g.logs.filter(e=>e.margin<0||!e.ready).map(e=>({seed:r.seed,round:e.round,arm,margin:e.margin,ready:e.ready}))));
    return {batch,byArm,scored,stops,risks,byStyle:Object.fromEntries(specs.map(([s])=>[s,arms(set.filter(r=>r.style===s))]))};
  });
  const report={signature,live:false,deviceInputs:0,gamesPerArm:rows.length,byArm:arms(rows),groups,
    provenance,reruns:provenance.filter(p=>p.rerun).length,calibration:{sha256:sha(trainingFile),
      trainedOpenings:training.length,labels:cal.training.length,held:armStats(adjusted)},
    scope:'Estimated cold clock. Three simulated teammates. The held calibration chooses between two complete guarded continuations using the first pre-action score only.'};
  exported(join(runDir,'report.json'),report);
  const packet={modelSha256:digest,live:false,seats:4,pairs:rows.length,cases,
    groups:groups.map(({batch,byArm:{standard:b,specialist:s}})=>({
      batch,pairs:s.games,changed:s.adopted,rounds:s.rounds,shortfalls:s.shortfalls,expired:s.expired,
      fullHand:s.fullHand,unready:s.unready,baselineShortfalls:b.shortfalls,baselineRounds:b.rounds
    }))};
  exported(sampleFile,packet);
  return {directory:runDir,scored:cases.length,taken:cases.filter(c=>c.take).length,
    reruns:report.reruns,groups:packet.groups,calibration:report.calibration};
}
if(process.argv[1]===fileURLToPath(import.meta.url))console.log(exportTrial());
