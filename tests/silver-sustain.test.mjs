import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {test} from 'node:test';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bot.js',import.meta.url))};
const load=()=>import('../lib/silver-sustain.mjs');
const formed={court:{full:true,behind:'凛御银灰'},field:[['佩佩','10,7','RIGHT']]};
const rec=()=>({picks:[],moves:[],swaps:[]});
const act=(kind,idx)=>({act:{kind,...(kind==='sell'?{uid:idx}:{idx})}});
const piece=(id,uid=id,dir='RIGHT')=>({kind:'chess',id,uid,dir,items:[]});
function board(){
  const name=id=>id.replace(/^★/,'');
  const map=new Map([['10,7',piece('佩佩')],['10,6',piece('凛御银灰')],
    ['9,7',piece('阿米娅','阿米娅','UP')],['9,6',piece('Mon3tr')]]);
  return {
    lp:16,hand:[],board:map,shop:{slots:[]},layers:{skillfulShip:190},
    bonds:{skillfulShip:{active:true,layers:190},other:{active:false,layers:999}},
    gd:{isGolden:id=>id.startsWith('★'),baseIdOf:name,
      bondIds:['skillfulShip','other'],modeInactiveBonds:new Set(),
      bond:id=>({thresholds:[1]}),chess:id=>({name:name(id),tier:4,
        bonds:['佩佩','凛御银灰','华法琳','卡达'].includes(name(id))?['skillfulShip']:id==='输出'?['other']:[]})},
    find(uid){
      for(const [key,q] of map)if(q.uid===uid)return {key,piece:q,area:'board'};
      const q=this.hand.find(p=>p?.uid===uid);
      if(q)return {piece:q,area:'hand'};
    },
    completesChessMerge:()=>false,
    _legal:()=>true,_roomForOutOfRange:()=>true,
    move(uid,to,dir){
      const from=this.find(uid),key=[to.row,to.col].join(',');
      assert.ok(this._legal(from.piece,to.row,to.col));
      if(from.area==='hand')this.hand[this.hand.indexOf(from.piece)]=map.get(key);
      else {assert.ok(!map.has(key)||from.key===key);map.delete(from.key);}
      from.piece.dir=dir;
      map.set(key,from.piece);
      return {ok:true};
    }
  };
}

test('sustain snapshots see completed silver rounds only and stop before bosses',opts,async()=>{
  const {sustainState,sustainFeatures}=await load(),ps=board();
  const actions={9:formed,10:{court:{full:false}},12:formed};
  assert.equal(sustainState(10,ps,actions),null);
  assert.equal(sustainState(11,ps,{12:formed}),null);
  assert.equal(sustainState(11,ps,{10:{court:{full:true,behind:'迷迭香'}}}),null);
  const early=sustainState(11,ps,actions);
  assert.equal(early.x.length,sustainFeatures.length);
  assert.deepEqual(early.x,[11,16,190,0,4,0,0,0,0,0,0,0]);
  assert.deepEqual(sustainState(13,ps,actions),sustainState(13,ps,formed));
  assert.deepEqual(sustainState(13,ps,actions).x.slice(-2),[1,7]);
  assert.equal(sustainState(14,ps,{13:formed}),null);
});

test('sustain leaves a depleted board and a fast elite start to the reference',opts,async()=>{
  const {sustainPick,sustainPlans}=await load();
  for(const plan of sustainPlans)for(const stop of ['low','elite','missing','inactive','lagging']){
    const ps=board(),log=rec();
    if(stop==='low')ps.lp=8;
    if(stop==='elite'){ps.board.get('10,7').id='★佩佩';ps.bonds.skillfulShip.layers=357;}
    if(stop==='missing')ps.board.delete('9,7');
    if(stop==='inactive')ps.bonds.skillfulShip.active=false;
    if(stop==='lagging')ps.bonds.other.active=true;
    assert.equal(sustainPick(plan,11,ps,[act('end')],[1],0,log,formed),null);
    assert.deepEqual(log,rec());
  }
});

