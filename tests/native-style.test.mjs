import assert from 'node:assert/strict';
import {test} from 'node:test';
import {existsSync,readFileSync} from 'node:fs';
import {designs,earlyPick,seedWindow,select,summarize,trainingCount,validationCount} from '../lib/native-style.mjs';

test('专项训练和验证的开局区间彼此分离',()=>{
  const windows=Object.keys(designs).flatMap(id=>['train','valid'].map(p=>seedWindow(id,p))).sort((a,b)=>a-b);
  for(let n=1;n<windows.length;n++)assert.ok(windows[n]-windows[n-1]>=10000);
  assert.throws(()=>seedWindow('court','all'));
});

test('只从当前合法候选中挑选，一回合最多一次主动抢核心，低血量让回基础模型',()=>{
  const ps={lp:15,shop:{level:2,slots:[{kind:'chess',id:'a'}]},funds:4,hand:[null],
    allChess:()=>[],gd:{chess:()=>({name:'拉普兰德'})},priceOf:()=>3};
  const style={id:'xiexu',core:['拉普兰德']},state={};
  const cands=[{act:{kind:'level'}},{act:{kind:'buy',idx:0}},{act:{kind:'end'}}];
  const pick=(variant,r,best)=>earlyPick(style,variant,r,ps,cands,[12,4,9],best,state);
  assert.equal(pick('hold4',4,0),1);
  assert.equal(pick('hold4',4,0),2);
  assert.equal(pick('hold4',5,0),0);
  assert.equal(pick('hold6',5,0),1);
  ps.lp=7;
  assert.equal(pick('hold6',6,0),0);
});

test('不因叠层增益牺牲主线，拒收验证开局或重复种子',()=>{
  const result={win:true,both:true,peak:500,target:500,formedRounds:0,changes:[]};
  const rows=Array.from({length:trainingCount},(_,i)=>({
    id:'court',phase:'train',seed:seedWindow('court','train')+i,
    out:{base:result,build:result,sustain:{...result,peak:999,target:999,win:i>0,both:i>0}}
  }));
  const fit=select('court',rows);
  assert.equal(fit.choice,'build');
  assert.equal(fit.beatsTrainingBase,false);
  assert.equal(fit.metrics.build.highBoth,0);
  assert.equal(fit.metrics.sustain.highBoth,trainingCount-1);
  const original=rows[0].seed;
  rows[0].seed=rows[1].seed;
  assert.throws(()=>select('court',rows));
  rows[0].seed=seedWindow('court','valid');
  assert.throws(()=>select('court',rows));
  rows[0].seed=original;
  rows[0].phase='valid';
  assert.throws(()=>select('court',rows));
});

const directory=new URL('../runs/desktop-lab/styles/',import.meta.url);
const read=name=>JSON.parse(readFileSync(new URL(name+'.json',directory),'utf8'));
test('实际存档能独立还原选参与验收指标',{skip:!existsSync(new URL('summary.json',directory))},()=>{
  const summary=read('summary'),seen=new Set();
  assert.equal(summary.deployment,false);
  assert.deepEqual(Object.keys(summary.arms),Object.keys(designs));
  for(const [id,arm] of Object.entries(summary.arms)){
    const train=read(id+'-train'),valid=read(id+'-valid');
    const fit=select(id,train);
    assert.deepEqual(fit,read(id+'-fit'));
    assert.deepEqual(fit,arm.fit);
    assert.equal(valid.length,validationCount);
    for(const [phase,rows] of [['train',train],['valid',valid]]){
      assert.deepEqual(rows.map(r=>r.seed),arm[phase+'Seeds']);
      const start=seedWindow(id,phase);
      for(const {seed,out} of rows){
        assert.ok(!seen.has(seed)&&seed>=start&&seed<start+10000);
        seen.add(seed);
        assert.deepEqual(Object.keys(out),['base',...(phase==='train'?designs[id].choices:[fit.choice])]);
        for(const result of Object.values(out)){
          assert.deepEqual(result.opening,out.base.opening);
          assert.equal(result.opening.band,arm.commander);
          assert.ok(result.rounds.length&&result.decisions>0);
          assert.equal(result.target,result.bonds[arm.target]??0);
          assert.equal(result.peak,Math.max(0,...Object.values(result.bonds)));
          assert.equal(result.formedRounds,result.rounds.filter(r=>r.formed).length);
        }
      }
    }
    assert.deepEqual(summarize(valid.map(r=>r.out.base)),arm.valid.base);
    assert.deepEqual(summarize(valid.map(r=>r.out[fit.choice])),arm.valid.selected);
  }
});
