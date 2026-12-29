import test from 'node:test';
import assert from 'node:assert/strict';
import {secondMember} from '../tools/joint_kjerag.mjs';

const bond='kjeragShip';
const card=(name,bonds=[])=>({name,bonds,merge:false,golden:false,price:0});
function recipe(){
  const style={id:'xiexu',core:['角峰','复奏'],flex:['忍冬'],main:'siracusaShip'};
  const view={style:'xiexu',board:[card('角峰',[bond])],hand:[null,null],
    offer:[card('雪猎',[bond]),card('初雪',[bond]),card('其他')]};
  const candidates=[2,1,0].map(idx=>({act:{kind:'offer',idx}}));
  const clock={phase:'offer',left:35,reserve:12,
    pending:{observed:true,waiting:false,room:1,items:0,chess:3}};
  return {style,view,candidates,clock,scores:[4,2,3]};
}
const pick=({style,view,candidates,scores,clock})=>secondMember(style,view,candidates,scores,0,clock);

test('select the highest ranked legal second name, never assume slot order',()=>{
  const f=recipe(), snapshot=structuredClone(f);
  assert.equal(pick(f),2);
  assert.deepEqual(f,snapshot);
  f.scores[1]=3;
  assert.equal(pick(f),1);
  f.view.hand[0]=f.view.board.pop();
  assert.equal(pick(f),1);
});

test('never override a duplicate, a merge or a protected original reward',()=>{
  for(const entry of [card('角峰',[bond]),card('复奏'),card('忍冬'),card('A',['siracusaShip']),
    card('B',[bond]),{...card('C'),merge:true},{...card('D'),golden:true},null]){
    const f=recipe();
    f.view.offer[2]=entry;
    assert.equal(pick(f),0);
  }
  const f=recipe();
  f.view.hand[0]=card('其他');
  assert.equal(pick(f),0);
});

test('ignore blocked or incomplete offers, different styles, trades and low time',()=>{
  for(const change of [f=>f.view.board=[], f=>f.style.id='court',
    f=>f.view.hand[0]=card('耶拉',[bond]),f=>f.clock.phase='econ',
    f=>f.view.offer[1].price=1,f=>f.candidates[1].act.idx=0,
    f=>f.candidates[0].act.kind='buy',f=>f.clock.pending.waiting=true,
    f=>f.clock.pending.observed=false,f=>f.clock.pending.room=-1,
    f=>f.clock.pending.chess=4,f=>f.clock.pending.items=1,f=>f.scores[1]=Infinity,
    f=>f.clock.left=17.9, f=>{f.clock.reserve=26;f.clock.left=31.9;}]){
    const f=recipe();
    change(f);
    assert.equal(pick(f),0,String(change));
  }
});
