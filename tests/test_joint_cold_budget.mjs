// node tests/test_joint_cold_budget.mjs
// Add --cross-check to compare against the local engine and desktop ledger.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {coldBudget,jointBudget} from '../tools/joint_cold_budget.mjs';

const chess = {
  A:{goldenId:'AG',tier:2}, AG:{baseId:'A',isGolden:true,tier:2},
  B:{goldenId:'BG',tier:2,upgradeNum:2}, BG:{baseId:'B',isGolden:true,tier:2},
  C:{goldenId:'CG',tier:2}, CG:{baseId:'C',isGolden:true,tier:2},
  D:{goldenId:'DG',tier:6,upgradeNum:2}, DG:{baseId:'D',isGolden:true,tier:6},
  E_a:{tier:2},
};
const economy = {mergeCount:3,mergeCountOverrides:{C:2},rewardOffer:{tierOffset:1,maxTier:6}};
const gd = {
  chess:id=>chess[id], baseIdOf:id=>chess[id]?.baseId??id, tierOf:id=>chess[id].tier,
  rewardOffer:()=>economy.rewardOffer,
  mergeCount:id=>chess[id]?.isGolden?0:chess[id]?.upgradeNum??economy.mergeCountOverrides[id]??3,
};
const fixtures=[];
let native;
if(process.argv.includes('--cross-check')){
  const {GameData}=await import('../.runtime/engine/server/match/gamedata.js');
  const {PlayerAcquire}=await import('../.runtime/engine/server/match/player/acquire.js');
  const {PlayerPieces}=await import('../.runtime/engine/server/match/player/pieces.js');
  native={
    gd:Object.assign(Object.create(GameData.prototype),{_chess:chess,_items:{},economy}),
    countCopies:PlayerAcquire.prototype.countCopies,
    completesChessMerge:PlayerAcquire.prototype.completesChessMerge,
    _chessLocations:PlayerPieces.prototype._chessLocations,
  };
}

function check(action,options,name,price,window=null){
  const {ids=[],bandId='band_bonus',slot='A',level=1,disabled=[],sold=false,item=false}=options;
  const parts=ids.map((entry,i)=>typeof entry==='string'?{uid:1+i,id:entry,kind:'chess'}:entry);
  const own={bandId,shop:{level,slots:[{id:slot,kind:item?'item':'chess',sold}]},
             hand:parts.slice(0,1),board:parts.slice(1,2),temp:parts.slice(2)};
  const snapshot=structuredClone(own);
  const ps={...own,board:new Map(own.board.map(p=>['1,0',p])),gd,
    countCopies(base){return parts.filter(p=>p.kind==='chess' && !chess[p.id]?.isGolden && gd.baseIdOf(p.id)===base).length;},
    completesChessMerge(id){return Boolean(chess[id]?.goldenId && this.countCopies(gd.baseIdOf(id))+1>=gd.mergeCount(id));},
    get offers(){throw Error('Future offers are not an input');},
    get m(){throw Error('Other seats are not an input');},
    privateView(){throw Error('Do not serialize the entire private view');},
  };
  for(const boss of [false,true]){
    const floor=boss?26:12;
    const cold=coldBudget(ps,action,boss);
    const joint=jointBudget(ps,action,boss,disabled);
    assert.equal(cold.name,name);
    assert.equal(cold.seconds,floor+price);
    assert.equal(joint.name,name);
    assert.equal(joint.evidence.window?.reason??null,window);
    assert.equal(joint.seconds,floor+(window==='twoPairs'?44.7:window==='twoCopies'?32.9:price));
    assert.deepEqual(JSON.parse(JSON.stringify(joint)),joint);
    assert.ok(JSON.stringify(joint.evidence).length<256);
    if(native){
      const actual=Object.assign(Object.create(ps),native);
      assert.deepEqual(coldBudget(actual,action,boss),cold);
      assert.deepEqual(jointBudget(actual,action,boss,disabled),joint);
    }
    fixtures.push({action,boss,own,disabled,cold,joint});
  }
  assert.deepEqual(own,snapshot);
  assert.deepEqual([...ps.board.values()],snapshot.board);
}

