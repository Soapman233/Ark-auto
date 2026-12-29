import {test} from 'node:test';
import assert from 'node:assert/strict';
import {rewardField} from '../tools/joint_reward_field.mjs';

function recipe(){
  const card={id:'k2',uid:7,name:'耶拉',bonds:['kjeragShip'],merge:false,golden:false,price:0};
  const board=[{id:'k1',name:'角峰',uid:5,bonds:['kjeragShip']}];
  const pending={observed:true,waiting:false,veto:false,queued:0,chess:0,items:0};
  const prev={phase:'offer',round:5,selected:{kind:'offer',idx:0},selectedIndex:1,
    normal:0,alternate:1,pending:{...pending,room:1,chess:3},
    roster:{style:'xiexu',hand:[null,null],offer:[{...card,uid:null}]}};
  const view={hand:[null,card],board,style:'xiexu',cap:8,deploy:1};
  const list=[{act:{kind:'refresh'}},{act:{kind:'field',uid:7,to:{area:'board',row:9,col:3}}}];
  const clock={phase:'econ',pending,round:5,reserve:12,left:30,veto:false};
  return {prev,view,list,clock};
}
const pick=({prev,view,list,clock})=>rewardField(prev,view,list,0,clock);
const unchanged=mutators=>{
  for(const mutate of mutators){
    const r=recipe();mutate(r);
    assert.equal(pick(r),0,mutate.toString());
  }
};

test('only reprioritize an existing unique placement for the actual reward',()=>{
  const r=recipe(), snapshot=structuredClone(r);
  assert.equal(pick(r),1);
  assert.deepEqual(r,snapshot);
  unchanged([r=>r.list.pop(),r=>r.list.push(r.list[1]),r=>r.list[1].act.uid++,
    r=>r.list[1].act.to.area='hand',r=>r.list[1].act.to.col=-1,r=>r.list[1].act.to=null]);
});

test('no override on stale, ambiguous or unrelated receipts',()=>{
  unchanged([r=>r.prev=null,r=>r.prev.round--,r=>r.prev.normal=1,r=>r.prev.selectedIndex=0,
    r=>r.prev.pending.queued++,r=>r.prev.pending.room=0,r=>r.prev.roster.hand[1]={},
    r=>r.prev.roster.offer[0].id='k3',r=>r.prev.roster.offer[0].merge=true,
    r=>r.view.hand[1].golden=true,r=>r.view.hand[1].price=1,r=>r.view.hand.reverse(),
    r=>r.view.board[0].name='初雪',r=>r.view.hand[0]={...r.view.hand[1],uid:8},
    r=>r.view.hand[0]={...r.view.hand[1],name:'初雪'},r=>r.view.style='court']);
});

test('respect the reserved time, existing veto, end, capacity and new offers',()=>{
  unchanged([r=>r.view.deploy=r.view.cap,r=>r.view.deploy=0,r=>r.clock.reserve=26,
    r=>r.clock.left=19,r=>r.clock.left=NaN,r=>r.clock.veto=true,r=>r.clock.pending.veto=true,
    r=>r.clock.pending.observed=false,r=>r.clock.pending.chess=1,r=>r.clock.pending.queued=1,
    r=>r.list[0].act.kind='end',r=>r.clock.phase='offer']);
  const boss=recipe();boss.clock.reserve=26;boss.clock.left=33.01;
  assert.equal(pick(boss),1);
});
