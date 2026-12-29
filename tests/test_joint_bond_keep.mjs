import test from 'node:test';
import assert from 'node:assert/strict';
import {keepBond} from '../tools/joint_bond_keep.mjs';

function scenario(bond='kjeragShip'){
  const card=(uid,name)=>({uid,name,bonds:[bond]});
  const view={style:'xiexu',board:[card(1,'雪猎'),card(2,'初雪'),card(3,'角峰')],
    hand:[null],active:[bond],counts:{[bond]:3},cap:3,deploy:3};
  const prev={...view,board:view.board.slice(0,2),active:[],counts:{[bond]:2},deploy:2};
  const ctx={phase:'econ',round:6,left:26,reserve:12,disabled:[],
    pending:{observed:true,waiting:false,queued:0,chess:0,items:0,veto:false,legalEnd:true,proposed:1},
    history:[{round:6,roster:prev,selected:{kind:'field',uid:3}},
             {round:6,roster:structuredClone(view),selected:{kind:'refresh'}}]};
  const options=[{act:{kind:'end'}},{act:{kind:'sell',uid:3}}];
  return {view,ctx,options};
}
const run=({view,ctx,options})=>keepBond(view,options,1,ctx);
test('protect either the new member or a different essential member at the first unsafe sale',()=>{
  for(const key of ['kjeragShip','siracusaShip'])for(const uid of [3,1]){
    const item=scenario(key);
    item.options[1].act.uid=uid;
    const copy=structuredClone(item);
    assert.deepEqual(run(item),{index:0,original:1,target:uid,name:uid===3?'角峰':'雪猎',
      bond:key,origin:3,at:0,round:6});
    assert.deepEqual(item,copy);
  }
});
test('do not replace a withdrawal, a sale from the hand or a sale preserving three names',()=>{
  for(const edit of [
    x=>{x.options[1].act.kind='bench';},
    x=>{x.view.hand[0]=x.view.board.pop();x.view.deploy--;},
    x=>{x.view.board.push({...x.view.board[2],uid:4});x.view.deploy=x.view.cap=4;},
    x=>{x.view.board.push({...x.view.board[2],uid:4,name:'极光'});x.view.deploy=x.view.cap=4;x.view.counts.kjeragShip=4;},
    x=>{x.view.hand[0]=x.view.board[2];},
    x=>{x.view.board[2].uid=true;},
    x=>{x.view.active=[];},
    x=>{x.ctx.disabled=['kjeragShip'];}
  ]){const item=scenario();edit(item);assert.equal(run(item),null);}
});
test('preserve choice without a contiguous activation, local clock, unblocked offer and unique legal end',()=>{
  for(const edit of [
    x=>{x.ctx.history.length=0;},x=>{x.ctx.history[0].round--;},
    x=>{x.ctx.history[0].selected.uid=42;},x=>{x.ctx.history[1].roster.active=[];},
    x=>{x.ctx.history[0].selected.kind='buy';},x=>{x.view.style='court';},
    x=>{x.ctx.phase='offer';},x=>{x.ctx.pending.queued=1;},x=>{x.ctx.pending.waiting=true;},
    x=>{x.ctx.pending.legalEnd=false;},x=>{x.ctx.pending.veto=true;},x=>{x.ctx.pending.items=1;},
    x=>{x.ctx.pending.observed=null;},x=>{x.ctx.pending.proposed=0;},x=>{x.ctx.left=x.ctx.reserve;},
    x=>{x.ctx.left=NaN;},x=>{x.options.push(x.options[0]);},x=>{x.options[0].act.kind='sell';}
  ]){const item=scenario();edit(item);assert.equal(run(item),null);}
});