const buy={kind:'buy',idx:0};
check(buy,{},'buy',12.1);
check(buy,{ids:['A','AG']},'buy',12.1);
check(buy,{slot:'AG',ids:['A','A']},'buy',12.1);
check(buy,{slot:'E_a',ids:['E_a','E_a']},'buy',12.1);
check(buy,{slot:'B',ids:['B']},'buy+merge',27,'twoCopies');
check(buy,{slot:'C',ids:['C']},'buy+merge',27,'twoCopies');
check(buy,{ids:['A','A'],disabled:['miraShip']},'buy+merge',27);
check(buy,{ids:['A','A'],level:2},'buy+merge',27);
check(buy,{ids:['A','A','BG']},'buy+merge',27,'twoCopies');
check(buy,{ids:['A','A','B']},'buy+bonus',38.8);
check(buy,{ids:['A','A','B','B']},'buy+bonus',38.8);
check(buy,{ids:['A','A','B','C']},'buy+bonus',38.8,'twoPairs');
check(buy,{ids:['A','A','B','C'],disabled:['miraShip']},'buy+bonus',38.8,'twoPairs');
check(buy,{ids:['A','A','B','D']},'buy+bonus',38.8);
check(buy,{ids:['A','A','B','C'],level:5},'buy+bonus',38.8);
check(buy,{ids:['A','A','B','B'],bandId:'other'},'buy+merge',27);
check(buy,{ids:['A','A','B','C'],bandId:'other'},'buy+bonus',38.8);
check(buy,{item:true,slot:'item'},'buy',12.1);
check(buy,{sold:true},'buy+bonus',38.8);
check({...buy,idx:-1},{bandId:'other'},'buy+merge',27);
check({...buy,idx:99},{},'buy+bonus',38.8);
const sell={kind:'sell',uid:2};
check(sell,{ids:['chess_char_3_17_a','A']},'sell',6.2);
check(sell,{ids:['A','chess_char_3_18_b']},'sell+award',27);
check(sell,{ids:['A']},'sell+award',27);
check(sell,{ids:['A','A',{uid:2,kind:'chess',id:'A'}]},'sell+award',27);
const equip={kind:'equip',item:3,target:1};
const gear=id=>({ids:['A','B',{kind:'item',id,uid:3}]});
check(equip,gear('plain'),'equip',5.8);
check(equip,gear('chess_item_4_01_e_a'),'equip+award',55);
check(equip,gear('chess_item_5_03_e_a'),'equip+grant',30);
check(equip,{ids:['A']},'equip+award',55);
for(const [kind,cost] of Object.entries({field:3.5,bench:3.5,refresh:4.5,level:5.2,offer:5.9,freeze:5.9,end:6.8,ready:0})){
  check({kind},{},['field','bench'].includes(kind)?'move':kind,cost);
}
assert.throws(()=>coldBudget({},buy,0),TypeError);
assert.equal(coldBudget(null,buy,false).name,'buy+bonus');
assert.equal(coldBudget({},equip,true).seconds,81);

if(native){
  const child=spawnSync('python',['-I','-S','-B','-X','utf8','-c',String.raw`
import sys,json
sys.path[:0]=['tools','.runtime/ark-full/ArkHarness']
from desktop_clock import PrepClock
from desktop_resolution import JointClock
from harness.catalog import GameData
from harness.core.track import Piece,Track
data=json.load(sys.stdin)
gd=GameData.__new__(GameData)
gd.raw={'chess':data['chess'],'config':{'economy':data['economy']}}
gd.mode_inactive_bonds=set()
for idx,f in enumerate(data['fixtures']):
    a,own=f['action'],f['own']
    tr=Track(gd)
    tr.hand=[Piece(**p) for p in own['hand']]
    tr.board={'1,0':Piece(**p) for p in own['board']}
    tr.temp=[Piece(**p) for p in own['temp']]
    cmd=dict(name='move' if a['kind'] in ('field','bench') else a['kind'],
             uid=a.get('uid'),itemUid=a.get('item'),targetUid=a.get('target'),slot=a.get('idx'))
    args=dict(rnd=1,boss=f['boss'],view={'self':own,'match':{'disabledBonds':f['disabled']}},track=tr)
    c=PrepClock()
    seconds=c.reserve(cmd,100,**args)
    assert seconds==f['cold']['seconds'],(idx,f,seconds)
    assert (c._pending[1] if c._pending else cmd['name'])==f['cold']['name'],(idx,f)
    if a['kind']=='buy':
        j=JointClock()
        assert j.reserve(cmd,100,**args)==f['joint']['seconds'],(idx,f)
        w=f['joint']['evidence']['window']
        assert j.last_window==(dict(w,reserveSec=f['joint']['seconds']) if w else None),(idx,f,j.last_window)
print('Python PrepClock, JointClock and Track matched',len(data['fixtures']),'fixtures')
`],{cwd:new URL('../',import.meta.url),encoding:'utf8',input:JSON.stringify({chess,economy,fixtures})});
  if(child.error)throw child.error;
  assert.equal(child.status,0,child.stderr);
  process.stdout.write(child.stdout);
}
console.log('Joint cold budget OK',fixtures.length);
