import {test} from 'node:test';
import assert from 'node:assert/strict';
import {hold} from '../tools/joint_bond_hold.mjs';

function input(){
  const k='kjeragShip',s='siracusaShip';
  const style={id:'xiexu',core:['角峰','复奏','奥斯塔','拉普兰德']};
  const unit=(name,uid,bonds)=>({uid,name,id:'p'+uid,bonds});
  const out=unit('白铁',4,[]),incoming=unit('奥斯塔',5,[s]);
  const roster={style:style.id,cap:4,deploy:4,board:[
    unit('角峰',1,[k]),unit('复奏',2,[s]),unit('拉普兰德',3,[s]),incoming],
    hand:[out,null],counts:{[k]:1,[s]:3}};
  const cands=[{act:{kind:'sell',uid:5}},{act:{kind:'refresh'}},
               {act:{kind:'end'}},{act:{kind:'freeze'}},{act:{kind:'buy'}}];
  const history=['bench','field'].map((kind,i)=>({
    round:9,exchange:{kind,before:3,slot:0,out,incoming},
    selected:{kind,uid:i?5:4},roster:{hand:i?[out,incoming]:[null,incoming]}}));
  const ctx={history,phase:'econ',disabled:[],round:9,left:21,reserve:12,veto:false,
    pending:{observed:true,waiting:false,queued:0,chess:0,items:0,veto:false,proposed:0,legalEnd:true}};
  return [style,roster,cands,[3,2,1,7,6],0,ctx];
}

test('same-round confirmed swap protects progress and offers a legal end',()=>{
  const a=input(), before=structuredClone(a);
  assert.deepEqual(hold(...a),{index:1,end:2,original:0,target:5,round:9,before:3,current:4,origin:5});
  assert.deepEqual(a,before);
  a[2][0].act.kind='bench';
  a[3][2]=4;
  assert.equal(hold(...a).index,2);
});

test('no special action on an unproved, unrelated or incomplete exchange',()=>{
  for(const change of [
    ([s])=>s.id='court',([,r])=>r.deploy--,([,r])=>r.counts.kjeragShip++,
    ([,r])=>r.hand[0]=null,([,r])=>r.hand[1]=r.board[1],
    ([,r])=>r.board[1].name='奥斯塔',([,,c])=>c[0].act.uid=4,
    ([,,c])=>c[0].act.kind='buy',([,,,scores])=>scores[1]=Infinity,
    (a)=>a[5].history.pop(),(a)=>a[5].history[0].round--,
    (a)=>a[5].history.splice(1,0,{round:9}),(a)=>a[5].history[1].selected.uid++,
    (a)=>a[5].history[1].roster.hand[0]=null,
    (a)=>a[5].history.push({round:9,exchange:{kind:'field'}}),
  ]){
    const a=input();change(a);
    assert.equal(hold(...a),null,String(change));
  }
});

test('no change on missing timing, a veto, reward or ambiguous exit',()=>{
  for(const change of [
    x=>x.phase='deploy',x=>x.left=x.reserve,x=>x.left=NaN,x=>x.veto=true,
    x=>x.disabled.push('siracusaShip'),x=>x.pending.proposed=1,x=>x.pending.veto=true,
    x=>x.pending.items++,x=>x.pending.waiting=true,x=>x.pending.legalEnd=false,
    x=>x.pending.observed=false,x=>x.pending.queued++,x=>x.pending.chess++,
    (x,c)=>c[2].act.kind='equip',(x,c)=>c[3].act.kind='end',
  ]){
    const a=input();change(a[5],a[2]);
    assert.equal(hold(...a),null,String(change));
  }
});