test('guard and relay respect bounded legal buys, merges, and last copies',opts,async()=>{
  const {sustainPick}=await load(),ps=board();
  ps.shop.slots=['华法琳','佩佩','卡达','隐德来希'].map(id=>piece(id));
  const buys=[act('end'),...[0,1,2,3].map(i=>act('buy',i))],scores=[10,5,4,3,2];
  const pick=(plan,log)=>sustainPick(plan,12,ps,buys,scores,0,log,formed);
  const g=rec();
  assert.equal(pick('guard',g),3);
  assert.equal(pick('guard',g),0);
  assert.equal(pick('relay',rec()),4);
  ps.completesChessMerge=id=>id==='佩佩';
  assert.equal(pick('relay',rec()),2);
  ps.shop.slots[1].sold=true;
  assert.equal(pick('relay',rec()),4);
  assert.equal(pick('anchor',rec()),null);
  const sells=[act('sell','佩佩'),act('sell','阿米娅'),act('end')];
  const sale=()=>sustainPick('guard',12,ps,sells,[9,8,2],0,rec(),formed);
  assert.equal(sale(),2);
  ps.hand.push(piece('佩佩','spare'));
  assert.equal(sale(),0);
  ps.board.get('10,7').id='★佩佩';
  assert.equal(sale(),2);
  assert.equal(sustainPick('guard',12,ps,sells.slice(0,1),[9],0,rec(),formed),0);
});

test('opening a support slot cannot break another mature bond',opts,async()=>{
  const {sustainLayout}=await load();
  const ps=board(),log={...rec(),mode:'build',sustain:{plan:'guard'}};
  ps.hand=[piece('卡达')];
  ps.board.set('10,2',piece('输出'));
  ps.bonds.other={active:true,layers:150};
  const update=()=>sustainLayout('guard','before',13,ps,log,formed);
  update();
  assert.equal(log.moves.length,0);
  ps.bonds.other.layers=55;
  update();
  assert.equal(ps.board.get('10,2').id,'卡达');
  assert.deepEqual(log.swaps,[['输出','卡达']]);
  assert.equal(ps.hand[0].id,'输出');
});

test('anchor discounts rear traffic and ignores air and leader lanes',opts,async()=>{
  const {anchorScore}=await load();
  const lane={tiles:['10,6'],n:10};
  const safe=anchorScore({routes:[]},'10,7');
  const danger=anchorScore({routes:[lane]},'10,7');
  const excluded=anchorScore({routes:[{...lane,fly:true},{...lane,lead:true}]},'10,7');
  assert.ok(safe('10,7','RIGHT')>danger('10,7','RIGHT'));
  assert.equal(excluded('10,7','RIGHT'),safe('10,7','RIGHT'));
  assert.ok(safe('10,7','RIGHT')>safe('9,8','RIGHT'));
});

test('relay aligns Warfarin with Pepe without displacing the quartet',opts,async()=>{
  const {sustainLayout}=await load();
  const ps=board(),log={...rec(),mode:'build',sustain:{plan:'relay'}};
  ps.board.set('12,3',piece('华法琳'));
  const initial=structuredClone(ps.board);
  sustainLayout('relay','after',14,ps,log,formed);
  assert.deepEqual(ps.board,initial);
  sustainLayout('relay','after',13,ps,log,formed);
  assert.equal(log.moves.length,1);
  assert.ok(log.court.full&&log.court.warfarin);
  assert.equal(log.court.behind,'凛御银灰');
});

test('anchor redirects the rear away from traffic and preserves every member',opts,async()=>{
  const {sustainPick,sustainLayout}=await load();
  const ps=board(),log=rec();
  ps.m={round:12,stageId:'stage',wave:{templateId:'wave'},_botPath:{
    key:'12|stage|wave|',routes:[{n:8,tiles:['10,6','10,5','10,4']}]
  }};
  ps.deployMap=()=>new Map([...ps.board,['10,8']]);
  ps._legal=(p,r,c)=>r>=9&&r<=10&&c>=6&&c<=8;
  assert.equal(sustainPick('anchor',12,ps,[act('end')],[0],0,log,formed),null);
  log.mode='build';
  sustainLayout('anchor','after',12,ps,log,formed);
  assert.equal(ps.board.get('10,8').id,'凛御银灰');
  assert.equal(ps.board.get('10,7').dir,'LEFT');
  assert.ok(log.court.full&&log.court.behind==='凛御银灰');
  assert.equal(ps.board.size,4);
});