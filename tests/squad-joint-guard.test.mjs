import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {assess,createGuard,layoutSeconds,mergeBuy,placementDelta} from '../lib/squad-joint-guard.mjs';
import {collect,folder,target} from '../tools/squad-trial-checks.mjs';

const court={id:'court',core:['佩佩','阿米娅','Mon3tr','凛御银灰']};
const proposal={kind:'clear',name:'隐德来希',old:'佩佩',oldCount:2,damage:-1.374,power:-1.37,cost:0,left:20.477,reserve:12};
const check=fields=>assess(court,{...proposal,...fields});
test('重复核心也要复核伤害、总分和降档；唯一核心不可替换',()=>{
  assert.deepEqual(check({}).reasons,['weakerCoreSwap']);
  assert.deepEqual(check({oldCount:1,damage:3,power:2}).reasons,['lastCore']);
  assert.equal(check({damage:3,power:2}).allow,true);
  assert.equal(check({damage:3,power:2,cost:1}).allow,false);
  assert.equal(check({old:'异客',damage:5,power:5}).allow,true);
  assert.equal(check({old:undefined}).allow,false);
});
test('复核桌面首步、后续动作、合成买卡和冻结商店',()=>{
  assert.deepEqual([0,1,2,3,5].map(layoutSeconds),[0,4,7.1,10.2,16.4]);
  assert.equal(check({kind:'aim',left:29.777,reserve:26}).allow,false);
  assert.equal(check({kind:'aim',left:30,reserve:26}).allow,false);
  assert.equal(check({kind:'aim',left:30.001,reserve:26}).allow,true);
  assert.equal(check({kind:'aim',left:29.777,reserve:26,priorMoves:1}).allow,true);
  assert.equal(check({kind:'buy',action:'buy',merge:true,left:39}).allow,false);
  assert.equal(check({kind:'buy',action:'buy',merge:false,left:39}).allow,true);
  assert.equal(check({kind:'buy',action:'buy',left:90}).allow,false);
  assert.equal(check({kind:'protect',action:'freeze',left:96.677}).seconds,5.9);
  assert.equal(check({kind:'protect',action:'unknown',left:96.677}).allow,false);
  assert.equal(mergeBuy({shop:{slots:[{kind:'chess',id:'A'}]},completesChessMerge:id=>id==='A'},{kind:'buy',idx:0}),true);
  assert.equal(mergeBuy({}, {kind:'sell'}),false);
});
test('原生布阵计入最少移动次数，换人或缺帧不能按零步处理',()=>{
  const base=new Map([[1,'1|LEFT'],[2,'2|RIGHT']]);
  assert.equal(placementDelta(null,base),null);
  assert.equal(placementDelta(base,new Map([[1,'1|LEFT'],[3,'2|RIGHT']])),null);
  assert.equal(placementDelta(base,new Map([[1,'1|RIGHT'],[2,'2|RIGHT']])),1);
  assert.equal(placementDelta(base,new Map([[1,'2|RIGHT'],[2,'1|RIGHT']])),2);
});
test('同回合累计动作消耗，下一回合单独计时',()=>{
  const gate=createGuard(court,()=>({left:19,reserve:12})),q={kind:'aim',n:'佩佩'};
  assert.equal(gate.allow({round:12},{},q),true);
  assert.equal(gate.allow({round:12},{},q),false);
  assert.equal(gate.allow({round:13},{},q),true);
  assert.deepEqual(gate.checks.map(c=>c.left),[19,15,19]);
  assert.equal(gate.formation({round:13}),false);
});
const root=new URL('../',import.meta.url);
test('新开局与原始记录逐局核对，多人保护输入不含胜负或期望判定',{
  skip:!existsSync(new URL(folder+'/verified.json',root))
},()=>{
  const {trial}=collect();
  assert.deepEqual(trial,JSON.parse(readFileSync(new URL(target,root),'utf8')));
  assert.equal(trial.pairs,60);
  for(const sample of trial.cases){
    assert.ok(sample.inputs.every(c=>!['score','take','target','win','hidden','reasons','allow','seconds'].some(k=>k in c)));
  }
});
