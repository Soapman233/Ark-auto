import {test} from 'node:test';
import assert from 'node:assert/strict';
import {features,decide,empty,compare,datasets,reward,arms,summarize} from '../lib/special-policy.mjs';
import {windowStart,stop,validate,minedSlice} from '../lib/special-plan.mjs';
import {readFileSync} from 'node:fs';

const config=JSON.parse(readFileSync(new URL('../special.config.json',import.meta.url)));
const result=(layers,extra={})=>({win:true,hidden:true,bonds:{灵巧:layers},peak:layers,skill:layers,
  high:layers>500?['灵巧']:[],streak:0,otherHigh:0,effective:0,sargonAt12:0,...extra});
const event=(step=1)=>({x:Array(features.length).fill(0),target:'灵巧',step});
const row=(seed,base,build)=>({arm:'court',seed,out:{base,build},events:{build:event()}});
const net=b2=>({features,b2,w1:[],mean:event().x,scale:features.map(()=>1)});
const candidate={nets:{build:net(2)}};

test('a future opportunity never displaces a committed plan',()=>{
  const model={nets:{build:net(2),merge:net(5),hold:net(.25)}};
  assert.equal(decide({merge:event(8),build:event(7),hold:event(1)},model),'build');
  assert.equal(decide({build:event(3),merge:event(3)},model),'merge');
  assert.equal(decide({hold:event(1)},model),null);
});
test('501 and effective 999 are distinguished from 500 and unrelated caps',()=>{
  const rows=[500,501,999,999].map((n,i)=>row(i,result(n,{effective:+(i===2)}),result(300)));
  const s=summarize(rows,empty());
  assert.equal(s.high,3);assert.equal(s.court999,1);assert.equal(s.cap,2);
  assert.ok(reward(result(999,{effective:1}),'court','灵巧')>reward(result(999),'court','灵巧'));
  assert.ok(reward(result(500),'court','灵巧')>reward(result(999,{hidden:false}),'court','灵巧'));
  assert.ok(reward(result(250,{streak:4,effective:4}),'court','灵巧')>reward(result(250),'court','灵巧'));
});
test('protection checks are paired even when total hidden wins and caps match',()=>{
  const full=result(999,{effective:2}),normal=result(330),loss=result(0,{hidden:false});
  const rows=[row(1,full,normal),row(2,normal,full),row(3,normal,loss),row(4,loss,normal)];
  const res=compare(rows,empty(),candidate,'court');
  assert.equal(res.a.hidden,res.b.hidden);assert.equal(res.a.cap,res.b.cap);
  assert.equal(res.losses,2);assert.ok(!res.safe&&!res.accept);
  assert.ok(compare([row(1,normal,result(501)),row(2,normal,full)],empty(),candidate,'court').accept);
});
test('specific rewards require the right lineup and a surviving line',()=>{
  const a=result(300,{bonds:{助力:245},pallas:12});
  assert.ok(reward(a,'pallas','助力')>reward({...a,pallas:null},'pallas','助力'));
  const b=result(200,{sargonAt12:130});
  assert.ok(reward(b,'sargon','萨尔贡')<reward({...b,bonds:{萨尔贡:50}},'sargon','萨尔贡'));
  assert.ok(reward(result(501,{otherHigh:1}),'variety','奥术')>reward(result(501),'variety','奥术'));
});
test('exclude sparse modes and keep all source seeds separate from eligible rows',()=>{
  const rows=Array.from({length:24},(_,i)=>row(i+1,result(300),result(i<3?510:300)));
  assert.deepEqual(datasets(rows,24),{});
  rows[3].out.build=result(600);
  assert.deepEqual(datasets(rows,25),{});
  const d=datasets([...rows,{seed:25,arm:'court',events:{}}],24);
  assert.deepEqual(Object.keys(d),['build']);
  assert.equal(d.build.rows.length,24);
  assert.equal(d.build.seeds.length,25);
});
test('training, targeted validation, mixed validation, and final comparison never share windows',()=>{
  validate(config);
  assert.throws(()=>validate({...config,cycles:13}));
  const starts=[windowStart(1,'holdout')];
  for(let i=1;i<=12;i++){
    for(const arm of arms)for(const group of ['train','valid'])starts.push(windowStart(i,group,arm));
    starts.push(windowStart(i,'mixed'));
  }
  starts.sort((a,b)=>a-b);
  assert.ok(starts[0]>2501024);
  for(let i=1;i<starts.length;i++)assert.ok(starts[i]-starts[i-1]>=100000);
});
test('lack of samples never counts as stability',()=>{
  const history=Array.from({length:3},()=>({selected:[],checks:{}}));
  assert.equal(stop(config,history),null);
  for(const r of history)for(const a of arms)r.checks[a]={opportunities:4};
  assert.equal(stop(config,history),'stable');
  history[1].selected=['court'];
  assert.equal(stop(config,history),null);
  assert.equal(stop({...config,cycles:3},history),'budget');
});
test('rare offer quotas expand after calibration without repeating any opening',()=>{
  const seeds=Array.from({length:388},(_,i)=>1000001+i);
  const groups=Array.from({length:8},(_,i)=>minedSlice(config,i+1,'pallas',seeds));
  assert.equal(groups[0].length,24);
  assert.equal(groups[1].length,52);
  assert.deepEqual(groups.flat(),seeds);
  assert.deepEqual(minedSlice(config,2,'variety',seeds),[]);
});
