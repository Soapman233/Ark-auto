// Fixed first-disagreement policy. One seed, one labelled treatment.
// A held-out treatment is the exact counterfactual of accepting that one change.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {ids,schema as raw} from './desktop_alliance.mjs';
// The simulator can see queued offers and internal links. Their effect on
// logit margins is not reproducible from a screen. Keep gaps in raw evidence
// for diagnostics but never give them to the fitted model.
const schema=raw.filter(k=>k!=='gap');
const inputs=x=>x.filter((_,i)=>raw[i]!=='gap');
import {definitions} from './desktop_squad_rules.mjs';
const root=new URL('../',import.meta.url);
const read=p=>readFileSync(new URL(p,root));
const sha=b=>createHash('sha256').update(b).digest('hex');
const json=p=>JSON.parse(read(p));
const mode='mode_multi_abyss',band='band_bonus';
const home='runs/desktop-lab/alliance-13/';
const [train='16',valid='8',output='full']=process.argv.slice(2);
assert.ok(/^[a-zA-Z0-9_-]+$/.test(output));
assert.ok([+train,+valid].every(n=>Number.isSafeInteger(n)&&n>=0&&n<=400)&&+train>0);
const path=home+output+'/';
mkdirSync(new URL(path,root),{recursive:true});
const put=(k,v)=>writeFileSync(new URL(path+k,root),v);
const styles=json('client/data/styles.json').filter(s=>s.status==='rules');
const index=Object.fromEntries(styles.map(s=>[s.id,s]));
assert.deepEqual([...ids].sort(),Object.keys(index).sort());
const probe=sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs',
  'tools/desktop_squad_rules.mjs','client/data/styles.json','lib/relay-coop.mjs','lib/desktop-onnx.mjs',
  'lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(p=>sha(read(p))).join(''));
const seen=new Set();
function rows(n,split){
  return Array.from({length:n*ids.length},(_,i)=>{
    const start=(split==='train'?446000000:449000000)+500*i;
    const raw=read(home+mode+'-'+band+'/'+start+'.json'),row=JSON.parse(raw);
    assert.ok(row.probe===probe&&row.mode===mode&&row.band===band&&row.opening.bands[0]===band);
    assert.ok(row.start===start&&row.split===split&&row.style===ids[i%ids.length]);
    assert.ok(Number.isSafeInteger(row.seed)&&row.seed>=start&&row.seed<start+500&&!seen.has(row.seed));
    seen.add(row.seed);
    assert.equal(!!row.first,!!row.guided);
    if(row.first){
      const x=row.first.x;
      assert.ok(x.length===schema.length+1&&x.every(Number.isFinite)&&x[0]===1);
      assert.deepEqual(x.slice(-ids.length),ids.map(id=>+(id===row.style)));
      assert.equal(row.first.fixture.state.config.modeId,mode);
    }
    for(const y of [row.base,row.guided].filter(Boolean)){
      assert.ok(y.decisions>0&&y.layouts>0&&Number.isFinite(utility(y)));
    }
    return {...row,sha256:sha(raw)};
  });
}
function utility(y){
  return 12*Number(y.win)+8*Number(y.hidden)+3*Number(y.alive)+.1*y.seatRounds+
    4*Number(y.formed&&y.win)+1*Number(y.ever&&y.win)+.25*y.cores+
    2*Number(y.target>500&&y.win)+Math.min(y.target,1000)/250;
}
const dot=(x,w)=>w.reduce((a,v,i)=>a+x[i]*v,0);
const training=rows(+train,'train'),samples=training.filter(r=>r.first);
const data=samples.map(r=>({x:inputs(r.first.x),y:utility(r.guided)-utility(r.base)}));
// Solve (X'X+lambda I)w = X'y by positive-definite elimination.
const l2=4,threshold=0.25;
const a=schema.map((_,i)=>[...schema.map((_,j)=>data.reduce((s,p)=>s+p.x[i]*p.x[j],i===j?l2:0)),
  data.reduce((s,p)=>s+p.x[i]*p.y,0)]);
