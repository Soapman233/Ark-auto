import {test} from 'node:test';
import assert from 'node:assert/strict';
import {exchange} from '../tools/joint_bond_exchange.mjs';

function fixture(){
  const style={id:'xiexu',core:['角峰','拉普兰德','复奏','奥斯塔']};
  const unit=(name,uid,bonds)=>({name,uid,id:'p'+uid,golden:false,tier:1,bonds});
  const k='kjeragShip',s='siracusaShip';
  const roster={style:style.id,board:[unit('角峰',1,[k]),unit('复奏',2,[s]),
      unit('奥斯塔',3,[s]),unit('白铁',4,[])], hand:[null,unit('拉普兰德',5,[s])],
      cap:4,deploy:4,level:3,counts:{[k]:1,[s]:2}};
  const cands=[{act:{kind:'refresh'}},{act:{kind:'bench',uid:4,to:{area:'hand',idx:0}}}];
  const ctx={phase:'econ',round:8,disabled:[],history:[],left:44,reserve:20,veto:false,
             pending:{observed:true,waiting:false,queued:0,chess:0,items:0,legalEnd:true,veto:false}};
  return [style,roster,cands,[3,2],0,ctx];
}

function next(){
  const args=fixture(), [,r,c,,,ctx]=args;
  const swap=exchange(...args);
  assert.equal(swap.kind,'bench');
  assert.equal(swap.incoming.uid,5);
  ctx.history.push({exchange:swap,round:ctx.round,selected:c[swap.index].act,roster:structuredClone(r)});
  r.hand[0]=r.board.pop();
  r.deploy--;
  c[1]={act:{kind:'field',uid:5,to:{area:'board',row:3,col:1}}};
  return args;
}

test('only a fresh legal proposal for the expected incoming unit can follow',()=>{
  const args=next();
  assert.equal(exchange(...args).kind,'field');
  for(const change of [a=>a[1].hand[0].uid++,a=>a[1].hand[1].uid++,
      a=>a[5].round++,a=>a[2][1].act.uid++,a=>a[2][1].act.to.row=-1,
      a=>a[2][0]=a[2][1],a=>a[5].left=27,a=>a[1].board.pop()]){
    const other=next();
    change(other);
    assert.equal(exchange(...other),null);
  }
});

test('never displace gold, a core, a bond holder, or a unit already moved',()=>{
  for(const change of [a=>a[1].board[3].golden=true,a=>a[0].core.push('白铁'),
      a=>a[1].board[3].bonds=['kjeragShip'],a=>a[5].history.push({selected:{kind:'field',uid:4}}),
      a=>a[5].history.push({exchange:{kind:'field'}}),a=>a[2][1].act.to.idx=1]){
    const args=fixture();
    change(args);
    assert.equal(exchange(...args),null);
  }
});

test('both steps require complete observations, no veto and time to finish',()=>{
  for(const make of [fixture,next]){
    for(const change of [a=>a[5].disabled.push('kjeragShip'),a=>a[5].pending.observed=false,
        a=>a[5].pending.waiting=true,a=>a[5].pending.items++,a=>a[5].veto=true,
        a=>a[3][0]=NaN,a=>a[5].left=20,a=>a[1].counts.siracusaShip++,
        a=>a[5].phase='reward',a=>a[0].id='court']){
      const args=make();
      change(args);
      assert.equal(exchange(...args),null);
    }
  }
  const args=fixture();
  args[5].left=30.5;
  assert.equal(exchange(...args),null);
});
