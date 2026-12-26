import assert from 'node:assert/strict';
import {test} from 'node:test';
import {spawnSync} from 'node:child_process';
import {readFileSync,existsSync,readdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {fit,summarize,predict,windowFor} from '../lib/preset-fit.mjs';
import {desktopPick} from '../lib/preset-policy.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const load=name=>JSON.parse(readFileSync(root+name,'utf8').replace(/^\uFEFF/,''));
const styles=load('client/data/styles.json').filter(s=>s.status==='rules');
const first={id:'court',round:8,hp:15,level:4,funds:3,core:1,kind:'buy',active:false,gap:3};
function result(target,both=true,formed=true){
  return {win:true,both,passed:15,target,peak:999,formedRounds:1,changes:[],overrides:0,
    rounds:[{formed:true,active:true,double:false},{formed,active:true,double:false}]};
}

test('目标只取预选主盟约，高层严格大于 500，掉阵和未双通均不计达标',()=>{
  const stats=summarize([result(199),result(200),result(500),result(501),result(999),
    result(999,false),result(999,true,false)]);
  assert.equal(stats.targetLow,1);
  assert.equal(stats.targetHigh,3);
  assert.equal(stats.formedBoth,5);
  assert.equal(stats.success,2);
  assert.equal(stats.cap,1);
  assert.equal(stats.high,6);
});

test('训练、试跑、留出集隔离，拒绝重复开局和跨流派权重',()=>{
  const ranges=[];
  for(let j=0;j<10;j++)for(const phase of ['train','valid','probe']){
    for(let i=0;i<20;i++)ranges.push(windowFor(i,phase,j));
  }
  ranges.sort((a,b)=>a-b);
  assert.ok(ranges.every((v,i)=>!i||v-ranges[i-1]>=10000));
  const row={id:'court',phase:'train',seed:windowFor(0,'train'),
    out:{desktop:result(20,true,false),guided:{...result(999),first}}};
  const model=fit([row],styles);
  assert.ok(predict(model,first)>0);
  assert.throws(()=>fit([row,row],styles));
  assert.throws(()=>fit([{...row,phase:'valid'}],styles));
  assert.throws(()=>fit([{...row,seed:windowFor(0,'valid')}],styles));
  assert.throws(()=>predict(model,{...first,id:'limit'}));
  row.out.guided.both=false;
  assert.ok(predict(fit([row],styles),first)<0);
});

// Verify the simulated purchase seam against the actual Python decision rule,
// including copies, effective prices, different priorities and a sold base.
const kit='.runtime/ark-full/ArkHarness/';
const python=root+kit+'runtime/python.exe';
test('完全可见的模拟商店与客户端 Python 同价规则一致',{skip:!existsSync(python)},()=>{
  const chess=load(kit+'data/catalog-newsim.json').raw.chess;
  const all=Object.values(chess).filter(c=>c.visible&&!c.isGolden);
  const gd={chess:id=>chess[id],baseIdOf:id=>chess[id].baseId||id,isGolden:id=>chess[id].isGolden};
  const card=c=>({kind:'chess',id:c.chessId,price:c.price,sold:false});
  const fixtures=[],actual=[];
  for(const s of styles)for(const n of s.core){
    const wanted=all.find(c=>c.name===n);
    const other=all.find(c=>!s.core.includes(c.name)&&c.price===wanted.price);
    for(const mode of ['normal','sold','held','price','duplicate','priority','full']){
      const slots=[card(other),card(wanted)];
      if(mode==='price')slots[1].price++;
      if(mode==='duplicate')slots.push(card(wanted));
      if(mode==='priority')slots.push(...all.filter(c=>s.core.includes(c.name)&&c.price===wanted.price).map(card));
      const sold=mode==='sold'?[gd.baseIdOf(wanted.chessId)]:[];
      const hand=Array(10).fill(mode==='full'?card(other):null);
      if(mode==='held')hand[0]=card(other);
      const ps={gd,hand,board:new Map(),funds:12,shop:{slots,rewardPhase:false},priceOf:p=>p.price};
      const cands=slots.map((_,idx)=>({act:{kind:'buy',idx}}));
      fixtures.push([s.id,{match:{round:5},self:{hand,board:[],funds:ps.funds,shop:ps.shop}},sold]);
      actual.push(desktopPick(s,ps,cands,0,new Set(sold)));
    }
  }
  const code=`import json,sys
sys.path.insert(0,'tools')
from desktop_policy import prefer_core
styles={s['id']:s for s in json.load(open('client/data/styles.json',encoding='utf-8-sig'))}
chess=json.load(open('.runtime/ark-full/ArkHarness/data/catalog-newsim.json',encoding='utf-8-sig'))['raw']['chess']
print(json.dumps([prefer_core(styles[key],{'name':'buy','slot':0},v,v,chess,sold_bases=sold) or 0 for key,v,sold in json.load(sys.stdin)]))`;
  const run=spawnSync(python,['-B','-X','utf8','-c',code],{
    windowsHide:true,cwd:root,input:JSON.stringify(fixtures),encoding:'utf8',timeout:25000});
  assert.equal(run.status,0,run.stderr);
  assert.deepEqual(actual,JSON.parse(run.stdout));
  assert.equal(actual.length,350);
});

const archive='runs/desktop-lab/presets/';
const done=k=>existsSync(root+archive+k+'/summary.json');
test('CPU 与 CUDA 同种子同战果，容忍首次决策浮点分差微差',{
  skip:!done('probe-cpu-0')||!done('probe-cuda-0')},()=>{
  for(const {id} of styles){
    const [a,b]=['cpu','cuda'].map(dev=>load(archive+'probe-'+dev+'-0/probe-'+id+'-0.json'));
    for(const k of ['raw','desktop','guided']){
      const x=a.out[k].first,y=b.out[k].first;
      if(x&&y){assert.ok(Math.abs(x.gap-y.gap)<.001);delete x.gap;delete y.gap;}
    }
    assert.deepEqual(a,b);
  }
});

test('完整训练存档可复算拟合系数和三组独立验收统计',{skip:!done('fit-0')},()=>{
  const folder=archive+'fit-0/',report=load(folder+'summary.json');
  const list=readdirSync(root+folder).filter(k=>/^(train|valid)-/.test(k)).map(k=>load(folder+k)).sort((a,b)=>a.seed-b.seed);
  const train=list.filter(r=>r.phase==='train'),valid=list.filter(r=>r.phase==='valid');
  const active=styles.filter(s=>report.ids.includes(s.id));
  assert.equal(new Set(list.map(r=>r.seed)).size,list.length);
  assert.equal(report.deployment,false);
  assert.equal(train.length,active.length*report.train);
  assert.equal(valid.length,active.length*report.valid);
  const model=fit(train,active);
  assert.deepEqual(model,load(folder+'gate.json'));
  for(const row of valid){
    const {desktop,raw,learned}=row.out;
    assert.deepEqual(raw.opening,desktop.opening);
    assert.deepEqual(learned.opening,desktop.opening);
    assert.equal(learned.overrides>0,!!learned.first&&predict(model,learned.first)>0);
  }
  for(const k of ['raw','desktop','learned']){
    assert.deepEqual(report.overall[k],summarize(valid.map(r=>r.out[k])));
    for(const s of report.styles){
      const group=valid.filter(r=>r.id===s.id);
      assert.equal(group.length,report.valid);
      assert.deepEqual(s[k],summarize(group.map(r=>r.out[k])));
    }
  }
});