for(let i=0;i<a.length;i++){
  const pivot=a[i][i];
  assert.ok(Number.isFinite(pivot)&&pivot>0);
  a[i]=a[i].map(v=>v/pivot);
  for(let j=0;j<a.length;j++)if(j!==i){
    const f=a[j][i];a[j]=a[j].map((v,k)=>v-f*a[i][k]);
  }
}
const weights=a.map(row=>row.at(-1));
const counts=Object.fromEntries(ids.map(id=>[id,samples.filter(r=>r.style===id).length]));
const model={plan:'alliance-13',policy:'score-only',mode,band,schema,weights,l2,threshold,counts,
  training:training.length,pairs:data.length,
  positive:data.filter(r=>r.y>0).length,negative:data.filter(r=>r.y<0).length,probe,
  trainingSha256:sha(training.map(r=>r.sha256).join('')),catalogSha256:sha(read('client/data/styles.json')),
  proposalSha256:sha(read('tools/desktop_alliance.mjs')),fitterSha256:sha(read('tools/fit-alliance.mjs'))};
const bytes=JSON.stringify(model,null,2)+'\n';
put('model.json',bytes);
const test=rows(+valid,'valid');
function summary(rows){
  const sum=fn=>rows.reduce((n,v)=>n+Number(fn(v)),0);
  const score=r=>r.first?dot(inputs(r.first.x),weights):null;
  const take=r=>!!counts[r.style]&&!!r.first&&score(r)>threshold;
  const chosen=r=>take(r)?r.guided:r.base;
  function totals(fn){
    return Object.fromEntries(['win','hidden','alive','formed','ever','target','cores','highWin','formedWin'].map(k=>[k,
      sum(r=>k==='highWin'?fn(r).win&&fn(r).target>500:k==='formedWin'?fn(r).win&&fn(r).formed:fn(r)[k])]));
  }
  return {n:rows.length,pairs:sum(r=>!!r.first),accepted:sum(take),
    lostWins:sum(r=>r.base.win&&!chosen(r).win),lostHidden:sum(r=>r.base.hidden&&!chosen(r).hidden),
    base:totals(r=>r.base),model:totals(chosen),unconditional:totals(r=>r.guided??r.base)};
}
const detail=ids.map(id=>({id,name:index[id].name,condition:definitions[id],training:counts[id],...summary(test.filter(r=>r.style===id))}));
const result={offline:true,live:false,seats:4,model:sha(bytes),testSha256:sha(test.map(r=>r.sha256).join('')),
 training:training.length,samples:data.length,holdout:summary(test),styles:detail};
put('report.json',JSON.stringify(result,null,2)+'\n');
const comparison=(r,k)=>r.base[k]+'→'+r.model[k];
put('report.md',['# 终极模拟 · 复奏 · 13 流派经济评分','',
 '本地四席模拟，另三席使用引擎机器人。每局仅检验首个合法经济分歧。采用估算耗时，不含识别、联网和点击。模型在客户端只评分，不改动作。',
 '','训练开局 '+training.length+' 个，有可比动作的 '+samples.length+' 个。独立验证 '+test.length+' 个。箭头左边为基础策略，右边为独立验证中按模型分数选择的策略。零样本不代表通过。','',
 '| 流派 | 训练对 | 验证局 | 可评分 | 建议改选 | 主线 | 隐藏 | 终局成型且通关 | 目标超 500 且通关 | 总层数 |',
 '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
 ...[...detail,{name:'合计',training:samples.length,...result.holdout}].map(row=>'| '+[row.name,row.training,row.n,row.pairs,row.accepted,
   ...['win','hidden','formedWin','highWin','target'].map(k=>comparison(row,k))].join(' | ')+' |'),
 '','## 成型条件','',...detail.map(r=>'- **'+r.name+'**　'+r.condition),'','模型 SHA-256 为 `'+result.model+'`。',''].join('\n'));
console.log(JSON.stringify({hash:result.model,counts,train:training.length,trainingPairs:samples.length,...result.holdout}));
