// Offline analysis only. No controller, action executor, session joining or device I/O.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, mkdirSync, existsSync, readdirSync} from 'node:fs';
import {join, resolve, basename} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {buildShadow, loadEngine} from '../.runtime/ark-full/ArkHarness/bridge/sidecar.mjs';
import {bridge, context, placed, times} from './squad-shadow.mjs';
import {verified, matchesDesktop, matchesPrediction, stateErrors} from './squad-live.mjs';
import {features, tag, create} from '../lib/squad-plan.mjs';
import {rankScore, validateRanker} from '../lib/bond-ranker.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const kit=join(root,'.runtime/ark-full/ArkHarness');
const desktop=join(root,'runs/desktop');
const version='act3autochess@V3_1_1';
const checkpoint=join(kit,'models/alpha-ark/econ-v0.3.0');
const styles=JSON.parse(readFileSync(join(root,'client/data/styles.json'),'utf8'));
const sha=data=>createHash('sha256').update(data).digest('hex');
const json=file=>JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,''));
const phaseOf=row=>row.decision==='prep'?'econ':
  ['recruitment reward','pager reward'].includes(row.decision)?'offer':null;

export function candidates(dir){
  if(!existsSync(dir))return [];
  return readdirSync(dir,{withFileTypes:true})
    .filter(e=>e.isDirectory()&&/^game\d+$/.test(e.name))
    .map(e=>join(dir,e.name,'decisions.jsonl')).filter(existsSync).sort();
}

function inputs(){
  const files=[];
  for(const name of readdirSync(desktop).sort()){
    const dir=join(desktop,name);
    if(!existsSync(join(dir,'request.json')))continue;
    const req=json(join(dir,'request.json'));
    if(req.mode!=='joint'||!['adb','pc'].includes(req.device))continue;
    const status=existsSync(join(dir,'status.json'))?json(join(dir,'status.json')):{};
    for(const file of candidates(join(dir,'live/alpha-ark'))){
      files.push({file,source:req.device,style:status.style??req.style,selection:'recorded'});
    }
  }
  // No original style metadata on the earlier PC recordings. Label the
  // comparison as exploratory, never as a historic specialist choice.
  for(const file of candidates(join(kit,'logs/live/alpha-ark'))){
    files.push({file,source:'pc',style:'court',selection:'exploratory'});
  }
  return files;
}

export function diagnostic(row, style, previousRound){
  const {match:m,self:s,config}=row.state;
  const reasons=[];
  if(!/^mode_multi_(funny|normal|hard|abyss)$/.test(config.modeId))reasons.push('notJoint');
  if(m.round!==row.round)reasons.push('roundMismatch');
  if(s.bandId!==style.commander)reasons.push('commanderMismatch');
  // A drawn incomplete add-on can still gain layers. Only GameData can
  // decide whether this bond is truly unavailable under the active rules.
  if(m.round>1&&previousRound!==m.round-1)reasons.push('missingPriorLayout');
  return reasons;
}

function replayable(row){
  const phase=phaseOf(row);
  return phase&&row.alphaArk?.action&&row.state?.config?.modeId?.startsWith('mode_multi_');
}

