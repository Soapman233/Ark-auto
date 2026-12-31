// No simulator, GPU or device needed. Exercise both sides of the score boundary.
import assert from 'node:assert/strict';
import {projected,rerank,applyProjected} from '../tools/joint_executable_candidates.mjs';
import {chooseForDesktop,hasPurchaseSpace} from '../tools/desktop_candidates.mjs';
const checks=['projection','missing','empty','placement','mandatory','dice'];
const reqFull={phase:'econ',state:{config:{modeId:'mode_multi_abyss'}}};
const spent={...reqFull,jointCandidateGuard:true,jointSpentSlots:[0]};
for(const kind of ['chess','item']){
  const room={handSlot:()=>3};
  assert.equal(hasPurchaseSpace(spent,room,{kind},0),false);
  assert.equal(hasPurchaseSpace(spent,room,{kind},1),true);
  assert.equal(hasPurchaseSpace({...spent,phase:'offer'},room,{kind},0),true);
  assert.equal(hasPurchaseSpace({...spent,jointCandidateGuard:false},room,{kind},0),true);
}
const noRoom={handSlot:kind=>{assert.equal(kind,'chess');return -1;},completesChessMerge:()=>true};
assert.equal(hasPurchaseSpace(reqFull,noRoom,{kind:'chess'}),false);
assert.equal(hasPurchaseSpace(reqFull,{handSlot:()=>0},{kind:'chess'}),true);
assert.equal(hasPurchaseSpace(reqFull,noRoom,{kind:'item'}),true);
assert.equal(hasPurchaseSpace({...reqFull,phase:'offer'},noRoom,{kind:'chess'}),true);
assert.equal(hasPurchaseSpace({phase:'econ',state:{config:{modeId:'mode_single_20'}}},noRoom,{kind:'chess'}),true);

const make=(kind,fields={})=>({act:{kind,...fields},dyn:new Float32Array([4,7])});
const dice='chess_item_5_06_e_a',item=(uid,id)=>({uid,id,kind:'item'});
const equip=item(22,'regular'),trigger=item(23,dice);
const shop={slots:[{price:0},{price:1},{price:1.2},{},{price:-1},null],upgradePrice:3};
const own={shop,temp:[equip,trigger,null,null,null]};
const moves=[];
const ps={
  privateView:()=>own,shop:{slots:[{},null,{},{},{},{}]},board:new Map([['9,2',{}]]),
  deployMap:()=>new Map([['9,2','melee'],['9,3','ranged'],['9,4','melee']]),
  _legal:(p,r,c)=>c!==3&&p.kind==='chess',move:(...args)=>{moves.push(args);return true;},
  find:uid=>uid&&({area:uid===1?'hand':uid===2?'board':'temp',piece:uid===4?equip:{kind:'chess'}})
};
const C={freeHandIdx:()=>2,apply:(m,p,c)=>c.act.kind==='offer',okR:r=>r===true};
const end=make('end'),field=make('field',{uid:1}),bench=make('bench',{uid:2});
const price=[0,1,2,3,4,5,6].map(idx=>make('buy',{idx}));
const level=make('level'),sales=[1,2,3,4,null].map(uid=>make('sell',{uid}));
const link=make('link'),skip=make('skipOffer');
const base=projected(ps,'econ',[link,...price,skip,field,level,...sales,bench,end],C);
assert.deepEqual(base.legal,[price[0],field,level,sales[0],sales[1],bench,end]);
assert.equal(base.legal[1],field);
assert.equal(base.legal[0].dyn,price[0].dyn);
assert.deepEqual(base.removed.map(r=>r.reason),['link',...Array(6).fill('price'),'skipOffer',...Array(3).fill('sellLocation')]);
assert.deepEqual(field.act.to,{area:'board',row:9,col:4});
assert.deepEqual(bench.act.to,{area:'hand',idx:2});
assert.equal(applyProjected({},ps,field,C),true);
assert.equal(applyProjected({},ps,bench,C),true);
assert.deepEqual(moves,[[1,{area:'board',row:9,col:4},'RIGHT'],[2,{area:'hand',idx:2}]]);
assert.equal(applyProjected({},ps,end,C),false);
assert.equal(applyProjected({},ps,make('offer',{idx:1}),C),true);
const unavailable={...ps,deployMap:()=>new Map(),privateView:()=>({})};
const none=projected(unavailable,'econ',[field,bench,level,price[0]],{freeHandIdx:()=>-1});
assert.deepEqual(none.legal,[]);
assert.deepEqual(none.removed.map(r=>r.reason),['tile','hand','upgradePrice','price']);
assert.throws(()=>rerank(none,[],0),/No legal/);
assert.throws(()=>projected(ps,'econ',[make('unverified')],C),/Unverified/);
assert.throws(()=>projected(ps,'econ',[{}],C));
const noOffers=projected(ps,'offer',[skip],C);
assert.deepEqual(noOffers.legal,[]);
assert.throws(()=>rerank(noOffers,[0],0),/No legal/);
const award=make('offer',{idx:1});
const offers=projected(ps,'offer',[award],C);
assert.equal(rerank(offers,[0],0),null);
assert.deepEqual(offers.legal,[award]);
// The relay imports the local engine's bond tables. Keep the independent
// action tests available on the public checkout without these resources.
if(process.argv.includes('--with-engine')){
  const {timeLimit}=await import('../lib/relay-coop.mjs');
  assert.equal(timeLimit(5,true,offers.legal,0,1,false),null);
  assert.equal(timeLimit(5,true,base.legal,0,1,false),base.legal.indexOf(end));
  assert.equal(timeLimit(30,false,base.legal,0,1,false),null);
  assert.equal(timeLimit(5,true,base.legal,0,0,false),null);
  checks.push('budget');
}

const gear=(item,target)=>make('equip',{item,target});
const gearSet=[gear(23,1),gear(23,2),gear(22,1),end],scores=[5,4,3,3];
const scored=projected(ps,'econ',gearSet,C);
const request={phase:'econ',jointCandidateGuard:true,state:{config:{modeId:'mode_multi_abyss'},self:own}};
const guard=rerank(scored,scores,0);
assert.deepEqual(guard,chooseForDesktop(request,gearSet,scores,0));
assert.equal(guard.index,2);
assert.equal(guard.candidateGuard.blocked,2);
assert.equal(rerank(scored,[4,3,6,2],2),null);
assert.equal(rerank(scored,[4,3,2,6],3),null);
assert.throws(()=>rerank({...scored,legal:gearSet.slice(0,2)},[5,4],0),/No executable/);
for(const temp of [undefined,[],[trigger,trigger],[{uid:23,kind:'item'}],[{uid:23,id:dice,kind:'chess'}],
  [null,null,null,null,null,trigger]]){
  assert.throws(()=>rerank({...scored,temp},scores,0),/Ambiguous equipment UID/);
}
console.log(JSON.stringify({passed:true,checks}));
