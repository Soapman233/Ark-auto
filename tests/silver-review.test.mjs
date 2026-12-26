import {test} from 'node:test';
import assert from 'node:assert/strict';
import {reviewFeatures,reviewState} from '../lib/silver-review.mjs';

function fixture(){
  const ps={lp:15,shop:{level:5},funds:7,gd:{bond:id=>({noStack:id==='special'})},
    bonds:{skillfulShip:{active:true,layers:210},preciShip:{active:true,layers:164},
      arcaneShip:{active:true,layers:124},inactive:{active:false,layers:980},
      special:{active:true,layers:999}}};
  const decision={round:7,x:[7,18,4,0,4,4,79,0,0,0,0,0,1,1,0,1]};
  const rec={held:['佩佩','阿米娅','Mon3tr','凛御银灰'],court:{full:true},
    field:['佩佩','阿米娅','Mon3tr','凛御银灰','迷迭香'].map((name,i)=>[name,'10,'+i,'RIGHT'])};
  return {ps,decision,rec};
}

test('round 10 review preserves the exact feature order, signed gaps and opening deltas',()=>{
  const {ps,decision,rec}=fixture();
  assert.deepEqual(reviewFeatures,['hp','shop','funds','skill','skillGain','bestOther','otherGap',
    'parts','silver','amiya','mon','full','supportOnBoard','hasStun','hpLost']);
  assert.deepEqual(reviewState(ps,decision,rec),{round:10,x:[15,5,7,210,131,164,-46,4,1,1,1,1,3,1,3]});
});

test('only active stackable alternatives can lead, and inactive or missing skill counts as zero',()=>{
  const {ps,decision,rec}=fixture();
  const layers=()=>reviewState(ps,decision,rec).x.slice(3,7);
  ps.bonds.skillfulShip.active=false;
  assert.deepEqual(layers(),[0,-79,164,164]);
  delete ps.bonds.skillfulShip;
  ps.bonds.preciShip.active=false;
  assert.deepEqual(layers(),[0,-79,124,124]);
  ps.bonds.arcaneShip.active=false;
  assert.deepEqual(layers(),[0,-79,0,0]);
});

test('held core roles and deployed supports count distinct names independently',()=>{
  const {ps,decision,rec}=fixture();
  const roles=()=>reviewState(ps,decision,rec).x.slice(7,14);
  rec.court.full=false;
  rec.held=['佩佩','凛御银灰','Mon3tr','Mon3tr'];
  rec.field=[['佩佩'],['Mon3tr'],['Mon3tr']];
  assert.deepEqual(roles(),[3,1,0,1,0,1,0]);
  rec.held=['佩佩','阿米娅'];
  rec.field=[['佩佩'],['卡达']];
  assert.deepEqual(roles(),[2,0,1,0,0,0,1]);
});

test('review rejects non-finite public inputs and missing opening features',()=>{
  for(const change of [
    ({ps})=>{ps.funds=NaN;},
    ({ps})=>{ps.bonds.arcaneShip.layers=Infinity;},
    ({decision})=>{decision.x.length=6;},
    ({rec})=>{delete rec.court.full;}
  ]){
    const data=fixture();
    change(data);
    assert.throws(()=>reviewState(data.ps,data.decision,data.rec),/复核特征无效/);
  }
});
