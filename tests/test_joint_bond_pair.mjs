import test from 'node:test';
import assert from 'node:assert/strict';
import {fillBond} from '../tools/joint_bond_pair.mjs';
import {bondRouter} from '../tools/joint_bond_router.mjs';

const style={id:'xiexu',core:['角峰','拉普兰德']};
const bond='kjeragShip';
function card(uid,name){
  return {uid,name,id:name+'1',bonds:[bond],price:3,merge:false,golden:false};
}
function fixture(){
  const pending={observed:true,waiting:false,queued:0,chess:0,items:0,room:0,veto:false,legalEnd:true};
  const ctx={phase:'econ',veto:false,round:5,pending,history:[],disabled:[],sold:[],left:51,reserve:12};
  const view={style:'xiexu',level:2,deploy:2,cap:3,offer:[],active:[],formed:false,funds:4,
    board:[card(1,'角峰'),card(2,'雪猎')],hand:[null],shop:[card(null,'哈洛德')],counts:{[bond]:2}};
  const options=[{act:{kind:'refresh'}},{act:{kind:'buy',idx:0}},{act:{kind:'end'}}];
  return {view,options,scores:[2,1,0],ctx};
}
const pick=({view,options,scores,ctx})=>fillBond(style,view,options,scores,0,ctx);

test('spend only on a new member with room, reserve and a visible shop offer',()=>{
  const trial=fixture(), snapshot=structuredClone(trial);
  assert.equal(pick(trial).name,'哈洛德');
  assert.deepEqual(trial,snapshot);
  for(const change of [
    f=>f.view.cap=2, f=>f.view.funds=2, f=>f.view.shop[0].merge=true,
    f=>f.view.shop[0].golden=true,f=>f.view.shop[0].name='雪猎',
    f=>f.ctx.left=31.1,f=>f.ctx.round=11,f=>f.ctx.reserve=26,f=>f.ctx.sold.push('哈洛德'),
    f=>f.view.board[0].name='初雪',f=>f.ctx.pending.room=-1,f=>f.ctx.pending.queued++,
    f=>f.ctx.disabled.push(bond),f=>f.ctx.history.push(...[1,2].map(()=>({round:5,bondAction:{kind:'buy'}}))),
    f=>f.options[0].act.kind='end',f=>f.scores[1]=NaN,f=>f.view.offer.push({}),f=>f.ctx.veto=true,
    f=>f.view.counts[bond]=1,f=>f.view.active.push(bond),f=>f.ctx.pending.veto=true,
  ]){
    const f=fixture();change(f);assert.equal(pick(f),null,change.toString());
  }
});

test('never assume a free tile or resubmit a bench move',()=>{
  const trial=fixture(),target=card(3,'哈洛德');
  trial.view.hand.push(target);
  assert.equal(pick(trial),null);
  trial.options[1].act={kind:'field',uid:3,to:{area:'board',row:9,col:3}};
  assert.equal(pick(trial).uid,3);
  for(const change of [f=>f.ctx.left=19,f=>f.options[1].act.to.row=-1,
      f=>f.view.hand[1].uid=1,f=>f.options[1].act.uid=8,
      f=>f.ctx.history.push({round:5,selected:{kind:'bench',uid:3}}),
      f=>f.options[0].act={kind:'sell',uid:2}]){
    const f=structuredClone(trial);change(f);assert.equal(pick(f),null,change.toString());
  }
});

test('cannot displace an existing core purchase or use the last slot needed for the hand',()=>{
  const trial=fixture();
  trial.view.shop.push({...card(null,'拉普兰德'),bonds:['siracusaShip']});
  trial.options[0].act={kind:'buy',idx:1};
  assert.equal(pick(trial),null);
  trial.options[0].act={kind:'refresh'};
  trial.view.hand.push(trial.view.board.pop());
  trial.view.counts[bond]=1;
  assert.equal(pick(trial),null);
});

function weights(){
  const features=['buy','kjerag','held','on','otherOn','angleOn','free','level','funds',
    'hp','round','clock','price','replaceSale','replaceRefresh'];
  return {features,targets:['win','hidden','alive','formed'],offline:true,canClick:false,
    verifiedLive:false,deployable:false,bias:[.5,.1,0,0],coef:features.map(()=>[0,0,0,0])};
}
function observe(decide){
  const f=fixture();
  f.view.lp=12;
  f.view.counts.siracusaShip=0;
  return decide(pick(f),f.view,f.options[0].act,f.ctx);
}
test('route once at the first proposal and reset between matches',()=>{
  const model=weights();
  const decide=bondRouter(model);
  assert.equal(decide(null),null);
  assert.equal(observe(decide),true);
  model.coef[0][2]=-.01;
  assert.equal(observe(decide),true);
  const veto=bondRouter(model);
  assert.equal(observe(veto),false);
  model.coef[0][2]=.1;
  assert.equal(observe(veto),false);
  model.bias[0]=0;
  assert.equal(observe(bondRouter(model)),false);
});
test('reject altered schemas and avoid action-capable exports',()=>{
  for(const change of [m=>m.targets.reverse(),m=>m.coef.pop(),m=>m.bias[0]=Infinity,
    m=>m.features[2]='result',m=>m.canClick=true,m=>m.deployable=true]){
    const model=weights();change(model);assert.throws(()=>bondRouter(model));
  }
  const f=fixture();
  assert.throws(()=>bondRouter(weights())(pick(f),f.view,f.options[0].act,f.ctx));
});
