import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const options={skip:!existsSync(new URL('../.runtime/engine/server/match/player/placement.js',import.meta.url))};
async function board(tiles=[]){
  const {PlayerPlacement}=await import('../.runtime/engine/server/match/player/placement.js');
  const {finishCourt}=await import('../lib/keepers-layout.mjs');
  const {arrangeCourt,inspectCourt}=await import('../lib/court-layout.mjs');
  const pieces=[['佩佩','9,2'],['凛御银灰','11,4'],['阿米娅','10,5'],['Mon3tr','12,6'],['其他','9,4']];
  const occupied=new Map(pieces.map(([id,key],i)=>[key,{id,kind:'chess',uid:i+1,dir:'RIGHT'}]));
  const open=new Set([...occupied.keys(),...tiles]);
  const ps=Object.assign(new PlayerPlacement(),{
    board:occupied, calls:[], bonds:{skillfulShip:{active:true}},
    gd:{chess:name=>({name,bonds:['skillfulShip']}),bond:()=>({noStack:false})},
    _gate:()=>null,_legal:(_,r,c)=>open.has(r+','+c),
    _roomForOutOfRange:()=>true,recompute(){},
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {key,piece,area:'board'};
    },
    move(uid,to,dir){
      const key=to.row+','+to.col;
      assert.ok(!this.board.has(key)||this.board.get(key).uid===uid);
      this.calls.push({uid,key,dir});
      return superMove.call(this,uid,to,dir);
    }
  });
  const superMove=PlayerPlacement.prototype.move;
  return {ps,finishCourt,inspectCourt,arrangeCourt};
}

test('relocate the blocked center to cover a pinned Mon3tr, without disturbing the summon',options,async()=>{
  const {ps,finishCourt,arrangeCourt,inspectCourt}=await board(['11,5']);
  ps.board.set('12,7',{kind:'token',uid:10,ownerUid:4});
  const before=structuredClone(ps.board);
  assert.equal(arrangeCourt(ps,false,'凛御银灰').full,false);
  assert.equal(finishCourt(ps),2);
  assert.deepEqual(ps.calls,[{uid:1,key:'11,5',dir:'RIGHT'},{uid:3,key:'10,5',dir:'UP'}]);
  for(const key of ['12,6','12,7','9,4'])assert.deepEqual(ps.board.get(key),before.get(key));
  assert.equal(inspectCourt(ps).behind,'凛御银灰');
  assert.equal(inspectCourt(ps).full,true);
  assert.equal(finishCourt(ps),0);
});

test('reuse the current center when possible and fold in-place turns into a relocation',options,async()=>{
  const {ps,finishCourt,inspectCourt}=await board(['9,3','10,2','10,3']);
  assert.equal(finishCourt(ps),4);
  assert.equal(ps.board.get('9,2').id,'佩佩');
  assert.equal(inspectCourt(ps).full,true);
  const other=await board(['11,5']);
  other.ps.board.get('9,2').dir='DOWN';
  assert.equal(other.finishCourt(other.ps),2);
  assert.equal(other.ps.board.get('11,5').dir,'RIGHT');
});

test('never make partial moves on a missing role, locked tile, closed prep or inactive main bond',options,async()=>{
  for(const mode of ['blocked','missing','inactive','closed','owner','terrain']){
    const {ps,finishCourt}=await board(mode==='blocked'?[]:['11,5']);
    if(mode==='missing')ps.board.delete('11,4');
    if(mode==='inactive')ps.bonds.skillfulShip.active=false;
    if(mode==='closed')ps._gate=()=>({ok:false});
    if(mode==='owner')ps.board.set('9,3',{kind:'token',uid:10,ownerUid:1});
    if(mode==='terrain')ps._legal=()=>false;
    const before=structuredClone(ps.board);
    assert.equal(finishCourt(ps),0,mode);
    assert.deepEqual(ps.board,before,mode);
    assert.deepEqual(ps.calls,[],mode);
  }
});

test('a failed or unapplied placement cannot count as a success',options,async()=>{
  for(const ok of [false,true]){
    const {ps,finishCourt}=await board(['11,5']);
    ps.move=()=>({ok});
    assert.throws(()=>finishCourt(ps),/站位回执异常/);
  }
});

test('N20 map 03 allows the complete court after moving Pepe away from the corner',options,async()=>{
  const {version}=await import('../lib/study.mjs');
  const {getVersionData}=await import('../.runtime/engine/server/data.js');
  const {GameData}=await import('../.runtime/engine/server/match/gamedata.js');
  const {PlayerState}=await import('../.runtime/engine/server/match/PlayerState.js');
  const {buildDeployMap}=await import('../.runtime/engine/server/match/board.js');
  const {computeBonds}=await import('../.runtime/engine/server/match/bondsMeta.js');
  const {arrangeCourt,inspectCourt}=await import('../lib/court-layout.mjs');
  const {finishCourt}=await import('../lib/keepers-layout.mjs');
  const modeId='mode_single_20',gd=new GameData(getVersionData(version),modeId);
  const stageId='act3autochess_m03',stage=gd.stage(stageId);
  let uid=0;
  const m={gd,modeId,round:10,phase:'PREP',stageId,stage,bossId:'boss_4',disabledBonds:[],
    staticInactiveBonds:gd.modeInactiveBonds,deployFieldOf:()=>'normal',nextUid:()=>++uid,
    deployMapFor:()=>buildDeployMap(stage,{field:'normal'}),markPrivate(){},bondPlayable:()=>true};
  const ps=new PlayerState(m,{playerId:'test',isBot:true,seat:0,connected:true});
  ps.bandId='band_bonus';
  ps.lp=13;
  for(const [name,key] of [['佩佩','12,5'],['凛御银灰','9,8'],['Mon3tr','10,3'],['阿米娅','9,3']]){
    const id=gd.visibleChess.find(k=>gd.chess(k).name===name);
    const piece=ps.newPiece('chess',id,{dir:'RIGHT'});
    assert.ok(ps._legal(piece,...key.split(',').map(Number)));
    ps.board.set(key,piece);
  }
  ps.bonds=computeBonds(gd,ps);
  assert.equal(arrangeCourt(ps,false,'凛御银灰').full,false);
  const count=finishCourt(ps);
  assert.ok(count>0&&count<=5);
  assert.equal(inspectCourt(ps).full,true);
  assert.equal(inspectCourt(ps).behind,'凛御银灰');
  assert.equal(ps.deployCount,4);
  assert.equal(finishCourt(ps),0);
});
