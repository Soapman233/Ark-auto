import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {fit,profiles,roomFor,observeShop,runWindow} from '../lib/native-economy.mjs';

const cycle=profiles.find(p=>p.id==='cycle');
function fixture(){
  const card={name:'奥斯塔',chessId:'a',bonds:['siracusaShip']};
  return {
    m:{round:5,phase:'PREP',chessExcluded:()=>false,bondPlayable:()=>true},
    alive:true,ready:false,lp:10,funds:9,bonds:{},temp:[],hand:[null,null,null],offers:[],
    shop:{level:3,slots:[{kind:'chess',id:'a',sold:false,price:3}],freeRefreshes:0},
    gd:{baseIdOf:x=>x,chess:()=>card,refreshPrice:1,bond:()=>({activeCount:2})},
    allChess(){return this.hand.filter(Boolean);},handSlot(){return this.hand.indexOf(null);},
    find(uid){return {piece:this.hand.find(p=>p?.uid===uid)};},
    priceOf(slot){return slot.price;},sellPriceOf(){return 1;},
    buy(idx){const slot=this.shop.slots[idx];this.funds-=slot.price;slot.sold=true;
      this.hand[0]={kind:'chess',uid:3,id:'a'};this.shop.freeRefreshes++;return {ok:true};},
    sell(uid){assert.equal(this.hand[0]?.uid,uid);this.hand[0]=null;this.funds++;return {ok:true};},
    refresh(){this.shop.freeRefreshes--;return {ok:true};},levelUp(){throw Error('unused');}
  };
}
test('逐笔核账，免费刷新不折算成现金，离开后恢复原有交易接口',()=>{
 const ps=fixture(),buy=ps.buy,log=observeShop(ps);
 const r=runWindow(ps,log,cycle);
 assert.deepEqual(log.events.map(e=>[e.action,e.delta]),[['buy',-3],['sell',1],['refresh',0]]);
 assert.equal(r.net,-2);assert.equal(r.ops,3);assert.equal(r.trades,1);
 assert.equal(r.estimatedMs,3*cycle.opMs);
 log.close();assert.equal(ps.buy,buy);
});
test('保留本金，限制累计操作，时间不足时不拆开买卖',()=>{
 for(const [funds,changes] of [[6,{}],[9,{maxLoss:2}],[9,{maxGameOps:1}],[9,{allowanceMs:cycle.opMs}]]){
   const ps=fixture();ps.funds=funds;
   const log=observeShop(ps);const r=runWindow(ps,log,{...cycle,...changes});
   assert.equal(r.ops,0);assert.equal(ps.funds,funds);log.close();
 }
 assert.equal(roomFor(cycle,cycle.maxOps-1,0,2),'actionLimit');
 assert.equal(roomFor({...cycle,maxOps:8},3,3,2),'timeLimit');
});
test('不出售旧持有者，不接受身份变化的回执',()=>{
 const ps=fixture();
 ps.hand[0]={kind:'chess',uid:9,id:'a'};
 const log=observeShop(ps);
 assert.equal(runWindow(ps,log,cycle).ops,0);
 log.close();
 ps.hand[0]=null;
 const buy=ps.buy;
 ps.buy=function(idx){const r=buy.call(this,idx);this.hand[0].id='different';return r;};
 const next=observeShop(ps),line=runWindow(ps,next,cycle);
 assert.equal(line.stop,'changed');assert.equal(line.net,-3);assert.equal(line.trades,0);
 assert.equal(ps.hand[0].id,'different');next.close();
});
test('训练集必须成对，独立留出结果不能反向影响选择',()=>{
 const rows=profiles.map((p,i)=>({profile:p.id,seed:1,split:'train',passed:i+5,layers:12,
   win:i===1,hidden:false,extra:0,net:0,trades:0,free:0,paid:0,setups:0,active:{}}));
 assert.throws(()=>fit(rows.slice(1)));
 assert.throws(()=>fit(rows.concat(rows[0])));
 assert.equal(fit(rows.concat({...rows[0],split:'holdout',win:true,layers:2000})).winner,'free');
});
test('真实 N17 持久局从首回合连续运行到结算，动作遵守资金和操作上限',
 {skip:!existsSync(new URL('../.runtime/engine/server/match/Match.js',import.meta.url))},
 async()=>{
   const {episode}=await import('../tools/native-economy.mjs');
   const r=await episode(8214001,cycle,'test');
   assert.ok(r.summary.rounds>=5);
   assert.deepEqual(r.windows.map(w=>w.round),Array.from({length:r.summary.rounds},(_,i)=>i+1));
   assert.ok(r.actions.some(a=>a.origin==='trade'&&a.ok&&a.action==='buy'));
   assert.ok(r.actions.some(a=>a.origin==='adaptive'));
   assert.equal(r.actions.filter(a=>a.origin!=='adaptive').length,r.summary.extra);
   for(const w of r.windows){
     const rows=r.actions.filter(a=>a.round===w.round&&a.origin!=='adaptive');
     assert.equal(rows.reduce((n,a)=>n+a.delta,0),w.net);
     assert.ok(w.ops<=cycle.maxOps&&w.estimatedMs<=cycle.allowanceMs&&w.net>=-cycle.maxLoss);
   }
 });
