import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {score,highOutside,target9,safe} from '../lib/nine-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
const opts={skip:!existsSync(new URL('../.runtime/engine/server/data.js',import.meta.url))};
const game=(bonds,hiddenCleared=true)=>({rounds:[{before:{units:[]},bonds}],win:true,hiddenCleared,total:Object.values(bonds).reduce((v,n)=>v+n,0)});
test('only active third routes over 500 count and require both clears',()=>{
  const g=game({精准:680,灵巧:540,奥术:500,助力:200});
  const h=game({精准:681,莱塔尼亚:501,聚合:501,助力:199});
  assert.equal(highOutside(outcome8(g)),false);
  assert.equal(highOutside(outcome8(h)),true);
  assert.equal(highOutside(outcome8({...h,hiddenCleared:false})),false);
  assert.equal(target9(g,'助力').outside,500);
  const rows=[{base:outcome8(g),chosen:outcome8(h),target:'助力'}];
  assert.equal(score(rows,'base').targetMid,1);
  assert.equal(score(rows,'chosen').targetMid,0);
  assert.equal(score(rows,'chosen').otherHigh,1);
  assert.equal(score(rows,'chosen').multi,1);
});
test('a sacrificed clear fails selection even when another opening was rescued',()=>{
  const a=outcome8(game({莱塔尼亚:500})),b=outcome8(game({莱塔尼亚:500},false));
  const rows=[{base:a,chosen:b},{base:b,chosen:a}];
  assert.equal(safe(rows,score(rows,'chosen'),score(rows,'base')),false);
});
test('R9 alternate target respects public eligibility and a listed but playable secondary',opts,async()=>{
  const {midFromRow,midFeatures}=await import('../lib/nine-mid.mjs');
  const row={round:9,shop:4,units:['纯烬艾雅法拉','★遥'],hp:16,bonds:{莱塔尼亚:166,聚合:108},
    before:{hp:16,bonds:{莱塔尼亚:156,聚合:80}}};
  const s=midFromRow(row,['聚合'],()=>true);
  assert.equal(s.x.length,midFeatures.length);
  assert.equal(s.target,'聚合');assert.equal(s.x[3],28);assert.equal(s.x[18],1);
  assert.equal(midFromRow(row,[],()=>false),null);
  assert.equal(midFromRow({...row,round:10}),null);
  assert.equal(midFromRow({...row,hp:9}),null);
  assert.equal(midFromRow({...row,bonds:{精准:250,灵巧:300}}),null);
});
test('stage once per match, no scouting subsequent R6 rolls, active courts stay intact',opts,async()=>{
  const {controller9}=await import('../lib/nine-control.mjs');
  const points={},ctrl=controller9({force:'early'},points);
  ctrl.observe(6,{round:6},{lp:9},false);
  ctrl.observe(6,{round:6},{},false);
  ctrl.observe(10,{round:10},{},true);
  assert.deepEqual(points.nine,{});
  assert.equal(ctrl.pick(6,{},[],[],2,{}),2);
});
test('early support requires an actual source and the minimum model score',opts,async()=>{
  const {decide}=await import('../lib/nine-control.mjs');
  const x=Array(24).fill(0),m={policy:{open:{allowed:['early'],threshold:.15,rule:'source'}},
    nets:{early:{features:x,mean:x,scale:x.map(()=>1),w1:[],b2:.2}}};
  assert.equal(decide(m,'open',{x}).plan,null);
  x[8]=1;
  assert.equal(decide(m,'open',{x}).plan,'early');
  m.nets.early.b2=.15;
  assert.equal(decide(m,'open',{x}).plan,null);
});


test('confirmation requires survival, a deployed source, and at most a 15-layer deficit',opts,async()=>{
  const {decide}=await import('../lib/nine-control.mjs');
  const x=Array(24).fill(0),m={policy:{mid:{allowed:['engine'],threshold:.05,rule:'ready'}},
    nets:{engine:{features:x,mean:Array(24).fill(0),scale:x.map(()=>1),w1:[],b2:1}}};
  const check=()=>decide(m,'mid',{x}).plan;
  x[0]=12;x[6]=-15;
  assert.equal(check(),null);
  x[8]=1;
  assert.equal(check(),'engine');
  x[6]=-16;
  assert.equal(check(),null);
  x[6]=30;x[0]=11;
  assert.equal(check(),null);
});

test('post-test late timing is isolated from both production checkpoints',opts,async()=>{
  const {controller9,lateCandidate}=await import('../lib/nine-control.mjs');
  const row={round:12,hp:15,bonds:{精准:390,奥术:290,聚合:330}};
  assert.deepEqual(lateCandidate(row),{target:'聚合',primary:'精准',layers:330,round:13});
  assert.equal(lateCandidate({...row,hp:7}),null);
  assert.equal(lateCandidate({...row,round:13}),null);
  const live={},probe={},m={arkLastRound:row};
  controller9({force:'engine'},live).observe(13,m,{},false);
  controller9({force:'engine',only:'late'},probe).observe(13,m,{},false);
  assert.deepEqual(live.nine,{});
  assert.equal(probe.nine.late.plan,'engine');
});