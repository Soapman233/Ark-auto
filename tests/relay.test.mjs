import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync,readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {features} from '../lib/relay-sequence.mjs';
import {compareRelay,metrics} from '../lib/relay-fit.mjs';
import {sustained,chains,advantage} from '../lib/relay-sustain.mjs';
import {validateRanker} from '../lib/bond-ranker.mjs';
import {timeLimit} from '../lib/relay-coop.mjs';

function trajectory(target=501){
  const rounds=[10,11,12].map((r,i)=>({uid:[42],r,active:true,retained:i?1:0,growth:i?2:0,
    count:1,formed:true,target:target-4+2*i}));
  return {target,peak:target,win:true,both:true,peakCore:1,passed:15,rounds,formedRounds:3,
    changes:[{kind:'clear',uid:42,r:10,step:3},{afterClear:true,kind:'field',uid:42,r:10,step:4}],
    counters:{layout:0}};
}
test('同一张牌连续留到两个回合后且目标盟约两次增长才算持续',()=>{
  assert.equal(sustained(trajectory()),true);
  assert.deepEqual(chains(trajectory())[0].path,[497,499,501]);
  for(const change of [r=>r.rounds[1].uid=[33],r=>r.rounds[2].target=499,
    r=>r.rounds[1].r++,r=>r.rounds[0].active=false,r=>r.rounds.pop(),r=>r.changes=[]]){
    const v=trajectory();change(v);
    assert.equal(sustained(v),false);
  }
  const old=trajectory(),fresh=trajectory();
  old.rounds[2].uid=[11];
  assert.ok(advantage(old,fresh)>0);
  assert.ok(advantage(old,{...fresh,both:false})<0);
});
test('单盟约严格超过 500 并双通，999 还要保留阵型',()=>{
  assert.equal(metrics(trajectory(199)).low,1);
  assert.equal(metrics(trajectory(200)).low,0);
  assert.equal(metrics(trajectory(500)).targetHigh,0);
  assert.equal(metrics(trajectory(501)).targetHigh,1);
  const v=trajectory(999);
  assert.equal(metrics(v).cap,1);
  v.rounds.at(-1).formed=false;
  assert.equal(metrics(v).cap,0);
  assert.equal(metrics({...v,both:false}).targetHigh,0);
});
test('四席模拟按两步换人留预算，不截断已腾位的上场动作，不吞强制奖励',()=>{
  const list=['refresh','end','buy'].map(kind=>({act:{kind}}));
  assert.equal(timeLimit(18,false,list,0,5,false),1);
  assert.equal(timeLimit(19,false,list,0,5,false),null);
  assert.equal(timeLimit(20,false,list,2,5,false),1);
  assert.equal(timeLimit(32,true,list,0,5,false),1);
  assert.equal(timeLimit(9,false,list,0,0,false),null);
  assert.equal(timeLimit(16,false,list,0,5,true),null);
  assert.equal(timeLimit(15,false,[{act:{kind:'offer'}}],0,4,false),null);
});
const root=new URL('../',import.meta.url);
const seen=new Set();
for(let i=1;i<=5;i++){
  const folder=new URL('runs/desktop-lab/relay-'+i+'/',root);
  const read=s=>JSON.parse(readFileSync(new URL(s,folder),'utf8'));
  const done=existsSync(new URL('summary.json',folder))&&read('status.json').phase==='done';
  test('第 '+i+' 批存档隔离、模型复算、连续合法动作和发布门槛',{skip:!done},()=>{
    const plan=read('plan.json'),report=read('summary.json');
    for(const [file,hash] of Object.entries(plan.sources)){
      assert.equal(createHash('sha256').update(readFileSync(new URL(file,root))).digest('hex'),hash,file);
    }
    const model=validateRanker(read('model.json'),features);
    const rows=readdirSync(new URL('rows/',folder)).filter(p=>p.endsWith('.json')).map(p=>read('rows/'+p))
      .sort((a,b)=>a.seed-b.seed);
    const train=rows.filter(r=>r.phase==='train'),valid=rows.filter(r=>r.phase==='valid');
    if(i===5){
      assert.equal(train.length,0);
      assert.deepEqual(plan.train.sources,[3,4]);
      for(const n of plan.train.sources){
        const sub='../relay-'+n+'/rows/';
        for(const f of readdirSync(new URL(sub,folder)).filter(f=>/^train-.*\.json$/.test(f))){
          const row=read(sub+f);
          assert.equal(row.phase,'train');
          train.push(row);
        }
      }
      train.sort((a,b)=>a.seed-b.seed);
      assert.equal(createHash('sha256').update(JSON.stringify(train)).digest('hex'),plan.train.sha256);
      assert.equal(report.reusedTrain,train.length);
    }
    assert.deepEqual(model.training.sourceSeeds,train.map(r=>r.seed));
    assert.deepEqual(model.training.seeds,train.filter(r=>r.out.full.first).map(r=>r.seed));
    assert.equal(model.training.device,'cuda');
    assert.equal(report.games,rows.reduce((sum,r)=>sum+(r.games??Object.keys(r.out).length),0));
    for(const r of rows){
      assert.ok(!seen.has(r.seed));seen.add(r.seed);
      const {base,full,learned}=r.out;
      assert.deepEqual(base.opening,full.opening);
      if(i>=3)assert.equal(new Set(full.opening.bands).size,4);
      if(i>1)assert.ok(full.changes.length<=4&&full.counters.clear<=1);
      if(learned){
        assert.deepEqual(full.first,learned.first);
        const expected=learned.changes.length?full:base;
        for(const k of ['rounds','bonds','changes','both','win','target'])assert.deepEqual(learned[k],expected[k]);
      }
      for(const [j,c] of full.changes.entries()){
        assert.ok(!['link','skipOffer'].includes(c.to));
        if(c.kind!=='clear')continue;
        const next=full.changes[j+1];
        assert.ok(c.to==='bench'&&next.to==='field'&&next.afterClear&&next.uid===c.uid&&
          next.r===c.r&&next.step===c.step+1);
        if(i>=3)assert.ok(c.leftSec>=19&&next.leftSec>=15.5);
      }
    }
    assert.equal(report.deployed,false);
    const verify=compareRelay(valid,model);
    assert.deepEqual(verify.overall,report.overall);
    assert.deepEqual(verify.byStyle,report.byStyle);
    if(i<4)assert.equal(verify.pass,report.pass);
    else{
      const n=valid.filter(r=>sustained(r.out.learned)&&r.out.learned.both).length;
      assert.equal(report.sustainedBoth,n);
      assert.equal(report.pass,verify.pass&&n>0&&report.seatLoss===0);
    }
  });
}
