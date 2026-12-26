import {test} from 'node:test';
import assert from 'node:assert/strict';
import {acceptable,settleCourt,features,create,carry} from '../lib/squad-plan.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {reward} from '../tools/squad-fit.mjs';
import {supply,draggable} from '../lib/squad-links.mjs';
import {commandPair} from '../lib/squad-command.mjs';

const core=['佩佩','凛御银灰','Mon3tr','阿米娅'];
const ps=(extra={})=>({gd:{chess:id=>({name:id})},funds:0,offers:[],tempEmpty:true,
  find:uid=>({piece:{kind:'chess',uid,id:core[uid]}}),...extra});
const op=(kind,uid)=>({act:{kind,uid}});
const actions=[op('sell',1),op('end')];

test('评分上涨仍需保护治疗、承伤和生存能力',()=>{
  const base={total:100,dmg:50,surv:50,pen:0,sRaw:{heal:40,tank:30}};
  assert.ok(acceptable(base,base,false));
  for(const next of [{pen:1},{surv:44},{dmg:42},{surv:NaN},{sRaw:{heal:35,tank:35}},
      {sRaw:{heal:50,tank:24}},{surv:49,sRaw:{heal:45,tank:29}}])
    assert.equal(acceptable(base,{...base,total:200,...next},true),false);
});

test('已集齐四人，优先上场，缺资金才结束整备',()=>{
  const run=(state,turn=20,cands=actions,names=core)=>settleCourt(state,cands,
    [2,1,0,0],core,names,actions[0].act,turn);
  assert.equal(run(ps()).i,1);
  assert.equal(run(ps({funds:9})),undefined);
  assert.equal(run(ps({funds:9}),150).i,1);
  assert.equal(run(ps({funds:9}),20,[...actions,op('field',2)]).i,2);
  assert.equal(run(ps(),20,actions,[...core,core[1]]),undefined);
  for(const update of [{tempEmpty:false},{offers:[{}]}])assert.equal(run(ps(update)),undefined);
  assert.equal(run(ps(),20,[actions[0]]),undefined);
});

test('从同一笔卖牌分歧判断，阈值相等时仍沿用原动作',()=>{
  const cards=core.map((id,uid)=>({id,uid,kind:'chess'}));
  const p=ps({board:new Map(cards.map(c=>['10,'+(3+c.uid),c])),hand:[null],temp:[],deployMap:()=>new Map(),lp:18,
    bonds:{skillfulShip:{active:true,count:3,layers:166}},shop:{level:5},deployCount:4,deployCap:4});
  p.gd.isGolden=()=>false;p.gd.baseIdOf=id=>id;
  const s={id:'court',core,status:'rules',main:'skillfulShip'};
  const zero=features.map(()=>0);
  for(const [bias,chosen] of [[threshold,0],[threshold+.01,1]]){
    const changes=[];
    const engine=create(s,'learned',changes,[],{features,mean:zero,scale:features.map(()=>1),
      w1:[zero],b1:[0],w2:[0],b2:bias});
    assert.equal(engine.pick({round:14},p,actions,[1,0],0),chosen);
    assert.equal(changes.length,chosen);
    assert.equal(engine.metrics().first.x.length,50);
    assert.equal(engine.metrics().first.name,core[1]);
  }
});

test('丢主线、隐藏、终局成型或高层时，层数收益不能给训练样本加分',()=>{
  const t={win:true,both:true,rounds:[{r:14,count:2,formed:true}],changes:[],
    counters:{layout:0},peakCore:2,formedRounds:1,peak:640,target:510};
  for(const delta of [{win:false,both:false},{both:false},{target:499},{rounds:[{r:14,formed:false}]}])
    assert.ok(reward(t,{...t,target:800,...delta})<0);
  assert.ok(reward(t,{...t,target:590})>0);
});

function layout(){
  const card=(uid,id)=>({kind:'chess',uid,id,dir:'RIGHT'});
  const p=ps({board:new Map([['10,5',card(1,'帕拉斯')],['11,5',card(2,'佩佩')]]),
    hand:[null,card(3,'隐德来希'),null],temp:Array(5).fill(null),lp:18,m:{rules:{}},
    deployMap:()=>new Map([['9,4','melee']]),deployCap:8,
    _legal:(p,y,x)=>draggable(y,x),bonds:{skillfulShip:{layers:225,active:true}}});
  p.gd.chess=id=>({name:id,bonds:['skillfulShip']});p.gd.bond=()=>({noStack:false});
  return p;
}

test('优先原地转向，避开已供层目标、带召唤物的干员和未标定格',()=>{
  const p=layout(),s={id:'court',main:'skillfulShip'};
  const plan=()=>supply(s,p,12,new Set([2]));
  const original=plan();
  assert.equal(original.move,false);
  assert.equal(original.recipient,2);
  p.board.get('10,5').dir=original.dir;
  assert.equal(plan(),undefined);
  p.board.get('10,5').dir='RIGHT';
  p.hand[0]={uid:4,kind:'token',ownerUid:1};
  assert.equal(plan(),undefined);
  p.hand[0]=null;
  p.board.set('10,2',p.hand[1]);
  assert.equal(plan(),undefined);
  assert.ok(draggable(9,3)&&draggable(12,9)&&!draggable(9,10));
});

test('命令快照保留换人的 UID、右侧空格和目标朝向，不读后续手牌',()=>{
  const p=layout(),action={kind:'clear',out:1,uid:3,free:2,row:10,col:5,dir:'UP'};
  const command=commandPair(p,action);
  p.hand.fill(null);p.board.clear();
  assert.deepEqual(command.own.hand,[null,3,null]);
  assert.equal(command.own.board[0].uid,1);
  assert.deepEqual(command.base,{kind:'end'});
  assert.deepEqual(command.candidate,action);
  assert.equal(command.own.tiles['9,4'],'melee');
});

test('佩佩转向不应牺牲原本还在成长的精准或奥术',()=>{
  const p=layout();
  p.gd.chess=id=>({name:id,bonds:id==='霍尔海雅'?['arcaneShip','preciShip']:['skillfulShip']});
  p.bonds.preciShip={active:true,layers:39};
  p.bonds.arcaneShip={active:true,layers:70};
  p.board.set('11,4',{uid:4,id:'霍尔海雅',kind:'chess'});
  const plan=()=>supply({id:'court',main:'skillfulShip'},p,12,new Set([1]));
  assert.equal(plan(),undefined);
  p.bonds.preciShip.active=false;
  assert.equal(plan(),undefined);
  p.bonds.arcaneShip.active=false;
  assert.equal(plan().n,'佩佩');
});

test('刚换上的核心只保护下一轮，不付费刷新、不在溢出时强留',()=>{
  const p=layout(),wid=2;
  p.find=()=>({area:'board'});
  p.deployCount=p.deployCap;
  p.shop={freeRefreshes:0};
  const ctx={keep:{uid:wid,r:13,n:'佩佩',main:'skillfulShip'},steps:0,turn:1};
  const choose=r=>carry(p,[op('sell',wid),op('refresh'),op('end')],[10,9,8],0,ctx,r);
  assert.equal(choose(13).i,2);
  assert.equal(choose(14),undefined);
  p.funds=5;assert.equal(choose(13),undefined);
  p.shop.freeRefreshes=1;assert.equal(choose(13).i,1);
  p.tempEmpty=false;assert.equal(choose(13),undefined);
});
