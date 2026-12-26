// Single-process parameter sweep. No connection to the device worker or existing runs.
import assert from 'node:assert/strict';
import {existsSync,readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {version} from '../lib/study.mjs';
import {designs,seedWindow,trainingCount,validationCount,select,summarize} from '../lib/native-style.mjs';
import {simulator} from '../lib/native-style-sim.mjs';

const styles=JSON.parse(readFileSync(new URL('../client/data/styles.json',import.meta.url),'utf8'));
const dir=new URL('../runs/desktop-lab/styles/',import.meta.url);
mkdirSync(dir,{recursive:true});
function save(key,obj){
  const path=new URL(key+'.json',dir),json=JSON.stringify(obj,null,2)+'\n';
  if(existsSync(path)){
    assert.ok(readFileSync(path,'utf8')===json,'重放结果发生变化，已保留原存档 '+key);
    return;
  }
  writeFileSync(path,json,{flag:'wx'});
}
const lab=await simulator();
const report={version,modeId:'mode_single_20',model:'alpha_econ 0.3.1',placement:'engine',
  deployment:false,trainingCount,validationCount,arms:{}};
const taken=new Set();
for(const [id,design] of Object.entries(designs)){
  const style=styles.find(s=>s.id===id);
  async function collect(phase,count,variants){
    const first=seedWindow(id,phase),rows=[];
    for(let seed=first;rows.length<count;seed++){
      assert.ok(seed<first+10000,'公开卡池样本不足');
      if(!lab.eligible(style,seed))continue;
      assert.ok(!taken.has(seed));taken.add(seed);
      const out=await lab.paired(style,seed,variants);
      rows.push({phase,id,seed,out});
      console.log(id,phase,seed,Object.entries(out).map(([k,v])=>[k,v.passed,v.target,v.changes.length].join('/')).join(' '));
    }
    save(id+'-'+phase,rows);
    return rows;
  }
  const train=await collect('train',trainingCount,design.choices);
  const fit=select(id,train);
  save(id+'-fit',fit);
  const valid=await collect('valid',validationCount,[fit.choice]);
  const base=summarize(valid.map(r=>r.out.base));
  const selected=summarize(valid.map(r=>r.out[fit.choice]));
  report.arms[id]={commander:style.commander,target:design.target,fit,
    trainSeeds:train.map(r=>r.seed),validSeeds:valid.map(r=>r.seed),valid:{base,selected}};
}
save('summary',report);
console.log('Finished offline trials',taken.size);
