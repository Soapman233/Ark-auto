import test from 'node:test';
import assert from 'node:assert/strict';
import {baseline,features,first,plan,datasets,compare} from '../lib/brick-policy.mjs';
import {outcome11} from '../lib/eleven-metrics.mjs';

const score=b2=>({features,mean:features.map(()=>0),scale:features.map(()=>1),
  w1:[features.map(()=>0)],w2:[0],b1:[0],b2});
const single={mode:'single',nets:{bridge:score(1),protect:score(9)}};
const relay={mode:'relay',nets:{...single.nets,relay:score(2)}};
const offer=(step,value=1)=>({step,score:value,target:'灵巧',saved:[],opened:['灵巧'],
  x:features.map(k=>k==='round'?step:0)});
function game(skill,{extra={},hidden=true,court=false}={}){
  const bonds={灵巧:skill,...extra};
  return outcome11({rounds:[{round:1,before:{units:[]},bonds}],
    win:true,hiddenCleared:hidden,total:Object.values(bonds).reduce((n,v)=>n+v,0),
    court:[{round:1,full:court,behind:'凛御银灰'}],gains:{1:{rear:{灵巧:5}}}});
}
const comparePairs=pairs=>compare(pairs.map(([base,bridge],seed)=>({
  seed,events:{bridge:offer(5)},follow:{},out:{base,bridge}})),baseline,single);

test('a better later score cannot replace the earliest eligible proposal',()=>{
  for(const events of [{bridge:offer(4),protect:offer(8,20)},{protect:offer(8,20),bridge:offer(4)}]){
    assert.equal(first(events), 'bridge');
    assert.equal(first(events,single),'bridge');
    assert.equal(first(events,baseline),null);
    assert.equal(first(events,{...single,threshold:1}),'protect');
    // The later proposal has a continuation but the selected opening does not.
    const row={events,follow:{protect:offer(10)}};
    assert.equal(plan(row,relay),'bridge');
    row.follow.bridge=offer(6);
    assert.equal(plan(row,single),'bridge');
    assert.equal(plan(row,relay),'bridgeRelay');
    assert.equal(plan(row,{...relay,nets:{...relay.nets,relay:score(-1)}}),'bridge');
  }
  assert.equal(first({bridge:offer(4),protect:offer(4)},single),'protect');
});

test('relay target measures the second move against its own prefix, not the parent',()=>{
  const rows=[1,2,3,4].map(seed=>({
    seed,events:{bridge:offer(4),protect:offer(9,10)},
    follow:{bridge:offer(6),protect:offer(12)},
    out:{base:game(100),bridge:game(600),protect:game(300),bridgeRelay:game(400)}
  }));
  rows.push({seed:5,events:{},follow:{},out:{base:game(100)}});
  const data=datasets(rows,4);
  assert.equal(data.relay.rows.length,4);
  assert.deepEqual(data.relay.seeds,[1,2,3,4,5]);
  assert.ok(data.bridge.rows.every(e=>e.delta>0));
  assert.ok(data.relay.rows.every(e=>e.delta<0));
  assert.deepEqual(data.relay.rows[0].x,rows[0].follow.bridge.x);
  const reversed=rows.map(row=>({...row,out:{...row.out,base:game(800)}}));
  assert.deepEqual(datasets(reversed,4).relay.rows,data.relay.rows);
  assert.throws(()=>datasets([...rows,rows[0]],4));
  const result=compare(rows,single,relay);
  assert.equal(result.secondMoves,4);
  assert.equal(result.highLosses,4);
  assert.equal(result.accept,false);
});

test('501 qualifies only on a double clear and a stronger total alone cannot promote',()=>{
  const win=comparePairs([[game(500),game(501)],[game(490),game(502)]]);
  assert.equal(win.a.high,0);
  assert.equal(win.b.high,2);
  assert.equal(win.accept,true);
  const mainOnly=game(700,{hidden:false});
  const loss=comparePairs([[game(500),mainOnly],[mainOnly,game(501)],[game(300),game(600)]]);
  assert.equal(loss.a.hidden,loss.b.hidden);
  assert.equal(loss.b.high,2);
  assert.equal(loss.losses,1);
  assert.equal(loss.safe,false);
  assert.equal(loss.accept,false);
  const more=game(500,{extra:{聚合:450,奥术:400}});
  const flat=comparePairs([[game(200),more],[game(400),more]]);
  assert.ok(flat.gain>0&&flat.safe);
  assert.equal(flat.better,false);
  assert.equal(flat.accept,false);
});

test('new wins cannot compensate a lost high, a switched 999, or broken court supply',()=>{
  const exchanged=comparePairs([[game(510),game(500)],[game(100),game(600)],[game(200),game(610)]]);
  assert.ok(exchanged.b.high>exchanged.a.high);
  assert.equal(exchanged.highLosses,1);
  assert.equal(exchanged.safe,false);
  const swapped=comparePairs([[game(999),game(800,{extra:{奥术:999}})],[game(200),game(550)]]);
  assert.equal(swapped.a.cap,swapped.b.cap);
  assert.equal(swapped.losses,1);
  assert.equal(swapped.accept,false);
  const full=game(999,{court:true}),partial=game(999);
  const court=comparePairs([[full,partial],[partial,full],[game(200),game(550)]]);
  assert.equal(court.a.court999,1);
  assert.equal(court.b.court999,1);
  assert.equal(court.losses,1);
  assert.equal(court.accept,false);
});
