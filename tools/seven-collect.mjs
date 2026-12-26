// Select archived situations using only facts that were available at the decision.
import assert from 'node:assert/strict';
import {get,freeze,archive,runJobs,parent} from '../lib/seven-archive.mjs';
import {openSix} from '../lib/silver-six.mjs';
import {varietyFromRow} from '../lib/bond-variety.mjs';
import {sustainPlans} from '../lib/silver-sustain.mjs';

const data=archive(),court=[],pools=new Map();
for(const p of data.values()){
  if(p.review?.eligible&&p.alternative.court.slice(0,12).some(c=>c.full&&c.behind==='凛御银灰')){
    court.push(p.seed);
    continue;
  }
  if(openSix(parent,p.decision).take)continue;
  const state=varietyFromRow(p.baseline.rounds[11],p.baseline.bans);
  if(!state||state.layers<270)continue;
  if(!pools.has(state.target))pools.set(state.target,[]);
  pools.get(state.target).push(p.seed);
}
const jobs=court.map(seed=>({seed,forceBuild:true,kind:'court',plans:['base',...sustainPlans]}));
const split={court:{train:[],valid:[]},variety:{train:[],valid:[]}};
court.forEach((s,i)=>split.court[i%4===3?'valid':'train'].push(s));
for(const seeds of pools.values()){
  // Deterministic stratified quota, independent of final results.
  const choose=seeds.toSorted((a,b)=>(Math.imul(a,2654435761)>>>0)-(Math.imul(b,2654435761)>>>0)).slice(0,36);
  choose.forEach((seed,i)=>{
    jobs.push({seed,kind:'variety',plans:['base','guard','push']});
    split.variety[i%4===3?'valid':'train'].push(seed);
  });
}
freeze('split',split);
console.log('historical branches',court.length,jobs.length-court.length);
await runJobs('branches',jobs);
for(const j of jobs){
  const p=data.get(j.seed),result=get('branches/'+j.seed),b=result.results.base;
  assert.equal(b.points.route.kind,j.kind);
  if(j.kind==='variety'){
    assert.deepEqual(b.points.route.state,varietyFromRow(p.baseline.rounds[11],p.baseline.bans));
    assert.deepEqual(b.alternative.rounds,p.baseline.rounds);
  }else{
    assert.deepEqual(b.alternative.rounds.slice(0,13),p.alternative.rounds.slice(0,13));
  }
}
console.log('reference checks passed',jobs.length);
