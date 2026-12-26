import {test} from 'node:test';
import assert from 'node:assert/strict';
import {review,plateau,outcome11,label,metrics} from '../lib/eleven-metrics.mjs';
import {pairedTest} from '../lib/eleven-match.mjs';

function game(layers=500,hidden=true,units=[]){
  const bonds={助力:layers};
  return {win:true,hiddenCleared:hidden,total:layers,rounds:[{round:1,bonds,before:{units}}]};
}
const observation=(a,b,i=1)=>({base:outcome11(game(a)),chosen:outcome11(game(b)),targets:['助力'],seed:i});
test('a formation requires simultaneous elite copies on the starting board',()=>{
  const g=game(299,true,['★帕拉斯','帕拉斯','★迷迭香']);
  assert.equal(outcome11(g).pallas,null);
  g.rounds.push({...game(450,true,['★帕拉斯','★帕拉斯','★迷迭香','★迷迭香']).rounds[0],round:2});
  assert.equal(outcome11(g).pallas,2);
  assert.ok(label(g,'助力').doubleRose);
});
test('only successful individual highs count, including the boundary 501',()=>{
  const a=[observation(199,200),observation(500,501)];
  assert.equal(metrics(a,'base').doubleHigh,0);
  assert.equal(metrics(a,'chosen').doubleHigh,1);
  assert.equal(review(a).better,true);
  a[1].chosen=outcome11(game(501,false));
  assert.equal(review(a).better,false);
});
test('an improvement in another game does not cancel high or hidden losses',()=>{
  assert.equal(review([observation(501,500),observation(0,999,2)]).better,false);
  assert.equal(review([observation(400,399),observation(0,999,2)]).better,true);
  assert.equal(review([observation(400,399),observation(401,999,2)]).safe,false);
  assert.equal(review([observation(10,150)]).better,false);
  assert.equal(review([observation(10,150),observation(30,80,2)]).better,true);
});
test('a plateau requires three completed batches, fresh evidence in all arms, and resets on promotion',()=>{
  const c={patience:3,minValid:2,arms:['a','b']};
  const r={promoted:false,opportunities:{a:1,b:1}},s={promoted:false,opportunities:{a:1,b:0}};
  assert.ok(!plateau([r,r],c));
  assert.ok(!plateau([s,s,r],c));
  assert.ok(!plateau([r,{...r,promoted:true},r,r],c));
  assert.ok(plateau([{...r,promoted:true},r,r,r],c));
});
test('paired comparison ignores ties and handles exact small counts',()=>{
  const rows=[...Array.from({length:6},(_,i)=>observation(499,501,10+i)),observation(400,500)];
  const high=o=>o.high.length;
  const x=pairedTest(rows,high);
  assert.equal(x.exact,.03125);
  assert.equal(x.gained.length,6);
  assert.equal(pairedTest([observation(1,2)],high).exact,1);
  assert.equal(pairedTest([observation(0,501),observation(501,0)],high).exact,1);
});