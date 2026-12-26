// Rerun recorded inputs without a device. A changed ban list is a sensitivity
// check only: later observations and choices are still from the real game.
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {isDeepStrictEqual as equal} from 'node:util';
import {openSession} from './squad-live.mjs';

const [directory,...bans]=process.argv.slice(2);
const rows=readFileSync(join(directory,'trial.jsonl'),'utf8').trim().split('\n').map(line=>JSON.parse(line));
const {mode,style,modelSha256}=rows[0].reply;
const handle=await openSession(style,mode);
const summary={mode,style,modelSha256,additionalBans:bans,steps:0,compared:0,identical:0,
  replayDrift:[],actionsChanged:[],scoreChanges:[],maxProbabilityChange:0,maxValueChange:0};
for(const [idx,row] of rows.entries()){
  if(!row.request)continue;
  const req=structuredClone(row.request);
  if(req.state&&bans.length){
    const match=req.state.match;
    match.disabledBonds=[...new Set([...match.disabledBonds,...bans])].sort();
  }
  const a=row.reply,b=await handle(req);
  if(a.modelSha256!==b.modelSha256)throw Error('checkpoint changed');
  summary.steps++;
  const difference={line:idx+1,round:a.round,phase:a.phase};
  // Filtering nested elapsed times would obscure drift. Compare decisions,
  // input vectors, proposed commands, and reasons directly, omitting timers.
  const fields=['modelSha256','mode','ok','scored','take','commands','first','blocked','baseline','layout'];
  const drift=fields.filter(k=>!equal(a[k],b[k]));
  if(!drift.length)summary.identical++;
  else if(!bans.length)summary.replayDrift.push({...difference,fields:drift});
  if(!equal(a.first,b.first)&&(a.scored||b.scored)){
    summary.scoreChanges.push({...difference,original:a.first?.score,replayed:b.first?.score});
  }
  if(!a.baseline||!b.baseline)continue;
  summary.compared++;
  for(const k of ['probability','value']){
    const key=k==='value'?'maxValueChange':'maxProbabilityChange';
    summary[key]=Math.max(summary[key],Math.abs(a.baseline[k]-b.baseline[k]));
  }
  if(!equal(a.baseline.action,b.baseline.action)){
    summary.actionsChanged.push({...difference,actual:a.baseline.action,replay:b.baseline.action,
      pActual:a.baseline.probability,pReplay:b.baseline.probability});
  }
}
console.log(JSON.stringify(summary,null,2));
if(summary.replayDrift.length)process.exitCode=1;
