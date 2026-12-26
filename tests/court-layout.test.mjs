import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const options={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const load=()=>import('../lib/court-layout.mjs');
const members={
  佩佩:['skillful'],凛御银灰:['skillful'],仇白:['skillful'],霍尔海雅:['arcane','precision'],
  华法琳:['skillful'],阿米娅:['miracle'],Mon3tr:['empty'],其他:['precision'],禁用:['off']
};
function fixture(entries,free=[]) {
  const board=new Map(entries.map(([id,key,dir='RIGHT'],i)=>[key,{uid:i+1,id,kind:'chess',dir}]));
  const tiles=new Set([...board.keys(),...free]);
  return {
    board,hand:[{kind:'chess',id:'阿米娅',uid:100}],calls:[],
    bonds:{skillful:{active:true},precision:{active:true},empty:{active:true},
      arcane:{active:false},miracle:{active:false},off:{active:false}},
    gd:{chess:id=>({name:id,bonds:members[id]}),bond:id=>({noStack:id==='empty'})},
    _legal(p,row,col) {
      this._cached=true;
      return tiles.has(`${row},${col}`) && !p.fixed;
    },
    move(uid,to,dir) {
      const [from,p]=[...board].find(([,piece])=>piece.uid===uid);
      const key=`${to.row},${to.col}`;
      assert.equal(to.area,'board');
      assert.equal(p.kind,'chess');
      assert.ok(!board.has(key) || key===from);
      assert.ok(this._legal(p,to.row,to.col));
      board.delete(from);
      p.dir=dir;
      board.set(key,p);
      this.calls.push({uid,name:p.id,row:to.row,col:to.col,dir});
      return {ok:true};
    }
  };
}

test('preview is read-only and legal moves align all roles around Pepe',options,async()=>{
  const {arrangeCourt,inspectCourt}=await load();
  const ps=fixture([['佩佩','10,5'],['凛御银灰','10,8'],['阿米娅','9,8'],['Mon3tr','11,8'],
    ['华法琳','12,8'],['其他','10,6'],['霍尔海雅','12,5']],['10,4','9,5','11,5','11,6']);
  const before=structuredClone(ps.board);
  const preview=arrangeCourt(ps);
  assert.deepEqual(ps.board,before);
  assert.equal(ps._cached,undefined);
  assert.equal(inspectCourt(ps).full,false);
  assert.equal(preview.center,'佩佩');
  assert.equal(preview.behind,'凛御银灰');
  assert.ok(preview.amiya && preview.mon && preview.warfarin && preview.full);
  assert.deepEqual(JSON.parse(JSON.stringify(preview)),preview);
  assert.deepEqual(arrangeCourt(ps,true),preview);
  assert.deepEqual(ps.calls,preview.moves);
  assert.deepEqual(inspectCourt(ps),{...preview,moves:[]});
  assert.deepEqual(arrangeCourt(ps,true).moves,[]);
  assert.equal(ps.board.get('10,5').uid,1);
  assert.deepEqual(ps.board.get('10,6'),before.get('10,6'));
  assert.deepEqual(ps.board.get('12,5'),before.get('12,5'));
  const [key,silver]=[...ps.board].find(([,p])=>p.id==='凛御银灰');
  assert.equal(silver.dir,ps.board.get('10,5').dir);
  assert.equal(silver.dir,({'10,4':'RIGHT','9,5':'UP','11,5':'DOWN'})[key]);
});

test('turn Pepe toward the correct rear tile without moving other operators',options,async()=>{
  const {arrangeCourt,inspectCourt}=await load();
  const ps=fixture([['佩佩','10,5'],['仇白','11,5'],['其他','10,4'],
    ['阿米娅','9,5','UP'],['Mon3tr','11,6']]);
  assert.equal(inspectCourt(ps).behind,'其他');
  const result=arrangeCourt(ps,true);
  assert.deepEqual(result.moves,[{uid:1,name:'佩佩',row:10,col:5,dir:'DOWN'}]);
  assert.equal(result.behind,'仇白');
  assert.ok(result.full);
});

test('a single support can face Ho’olheyak, and inactive centers are ignored',options,async()=>{
  const {arrangeCourt,inspectCourt}=await load();
  const ps=fixture([['霍尔海雅','10,5'],['华法琳','11,5']]);
  assert.equal(inspectCourt(ps).warfarin,false);
  const result=arrangeCourt(ps,true);
  assert.equal(result.center,'霍尔海雅');
  assert.equal(result.warfarin,true);
  assert.equal(result.amiya,false);
  assert.equal(result.full,false);
  assert.equal(ps.board.get('11,5').dir,'DOWN');
  ps.bonds.precision.active=false;
  const empty={center:null,behind:null,amiya:false,warfarin:false,mon:false,full:false,moves:[]};
  assert.deepEqual(arrangeCourt(ps,true),empty);
  assert.deepEqual(arrangeCourt(fixture([])),empty);
});

test('full requires a separate rear beneficiary with an active stacking bond',options,async()=>{
  const {inspectCourt}=await load();
  const ps=fixture([['佩佩','10,5'],['禁用','10,4'],['阿米娅','9,5','UP'],['Mon3tr','11,6']]);
  assert.equal(inspectCourt(ps).full,false);
  ps.bonds.off.active=true;
  assert.equal(inspectCourt(ps).full,true);
  ps.board.get('10,4').id='Mon3tr';
  assert.equal(inspectCourt(ps).full,false);
  ps.bonds.miracle.active=true;
  ps.board.get('10,5').dir='UP';
  const result=inspectCourt(ps);
  assert.equal(result.amiya,true);
  assert.equal(result.mon,true);
  assert.equal(result.full,false);
});

test('never swap pieces, move a summon owner or use a restricted tile',options,async()=>{
  const {arrangeCourt}=await load();
  const ps=fixture([['佩佩','10,5'],['仇白','10,4'],['阿米娅','10,7'],['Mon3tr','12,8'],
    ['华法琳','12,6'],['其他','9,5']],['11,5']);
  ps.board.get('10,7').fixed=true;
  ps.board.set('11,5',{kind:'token',ownerUid:4,uid:11,id:'召唤物'});
  const before=structuredClone(ps.board);
  assert.deepEqual(arrangeCourt(ps,true).moves,[]);
  assert.deepEqual(ps.board,before);
  ps.board.set('12,9',ps.board.get('11,5'));
  ps.board.delete('11,5');
  const result=arrangeCourt(ps,true);
  assert.equal(result.mon,false);
  assert.equal(result.amiya,false);
  assert.equal(result.warfarin,true);
  assert.deepEqual(result.moves.map(m=>m.name),['华法琳']);
});

test('rejected or unapplied moves cannot be reported as successful',options,async()=>{
  const {arrangeCourt}=await load();
  const ps=fixture([['佩佩','10,5'],['阿米娅','10,6']]);
  for(const ok of [false,true]) {
    ps.move=()=>({ok});
    assert.throws(()=>arrangeCourt(ps,true),/四合院站位失败/);
  }
});
