import {test} from 'node:test';
import assert from 'node:assert/strict';
import {itemPick} from '../lib/ten-item.mjs';

const card=(uid,id)=>({uid,id,kind:'chess',items:[]});
function setup(item='博士投影',target='助力',source='迷迭香',bond='deputShip'){
  const ps={board:new Map([['1,1',card(1,'甲')],['2,2',card(2,source)]]),
    hand:[{kind:'item',id:item,uid:3},null],
    bonds:{[bond]:{active:true},preciShip:{active:true}},
    gd:{chess:id=>({name:id.replace('★',''),bonds:id.endsWith(source)?[bond,'preciShip']:['preciShip']}),
      item:id=>({name:id}),isGolden:id=>id.startsWith('★'),bond:()=>({noStack:false})}};
  const cands=[1,2].map(target=>({act:{kind:'equip',item:3,target}}));
  const rec={};
  const pick=(r=8,plan='item')=>itemPick({target},plan,r,ps,cands,[10,9],0,rec);
  return {ps,pick,cands,rec};
}

test('only the identical selected item can move once to a fielded source',()=>{
  const {pick,cands,rec}=setup();
  assert.equal(pick(7),0);
  assert.equal(pick(15),0);
  assert.equal(pick(10,'level'),0);
  cands[1].act.item=4;
  assert.equal(pick(),0);
  cands[1].act.item=3;
  cands[0].act.kind='end';
  assert.equal(pick(),0);
  assert.deepEqual(rec,{});
  cands[0].act.kind='equip';
  assert.equal(pick(14),1);
  assert.deepEqual(rec.tenItem,{round:14,item:'博士投影',from:'甲',to:'迷迭香'});
  assert.equal(pick(),0);
});

test('preserve quartet, existing route cores, pending upgrades and distinct deputy forms',()=>{
  const {ps,pick}=setup();
  for(const n of ['阿米娅','佩佩','凛御银灰','Mon3tr','鸿雪','纯烬艾雅法拉','帕拉斯']){
    ps.board.get('1,1').id=n;
    assert.equal(pick(),0);
  }
  ps.board.get('1,1').id='甲';
  ps.hand[1]=card(4,'迷迭香');
  assert.equal(pick(),0);
  ps.hand[1]=card(4,'★迷迭香');
  assert.equal(pick(),0);
  ps.hand[1]=null;
  ps.board.get('2,2').items.push({id:'博士投影'});
  assert.equal(pick(),0);
});

test('mimic only redirects to a normal pair and never breaks another merge',()=>{
  const {ps,pick}=setup('拟态物质','萨尔贡','鸿雪','sargonShip');
  assert.equal(pick(),0);
  ps.hand[1]=card(4,'★鸿雪');
  assert.equal(pick(),0);
  ps.hand[1]=card(4,'鸿雪');
  ps.hand.push(card(5,'甲'));
  assert.equal(pick(),0);
  ps.hand.pop();
  assert.equal(pick(),1);
});

test('layer grants require two active stackable bonds including the requested one',()=>{
  for(const item of ['卫戍推荐信','随身身份牌']){
    const {ps,pick}=setup(item,'聚合','纯烬艾雅法拉','docShip');
    ps.bonds.docShip.active=false;
    assert.equal(pick(),0);
    ps.bonds.docShip.active=true;
    ps.gd.bond=id=>({noStack:id==='preciShip'});
    assert.equal(pick(),0);
    ps.gd.bond=()=>({noStack:false});
    assert.equal(pick(),1);
  }
});
