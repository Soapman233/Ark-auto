import {readFileSync,readdirSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {audit,squadIndex} from '../lib/squad-audit.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {metrics} from '../lib/relay-fit.mjs';
import assert from 'node:assert/strict';

export function accept(dir,phase='valid'){
  const result=audit(dir,phase);
  const model=JSON.parse(readFileSync(join(dir,'model.json'),'utf8'));
  const checks=[],exceptions=[];
  for(const f of readdirSync(join(dir,'rows')).filter(k=>k.startsWith(phase+'-')&&k.endsWith('.json')).sort()){
    const {id,seed,out:{base,learned:v}}=JSON.parse(readFileSync(join(dir,'rows',f),'utf8'));
    if(v.first){
      const score=rankScore(model,v.first.x);
      checks.push({style:id,x:v.first.x,score,take:score>threshold});
    }
    const a=metrics(base),b=metrics(v);
    const keys=['win','both','formedBoth','targetHigh','high','cap'];
    const lost=keys.filter(k=>a[k]>b[k]),gained=keys.filter(k=>a[k]<b[k]);
    if(lost.length||gained.length)exceptions.push({id,seed,lost,gained,from:base.target,to:v.target,
      action:v.changes[0],swaps:v.changes.filter(c=>c.kind==='clear')});
  }
  const save=(file,obj)=>writeFileSync(join(dir,file+'.json'),JSON.stringify(obj,null,2)+'\n');
  save(phase+'-checks',checks);
  save(phase+'-changes',exceptions);
  save(phase+'-result',result);
  for(const [id,{base,learned:v}] of Object.entries(result.byStyle)){
    console.log(id,{pass:result.stylePass[id],interventions:v.changed,growing:v.growing,
      main:[base.win,v.win],both:[base.both,v.both],formed:[base.formedBoth,v.formedBoth],high:[base.targetHigh,v.targetHigh],
      max:[base.max,v.max],lost:[v.mainLoss,v.bothLoss,v.formedLoss,v.highLoss]});
  }
  console.log({pass:result.pass,checks:checks.length,onnx:result.onnx});
  return result;
}
if(process.argv[1]===fileURLToPath(import.meta.url)){
  const index=squadIndex(process.argv[2]);
  accept(resolve('runs/desktop-lab/squad-'+index),process.argv[3]??'valid');
}
