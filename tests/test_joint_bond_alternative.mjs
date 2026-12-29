import assert from 'node:assert/strict';
import test from 'node:test';
import {alternative} from '../tools/joint_bond_alternative.mjs';

const choices=['end','sell','bench','buy','field','equip','refresh','level']
  .map(kind=>({act:{kind}}));
const costs={buy:12.1,field:3.5,equip:5.8,refresh:4.5,level:5.2};
const scores=[0,10,9,8,7,6,5,4];
const allow=index=>({index,quote:{veto:false},pending:{veto:false}});
function choose({ranking=scores,left=35,check=allow}={}){
  return alternative(choices,ranking,0,left,12,costs,check);
}

test('skip removing a different member or withdrawing the same one, honor price and pending gates',()=>{
  const log=[];
  const result=choose({check:i=>{
    log.push(i);
    if(i===3)return {...allow(i),quote:{veto:true}};
    if(i===4)return {...allow(i),pending:{veto:true}};
    if(i===5)return {...allow(i),quote:null};
    return allow(i);
  }});
  assert.equal(result.index,6);
  assert.deepEqual(log,[3,4,5,6]);
  assert.equal(choose().index,3);
});

test('no bypass at the cutoff or when end outranks other safe choices',()=>{
  assert.equal(choose({left:19}).index,0);
  assert.equal(choose({left:19.001}).index,4);
  assert.equal(choose({left:24.1}).index,4);
  assert.equal(choose({ranking:[8,10,9,8,7,6,5,4]}).index,0);
  assert.equal(choose({check:i=>allow(0)}).index,0);
  assert.throws(()=>choose({left:NaN}));
  assert.throws(()=>choose({ranking:scores.slice(1)}));
});