async function replay(E,predict,model,style,rows){
  const events=[],history=[],changes=[],latencies=[];
  const control=create(style,'full',changes,history,null,(...args)=>score(...args));
  const first=rows[0].state;
  const identity=st=>JSON.stringify([st.config.modeId,st.self?.bandId,st.match?.stageId,st.match?.bossId,
      [...(st.match?.disabledBonds??[])].sort()]);
  const signature=identity(first);
  let current,ctx,score,divergence=null,parity=0,layouts=0,broken=false,checked=0,missingCore;
  for(const row of rows){
    const {state,round:r}=row,phase=phaseOf(row),mode=state.config.modeId;
    const rec={line:row.line,round:r,phase,issues:diagnostic(row,style,history.at(-1)?.r)};
    events.push(rec);
    const errors=stateErrors(state,mode,phase);
    if(!('result' in row))errors.push('missingReceipt');
    if(identity(state)!==signature||r<current)errors.push('differentGame');
    if(r!==current){current=r;ctx=context();broken=false;}
    const before=ctx.get();
    ctx.record(row);
    if(errors.length||rec.issues.includes('notJoint')||rec.issues.includes('roundMismatch')){
      rec.issues.push(...errors);broken=true;continue;
    }
    const shadow=buildShadow(E,state,{encodingOnly:true});
    try{
      const {m,ps}=shadow;
      assert.equal(m.gd.modeId,mode);
      assert.equal(m.round,r);
      if(!missingCore){
        const inShop=new Set([...m.pool.entries.keys()].map(id=>m.gd.chess(id).name));
        missingCore=style.core.filter(name=>!inShop.has(name));
      }
      if(missingCore.length)rec.issues.push('notInOrdinaryPool');
      const start=performance.now();
      const p=await predict(E,shadow,{path:checkpoint,state,phase,...before});
      latencies.push(performance.now()-start);
      score=p.scoreLineup;
      rec.baselineMatched=matchesPrediction(p,row.alphaArk);
      if(rec.baselineMatched)parity++;
      else{rec.issues.push('baselineMismatch');broken=true;}
      if(!m.bondPlayable(style.main)&&!rec.issues.includes('targetUnavailable'))rec.issues.push('targetUnavailable');
      if(broken||divergence)continue;
      const best=p.logits.indexOf(Math.max(...p.logits));
      // Observe the specialist's first change without feeding a hypothetical
      // transaction into the following recorded observation.
      const index=control.pick(m,ps,p.candidates,p.logits,best);
      checked++;
      if(!control.metrics().first&&!matchesDesktop(p.candidates[index].act,{
        desktopAction:p.candidates[index].act,desktopCommand:row.command
      }))rec.issues.push('desktopOverride');
      let where=phase;
      if(!control.metrics().first&&row.command?.name==='end'){
        const after=placed(state,row.result);
        if(!after||row.result?.ready?.startedRound!==r){
          rec.issues.push('unverifiedLayout');broken=true;continue;
        }
        const layout=buildShadow(E,after,{encodingOnly:true});
        try{
          assert.equal(layout.m.gd.modeId,mode);
          control.layout(layout.m,layout.ps);
          layouts++;where='layout';
        }finally{layout.m.dispose();}
      }
      const q=control.metrics().first;
      if(q){
        divergence={line:row.line,round:r,where,kind:q.kind,name:q.name,issues:[...rec.issues]};
        // Prior HP is an input feature. Never substitute the current HP
        // when a capture starts in the middle of a run.
        if(!rec.issues.length){
          const value=rankScore(model,q.x);
          assert.ok(Number.isFinite(value));
          Object.assign(divergence,{score:value,aboveThreshold:value>model.threshold});
        }
      }
    }finally{shadow.m.dispose();}
  }
  const count=flag=>events.filter(e=>e.issues.includes(flag)).length;
  return {mode:first.config.modeId,band:first.self.bandId,style:style.id,
    rounds:[...new Set(rows.map(r=>r.round))],records:rows.length,
    reconstructed:latencies.length,parity,checked,layouts,missingCore,
    targetUnavailable:count('targetUnavailable'),desktopOverride:count('desktopOverride'),
    commanderMismatch:count('commanderMismatch'),missingPriorLayout:count('missingPriorLayout'),
    inferenceMs:times(latencies),divergence,events};
}

export async function audit(bundle){
  const report={batch:'squad-10',trainingMode:'mode_single_20',live:false,deviceInputs:0,
    selection:'first disagreement only, each fragment independent',segments:[]};
  const path=join(root,'runs/desktop-lab/squad-10/model.json');
  report.modelSha256=sha(readFileSync(path));
  if(bundle){
    const packaged=join(bundle,'client/data/lab/model.json');
    assert.equal(sha(readFileSync(packaged)),report.modelSha256,'different packaged weights');
    report.checkedBundle=basename(bundle);
  }
  process.env.ARK_ENGINE_VERSION=version;
  const E=await loadEngine(join(kit,'engines/newsim-lifted'));
  assert.equal(E.data.config.version.id,version);
  const predict=await bridge();
  const seen=new Set(),models=new Map();
  for(const {file,source,style:id,selection} of inputs()){
    const data=readFileSync(file,'utf8').trim();
    const digest=sha(data);
    if(!data||seen.has(digest))continue;
    seen.add(digest);
    const rows=data.split(/\r?\n/).map((s,i)=>({...JSON.parse(s),line:i+1})).filter(replayable);
    if(!rows.length)continue;
    if(!['court','leithanien'].includes(id)){
      report.segments.push({source,selection,digest,style:id,unsupported:true,records:rows.length});
      continue;
    }
    if(!models.has(id)){
      const model=verified(id);
      assert.equal(model.specialist,tag);
      validateRanker(model,features);
      models.set(id,model);
    }
    const style=styles.find(s=>s.id===id);
    const result=await replay(E,predict,models.get(id),style,rows);
    report.segments.push({source,selection,digest,...result});
  }
  assert.ok(report.segments.length,'no recorded multiplayer economic decisions');
  return report;
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  const report=await audit(process.argv[2]?resolve(process.argv[2]):null);
  const dir=join(root,'runs/desktop-lab/squad-shadow');
  mkdirSync(dir,{recursive:true});
  writeFileSync(join(dir,'squad-10-joint.json'),JSON.stringify(report,null,2)+'\n');
  for(const seg of report.segments){
    const {events,digest,inferenceMs,...info}=seg;
    console.log(JSON.stringify(info));
  }
}
