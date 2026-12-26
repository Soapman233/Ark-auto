// Recreate the desktop candidate inputs from paired runs. Outcomes, scores
// and admission decisions must never be fields of a guard input.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {verifyTrial,summary} from './squad-joint-trial.mjs';
import {verifyModel} from './squad-coop-probe.mjs';
import {rankScore,checkHoldout} from '../lib/bond-ranker.mjs';
import {assess} from '../lib/squad-joint-guard.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const read=p=>JSON.parse(readFileSync(join(root,p),'utf8'));
const current=summary([]).signature;
export const folder='runs/desktop/assessment039/model/'+createHash('sha256').update(JSON.stringify(current)).digest('hex').slice(0,12);
export const target='client/data/squad-10-guard-checks.json';
const groups=[['court',36,286300000,'mode_multi_normal'],['leithanien',24,286350000,'mode_multi_funny']];
const styles=read('client/data/styles.json');

export function collect(){
  const model=verifyModel(),seeds=new Set(),cases=[],reports={};
  for(const [style,n,start,mode] of groups){
    const path=folder+'/'+style+'-'+start+'/';
    const ref=read(path+'summary-'+n+'.json');
    const spec=styles.find(s=>s.id===style);
    const rows=Array.from({length:n},(_,i)=>{
      const first=start+i*500;
      const row=verifyTrial(read(path+first+'.json'));
      assert.ok(!seeds.has(row.seed)&&row.seed>=first&&row.seed<first+500);
      seeds.add(row.seed);
      assert.deepEqual(row.signature,current);
      assert.deepEqual([row.mode,row.style,row.base.opening.bands.length,row.base.opening.bands[0]],
        [mode,style,4,spec.commander]);
      const q=row.guarded.scoreAt;
      if(q){
        const {round,phase,kind,name,x,score,accept:take}=q;
        assert.equal(rankScore(model,x),score);
        assert.equal(take,score>model.threshold);
        const inputs=[],expected=[];
        for(const c of row.guarded.checks){
          const {allow,seconds,reasons,...proposal}=c;
          assert.deepEqual(assess(spec,proposal),c);
          assert.ok(proposal.round>=round);
          inputs.push(proposal);
          expected.push({allow,seconds,reasons});
        }
        if(take)assert.deepEqual([inputs[0].round,inputs[0].kind,inputs[0].name],[round,kind,name]);
        cases.push({mode,style,seed:row.seed,round,phase,kind,name,x,inputs,score,take,expected});
      }
      return row;
    });
    assert.deepEqual(JSON.parse(JSON.stringify(summary(rows))),ref);
    reports[style]=ref;
  }
  checkHoldout(model,[...seeds],'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
  const trial={modelSha256:current.model,live:false,seats:4,pairs:seeds.size,cases};
  return {trial,reports};
}
if(process.argv[1]===fileURLToPath(import.meta.url)){
  const {trial,reports}=collect();
  writeFileSync(join(root,target),JSON.stringify(trial,null,2)+'\n');
  writeFileSync(join(root,folder,'verified.json'),JSON.stringify(reports,null,2)+'\n');
  console.log({folder,pairs:trial.pairs,scored:trial.cases.length,taken:trial.cases.filter(c=>c.take).length,
    steps:trial.cases.flatMap(c=>c.inputs).length,blocked:trial.cases.flatMap(c=>c.expected).filter(c=>!c.allow).length});
}
