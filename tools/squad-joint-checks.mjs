// Export just the first scored proposal in each offline pair. No player logs.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {verifyModel,aggregate} from './squad-coop-probe.mjs';
import {rankScore,checkHoldout} from '../lib/bond-ranker.mjs';

const root=new URL('../',import.meta.url);
const data=p=>readFileSync(new URL(p,root));
const read=p=>JSON.parse(data(p));
const sha=p=>createHash('sha256').update(data(p)).digest('hex');
export const fixture='client/data/squad-10-joint-checks.json';
export const groups=[
  ['mode_multi_normal','court',286110000],['mode_multi_funny','leithanien',286140000],
  ['mode_multi_normal','court',286240000],['mode_multi_funny','leithanien',286210000]
];

export function jointChecks(){
  const model=verifyModel(),cases=[],seeds=new Set();
  const modelSha256=sha('runs/desktop-lab/squad-10/model.json');
  const probe=sha('tools/squad-coop-probe.mjs');
  for(const [mode,style,first] of groups){
    const folder='runs/desktop-lab/squad-10-coop-probe/'+[mode,style,first].join('-')+'/';
    const s=read(folder+'summary-24.json');
    assert.deepEqual([s.local,s.live,s.seats,s.modelSha256,s.probe,s.mode,s.styleId,s.threshold,s.seeds.length],
      [true,false,4,modelSha256,probe,mode,style,model.threshold,24]);
    checkHoldout(model,s.seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
    const rows=s.seeds.map((seed,i)=>{
      assert.ok(!seeds.has(seed));
      seeds.add(seed);
      const row=read(folder+(first+i*500)+'.json');
      assert.deepEqual([row.mode,row.style,row.seed,row.probe],[mode,style,seed,probe]);
      assert.deepEqual(row.learned.opening,row.base.opening);
      const q=row.learned.scoreAt;
      assert.equal(row.learned.changes.length>0,Boolean(q?.accept));
      if(q){
        const {round,phase,kind,name,x}=q;
        const score=rankScore(model,x),take=score>model.threshold;
        assert.deepEqual([score,take],[q.score,q.accept]);
        cases.push({mode,style,seed,round,phase,kind,name,x,score,take});
      }
      return row;
    });
    for(const [key,value] of Object.entries(aggregate(rows)))assert.deepEqual(s[key],value);
  }
  return {modelSha256,live:false,seats:4,pairs:seeds.size,cases};
}
if(process.argv[1]===fileURLToPath(import.meta.url)){
  const out=jointChecks();
  writeFileSync(new URL(fixture,root),JSON.stringify(out,null,2)+'\n');
  console.log(out.pairs+' pairs, '+out.cases.length+' proposals, '+out.cases.filter(x=>x.take).length+' adopted');
}
